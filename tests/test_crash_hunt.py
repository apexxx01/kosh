"""Regression tests for the crash-hunt findings: each one reproduced first, then fixed."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kosh import chaos  # noqa: E402
from kosh.cli import main as cli_main  # noqa: E402
from kosh.engine import Engine, RootError  # noqa: E402
from kosh.server import AppState, bind, make_handler  # noqa: E402


class SymlinkTests(unittest.TestCase):
    def test_file_symlink_outside_root_is_not_indexed(self):
        with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as root:
            secret = Path(outside, "secret.txt")
            secret.write_text("the vault password is swordfish")
            os.symlink(secret, Path(root, "link.txt"))
            Path(root, "own.txt").write_text("my own note")
            eng = Engine(root, persist=False)
            eng.refresh()
            self.assertEqual(eng.search("swordfish")["total"], 0)
            row = [r for r in eng.health()["rows"] if r["path"] == "link.txt"][0]
            self.assertEqual(row["code"], "outside_folder")

    def test_broken_and_looping_links_do_not_churn(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "a.txt").write_text("note")
            os.symlink(os.path.join(root, "loop"), os.path.join(root, "loop"))
            os.symlink("/nonexistent/kosh-test", os.path.join(root, "broken"))
            eng = Engine(root, persist=False)
            eng.refresh()
            gen = eng.generation
            for _ in range(3):
                r = eng.refresh()
                self.assertEqual((r["added"], r["changed"], r["removed"]), (0, 0, 0))
            self.assertEqual(eng.generation, gen)


class VanishingRootTests(unittest.TestCase):
    def test_engine_reports_missing_root(self):
        tmp = tempfile.mkdtemp()
        Path(tmp, "a.txt").write_text("hello world")
        eng = Engine(tmp, persist=False)
        eng.refresh()
        import shutil
        shutil.rmtree(tmp)
        with self.assertRaises(RootError):
            eng.refresh()
        self.assertTrue(eng.stats()["root_missing"])

    def test_app_status_shows_error_then_recovers(self):
        tmp = tempfile.mkdtemp()
        Path(tmp, "a.txt").write_text("hello world")
        app = AppState(tmp, persist=False, watch_interval=0.05)
        try:
            end = time.time() + 5
            while app.state != "ready" and time.time() < end:
                time.sleep(0.02)
            import shutil
            shutil.rmtree(tmp)
            end = time.time() + 5
            while not app.status()["error"] and time.time() < end:
                time.sleep(0.02)
            self.assertIn("moved or deleted", app.status()["error"])
            os.makedirs(tmp)
            Path(tmp, "b.txt").write_text("back again")
            end = time.time() + 5
            while app.status()["error"] and time.time() < end:
                time.sleep(0.02)
            self.assertIsNone(app.status()["error"])
        finally:
            app._stop.set()


class TamperedCacheTests(unittest.TestCase):
    def _cache(self, root, home):
        eng = Engine(root, index_dir=home)
        eng.refresh()
        return eng._cache_path()

    def test_tampered_body_triggers_rebuild(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as home:
            Path(root, "a.txt").write_text("alpha beta gamma")
            path = self._cache(root, home)
            raw = Path(path).read_bytes()
            self.assertIn(b'"kind":"note"', raw)
            Path(path).write_bytes(raw.replace(b'"kind":"note"', b'"kinx":"note"', 1))
            eng = Engine(root, index_dir=home)
            eng.refresh()
            self.assertTrue(any("rebuilt" in n for n in eng.notes))
            self.assertEqual(eng.search("alpha")["total"], 1)
            eng.stats()  # must not raise

    def test_structurally_bad_but_checksummed_cache_is_rejected(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as home:
            Path(root, "a.txt").write_text("alpha beta gamma")
            path = self._cache(root, home)
            with open(path, "rb") as f:
                header = json.loads(f.readline())
                body = json.loads(f.read())
            first = next(iter(body["store"]["meta"]))
            del body["store"]["meta"][first]["kind"]
            import hashlib
            data = json.dumps(body).encode()
            header["sha256"] = hashlib.sha256(data).hexdigest()
            Path(path).write_bytes(json.dumps(header).encode() + b"\n" + data)
            eng = Engine(root, index_dir=home)
            eng.refresh()
            self.assertTrue(any("rebuilt" in n for n in eng.notes))
            self.assertEqual(eng.search("alpha")["total"], 1)


class ChaosSafetyTests(unittest.TestCase):
    def test_rebuild_refuses_when_user_added_files(self):
        with tempfile.TemporaryDirectory() as base:
            dest = os.path.join(base, "chaos")
            chaos.build(dest, big_file_mb=1)
            Path(dest, "my-precious-work.txt").write_text("do not delete")
            with self.assertRaises(ValueError):
                chaos.build(dest, big_file_mb=1)
            self.assertTrue(Path(dest, "my-precious-work.txt").exists())

    def test_rebuild_of_untouched_chaos_folder_works(self):
        with tempfile.TemporaryDirectory() as base:
            dest = os.path.join(base, "chaos")
            first = chaos.build(dest, big_file_mb=1)
            second = chaos.build(dest, big_file_mb=1)
            self.assertEqual(set(first), set(second))

    def test_marker_from_older_version_is_still_rebuildable(self):
        with tempfile.TemporaryDirectory() as base:
            dest = os.path.join(base, "chaos")
            chaos.build(dest, big_file_mb=1)
            Path(dest, chaos.MARKER).write_text("This folder is generated test data and may be wiped at any time.\n")
            self.assertTrue(chaos.build(dest, big_file_mb=1))

    def test_refuses_symlinked_destination(self):
        with tempfile.TemporaryDirectory() as base:
            real = os.path.join(base, "real")
            os.makedirs(real)
            Path(real, "keep.txt").write_text("keep")
            link = os.path.join(base, "link")
            os.symlink(real, link)
            with self.assertRaises(ValueError):
                chaos.build(link, big_file_mb=1)
            self.assertTrue(Path(real, "keep.txt").exists())


class ApiInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        os.environ["KOSH_HOME"] = cls.home.name
        cls.tmp = tempfile.TemporaryDirectory()
        for i in range(5):
            Path(cls.tmp.name, f"n{i}.txt").write_text(f"note {i} about apples")
        cls.app = AppState(cls.tmp.name, persist=False)
        end = time.time() + 5
        while cls.app.state != "ready" and time.time() < end:
            time.sleep(0.02)
        import threading
        cls.httpd, cls.port = bind(lambda ref: make_handler(cls.app, ref), 18865)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.app._stop.set()
        os.environ.pop("KOSH_HOME", None)
        cls.tmp.cleanup()
        cls.home.cleanup()

    def req(self, path, method="GET", body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, data=body,
                                   headers={"X-Kosh": "1", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as e:
            with e:
                raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw

    def test_unknown_ranker_is_400(self):
        for r in ("evil", "semantic"):
            self.assertEqual(self.req(f"/api/search?q=apples&ranker={r}")[0], 400)

    def test_limit_is_clamped(self):
        self.assertEqual(len(self.req("/api/search?q=apples&limit=-5")[1]["results"]), 1)
        self.assertEqual(len(self.req("/api/search?q=apples&limit=0")[1]["results"]), 1)
        self.assertLessEqual(len(self.req("/api/search?q=apples&limit=99999")[1]["results"]), 200)

    def test_other_methods_are_405_json(self):
        for m in ("PUT", "DELETE", "OPTIONS"):
            code, body = self.req("/api/search", method=m)
            self.assertEqual(code, 405)
            self.assertIn("error", body)

    def test_every_static_route_serves(self):
        from kosh.server import STATIC
        for route in STATIC:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{route}") as r:
                self.assertEqual(r.status, 200, route)
                self.assertTrue(r.read(), route)

    def test_folder_path_must_be_text(self):
        for bad in (b'{"path": 123}', b'{"path": ["/tmp"]}'):
            self.assertEqual(self.req("/api/folder", "POST", bad)[0], 400)


class PortTests(unittest.TestCase):
    def test_bad_port_is_friendly(self):
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for port in ("99999", "-1", "0"):
                self.assertEqual(cli_main(["serve", "--no-open", "--port", port]), 2)
        self.assertIn("not valid", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


if __name__ == "__main__":
    unittest.main()
