"""Example ranker plug-in: BM25 that punishes long files harder (b = 0.9).

    kosh search ~/notes "client memo" --plugin examples/plugins/bm25_strict.py --ranker bm25_strict

A ranker answers one question: term t appears tf times in a document of length dl; what is that
worth? The engine adds phrase, closeness and coverage bonuses on top, and builds the receipt.
"""
import math

from kosh.registry import rankers


@rankers.register("bm25_strict", label="BM25, strict length normalisation (example plug-in)")
class StrictBM25:
    name = "bm25_strict"
    k1, b = 1.2, 0.9

    def idf(self, n_docs, df):
        return math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))

    def term_score(self, tf, idf, dl, avgdl):
        norm = self.k1 * (1.0 - self.b + self.b * max(dl, 1) / avgdl)
        sat = tf * (self.k1 + 1.0) / (tf + norm)
        return idf * sat, {"tf_part": round(sat, 4), "length_factor": round(max(dl, 1) / avgdl, 4)}
