"""Storage engines. One live today: an in-memory positional inverted index that
persists to a JSON file (no pickle, so a tampered cache can't run code).

    postings[term][doc_id]  -> [word positions in the body]
    titles[term][doc_id]    -> how many title sources contain the term (file name, title line)

Interface (what any future store, e.g. SQLite or a server, must provide):
    add(meta, text, body, title_terms, surfaces, checkpoints) / remove(doc_id)
    df(term) / body_tf(term) / title_tf(term) / positions(term, doc_id)
    doc(doc_id) / text(doc_id) / docs() / vocabulary() / surfaces()
    n_docs / avgdl / to_json() / from_json()
"""
from __future__ import annotations

import bisect
from sys import intern
from typing import Dict, Iterable, List, Optional

from .registry import stores

FORMAT_VERSION = 5   # 5: tokens keep combining marks (Indic scripts, decomposed accents)


@stores.register("memory", label="In-memory positional index (JSON on disk)")
class MemoryStore:
    def __init__(self) -> None:
        self.meta: Dict[int, dict] = {}
        self.texts: Dict[int, str] = {}
        self.checkpoints: Dict[int, List[int]] = {}
        self.postings: Dict[str, Dict[int, List[int]]] = {}
        self.titles: Dict[str, Dict[int, int]] = {}
        self.doc_terms: Dict[int, List[str]] = {}
        self.surface_df: Dict[str, int] = {}
        self.doc_surfaces: Dict[int, List[str]] = {}
        self.total_len = 0
        self.next_id = 1
        self._vocab_sorted: Optional[List[str]] = None

    # ---------------------------------------------------------------- writes
    def add(self, meta: dict, text: str, body: Dict[str, List[int]], title_terms: Dict[str, int],
            surfaces: Iterable[str], checkpoints: List[int]) -> int:
        doc_id = self.next_id
        self.next_id += 1
        meta = dict(meta)
        meta["id"] = doc_id
        self.meta[doc_id] = meta
        self.texts[doc_id] = text
        self.checkpoints[doc_id] = checkpoints
        # sys.intern: one shared copy of each word, instead of one per document that uses it
        # (halves the memory of the per-document word lists on big folders).
        for term, positions in body.items():
            self.postings.setdefault(intern(term), {})[doc_id] = positions
        for term, n in title_terms.items():
            self.titles.setdefault(intern(term), {})[doc_id] = n
        self.doc_terms[doc_id] = sorted({intern(t) for t in body} | {intern(t) for t in title_terms})
        surf = sorted({intern(x) for x in surfaces})
        self.doc_surfaces[doc_id] = surf
        for s in surf:
            self.surface_df[s] = self.surface_df.get(s, 0) + 1
        self.total_len += meta.get("length", 0)
        self._vocab_sorted = None
        return doc_id

    def remove(self, doc_id: int) -> None:
        meta = self.meta.pop(doc_id, None)
        if meta is None:
            return
        self.texts.pop(doc_id, None)
        self.checkpoints.pop(doc_id, None)
        for term in self.doc_terms.pop(doc_id, []):
            for table in (self.postings, self.titles):
                plist = table.get(term)
                if plist is not None:
                    plist.pop(doc_id, None)
                    if not plist:
                        del table[term]
        for s in self.doc_surfaces.pop(doc_id, []):
            n = self.surface_df.get(s, 0) - 1
            if n <= 0:
                self.surface_df.pop(s, None)
            else:
                self.surface_df[s] = n
        self.total_len -= meta.get("length", 0)
        self._vocab_sorted = None

    # ---------------------------------------------------------------- reads
    @property
    def n_docs(self) -> int:
        return len(self.meta)

    @property
    def avgdl(self) -> float:
        return (self.total_len / len(self.meta)) if self.meta else 1.0

    def body_tf(self, term: str) -> Dict[int, int]:
        return {d: len(p) for d, p in self.postings.get(term, {}).items()}

    def title_tf(self, term: str) -> Dict[int, int]:
        return self.titles.get(term, {})

    def docs_with(self, term: str) -> set:
        return set(self.postings.get(term, ())) | set(self.titles.get(term, ()))

    def df(self, term: str) -> int:
        return len(self.docs_with(term))

    def positions(self, term: str, doc_id: int) -> List[int]:
        return self.postings.get(term, {}).get(doc_id, [])

    def doc(self, doc_id: int) -> Optional[dict]:
        return self.meta.get(doc_id)

    def text(self, doc_id: int) -> str:
        return self.texts.get(doc_id, "")

    def docs(self) -> Iterable[dict]:
        return self.meta.values()

    def vocabulary(self) -> List[str]:
        if self._vocab_sorted is None:
            self._vocab_sorted = sorted(set(self.postings) | set(self.titles))
        return self._vocab_sorted

    def prefix_terms(self, prefix: str, limit: int = 64) -> List[str]:
        vocab = self.vocabulary()
        i = bisect.bisect_left(vocab, prefix)
        out = []
        while i < len(vocab) and vocab[i].startswith(prefix):
            out.append(vocab[i])
            i += 1
        if len(out) > limit:  # keep the most common expansions
            out.sort(key=lambda t: -self.df(t))
            out = out[:limit]
        return out

    def surfaces(self) -> Dict[str, int]:
        return self.surface_df

    def has_surface(self, doc_id: int, surface: str) -> bool:
        """Does the document contain this exact word form (not just a variant of it)?"""
        lst = self.doc_surfaces.get(doc_id)
        if not lst:
            return False
        i = bisect.bisect_left(lst, surface)
        return i < len(lst) and lst[i] == surface

    def term_count(self) -> int:
        return len(self.postings)

    # ---------------------------------------------------------------- persistence
    def to_json(self) -> dict:
        return {
            "format": FORMAT_VERSION,
            "next_id": self.next_id,
            "meta": self.meta,
            "texts": self.texts,
            "checkpoints": self.checkpoints,
            "postings": self.postings,
            "titles": self.titles,
            "surfaces": self.doc_surfaces,
        }

    @classmethod
    def from_json(cls, data: dict) -> "MemoryStore":
        if data.get("format") != FORMAT_VERSION:
            raise ValueError("index format changed")
        s = cls()
        s.next_id = int(data["next_id"])
        s.meta = {int(k): v for k, v in data["meta"].items()}
        s.texts = {int(k): v for k, v in data["texts"].items()}
        s.checkpoints = {int(k): v for k, v in data["checkpoints"].items()}
        s.postings = {intern(t): {int(d): p for d, p in pl.items()} for t, pl in data["postings"].items()}
        s.titles = {t: {int(d): n for d, n in pl.items()} for t, pl in data["titles"].items()}
        for term, pl in s.postings.items():
            for d in pl:
                s.doc_terms.setdefault(d, []).append(term)
        for term, pl in s.titles.items():
            for d in pl:
                lst = s.doc_terms.setdefault(d, [])
                if not lst or lst[-1] != term:
                    lst.append(term)
        for d in s.doc_terms:
            s.doc_terms[d] = sorted(set(s.doc_terms[d]))
        s.doc_surfaces = {int(k): [intern(x) for x in v] for k, v in data["surfaces"].items()}
        for surf in s.doc_surfaces.values():
            for w in surf:
                s.surface_df[w] = s.surface_df.get(w, 0) + 1
        s.total_len = sum(m.get("length", 0) for m in s.meta.values())
        return s


# Planned engines: listed honestly in the plugin overview, not implemented.
stores.add("sqlite", None, label="SQLite on-disk index", status="roadmap")
stores.add("server", None, label="Shared team index server", status="roadmap")
