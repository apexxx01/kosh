"""Web page and Word document extractors, plus the shared HTML-to-text helper."""
from __future__ import annotations

import codecs
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from typing import List, Optional, Tuple

from .model import EMPTY, SKIPPED, ExtractedDoc, Skip
from .reader import RawFile, decode_text
from .registry import extractors
from .text import first_line

# ---------------------------------------------------------------- HTML -> text

_SKIP_TAGS = frozenset(["script", "style", "noscript", "template", "svg", "head"])
_BLOCK_TAGS = frozenset(
    ["p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section",
     "article", "header", "footer", "pre", "blockquote", "table", "ul", "ol", "dl",
     "dt", "dd", "hr", "nav", "aside", "main", "form", "figure", "figcaption",
     "fieldset", "address", "details", "summary", "caption"]
)
_HEADINGS = frozenset(["h1", "h2", "h3", "h4", "h5", "h6"])
_CELL_TAGS = frozenset(["td", "th"])

_WS_RE = re.compile(r"\s+")
_SPACES_RE = re.compile(r"[ \t\x0b\x0c ]+")
_BLANKS_RE = re.compile(r"\n{3,}")
_TAG_FALLBACK_RE = re.compile(r"<[^>]*>")


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        HTMLParser.__init__(self, convert_charrefs=True)
        self.parts: List[str] = []
        self.skip: List[str] = []
        self.in_title = False
        self.title_parts: List[str] = []
        self.in_heading: Optional[str] = None
        self.heading_parts: List[str] = []
        self.heading: Optional[str] = None
        self.pre_depth = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if self.in_title and tag != "title":
            self.in_title = False  # unclosed <title>
        if "head" in self.skip and (tag == "body" or tag in _BLOCK_TAGS):
            self.skip = [t for t in self.skip if t != "head"]  # unclosed <head>
        if tag == "title":
            self.in_title = True
            return
        if tag in _SKIP_TAGS:
            self.skip.append(tag)
            return
        if self.skip:
            return
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")
        elif tag in _CELL_TAGS:
            self.parts.append("\t")
        if tag == "pre":
            self.pre_depth += 1
        if tag in _HEADINGS and self.heading is None:
            self.in_heading = tag
            self.heading_parts = []

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        # <br/>, <svg/> and friends: no content, so only the newline matters
        if tag in _SKIP_TAGS or tag == "title":
            return
        self.handle_starttag(tag, attrs)
        if tag == "pre" and self.pre_depth:
            self.pre_depth -= 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
            return
        if tag in _SKIP_TAGS:
            if tag in self.skip:
                while self.skip:
                    if self.skip.pop() == tag:
                        break
            return
        if self.skip:
            return
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "pre" and self.pre_depth:
            self.pre_depth -= 1
        if self.in_heading == tag:
            self.in_heading = None
            text = _WS_RE.sub(" ", "".join(self.heading_parts)).strip()
            self.heading = text or None

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
            return
        if self.skip:
            return
        if not self.pre_depth:
            data = _WS_RE.sub(" ", data)
        self.parts.append(data)
        if self.in_heading:
            self.heading_parts.append(data)


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = _SPACES_RE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _BLANKS_RE.sub("\n\n", text)
    return text.strip()


def html_to_text(html: str) -> Tuple[str, Optional[str]]:
    """HTML source -> (plain text, title). Never raises on malformed markup."""
    parser = _TextParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        # Pathological markup that the parser itself rejects: crude tag stripping.
        parser.parts = [_TAG_FALLBACK_RE.sub(" ", html)]
    text = _tidy("".join(parser.parts))
    title = _WS_RE.sub(" ", "".join(parser.title_parts)).strip() or parser.heading
    return text, title or None


# ------------------------------------------------------------------- web page

