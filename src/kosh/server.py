"""Local web server: the search UI + a JSON API, standard library only.

Security posture (it serves files from your disk, so it's strict):
  * binds to 127.0.0.1 only; requests with any other Host header are refused
    (blocks DNS-rebinding attacks from web pages you visit);
  * POSTs need a JSON body and the custom header X-Kosh: 1 (no cross-site forms);
  * documents are fetched by index id, never by path, so path traversal has
    nothing to traverse; static assets come from a fixed allow-list.
"""
from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

from . import APP_NAME, APP_SLUG, TAGLINE, __version__
from . import insight
from .engine import Cancelled, Engine, RootError, default_index_dir
from .rank import live_rankers
from .registry import plugin_overview

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
DEMO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo", "semester")
OFFICE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo", "office")
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/pitch": ("pitch.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/void.css": ("void.css", "text/css; charset=utf-8"),
    "/tour.js": ("tour.js", "text/javascript; charset=utf-8"),
    "/skin.js": ("skin.js", "text/javascript; charset=utf-8"),
    "/cosmos.js": ("cosmos.js", "text/javascript; charset=utf-8"),
    "/bench.js": ("bench.js", "text/javascript; charset=utf-8"),
    "/flair.js": ("flair.js", "text/javascript; charset=utf-8"),
    "/land.js": ("land.js", "text/javascript; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/pitch.js": ("pitch.js", "application/javascript; charset=utf-8"),
    "/pitch.css": ("pitch.css", "text/css; charset=utf-8"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
    "/favicon.svg": ("logo.svg", "image/svg+xml"),
}
MAX_BODY = 64 * 1024



def resolve_folder(text: str) -> str:
    """Turn what a person typed or dropped into a folder path.

    Accepts a full path, ~/path, a file:// URL (what Finder drops carry) or a bare folder name.
    A bare name is what a browser hands over when a folder is dragged in from Finder (it never
    gives the full path), so look for it in the usual places: the home folder and one level
    inside Desktop, Documents, Downloads and the common code folders. First match wins."""
    t = (text or "").strip().strip('"').strip("'")
    if t.startswith("file://"):
        t = unquote(t[len("file://"):])
        if t.startswith("localhost/"):
            t = t[len("localhost"):]
    if not t or t.startswith((":", "/", "~", ".")) or "/" in t or "\\" in t:
        return t
    home = os.path.expanduser("~")
    bases = [home] + [os.path.join(home, d) for d in ("Desktop", "Documents", "Downloads", "Developer", "Projects", "code", "src")]
    bases.append(os.path.join(home, "Library", "Mobile Documents", "com~apple~CloudDocs"))
    for base in bases:
        cand = os.path.join(base, t)
        if os.path.isdir(cand):
            return cand
    return t

def _state_dir() -> str:
    return os.path.dirname(default_index_dir())


class AppState:
    """The current engine plus background work (initial build, folder switch, live watcher)."""

    def __init__(self, folder: str, ranker: str = "bm25", include_hidden: bool = False,
                 persist: bool = True, watch_interval: float = 1.0) -> None:
        self.ranker = ranker
        self.include_hidden = include_hidden
        self.persist = persist
        self.watch_interval = watch_interval
        self.engine: Optional[Engine] = None
        self.state = "starting"          # starting | building | ready | error
        self.error: Optional[str] = None
        self.progress = {"files": 0, "current": ""}
        self.events: List[dict] = []     # recent index changes, for the UI toast
        self.lock = threading.Lock()
        self.build_token = 0
        self.missing = False
        self._stop = threading.Event()
        self.switch(folder)
        threading.Thread(target=self._watch, name="kosh-watcher", daemon=True).start()

    # ---- folder switching -------------------------------------------------
    def switch(self, folder: str) -> None:
        with self.lock:
            self.build_token += 1
            token = self.build_token
            self.state, self.error = "building", None
            self.progress = {"files": 0, "current": ""}
        threading.Thread(target=self._build, args=(folder, token), daemon=True).start()

    def _build(self, folder: str, token: int) -> None:
        try:
            eng = Engine(folder, ranker=self.ranker, include_hidden=self.include_hidden, persist=self.persist)

            def progress(n: int, path: str) -> None:
                if token == self.build_token:
                    self.progress = {"files": n, "current": path}

            eng.refresh(progress=progress, cancelled=lambda: token != self.build_token)
        except Cancelled:
            return  # the user picked another folder; that build owns the state now
        except RootError as e:
            with self.lock:
                if token == self.build_token:
                    self.state, self.error = ("error", str(e)) if self.engine is None else ("ready", str(e))
            return
        except KeyboardInterrupt:
            raise
        except BaseException as e:  # never let a build crash the server or sit in "building" forever
            with self.lock:
                if token == self.build_token:
                    self.state, self.error = "error", f"Indexing failed unexpectedly ({type(e).__name__})."
            return
        with self.lock:
            if token != self.build_token:
                return  # a newer folder switch won
            self.engine, self.state, self.missing = eng, "ready", False
            self.events.append({"at": time.time(), "kind": "folder", "root": eng.root,
                                "docs": eng.store.n_docs})
        _remember_folder(eng.root)

    # ---- live index ----------------------------------------------------------
    def _watch(self) -> None:
        last_change = 0.0
        while not self._stop.is_set():
            eng = self.engine
            delay = self.watch_interval
            if eng is not None and self.state == "ready":
                try:
                    r = eng.refresh(save=False)
                    # big folders: poll less often, but never more than 5 s between looks
                    delay = min(5.0, max(self.watch_interval, float(r["seconds"]) * 3))
                    if self.error and self.missing:
                        self.error, self.missing = None, False   # the folder came back
                    if r["added"] or r["changed"] or r["removed"]:
                        last_change = time.time()
                        self.events.append({"at": time.time(), "kind": "update", "added": r["added"],
                                            "changed": r["changed"], "removed": r["removed"]})
                        self.events = self.events[-20:]
                    # save after things settle, not on every keystroke-save of a note
                    if eng._unsaved and time.time() - last_change > 3:
                        eng.save()
                except RootError as e:
                    self.error, self.missing = str(e), True
                except Exception:
                    pass  # never let the watcher die; the next scan tries again
            self._stop.wait(delay)

    def status(self) -> dict:
        eng = self.engine
        return {"state": self.state, "error": self.error, "progress": self.progress,
                "root": eng.root if eng else None, "generation": eng.generation if eng else 0,
                "docs": eng.store.n_docs if eng else 0, "events": self.events[-5:],
                "persist_error": eng.persist_error if eng else None, "missing": self.missing}


def _recent_path() -> str:
    return os.path.join(_state_dir(), "recent.json")


def _is_temporary(path: str) -> bool:
    """Scratch folders (test runs, unzipped downloads) don't belong in the Recent list."""
    real = os.path.realpath(path)
    temps = {os.path.realpath(tempfile.gettempdir()), "/private/tmp", "/tmp", "/private/var/folders", "/var/folders"}
    return any(real == t or real.startswith(t.rstrip(os.sep) + os.sep) for t in temps)


def _remember_folder(root: str) -> None:
    if root.startswith(os.path.join(_state_dir(), "chaos")) or _is_temporary(root):
        return
    try:
        items = _recent()
        items = [root] + [x for x in items if x != root]
        os.makedirs(_state_dir(), exist_ok=True)
        with open(_recent_path(), "w", encoding="utf-8") as f:
            json.dump(items[:8], f)
    except OSError:
        pass


def _recent() -> List[str]:
    try:
        with open(_recent_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            data = [x for x in data if isinstance(x, str) and not _is_temporary(x)]
        return [x for x in data if isinstance(x, str)][:8]
    except (OSError, ValueError):
        return []


def make_handler(app: AppState, port_ref: Dict[str, int]):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"{APP_NAME}/{__version__}"
        sys_version = ""
        timeout = 30  # a stalled client can't pin a thread forever

        def log_message(self, fmt: str, *args) -> None:  # quiet by default
            if os.environ.get("KOSH_DEBUG"):
                sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

        # ---- helpers
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            allowed = {f"127.0.0.1:{port_ref['port']}", f"localhost:{port_ref['port']}",
                       f"[::1]:{port_ref['port']}", "127.0.0.1", "localhost"}
            return host in allowed

        def _send(self, code: int, body: bytes, ctype: str, extra: Optional[Dict[str, str]] = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                             "connect-src 'self'; frame-ancestors 'none'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _err(self, code: int, msg: str) -> None:
            self._json({"error": msg}, code)

        def _engine(self) -> Optional[Engine]:
            if app.engine is None:
                self._err(503, app.error or "Still indexing, try again in a moment.")
                return None
            return app.engine

        # ---- routing
        def do_HEAD(self) -> None:
            self.do_GET()

        def _not_allowed(self) -> None:
            self._send(405, json.dumps({"error": "Method not allowed."}).encode(), "application/json",
                       {"Allow": "GET, HEAD, POST"})

        do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _not_allowed

        def do_GET(self) -> None:
            try:
                if not self._host_ok():
                    return self._err(403, f"{APP_NAME} only answers requests addressed to localhost.")
                url = urlparse(self.path)
                qs = {k: v[-1] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
                path = url.path.rstrip("/") or "/"
                if path in STATIC:
                    return self._static(*STATIC[path])
                if path.startswith("/api/"):
                    return self._api_get(path, qs)
                self._err(404, "Not found.")
            except Exception as e:  # last line of defence: the server never dies
                self._err(500, f"Something went wrong ({type(e).__name__}). The app is still running.")

        def do_POST(self) -> None:
            try:
                if not self._host_ok():
                    return self._err(403, f"{APP_NAME} only answers requests addressed to localhost.")
                if self.headers.get("X-Kosh") != "1" or "json" not in (self.headers.get("Content-Type") or ""):
                    return self._err(403, "Missing X-Kosh header or JSON content type.")
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = -1
                if n < 0 or n > MAX_BODY:
                    return self._err(413, "Request body too large.")
                try:
                    body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except (ValueError, UnicodeDecodeError):
                    return self._err(400, "Body must be a JSON object.")
                self._api_post(urlparse(self.path).path.rstrip("/"), body)
            except Exception as e:
                self._err(500, f"Something went wrong ({type(e).__name__}). The app is still running.")

        def _static(self, name: str, ctype: str) -> None:
            path = os.path.join(WEB_DIR, name)
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError:
                return self._err(404, "Not found.")
            self._send(200, data, ctype)

        def _api_get(self, path: str, qs: Dict[str, str]) -> None:
            if path == "/api/status":
                return self._json(app.status())
            if path == "/api/meta":
                return self._json({"name": APP_NAME, "slug": APP_SLUG, "tagline": TAGLINE, "version": __version__,
                                   "plugins": plugin_overview(), "recent": _recent(),
                                   "platform": sys.platform, "demo": DEMO_DIR, "office": OFFICE_DIR})
            if path == "/api/receipts":
                return self._receipts()
            eng = self._engine()
            if eng is None:
                return
            if path == "/api/search":
                if qs.get("ranker") and qs["ranker"] not in live_rankers():
                    return self._err(400, "Unknown ranker. Use one of: " + ", ".join(live_rankers()) + ".")
                if qs.get("sort") and qs["sort"] not in ("relevance", "date", "name"):
                    return self._err(400, "Unknown sort. Use relevance, date or name.")
                res = eng.search(qs.get("q", ""), limit=max(1, min(_int(qs.get("limit"), 20), 200)),
                                 offset=max(0, _int(qs.get("offset"), 0)),
                                 sort=qs.get("sort", "relevance"), ranker=qs.get("ranker") or None,
                                 correct=qs.get("exact") not in ("1", "true"))
                return self._json(res)
            if path == "/api/doc":
                doc = eng.document(_int(qs.get("id"), -1), qs.get("q", ""))
                if doc is None:
                    return self._err(404, "That document is no longer in the index.")
                doc.pop("abs", None)
                return self._json(doc)
            if path == "/api/overview":
                return self._json(eng.overview())
            if path == "/api/related":
                rel = eng.related(_int(qs.get("id"), -1), limit=max(1, min(_int(qs.get("limit"), 6), 20)))
                if rel is None:
                    return self._err(404, "That document is no longer in the index.")
                return self._json(rel)
            if path == "/api/health":
                return self._json(eng.health())
            if path == "/api/answer":
                return self._json(insight.answer(eng, qs.get("q", "")[:500]))
            if path == "/api/privacy":
                return self._json(insight.privacy(eng))
            if path == "/api/versions":
                return self._json(insight.versions(eng))
            if path == "/api/dates":
                return self._json(insight.dates(eng))
            if path == "/api/stats":
                return self._json(eng.stats())
            if path == "/api/export":
                return self._export(eng, qs)
            self._err(404, "Unknown API endpoint.")

        def _api_post(self, path: str, body: dict) -> None:
            if path == "/api/folder":
                if not isinstance(body.get("path"), str):
                    return self._err(400, "Send the folder as a text path, e.g. {\"path\": \"/Users/you/notes\"}.")
                target = resolve_folder(body["path"])
                if target == ":demo":
                    target = DEMO_DIR
                elif target == ":office":
                    target = OFFICE_DIR
                elif target == ":chaos":
                    from . import chaos
                    target = os.path.join(_state_dir(), "chaos-folder")
                    try:
                        chaos.build(target)
                    except (OSError, ValueError) as e:
                        return self._err(500, f"Couldn't create the chaos folder: {e}")
                try:
                    Engine._check_root(target)   # validate now so the UI gets the friendly error
                except RootError as e:
                    return self._err(400, str(e))
                app.switch(target)
                return self._json({"ok": True, "state": "building", "path": os.path.abspath(os.path.expanduser(target))})
            if path == "/api/reindex":
                eng = self._engine()
                if eng is None:
                    return
                try:
                    return self._json(eng.refresh())
                except RootError as e:
                    app.error, app.missing = str(e), True
                    return self._err(409, str(e))
            if path == "/api/reveal":
                eng = self._engine()
                if eng is None:
                    return
                meta = eng.store.doc(_int(body.get("id"), -1))
                if meta is None or not meta.get("abs"):
                    return self._err(404, "That document is no longer in the index.")
                if sys.platform != "darwin":
                    return self._err(501, "Reveal in Finder is only available on macOS.")
                subprocess.Popen(["open", "-R", meta["abs"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self._json({"ok": True})
            self._err(404, "Unknown API endpoint.")

        def _receipts(self) -> None:
            for cand in (os.environ.get("KOSH_RECEIPTS"),
                         os.path.join(os.getcwd(), "receipts.json"),
                         os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(WEB_DIR))), "receipts.json")):
                if cand and os.path.isfile(cand):
                    try:
                        with open(cand, "r", encoding="utf-8") as f:
                            return self._json(json.load(f))
                    except (OSError, ValueError):
                        break
            self._err(404, "No receipts.json yet. Run: kosh bench")

        def _export(self, eng: Engine, qs: Dict[str, str]) -> None:
            res = eng.search(qs.get("q", ""), limit=200, sort=qs.get("sort", "relevance"))
            rows = [{"rank": r["rank"], "title": r["title"], "path": r["path"], "email": r.get("sub") or "",
                     "kind": r["kind"], "score": r["score"], "matches": r["matches"],
                     "preview": r["snippets"][0]["text"] if r["snippets"] else ""} for r in res["results"]]
            if qs.get("format") == "csv":
                buf = io.StringIO()
                w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()) if rows else ["rank"])
                w.writeheader()
                for row in rows:
                    w.writerow({k: _csv_safe(v) for k, v in row.items()})
                return self._send(200, buf.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8",
                                  {"Content-Disposition": f'attachment; filename="{APP_SLUG}-results.csv"'})
            self._send(200, json.dumps({"query": qs.get("q", ""), "results": rows}, ensure_ascii=False, indent=2)
                       .encode("utf-8"), "application/json; charset=utf-8",
                       {"Content-Disposition": f'attachment; filename="{APP_SLUG}-results.json"'})

    return Handler


def _csv_safe(v):
    """Neutralise spreadsheet formula injection in exported cells."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@"):
        return "'" + v
    return v


def _int(v: Optional[str], default: int) -> int:
    try:
        return int(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def bind(handler_factory, port: int, tries: int = 20):
    """Bind 127.0.0.1:port, or the next free port (port in use is not an error)."""
    if not 1 <= int(port) <= 65535:
        raise RootError(f"Port {port} is not valid. Use a number between 1024 and 65535, e.g. --port 8765.")
    last: Optional[OSError] = None
    port_ref = {"port": port}
    for p in range(port, min(port + tries, 65536)):
        port_ref["port"] = p
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), handler_factory(port_ref))
            httpd.daemon_threads = True
            return httpd, p
        except OSError as e:
            last = e
    raise RootError(f"No free port between {port} and {port + tries - 1} ({last}). Try --port 9000.")


def serve(folder: str, port: int = 8765, open_browser: bool = True, ranker: str = "bm25",
          include_hidden: bool = False, persist: bool = True) -> int:
    Engine._check_root(folder)  # friendly error before anything starts
    app = AppState(folder, ranker=ranker, include_hidden=include_hidden, persist=persist)
    httpd, real_port = bind(lambda ref: make_handler(app, ref), port)
    url = f"http://127.0.0.1:{real_port}/"
    note = "" if real_port == port else f"  (port {port} was busy)"
    print(f"{APP_NAME} is running at {url}{note}\nSearching: {os.path.abspath(os.path.expanduser(folder))}\n"
          f"Press Ctrl+C to stop.", flush=True)
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print(f"\n{APP_NAME} stopped. Your files were not changed.")
    finally:
        app._stop.set()
        httpd.server_close()
    return 0
