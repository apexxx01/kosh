"""Command line: `kosh serve`, `kosh search`, `kosh doctor`, `kosh chaos`, `kosh bench`.

Exit codes: 0 ok, 1 no results, 2 bad input (missing folder etc.), 130 interrupted.
Errors are one friendly paragraph, never a traceback.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import List, Optional

from . import APP_NAME, APP_SLUG, TAGLINE, __version__
from .model import EMPTY, IGNORED, INDEXED, REASONS, SKIPPED, WARNING

DEMO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo", "semester")


class Style:
    def __init__(self, stream) -> None:
        self.on = hasattr(stream, "isatty") and stream.isatty() and not os.environ.get("NO_COLOR")

    def __call__(self, code: str, s: str) -> str:
        return f"\033[{code}m{s}\033[0m" if self.on else s

    def bold(self, s: str) -> str:
        return self("1", s)

    def dim(self, s: str) -> str:
        return self("2", s)

    def mark(self, s: str) -> str:
        return self("1;33", s)


STATUS_STYLE = {INDEXED: "32", WARNING: "33", EMPTY: "36", SKIPPED: "31", IGNORED: "2"}


def _engine(folder: str, args, quiet: bool = False):
    from .engine import Engine
    eng = Engine(folder, ranker=getattr(args, "ranker", "bm25") or "bm25",
                 include_hidden=getattr(args, "hidden", False), persist=not getattr(args, "no_cache", False))
    t0 = time.perf_counter()
    eng.refresh()
    if not quiet:
        st = eng.stats()
        sys.stderr.write(f"{APP_NAME}: {st['docs']:,} documents from {st['files']:,} files "
                         f"ready in {time.perf_counter() - t0:.2f}s\n")
    return eng


def _render_snippet(sn: dict, style: Style) -> str:
    text = sn["text"]
    out, last = [], 0
    for a, b in sn["highlights"]:
        out.append(text[last:a])
        out.append(style.mark(text[a:b]))
        last = b
    out.append(text[last:])
    return "".join(out)


def cmd_search(args) -> int:
    style = Style(sys.stdout)
    eng = _engine(args.folder, args, quiet=args.json)
    query = " ".join(args.query)
    res = eng.search(query, limit=args.limit, ranker=args.ranker, sort=args.sort)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["total"] else 1
    if res.get("corrected"):
        print(style.dim("Showing results for ") + style.bold(res["corrected"]["to"]) +
              style.dim(f" (you typed '{res['corrected']['from']}'; a word wasn't in any file)"))
    for w in res["warnings"]:
        print(style("33", "note: ") + w)
    if res["message"] and not res["results"]:
        print(res["message"])
    if res.get("suggestion"):
        print("Did you mean: " + style.bold(res["suggestion"]) + "?")
    if not res["results"]:
        return 1
    print(style.dim(f"{res['total']} matching document(s) · searched {res['searched']:,} in {res['took_ms']} ms · "
                    f"ranker {res['ranker']}"))
    for r in res["results"]:
        where = r["path"] + (f"  (email #{r['sub']})" if r.get("sub") else "")
        print()
        if r["relevance"] is None:   # filter-only query (e.g. filename:budget): nothing to score
            bar, score = "", style.dim("matched by filter")
        else:
            bar = "█" * max(1, int(round(r["relevance"] * 10)))
            score = style.dim("score %.2f" % r["score"])
        print(f"{style.bold(str(r['rank']) + '.')} {style.bold(r['title'][:80])}  {style('36', bar)} {score}")
        print("   " + style.dim(where))
        for sn in r["snippets"][:2]:
            print(f"   {style.dim('L' + str(sn['line']))}  {_render_snippet(sn, style)}")
        if args.why and r.get("receipt"):
            _print_receipt(r["receipt"], style)
    return 0


def _print_receipt(rc: dict, style: Style) -> None:
    print("   " + style.dim("why this rank:"))
    for t in rc.get("terms", []):
        if not t.get("matched"):
            print(f"     {t['term']:<16} not found                                  = 0")
            continue
        form = "" if t.get("exact", True) else (f" [only as {'/'.join(t.get('found_as') or ['another form'])}"
                                                + ("" if t.get("variant_coverage", 1) >= 1 else ": counts 1/4 for coverage") + "]")
        print(f"     {t['term']:<16} found {t['tf_body']}x body + {t['tf_title']}x title, "
              f"rarity {t['idf']:.2f} (in {t['df']} docs){form}  = {t['score']:.2f}")
    if rc.get("of", 1) > 1:
        print(f"     coverage: {rc['matched']} of {rc['of']} words  x{rc['coverage']:.2f}  -> {rc['base']:.2f}")
    for b in rc.get("bonuses", []):
        print(f"     + {b['label']:<40} +{b['value']:.2f}")
    print(f"     {style.bold('total'):<16} {rc['total']:.2f}")


def cmd_doctor(args) -> int:
    style = Style(sys.stdout)
    eng = _engine(args.folder, args, quiet=args.json)
    h = eng.health()
    if args.json:
        print(json.dumps(h, ensure_ascii=False, indent=2))
        return 0
    c = h["counts"]
    print(style.bold(f"Health report for {h['root']}"))
    print(f"{h['files']:,} entries · " + " · ".join(
        style(STATUS_STYLE[s], f"{c.get(s, 0)} {s}") for s in (INDEXED, WARNING, EMPTY, SKIPPED, IGNORED)) +
        f" · {h['docs']:,} searchable documents · 0 crashes")
    for note in h["notes"]:
        print(style("33", "note: ") + note)
    current = None
    for r in h["rows"]:
        if r["status"] == INDEXED and not args.all:
            continue
        if r["status"] != current:
            current = r["status"]
            print("\n" + style(STATUS_STYLE[current], current.upper()))
        detail = f"  ({r['detail']})" if r["detail"] else ""
        print(f"  {r['path']}\n      {style.dim(REASONS.get(r['code'], r['code']) + detail)}")
    if not args.all and c.get(INDEXED):
        print(style.dim(f"\n{c[INDEXED]} files indexed cleanly (use --all to list them)."))
    return 0


def _check_ranker(name: str) -> None:
    from .rank import get_ranker
    get_ranker(name)   # ValueError listing the live rankers, before any work starts


def cmd_serve(args) -> int:
    _check_ranker(args.ranker)
    from .server import serve
    folder = args.folder or DEMO_DIR
    return serve(folder, port=args.port, open_browser=not args.no_open, ranker=args.ranker,
                 include_hidden=args.hidden, persist=not args.no_cache)


def cmd_chaos(args) -> int:
    from . import chaos
    dest = os.path.abspath(args.dest)
    exp = chaos.build(dest)
    print(f"Chaos folder ready: {dest}  ({len(exp)} hostile and normal entries)")
    print(f"Now try:  {APP_SLUG} doctor {args.dest}")
    return 0


def cmd_bench(args) -> int:
    try:
        sizes = [int(x) for x in str(args.sizes).split(",") if x.strip()]
    except ValueError:
        raise ValueError(f"--sizes takes whole numbers separated by commas, e.g. 1000,10000 (got {args.sizes!r})")
    if not sizes or any(n < 1 or n > 1_000_000 for n in sizes):
        raise ValueError("--sizes: each size must be between 1 and 1,000,000 notes")
    if args.queries < 1:
        raise ValueError("--queries must be at least 1")
    from .bench import main as bench_main
    return bench_main(args)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=APP_SLUG, description=f"{APP_NAME}: {TAGLINE}", formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""examples:
  {APP_SLUG} serve                          open the app on the bundled demo notes
  {APP_SLUG} serve ~/Documents/notes        open the app on your own folder
  {APP_SLUG} search ~/notes "budget meeting" --why
  {APP_SLUG} doctor ~/notes                 what was indexed, what was skipped and why
  {APP_SLUG} chaos ./chaos_folder           make a folder of nasty files to test against""")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    sub = p.add_subparsers(dest="cmd")

    def common(sp):
        sp.add_argument("--ranker", default="bm25", metavar="NAME",
                        help="ranking model: bm25 (default), tfidf, or one added with --plugin")
        sp.add_argument("--plugin", action="append", default=[], metavar="FILE.py",
                        help="load a plug-in (new file type, ranker...); can be repeated")
        sp.add_argument("--hidden", action="store_true", help="also index hidden files and folders")
        sp.add_argument("--no-cache", action="store_true", help="don't read or write the on-disk index")

    s = sub.add_parser("serve", help="open the search app in your browser")
    s.add_argument("folder", nargs="?", help="folder to search (default: the bundled demo notes)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-open", action="store_true", help="don't open a browser tab")
    common(s)
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("search", help="search a folder from the terminal",
                       description="Search a folder: kosh search FOLDER WORDS...  e.g. kosh search ~/notes budget meeting")
    s.add_argument("folder")
    s.add_argument("query", nargs="+")
    s.add_argument("-n", "--limit", type=int, default=10)
    s.add_argument("--sort", choices=["relevance", "date", "name"], default="relevance")
    s.add_argument("--why", action="store_true", help="show the score receipt for each result")
    s.add_argument("--json", action="store_true", help="machine-readable output")
    common(s)
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("doctor", help="health report: what was indexed, what was skipped and why")
    s.add_argument("folder")
    s.add_argument("--all", action="store_true", help="also list cleanly indexed files")
    s.add_argument("--json", action="store_true")
    common(s)
    s.set_defaults(func=cmd_doctor)

    s = sub.add_parser("chaos", help="create a folder of nasty files to test against")
    s.add_argument("dest", nargs="?", default="chaos_folder")
    s.set_defaults(func=cmd_chaos)

    s = sub.add_parser("bench", help="Scale Lab: measure indexing and query speed at several sizes")
    s.add_argument("--sizes", default="1000,10000,50000")
    s.add_argument("--queries", type=int, default=200)
    s.add_argument("--out", default="receipts.json")
    s.set_defaults(func=cmd_bench)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    from .engine import RootError
    try:
        if getattr(args, "plugin", None):
            from .plugins import load_all
            load_all(args.plugin)
        return int(args.func(args) or 0)
    except RootError as e:
        sys.stderr.write(f"{APP_NAME}: {e}\n")
        return 2
    except ValueError as e:  # e.g. chaos refusing to wipe a real folder
        sys.stderr.write(f"{APP_NAME}: {e}\n")
        return 2
    except KeyboardInterrupt:
        sys.stderr.write(f"\n{APP_NAME}: stopped.\n")
        return 130
    except BrokenPipeError:  # `kosh search ... | head`
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return 0
    except Exception as e:  # e.g. a plug-in ranker that raises: one clear line, not a traceback
        if os.environ.get(f"{APP_SLUG.upper()}_DEBUG"):
            raise
        sys.stderr.write(f"{APP_NAME}: something went wrong: {type(e).__name__}: {e}\n"
                         f"(a plug-in, if you loaded one, is the usual cause; set {APP_SLUG.upper()}_DEBUG=1 for details)\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
