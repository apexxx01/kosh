"""PDF text, read with the standard library only (zlib + re). No install needed.

What it handles: the PDFs offices actually produce (Word, Google Docs, Chrome "Save as PDF",
macOS Print to PDF, invoices and statements from billing software):
  * compressed streams (Flate, ASCII85, ASCIIHex) and compressed object streams (PDF 1.5+)
  * the page tree, so text comes out in page order
  * fonts with a ToUnicode map (1- and 2-byte codes), WinAnsi/MacRoman encodings and /Differences
  * text inside form XObjects, line breaks from text positioning, spacing from TJ kerning gaps

What it reports instead of guessing (each becomes a plain-English Health Report row):
  * encrypted PDFs, scanned PDFs with no text layer, damaged files

If the optional pypdf package is installed it is used as a second opinion when this reader finds
no text, so installing it can only help.
"""
from __future__ import annotations

import base64
import re
import threading
import time
import zlib
from typing import Dict, List, Optional, Tuple

from .model import EMPTY, SKIPPED, ExtractedDoc, Skip
from .registry import extractors
from .text import first_line

MAX_INFLATE = 64 * 1024 * 1024     # total decompressed bytes per PDF (zip-bomb guard)
MAX_DEPTH = 32                     # page tree / form nesting guard

_OBJ_RE = re.compile(rb"(?<!\d)(\d{1,10})\s+(\d{1,5})\s+obj\b")    # anchored + capped: linear on digit runs
_REF_RE = re.compile(rb"(?<!\d)(\d{1,10})\s+(\d{1,5})\s+R\b")

# A work budget per PDF: a crafted file (huge fan-out, giant maps) stops after BUDGET_S seconds and
# becomes a Health Report row; the rest of the folder is indexed normally.
BUDGET_S = 3.0
_BUDGET = threading.local()


class _TooComplex(Exception):
    pass


def _tick() -> None:
    dl = getattr(_BUDGET, "deadline", None)
    if dl is not None and time.monotonic() > dl:
        raise _TooComplex()
_WS = b" \t\r\n\f\x00"
_DELIM = b"()<>[]{}/%"


class _Ref(tuple):
    """An indirect reference 'n g R'."""


class _Name(str):
    """A PDF name (/Font), kept distinct from strings."""


class _Op(str):
    """A content-stream operator (Tj, TJ, Tf ...)."""


