"""The built-in PDF reader: real generator output, every structure we claim, and hostile files."""
from __future__ import annotations

import random
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import engine_for, make_folder, row_for  # noqa: E402
from pdfgen import build, stream, text_pdf  # noqa: E402

from kosh.ext_pdf import MAX_INFLATE, pdf_text  # noqa: E402
from kosh.model import Skip  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "pdf"
DEMO_PDF = Path(__file__).resolve().parents[1] / "src" / "kosh" / "demo" / "semester" / "docs" / "exam-timetable.pdf"


class RealGeneratorTests(unittest.TestCase):
    """PDFs made by Chrome's Save as PDF (Skia) and macOS Print to PDF (Quartz)."""

    def test_chrome_invoice_reads_like_the_page(self):
        text = "\n".join(pdf_text((FIX / "chrome-invoice.pdf").read_bytes()))
        self.assertIn("Tax Invoice INV-2025-0417", text)              # kerned "T" + "ax" joined
        self.assertIn("Sharma & Associates, Chartered Accountants", text)
        self.assertIn("Amount payable: ₹48,250 (including 18% GST).", text)
        self.assertIn("Café Résumé naïve", text)                       # 2-byte font via ToUnicode
        self.assertIn("Statutory audit ₹40,000", text)                 # table cells keep a gap

    def test_macos_print_letter(self):
        text = "\n".join(pdf_text((FIX / "macos-print-letter.pdf").read_bytes()))
        self.assertIn("Engagement letter for statutory audit", text)
        self.assertIn("bank reconciliation", text)

    def test_demo_timetable_is_searchable(self):
        text = "\n".join(pdf_text(DEMO_PDF.read_bytes()))
        self.assertIn("Semester 3 Timetable", text)
        self.assertIn("10 December 10:00 to 13:00 Discrete Mathematics Hall B", text)
        self.assertIn("scientific calculators", text)                  # fi ligature expanded
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "exam-timetable.pdf").write_bytes(DEMO_PDF.read_bytes())
            Path(tmp, "notes.txt").write_text("a note about something else")
            eng = engine_for(tmp)
            r = eng.search("calculators physics exam")
            self.assertEqual(r["results"][0]["path"], "exam-timetable.pdf")
            self.assertEqual(row_for(eng, "exam-timetable.pdf")["status"], "indexed")


