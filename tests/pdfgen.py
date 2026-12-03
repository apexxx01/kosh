"""Tiny PDF writer for tests: builds valid PDFs object by object, so every edge case is explicit."""
from __future__ import annotations

import base64
import zlib
from typing import Dict, List, Optional


def esc(s: str) -> bytes:
    return s.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def build(objects: Dict[int, bytes], root: int, extra_trailer: bytes = b"", order: Optional[List[int]] = None,
          version: bytes = b"1.4") -> bytes:
    out = bytearray(b"%PDF-" + version + b"\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for num in order or sorted(objects):
        offsets[num] = len(out)
        out += b"%d 0 obj\n" % num + objects[num] + b"\nendobj\n"
    xref = len(out)
    size = max(objects) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for n in range(1, size):
        out += (b"%010d 00000 n \n" % offsets[n]) if n in offsets else b"0000000000 65535 f \n"
    out += b"trailer\n<< /Size %d /Root %d 0 R %s>>\nstartxref\n%d\n%%%%EOF\n" % (size, root, extra_trailer, xref)
    return bytes(out)


def stream(content: bytes, filt: str = "flate", extra: bytes = b"") -> bytes:
    if filt == "flate":
        data, f = zlib.compress(content), b"/Filter /FlateDecode "
    elif filt == "a85":
        data, f = base64.a85encode(content, adobe=True)[2:], b"/Filter /ASCII85Decode "
    else:
        data, f = content, b""
    return b"<< /Length %d %s%s>>\nstream\n" % (len(data), f, extra) + data + b"\nendstream"


def text_pdf(pages: List[List[str]], filt: str = "flate", reverse_objects: bool = False,
             encoding: bytes = b"/WinAnsiEncoding", extra_trailer: bytes = b"") -> bytes:
    """One page per list of lines, Helvetica, each line placed with Td like most generators do."""
    objs: Dict[int, bytes] = {}
    objs[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding " + encoding + b" >>"
    kids = []
    n = 4
    for lines in pages:
        content = b"BT /F1 12 Tf 72 720 Td 14 TL\n" + b"".join(b"(" + esc(l) + b") Tj T*\n" for l in lines) + b"ET"
        objs[n] = stream(content, filt)
        objs[n + 1] = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R >>" % n
        kids.append(n + 1)
        n += 2
    objs[2] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) +
               b"] /Count %d /Resources << /Font << /F1 3 0 R >> >> >>" % len(kids))
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    order = sorted(objs, reverse=True) if reverse_objects else None
    return build(objs, 1, extra_trailer=extra_trailer, order=order)