# ----------------------------------------------------------------------------- lexer / parser
class _Lexer:
    MAX_NEST = 48   # arrays/dicts deeper than this are flattened, so hostile nesting can't recurse

    def __init__(self, data: bytes, pos: int = 0, end: Optional[int] = None) -> None:
        self.d = data
        self.i = pos
        self.n = len(data) if end is None else min(end, len(data))   # never lex past the next object
        self.depth = 0

    def skip_ws(self) -> None:
        d, n = self.d, self.n
        while self.i < n:
            c = d[self.i]
            if c in _WS:
                self.i += 1
            elif c == 0x25:  # % comment
                j = d.find(b"\n", self.i)
                self.i = n if j < 0 else j + 1
            else:
                break

    def literal(self) -> bytes:
        d, out, depth = self.d, bytearray(), 1
        self.i += 1
        while self.i < self.n:
            c = d[self.i]
            self.i += 1
            if c == 0x5C:  # backslash
                if self.i >= self.n:
                    break
                e = d[self.i]
                self.i += 1
                if e in b"nrtbf":
                    out += {0x6E: b"\n", 0x72: b"\r", 0x74: b"\t", 0x62: b"\b", 0x66: b"\f"}[e]
                elif 0x30 <= e <= 0x37:
                    num = e - 0x30
                    for _ in range(2):
                        if self.i < self.n and 0x30 <= d[self.i] <= 0x37:
                            num = num * 8 + d[self.i] - 0x30
                            self.i += 1
                    out.append(num & 0xFF)
                elif e in b"\r\n":
                    if e == 0x0D and self.i < self.n and d[self.i] == 0x0A:
                        self.i += 1
                else:
                    out.append(e)
            elif c == 0x28:
                depth += 1
                out.append(c)
            elif c == 0x29:
                depth -= 1
                if depth == 0:
                    break
                out.append(c)
            else:
                out.append(c)
        return bytes(out)

    def hexstr(self) -> bytes:
        j = self.d.find(b">", self.i)
        j = self.n if j < 0 else j
        raw = re.sub(rb"[^0-9A-Fa-f]", b"", self.d[self.i + 1:j])
        self.i = j + 1
        if len(raw) % 2:
            raw += b"0"
        return bytes.fromhex(raw.decode("ascii"))

    def token(self):
        """Next object or operator, or None at the end. Raises nothing on junk: skips it."""
        d = self.d
        while True:   # stray closing delimiters in damaged files: skip them (a loop, never recursion)
            self.skip_ws()
            if self.i >= self.n:
                return None
            c = d[self.i]
            if c in b"]>)}":
                self.i += 1
                continue
            break
        if c == 0x28:
            return self.literal()
        if c == 0x3C:
            if d[self.i + 1:self.i + 2] == b"<":
                self.i += 2
                if self.depth >= self.MAX_NEST:
                    return {}
                self.depth += 1
                try:
                    return self.dict_body()
                finally:
                    self.depth -= 1
            return self.hexstr()
        if c == 0x5B:
            self.i += 1
            if self.depth >= self.MAX_NEST:
                return []
            self.depth += 1
            try:
                return self._array()
            finally:
                self.depth -= 1
        return self._atom(c)

    def _array(self) -> list:
        d = self.d
        arr = []
        while True:
            self.skip_ws()
            if self.i >= self.n:
                return arr
            if d[self.i] == 0x5D:
                self.i += 1
                return arr
            t = self.token()
            if t is None:
                return arr
            arr.append(t)
            if len(arr) >= 2 and isinstance(arr[-1], _Op) and arr[-1] == "R" and _is_int(arr[-2]) \
                    and len(arr) >= 3 and _is_int(arr[-3]):
                g, n = arr.pop(-2), arr.pop(-2)
                arr[-1] = _Ref((n, g))

    def _atom(self, c: int):
        d = self.d
        if c == 0x2F:
            j = self.i + 1
            while j < self.n and d[j] not in _WS and d[j] not in _DELIM:
                j += 1
            name = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), d[self.i + 1:j])
            self.i = j
            return _Name(name.decode("latin-1"))
        j = self.i
        while j < self.n and d[j] not in _WS and d[j] not in _DELIM:
            j += 1
        if j == self.i:
            j += 1
        word = d[self.i:j]
        self.i = j
        try:
            return float(word) if (b"." in word) else int(word)
        except ValueError:
            return _Op(word.decode("latin-1"))

    def dict_body(self) -> dict:
        out: dict = {}
        key = None
        stack: list = []
        while True:
            self.skip_ws()
            if self.i >= self.n:
                break
            if self.d[self.i:self.i + 2] == b">>":
                self.i += 2
                break
            t = self.token()
            if t is None:
                break
            if isinstance(t, _Op) and t == "R" and len(stack) >= 2 and _is_int(stack[-1]) and _is_int(stack[-2]):
                g, n = stack.pop(), stack.pop()
                t = _Ref((n, g))
            if key is None:
                if isinstance(t, _Name):
                    key = t
                continue
            stack.append(t)
            # a value is complete when the next token is a name (next key) or the dict ends
            self.skip_ws()
            nxt = self.d[self.i:self.i + 1]
            if nxt == b"/" or self.d[self.i:self.i + 2] == b">>" or self.i >= self.n:
                out[key] = stack[0] if len(stack) == 1 else stack[-1]
                stack, key = [], None
        return out


def _is_int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


