"""Excel and PowerPoint readers: real Numbers/Keynote exports, structure, and hostile files.
Also: an index built without a plug-in is not reused once the plug-in is loaded."""
from __future__ import annotations

import io
import os
import sys
import tempfile
import time
import unittest
import warnings
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import engine_for, make_folder, row_for  # noqa: E402

from kosh.engine import Engine  # noqa: E402
from kosh.ext_ooxml import extract_pptx, extract_xlsx  # noqa: E402
from kosh.reader import read_bytes  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "ooxml"
ROOT = Path(__file__).resolve().parents[1]

S_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def _zip(parts: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


def _xlsx(rows_xml: str, shared: str = "", sheet_name: str = "Data") -> bytes:
    parts = {
        "xl/workbook.xml": f'<workbook xmlns="{S_NS}" xmlns:r="{R_NS}"><sheets>'
                           f'<sheet name="{sheet_name}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PKG}">'
                                      f'<Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
                                      f'<Relationship Id="rId2" Target="sharedStrings.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{S_NS}"><sheetData>{rows_xml}</sheetData></worksheet>',
    }
    if shared:
        parts["xl/sharedStrings.xml"] = f'<sst xmlns="{S_NS}">{shared}</sst>'
    return _zip(parts)


def _extract(fn, data: bytes, name: str):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp, name)
        p.write_bytes(data)
        return fn(str(p), read_bytes(str(p), 10 ** 9))


class RealExportTests(unittest.TestCase):
    def test_numbers_workbook(self):
        f = str(FIX / "numbers-fee-ledger.xlsx")
        doc = extract_xlsx(f, read_bytes(f, 10 ** 8))[0]
        self.assertIn("Sheet: Fee ledger", doc.text)
        self.assertIn("Sharma & Associates | Statutory audit | 40000", doc.text)
        self.assertIn("GST reconciliation", doc.text)

    def test_keynote_deck_in_slide_order_with_notes(self):
        f = str(FIX / "keynote-client-update.pptx")
        doc = extract_pptx(f, read_bytes(f, 10 ** 8))[0]
        self.assertEqual(doc.title, "Quarterly client update")
        text = doc.text
        self.assertLess(text.index("Slide 1"), text.index("Slide 2"))
        self.assertIn("Notes: Mention the depreciation schedule change", text)
        self.assertIn("Advance tax instalment due 15 December", text)

    def test_demo_workbook_is_searchable(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = ROOT / "src" / "kosh" / "demo" / "semester" / "personal" / "attendance-tracker.xlsx"
            Path(tmp, "attendance.xlsx").write_bytes(src.read_bytes())
            Path(tmp, "other.txt").write_text("nothing about classes here")
            eng = engine_for(tmp)
            r = eng.search("condonation attendance")
            self.assertEqual(r["results"][0]["path"], "attendance.xlsx")
            self.assertEqual(row_for(eng, "attendance.xlsx")["status"], "indexed")


class StructureTests(unittest.TestCase):
    def test_shared_inline_bool_and_rich_text(self):
        shared = ('<si><t>Invoice</t></si>'
                  '<si><r><t>Rich </t></r><r><t>text</t></r><rPh><t>PHONETIC</t></rPh></si>')
        rows = ('<row><c t="s"><v>0</v></c><c t="s"><v>1</v></c><c t="b"><v>1</v></c>'
                '<c t="inlineStr"><is><t>inline words</t></is></c><c><v>48250</v></c></row>'
                '<row><c t="s"><v>99</v></c></row>')                 # a bad index is just blank
        doc = _extract(extract_xlsx, _xlsx(rows, shared), "a.xlsx")[0]
        self.assertIn("Invoice | Rich text | TRUE | inline words | 48250", doc.text)
        self.assertNotIn("PHONETIC", doc.text)

    def test_empty_workbook_is_reported_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_folder(tmp, {"blank.xlsx": _zip({"xl/workbook.xml": f'<workbook xmlns="{S_NS}"><sheets/></workbook>'}),
                              "ok.txt": "fine"})
            self.assertEqual(row_for(engine_for(tmp), "blank.xlsx")["status"], "empty")


class HostileTests(unittest.TestCase):
    def _row(self, name: str, data: bytes):
        with tempfile.TemporaryDirectory() as tmp:
            make_folder(tmp, {name: data, "ok.txt": "a normal note"})
            eng = engine_for(tmp)
            self.assertEqual(eng.search("normal")["total"], 1)
            return row_for(eng, name)

    def test_not_a_zip(self):
        for name in ("x.xlsx", "x.pptx"):
            row = self._row(name, b"plain text wearing a costume")
            self.assertEqual((row["status"], row["code"]), ("skipped", "corrupt"), name)

    def test_missing_main_part(self):
        for name in ("x.xlsx", "x.pptx"):
            row = self._row(name, _zip({"hello.txt": "hi"}))
            self.assertEqual(row["status"], "skipped", name)

    def test_broken_xml_and_bad_relationships(self):
        row = self._row("x.xlsx", _zip({"xl/workbook.xml": "<workbook><sheets><sheet"}))
        self.assertEqual(row["status"], "skipped")
        bad_rel = _xlsx("<row/>").replace(b"worksheets/sheet1.xml", b"../../../etc/passwd")
        self.assertIn(self._row("y.xlsx", bad_rel)["status"], ("empty", "skipped"))

    def test_zip_bomb_part_is_refused_quickly(self):
        bomb = b"<worksheet>" + b" " * (60 * 1024 * 1024) + b"</worksheet>"
        data = _xlsx("<row/>")
        buf = io.BytesIO(data)
        with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED) as z, warnings.catch_warnings():
            warnings.simplefilter("ignore")
            z.writestr("xl/worksheets/sheet1.xml", bomb)     # duplicate name: the reader sees the big one
        t = time.time()
        row = self._row("bomb.xlsx", buf.getvalue())
        self.assertEqual(row["status"], "skipped")
        self.assertLess(time.time() - t, 10)


class PluginCacheTests(unittest.TestCase):
    """A saved index built without a plug-in must be rebuilt once the plug-in is loaded."""

    def test_loading_a_reader_invalidates_the_saved_index(self):
        from kosh.plugins import load_plugin
        from kosh.registry import extractors
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as home, \
                tempfile.TemporaryDirectory() as plug:
            Path(root, "memo.zzq").write_text("{\\zzq raw markup} hello flamingo")
            eng = Engine(root, index_dir=home)
            eng.refresh()
            self.assertEqual(eng.search("protocol")["total"], 0)       # read as plain text, no plug-in yet
            p = Path(plug, "zzq.py")
            p.write_text("from kosh.registry import extractors\nfrom kosh.model import ExtractedDoc\n"
                         "@extractors.register('.zzq', label='zzq', kind='note')\n"
                         "def zzq(path, raw):\n    return [ExtractedDoc(text='hello flamingo protocol')]\n")
            try:
                load_plugin(str(p))
                eng2 = Engine(root, index_dir=home)
                eng2.refresh()
                self.assertTrue(any("plug-ins; rebuilt" in n for n in eng2.notes), eng2.notes)
                self.assertEqual(eng2.search("protocol")["total"], 1)
            finally:
                extractors._items.pop(".zzq", None)
                extractors._meta.pop(".zzq", None)


if __name__ == "__main__":
    unittest.main()
