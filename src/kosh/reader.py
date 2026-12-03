"""Safe file reading and text decoding: the untidiness matrix lives here.

Rules:
  * never call open() on something that isn't a regular file (a named pipe blocks forever);
  * never read more than the size cap (huge files are truncated, not loaded whole);
  * never raise anything except `Skip`, which carries a status + reason code.
"""
from __future__ import annotations

import errno
import os
import stat
from dataclasses import dataclass
from typing import List, Optional, Tuple

from .model import EMPTY, SKIPPED, Skip
from .text import INVISIBLE_RE

DEFAULT_MAX_BYTES = 10 * 1024 * 1024  # 10 MB

# Magic numbers of formats that sometimes hide behind a .txt name.
MAGIC = [
    (b"\x1f\x8b", "gzip archive"),
    (b"%PDF", "PDF document"),
    (b"PK\x03\x04", "ZIP archive (or Office document)"),
    (b"\x89PNG", "PNG image"),
    (b"\xff\xd8\xff", "JPEG image"),
    (b"GIF8", "GIF image"),
    (b"\x7fELF", "Linux program"),
    (b"\xcf\xfa\xed\xfe", "macOS program"),
    (b"\xca\xfe\xba\xbe", "macOS program"),
    (b"SQLite format 3\x00", "SQLite database"),
    (b"BZh", "bzip2 archive"),
    (b"\xfd7zXZ\x00", "xz archive"),
    (b"7z\xbc\xaf\x27\x1c", "7-Zip archive"),
    (b"Rar!", "RAR archive"),
    (b"\x00\x05\x16\x07", "macOS AppleDouble metadata"),
]


@dataclass
class RawFile:
    data: bytes
    size: int
    mtime: float
    truncated: bool
    changed: bool