# ----------------------------------------------------------------------------- document
class _Doc:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.objs: Dict[int, Tuple[object, Optional[bytes]]] = {}   # num -> (value, raw stream bytes)
        self.inflated = 0
        self.trailer: dict = {}
        self._scan()

    # ---- objects
    def _scan(self) -> None:
        d = self.data
        found = list(_OBJ_RE.finditer(d))
        for idx, m in enumerate(found):
            _tick()
            num = int(m.group(1))
            # stop at the next "N 0 obj": an unterminated << or [ can't re-read the rest of the file
            lx = _Lexer(d, m.end(), found[idx + 1].start() if idx + 1 < len(found) else None)
            try:
                val = lx.token()
            except (IndexError, ValueError, RecursionError):
                continue
            stream = None
            lx.skip_ws()
            if d[lx.i:lx.i + 6] == b"stream":
                s = lx.i + 6
                if d[s:s + 2] == b"\r\n":
                    s += 2
                elif d[s:s + 1] in (b"\n", b"\r"):
                    s += 1
                length = val.get("Length") if isinstance(val, dict) else None
                e = s + length if _is_int(length) and 0 <= length <= len(d) - s \
                    and d[s + length:s + length + 20].lstrip().startswith(b"endstream") else d.find(b"endstream", s)
                stream = d[s:e if e >= 0 else len(d)]
                lx.n = len(d)
            self.objs[num] = (val, stream)    # later definitions (incremental updates) win
        for m in re.finditer(rb"trailer\s*<<", d):
            t = _Lexer(d, m.end()).dict_body()
            self.trailer.update(t)
        for num, (val, stream) in list(self.objs.items()):
            if isinstance(val, dict) and val.get("Type") == "XRef":
                for k in ("Root", "Encrypt", "Info"):
                    if k in val and k not in self.trailer:
                        self.trailer[k] = val[k]
            if isinstance(val, dict) and val.get("Type") == "ObjStm" and stream is not None:
                self._unpack_objstm(val, stream)

    def _unpack_objstm(self, head: dict, stream: bytes) -> None:
        data = self.decode(head, stream)
        first, n = head.get("First"), head.get("N")
        if not _is_int(first) or not _is_int(n):
            return
        lx = _Lexer(data[:first])
        pairs = []
        for _ in range(n):
            a, b = lx.token(), lx.token()
            if not (_is_int(a) and _is_int(b)):
                break
            pairs.append((a, b))
        for num, off in pairs:
            if num in self.objs and self.objs[num][1] is not None:
                continue
            try:
                self.objs.setdefault(num, (_Lexer(data, first + off).token(), None))
            except (IndexError, ValueError, RecursionError):
                continue

    def get(self, x):
        seen = 0
        while isinstance(x, _Ref) and seen < 8:
            x = self.objs.get(x[0], (None, None))[0]
            seen += 1
        return x

    def stream_of(self, ref) -> Optional[bytes]:
        if not isinstance(ref, _Ref):
            return None
        val, raw = self.objs.get(ref[0], (None, None))
        if raw is None or not isinstance(val, dict):
            return None
        return self.decode(val, raw)

    # ---- filters
    def decode(self, head: dict, raw: bytes) -> bytes:
        filters = self.get(head.get("Filter"))
        if filters is None:
            return raw
        if not isinstance(filters, list):
            filters = [filters]
        data = raw
        for f in filters:
            f = self.get(f)
            if f in ("FlateDecode", "Fl"):
                data = self._inflate(data)
            elif f in ("ASCII85Decode", "A85"):
                data = base64.a85decode(data.strip().rstrip(b"~>").lstrip(b"<~") + b"~>", adobe=True)
            elif f in ("ASCIIHexDecode", "AHx"):
                data = bytes.fromhex(re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0]).decode() or "")
            else:   # DCT/JBIG2/CCITT are images; LZW is rare in modern PDFs
                raise _Unsupported(str(f))
        return data

    def _inflate(self, data: bytes) -> bytes:
        dec = zlib.decompressobj()
        try:
            out = dec.decompress(data, MAX_INFLATE - self.inflated + 1)
        except zlib.error:
            out = b""
            # damaged stream: salvage what inflates
            dec = zlib.decompressobj()
            for i in range(0, len(data), 1024):
                try:
                    out += dec.decompress(data[i:i + 1024], MAX_INFLATE)
                except zlib.error:
                    break
                if self.inflated + len(out) > MAX_INFLATE:
                    break
        self.inflated += len(out)
        if self.inflated > MAX_INFLATE:
            raise Skip(SKIPPED, "corrupt", "PDF expands to more than %d MB; not read" % (MAX_INFLATE >> 20))
        return out

    # ---- pages
    def pages(self) -> List[Tuple[dict, dict]]:
        """(page dict, inherited resources) in reading order."""
        root = self.get(self.trailer.get("Root"))
        out: List[Tuple[dict, dict]] = []

        def walk(node, res, depth, seen):
            node_d = self.get(node)
            if not isinstance(node_d, dict) or depth > MAX_DEPTH:
                return
            key = node[0] if isinstance(node, _Ref) else id(node_d)
            if key in seen:
                return
            seen.add(key)
            res = self.get(node_d.get("Resources")) if isinstance(self.get(node_d.get("Resources")), dict) else res
            kids = self.get(node_d.get("Kids"))
            if isinstance(kids, list):
                for k in kids:
                    _tick()
                    walk(k, res, depth + 1, seen)
            elif node_d.get("Type") == "Page" or "Contents" in node_d:
                out.append((node_d, res or {}))

        if isinstance(root, dict):
            walk(root.get("Pages"), {}, 0, set())
        if not out:   # broken page tree: fall back to every page object, in file order
            for num in sorted(self.objs):
                v = self.objs[num][0]
                if isinstance(v, dict) and v.get("Type") == "Page":
                    out.append((v, self.get(v.get("Resources")) or {}))
        return out


