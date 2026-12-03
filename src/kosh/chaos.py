"""Chaos folder generator.

Creates a folder full of awkward files (odd encodings, binaries in disguise,
permission problems, symlink loops, named pipes, deep nesting, OS junk ...)
so a search tool can be pointed at it and must survive every entry and
produce an honest health report.

``build(dest)`` returns ``{relative_posix_path: (status, code)}`` describing
what a correct search tool should report for each entry that was created.
"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import stat
import unicodedata

from . import APP_NAME
from typing import Dict, Tuple

MARKER = ".kosh-chaos"

# Status vocabulary.
INDEXED = "indexed"
WARNING = "warning"
EMPTY = "empty"
SKIPPED = "skipped"
IGNORED = "ignored"

# Filled (in place) by build(): relative posix path -> (status, code).
EXPECTED: Dict[str, Tuple[str, str]] = {}


# --------------------------------------------------------------------------
# wiping
# --------------------------------------------------------------------------

def _unlock_tree(root: str) -> None:
    """chmod back anything (000 files/dirs) that would block removal.

    Never follows symlinks.
    """
    stack = [root]
    while stack:
        cur = stack.pop()
        try:
            os.chmod(cur, 0o700)
            names = os.listdir(cur)
        except OSError:
            continue
        for name in names:
            p = os.path.join(cur, name)
            try:
                mode = os.lstat(p).st_mode
            except OSError:
                continue
            if stat.S_ISDIR(mode):
                stack.append(p)
            elif stat.S_ISREG(mode):
                try:
                    os.chmod(p, 0o600)
                except OSError:
                    pass


def _wipe_contents(dest: str) -> None:
    _unlock_tree(dest)
    for name in os.listdir(dest):
        p = os.path.join(dest, name)
        st = os.lstat(p)
        if stat.S_ISDIR(st.st_mode):
            shutil.rmtree(p)
        else:
            os.unlink(p)  # files, fifos, symlinks (never followed)


# --------------------------------------------------------------------------
# writing helpers
# --------------------------------------------------------------------------

def _join(dest: str, rel: str) -> str:
    return os.path.join(dest, *rel.split("/"))


def _record(rel: str, status: str, code: str) -> None:
    EXPECTED[rel] = (status, code)


def _write(dest: str, rel: str, data: bytes, status: str, code: str) -> bool:
    path = _join(dest, rel)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
    except OSError:
        return False
    _record(rel, status, code)
    return True


def _text(s: str) -> bytes:
    return s.encode("utf-8")


# --------------------------------------------------------------------------
# entries
# --------------------------------------------------------------------------

def _good_files(dest: str) -> None:
    _write(dest, "01_lecture_photosynthesis.txt", _text(
        "Biology 101 - Lecture 4: Photosynthesis\n\n"
        "Today we covered how chlorophyll absorbs red and blue light and\n"
        "reflects green. The light-dependent reactions happen in the thylakoid\n"
        "membranes; the Calvin cycle happens in the stroma.\n"
        "Exam tip from the professor: know the equation by heart.\n"
    ), INDEXED, "ok")

    crlf = (
        "Study group meeting notes\r\n"
        "Attendees: Asha, Dev, Meera, Rohan\r\n"
        "We did not reach a quorum so the vote on the project topic moved\r\n"
        "to Thursday. Action items: Dev books the library room,\r\n"
        "Meera shares the slides.\r\n"
    )
    _write(dest, "02_meeting_notes_windows_CRLF.txt", _text(crlf), INDEXED, "ok")

    nfd_name = unicodedata.normalize("NFD", "03_café_résumé.txt")
    _write(dest, nfd_name, _text(
        "Part-time job application - draft résumé\n"
        "Worked weekends at the café near campus. Learned to talk\n"
        "like a sommelier about coffee: notes of cherry, cocoa, citrus.\n"
    ), INDEXED, "ok")

    _write(dest, "04_日本語メモ.txt", _text(
        "日本語の授業メモ\n"
        "今日の単語: 積読 (tsundoku) - buying books and never reading them.\n"
        "来週は漢字の小テストがあります。頑張ろう！\n"
        "Reminder: practice kanji for 20 minutes every day.\n"
    ), INDEXED, "ok")

    _write(dest, "05_मराठी_notes.txt", _text(
        "माझी सेमिस्टर डायरी\n"
        "आज पाऊस खूप पडला. The monsoon arrived two weeks early this year.\n"
        "मला चहा आणि भजी खूप आवडतात. Hostel mess served khichdi again.\n"
        "आज हिंदी में भी कुछ लिखता हूँ: मौसम बहुत सुहावना है।\n"
    ), INDEXED, "ok")

    _write(dest, "06_emoji_\U0001F680_ideas.txt", _text(
        "Startup ideas for the hackathon \U0001F680\U0001F4A1\n"
        "1. A rocketship budget tracker for students \U0001F4B8\n"
        "2. Mess-menu voting app \U0001F35B\n"
        "3. Lost-and-found for campus umbrellas ☔\n"
    ), INDEXED, "ok")


def _warning_files(dest: str, big_file_mb: int) -> None:
    cp1252_text = (
        "Semester budget — draft\r\n"
        "I called my first plan “naïve” and I was right.\r\n"
        "My café coffee habit: €45 per month. The total budget is €620.\r\n"
        "It’s tighter than I thought.\r\n"
    )
    _write(dest, "07_legacy_windows1252.txt", cp1252_text.encode("cp1252"),
           WARNING, "legacy_encoding")

    diary = (
        "Dear diary,\n"
        "Today was the first day of the new semester. The diary habit starts\n"
        "now. Wrote three pages about the new timetable.\n"
    )
    _write(dest, "08_utf16_diary.txt", diary.encode("utf-16"),  # BOM included
           WARNING, "utf16")

    parts = [
        _text("Hackathon retro: we built a campus bus tracker in 24 hours.\n"),
        _text("The team caf"), _text("é"), _text(" served great espresso, "
              "and naïve optimism kept us going.\n"),
        _text("Judges loved the démo, and the müsli breakfast was free. "),
        b"Our teammate J\xfcrgen wrote his name in cp1252 ",  # raw 0xFC
        _text("while "), b"Ren\xe9 did the same. ",            # raw 0xE9
        _text("Final result: second place at the hackathon. "
              "Crème brûlée for everyone.\n"),
        b"Spliced in later: caf\xe9 receipt.\n",              # raw 0xE9
    ]
    _write(dest, "09_mixed_encoding_oops.txt", b"".join(parts),
           WARNING, "mixed_encoding")

    _write(dest, "10_zero_width_ghost.txt", _text(
        "Ghost text with hidden characters\n"
        "These words are in​vis​ible to the eye but not to a parser.\n"
        "A plain invisible word sits here too, next to zero​width​spaces.\n"
        "Copy-pasted from a web page, probably.\n"
    ), WARNING, "invisible_chars")

    sentence = ("The quick brown fox jumps over the lazy dog while the student "
                "rereads the lecture slides again. ")
    target = 3 * 1024 * 1024
    body = sentence * (target // len(sentence))
    giant = body + "Finally, buried near the end, the needle appears. " + sentence * 3
    _write(dest, "11_giant_one_line.txt", _text(giant.rstrip()),
           WARNING, "long_line")

    _write_big_log(dest, "12_bigger_than_cap.log", big_file_mb)

    _write(dest, "13_utf8_with_bom.txt", b"\xef\xbb\xbf" + _text(
        "Notes saved by an editor that adds a bom at the start.\n"
        "Reading list: three novels and one textbook.\n"
    ), INDEXED, "ok")


def _write_big_log(dest: str, rel: str, big_file_mb: int) -> None:
    """Write ~big_file_mb MB of text in chunks (never the whole thing in memory)."""
    path = _join(dest, rel)
    total = max(int(big_file_mb), 0) * 1024 * 1024
    head = _text(
        "Build log from the overflow incident: this file is deliberately larger\n"
        "than the indexing size cap, so only its beginning can be searched.\n"
    )
    line = _text("2024-03-01 12:00:00 INFO  worker heartbeat ok, queue length 0, "
                 "nothing to report.\n")
    chunk = line * 4096  # ~300 KB
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(head)
            written = len(head)
            while written < total:
                piece = chunk if total - written >= len(chunk) else chunk[: total - written]
                fh.write(piece)
                written += len(piece)
    except OSError:
        return
    _record(rel, WARNING, "truncated")


def _empty_files(dest: str) -> None:
    _write(dest, "20_empty.txt", b"", EMPTY, "empty")
    _write(dest, "21_only_whitespace.txt", b"   \t\t\n\n  \n\t \r\n     \n", EMPTY,
           "whitespace_only")


def _skipped_files(dest: str) -> None:
    _write(dest, "30_secretly_a_gzip.txt",
           gzip.compress(_text("This looks like text but it is a gzip archive.\n" * 50)),
           SKIPPED, "disguised")
    _write(dest, "31_fake_image.txt",
           b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + os.urandom(256),
           SKIPPED, "disguised")
    _write(dest, "32_actually_a_pdf.txt",
           b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
           b"trailer\n<< /Root 1 0 R >>\n%%EOF\n",
           SKIPPED, "disguised")
    _write(dest, "33_random_binary.dat", b"\x00\x01\x02\x00" + os.urandom(4096),
           SKIPPED, "unsupported")
    _write(dest, "34_nul_bytes_inside.txt",
           b"Looks like a normal note\x00\x00 but has NUL bytes\x00 inside it.\n"
           b"More text follows\x00\x00\x00 and more.\n",
           SKIPPED, "binary")

    # chmod 000 (root can read anything, so only expect a failure when it is real).
    rel = "35_locked_no_permission.txt"
    path = _join(dest, rel)
    try:
        with open(path, "wb") as fh:
            fh.write(_text("Private note nobody may read.\n"))
        os.chmod(path, 0)
        euid = os.geteuid() if hasattr(os, "geteuid") else 0
        unreadable = False
        if euid != 0:
            try:
                with open(path, "rb"):
                    pass
            except PermissionError:
                unreadable = True
            except OSError:
                unreadable = False
        if unreadable:
            _record(rel, SKIPPED, "permission_denied")
    except OSError:
        pass

    rel = "36_i_am_a_named_pipe.txt"
    try:
        os.mkfifo(_join(dest, rel))
        _record(rel, SKIPPED, "not_regular")
    except (OSError, AttributeError, NotImplementedError):
        pass

    rel = "37_dangling_symlink.txt"
    try:
        os.symlink("this_target_does_not_exist.txt", _join(dest, rel))
        _record(rel, SKIPPED, "broken_symlink")
    except (OSError, AttributeError, NotImplementedError):
        pass

    try:
        os.symlink("38_loop_b.txt", _join(dest, "38_loop_a.txt"))
        _record("38_loop_a.txt", SKIPPED, "symlink_loop")
    except (OSError, AttributeError, NotImplementedError):
        pass
    try:
        os.symlink("38_loop_a.txt", _join(dest, "38_loop_b.txt"))
        _record("38_loop_b.txt", SKIPPED, "symlink_loop")
    except (OSError, AttributeError, NotImplementedError):
        pass

    _write(dest, "39_corrupt_document.docx", b"PK\x03\x04" + os.urandom(512),
           SKIPPED, "corrupt")

    _write(dest, "40_folder_pretending.txt/inner_note.txt", _text(
        "A note hiding inside a folder that pretends to be a text file.\n"
        "Like a matryoshka doll: folders within files within folders.\n"
    ), INDEXED, "ok")


def _ignored_files(dest: str) -> None:
    _write(dest, ".DS_Store",
           b"\x00\x00\x00\x01Bud1\x00\x00\x10\x00\x00\x00\x08\x00" + os.urandom(128),
           IGNORED, "os_metadata")
    _write(dest, "._" + unicodedata.normalize("NFD", "03_café_résumé.txt"),
           b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        \x00" + b"\x00" * 64,
           IGNORED, "os_metadata")
    _write(dest, ".hidden_note.txt", _text("A dotfile note that should be left alone.\n"),
           IGNORED, "hidden")
    _write(dest, "node_modules/left-pad/readme.txt",
           _text("left-pad: pads strings on the left. Vendored dependency docs.\n"),
           IGNORED, "ignored_dir")
    _write(dest, ".git/HEAD", b"ref: refs/heads/main\n", IGNORED, "ignored_dir")

    levels = "/".join("level_%02d" % i for i in range(1, 31))
    _write(dest, "deeply/nested/" + levels + "/deep_note.txt", _text(
        "Thirty folders down. The bathyscaphe reached the bottom of the\n"
        "directory tree and found a single note.\n"
    ), INDEXED, "ok")


# --------------------------------------------------------------------------
# public API
# --------------------------------------------------------------------------

def build(dest: str, big_file_mb: int = 12) -> dict:
    """Wipe and (re)create ``dest`` as the chaos folder.

    Returns ``{relpath: (status, code)}`` for every entry created, describing
    what a correct search tool should report.  Entries the OS refuses to create
    are skipped and left out of the result.

    Raises ValueError if ``dest`` is a non-empty folder lacking the
    ``.kosh-chaos`` marker (so a real folder is never wiped).
    """
    dest = os.fspath(dest)
    if os.path.islink(dest):
        raise ValueError("refusing to use %r: it is a shortcut (symlink); give a real folder" % dest)
    if os.path.lexists(dest) and not os.path.isdir(dest):
        raise ValueError("destination exists and is not a folder: %s" % dest)
    if os.path.isdir(dest):
        present = set(os.listdir(dest))
        if present:
            marker = os.path.join(dest, MARKER)
            if not os.path.lexists(marker):
                raise ValueError(
                    "refusing to wipe %r: it is not empty and has no %s marker"
                    % (dest, MARKER))
            # Only ever delete what we created last time; anything you added yourself stops the wipe.
            manifest = _read_manifest(marker)
            # A marker without a manifest was written by an older version, which always wiped the folder;
            # keep that behaviour for it. With a manifest, only what we created may be deleted.
            foreign = [] if manifest is None else sorted(present - set(manifest) - {MARKER})
            if foreign:
                raise ValueError(
                    "refusing to wipe %r: it contains things %s didn't create (%s). "
                    "Move them out or pick another folder." % (dest, APP_NAME, ", ".join(foreign[:5])))
            _wipe_contents(dest)
    else:
        os.makedirs(dest)

    with open(os.path.join(dest, MARKER), "w", encoding="utf-8") as fh:
        fh.write("This folder is generated test data and may be wiped at any time.\n")

    EXPECTED.clear()
    _good_files(dest)
    _warning_files(dest, big_file_mb)
    _empty_files(dest)
    _skipped_files(dest)
    _ignored_files(dest)
    names = sorted(n for n in os.listdir(dest) if n != MARKER)
    with open(os.path.join(dest, MARKER), "a", encoding="utf-8") as fh:
        fh.write("created:\n" + "".join(json.dumps(n) + "\n" for n in names))
    return dict(EXPECTED)


def _read_manifest(marker: str):
    """Names this generator created last time, or None for a marker from a version without manifests."""
    try:
        with open(marker, "r", encoding="utf-8") as fh:
            parts = fh.read().split("created:\n", 1)
    except (OSError, UnicodeDecodeError):
        return []
    if len(parts) != 2:
        return None
    out = []
    for line in parts[1].splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out
