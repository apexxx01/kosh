#!/usr/bin/env python3
"""Create the chaos folder: python3 scripts/make_chaos_corpus.py [dest=chaos_folder]"""
from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kosh import chaos  # noqa: E402

ORDER = ["indexed", "warning", "empty", "skipped", "ignored"]


def _width(text: str) -> int:
    """Terminal display width (combining marks 0, wide CJK/emoji 2)."""
    w = 0
    for ch in text:
        if unicodedata.combining(ch):
            continue
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


def _pad(text: str, width: int) -> str:
    return text + " " * max(width - _width(text), 0)


def main(argv: list) -> int:
    dest = argv[1] if len(argv) > 1 else "chaos_folder"
    try:
        expected = chaos.build(dest)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1

    rows = sorted(expected.items(), key=lambda kv: kv[0])
    shown = [(rel if len(rel) <= 60 else rel[:28] + "..." + rel[-29:], st, code)
             for rel, (st, code) in rows]
    w0 = max([len("path")] + [_width(r[0]) for r in shown])
    w1 = max([len("status")] + [len(r[1]) for r in shown])
    print("%s  %-*s  %s" % (_pad("path", w0), w1, "status", "code"))
    print("%s  %s  %s" % ("-" * w0, "-" * w1, "-" * 18))
    for rel, st, code in shown:
        print("%s  %-*s  %s" % (_pad(rel, w0), w1, st, code))

    counts = {s: 0 for s in ORDER}
    for st, _code in expected.values():
        counts[st] = counts.get(st, 0) + 1
    print()
    print("Created %s  (%d entries)  " % (Path(dest).resolve(), len(expected))
          + "  ".join("%s=%d" % (s, counts[s]) for s in ORDER))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
