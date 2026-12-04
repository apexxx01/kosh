"""Excel (.xlsx) and PowerPoint (.pptx) readers, standard library only.

Both formats are zip files of XML, like .docx. Every part is read with a hard size cap (the real
bytes, not the size the zip claims), so a zip bomb or a huge sheet ends as a Health Report row.
"""
from __future__ import annotations

import io
import os
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from typing import Dict, List, Optional

from .model import EMPTY, SKIPPED, ExtractedDoc, Skip
from .reader import RawFile
from .registry import extractors

_MAX_PART = 50 * 1024 * 1024          # one XML part
_MAX_TOTAL = 120 * 1024 * 1024        # all parts of one file together
_MAX_CELLS = 2_000_000
_BLANKS_RE = re.compile(r"\n{3,}")
_WS_RE = re.compile(r"\s+")

_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
_DC_TITLE = "{http://purl.org/dc/elements/1.1/}title"


class _Zip:
    """A zip with a shared byte budget, so many medium parts can't add up to a bomb."""

    def __init__(self, raw: RawFile, what: str):
        self.what = what
        try:
            self.zf = zipfile.ZipFile(io.BytesIO(raw.data))
        except zipfile.BadZipFile:
            raise Skip(SKIPPED, "corrupt", f"not a valid {what} (damaged zip)")
        self.budget = _MAX_TOTAL

    def has(self, name: str) -> bool:
        try:
            self.zf.getinfo(name)
            return True
        except KeyError:
            return False

    def xml(self, name: str) -> Optional[ET.Element]:
        try:
            info = self.zf.getinfo(name)
        except KeyError:
            return None
        if info.file_size > _MAX_PART or info.file_size > self.budget:
            raise Skip(SKIPPED, "corrupt", f"{self.what} too large ({name})")
        with self.zf.open(info) as fh:
            data = fh.read(min(_MAX_PART, self.budget) + 1)
        if len(data) > min(_MAX_PART, self.budget):
            raise Skip(SKIPPED, "corrupt", f"{self.what} too large ({name})")
        self.budget -= len(data)
        try:
            return ET.fromstring(data)
        except ET.ParseError:
            raise Skip(SKIPPED, "corrupt", f"{name} is not valid XML")

    def rels(self, part: str) -> Dict[str, str]:
        """Relationship id -> target path (resolved against the part's folder)."""
        folder, base = posixpath.split(part)
        root = self.xml(posixpath.join(folder, "_rels", base + ".rels"))
        out: Dict[str, str] = {}
        if root is None:
            return out
        for rel in root.iter(_REL):
            rid, target = rel.get("Id"), rel.get("Target") or ""
            if not rid or not target or rel.get("TargetMode") == "External":
                continue
            path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
            out[rid] = path
        return out

    def title(self) -> Optional[str]:
        try:
            root = self.xml("docProps/core.xml")
        except Skip:
            return None
        el = root.find(_DC_TITLE) if root is not None else None
        if el is not None and el.text and el.text.strip():
            return _WS_RE.sub(" ", el.text).strip()[:200]
        return None


def _stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


def _finish(text: str, title: str, kind: str = "doc") -> List[ExtractedDoc]:
    text = _BLANKS_RE.sub("\n\n", text.replace("\x00", "")).strip("\n")
    if not text.strip():
        raise Skip(EMPTY, "whitespace_only")
    return [ExtractedDoc(text=text, title=title, kind=kind)]


# ---------------------------------------------------------------- Excel

def _shared_strings(z: _Zip, target: Optional[str]) -> List[str]:
    root = z.xml(target or "xl/sharedStrings.xml")
    if root is None:
        return []
    out = []
    for si in root.iter(_S + "si"):
        # plain text is si/t, rich text is si/r/t; phonetic hints (si/rPh/t) are skipped
        parts = [t.text or "" for t in si.findall(_S + "t")]
        parts += [t.text or "" for r in si.findall(_S + "r") for t in r.findall(_S + "t")]
        out.append("".join(parts))
    return out


