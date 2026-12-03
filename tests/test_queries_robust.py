from __future__ import annotations
import sys; from pathlib import Path; sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src")); sys.path.insert(0, str(Path(__file__).resolve().parent))  # noqa: E402,E702

import os
import shutil
import tempfile
import unittest

from helpers import engine_for, make_folder

NASTY_QUERIES = [
    "", "   ", "the and of", "!!!???", "a" * 10000, ".*+?[](){}^$|\\", "\U0001F680\U0001F525",
    'unmatched "quote', '"', "-", "--", "OR", "OR OR", "+", "type:", "type:banana", "after:notadate",
    "filename:", "\x00", "​", "ñandú", "日本", "NOT", "x" * 600,
]

FILES = {
    "budget_2024.txt": "Quarterly budget review. The marketing budget grew by ten percent. sharedword\n",
    "recursion_notes.md": "# Recursion\nRecursive functions call themselves; a recurrence relation describes them. sharedword\n",
    "exact.txt": "We need the exact phrase here, nothing else. sharedword\n",
    "swapped.txt": "Here the phrase exact appears reversed. quorumword sharedword\n",
    "mail.eml": ("From: alice@example.com\nTo: bob@example.com\nSubject: Meeting agenda\n"
                 "Date: Mon, 01 Jan 2018 10:00:00 +0000\nContent-Type: text/plain\n\n"
                 "Please bring the invoice to the meeting. sharedword\n"),
    "other.txt": "The invoice and bill details: apples oranges bananas. sharedword\n",
}


class TestQueriesRobust(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="kosh-q-")
        make_folder(cls.dir, FILES)
        base = 1_700_000_000
        for i, name in enumerate(sorted(n for n in FILES if n != "mail.eml")):
            os.utime(os.path.join(cls.dir, name), (base + i * 86400, base + i * 86400))
        cls.eng = engine_for(cls.dir)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def paths(self, q, **kw):
        return [r["path"] for r in self.eng.search(q, **kw)["results"]]

    # ------------------------------------------------------------ never raises
    def test_nasty_queries_never_raise(self):
        for q in NASTY_QUERIES:
            with self.subTest(query=q[:40]):
                res = self.eng.search(q)
                self.assertIsInstance(res, dict)
                for key in ("results", "total", "message"):
                    self.assertIn(key, res)
                self.assertIsInstance(res["results"], list)
                self.assertIsInstance(res["total"], int)

    def test_nasty_queries_with_other_options(self):
        for q in NASTY_QUERIES:
            for kw in ({"sort": "date"}, {"sort": "name"}, {"ranker": "tfidf"}, {"limit": 1, "offset": 5}):
                with self.subTest(query=q[:40], kw=kw):
                    self.assertIsInstance(self.eng.search(q, **kw)["results"], list)

    def test_non_string_query_does_not_raise(self):
        for q in (None, 5, b"bytes"):
            with self.subTest(q=q):
                self.assertIn("results", self.eng.search(q))

    # ------------------------------------------------------------ messages / warnings
    def test_empty_query_message(self):
        for q in ("", "   "):
            res = self.eng.search(q)
            self.assertEqual(res["total"], 0)
            self.assertIn("type", res["message"].lower())

    def test_stopwords_only_message(self):
        res = self.eng.search("the and of")
        self.assertEqual(res["total"], 0)
        self.assertIn("common words", res["message"])

    def test_long_query_warning(self):
        res = self.eng.search("a" * 10000)
        self.assertTrue(any("long" in w.lower() for w in res["warnings"]), res["warnings"])

    def test_unmatched_quote_warning(self):
        res = self.eng.search('unmatched "quote')
        self.assertTrue(any("quote" in w.lower() for w in res["warnings"]), res["warnings"])

    def test_unknown_type_and_date_warn(self):
        self.assertTrue(self.eng.search("type:banana")["warnings"])
        self.assertTrue(self.eng.search("after:notadate budget")["warnings"])

    # ------------------------------------------------------------ operators
    def test_phrase_requires_order(self):
        got = self.paths('"exact phrase"')
        self.assertIn("exact.txt", got)
        self.assertNotIn("swapped.txt", got)
        got = self.paths('"phrase exact"')
        self.assertIn("swapped.txt", got)
        self.assertNotIn("exact.txt", got)

    def test_minus_excludes(self):
        self.assertEqual(sorted(self.paths("invoice")), ["mail.eml", "other.txt"])
        self.assertEqual(self.paths("invoice -bill"), ["mail.eml"])
        self.assertEqual(self.paths("invoice -apples"), ["mail.eml"])

    def test_or_matches_either(self):
        got = self.paths("oranges OR quorumword")
        self.assertEqual(sorted(got), ["other.txt", "swapped.txt"])

    def test_prefix(self):
        self.assertEqual(self.paths("recur*"), ["recursion_notes.md"])

    def test_filename_filter(self):
        self.assertEqual(self.paths("filename:budget"), ["budget_2024.txt"])
        self.assertEqual(self.paths("filename:budget sharedword"), ["budget_2024.txt"])

    def test_type_filter(self):
        self.assertEqual(self.paths("type:email"), ["mail.eml"])
        self.assertEqual(self.paths("sharedword type:email"), ["mail.eml"])
        self.assertNotIn("mail.eml", self.paths("sharedword type:note"))

    def test_plus_required(self):
        self.assertEqual(self.paths("+quorumword budget"), ["swapped.txt"])
        self.assertEqual(self.paths("+budget quorumword"), ["budget_2024.txt"])

    # ------------------------------------------------------------ ordering
    def test_sort_by_date_descending(self):
        res = self.eng.search("sharedword", sort="date")
        self.assertEqual(res["total"], len(FILES))
        dates = [r["date"] for r in res["results"]]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertEqual(res["results"][-1]["path"], "mail.eml")  # 2018 email is oldest

    def test_tfidf_ranker_works(self):
        res = self.eng.search("budget", ranker="tfidf")
        self.assertEqual(res["ranker"], "tfidf")
        self.assertEqual(self.paths("budget", ranker="tfidf")[0], "budget_2024.txt")

    def test_unknown_ranker_is_a_clean_error(self):
        with self.assertRaises(ValueError):
            self.eng.search("budget", ranker="nope")

    def test_deterministic(self):
        for q in ("sharedword", "budget OR invoice", '"exact phrase" sharedword', "recur*"):
            a = self.eng.search(q)
            b = self.eng.search(q)
            for r in (a, b):
                r.pop("took_ms")
            self.assertEqual(a, b, q)

    def test_ties_broken_by_path(self):
        d = tempfile.mkdtemp(prefix="kosh-tie-")
        self.addCleanup(shutil.rmtree, d, True)
        make_folder(d, {n: "tiedword identical content here\n" for n in ("c.txt", "a.txt", "b.txt")})
        eng = engine_for(d)
        got = [r["path"] for r in eng.search("tiedword")["results"]]
        self.assertEqual(got, ["a.txt", "b.txt", "c.txt"])
        got = [r["path"] for r in eng.search("tiedword", ranker="tfidf")["results"]]
        self.assertEqual(got, ["a.txt", "b.txt", "c.txt"])


if __name__ == "__main__":
    unittest.main()
