"""Round-2 crash-hunt findings, each reproduced first, then fixed; plus the Related-files feature."""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import engine_for, make_folder, row_for  # noqa: E402
from pdfgen import build, stream  # noqa: E402

from kosh import ext_pdf  # noqa: E402
from kosh.engine import Engine  # noqa: E402
from kosh.model import Skip  # noqa: E402
from kosh.text import tokenize  # noqa: E402

DEMO = Path(__file__).resolve().parents[1] / "src" / "kosh" / "demo" / "semester"


def _page(content: bytes, res: bytes = b"/Font << /F1 5 0 R >>", extra=None) -> bytes:
    objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            3: b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << " + res + b" >> >>",
            4: stream(content), 5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    objs.update(extra or {})
    return build(objs, 1)


class LinearTokenizerTests(unittest.TestCase):
    """A long rule of dashes, dotted leaders or a digit run used to take seconds to minutes."""

    def test_long_runs_are_linear(self):
        for text in ("-" * 1_000_000, "." * 500_000, "a." * 250_000, "1" * 500_000, "deadbeef-1234-" * 40_000):
            t = time.time()
            list(tokenize(text))
            self.assertLess(time.time() - t, 1.5, text[:12])

    def test_emails_numbers_and_languages_still_tokenize(self):
        got = [t.surface for t in tokenize("mail user.name+tag@mail.example.co.in at 10:30 on 2024-01-05, pay 1,200 for C++ and C#")]
        for want in ("user.name+tag@mail.example.co.in", "10:30", "2024-01-05", "1,200", "c++", "c#"):
            self.assertIn(want, got)

    def test_folder_with_a_giant_rule_stays_searchable(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_folder(tmp, {"rule.txt": "header\n" + "-" * 300_000 + "\nfooter words", "ok.txt": "plain note"})
            t = time.time()
            eng = engine_for(tmp)
            self.assertLess(time.time() - t, 3)
            self.assertEqual(eng.search("footer")["total"], 1)


class PdfBudgetTests(unittest.TestCase):
    def setUp(self):
        self._budget = ext_pdf.BUDGET_S
        ext_pdf.BUDGET_S = 0.5          # keep the suite fast; production uses 3 s

    def tearDown(self):
        ext_pdf.BUDGET_S = self._budget

    def _timed(self, data: bytes, limit: float = 2.0):
        t = time.time()
        try:
            out = ext_pdf.pdf_text(data)
        except Skip as e:
            out = e
        self.assertLess(time.time() - t, limit)
        return out

    def test_digit_runs_and_unterminated_objects_are_fast(self):
        for data in (b"%PDF-1.4\n" + b"4" * 5_000_000, b"%PDF-1.4\n" + b"1 0 obj <<" * 5000,
                     b"%PDF-1.4\n" + b"1 0 obj [" * 5000, b"%PDF-1.4\n" + b"1 0 obj (" * 5000):
            self.assertIsInstance(self._timed(data), Skip)

    def test_form_fan_out_hits_the_budget(self):
        fan = {6: stream(b"/X1 Do " * 20, extra=b"/Type /XObject /Subtype /Form /BBox [0 0 1 1] "
                                                b"/Resources << /XObject << /X1 6 0 R >> >> ")}
        out = self._timed(_page(b"/X1 Do", res=b"/XObject << /X1 6 0 R >>", extra=fan))
        self.assertIsInstance(out, Skip)
        self.assertIn("too complex", str(out))

    def test_giant_width_and_unicode_maps_hit_the_budget(self):
        W = b"[" + b"0 65000 500 " * 100_000 + b"]"
        cid = {5: b"<< /Type /Font /Subtype /Type0 /BaseFont /X /Encoding /Identity-H /DescendantFonts [7 0 R] >>",
               7: b"<< /Type /Font /Subtype /CIDFontType2 /W " + W + b" >>"}
        self.assertIsInstance(self._timed(_page(b"BT /F1 12 Tf (ab) Tj ET", extra=cid)), Skip)
        cmap = (b"begincmap 1 begincodespacerange <0000> <FFFF> endcodespacerange beginbfrange "
                + b"<0000> <FFFF> <0041>\n" * 100_000 + b"endbfrange endcmap")
        tu = {5: b"<< /Type /Font /Subtype /Type0 /BaseFont /X /Encoding /Identity-H /ToUnicode 8 0 R >>", 8: stream(cmap)}
        self.assertIsInstance(self._timed(_page(b"BT /F1 12 Tf <0001> Tj ET", extra=tu), 3.0), Skip)

    def test_one_slow_pdf_does_not_block_the_folder(self):
        fan = {6: stream(b"/X1 Do " * 20, extra=b"/Type /XObject /Subtype /Form /BBox [0 0 1 1] "
                                                b"/Resources << /XObject << /X1 6 0 R >> >> ")}
        with tempfile.TemporaryDirectory() as tmp:
            make_folder(tmp, {"bomb.pdf": _page(b"/X1 Do", res=b"/XObject << /X1 6 0 R >>", extra=fan),
                              "ok.txt": "a normal note"})
            eng = engine_for(tmp)
            self.assertEqual(eng.search("normal")["total"], 1)
            self.assertEqual(row_for(eng, "bomb.pdf")["status"], "skipped")


class SurrogateTests(unittest.TestCase):
    """A PDF whose glyph names map to lone surrogates used to make saving the index fail for the whole folder."""

    def test_folder_with_surrogate_glyphs_saves_and_searches(self):
        sur = {5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << /Differences [1 /uniD800 /uniDC00] >> >>"}
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as home:
            make_folder(root, {"weird.pdf": _page(b"BT /F1 12 Tf (\\001\\002 survivor words) Tj ET", extra=sur),
                               "ok.txt": "another note"})
            eng = Engine(root, index_dir=home)
            eng.refresh()                                    # saves the index to disk: used to raise UnicodeEncodeError
            self.assertIsNone(eng.persist_error)
            self.assertEqual(eng.search("survivor")["total"], 1)
            self.assertEqual(eng.search("another")["total"], 1)


class RelatedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng = Engine(str(DEMO), persist=False)
        cls.eng.refresh()

    def _source(self, q, i=0):
        return self.eng.search(q)["results"][i]

    def test_related_files_share_distinctive_words(self):
        src = self._source("hostel fee")
        rel = self.eng.related(src["id"])
        self.assertTrue(rel["terms"])
        self.assertTrue(rel["results"])
        ids = [r["id"] for r in rel["results"]]
        self.assertNotIn(src["id"], ids)                      # never related to itself
        for r in rel["results"]:
            self.assertGreaterEqual(r["shared_count"], 2)     # one shared word is a coincidence
            self.assertTrue(0 < r["similarity"] <= 1)
        scores = [r["score"] for r in rel["results"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertTrue(any("fee" in r["shared"] or "payment" in r["shared"] for r in rel["results"]))

    def test_lecture_finds_other_lectures(self):
        src = self._source("binary search", 1)
        titles = [r["title"] for r in self.eng.related(src["id"])["results"][:3]]
        self.assertTrue(any("DSA" in t or "Lab" in t for t in titles), titles)

    def test_unknown_document(self):
        self.assertIsNone(self.eng.related(10 ** 9))

    def test_folder_overview_topics_and_latest(self):
        o = self.eng.overview()
        words = [t["term"] for t in o["topics"]]
        self.assertTrue(words)
        for w in ("the", "and", "every", "keep"):                  # stopwords and filler never lead
            self.assertNotIn(w, words[:10])
        self.assertTrue(any(w in words for w in ("recursion", "hostel", "docker", "scholarship")), words)
        dates = [r["date"] for r in o["recent"]]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertIs(self.eng.overview(), o)                       # cached until the index changes

    def test_deterministic(self):
        src = self._source("internship")
        self.assertEqual(self.eng.related(src["id"])["results"], self.eng.related(src["id"])["results"])


if __name__ == "__main__":
    unittest.main()
