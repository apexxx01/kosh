from __future__ import annotations
import sys; from pathlib import Path; sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src")); sys.path.insert(0, str(Path(__file__).resolve().parent))  # noqa: E402,E702

import gzip
import os
import shutil
import stat
import tempfile
import threading
import unicodedata
import unittest
from unittest import mock

from helpers import engine_for, make_folder, row_for, status_of, unlock_tree

from kosh import chaos
from kosh.engine import Engine, RootError
from kosh.model import SKIPPED, Skip
from kosh.reader import read_bytes as real_read_bytes

IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


class Base(unittest.TestCase):
    def tmp(self) -> str:
        d = tempfile.mkdtemp(prefix="kosh-untidy-")
        self.addCleanup(lambda: (unlock_tree(d), shutil.rmtree(d, ignore_errors=True)))
        return d

    def folder(self, files, **kw):
        """Build a folder, index it, run one search; returns (dir, engine)."""
        d = make_folder(self.tmp(), files)
        eng = engine_for(d, **kw)
        eng.search("anything at all")
        return d, eng

    def assertRow(self, eng, rel, status, code):
        self.assertEqual(status_of(eng, rel), (status, code), row_for(eng, rel))

    def found(self, eng, query, rel=None):
        res = eng.search(query)
        paths = [r["path"] for r in res["results"]]
        if rel is None:
            return res["total"] > 0
        return rel in paths


