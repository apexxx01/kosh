"""Did-you-mean: SymSpell-lite.

Index every vocabulary word under each of its one-letter deletions. A typo
and its correction share a deletion when they are within ~2 edits, so a
handful of dictionary lookups replace comparing against every word. The few
candidates are then verified with true Damerau-Levenshtein distance and
ranked by (distance, -how many files use the word).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Set


def _deletes(word: str) -> Set[str]:
    return {word[:i] + word[i + 1:] for i in range(len(word))}


def damerau(a: str, b: str, cap: int = 3) -> int:
    """Optimal-string-alignment distance with early exit above `cap`."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev2: List[int] = []
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        row_min = cur[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, prev2[j - 2] + 1)
            cur[j] = v
            row_min = min(row_min, v)
        if row_min > cap:
            return cap + 1
        prev2, prev = prev, cur
    return prev[-1]


class Speller:
    def __init__(self, vocab: Dict[str, int]) -> None:
        self.vocab = {w: n for w, n in vocab.items() if w.isalpha() and 3 <= len(w) <= 30}
        self.index: Dict[str, List[str]] = {}
        for w in self.vocab:
            self.index.setdefault(w, []).append(w)
            for d in _deletes(w):
                self.index.setdefault(d, []).append(w)

    def suggest(self, word: str) -> Optional[str]:
        word = word.lower()
        if not word.isalpha() or len(word) < 3 or word in self.vocab:
            return None
        max_d = 1 if len(word) <= 4 else 2
        keys = {word} | _deletes(word)
        cands: Set[str] = set()
        for k in keys:
            cands.update(self.index.get(k, ()))
        best = None
        for c in cands:
            d = damerau(word, c, max_d)
            if d <= max_d:
                key = (d, -self.vocab[c], c)
                if best is None or key < best:
                    best = key
        return best[2] if best else None
