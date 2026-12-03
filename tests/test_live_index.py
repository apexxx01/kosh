"""Live index: the background watcher picks up new, edited and deleted files without a restart."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kosh.server import AppState  # noqa: E402


def wait_for(pred, timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


class LiveIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = tempfile.TemporaryDirectory()
        os.environ["KOSH_HOME"] = self.home.name
        Path(self.tmp.name, "first.txt").write_text("an ordinary note about lectures")
        self.app = AppState(self.tmp.name, persist=False, watch_interval=0.1)
        self.assertTrue(wait_for(lambda: self.app.state == "ready"))

    def tearDown(self):
        self.app._stop.set()
        os.environ.pop("KOSH_HOME", None)
        self.tmp.cleanup()
        self.home.cleanup()

    def total(self, q):
        return self.app.engine.search(q)["total"]

    def test_new_file_becomes_searchable(self):
        Path(self.tmp.name, "new.txt").write_text("the flamingo protocol")
        self.assertTrue(wait_for(lambda: self.total("flamingo") == 1))
        self.assertTrue(any(e.get("added") for e in self.app.events if e["kind"] == "update"))

    def test_edit_and_delete(self):
        p = Path(self.tmp.name, "first.txt")
        time.sleep(0.02)
        p.write_text("an ordinary note about pelicans now")
        os.utime(p, None)
        self.assertTrue(wait_for(lambda: self.total("pelicans") == 1))
        self.assertEqual(self.total("lectures"), 0)
        p.unlink()
        self.assertTrue(wait_for(lambda: self.total("pelicans") == 0))

    def test_atomic_save_with_hidden_temp_file(self):
        # Editors like TextEdit write a hidden temp file and rename it over the original.
        tmpf = Path(self.tmp.name, ".sb-temp-123")
        tmpf.write_text("draft with walrus")
        os.replace(tmpf, Path(self.tmp.name, "saved.txt"))
        self.assertTrue(wait_for(lambda: self.total("walrus") == 1))
        rows = self.app.engine.health()["rows"]
        self.assertFalse(any(r["path"].startswith(".sb-temp") for r in rows if r["status"] != "ignored"))

    def test_folder_vanishing_does_not_kill_watcher(self):
        import shutil
        shutil.rmtree(self.tmp.name)
        time.sleep(0.4)
        self.assertIn(self.app.state, ("ready",))
        os.makedirs(self.tmp.name)
        Path(self.tmp.name, "back.txt").write_text("resurrection note")
        self.assertTrue(wait_for(lambda: self.total("resurrection") == 1))


if __name__ == "__main__":
    unittest.main()
