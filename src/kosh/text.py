"""Text normalisation: tokenizer, light stemmer and stopwords.

Every token keeps its character offsets in the original text so snippets and
the viewer can highlight the exact characters that matched.

Pipeline for one raw token:
    NFKC  ->  casefold  ->  (strip accents if the word is Latin)  ->  stem
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterator, List, NamedTuple, Optional

# Order matters: e-mail addresses and decimal numbers must win over plain words,
# and CJK characters become one token each (no spaces between words there).
_CJK = "぀-ヿ㐀-䶿一-鿿가-힯豈-﫿"


def _mark_class() -> str:
    """Every combining mark in the Basic Multilingual Plane, as a regex class body.

    Python's \\w does not match combining marks, so without this Hindi, Marathi, Tamil and
    Thai words split at every vowel sign, and decomposed accents (macOS file names, some
    PDFs: "cre" + a combining grave + "me") cut a word in two."""
    ranges = []
    for cp in range(0x300, 0x10000):
        if unicodedata.category(chr(cp)) in ("Mn", "Mc", "Me"):
            if ranges and ranges[-1][1] == cp - 1:
                ranges[-1][1] = cp
            else:
                ranges.append([cp, cp])
    return "".join(re.escape(chr(a)) + ("" if a == b else "-" + re.escape(chr(b))) for a, b in ranges)


_MARKS = _mark_class()
_WORD = r"(?:[^\W" + _CJK + r"]|[" + _MARKS + r"])+"
TOKEN_RE = re.compile(
    # Both of the next two start only at the beginning of a run and have length caps, so a
    # 1 MB line of "-----" or digits is scanned once, not once per character (that was quadratic).
    r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}"   # e-mail address (RFC length limits)
    r"|(?<!\d)\d{1,24}(?:[.,:/-]\d{1,24}){1,8}"                 # 3.14, 1,200, 10:30, 2024-01-05
    r"|(?<![\w+#])[A-Za-z]{1,2}(?:\+\+|#)(?![\w+#])"  # C++, C#, F#: languages people search for
    r"|[" + _CJK + r"]"                       # one CJK character
    r"|" + _WORD + r"(?:['’]" + _WORD + r")*",  # words (combining marks kept inside), don't, O'Neil
    re.UNICODE,
)

STOPWORDS = frozenset(
    """a about above after again against all am an and any are as at be because
    been before being below between both but by can could did do does doing down
    during each few for from further had has have having he her here hers herself
    him himself his how i if in into is it its itself just me more most my myself
    no nor not of off on once only or other our ours ourselves out over own same
    she should so some such than that the their theirs them themselves then there
    these they this those through to too under until up very was we were what
    when where which while who whom why will with would you your yours yourself
    yourselves s t don shall may might must also""".split()
)

# Characters that are invisible but break words apart (zero-width space, joiners,
# direction marks, soft hyphen, BOM). Stripped at extraction time.
INVISIBLE_RE = re.compile("[­​‌‎‏‪-‮⁠-⁤﻿]")


class Token(NamedTuple):
    term: str       # normalised + stemmed form used in the index
    surface: str    # normalised (not stemmed) form, used for did-you-mean
    pos: int        # word position in the document (stopwords included)
    start: int      # char offset in the original text
    end: int


def _fold(word: str) -> str:
    """NFKC + casefold; strip accents only when the result is plain Latin."""
    w = unicodedata.normalize("NFKC", word).casefold()
    if w.isascii():
        return w
    stripped = "".join(
        c for c in unicodedata.normalize("NFKD", w) if unicodedata.category(c) != "Mn"
    )
    return stripped if stripped.isascii() else w


_VOWELS = set("aeiouy")


def _has_vowel(s: str) -> bool:
    return any(c in _VOWELS for c in s)


def stem(word: str) -> str:
    """A deliberately conservative English suffix stemmer.

    search / searches / searching / searched -> search
    study / studies / studied               -> study
    run / running, stop / stopped           -> run, stop
    note / notes / noted                    -> not   (final 'e' dropped so forms agree)

    Only touches lowercase ASCII letters of length >= 4, never numbers or
    non-Latin scripts, so nothing exotic is mangled.
    """
    if len(word) < 4 or not word.isascii() or not word.isalpha():
        return word
    w = word
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("sses"):
        w = w[:-2]
    elif w.endswith(("ches", "shes", "xes", "zzes")):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    if w.endswith("ied") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("ing") and len(w) >= 6 and _has_vowel(w[:-3]):
        w = _undouble(w[:-3])
    elif w.endswith("ed") and not w.endswith("eed") and len(w) >= 5 and _has_vowel(w[:-2]):
        w = _undouble(w[:-2])
    if w.endswith("e") and len(w) >= 4:
        w = w[:-1]
    return w


def _undouble(w: str) -> str:
    if len(w) >= 3 and w[-1] == w[-2] and w[-1] not in "lsz" and w[-1] not in _VOWELS:
        return w[:-1]
    return w


def normalize(word: str) -> str:
    """The surface form: folded but not stemmed."""
    return _fold(word)


def term_of(word: str) -> str:
    """The index term for one raw word."""
    return stem(_fold(word))


def tokenize(text: str) -> Iterator[Token]:
    """Yield every token with position and offsets. Stopwords are yielded too
    (callers decide), so positions stay faithful for phrase matching."""
    pos = 0
    for m in TOKEN_RE.finditer(text):
        raw = m.group(0)
        surface = _fold(raw).replace("’", "'")
        if "@" in surface or any(c.isdigit() for c in surface):
            term = surface
        else:
            term = stem(surface.replace("'", "")) if "'" in surface else stem(surface)
        yield Token(term, surface, pos, m.start(), m.end())
        pos += 1


def is_stop(surface: str) -> bool:
    return surface in STOPWORDS or surface.replace("'", "") in STOPWORDS


def content_tokens(text: str) -> List[Token]:
    """Tokens minus stopwords and lone underscores; positions keep the gaps."""
    return [t for t in tokenize(text) if not is_stop(t.surface) and t.term.strip("_")]


def query_terms(text: str) -> List[Token]:
    return content_tokens(text)


def first_line(text: str, limit: int = 120) -> Optional[str]:
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line[:limit]
    return None