class TestFileContents(Base):
    def test_empty_file(self):
        _, e = self.folder({"a.txt": b""})
        self.assertRow(e, "a.txt", "empty", "empty")

    def test_whitespace_only(self):
        _, e = self.folder({"a.txt": b"  \t\n\n \r\n   "})
        self.assertRow(e, "a.txt", "empty", "whitespace_only")

    def test_binary_with_nul(self):
        _, e = self.folder({"a.txt": b"looks like text\x00\x00 but is not\x00 really\n"})
        self.assertRow(e, "a.txt", "skipped", "binary")

    def test_gzip_disguised_as_txt(self):
        _, e = self.folder({"a.txt": gzip.compress(b"hello world " * 50)})
        self.assertRow(e, "a.txt", "skipped", "disguised")

    def test_png_disguised(self):
        _, e = self.folder({"a.txt": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(256))})
        self.assertRow(e, "a.txt", "skipped", "disguised")

    def test_utf8_bom(self):
        _, e = self.folder({"a.txt": b"\xef\xbb\xbfhello bomword here\n"})
        self.assertRow(e, "a.txt", "indexed", "ok")
        self.assertTrue(self.found(e, "bomword", "a.txt"))

    def test_utf16_le_bom(self):
        data = b"\xff\xfe" + "the quick utf sixteen lemonade stand".encode("utf-16-le")
        _, e = self.folder({"a.txt": data})
        self.assertRow(e, "a.txt", "warning", "utf16")
        self.assertTrue(self.found(e, "lemonade", "a.txt"))

    def test_utf16_be_bom(self):
        data = b"\xfe\xff" + "the quick utf sixteen marmalade jar".encode("utf-16-be")
        _, e = self.folder({"a.txt": data})
        self.assertRow(e, "a.txt", "warning", "utf16")
        self.assertTrue(self.found(e, "marmalade", "a.txt"))

    def test_utf16_without_bom(self):
        data = "an unmarked utf sixteen pomegranate file".encode("utf-16-le")
        _, e = self.folder({"a.txt": data})
        self.assertRow(e, "a.txt", "warning", "utf16")
        self.assertTrue(self.found(e, "pomegranate", "a.txt"))

    def test_cp1252(self):
        data = "Le café du coin sert un très bon croissant\n".encode("cp1252")
        _, e = self.folder({"a.txt": data})
        self.assertRow(e, "a.txt", "warning", "legacy_encoding")
        self.assertTrue(self.found(e, "cafe", "a.txt"))
        self.assertTrue(self.found(e, "café", "a.txt"))

    def test_mixed_encoding(self):
        data = "naïve café notes ".encode("utf-8") + b"and a stray caf\xe9 byte\n"
        _, e = self.folder({"a.txt": data})
        self.assertRow(e, "a.txt", "warning", "mixed_encoding")
        self.assertTrue(self.found(e, "stray", "a.txt"))

    def test_zero_width_chars_stripped(self):
        _, e = self.folder({"a.txt": "the quar​ter​ly report is ready\n"})
        self.assertRow(e, "a.txt", "warning", "invisible_chars")
        self.assertTrue(self.found(e, "quarterly", "a.txt"))

    def _line_numbers(self, sep: bytes):
        def filler(tag):
            return " ".join("%s%d" % (tag, i) for i in range(10))
        lines = [filler("one"), filler("two"), filler("three"), filler("four") + " needleword " + filler("end")]
        _, e = self.folder({"a.txt": sep.join(l.encode() for l in lines) + sep})
        self.assertRow(e, "a.txt", "indexed", "ok")
        res = e.search("needleword")
        self.assertEqual(res["total"], 1)
        snips = res["results"][0]["snippets"]
        self.assertEqual(snips[0]["line"], 4)
        self.assertIn("needleword", snips[0]["text"])

    def test_crlf_line_numbers(self):
        self._line_numbers(b"\r\n")

    def test_cr_only_line_numbers(self):
        self._line_numbers(b"\r")

    def test_huge_file_over_cap(self):
        body = "alphaword " + "filler " * 700 + "omegaword"
        _, e = self.folder({"a.txt": body}, max_bytes=1024)
        self.assertRow(e, "a.txt", "warning", "truncated")
        self.assertTrue(self.found(e, "alphaword", "a.txt"))
        self.assertFalse(self.found(e, "omegaword"))

    def test_giant_single_line(self):
        body = "lorem ipsum dolor sitamet " * 80000 + "needleatend"
        self.assertGreater(len(body), 2_000_000)
        _, e = self.folder({"a.txt": body})
        self.assertEqual(status_of(e, "a.txt")[0], "warning")
        res = e.search("needleatend")
        self.assertEqual(res["total"], 1)
        for sn in res["results"][0]["snippets"]:
            self.assertLessEqual(len(sn["text"]), 260)
        self.assertIn("needleatend", res["results"][0]["snippets"][0]["text"])

    def test_unknown_extension_text_is_indexed(self):
        _, e = self.folder({"notes.weird": "some strange extension text zebrafish\n"})
        self.assertRow(e, "notes.weird", "indexed", "ok")
        self.assertTrue(self.found(e, "zebrafish", "notes.weird"))

    def test_unknown_binary_extension_not_read(self):
        d = make_folder(self.tmp(), {"pic.png": b"\x89PNG\r\n\x1a\n" + bytes(100)})
        calls = []

        def spy(*a, **k):
            calls.append(a)
            return real_read_bytes(*a, **k)

        with mock.patch("kosh.engine.read_bytes", side_effect=spy):
            e = engine_for(d)
            e.search("pic")
        self.assertEqual(calls, [])
        self.assertRow(e, "pic.png", "skipped", "unsupported")

    def test_docx_corrupt(self):
        _, e = self.folder({"x.docx": b"PK\x03\x04" + bytes(range(256)) * 2})
        self.assertRow(e, "x.docx", "skipped", "corrupt")


