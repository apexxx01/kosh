from __future__ import annotations

import gzip
import os
import stat
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kosh import chaos  # noqa: E402

STATUSES = {"indexed", "warning", "empty", "skipped", "ignored"}


def _unlock(root):
    for cur, dirs, files in os.walk(root, followlinks=False):
        try:
            os.chmod(cur, 0o700)
        except OSError:
            pass
        for n in files:
            p = os.path.join(cur, n)
            if os.path.isfile(p) and not os.path.islink(p):
                try:
                    os.chmod(p, 0o600)
                except OSError:
                    pass


class ChaosGeneratorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dest = os.path.join(self._tmp.name, "chaos")

    def tearDown(self):
        _unlock(self._tmp.name)
        self._tmp.cleanup()

    def p(self, rel):
        return os.path.join(self.dest, *rel.split("/"))

    def test_expected_shape(self):
        exp = chaos.build(self.dest, big_file_mb=1)
        self.assertIs(exp.get("01_lecture_photosynthesis.txt") is not None, True)
        for rel, (status, code) in exp.items():
            self.assertIn(status, STATUSES)
            self.assertIsInstance(code, str)
            self.assertTrue(os.path.lexists(self.p(rel)), rel)
        self.assertEqual(chaos.EXPECTED, exp)
        self.assertTrue(os.path.exists(self.p(".kosh-chaos")))

    def test_fifo(self):
        exp = chaos.build(self.dest, big_file_mb=1)
        rel = "36_i_am_a_named_pipe.txt"
        if rel in exp:
            self.assertTrue(stat.S_ISFIFO(os.lstat(self.p(rel)).st_mode))
            self.assertEqual(exp[rel], ("skipped", "not_regular"))

    def test_gzip_is_real(self):
        chaos.build(self.dest, big_file_mb=1)
        with open(self.p("30_secretly_a_gzip.txt"), "rb") as fh:
            raw = fh.read()
        self.assertEqual(raw[:2], b"\x1f\x8b")
        self.assertIn(b"gzip archive", gzip.decompress(raw))

    def test_cp1252_file(self):
        exp = chaos.build(self.dest, big_file_mb=1)
        with open(self.p("07_legacy_windows1252.txt"), "rb") as fh:
            raw = fh.read()
        with self.assertRaises(UnicodeDecodeError):
            raw.decode("utf-8")
        text = raw.decode("cp1252")
        for word in ("naïve", "café", "budget", "€"):
            self.assertIn(word, text)
        self.assertEqual(exp["07_legacy_windows1252.txt"], ("warning", "legacy_encoding"))

    def test_mixed_encoding_and_utf16(self):
        chaos.build(self.dest, big_file_mb=1)
        with open(self.p("09_mixed_encoding_oops.txt"), "rb") as fh:
            raw = fh.read()
        with self.assertRaises(UnicodeDecodeError):
            raw.decode("utf-8")
        self.assertIn("é".encode("utf-8"), raw)  # mostly valid utf-8
        with open(self.p("08_utf16_diary.txt"), "rb") as fh:
            self.assertIn(fh.read(2), (b"\xff\xfe", b"\xfe\xff"))

    def test_nfd_filename(self):
        exp = chaos.build(self.dest, big_file_mb=1)
        nfd = unicodedata.normalize("NFD", "03_café_résumé.txt")
        self.assertNotEqual(nfd, unicodedata.normalize("NFC", nfd))
        self.assertIn(nfd, os.listdir(self.dest))
        self.assertEqual(exp[nfd], ("indexed", "ok"))

    def test_layout_details(self):
        exp = chaos.build(self.dest, big_file_mb=1)
        self.assertTrue(os.path.isdir(self.p("40_folder_pretending.txt")))
        self.assertNotIn("40_folder_pretending.txt", exp)
        self.assertEqual(exp["40_folder_pretending.txt/inner_note.txt"], ("indexed", "ok"))
        deep = [r for r in exp if r.endswith("deep_note.txt")]
        self.assertEqual(len(deep), 1)
        self.assertGreaterEqual(deep[0].count("/"), 31)
        with open(self.p("11_giant_one_line.txt"), "rb") as fh:
            giant = fh.read()
        self.assertNotIn(b"\n", giant)
        self.assertGreater(len(giant), 2 * 1024 * 1024)
        self.assertEqual(giant.count(b"needle"), 1)
        with open(self.p("12_bigger_than_cap.log"), "rb") as fh:
            head = fh.read(1024)
        self.assertIn(b"overflow", head)
        self.assertGreaterEqual(os.path.getsize(self.p("12_bigger_than_cap.log")), 1024 * 1024)
        with open(self.p("._" + unicodedata.normalize("NFD", "03_café_résumé.txt")), "rb") as fh:
            self.assertEqual(fh.read(4), b"\x00\x05\x16\x07")

    def test_symlinks(self):
        exp = chaos.build(self.dest, big_file_mb=1)
        if "37_dangling_symlink.txt" in exp:
            self.assertTrue(os.path.islink(self.p("37_dangling_symlink.txt")))
            self.assertFalse(os.path.exists(self.p("37_dangling_symlink.txt")))
        if "38_loop_a.txt" in exp:
            self.assertEqual(os.readlink(self.p("38_loop_a.txt")), "38_loop_b.txt")

    def test_rebuild_idempotent_with_locked_file(self):
        first = chaos.build(self.dest, big_file_mb=1)
        locked = "35_locked_no_permission.txt"
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            self.assertIn(locked, first)
            self.assertEqual(stat.S_IMODE(os.lstat(self.p(locked)).st_mode), 0)
        second = chaos.build(self.dest, big_file_mb=1)
        third = chaos.build(self.dest, big_file_mb=1)
        self.assertEqual(first, second)
        self.assertEqual(second, third)

    def test_foreign_entry_stops_the_wipe(self):
        # Anything the generator didn't create (even a locked folder) is kept, and the rebuild refuses.
        chaos.build(self.dest, big_file_mb=1)
        stale = os.path.join(self.dest, "stale_dir")
        os.makedirs(stale)
        with open(os.path.join(stale, "x.txt"), "w") as fh:
            fh.write("x")
        os.chmod(stale, 0)
        try:
            with self.assertRaises(ValueError):
                chaos.build(self.dest, big_file_mb=1)
            self.assertTrue(os.path.exists(stale))
        finally:
            os.chmod(stale, 0o700)

    def test_wipe_does_not_follow_symlinks(self):
        outside = os.path.join(self._tmp.name, "outside")
        os.makedirs(outside)
        keep = os.path.join(outside, "keep.txt")
        with open(keep, "w") as fh:
            fh.write("keep")
        chaos.build(self.dest, big_file_mb=1)
        try:
            os.symlink(outside, os.path.join(self.dest, "link_to_outside"))
        except OSError:
            self.skipTest("symlinks not permitted")
        with self.assertRaises(ValueError):
            chaos.build(self.dest, big_file_mb=1)
        self.assertTrue(os.path.exists(keep))
        os.unlink(os.path.join(self.dest, "link_to_outside"))
        chaos.build(self.dest, big_file_mb=1)   # the generator's own symlinks are removed, never followed
        self.assertTrue(os.path.exists(keep))

    def test_refuses_non_empty_without_marker(self):
        os.makedirs(self.dest)
        precious = os.path.join(self.dest, "thesis.txt")
        with open(precious, "w") as fh:
            fh.write("do not delete")
        with self.assertRaises(ValueError):
            chaos.build(self.dest, big_file_mb=1)
        self.assertTrue(os.path.exists(precious))

    def test_empty_existing_dir_is_ok(self):
        os.makedirs(self.dest)
        exp = chaos.build(self.dest, big_file_mb=1)
        self.assertIn("20_empty.txt", exp)


if __name__ == "__main__":
    unittest.main()
