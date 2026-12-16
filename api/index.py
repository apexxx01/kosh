"""Hosted demo of Kosh for Vercel: the real engine over the bundled sample notes only.

The desktop app binds to localhost because it reads your disk. This entry point keeps
that promise on a public host: it indexes one bundled sample folder, every POST is
refused, and no endpoint accepts a path.
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.setdefault("HOME", tempfile.gettempdir())
os.environ.setdefault("KOSH_RECEIPTS", os.path.join(ROOT, "receipts.json"))

from kosh import server  # noqa: E402
from kosh.engine import Engine  # noqa: E402


class HostedState:
    """One read-only engine, built before the first request. No watcher, nothing saved to disk."""

    def __init__(self, folder: str) -> None:
        self.engine = Engine(folder, persist=False)
        self.engine.refresh()
        self.error, self.missing = None, False

    def status(self) -> dict:
        return {"state": "ready", "error": None, "progress": {"files": 0, "current": ""},
                "root": self.engine.root, "generation": self.engine.generation,
                "docs": self.engine.store.n_docs, "events": [], "persist_error": None, "missing": False}


class handler(server.make_handler(HostedState(server.DEMO_DIR), {"port": 0})):
    def _host_ok(self) -> bool:
        return True

    def _api_post(self, path: str, body: dict) -> None:
        self._err(403, "This hosted demo only searches the bundled sample notes. "
                       "Install Kosh from GitHub to search your own folders.")