class TestFilesystemOddities(Base):
    @unittest.skipIf(IS_ROOT, "root can read anything")
    def test_permission_denied(self):
        d, e0 = self.folder({"ok.txt": "fine text"})
        p = os.path.join(d, "locked.txt")
        with open(p, "w") as fh:
            fh.write("secret text")
        os.chmod(p, 0)
        e = engine_for(d)
        e.search("secret")
        self.assertRow(e, "locked.txt", "skipped", "permission_denied")
        self.assertRow(e, "ok.txt", "indexed", "ok")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no mkfifo")
    def test_named_pipe_does_not_hang(self):
        d = make_folder(self.tmp(), {"ok.txt": "fine text here"})
        os.mkfifo(os.path.join(d, "pipe.txt"))
        box = {}

        def run():
            try:
                e = engine_for(d)
                e.search("fine")
                box["e"] = e
            except BaseException as ex:  # pragma: no cover
                box["err"] = ex

        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(timeout=10)
        self.assertFalse(t.is_alive(), "refresh hung on a named pipe")
        self.assertNotIn("err", box)
        self.assertRow(box["e"], "pipe.txt", "skipped", "not_regular")

    def test_broken_symlink(self):
        d = make_folder(self.tmp(), {"ok.txt": "fine text"})
        os.symlink("does_not_exist.txt", os.path.join(d, "dangling.txt"))
        e = engine_for(d)
        e.search("fine")
        self.assertRow(e, "dangling.txt", "skipped", "broken_symlink")

    def test_symlink_loop(self):
        d = make_folder(self.tmp(), {"ok.txt": "fine text"})
        os.symlink("b.txt", os.path.join(d, "a.txt"))
        os.symlink("a.txt", os.path.join(d, "b.txt"))
        e = engine_for(d)
        e.search("fine")
        self.assertRow(e, "a.txt", "skipped", "symlink_loop")
        self.assertRow(e, "b.txt", "skipped", "symlink_loop")

    def test_directory_named_like_a_file(self):
        _, e = self.folder({"x.txt/inner.txt": "hidden inside matryoshka folder"})
        self.assertRow(e, "x.txt/inner.txt", "indexed", "ok")
        self.assertTrue(self.found(e, "matryoshka", "x.txt/inner.txt"))

    def test_file_deleted_between_scan_and_read(self):
        d = make_folder(self.tmp(), {"gone.txt": "soon deleted", "stay.txt": "still here"})

        def delete_then_read(path, *a, **k):
            if os.path.basename(path) == "gone.txt" and os.path.exists(path):
                os.remove(path)
            return real_read_bytes(path, *a, **k)

        with mock.patch("kosh.engine.read_bytes", side_effect=delete_then_read):
            e = engine_for(d)
        e.search("still")
        self.assertRow(e, "gone.txt", "skipped", "vanished")
        self.assertRow(e, "stay.txt", "indexed", "ok")

    def test_file_vanished_via_patched_reader_skip(self):
        d = make_folder(self.tmp(), {"a.txt": "alpha text"})

        def boom(*a, **k):
            raise Skip(SKIPPED, "vanished")

        with mock.patch("kosh.engine.read_bytes", side_effect=boom):
            e = engine_for(d)
        self.assertRow(e, "a.txt", "skipped", "vanished")

    def test_hidden_and_ignored_dirs(self):
        _, e = self.folder({
            ".secret.txt": "hiddenword here",
            ".git/HEAD": "ref: refs/heads/main\n",
            "node_modules/pkg/readme.txt": "vendored vendoredword",
            "visible.txt": "visible words",
        })
        self.assertRow(e, ".secret.txt", "ignored", "hidden")
        self.assertRow(e, ".git/", "ignored", "ignored_dir")
        self.assertRow(e, "node_modules/", "ignored", "ignored_dir")
        self.assertFalse(self.found(e, "hiddenword"))
        self.assertFalse(self.found(e, "vendoredword"))
        self.assertTrue(self.found(e, "visible"))

    def test_os_metadata_ignored(self):
        _, e = self.folder({
            ".DS_Store": b"\x00\x00\x00\x01Bud1" + bytes(64),
            "._real.txt": b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X" + bytes(32),
            "real.txt": "real content",
        })
        self.assertRow(e, ".DS_Store", "ignored", "os_metadata")
        self.assertRow(e, "._real.txt", "ignored", "os_metadata")
        self.assertRow(e, "real.txt", "indexed", "ok")

    def test_include_hidden_indexes_dotfile(self):
        _, e = self.folder({".secret.txt": "hiddenword here"}, include_hidden=True)
        self.assertRow(e, ".secret.txt", "indexed", "ok")
        self.assertTrue(self.found(e, "hiddenword", ".secret.txt"))


