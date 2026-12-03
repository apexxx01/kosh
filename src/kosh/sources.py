"""Sources: where documents come from.

A source yields `Entry` objects: either a file to read, or an outcome for
something it deliberately did not read (hidden, ignored folder, OS junk,
unreadable directory). Live: a folder on disk, or a single file (an .mbox
mailbox works as a source of many emails). Cloud connectors are listed as
roadmap items only.
"""
from __future__ import annotations

import os
import stat
import unicodedata
from dataclasses import dataclass
from typing import Iterator, List, Optional, Tuple

from .model import IGNORED, SKIPPED, FileOutcome
from .registry import sources

IGNORED_DIRS = frozenset(
    """.git .svn .hg node_modules __pycache__ .venv venv env .tox .mypy_cache
    .pytest_cache .idea .vscode .cache .Trash .Spotlight-V100 .fseventsd
    .DocumentRevisions-V100 .TemporaryItems bower_components""".split()
)
OS_METADATA = frozenset({".DS_Store", "Thumbs.db", "desktop.ini", "Icon\r", ".localized"})
INTERNAL_MARKERS = frozenset({".kosh-chaos"})


@dataclass
class Entry:
    abs_path: str
    rel_path: str                       # posix, NFC, display-safe
    outcome: Optional[FileOutcome] = None
    is_link: bool = False


def display_name(name: str) -> str:
    """Filename for display: undecodable bytes made visible, NFD (macOS) -> NFC."""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        name = name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    name = name.replace("\n", "␤").replace("\r", "␍")
    return unicodedata.normalize("NFC", name)


@sources.register("folder", label="Folder on disk (recursive)")
class FolderSource:
    def __init__(self, root: str, include_hidden: bool = False, max_files: int = 200_000,
                 max_depth: int = 64) -> None:
        self.root = root
        self.include_hidden = include_hidden
        self.max_files = max_files
        self.max_depth = max_depth

    def __iter__(self) -> Iterator[Entry]:
        count = 0
        links: List[Entry] = []
        # Iterative DFS with sorted names: deterministic, no recursion limit.
        stack: List[Tuple[str, str, int]] = [(self.root, "", 0)]
        while stack:
            dir_abs, dir_rel, depth = stack.pop()
            try:
                with os.scandir(dir_abs) as it:
                    entries = sorted(it, key=lambda e: e.name)
            except PermissionError:
                yield Entry(dir_abs, dir_rel + "/", FileOutcome(dir_rel + "/", SKIPPED, "permission_denied",
                                                               "folder could not be listed"))
                continue
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as e:
                yield Entry(dir_abs, dir_rel + "/", FileOutcome(dir_rel + "/", SKIPPED, "read_error",
                                                               e.strerror or str(e)))
                continue
            subdirs = []
            for e in entries:
                name = e.name
                rel = (dir_rel + "/" if dir_rel else "") + display_name(name)
                if name in INTERNAL_MARKERS:
                    continue
                try:
                    is_link = e.is_symlink()
                    is_dir = e.is_dir(follow_symlinks=False)
                except OSError:
                    is_link, is_dir = False, False
                if name in OS_METADATA or name.startswith("._"):
                    yield Entry(e.path, rel, FileOutcome(rel, IGNORED, "os_metadata"))
                    continue
                if is_dir:
                    if name in IGNORED_DIRS:
                        yield Entry(e.path, rel + "/", FileOutcome(rel + "/", IGNORED, "ignored_dir"))
                    elif name.startswith(".") and not self.include_hidden:
                        yield Entry(e.path, rel + "/", FileOutcome(rel + "/", IGNORED, "hidden"))
                    elif depth + 1 > self.max_depth:
                        yield Entry(e.path, rel + "/", FileOutcome(rel + "/", SKIPPED, "too_deep"))
                    else:
                        subdirs.append((e.path, rel, depth + 1))
                    continue
                if name.startswith(".") and not self.include_hidden:
                    yield Entry(e.path, rel, FileOutcome(rel, IGNORED, "hidden"))
                    continue
                if is_link:
                    try:
                        target_is_dir = stat.S_ISDIR(os.stat(e.path).st_mode)
                    except OSError:
                        target_is_dir = False
                    if target_is_dir:
                        yield Entry(e.path, rel + "/", FileOutcome(rel + "/", IGNORED, "dir_symlink"))
                    else:
                        links.append(Entry(e.path, rel, is_link=True))
                    continue
                count += 1
                if count > self.max_files:
                    yield Entry(e.path, rel, FileOutcome(rel, SKIPPED, "too_many_files",
                                                         f"limit is {self.max_files:,} files"))
                    return
                yield Entry(e.path, rel)
            stack.extend(reversed(subdirs))
        # Symlinked files last, so the real file is always the one indexed.
        for link in links:
            yield link


@sources.register("file", label="Single file (e.g. an .mbox mailbox)")
class FileSource:
    def __init__(self, path: str, **_: object) -> None:
        self.path = path

    def __iter__(self) -> Iterator[Entry]:
        yield Entry(self.path, display_name(os.path.basename(self.path)))


for _name, _label in (("gdrive", "Google Drive"), ("notion", "Notion"), ("gmail", "Gmail (IMAP)"),
                      ("onedrive", "OneDrive / SharePoint")):
    sources.add(_name, None, label=_label + " connector", status="roadmap")