class _Unsupported(Exception):
    pass


# ----------------------------------------------------------------------------- fonts
_STD_FALLBACK = "cp1252"


class _Font:
    def __init__(self, doc: _Doc, fd) -> None:
        fd = doc.get(fd)
        self.map: Dict[int, str] = {}
        self.two_byte = False
        self.codec = _STD_FALLBACK
        self.diffs: Dict[int, str] = {}
        self.widths: Dict[int, float] = {}   # glyph advance in em (1/1000 text-space units in the file)
        self.default_w = 0.5                 # unknown fonts: roughly half an em per character
        if not isinstance(fd, dict):
            return
        self._read_widths(doc, fd)
        enc = doc.get(fd.get("Encoding"))
        if fd.get("Subtype") == "Type0" or enc in ("Identity-H", "Identity-V"):
            self.two_byte = True
        if enc == "MacRomanEncoding":
            self.codec = "mac_roman"
        elif isinstance(enc, dict):
            if enc.get("BaseEncoding") == "MacRomanEncoding":
                self.codec = "mac_roman"
            diffs = doc.get(enc.get("Differences"))
            if isinstance(diffs, list):
                code = 0
                for item in diffs:
                    item = doc.get(item)
                    if _is_int(item):
                        code = item
                    elif isinstance(item, _Name):
                        ch = _glyph(item)
                        if ch:
                            self.diffs[code] = ch
                        code += 1
        cmap = doc.stream_of(fd.get("ToUnicode")) if isinstance(fd.get("ToUnicode"), _Ref) else None
        if cmap:
            self._parse_cmap(cmap)

    def _read_widths(self, doc: _Doc, fd: dict) -> None:
        try:
            if fd.get("Subtype") == "Type0":
                kids = doc.get(fd.get("DescendantFonts"))
                cid = doc.get(kids[0]) if isinstance(kids, list) and kids else None
                if not isinstance(cid, dict):
                    return
                dw = doc.get(cid.get("DW"))
                self.default_w = (dw if isinstance(dw, (int, float)) else 1000) / 1000.0
                w = doc.get(cid.get("W"))
                i = 0
                while isinstance(w, list) and i < len(w) and len(self.widths) < 70000:
                    _tick()
                    first = doc.get(w[i])
                    nxt = doc.get(w[i + 1]) if i + 1 < len(w) else None
                    if _is_int(first) and isinstance(nxt, list):          # c [w1 w2 ...]
                        for k, x in enumerate(nxt):
                            x = doc.get(x)
                            if isinstance(x, (int, float)):
                                self.widths[first + k] = x / 1000.0
                        i += 2
                    elif _is_int(first) and _is_int(nxt) and i + 2 < len(w):  # c_first c_last w
                        x = doc.get(w[i + 2])
                        if isinstance(x, (int, float)) and 0 <= nxt - first < 70000:
                            for c in range(first, nxt + 1):
                                self.widths[c] = x / 1000.0
                        i += 3
                    else:
                        break
            else:
                first = doc.get(fd.get("FirstChar"))
                ws = doc.get(fd.get("Widths"))
                if _is_int(first) and isinstance(ws, list):
                    for k, x in enumerate(ws[:256]):
                        x = doc.get(x)
                        if isinstance(x, (int, float)):
                            self.widths[first + k] = x / 1000.0
        except (TypeError, IndexError):
            pass

    def advance(self, s: bytes) -> float:
        """Width of a shown string in em."""
        if self.two_byte:
            codes = [int.from_bytes(s[i:i + 2], "big") for i in range(0, len(s) - 1, 2)]
        else:
            codes = list(s)
        get, dflt = self.widths.get, self.default_w
        return sum(get(c, dflt) for c in codes)

    def _parse_cmap(self, data: bytes) -> None:
        def u(h: bytes) -> str:
            b = bytes.fromhex(h.decode())
            try:
                return b.decode("utf-16-be")
            except UnicodeDecodeError:
                return b.decode("latin-1")
        for block in re.findall(rb"begincodespacerange(.*?)endcodespacerange", data, re.S):
            lo = re.findall(rb"<([0-9A-Fa-f]+)>", block)
            if lo and len(lo[0]) >= 4:
                self.two_byte = True
        for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
            for n_, (src, dst) in enumerate(re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", block)):
                if not n_ & 1023:
                    _tick()
                self.map[int(src, 16)] = u(dst)
                if len(src) >= 4:
                    self.two_byte = True
        for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
            for m in re.finditer(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<([0-9A-Fa-f]*)>|\[(.*?)\])", block, re.S):
                _tick()
                a, b = int(m.group(1), 16), int(m.group(2), 16)
                if len(m.group(1)) >= 4:
                    self.two_byte = True
                if b - a > 65535 or b < a:
                    continue
                if m.group(4) is not None:
                    base = bytes.fromhex(m.group(4).decode() or "")
                    if not base:
                        continue
                    head, last = base[:-2] if len(base) >= 2 else b"", int.from_bytes(base[-2:], "big")
                    for k in range(b - a + 1):
                        try:
                            self.map[a + k] = (head + (last + k).to_bytes(2, "big")).decode("utf-16-be")
                        except (UnicodeDecodeError, OverflowError):
                            pass
                else:
                    for k, dst in enumerate(re.findall(rb"<([0-9A-Fa-f]*)>", m.group(5))):
                        self.map[a + k] = u(dst)

    def text(self, s: bytes) -> str:
        if self.two_byte:
            codes = [int.from_bytes(s[i:i + 2], "big") for i in range(0, len(s) - 1, 2)]
            return "".join(self.map.get(c, "") for c in codes)
        out = []
        for c in s:
            if c in self.map:
                out.append(self.map[c])
            elif c in self.diffs:
                out.append(self.diffs[c])
            else:
                out.append(bytes([c]).decode(self.codec, "replace") if c >= 32 else "")
        return "".join(out)


_LIGATURES = {0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl", 0xFB05: "st", 0xFB06: "st"}
_GLYPHS = {"space": " ", "hyphen": "-", "period": ".", "comma": ",", "colon": ":", "semicolon": ";",
           "quoteright": "’", "quoteleft": "‘", "quotedblleft": "“", "quotedblright": "”", "endash": "–",
           "emdash": "—", "bullet": "•", "fi": "fi", "fl": "fl", "ff": "ff", "ffi": "ffi", "ffl": "ffl",
           "rupee": "₹", "Euro": "€", "parenleft": "(", "parenright": ")", "slash": "/", "ampersand": "&"}


def _glyph(name: str) -> str:
    if name in _GLYPHS:
        return _GLYPHS[name]
    if len(name) == 1:
        return name
    m = re.fullmatch(r"uni([0-9A-Fa-f]{4})", name)
    if m:
        cp = int(m.group(1), 16)
        return "" if 0xD800 <= cp <= 0xDFFF else chr(cp)    # a lone surrogate is not a character
    digits = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
              "seven": "7", "eight": "8", "nine": "9"}
    return digits.get(name, "")


# ----------------------------------------------------------------------------- content streams
def _run(doc: _Doc, content: bytes, resources: dict, out: List[str], depth: int = 0) -> None:
    _tick()   # every page and every nested form counts against the budget
    fonts_d = doc.get(resources.get("Font")) if isinstance(resources, dict) else None
    xobj_d = doc.get(resources.get("XObject")) if isinstance(resources, dict) else None
    cache: Dict[str, _Font] = {}
    font: Optional[_Font] = None
    lx = _Lexer(content)
    operands: list = []
    line: List[str] = []
    # Pen tracking from the fonts' glyph widths (about half an em per character when a font has
    # none): tells "next run continues this word" from "there's a gap" and from "new line".
    size, scale = 12.0, 1.0
    lx0 = ly0 = 0.0                 # text line origin (user space)
    pen_x: Optional[float] = None
    last_y: Optional[float] = None
    boundary = False                # a new absolute position (Tm) on the same line: maybe a new cell

    def flush() -> None:
        if line:
            out.append("".join(line).rstrip())
            line.clear()

    def move_to(x: float, y: float, absolute: bool = False) -> None:
        nonlocal pen_x, last_y, boundary
        em = max(size * scale, 1.0)
        if last_y is not None and abs(y - last_y) > 0.5 * em:
            flush()
            pen_x = x
        else:
            if pen_x is not None and x - pen_x > 0.25 * em and line and not line[-1].endswith(" "):
                line.append(" ")
            if absolute and line:
                boundary = True
            # re-anchoring to the left of the pen (new block after a font switch) must not lose our place
            pen_x = x if pen_x is None or x >= pen_x or not absolute else pen_x
        last_y = y

    def show(s) -> None:
        nonlocal pen_x
        nonlocal boundary
        if isinstance(s, bytes):
            txt = font.text(s) if font else s.decode("latin-1", "replace")
            if boundary and txt and line and line[-1] and line[-1][-1].isalnum() and not txt[0].isspace():
                line.append(" ")
            boundary = False
            line.append(txt)
            if pen_x is not None:
                pen_x += (font.advance(s) if font else len(s) * 0.5) * size * scale

    ops = 0
    try:
        while True:
            ops += 1
            if not ops & 255:
                _tick()
            t = lx.token()
            if t is None:
                break
            if not isinstance(t, _Op):
                operands.append(t)
                if len(operands) > 64:
                    operands = operands[-64:]
                continue
            op = str(t)
            nums = [x for x in operands if isinstance(x, (int, float))]
            if op == "Tf" and len(operands) >= 2 and isinstance(operands[-2], _Name):
                name = operands[-2]
                if name not in cache:
                    cache[name] = _Font(doc, fonts_d.get(name) if isinstance(fonts_d, dict) else None)
                font = cache[name]
                if isinstance(operands[-1], (int, float)) and operands[-1]:
                    size = abs(float(operands[-1]))
            elif op == "Tj" and operands:
                show(operands[-1])
            elif op in ("'", '"') and operands:
                flush()
                show(operands[-1])
            elif op == "TJ" and operands and isinstance(operands[-1], list):
                for item in operands[-1]:
                    if isinstance(item, (int, float)):
                        if item < -180 and line and not line[-1].endswith(" "):   # big kerning gap = space
                            line.append(" ")
                        if pen_x is not None:
                            pen_x -= item / 1000.0 * size * scale
                    else:
                        show(item)
            elif op in ("Td", "TD") and len(nums) >= 2:
                lx0, ly0 = lx0 + nums[-2] * scale, ly0 + nums[-1] * scale
                move_to(lx0, ly0)
            elif op == "Tm" and len(nums) >= 6:
                a, b = nums[-6], nums[-5]
                scale = (a * a + b * b) ** 0.5 or 1.0
                lx0, ly0 = float(nums[-2]), float(nums[-1])
                move_to(lx0, ly0, absolute=True)
            elif op == "T*":
                flush()
                pen_x = None
            elif op == "ID":   # inline image data: binary, skip to its end marker
                j = content.find(b"EI", lx.i)
                lx.i = len(content) if j < 0 else j + 2
            elif op == "Do" and operands and isinstance(operands[-1], _Name) and depth < 6 and isinstance(xobj_d, dict):
                ref = xobj_d.get(operands[-1])
                head = doc.get(ref)
                if isinstance(head, dict) and head.get("Subtype") == "Form":
                    sub = doc.stream_of(ref) if isinstance(ref, _Ref) else None
                    if sub:
                        flush()
                        res = doc.get(head.get("Resources"))
                        _run(doc, sub, res if isinstance(res, dict) else resources, out, depth + 1)
            operands = []
    except (IndexError, ValueError, TypeError, RecursionError, _Unsupported):
        pass   # damaged content stream: keep what was read so far
    flush()


def pdf_text(data: bytes) -> List[str]:
    """One string per page. Raises Skip for encrypted or unreadable files."""
    if not data.lstrip()[:5] == b"%PDF-":
        raise Skip(SKIPPED, "corrupt", "named .pdf, but the content is not a PDF")
    _BUDGET.deadline = time.monotonic() + BUDGET_S
    try:
        return _pdf_text(data)
    except _TooComplex:
        raise Skip(SKIPPED, "corrupt", f"too complex for the built-in reader (stopped after {BUDGET_S:.0f} s); "
                                       "the other files are unaffected")
    finally:
        _BUDGET.deadline = None


def _pdf_text(data: bytes) -> List[str]:
    doc = _Doc(data)
    if doc.trailer.get("Encrypt") is not None:
        raise Skip(SKIPPED, "encrypted", "password-protected or encrypted PDF")
    pages = doc.pages()
    if not pages:
        raise Skip(SKIPPED, "corrupt", "no pages found")
    texts = []
    for page, res in pages:
        contents = doc.get(page.get("Contents"))
        refs = contents if isinstance(contents, list) else [page.get("Contents")]
        chunks = []
        for r in refs:
            try:
                s = doc.stream_of(r)
            except _Unsupported:
                s = None
            if s:
                chunks.append(s)
        lines: List[str] = []
        try:
            _run(doc, b"\n".join(chunks), res, lines)
        except (IndexError, ValueError, RecursionError, _Unsupported):
            pass
        texts.append("\n".join(l for l in lines if l.strip()).translate(_LIGATURES))
    return texts


def _pypdf_text(data: bytes) -> str:
    try:
        import io

        from pypdf import PdfReader  # type: ignore
        return "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages).strip()
    except Exception:  # not installed, or it disagrees with this file: we tried
        return ""


@extractors.register(".pdf", label="PDF (built in: text PDFs; scans need OCR, on the roadmap)", kind="doc")
def extract_pdf(path: str, raw) -> List[ExtractedDoc]:
    try:
        pages = pdf_text(raw.data)
    except Skip:
        raise
    except (MemoryError, RecursionError):
        raise Skip(SKIPPED, "corrupt", "PDF too complex to read safely")
    except Exception as e:  # damaged in some way we didn't foresee: report, never crash
        raise Skip(SKIPPED, "corrupt", "PDF could not be read: " + type(e).__name__)
    text = "\n\n".join(p for p in pages if p.strip()).strip()
    if not text:
        text = _pypdf_text(raw.data)
    if not text:
        if any(k in raw.data for k in (b"/Subtype /Image", b"/Subtype/Image")):
            raise Skip(SKIPPED, "no_text_layer", "scanned pages (images only)")
        raise Skip(EMPTY, "empty", "PDF has no text")
    warnings = []
    if raw.truncated:
        warnings.append(("truncated", ""))
    return [ExtractedDoc(text=text, title=first_line(text), kind="doc", warnings=warnings)]
