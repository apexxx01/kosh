"""Previews: the best ~180-character window around the matches.

1. From the index we already know the word positions of every matched query
   word in the document. Slide a window of WINDOW_WORDS words over them and
   keep the window with the most DIFFERENT query words (then the most hits,
   then the earliest).
2. Map word positions back to characters by re-tokenising only a small slice
   of the text, starting from a saved checkpoint (the char offset of every
   CHECKPOINT_EVERY-th word). So a 10 MB file costs the same as a 1 KB one.
3. Trim to word boundaries, add "…", return highlight ranges (the UI escapes
   the text and wraps the ranges in <mark>; no HTML is built here).
"""
from __future__ import annotations

import bisect
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .text import tokenize

CHECKPOINT_EVERY = 128
WINDOW_WORDS = 24
CONTEXT_WORDS = 7
MAX_SNIPPET_CHARS = 220

MAX_HITS = 5000          # snippet windows are chosen from at most this many matches

def checkpoints_for(text: str) -> List[int]:
    """Char offset of word 0, 128, 256, ... (computed once at index time)."""
    cps: List[int] = []
    for tok in tokenize(text):
        if tok.pos % CHECKPOINT_EVERY == 0:
            cps.append(tok.start)
    return cps


def _best_windows(hits: Sequence[Tuple[int, int]], max_windows: int) -> List[Tuple[int, int, int]]:
    """hits: sorted (position, group_index). Returns [(first_pos, last_pos, distinct_groups)]."""
    chosen: List[Tuple[int, int, int]] = []
    remaining = list(hits)
    while remaining and len(chosen) < max_windows:
        best: Optional[Tuple[int, int, int, int]] = None  # (distinct, count, -first, last)
        j = 0
        counts: Dict[int, int] = {}
        for i in range(len(remaining)):
            while j < len(remaining) and remaining[j][0] - remaining[i][0] < WINDOW_WORDS:
                g = remaining[j][1]
                counts[g] = counts.get(g, 0) + 1
                j += 1
            key = (len(counts), j - i, -remaining[i][0], remaining[j - 1][0])
            if best is None or key > best:
                best = key
            g = remaining[i][1]
            counts[g] -= 1
            if counts[g] == 0:
                del counts[g]
        if best is None:
            break
        first, last = -best[2], best[3]
        chosen.append((first, last, best[0]))
        remaining = [h for h in remaining if not (first - CONTEXT_WORDS * 2 <= h[0] <= last + CONTEXT_WORDS * 2)]
    return chosen


def _tokens_between(text: str, checkpoints: List[int], lo: int, hi: int):
    """Tokens with word positions in [lo, hi], tokenising only from the nearest checkpoint."""
    k = max(0, min(lo // CHECKPOINT_EVERY, len(checkpoints) - 1)) if checkpoints else 0
    start_char = checkpoints[k] if checkpoints else 0
    base_pos = k * CHECKPOINT_EVERY
    out = []
    for tok in tokenize(text[start_char:]):
        pos = base_pos + tok.pos
        if pos > hi:
            break
        if pos >= lo:
            out.append((pos, tok._replace(start=tok.start + start_char, end=tok.end + start_char)))
    return out


def make_snippets(text: str, checkpoints: List[int], hits: Sequence[Tuple[int, int]],
                  is_match: Callable[[str], bool], max_snippets: int = 3) -> Dict[str, object]:
    """hits: (word position, query-group index) for every matched occurrence in the body."""
    total = len(hits)
    hits = sorted(hits)
    if not hits:
        return {"snippets": [_lead(text)], "more": 0}
    if total > MAX_HITS:   # a file that repeats one word a million times: pick windows from the first part
        hits = hits[:MAX_HITS]
    windows = _best_windows(hits, max_snippets)
    windows.sort()
    snippets = []
    shown = 0
    for first, last, distinct in windows:
        lo, hi = max(0, first - CONTEXT_WORDS), last + CONTEXT_WORDS
        toks = _tokens_between(text, checkpoints, lo, hi)
        if not toks:
            continue
        s, e = toks[0][1].start, toks[-1][1].end
        if e - s > MAX_SNIPPET_CHARS:   # window too wide: centre on the first hit
            centre = next((t.start for p, t in toks if p >= first), s)
            s = max(s, centre - MAX_SNIPPET_CHARS // 3)
            e = min(e, s + MAX_SNIPPET_CHARS)
            s, e = _snap(text, s, e)
        hl = [(t.start - s, t.end - s) for p, t in toks
              if s <= t.start and t.end <= e and is_match(t.term)]
        shown += len(hl)
        first_match = s + hl[0][0] if hl else s
        frag = text[s:e]
        lead_ellipsis = any(c.isalnum() for c in text[max(0, s - 400):s])
        trail_ellipsis = any(c.isalnum() for c in text[e:e + 400])
        frag, hl = _clean(frag, hl)
        snippets.append({
            "text": ("…" if lead_ellipsis else "") + frag + ("…" if trail_ellipsis else ""),
            "highlights": [[a + (1 if lead_ellipsis else 0), b + (1 if lead_ellipsis else 0)] for a, b in hl],
            "line": text.count("\n", 0, first_match) + 1,  # line of the first match
            "distinct": distinct,
        })
    return {"snippets": snippets or [_lead(text)], "more": max(0, total - shown)}


def _snap(text: str, s: int, e: int) -> Tuple[int, int]:
    """Move cut points to whitespace so words are never sliced."""
    if s > 0:
        sp = text.rfind(" ", max(0, s - 20), s)
        s = sp + 1 if sp != -1 else s
    if e < len(text):
        sp = text.find(" ", e, min(len(text), e + 20))
        e = sp if sp != -1 else e
    return s, e


def _clean(frag: str, hl: List[Tuple[int, int]]) -> Tuple[str, List[Tuple[int, int]]]:
    """Collapse newlines/tabs into single spaces while keeping highlight offsets valid."""
    out_chars: List[str] = []
    mapping: List[int] = []
    prev_space = False
    for ch in frag:
        if ch in "\n\t\r\f\v":
            ch = " "
        if ch == " " and prev_space:
            mapping.append(len(out_chars) - 1)
            continue
        prev_space = ch == " "
        mapping.append(len(out_chars))
        out_chars.append(ch)
    mapping.append(len(out_chars))
    new_hl = [(mapping[a], mapping[b - 1] + 1) for a, b in hl if b > a]
    return "".join(out_chars), new_hl


def _lead(text: str) -> Dict[str, object]:
    s, e = 0, min(len(text), 160)
    if e < len(text):
        _, e = _snap(text, 0, e)
    frag, _ = _clean(text[s:e], [])
    return {"text": frag + ("…" if e < len(text) else ""), "highlights": [], "line": 1, "distinct": 0}


def highlight_all(text: str, is_match: Callable[[str], bool], limit: int = 5000) -> List[List[int]]:
    """Every match in the whole document, for the full-file viewer."""
    out: List[List[int]] = []
    for tok in tokenize(text):
        if is_match(tok.term):
            out.append([tok.start, tok.end])
            if len(out) >= limit:
                break
    return out


def line_starts(text: str) -> List[int]:
    starts = [0]
    i = text.find("\n")
    while i != -1:
        starts.append(i + 1)
        i = text.find("\n", i + 1)
    return starts


def line_of(starts: List[int], offset: int) -> int:
    return bisect.bisect_right(starts, offset)
