"""Query language.

    budget meeting          both words (files with all words rank first)
    "exact phrase"          must contain the words in this order
    -word  -"a phrase"      must NOT contain
    +word                   must contain
    invoice OR bill         either word counts as one concept
    recur*                  prefix: recursion, recursive, recurrence...
    filename:budget         file name contains "budget"
    type:email              note | email | doc | web   (also ext:md)
    in:lectures             path contains "lectures"
    after:2024-09-01  before:2024-12-31

Never raises: unknown syntax degrades to plain words, unmatched quotes are
closed for you, and very long input is trimmed with a warning.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Union

from .text import STOPWORDS, content_tokens, tokenize

MAX_QUERY_CHARS = 512
MAX_GROUPS = 24

FIELD_ALIASES = {
    "filename": "name", "name": "name", "file": "name", "title": "name",
    "type": "type", "kind": "type", "ext": "ext", "extension": "ext",
    "in": "path", "path": "path", "folder": "path", "dir": "path",
    "after": "after", "since": "after", "before": "before", "until": "before",
}
TYPE_ALIASES = {
    "note": "note", "notes": "note", "text": "note", "txt": "note", "md": "note", "markdown": "note",
    "email": "email", "emails": "email", "mail": "email", "eml": "email", "mbox": "email",
    "doc": "doc", "docs": "doc", "docx": "doc", "word": "doc", "pdf": "doc", "document": "doc",
    "web": "web", "html": "web", "htm": "web", "page": "web",
}


@dataclass
class Term:
    stem: str
    surface: str
    prefix: bool = False


@dataclass
class Phrase:
    terms: List[Tuple[str, int]]   # (stem, offset from first word), stopword gaps preserved
    text: str


Alt = Union[Term, Phrase]


@dataclass
class Group:
    alts: List[Alt]
    label: str
    required: bool = False


@dataclass
class Query:
    raw: str
    groups: List[Group] = field(default_factory=list)
    excludes: List[Alt] = field(default_factory=list)
    filters: Dict[str, object] = field(default_factory=dict)
    plain_seq: List[Tuple[str, int]] = field(default_factory=list)  # for the implicit-phrase bonus
    warnings: List[str] = field(default_factory=list)
    stopwords_only: bool = False

    @property
    def empty(self) -> bool:
        return not self.groups and not self.filters

    def all_stems(self) -> List[str]:
        out = []
        for g in self.groups:
            for a in g.alts:
                if isinstance(a, Term):
                    out.append(a.stem)
                else:
                    out.extend(s for s, _ in a.terms)
        return out


_LEX = re.compile(r'([+-]?)"([^"]*)("?)|(\S+)')


def _alts_for_text(text: str, allow_prefix: bool = True) -> List[Alt]:
    """Turn one user 'word' into a Term or a Phrase (e-mail -> "e mail")."""
    prefix = allow_prefix and text.endswith("*") and len(text.rstrip("*")) >= 2
    core = text.rstrip("*") if prefix else text
    toks = content_tokens(core)
    if not toks:
        return []
    if len(toks) == 1:
        t = toks[0]
        if prefix:
            return [Term(stem=t.surface.replace("'", ""), surface=t.surface + "*", prefix=True)]
        return [Term(stem=t.term, surface=t.surface)]
    base = toks[0].pos
    return [Phrase(terms=[(t.term, t.pos - base) for t in toks], text=core)]


def _phrase(text: str) -> Optional[Phrase]:
    toks = content_tokens(text)
    if not toks:
        return None
    base = toks[0].pos
    return Phrase(terms=[(t.term, t.pos - base) for t in toks], text=text.strip())


def _parse_date(value: str) -> Optional[float]:
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).timestamp()
        except ValueError:
            continue
    return None


def parse(raw: str) -> Query:
    raw = raw if isinstance(raw, str) else str(raw)
    q = Query(raw=raw)
    if len(raw) > MAX_QUERY_CHARS:
        raw = raw[:MAX_QUERY_CHARS]
        q.warnings.append(f"Query was very long; only the first {MAX_QUERY_CHARS} characters were used.")
    if raw.count('"') % 2 == 1:
        q.warnings.append("Unmatched quote: treated the rest as a phrase.")
        raw = raw + '"'

    pending_or = False
    plain_words: List[str] = []
    saw_stopword = False
    for m in _LEX.finditer(raw):
        sign, quoted, _closing, bare = m.group(1), m.group(2), m.group(3), m.group(4)
        if quoted is not None:
            ph = _phrase(quoted)
            if ph is None:
                saw_stopword = saw_stopword or bool(quoted.strip())
                continue
            if sign == "-":
                q.excludes.append(ph)
                continue
            alts: List[Alt] = [ph]
            label, required = '"' + ph.text + '"', True
        else:
            word = bare
            if word in ("OR", "|"):
                pending_or = bool(q.groups)
                continue
            if word in ("AND", "&&"):
                continue
            if ":" in word and not word.startswith(("http:", "https:")):
                key, _, value = word.partition(":")
                fkey = FIELD_ALIASES.get(key.lower())
                if fkey and value:
                    _add_filter(q, fkey, value)
                    continue
            sign = ""
            if word[:1] in "+-" and len(word) > 1:
                sign, word = word[0], word[1:]
            alts = _alts_for_text(word)
            if not alts:
                if any(t.surface in STOPWORDS for t in tokenize(word)):
                    saw_stopword = True
                continue
            if sign == "-":
                q.excludes.extend(alts)
                continue
            required = sign == "+"
            label = word
            if not required and isinstance(alts[0], Term) and not alts[0].prefix:
                plain_words.append(word)
        if pending_or and q.groups:
            prev = q.groups[-1]
            prev.alts.extend(alts)
            prev.label = prev.label + " OR " + label
            prev.required = prev.required and required
            pending_or = False
            continue
        pending_or = False
        if len(q.groups) >= MAX_GROUPS:
            if "Too many words" not in " ".join(q.warnings):
                q.warnings.append(f"Too many words; only the first {MAX_GROUPS} were used.")
            continue
        q.groups.append(Group(alts=alts, label=label, required=required))

    if plain_words:
        toks = content_tokens(" ".join(plain_words))
        if len(toks) >= 2:
            base = toks[0].pos
            q.plain_seq = [(t.term, t.pos - base) for t in toks]
    if not q.groups and saw_stopword and not q.filters:
        q.stopwords_only = True
    return q


def _add_filter(q: Query, key: str, value: str) -> None:
    value = value.strip().strip('"')
    if key == "type":
        kind = TYPE_ALIASES.get(value.lower())
        if kind is None:
            q.warnings.append(f"Unknown type '{value}'. Use note, email, doc or web.")
            return
        q.filters.setdefault("type", set()).add(kind)  # type: ignore[union-attr]
    elif key == "ext":
        q.filters.setdefault("ext", set()).add("." + value.lower().lstrip("."))  # type: ignore[union-attr]
    elif key in ("name", "path"):
        q.filters.setdefault(key, []).append(value.casefold())  # type: ignore[union-attr]
    elif key in ("after", "before"):
        ts = _parse_date(value)
        if ts is None:
            q.warnings.append(f"Couldn't read the date '{value}'. Use YYYY-MM-DD.")
            return
        if key == "before":
            ts += 86400  # inclusive of that day
        q.filters[key] = ts
