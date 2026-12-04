"""Round-1 crash-hunt findings: each reproduced first, then fixed."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import engine_for, make_folder, row_for  # noqa: E402

from kosh.cli import main as cli_main  # noqa: E402
from kosh.engine import Cancelled, Engine, RootError  # noqa: E402
from kosh.ext_email import _parse_message  # noqa: E402
from kosh.plugins import PluginError, load_plugin  # noqa: E402
from kosh.server import AppState, bind, make_handler  # noqa: E402
from kosh.snippets import make_snippets  # noqa: E402
from kosh.text import tokenize  # noqa: E402


def _cli(*argv):
    err = io.StringIO()
    with redirect_stderr(err):
        rc = cli_main(list(argv))
    return rc, err.getvalue()


class ScriptTests(unittest.TestCase):
    """F5: words in Indian scripts, Thai and decomposed accents stay whole."""

    def test_indic_words_are_not_split_at_vowel_signs(self):
        for text, words in (("नमस्ते मराठी भाषा।", ["नमस्ते", "मराठी", "भाषा"]),
                            ("தமிழ் மொழி", ["தமிழ்", "மொழி"]),
                            ("ಕನ್ನಡ ಭಾಷೆ", ["ಕನ್ನಡ", "ಭಾಷೆ"])):
            self.assertEqual([text[t.start:t.end] for t in tokenize(text)], words)

    def test_decomposed_accents_match_composed_queries(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_folder(tmp, {"nfd.txt": unicodedata.normalize("NFD", "crème brûlée from Müller's café"),
                              "nfc.txt": "crème brûlée recipe"})
            eng = engine_for(tmp)
            for q in ("crème", "creme", "brulee", "muller"):
                paths = {r["path"] for r in eng.search(q)["results"]}
                self.assertIn("nfd.txt", paths, q)

    def test_hindi_search_and_whole_word_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_folder(tmp, {"m.txt": "आज मराठी भाषा दिवस आहे. सर्वांना शुभेच्छा.", "e.txt": "english only"})
            r = engine_for(tmp).search("मराठी")
            self.assertEqual(r["results"][0]["path"], "m.txt")
            snip = r["results"][0]["snippets"][0]
            a, b = snip["highlights"][0]
            self.assertEqual(snip["text"][a:b], "मराठी")


class PluginMisuseTests(unittest.TestCase):
    """F1: a plug-in calling sys.exit must not stop the build or leave the app stuck."""

    def _plugin(self, tmp, body):
        p = Path(tmp, "p.py")
        p.write_text("from kosh.registry import extractors\n" + body)
        return str(p)

    def test_sys_exit_inside_an_extractor_becomes_a_health_row(self):
        with tempfile.TemporaryDirectory() as plug, tempfile.TemporaryDirectory() as tmp:
            load_plugin(self._plugin(plug, '@extractors.register(".sysexit", label="t", kind="note")\n'
                                           "def f(path, raw):\n    raise SystemExit(3)\n"))
            make_folder(tmp, {"g.sysexit": "x", "fine.txt": "a fine note"})
            eng = engine_for(tmp)
            self.assertEqual(eng.search("fine")["total"], 1)
            row = row_for(eng, "g.sysexit")
            self.assertEqual((row["status"], row["code"]), ("skipped", "reader_failed"))

    def test_sys_exit_at_load_is_a_plugin_error(self):
        with tempfile.TemporaryDirectory() as plug:
            with self.assertRaises(PluginError):
                load_plugin(self._plugin(plug, "raise SystemExit(5)\n"))

    def test_serve_with_unknown_ranker_fails_before_starting(self):
        rc, err = _cli("serve", "--no-open", "--ranker", "bogus", "--port", "18871")
        self.assertEqual(rc, 2)
        self.assertIn("bm25", err)


class CancelTests(unittest.TestCase):
    """F2: switching folder mid-build stops the old build."""

    def test_refresh_stops_when_cancelled(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_folder(tmp, {f"n{i}.txt": f"note {i}" for i in range(300)})
            eng = Engine(tmp, persist=False)
            with self.assertRaises(Cancelled):
                eng.refresh(cancelled=lambda: True)
            self.assertLess(len(eng.files), 300)

    def test_superseded_build_does_not_finish(self):
        with tempfile.TemporaryDirectory() as big, tempfile.TemporaryDirectory() as small, \
                tempfile.TemporaryDirectory() as home:
            os.environ["KOSH_HOME"] = home
            try:
                make_folder(big, {f"d{i // 100}/n{i}.txt": f"big note {i} " * 50 for i in range(3000)})
                make_folder(small, {"a.txt": "small folder"})
                built = []
                orig = Engine.refresh

                def spy(self, *a, **k):
                    try:
                        return orig(self, *a, **k)
                    finally:
                        built.append((self.root, len(self.files)))
                Engine.refresh = spy
                try:
                    app = AppState(big, persist=False, watch_interval=60)
                    time.sleep(0.05)
                    app.switch(small)
                    end = time.time() + 10
                    while (app.state != "ready" or not app.engine or app.engine.root != os.path.realpath(small)
                           and app.engine.root != small) and time.time() < end:
                        time.sleep(0.02)
                    time.sleep(0.3)
                finally:
                    Engine.refresh = orig
                    app._stop.set()
                self.assertEqual(app.status()["docs"], 1)
                big_runs = [n for r, n in built if os.path.basename(r) == os.path.basename(big)]
                self.assertTrue(big_runs and big_runs[0] < 3000, built)
            finally:
                os.environ.pop("KOSH_HOME", None)


class SlowInputTests(unittest.TestCase):
    """F3/F4: one degenerate file must not make searches slow."""

    def test_million_hits_snippet_is_fast(self):
        text = "kappa " * 200000
        hits = [(i, 0) for i in range(200000)]
        t = time.time()
        r = make_snippets(text, list(range(0, len(text), 6 * 64)), hits, lambda s: s == "kappa")
        self.assertLess(time.time() - t, 1.0)
        self.assertGreater(r["more"], 190000)

    def test_giant_email_header_is_capped(self):
        msg = b"From: a@b.c\nSubject: " + b"kappa " * 500000 + b"\n\nthe body survives\n"
        t = time.time()
        doc = _parse_message(msg)
        self.assertLess(time.time() - t, 2.0)
        self.assertIn("the body survives", doc.text)
        self.assertEqual(doc.warnings[0][0], "partial")


class SmallFixesTests(unittest.TestCase):
    def test_bench_arguments_are_checked(self):
        for argv in (["--sizes", "0"], ["--sizes", "abc"], ["--queries", "0"], ["--sizes", ""]):
            rc, err = _cli("bench", *argv, "--out", os.devnull)
            self.assertEqual(rc, 2, argv)
            self.assertNotIn("Traceback", err)

    def test_null_byte_path_is_friendly(self):
        with self.assertRaises(RootError) as cm:
            Engine._check_root("abc\x00def")
        self.assertNotIn(os.getcwd(), str(cm.exception))

    def test_checksummed_cache_with_bad_checkpoints_is_rebuilt(self):
        import hashlib
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as home:
            Path(root, "a.txt").write_text("alpha beta gamma")
            eng = Engine(root, index_dir=home)
            eng.refresh()
            path = eng._cache_path()
            with open(path, "rb") as f:
                header = json.loads(f.readline())
                body = json.loads(f.read())
            cps = body["store"]["checkpoints"]
            for k in cps:
                cps[k] = ["x"]
            data = json.dumps(body).encode()
            header["sha256"] = hashlib.sha256(data).hexdigest()
            Path(path).write_bytes(json.dumps(header).encode() + b"\n" + data)
            eng = Engine(root, index_dir=home)
            eng.refresh()
            self.assertEqual(eng.search("alpha")["total"], 1)

    def test_reindex_after_folder_moved_is_friendly(self):
        home = tempfile.TemporaryDirectory()
        os.environ["KOSH_HOME"] = home.name
        tmp = tempfile.mkdtemp()
        Path(tmp, "a.txt").write_text("hello")
        app = AppState(tmp, persist=False, watch_interval=60)
        try:
            end = time.time() + 5
            while app.state != "ready" and time.time() < end:
                time.sleep(0.02)
            httpd, port = bind(lambda ref: make_handler(app, ref), 18872)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            import shutil
            shutil.rmtree(tmp)
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/reindex", method="POST", data=b"{}",
                                         headers={"X-Kosh": "1", "Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req)
            with cm.exception as e:
                self.assertEqual(e.code, 409)
                self.assertIn("moved or deleted", json.loads(e.read())["error"])
            httpd.shutdown()
            httpd.server_close()
        finally:
            app._stop.set()
            os.environ.pop("KOSH_HOME", None)
            home.cleanup()


if __name__ == "__main__":
    unittest.main()


class RecentFolderTests(unittest.TestCase):
    def test_temporary_folders_are_not_remembered(self):
        from kosh import server
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as scratch:
            os.environ["KOSH_HOME"] = home
            try:
                server._remember_folder(scratch)
                self.assertNotIn(scratch, server._recent())
                keep = str(Path(__file__).resolve().parents[1] / "src" / "kosh" / "demo" / "semester")
                server._remember_folder(keep)
                Path(server._recent_path()).write_text(json.dumps([keep, scratch, "/private/tmp/x"]))
                self.assertEqual(server._recent(), [keep])
            finally:
                os.environ.pop("KOSH_HOME", None)
