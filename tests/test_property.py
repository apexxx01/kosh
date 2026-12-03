from __future__ import annotations
import sys; from pathlib import Path; sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src")); sys.path.insert(0, str(Path(__file__).resolve().parent))  # noqa: E402,E702

import os
import random
import shutil
import tempfile
import unittest

from helpers import engine_for, unlock_tree

VOCAB = (
    "budget meeting invoice recursion function lecture notes semester coffee café résumé naïve "
    "photosynthesis hackathon rocket diary monsoon kanji slides exam library quorum thursday "
    "project deadline apples oranges report summary review travel visa ticket hostel mess "
    "database network python kernel marble"
).split()
assert len(VOCAB) == 40, len(VOCAB)

JUNK_TEXT = [
    "\U0001F680\U0001F4A1\U0001F35B", "日本語のメモ 積読", "שלום עולם", "مرحبا بالعالم", "é̂̃ à",
    "zero​width", "﻿bom", "tab\there", "ñandú", "O'Neil don't", "3.14 10:30 2024-01-05",
    "user@example.com", "#hash @at", "‮RTL override‬",
]
JUNK_QUERY = ["!!!", "???", ".*", "[](){}", "^$|\\", "\x00", "​", "\U0001F680", "日本", "ñandú", "'", "--", "++",
              "OR", "AND", "NOT", ":", "::", "a:b", "*", "**", "\"", "\"\"", "-\"", "a" * 40]
EXTS = [".txt", ".md", ".log", ".weird", ".csv", "", ".eml"]
TYPES = ["note", "email", "doc", "web", "banana", ""]
ENCODINGS = ["utf-8", "utf-16", "cp1252", "utf-16-le", "utf-8-sig"]


def words(rng, n):
    out = []
    for _ in range(n):
        out.append(rng.choice(VOCAB))
        if rng.random() < 0.1:
            out.append(rng.choice(JUNK_TEXT))
        if rng.random() < 0.08:
            out.append("\n")
    return " ".join(out)


def make_content(rng) -> bytes:
    kind = rng.random()
    if kind < 0.07:
        return b""
    if kind < 0.12:
        return rng.choice([b" \n\t ", b"\r\n\r\n", b"   "])
    if kind < 0.22:
        return rng.randbytes(rng.randint(1, 400))
    if kind < 0.27:
        return rng.randbytes(rng.randint(1, 50)) + b"\x00" + words(rng, 5).encode()
    text = words(rng, rng.randint(1, 120))
    if rng.random() < 0.3:
        text = text.replace("\n", rng.choice(["\r\n", "\r", "\n"]))
    return text.encode(rng.choice(ENCODINGS), errors="replace")


def make_query(rng) -> str:
    parts = []
    for _ in range(rng.randint(1, 4)):
        r = rng.random()
        w = rng.choice(VOCAB)
        if r < 0.35:
            parts.append(w)
        elif r < 0.45:
            parts.append("-" + w)
        elif r < 0.52:
            parts.append("OR")
        elif r < 0.60:
            parts.append('"%s %s"' % (w, rng.choice(VOCAB)))
        elif r < 0.66:
            parts.append('"' + w)  # unmatched quote
        elif r < 0.74:
            parts.append(w[: rng.randint(1, 4)] + "*")
        elif r < 0.80:
            parts.append("filename:" + rng.choice(VOCAB + ["f", "txt", ""]))
        elif r < 0.86:
            parts.append("type:" + rng.choice(TYPES))
        elif r < 0.90:
            parts.append("+" + w)
        else:
            parts.append(rng.choice(JUNK_QUERY))
    return " ".join(parts)


class TestRandomCorpora(unittest.TestCase):
    ITERATIONS = 1000
    CHUNKS = 10

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="kosh-prop-")

    @classmethod
    def tearDownClass(cls):
        unlock_tree(cls.dir)
        shutil.rmtree(cls.dir, ignore_errors=True)

    def wipe(self):
        for name in os.listdir(self.dir):
            p = os.path.join(self.dir, name)
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            else:
                os.unlink(p)

    def build_corpus(self, rng):
        for i in range(rng.randint(1, 6)):
            stem = rng.choice(["f%d" % i, rng.choice(VOCAB) + "_%d" % i, "café_%d" % i, "日本_%d" % i, "note %d" % i])
            name = stem + rng.choice(EXTS)
            data = make_content(rng)
            if name.endswith(".eml") and rng.random() < 0.7:
                data = (b"From: a@example.com\nSubject: " + rng.choice(VOCAB).encode() + b"\n\n" + data)
            with open(os.path.join(self.dir, name), "wb") as fh:
                fh.write(data)

    def check_results(self, eng, q, res, sort, limit):
        self.assertEqual(set(("results", "total", "message")) - set(res), set())
        results = res["results"]
        self.assertLessEqual(len(results), limit)
        self.assertGreaterEqual(res["total"], len(results))
        self.assertEqual([r["rank"] for r in results], list(range(1, len(results) + 1)))
        scores = [r["score"] for r in results]
        if sort == "relevance":
            self.assertEqual(scores, sorted(scores, reverse=True), "not sorted by score")
        for r in results:
            if r["receipt"] is not None:
                self.assertAlmostEqual(r["receipt"]["total"], round(r["score"], 4), delta=1e-3)
            if r["relevance"] is not None:
                self.assertGreaterEqual(r["relevance"], 0.0)
                self.assertLessEqual(r["relevance"], 1.0)
            self.assertTrue(r["snippets"])
            for sn in r["snippets"]:
                n = len(sn["text"])
                for a, b in sn["highlights"]:
                    self.assertTrue(0 <= a <= b <= n, "highlight %r outside snippet of %d chars" % ((a, b), n))
        if results:
            doc = eng.document(results[0]["id"], q)
            self.assertIsNotNone(doc)
            for a, b in doc["highlights"]:
                self.assertTrue(0 <= a < b <= len(doc["text"]))

    def run_chunk(self, chunk):
        per = self.ITERATIONS // self.CHUNKS
        for i in range(chunk * per, (chunk + 1) * per):
            seed = 1_000_003 + i
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                self.wipe()
                self.build_corpus(rng)
                eng = engine_for(self.dir)
                eng.health()
                eng.stats()
                for _ in range(3):
                    q = make_query(rng)
                    sort = rng.choice(["relevance", "relevance", "date", "name"])
                    ranker = rng.choice([None, "bm25", "tfidf"])
                    limit = rng.choice([1, 3, 20])
                    with self.subTest(seed=seed, query=q, sort=sort, ranker=ranker):
                        res = eng.search(q, limit=limit, sort=sort, ranker=ranker)
                        self.check_results(eng, q, res, sort, limit)


def _add_chunks():
    for c in range(TestRandomCorpora.CHUNKS):
        setattr(TestRandomCorpora, "test_random_corpus_chunk_%02d" % c,
                (lambda self, c=c: self.run_chunk(c)))


_add_chunks()

if __name__ == "__main__":
    unittest.main()