class StructureTests(unittest.TestCase):
    def test_pages_in_order_and_filters(self):
        for filt in ("flate", "a85", "none"):
            pages = pdf_text(text_pdf([["first page alpha"], ["second page beta"], ["third gamma"]], filt=filt))
            self.assertEqual([p.split()[0] for p in pages], ["first", "second", "third"], filt)

    def test_object_order_does_not_matter(self):
        self.assertIn("hello order", pdf_text(text_pdf([["hello order"]], reverse_objects=True))[0])

    def test_lines_and_escapes(self):
        t = pdf_text(text_pdf([["line one (with parens)", "back\\slash line", "ünïcödé café"]]))[0]
        self.assertEqual(t.splitlines(), ["line one (with parens)", "back\\slash line", "ünïcödé café"])

    def test_two_byte_font_with_tounicode(self):
        cmap = (b"/CIDInit /ProcSet findresource begin begincmap 1 begincodespacerange <0000> <FFFF> "
                b"endcodespacerange 2 beginbfchar <0001> <0048> <0002> <0069> endbfchar "
                b"1 beginbfrange <0010> <0012> <0061> endbfrange endcmap end")
        content = b"BT /F1 12 Tf 72 720 Td <000100020003> Tj ET BT /F1 12 Tf 72 700 Td <001000110012> Tj ET"
        objs = {
            1: b"<< /Type /Catalog /Pages 2 0 R >>",
            2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            3: b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            4: stream(content),
            5: b"<< /Type /Font /Subtype /Type0 /BaseFont /X /Encoding /Identity-H /ToUnicode 6 0 R >>",
            6: stream(cmap),
        }
        self.assertEqual(pdf_text(build(objs, 1))[0].splitlines(), ["Hi", "abc"])

    def test_differences_encoding(self):
        enc = b"<< /Type /Encoding /BaseEncoding /WinAnsiEncoding /Differences [65 /rupee /uni20AC] >>"
        pages = pdf_text(text_pdf([["A100 and B5"]], encoding=enc))
        self.assertIn("₹100 and €5", pages[0])

    def test_compressed_object_streams(self):
        """PDF 1.5+: catalog, pages and fonts packed inside an ObjStm."""
        inner = [
            (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
            (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
            (3, b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"),
            (5, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
        ]
        head, body = b"", b""
        for num, obj in inner:
            head += b"%d %d " % (num, len(body))
            body += obj + b"\n"
        data = zlib.compress(head + body)
        objs = {
            4: stream(b"BT /F1 12 Tf 72 720 Td (packed objects work) Tj ET"),
            6: b"<< /Type /ObjStm /N %d /First %d /Length %d /Filter /FlateDecode >>\nstream\n" %
               (len(inner), len(head), len(data)) + data + b"\nendstream",
        }
        raw = build(objs, 1, version=b"1.5")
        self.assertIn("packed objects work", pdf_text(raw)[0])

    def test_form_xobject_text(self):
        objs = {
            1: b"<< /Type /Catalog /Pages 2 0 R >>",
            2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            3: b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /XObject << /X1 6 0 R >> "
               b"/Font << /F1 5 0 R >> >> >>",
            4: stream(b"q /X1 Do Q"),
            5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            6: stream(b"BT /F1 12 Tf 10 10 Td (letterhead text) Tj ET",
                      extra=b"/Type /XObject /Subtype /Form /BBox [0 0 100 100] /Resources << /Font << /F1 5 0 R >> >> "),
        }
        self.assertIn("letterhead text", pdf_text(build(objs, 1))[0])


class HostileTests(unittest.TestCase):
    """Every damaged or adversarial PDF ends as text or a Health Report row: never a crash or a hang."""

    def _row(self, data: bytes, name: str = "x.pdf"):
        with tempfile.TemporaryDirectory() as tmp:
            make_folder(tmp, {name: data, "ok.txt": "a normal note about pdfs"})
            eng = engine_for(tmp)
            self.assertEqual(eng.search("normal")["total"], 1)
            return row_for(eng, name)

    def test_encrypted(self):
        row = self._row(text_pdf([["secret"]], extra_trailer=b"/Encrypt 9 0 R "))
        self.assertEqual((row["status"], row["code"]), ("skipped", "encrypted"))

    def test_scanned_pages_have_no_text_layer(self):
        objs = {
            1: b"<< /Type /Catalog /Pages 2 0 R >>",
            2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            3: b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /XObject << /Im1 5 0 R >> >> >>",
            4: stream(b"q 600 0 0 800 0 0 cm /Im1 Do Q"),
            5: stream(b"\xff" * 64, filt="none", extra=b"/Type /XObject /Subtype /Image /Width 8 /Height 8 "
                                                   b"/ColorSpace /DeviceGray /BitsPerComponent 8 "),
        }
        row = self._row(build(objs, 1))
        self.assertEqual((row["status"], row["code"]), ("skipped", "no_text_layer"))

    def test_named_pdf_but_not_a_pdf(self):
        row = self._row(b"just some text pretending")
        self.assertEqual(row["status"], "skipped")

    def test_truncated_halfway(self):
        full = text_pdf([["page one words"], ["page two words"]])
        for cut in (len(full) // 4, len(full) // 2, len(full) - 30):
            row = self._row(full[:cut])
            self.assertIn(row["status"], ("indexed", "warning", "skipped", "empty"))

    def test_zip_bomb_is_refused(self):
        bomb = zlib.compress(b"\0" * (MAX_INFLATE + 1024 * 1024), 9)
        objs = {
            1: b"<< /Type /Catalog /Pages 2 0 R >>",
            2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            3: b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>",
            4: b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(bomb) + bomb + b"\nendstream",
        }
        t = time.time()
        row = self._row(build(objs, 1))
        self.assertEqual(row["status"], "skipped")
        self.assertLess(time.time() - t, 10)

    def test_page_tree_cycle_and_deep_nesting(self):
        objs = {
            1: b"<< /Type /Catalog /Pages 2 0 R >>",
            2: b"<< /Type /Pages /Kids [2 0 R 3 0 R] /Count 1 >>",     # points at itself
            3: b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            4: stream(b"BT /F1 12 Tf 72 720 Td (survived the loop) Tj " + b"[" * 50000 + b"] ET"),
            5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            6: b"[" * 50000,
        }
        t = time.time()
        pages = pdf_text(build(objs, 1))
        self.assertIn("survived the loop", pages[0])
        self.assertLess(time.time() - t, 5)

    def test_random_corruption_never_escapes(self):
        """400 seeded mutations of a valid PDF: only text or Skip, each well under a second."""
        base = text_pdf([["the quick brown fox"], ["jumps over the lazy dog"]], filt="none")
        rng = random.Random(1234)
        worst = 0.0
        for _ in range(400):
            data = bytearray(base)
            for _ in range(rng.randint(1, 12)):
                op = rng.random()
                i = rng.randrange(len(data))
                if op < 0.5:
                    data[i] = rng.randrange(256)
                elif op < 0.75:
                    del data[i:i + rng.randint(1, 40)]
                else:
                    data[i:i] = bytes(rng.choice(b"()<>[]{}/%\\ 0123456789RobjTJf") for _ in range(rng.randint(1, 20)))
            t = time.time()
            try:
                pdf_text(bytes(data))
            except Skip:
                pass
            worst = max(worst, time.time() - t)
        self.assertLess(worst, 1.0)


if __name__ == "__main__":
    unittest.main()
