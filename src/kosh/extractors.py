"""Extractors: file bytes -> searchable documents.

An extractor is any callable `(path: str, raw: RawFile) -> List[ExtractedDoc]`
registered under one or more file extensions. It raises `Skip` to report a
file it cannot handle. Formats with their own module (email, Office, HTML)
register themselves on import at the bottom of this file.
"""
from __future__ import annotations

import os
from typing import List

from .model import SKIPPED, ExtractedDoc, Skip
from .reader import RawFile, decode_text, sniff_format
from .registry import extractors
from .text import first_line

TEXT_EXTS = (
    ".txt", ".text", ".md", ".markdown", ".mdown", ".rst", ".org", ".adoc", ".tex",
    ".log", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".xml", ".srt", ".vtt", ".nfo", ".notes", ".todo",
    ".py", ".js", ".ts", ".java", ".c", ".h", ".cpp", ".go", ".rs", ".rb", ".sh", ".sql",
)

# Extensions we know are binary: skipped without reading a single byte.
BINARY_EXTS = frozenset(
    """.png .jpg .jpeg .gif .bmp .tiff .tif .heic .webp .ico .svgz .psd .ai .sketch .fig
    .mp3 .wav .flac .aac .m4a .ogg .mp4 .mov .avi .mkv .webm .m4v
    .zip .gz .tgz .bz2 .xz .7z .rar .tar .dmg .iso .pkg .deb .rpm .apk .ipa .jar
    .exe .dll .so .dylib .bin .o .a .class .pyc .wasm
    .xls .xlsx .ppt .pptx .key .numbers .pages .odt .ods .odp .doc
    .ttf .otf .woff .woff2 .eot .sqlite .db .dat .pickle .pkl .npy .parquet""".split()
)

NOTE_KINDS = {".log": "note", ".csv": "note", ".tsv": "note"}


@extractors.register(*TEXT_EXTS, label="Plain text family", kind="note")
def extract_text(path: str, raw: RawFile) -> List[ExtractedDoc]:
    text, warnings = decode_text(raw.data)
    title = first_line(text)
    return [ExtractedDoc(text=text, title=title, kind="note", warnings=warnings)]


def extract_unknown(path: str, raw: RawFile) -> List[ExtractedDoc]:
    """No extension or one we don't know: index it if it's clearly text."""
    if sniff_format(raw.data):
        raise Skip(SKIPPED, "unsupported", "unrecognised binary format")
    try:
        docs = extract_text(path, raw)
    except Skip as s:
        if s.code == "binary":
            ext = os.path.splitext(path)[1].lower() or "no extension"
            raise Skip(SKIPPED, "unsupported", ext)
        raise
    return docs


def _has(module: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(module) is not None


@extractors.register(".pdf", label="PDF (needs the optional pypdf package)", kind="doc",
                     status="live" if _has("pypdf") else "optional")
def extract_pdf(path: str, raw: RawFile) -> List[ExtractedDoc]:
    try:
        import io

        from pypdf import PdfReader  # type: ignore
    except ImportError:
        raise Skip(SKIPPED, "plugin_missing", "PDF support not installed (pip install pypdf)")
    try:
        reader = PdfReader(io.BytesIO(raw.data))
        pages = [(p.extract_text() or "") for p in reader.pages]
    except Exception as e:  # pypdf raises many types on damaged files
        raise Skip(SKIPPED, "corrupt", "PDF could not be parsed: " + type(e).__name__)
    text = "\n\n".join(pages).strip()
    if not text:
        raise Skip(SKIPPED, "unsupported", "PDF has no text layer (scanned image?)")
    return [ExtractedDoc(text=text, title=first_line(text), kind="doc")]


def pdf_available() -> bool:
    try:
        import pypdf  # type: ignore  # noqa: F401
        return True
    except ImportError:
        return False


def get_extractor(path: str):
    ext = os.path.splitext(path)[1].lower()
    fn = extractors.get(ext) if ext else None
    return fn


# Format plugins register themselves on import.
from . import ext_email  # noqa: E402,F401
from . import ext_office  # noqa: E402,F401
