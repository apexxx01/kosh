"""Shared data types. Kept tiny and dependency-free so every plugin can import them."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import APP_NAME

# Health statuses, worst-last. The UI colours them; the CLI groups by them.
INDEXED = "indexed"     # searchable, nothing to report
WARNING = "warning"     # searchable, but we had to do something (decode guess, truncation...)
EMPTY = "empty"         # readable but nothing to search
SKIPPED = "skipped"     # could not be read / not text; never searchable
IGNORED = "ignored"     # deliberately not looked at (hidden, .git, OS metadata)

STATUSES = (INDEXED, WARNING, EMPTY, SKIPPED, IGNORED)

# Plain-English reason for every code. Shown in the Health Report and `kosh doctor`.
REASONS: Dict[str, str] = {
    "ok": "Indexed.",
    "legacy_encoding": "Not UTF-8; decoded as Windows-1252 (old Windows/Office text).",
    "mixed_encoding": "Mostly UTF-8 with a few broken bytes; those bytes were replaced.",
    "utf16": "UTF-16 text (common from Windows Notepad); decoded fine.",
    "truncated": "Larger than the size cap; only the first part was indexed.",
    "invisible_chars": "Contained invisible zero-width characters; they were removed so words match.",
    "long_line": "Has an extremely long line; previews are trimmed around the match.",
    "changed_during_read": "File changed while being read; it will be re-indexed on the next scan.",
    "empty": "Empty file (0 bytes), nothing to search.",
    "whitespace_only": "Only spaces or blank lines, nothing to search.",
    "binary": "Binary data (contains NUL bytes), not text.",
    "disguised": "The name says text, but the content is a different format.",
    "permission_denied": f"Permission denied. {APP_NAME} can't open it (check the file's permissions).",
    "not_regular": "Not a regular file (named pipe, socket or device); opening it could hang.",
    "broken_symlink": "Shortcut (symlink) pointing at a file that doesn't exist.",
    "symlink_loop": "Shortcut (symlink) loop that points back at itself.",
    "vanished": f"Deleted or moved while {APP_NAME} was scanning.",
    "unsupported": f"File type {APP_NAME} doesn't read yet.",
    "corrupt": "Damaged file; it couldn't be parsed.",
    "plugin_missing": "Needs an optional plugin that isn't installed.",
    "read_error": "The operating system reported an error while reading it.",
    "reader_failed": "The reader for this file type failed on it (a bug in that reader or plug-in). The other files are fine.",
    "too_many_files": "Folder limit reached; this file was not scanned.",
    "too_deep": f"Nested too deeply; {APP_NAME} stopped descending here.",
    "hidden": "Hidden file or folder (name starts with a dot).",
    "ignored_dir": f"Inside a folder {APP_NAME} skips by default (.git, node_modules, caches).",
    "os_metadata": "Operating-system metadata file (.DS_Store, ._ AppleDouble, Thumbs.db).",
    "duplicate": "Same file as one already indexed (reached through a shortcut).",
    "outside_folder": "Shortcut (symlink) to a file outside this folder; not followed, so search stays inside the folder you chose.",
    "partial": "Partly damaged: the readable parts were indexed, the rest was skipped.",
    "encrypted": "Password-protected or encrypted PDF; it can't be read without the password.",
    "no_text_layer": "Scanned PDF: the pages are pictures with no text layer. Searching it needs OCR (on the roadmap).",
    "dir_symlink": "Shortcut to a folder; not followed, so loops can't trap the scan.",
}


class Skip(Exception):
    """Raised by readers/extractors to say 'this file is not searchable, and here is why'."""

    def __init__(self, status: str, code: str, detail: str = "") -> None:
        super().__init__(f"{status}:{code} {detail}".strip())
        self.status = status
        self.code = code
        self.detail = detail


@dataclass
class ExtractedDoc:
    """What an extractor returns: the searchable text plus light metadata."""
    text: str
    title: Optional[str] = None
    kind: str = "note"                 # note | email | doc | web
    sub_id: Optional[str] = None       # e.g. message number inside an .mbox
    date: Optional[float] = None       # unix time if the format carries one (email Date:)
    meta: Dict[str, str] = field(default_factory=dict)
    warnings: List[Tuple[str, str]] = field(default_factory=list)   # (code, detail)


@dataclass
class FileOutcome:
    """One row of the Health Report."""
    path: str          # relative posix path (display form, NFC)
    status: str
    code: str
    detail: str = ""
    size: int = 0
    docs: int = 0      # how many searchable documents came out of it (mbox: many)

    def to_dict(self) -> Dict[str, object]:
        return {
            "path": self.path,
            "status": self.status,
            "code": self.code,
            "reason": REASONS.get(self.code, self.code),
            "detail": self.detail,
            "size": self.size,
            "docs": self.docs,
        }
