"""Core behaviour: tokenizer, stemmer, ranking order, receipts, snippets, spelling, CLI, API."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kosh import cli  # noqa: E402
from kosh.engine import Engine  # noqa: E402
from kosh.query import parse  # noqa: E402
from kosh.spell import Speller, damerau  # noqa: E402
from kosh.text import stem, term_of, tokenize  # noqa: E402

DEMO = str(Path(__file__).resolve().parents[1] / "src" / "kosh" / "demo" / "semester")


def build(files):
    tmp = tempfile.TemporaryDirectory()
    for name, content in files.items():
        p = Path(tmp.name) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    eng = Engine(tmp.name, persist=False)
    eng.refresh()
    return tmp, eng


def top(eng, q, n=3, **kw):
    return [r["path"] for r in eng.search(q, limit=n, **kw)["results"]]


class TextTests(unittest.TestCase):
    def test_stemmer_conflates_inflections(self):
        for group in (["search", "searches", "searching", "searched"], ["study", "studies", "studied"],
                      ["run", "running"], ["stop", "stopped"], ["note", "notes", "noted"],
                      ["box", "boxes"], ["class", "classes"]):
            self.assertEqual(len({stem(w) for w in group}), 1, group)

    def test_stemmer_leaves_short_numbers_and_scripts_alone(self):
        for w in ("is", "us", "bus", "2024", "日本", "मराठी", "status"):
            self.assertEqual(stem(w), w)

    def test_tokens_keep_offsets_and_positions(self):
        text = "Hello, wörld! E-mail riya@example.com at 10:30."
        toks = list(tokenize(text))
        for t in toks:
            self.assertGreater(t.end, t.start)
        self.assertIn("riya@example.com", [t.term for t in toks])
        self.assertIn("10:30", [t.term for t in toks])
        self.assertEqual([t.pos for t in toks], list(range(len(toks))))

    def test_accents_fold_for_latin_only(self):
        self.assertEqual(term_of("Café"), term_of("cafe"))
        self.assertEqual(term_of("RÉSUMÉ"), term_of("resume"))
        self.assertNotEqual(term_of("मराठी"), "")

    def test_no_substring_matches(self):
        tmp, eng = build({"a.txt": "I like brunch and prune juice", "b.txt": "running every morning"})
        with tmp:
            self.assertEqual(top(eng, "run"), ["b.txt"])


class RankingTests(unittest.TestCase):
    def test_focused_note_beats_rambling_file(self):
        ramble = " ".join(["today I went to class and then the mess and then docker came up again"] * 12 +
                          ["lots of other unrelated words about life hostel food friends"] * 80)
        tmp, eng = build({"docker-setup.md": "# Docker setup\nInstall docker desktop then run docker version.",
                          "journal.txt": ramble})
        with tmp:
            self.assertEqual(top(eng, "docker")[0], "docker-setup.md")

    def test_all_words_beat_some_words(self):
        tmp, eng = build({"both.txt": "budget meeting on friday", "one.txt": "budget budget budget budget plan"})
        with tmp:
            self.assertEqual(top(eng, "budget meeting")[0], "both.txt")

    def test_exact_phrase_ranks_first_and_quotes_require_order(self):
        tmp, eng = build({"ml.txt": "machine learning is fun. machine learning again.",
                          "far.txt": "the machine was loud. " + "filler words here. " * 30 + "learning is slow",
                          "rev.txt": "learning machine"})
        with tmp:
            self.assertEqual(top(eng, "machine learning")[0], "ml.txt")
            self.assertEqual(top(eng, '"machine learning"'), ["ml.txt"])

    def test_exact_form_beats_other_form(self):
        tmp, eng = build({"meet.txt": "budget talk. we meet people later",
                          "meeting.txt": "budget talk. the meeting is later"})
        with tmp:
            res = eng.search("budget meeting")["results"]
            self.assertEqual(res[0]["path"], "meeting.txt")
            variant = [t for t in res[1]["receipt"]["terms"] if t["term"] == "meeting"][0]
            self.assertFalse(variant["exact"])
            self.assertEqual(variant["found_as"], ["meet"])
            self.assertLess(res[1]["receipt"]["coverage"], 1.0)

    def test_search_instead_disables_autocorrect(self):
        eng = Engine(DEMO, persist=False)
        eng.refresh()
        self.assertIsNotNone(eng.search("recurion")["corrected"])
        res = eng.search("recurion", correct=False)
        self.assertIsNone(res["corrected"])
        self.assertEqual(res["total"], 0)
        self.assertEqual(res["suggestion"], "recursion")

    def test_title_and_filename_boost(self):
        body = "notes about many topics including graphs once"
        tmp, eng = build({"graphs.md": "# Graphs\n" + body, "misc.md": "# Misc\n" + body})
        with tmp:
            self.assertEqual(top(eng, "graphs")[0], "graphs.md")

    def test_rare_word_outweighs_common_word(self):
        files = {f"f{i}.txt": "common words everywhere " * 3 for i in range(10)}
        files["rare.txt"] = "common words plus zygomorphic"
        tmp, eng = build(files)
        with tmp:
            self.assertEqual(top(eng, "common zygomorphic")[0], "rare.txt")

    def test_receipt_adds_up_to_score(self):
        eng = Engine(DEMO, persist=False)
        eng.refresh()
        for q in ("docker setup", "machine learning", "recursion base case", "hostel OR mess", "recur*"):
            for r in eng.search(q, limit=10)["results"]:
                rc = r["receipt"]
                parts = sum(t["score"] for t in rc["terms"]) * rc["coverage"] + sum(b["value"] for b in rc["bonuses"])
                self.assertAlmostEqual(parts, r["score"], delta=0.01, msg=(q, r["path"]))
                self.assertAlmostEqual(rc["total"], r["score"], delta=1e-3)

    def test_results_sorted_and_ties_deterministic(self):
        tmp, eng = build({"b.txt": "same words", "a.txt": "same words", "c.txt": "same words"})
        with tmp:
            first = top(eng, "same words", n=3)
            self.assertEqual(first, ["a.txt", "b.txt", "c.txt"])
            self.assertEqual(first, top(eng, "same words", n=3))

    def test_tfidf_ranker_also_works(self):
        eng = Engine(DEMO, persist=False)
        eng.refresh()
        res = eng.search("recursion", ranker="tfidf")
        self.assertEqual(res["ranker"], "tfidf")
        self.assertGreater(res["total"], 0)
        scores = [r["score"] for r in res["results"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_demo_folder_answers(self):
        eng = Engine(DEMO, persist=False)
        eng.refresh()
        self.assertEqual(top(eng, "docker", 1), ["clubs/docker-setup.md"])
        self.assertEqual(top(eng, "machine learning", 1), ["lectures/ml-intro.md"])
        self.assertEqual(top(eng, "recursion", 1), ["lectures/dsa-recursion.md"])
        self.assertEqual(top(eng, "goa trip", 1), ["personal/trip-to-goa-plan.md"])


class SnippetTests(unittest.TestCase):
    def test_best_window_not_first_line(self):
        text = "Intro line about nothing.\n" + "filler sentence here. " * 40 + "\nThe key budget meeting is Friday."
        tmp, eng = build({"n.txt": text})
        with tmp:
            sn = eng.search("budget meeting")["results"][0]["snippets"][0]
            self.assertIn("budget meeting", sn["text"])
            self.assertEqual(sn["line"], 3)
            hl = [sn["text"][a:b].lower() for a, b in sn["highlights"]]
            self.assertEqual(hl, ["budget", "meeting"])
            self.assertLessEqual(len(sn["text"]), 260)

    def test_up_to_three_snippets_and_more_count(self):
        text = ("alpha " + "x " * 60) * 8
        tmp, eng = build({"n.txt": text})
        with tmp:
            r = eng.search("alpha")["results"][0]
            self.assertLessEqual(len(r["snippets"]), 3)
            self.assertEqual(r["more"], r["matches"] - sum(len(s["highlights"]) for s in r["snippets"]))

    def test_viewer_highlights_every_match(self):
        tmp, eng = build({"n.txt": "Recursion here.\nAnd recursion there.\nRECURSION everywhere."})
        with tmp:
            r = eng.search("recursion")["results"][0]
            doc = eng.document(r["id"], "recursion")
            self.assertEqual(len(doc["highlights"]), 3)
            for a, b in doc["highlights"]:
                self.assertEqual(doc["text"][a:b].lower(), "recursion")


class SpellingTests(unittest.TestCase):
    def test_damerau(self):
        self.assertEqual(damerau("recieve", "receive"), 1)
        self.assertEqual(damerau("abc", "abc"), 0)
        self.assertEqual(damerau("kitten", "sitting"), 3)

    def test_speller_prefers_common_word(self):
        sp = Speller({"budget": 10, "budgie": 1, "recursion": 4})
        self.assertEqual(sp.suggest("budjet"), "budget")
        self.assertEqual(sp.suggest("recurion"), "recursion")
        self.assertIsNone(sp.suggest("budget"))
        self.assertIsNone(sp.suggest("zzzzzzzz"))

    def test_zero_results_auto_corrects(self):
        eng = Engine(DEMO, persist=False)
        eng.refresh()
        res = eng.search("recurion")
        self.assertEqual(res["corrected"], {"from": "recurion", "to": "recursion"})
        self.assertGreater(res["total"], 0)


class QueryParseTests(unittest.TestCase):
    def test_operators(self):
        q = parse('budget "team meeting" -draft invoice OR bill recur* type:email in:work filename:plan')
        labels = [g.label for g in q.groups]
        self.assertEqual(labels, ["budget", '"team meeting"', "invoice OR bill", "recur*"])
        self.assertTrue(q.groups[1].required)
        self.assertEqual(len(q.excludes), 1)
        self.assertEqual(q.filters["type"], {"email"})
        self.assertEqual(q.filters["path"], ["work"])
        self.assertEqual(q.filters["name"], ["plan"])


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes(self):
        code, out, _ = self.run_cli("search", DEMO, "docker", "--no-cache")
        self.assertEqual(code, 0)
        self.assertIn("docker-setup.md", out)
        code, _, err = self.run_cli("search", "/definitely/not/here", "x")
        self.assertEqual(code, 2)
        self.assertIn("not found", err.lower())
        self.assertNotIn("Traceback", err)
        code, _, _ = self.run_cli("search", DEMO, "qqqxzzzv", "--no-cache")
        self.assertEqual(code, 1)

    def test_json_and_doctor(self):
        code, out, _ = self.run_cli("search", DEMO, "hostel", "--json", "--no-cache")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertIn("results", data)
        code, out, _ = self.run_cli("doctor", DEMO, "--json", "--no-cache")
        self.assertEqual(json.loads(out)["counts"]["indexed"] > 0, True)


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from kosh.server import AppState, bind, make_handler
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ["KOSH_HOME"] = cls.tmp.name
        cls.app = AppState(DEMO, persist=False, watch_interval=0.2)
        cls.httpd, cls.port = bind(lambda ref: make_handler(cls.app, ref), 18765)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        import time
        for _ in range(100):
            if cls.app.state == "ready":
                break
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.app._stop.set()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()
        os.environ.pop("KOSH_HOME", None)

    def get(self, path, headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            try:
                return e.code, e.read()
            finally:
                e.close()

    def post(self, path, body, headers=None):
        h = {"Content-Type": "application/json", "X-Kosh": "1"}
        h.update(headers or {})
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                     headers=h, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            try:
                return e.code, e.read()
            finally:
                e.close()

    def test_search_shape(self):
        code, body = self.get("/api/search?q=recursion&limit=2")
        self.assertEqual(code, 200)
        data = json.loads(body)
        for key in ("results", "total", "took_ms", "searched", "facets", "ranker"):
            self.assertIn(key, data)
        r = data["results"][0]
        for key in ("rank", "id", "path", "title", "snippets", "receipt", "relevance", "matches", "size", "mtime"):
            self.assertIn(key, r)

    def test_doc_by_id_only(self):
        code, body = self.get("/api/search?q=recursion&limit=1")
        rid = json.loads(body)["results"][0]["id"]
        code, body = self.get(f"/api/doc?id={rid}&q=recursion")
        self.assertEqual(code, 200)
        self.assertNotIn("abs", json.loads(body))
        for bad in ("../../etc/passwd", "-1", "999999", "abc"):
            self.assertEqual(self.get("/api/doc?id=" + bad)[0], 404)

    def test_path_traversal_and_unknown_routes(self):
        for p in ("/../../etc/passwd", "/app.js/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd", "/etc/passwd",
                  "/api/../../etc/passwd"):
            code, body = self.get(p)
            self.assertIn(code, (403, 404), p)
            self.assertNotIn(b"root:", body)

    def test_foreign_host_rejected(self):
        self.assertEqual(self.get("/api/status", {"Host": "evil.example"})[0], 403)

    def test_post_requires_header(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/reindex", data=b"{}",
                                     headers={"Content-Type": "text/plain"}, method="POST")
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("expected 403")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 403)
            e.close()

    def test_bad_folder_is_friendly(self):
        code, body = self.post("/api/folder", {"path": "/no/such/folder/anywhere"})
        self.assertEqual(code, 400)
        self.assertIn("not found", json.loads(body)["error"].lower())

    def test_static_and_meta(self):
        self.assertEqual(self.get("/")[0], 200)
        code, body = self.get("/api/meta")
        meta = json.loads(body)
        self.assertEqual(code, 200)
        self.assertIn("bm25", [p["name"] for p in meta["plugins"]["rankers"]])
        live = [p for p in meta["plugins"]["extractors"] if p.get("status") == "live"]
        self.assertGreaterEqual(len(live), 5)


if __name__ == "__main__":
    unittest.main()


class SingleNameTests(unittest.TestCase):
    """The product name lives in one constant: a rename is one edit, never a hunt through the UI."""

    def test_name_not_hardcoded(self):
        import re
        root = Path(__file__).resolve().parents[1] / "src" / "kosh"
        offenders = []
        for p in list(root.glob("*.py")) + list((root / "web").glob("*")):
            if p.name == "__init__.py" or p.suffix not in (".py", ".js", ".html", ".css"):
                continue
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"\bKosh\b", line) and "X-Kosh" not in line and not line.lstrip().startswith(('"""', "#")):
                    offenders.append(f"{p.name}:{n}")
        self.assertEqual(offenders, [])
