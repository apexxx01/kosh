"""Shared helpers for the sweep tests."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import os  # noqa: E402
import stat  # noqa: E402
from typing import Dict, Union  # noqa: E402

from kosh.engine import Engine  # noqa: E402


def make_folder(tmp: str, files: Dict[str, Union[bytes, str]]) -> str:
    """Write {relative/posix/path: bytes|str} under tmp (str is written as UTF-8)."""
    for rel, data in files.items():
        path = os.path.join(tmp, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if isinstance(data, str):
            data = data.encode("utf-8")
        with open(path, "wb") as fh:
            fh.write(data)
    return tmp


def engine_for(tmp: str, refresh: bool = True, **kw) -> Engine:
    """Engine over tmp that never touches the user's real index directory."""
    kw.setdefault("persist", False)
    eng = Engine(tmp, **kw)
    if refresh:
        eng.refresh()
    return eng


def unlock_tree(root: str) -> None:
    """chmod everything back so a TemporaryDirectory can be removed."""
    for cur, dirs, files in os.walk(root, followlinks=False):
        try:
            os.chmod(cur, 0o700)
        except OSError:
            pass
        for n in files:
            p = os.path.join(cur, n)
            try:
                if not os.path.islink(p) and stat.S_ISREG(os.lstat(p).st_mode):
                    os.chmod(p, 0o600)
            except OSError:
                pass


def row_for(eng: Engine, rel: str):
    """The health row for one relative path (or None)."""
    for r in eng.health()["rows"]:
        if r["path"] == rel:
            return r
    return None


def status_of(eng: Engine, rel: str):
    r = row_for(eng, rel)
    return (r["status"], r["code"]) if r else None