_META_CHARSET_RE = re.compile(rb"""charset\s*=\s*["']?\s*([A-Za-z0-9_.:\-]+)""", re.I)
_BOMS = (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")


def _declared_charset(data: bytes) -> Optional[str]:
    m = _META_CHARSET_RE.search(data[:2048])
    if not m:
        return None
    try:
        name = codecs.lookup(m.group(1).decode("ascii")).name
    except (LookupError, UnicodeError):
        return None
    return name


def _decode_html(data: bytes) -> Tuple[str, List[Tuple[str, str]]]:
    if not data.startswith(_BOMS):
        name = _declared_charset(data)
        if name and name not in ("utf-8", "ascii") and not name.startswith(("utf-16", "utf-32")):
            try:
                return data.decode(name), []
            except (UnicodeError, LookupError):
                pass
    return decode_text(data)


@extractors.register(".html", ".htm", label="Web page (.html)", kind="web")
def extract_html(path: str, raw: RawFile) -> List[ExtractedDoc]:
    text, warnings = _decode_html(raw.data)
    try:
        body, title = html_to_text(text)
    except Exception:
        raise Skip(SKIPPED, "corrupt", "HTML could not be parsed")
    if not body.strip():
        raise Skip(EMPTY, "whitespace_only")
    title = title or first_line(body)
    return [ExtractedDoc(text=body, title=title[:200] if title else None,
                         kind="web", warnings=warnings)]


# ----------------------------------------------------------------------- docx

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_W_P = "{%s}p" % _W_NS
_W_T = "{%s}t" % _W_NS
_W_TAB = "{%s}tab" % _W_NS
_W_BR = "{%s}br" % _W_NS
_W_CR = "{%s}cr" % _W_NS
_W_NBH = "{%s}noBreakHyphen" % _W_NS
_MAX_DOCUMENT_XML = 50 * 1024 * 1024


def _paragraph_text(p: "ET.Element") -> str:
    """Text of one paragraph; nested paragraphs (text boxes) are left to the caller."""
    out: List[str] = []
    stack = [iter(p)]
    while stack:
        try:
            el = next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        tag = el.tag
        if tag == _W_T:
            out.append(el.text or "")
        elif tag == _W_TAB:
            out.append("\t")
        elif tag == _W_BR or tag == _W_CR:
            out.append("\n")
        elif tag == _W_NBH:
            out.append("-")
        elif tag == _W_P:
            continue
        else:
            stack.append(iter(el))
    return "".join(out)


def _docx_title(zf: "zipfile.ZipFile") -> Optional[str]:
    try:
        info = zf.getinfo("docProps/core.xml")
        if info.file_size > 1024 * 1024:
            return None
        root = ET.fromstring(zf.read("docProps/core.xml"))
        el = root.find("{%s}title" % _DC_NS)
        if el is not None and el.text and el.text.strip():
            return _WS_RE.sub(" ", el.text).strip()[:200]
    except Exception:
        pass
    return None


@extractors.register(".docx", label="Word document (.docx)", kind="doc")
def extract_docx(path: str, raw: RawFile) -> List[ExtractedDoc]:
    try:
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw.data))
        except zipfile.BadZipFile:
            raise Skip(SKIPPED, "corrupt", "not a valid .docx (damaged zip)")
        with zf:
            try:
                info = zf.getinfo("word/document.xml")
            except KeyError:
                raise Skip(SKIPPED, "corrupt", "not a valid .docx (word/document.xml is missing)")
            if info.file_size > _MAX_DOCUMENT_XML:
                raise Skip(SKIPPED, "corrupt", "document too large")
            with zf.open(info) as fh:
                xml_bytes = fh.read(_MAX_DOCUMENT_XML + 1)  # real size, not the claimed one
            if len(xml_bytes) > _MAX_DOCUMENT_XML:
                raise Skip(SKIPPED, "corrupt", "document too large")
            try:
                root = ET.fromstring(xml_bytes)
            except ET.ParseError:
                raise Skip(SKIPPED, "corrupt", "word/document.xml is not valid XML")
            core_title = _docx_title(zf)
        paragraphs = [_paragraph_text(p) for p in root.iter(_W_P)]
    except Skip:
        raise
    except Exception as e:
        raise Skip(SKIPPED, "corrupt", "could not read .docx: " + type(e).__name__)

    text = "\n".join(paragraphs).replace("\x00", "")
    text = _BLANKS_RE.sub("\n\n", text)
    if not text.strip():
        raise Skip(EMPTY, "whitespace_only")
    title = core_title or first_line(text)
    return [ExtractedDoc(text=text.strip("\n"), title=title, kind="doc")]
