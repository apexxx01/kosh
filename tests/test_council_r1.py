"""Council round 1 findings, each pinned by a test: plug-ins that really plug in, ranking fixes,
honest messages, and the relevance check on the demo folder."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kosh.cli import main as cli_main  # noqa: E402
from kosh.engine import Engine, RootError  # noqa: E402
from kosh.plugins import PluginError, load_plugin  # noqa: E402
from kosh.registry import extractors, rankers, stores  # noqa: E402
from kosh.relevance import evaluate  # noqa: E402
from kosh.store import MemoryStore  # noqa: E402

DEMO = ROOT / "src" / "kosh" / "demo" / "semester"
RTF_PLUGIN = ROOT / "examples" / "plugins" / "rtf_extractor.py"
RTF = (r"{\rtf1\ansi{\fonttbl\f0 Helvetica;}{\colortbl;\red0\green0\blue0;}"
       r"\f0\fs24 Client memo\par The arbitration clause covers caf\'e9 leases.\par}")


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli_main(list(argv))
    return code, out.getvalue(), err.getvalue()


class PluginTests(unittest.TestCase):
    def tearDown(self):
        for reg, name in ((extractors, ".rtf"), (rankers, "shortest"), (stores, "counting")):
            reg._items.pop(name, None)
            reg._meta.pop(name, None)

    def test_example_rtf_plugin_makes_rtf_searchable(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "memo.rtf").write_text(RTF, encoding="latin-1")
            code, out, _ = run_cli("search", d, "arbitration", "--no-cache", "--plugin", str(RTF_PLUGIN))
            self.assertEqual(code, 0)
            self.assertIn("memo.rtf", out)
            eng = Engine(d, persist=False)
            eng.refresh()
            res = eng.search("café")["results"]
            self.assertEqual(res[0]["path"], "memo.rtf")
            self.assertNotIn("fonttbl", eng.store.text(res[0]["id"]))
            self.assertEqual(res[0]["title"], "Client memo")

    def test_without_the_plugin_rtf_markup_is_noise(self):
        # The generic text sniffer still reads it, but as raw markup: control words are searchable and
        # the title is markup, not the memo's first line.
        with tempfile.TemporaryDirectory() as d:
            Path(d, "memo.rtf").write_text(RTF, encoding="latin-1")
            eng = Engine(d, persist=False)
            eng.refresh()
            self.assertEqual(eng.search("fonttbl", correct=False)["total"], 1)
            self.assertNotEqual(eng.search("arbitration")["results"][0]["title"], "Client memo")

    def test_runtime_ranker_is_usable_from_cli(self):
        with tempfile.TemporaryDirectory() as d:
            plug = Path(d, "shortest.py")
            plug.write_text(
                "from kosh.registry import rankers\n"
                "@rankers.register('shortest', label='Shortest file wins')\n"
                "class Shortest:\n"
                "    name = 'shortest'\n"
                "    def idf(self, n, df): return 1.0\n"
                "    def term_score(self, tf, idf, dl, avgdl): return 1.0 / dl, {'tf_part': 1.0, 'length_factor': dl}\n")
            notes = Path(d, "notes")
            notes.mkdir()
            Path(notes, "long.txt").write_text("apple " + "filler words here " * 40)
            Path(notes, "short.txt").write_text("apple pie")
            code, out, err = run_cli("search", str(notes), "apple", "--json", "--no-cache",
                                     "--ranker", "shortest", "--plugin", str(plug))
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(data["ranker"], "shortest")
            self.assertEqual(data["results"][0]["path"], "short.txt")

    def test_unknown_ranker_is_a_friendly_error(self):
        code, _, err = run_cli("search", str(DEMO), "recursion", "--ranker", "nope", "--no-cache")
        self.assertEqual(code, 2)
        self.assertIn("bm25", err)
        self.assertNotIn("Traceback", err)

    def test_store_registry_is_used(self):
        @stores.register("counting", label="test store")
        class Counting(MemoryStore):
            added = 0

            def add(self, *a, **k):
                Counting.added += 1
                return super().add(*a, **k)

        eng = Engine(str(DEMO), persist=False, store="counting")
        eng.refresh()
        self.assertIsInstance(eng.store, Counting)
        self.assertEqual(Counting.added, eng.stats()["docs"])

    def test_roadmap_store_says_so(self):
        with self.assertRaises(RootError) as cm:
            Engine(str(DEMO), persist=False, store="sqlite")
        self.assertIn("roadmap", str(cm.exception))

    def test_broken_plugin_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d, "bad.py")
            bad.write_text("raise RuntimeError('boom')\n")
            with self.assertRaises(PluginError):
                load_plugin(str(bad))
            code, _, err = run_cli("search", str(DEMO), "x", "--plugin", str(bad))
            self.assertEqual(code, 2)
            self.assertIn("failed to load", err)


class RankingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng = Engine(str(DEMO), persist=False)
        cls.eng.refresh()

    def paths(self, q, n=5):
        return [r["path"] + ("#%s" % r["sub"] if r.get("sub") else "") for r in self.eng.search(q, limit=n)["results"]]

    def test_single_word_other_forms_count(self):
        # "searching" should still find the Binary Search lecture near the top (it says "search" 11 times)
        self.assertIn("lectures/dsa-binary-search.md", self.paths("searching", 2))

    def test_several_words_prefer_exact_forms(self):
        self.assertNotEqual(self.paths("budget meeting", 1)[0], "clubs/drama-club.txt")

    def test_typo_next_to_a_real_word_is_fixed(self):
        res = self.eng.search("scholarsip amount")
        self.assertEqual(res["corrected"]["to"], "scholarship amount")
        self.assertEqual(res["results"][0]["path"], "mail/scholarship-confirmation.eml")
        self.assertIsNone(self.eng.search("scholarsip amount", correct=False)["corrected"])

    def test_symbol_words_are_not_corrected(self):
        self.assertIsNone(self.eng.search("c++")["corrected"])

    def test_exclusion_only_message(self):
        msg = self.eng.search("-recursion")["message"]
        self.assertIn("minus word", msg)

    def test_relevance_on_demo_folder(self):
        r = evaluate(self.eng)
        # Measured 38/41 when this test was written; it may only go up.
        self.assertGreaterEqual(r["hit_at_1"], 38, r["misses"])
        self.assertGreaterEqual(r["mrr"], 0.95)


class TokenTests(unittest.TestCase):
    def test_language_names(self):
        from kosh.text import tokenize
        self.assertEqual([t.term for t in tokenize("C++ and C# not c")], ["c++", "and", "c#", "not", "c"])


if __name__ == "__main__":
    unittest.main()