class TestChaosFolder(Base):
    def test_full_chaos_folder_has_zero_mismatches(self):
        d = self.tmp()
        expected = chaos.build(d)
        eng = Engine(d, persist=False)
        eng.refresh()
        eng.search("hackathon")
        rows = {r["path"]: r for r in eng.health()["rows"]}
        dir_rows = [p for p in rows if p.endswith("/")]
        mismatches = []
        matched_rows = set()
        for key, want in expected.items():
            rel = unicodedata.normalize("NFC", key)
            row = rows.get(rel)
            if row is None:
                cover = [p for p in dir_rows if rel.startswith(p)]
                row = rows.get(cover[0]) if cover else None
                if row is not None:
                    matched_rows.add(cover[0])
            else:
                matched_rows.add(rel)
            got = (row["status"], row["code"]) if row else None
            if got != tuple(want):
                mismatches.append((key, want, got))
        self.assertEqual(mismatches, [])
        self.assertEqual(sorted(set(rows) - matched_rows), [], "unexpected extra health rows")
        # a few of the good files must really be searchable
        self.assertTrue(self.found(eng, "chlorophyll", "01_lecture_photosynthesis.txt"))
        self.assertTrue(self.found(eng, "bathyscaphe"))


class TestRootAndInputErrors(Base):
    def test_missing_path(self):
        d = self.tmp()
        with self.assertRaises(RootError) as cm:
            Engine(os.path.join(d, "nope"), persist=False)
        self.assertIn("not found", str(cm.exception).lower())

    def test_unsupported_file_as_root(self):
        d = make_folder(self.tmp(), {"pic.png": b"\x89PNG\r\n\x1a\n" + bytes(20)})
        with self.assertRaises(RootError):
            Engine(os.path.join(d, "pic.png"), persist=False)

    def test_empty_folder(self):
        e = engine_for(self.tmp())
        res = e.search("hello")
        self.assertEqual(res["total"], 0)
        self.assertTrue(res["message"])
        self.assertEqual(e.health()["files"], 0)

    def test_folder_with_only_unreadable_files(self):
        _, e = self.folder({
            "a.txt": gzip.compress(b"x" * 100),
            "b.txt": b"nul\x00bytes\x00here",
            "c.docx": b"PK\x03\x04" + bytes(range(200)),
            "pic.png": b"\x89PNG" + bytes(50),
        })
        res = e.search("hello")
        self.assertEqual(res["total"], 0)
        self.assertGreater(e.health()["counts"]["skipped"], 0)
        self.assertEqual(e.health()["counts"]["skipped"], 4)

    def test_single_mbox_as_root(self):
        d = self.tmp()
        mbox = os.path.join(d, "mail.mbox")
        with open(mbox, "wb") as fh:
            fh.write(b"From a@example.com Mon Jan  1 00:00:00 2024\n"
                     b"From: a@example.com\nTo: b@example.com\nSubject: Quarterly budget\n"
                     b"Date: Mon, 01 Jan 2024 00:00:00 +0000\n\nPlease review the zeppelin plan.\n\n"
                     b"From c@example.com Tue Jan  2 00:00:00 2024\n"
                     b"From: c@example.com\nTo: b@example.com\nSubject: Lunch\n"
                     b"Date: Tue, 02 Jan 2024 00:00:00 +0000\n\nPizza on friday.\n")
        e = Engine(mbox, persist=False)
        e.refresh()
        res = e.search("zeppelin")
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["results"][0]["kind"], "email")
        self.assertEqual(e.search("pizza")["total"], 1)


