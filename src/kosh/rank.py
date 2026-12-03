"""Rankers: how much one query word in one document is worth.

The engine adds the same bonuses (phrase, closeness, coverage) on top of
whichever ranker is selected, so rankers only answer one question:
"term t appears tf times in a doc of length dl; what is that worth?"

BM25 in one sentence: rare words count more, repeats count less and less,
and long files don't win just by being long.
"""
from __future__ import annotations

import math
from typing import Dict, Tuple

from .registry import rankers


@rankers.register("bm25", label="BM25 (Okapi), the industry-standard relevance formula")
class BM25:
    name = "bm25"
    k1 = 1.2
    # 0.6 (standard range 0.5-0.8): our folders mix 50-word emails with 1,000-word notes,
    # and 0.75 over-punished long notes that genuinely talk about the topic most.
    b = 0.6

    def idf(self, n_docs: int, df: int) -> float:
        # The "+1 inside the log" form: never negative, so common words can't subtract.
        return math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))

    def term_score(self, tf: float, idf: float, dl: int, avgdl: float) -> Tuple[float, Dict[str, float]]:
        dl_eff = max(dl, 0.25 * avgdl, 1.0)       # floor: 3-word notes can't dominate
        norm = self.k1 * (1.0 - self.b + self.b * dl_eff / avgdl)
        sat = tf * (self.k1 + 1.0) / (tf + norm)  # saturating term frequency
        return idf * sat, {"tf_part": round(sat, 4), "length_factor": round(dl_eff / avgdl, 4)}


@rankers.register("tfidf", label="TF-IDF (classic vector-space weighting)")
class TFIDF:
    name = "tfidf"

    def idf(self, n_docs: int, df: int) -> float:
        return math.log(1.0 + n_docs / max(df, 1))

    def term_score(self, tf: float, idf: float, dl: int, avgdl: float) -> Tuple[float, Dict[str, float]]:
        tf_part = 1.0 + math.log(tf) if tf > 0 else 0.0
        length_factor = math.sqrt(1.0 + max(dl, 1) / avgdl)
        return idf * tf_part / length_factor, {"tf_part": round(tf_part, 4),
                                               "length_factor": round(length_factor, 4)}


rankers.add("semantic", None, label="Semantic re-ranker (local embeddings)", status="roadmap")


def live_rankers():
    """Names of rankers that actually exist (built in or loaded with --plugin), not roadmap slots."""
    return [n for n in rankers.names() if rankers.get(n) is not None]


def get_ranker(name: str):
    cls = rankers.get(name or "bm25")
    if cls is None:
        raise ValueError(f"unknown ranker {name!r}; choose one of: {', '.join(live_rankers())}")
    return cls()