def read_bytes(path: str, max_bytes: int = DEFAULT_MAX_BYTES) -> RawFile:
    """Read up to max_bytes from a regular file, or raise Skip with a reason."""
    try:
        st = os.stat(path)  # follows symlinks
    except FileNotFoundError:
        if os.path.islink(path):
            raise Skip(SKIPPED, "broken_symlink", _link_target(path))
        raise Skip(SKIPPED, "vanished")
    except OSError as e:
        raise _os_skip(e, path)

    if not stat.S_ISREG(st.st_mode):
        raise Skip(SKIPPED, "not_regular", _kind_of(st.st_mode))
    if st.st_size == 0:
        raise Skip(EMPTY, "empty")

    fd = None
    try:
        # O_NONBLOCK: if the file was swapped for a FIFO since stat(), open won't hang.
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags)
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            raise Skip(SKIPPED, "not_regular", _kind_of(fst.st_mode))
        chunks: List[bytes] = []
        remaining = max_bytes + 1
        while remaining > 0:
            chunk = os.read(fd, min(1 << 20, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
    except Skip:
        raise
    except FileNotFoundError:
        raise Skip(SKIPPED, "vanished")
    except OSError as e:
        raise _os_skip(e, path)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    truncated = len(data) > max_bytes
    if truncated:
        data = data[:max_bytes]
    changed = False
    try:
        st2 = os.stat(path)
        changed = (st2.st_mtime_ns, st2.st_size) != (st.st_mtime_ns, st.st_size)
    except OSError:
        changed = True
    if not data:
        raise Skip(EMPTY, "empty")
    return RawFile(data=data, size=st.st_size, mtime=st.st_mtime, truncated=truncated, changed=changed)


def _link_target(path: str) -> str:
    try:
        return "points to " + os.readlink(path)
    except OSError:
        return ""


def _kind_of(mode: int) -> str:
    if stat.S_ISFIFO(mode):
        return "named pipe (FIFO)"
    if stat.S_ISSOCK(mode):
        return "socket"
    if stat.S_ISCHR(mode) or stat.S_ISBLK(mode):
        return "device"
    if stat.S_ISDIR(mode):
        return "directory"
    return "special file"


def _os_skip(e: OSError, path: str) -> Skip:
    if e.errno in (errno.EACCES, errno.EPERM):
        return Skip(SKIPPED, "permission_denied")
    if e.errno == errno.ELOOP:
        return Skip(SKIPPED, "symlink_loop")
    if e.errno == errno.ENOENT:
        if os.path.islink(path):
            return Skip(SKIPPED, "broken_symlink", _link_target(path))
        return Skip(SKIPPED, "vanished")
    if e.errno == errno.EISDIR:
        return Skip(SKIPPED, "not_regular", "directory")
    return Skip(SKIPPED, "read_error", e.strerror or str(e))


def sniff_format(data: bytes) -> Optional[str]:
    """Name of a known binary format if the bytes start with its magic number."""
    for magic, name in MAGIC:
        if data.startswith(magic):
            return name
    return None


def decode_text(data: bytes) -> Tuple[str, List[Tuple[str, str]]]:
    """Bytes -> clean text, or raise Skip.

    Chain: UTF-8 BOM -> UTF-16/32 BOM -> strict UTF-8 -> (mixed UTF-8 | Windows-1252).
    Then: normalise line endings, strip invisible characters, reject empty results.
    """
    warnings: List[Tuple[str, str]] = []
    fmt = sniff_format(data)
    if fmt:
        raise Skip(SKIPPED, "disguised", "content is a " + fmt)

    text: Optional[str] = None
    if data.startswith(b"\xef\xbb\xbf"):
        text = data[3:].decode("utf-8", errors="replace")
    elif data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        text = data.decode("utf-32", errors="replace")
        warnings.append(("utf16", "UTF-32 with byte-order mark"))
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
        warnings.append(("utf16", "UTF-16 with byte-order mark"))
    elif _looks_utf16_without_bom(data):
        enc = "utf-16-le" if data[1:2] == b"\x00" else "utf-16-be"
        text = data.decode(enc, errors="replace")
        warnings.append(("utf16", enc.upper() + " without byte-order mark"))
    else:
        if b"\x00" in data[:8192] or _control_ratio(data[:8192]) > 0.10:
            raise Skip(SKIPPED, "binary", "contains NUL/control bytes")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            replaced = data.decode("utf-8", errors="replace")
            bad = replaced.count("�")
            good_multibyte = sum(1 for c in replaced if ord(c) > 127 and c != "�")
            if good_multibyte > 0:
                text = replaced
                warnings.append(("mixed_encoding", f"{bad} invalid byte sequence(s) replaced"))
            else:
                text = data.decode("cp1252", errors="replace")
                warnings.append(("legacy_encoding", "decoded as Windows-1252"))

    if "\x00" in text:
        text = text.replace("\x00", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    invisible = len(INVISIBLE_RE.findall(text))
    if invisible:
        text = INVISIBLE_RE.sub("", text)
        warnings.append(("invisible_chars", f"{invisible} invisible character(s) removed"))
    if not text.strip():
        raise Skip(EMPTY, "whitespace_only")
    longest = max((len(line) for line in text.split("\n")), default=0)
    if longest > 20000:
        warnings.append(("long_line", f"longest line is {longest:,} characters"))
    return text, warnings


def _looks_utf16_without_bom(data: bytes) -> bool:
    sample = data[:4096]
    if len(sample) < 8:
        return False
    even_nul = sample[0::2].count(0)
    odd_nul = sample[1::2].count(0)
    half = len(sample) / 2
    return (odd_nul > 0.4 * half and even_nul < 0.05 * half) or (
        even_nul > 0.4 * half and odd_nul < 0.05 * half
    )


def _control_ratio(sample: bytes) -> float:
    if not sample:
        return 0.0
    ctrl = sum(1 for b in sample if b < 32 and b not in (9, 10, 12, 13, 27))
    return ctrl / len(sample)