class TestPersistence(Base):
    def _engine(self, d, idx, **kw):
        return Engine(d, persist=True, index_dir=idx, **kw)

    def test_corrupt_cache_is_rebuilt(self):
        d = make_folder(self.tmp(), {"a.txt": "alpha beta gamma"})
        idx = self.tmp()
        e1 = self._engine(d, idx)
        e1.refresh()
        path = e1._cache_path()
        self.assertTrue(os.path.exists(path))
        with open(path, "wb") as fh:
            fh.write(b"\x00\xff garbage {{{ not json")
        e2 = self._engine(d, idx)
        self.assertTrue(any("rebuilt" in n for n in e2.notes), e2.notes)
        e2.refresh()
        self.assertEqual(e2.search("gamma")["total"], 1)

    def test_truncated_json_cache_is_rebuilt(self):
        d = make_folder(self.tmp(), {"a.txt": "alpha beta gamma"})
        idx = self.tmp()
        e1 = self._engine(d, idx)
        e1.refresh()
        path = e1._cache_path()
        with open(path, "rb") as fh:
            raw = fh.read()
        with open(path, "wb") as fh:
            fh.write(raw[: len(raw) // 2])
        e2 = self._engine(d, idx)
        self.assertTrue(any("rebuilt" in n for n in e2.notes), e2.notes)
        e2.refresh()
        self.assertEqual(e2.search("gamma")["total"], 1)

    def test_cache_with_other_settings_is_ignored(self):
        d = make_folder(self.tmp(), {"a.txt": "alpha beta", "b.txt": "gamma delta"})
        idx = self.tmp()
        e1 = self._engine(d, idx)
        e1.refresh()
        e_same = self._engine(d, idx)
        self.assertEqual(len(e_same.files), 2)  # same signature: loaded
        self.assertEqual(e_same.refresh()["unchanged"], 2)
        e_other = self._engine(d, idx, max_bytes=2048)
        self.assertEqual(e_other.files, {})
        scan = e_other.refresh()
        self.assertEqual(scan["added"], 2)
        self.assertEqual(scan["unchanged"], 0)
        self.assertEqual(e_other.search("gamma")["total"], 1)

    def test_incremental_modify_and_delete(self):
        files = {"a.txt": "alpha one", "b.txt": "bravo two", "c.txt": "charlie three", "d.txt": "delta four"}
        d = make_folder(self.tmp(), files)
        e = engine_for(d)
        scan = e.refresh()
        self.assertEqual((scan["added"], scan["changed"], scan["removed"], scan["unchanged"]), (0, 0, 0, 4))
        with open(os.path.join(d, "b.txt"), "w") as fh:
            fh.write("bravo two plus a brand new tangerine sentence")
        scan = e.refresh()
        self.assertEqual((scan["added"], scan["changed"], scan["removed"], scan["unchanged"]), (0, 1, 0, 3))
        self.assertEqual(e.search("tangerine")["total"], 1)
        os.remove(os.path.join(d, "c.txt"))
        self.assertEqual(e.search("charlie")["total"], 1)
        scan = e.refresh()
        self.assertEqual((scan["added"], scan["changed"], scan["removed"], scan["unchanged"]), (0, 0, 1, 3))
        self.assertEqual(e.search("charlie")["total"], 0)
        make_folder(d, {"e.txt": "echo five"})
        scan = e.refresh()
        self.assertEqual((scan["added"], scan["removed"], scan["unchanged"]), (1, 0, 3))

    @unittest.skipIf(IS_ROOT, "root ignores directory permissions")
    def test_read_only_index_dir(self):
        d = make_folder(self.tmp(), {"a.txt": "alpha beta"})
        idx = self.tmp()
        os.chmod(idx, 0o500)
        e = self._engine(d, idx)
        e.refresh()
        self.assertEqual(e.search("alpha")["total"], 1)
        self.assertTrue(e.stats()["persist_error"])
        self.assertTrue(any("not saved" in n for n in e.health()["notes"]))


if __name__ == "__main__":
    unittest.main()