def _cell_text(c: ET.Element, shared: List[str]) -> str:
    t = c.get("t")
    if t == "inlineStr":
        return "".join(x.text or "" for x in c.iter(_S + "t"))
    v = c.find(_S + "v")
    if v is None or v.text is None:
        return ""
    if t == "s":
        try:
            return shared[int(v.text)]
        except (ValueError, IndexError):
            return ""
    if t == "b":
        return "TRUE" if v.text.strip() == "1" else "FALSE"
    return v.text


@extractors.register(".xlsx", ".xlsm", label="Excel workbook (.xlsx)", kind="doc")
def extract_xlsx(path: str, raw: RawFile) -> List[ExtractedDoc]:
    try:
        z = _Zip(raw, ".xlsx")
        with z.zf:
            book = z.xml("xl/workbook.xml")
            if book is None:
                raise Skip(SKIPPED, "corrupt", "not a valid .xlsx (xl/workbook.xml is missing)")
            rels = z.rels("xl/workbook.xml")
            ss_target = None
            for rid, target in rels.items():
                if target.endswith("sharedStrings.xml"):
                    ss_target = target
            shared = _shared_strings(z, ss_target)
            lines: List[str] = []
            cells = 0
            for sheet in book.iter(_S + "sheet"):
                name = sheet.get("name") or "Sheet"
                target = rels.get(sheet.get(_R_ID) or "")
                root = z.xml(target) if target else None
                if root is None:
                    continue
                lines.append(f"Sheet: {name}")
                for row in root.iter(_S + "row"):
                    vals = []
                    for c in row.iter(_S + "c"):
                        cells += 1
                        if cells > _MAX_CELLS:
                            raise Skip(SKIPPED, "corrupt", "workbook too large (over 2 million cells)")
                        s = _cell_text(c, shared).strip()
                        if s:
                            vals.append(_WS_RE.sub(" ", s))
                    if vals:
                        lines.append(" | ".join(vals))
                lines.append("")
            title = z.title()
    except Skip:
        raise
    except Exception as e:
        raise Skip(SKIPPED, "corrupt", "could not read .xlsx: " + type(e).__name__)
    return _finish("\n".join(lines), title or _stem(path))


# ---------------------------------------------------------------- PowerPoint

def _slide_lines(root: ET.Element) -> List[str]:
    out = []
    for p in root.iter(_A + "p"):
        s = "".join((t.text or "") if t.tag == _A + "t" else "\n"
                    for t in p.iter() if t.tag in (_A + "t", _A + "br"))
        s = s.strip()
        if s:
            out.append(s)
    return out


@extractors.register(".pptx", label="PowerPoint deck (.pptx)", kind="doc")
def extract_pptx(path: str, raw: RawFile) -> List[ExtractedDoc]:
    try:
        z = _Zip(raw, ".pptx")
        with z.zf:
            pres = z.xml("ppt/presentation.xml")
            if pres is None:
                raise Skip(SKIPPED, "corrupt", "not a valid .pptx (ppt/presentation.xml is missing)")
            rels = z.rels("ppt/presentation.xml")
            order = [rels.get(s.get(_R_ID) or "") for s in pres.iter(_P + "sldId")]
            order = [t for t in order if t]
            lines: List[str] = []
            first = None
            for n, target in enumerate(order, 1):
                root = z.xml(target)
                if root is None:
                    continue
                body = _slide_lines(root)
                notes_target = next((t for t in z.rels(target).values() if "notesSlide" in t), None)
                notes = _slide_lines(z.xml(notes_target)) if notes_target and z.has(notes_target) else []
                notes = [x for x in notes if not x.isdigit()]   # the slide-number placeholder
                if first is None and body:
                    first = body[0]
                lines.append(f"Slide {n}")
                lines.extend(body)
                if notes:
                    lines.append("Notes: " + " ".join(notes))
                lines.append("")
            title = z.title()
    except Skip:
        raise
    except Exception as e:
        raise Skip(SKIPPED, "corrupt", "could not read .pptx: " + type(e).__name__)
    return _finish("\n".join(lines), title or (first[:200] if first else _stem(path)))
