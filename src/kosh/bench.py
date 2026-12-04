"""Scale Lab: real measurements on this machine, written to receipts.json.

For each corpus size it generates a deterministic synthetic folder of notes
(Zipf-distributed vocabulary, like real text), then measures in a fresh
subprocess so memory numbers aren't polluted by earlier runs:

  * full index time (read + extract + tokenize + index + save)
  * query latency p50 / p95 / p99 over a fixed mix of query types
  * peak memory (max RSS) and on-disk index size
  * warm start: load the saved index and confirm nothing changed
  * incremental update: edit one file, re-scan

Every number the pitch shows comes from this file's output.
"""
from __future__ import annotations

import json
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CORPUS_DIR = os.path.join(ROOT, "bench", "corpora")

_TOPICS = ("budget meeting invoice exam lecture recursion graph induction hostel mess fee library "
           "internship interview resume project deadline syllabus physics optics newton inflation demand "
           "supply algorithm sorting search binary tree linked list stack queue docker python java club "
           "hackathon trip goa train ticket refund laptop repair warranty scholarship assignment rubric "
           "midterm semester attendance lab report presentation slides feedback mentor startup pitch").split()


def _vocab(seed: int = 7, size: int = 30000) -> List[str]:
    rng = random.Random(seed)
    letters = "abcdefghijklmnopqrstuvwxyz"
    words = set(_TOPICS)
    common = ("the of and to in is that for it as was with be by on not he this are or his from at which "
              "but have an they you were her she there been one all we their has would when if so no will "
              "can more other its into only some could time these two may then do first any my now such like "
              "our over man me even most made after also did many before must through back years where much "
              "your way well down should because each just those people how too little state good very make "
              "world still own see men work long get here between both life being under never day same another "
              "know while last might us great old year off come since against go came right used take three").split()
    words.update(common)
    while len(words) < size:
        n = rng.choice((3, 4, 5, 5, 6, 6, 7, 7, 8, 9, 10, 11))
        words.add("".join(rng.choice(letters) for _ in range(n)))
    ordered = common + [w for w in _TOPICS if w not in common]
    rest = sorted(words - set(ordered))
    rng.shuffle(rest)
    return ordered + rest


def generate(n_docs: int, dest: str, seed: int = 42) -> None:
    """Deterministic synthetic notes, 40-400 words each, 100 notes per sub-folder."""
    if os.path.isdir(dest) and len(os.listdir(dest)) >= min(n_docs, 100) // 100 + 1:
        marker = os.path.join(dest, ".bench-ok")
        if os.path.exists(marker):
            with open(marker) as f:
                if f.read().strip() == f"{n_docs}:{seed}":
                    return
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    vocab = _vocab()
    weights = [1.0 / (i + 1) ** 1.07 for i in range(len(vocab))]  # Zipf's law
    cum = []
    acc = 0.0
    for w in weights:
        acc += w
        cum.append(acc)
    rng = random.Random(seed)
    for i in range(n_docs):
        sub = os.path.join(dest, f"folder_{i // 100:04d}")
        if i % 100 == 0:
            os.makedirs(sub, exist_ok=True)
        length = rng.randint(40, 400)
        words = rng.choices(vocab, cum_weights=cum, k=length)
        topic = rng.choice(_TOPICS)
        title = f"# Note {i}: {topic} {rng.choice(_TOPICS)}\n\n"
        lines = []
        for j in range(0, length, 14):
            lines.append(" ".join(words[j:j + 14]))
        with open(os.path.join(sub, f"note_{i:06d}.md"), "w", encoding="utf-8") as f:
            f.write(title + "\n".join(lines) + "\n")
    with open(os.path.join(dest, ".bench-ok"), "w") as f:
        f.write(f"{n_docs}:{seed}")


def _queries(rng: random.Random, n: int) -> List[str]:
    vocab = _vocab()
    mid = vocab[300:3000]
    out = []
    for i in range(n):
        kind = i % 5
        if kind == 0:
            out.append(rng.choice(_TOPICS))
        elif kind == 1:
            out.append(f"{rng.choice(_TOPICS)} {rng.choice(_TOPICS)}")
        elif kind == 2:
            out.append(f"{rng.choice(mid)} {rng.choice(_TOPICS)} {rng.choice(mid)}")
        elif kind == 3:
            out.append(f'"{rng.choice(_TOPICS)} {rng.choice(_TOPICS)}"')
        else:
            out.append(rng.choice(_TOPICS)[:4] + "*")
    return out


def measure_one(n_docs: int, n_queries: int) -> Dict[str, object]:
    """Runs inside a fresh subprocess."""
    import resource

    from .engine import Engine
    corpus = os.path.join(CORPUS_DIR, f"notes_{n_docs}")
    generate(n_docs, corpus)
    index_dir = tempfile.mkdtemp(prefix="kosh-bench-")
    try:
        t0 = time.perf_counter()
        eng = Engine(corpus, index_dir=index_dir)
        eng.refresh()
        index_s = time.perf_counter() - t0
        index_bytes = os.path.getsize(eng._cache_path())
        rng = random.Random(1234)
        qs = _queries(rng, n_queries)
        for q in qs[:10]:
            eng.search(q)  # warm-up
        lat = []
        hits = 0
        for q in qs:
            t = time.perf_counter()
            r = eng.search(q, limit=10)
            lat.append((time.perf_counter() - t) * 1000)
            hits += 1 if r["total"] else 0
        lat.sort()

        def pct(p: float) -> float:
            return round(lat[min(len(lat) - 1, int(p * len(lat)))], 2)

        peak_index_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak_index_mb = peak_index_mb / (1024 * 1024) if sys.platform == "darwin" else peak_index_mb / 1024
        # beyond search, at the same scale: each is a full pass over the folder (then cached per index version)
        from . import insight
        beyond = {}
        for name, fn in (("privacy_scan", insight.privacy), ("versions", insight.versions), ("dates", insight.dates)):
            t = time.perf_counter()
            res = fn(eng)
            beyond[name + "_ms"] = round((time.perf_counter() - t) * 1000, 1)
            if name == "versions":
                beyond["versions_candidate_pairs"] = res["candidate_pairs"]
                beyond["versions_all_pairs"] = res["all_pairs"]
        alat = []
        for q in qs[:50]:
            t = time.perf_counter()
            insight.answer(eng, "what is " + q + "?")
            alat.append((time.perf_counter() - t) * 1000)
        alat.sort()
        beyond["answer_p50_ms"] = round(alat[len(alat) // 2], 2)
        after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        after = after / (1024 * 1024) if sys.platform == "darwin" else after / 1024
        beyond["peak_rss_after_mb"] = round(after, 1)   # whole process, index + all four passes
        peak_mb = peak_index_mb   # indexing and searching only, comparable with earlier receipts
        # warm start: a new engine loads the saved index, then re-scans (nothing changed)
        t = time.perf_counter()
        eng2 = Engine(corpus, index_dir=index_dir)
        scan = eng2.refresh()
        warm_s = time.perf_counter() - t
        # incremental: edit one note
        victim = os.path.join(corpus, "folder_0000", "note_000000.md")
        with open(victim, "a", encoding="utf-8") as f:
            f.write("\nfreshly added sentence about zebracorn\n")
        t = time.perf_counter()
        inc = eng2.refresh()
        inc_s = time.perf_counter() - t
        found = eng2.search("zebracorn")["total"]
        stats = eng.stats()
        return {
            "docs": stats["docs"], "terms": stats["terms"], "avg_words": stats["avg_words"],
            "index_seconds": round(index_s, 3), "docs_per_second": round(stats["docs"] / index_s, 1),
            "queries": len(lat), "queries_with_hits": hits,
            "p50_ms": pct(0.50), "p95_ms": pct(0.95), "p99_ms": pct(0.99), "mean_ms": round(statistics.mean(lat), 2),
            "peak_rss_mb": round(peak_mb, 1), "index_mb": round(index_bytes / (1024 * 1024), 2),
            "warm_start_seconds": round(warm_s, 3), "warm_unchanged": scan["unchanged"],
            "incremental_seconds": round(inc_s, 3), "incremental_changed": inc["changed"],
            "incremental_found": found, "beyond": beyond,
        }
    finally:
        # restore the edited note so the corpus stays deterministic
        shutil.rmtree(index_dir, ignore_errors=True)
        try:
            victim = os.path.join(corpus, "folder_0000", "note_000000.md")
            with open(victim, "r", encoding="utf-8") as f:
                body = f.read().replace("\nfreshly added sentence about zebracorn\n", "")
            with open(victim, "w", encoding="utf-8") as f:
                f.write(body)
        except OSError:
            pass


def _machine() -> Dict[str, str]:
    info = {"os": f"{platform.system()} {platform.release()}", "arch": platform.machine(),
            "python": platform.python_version()}
    if sys.platform == "darwin":
        for key, cmd in (("cpu", ["sysctl", "-n", "machdep.cpu.brand_string"]),
                         ("model", ["sysctl", "-n", "hw.model"]),
                         ("memory_gb", ["sysctl", "-n", "hw.memsize"])):
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout.strip()
                info[key] = str(round(int(out) / 1024 ** 3)) if key == "memory_gb" and out.isdigit() else out
            except (OSError, subprocess.SubprocessError):
                pass
    return info


def _git_commit() -> str:
    try:
        out = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             timeout=5).stdout.strip()
        dirty = subprocess.run(["git", "-C", ROOT, "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        return out + ("-dirty" if dirty else "") if out else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _tests() -> Dict[str, object]:
    """Run the suite on this interpreter and on the oldest supported one if it's installed (3.9 on macOS)."""
    runs = []
    pythons = [sys.executable]
    if os.path.exists("/usr/bin/python3") and os.path.realpath("/usr/bin/python3") != os.path.realpath(sys.executable):
        pythons.append("/usr/bin/python3")
    for py in pythons:
        t = time.perf_counter()
        try:
            ver = subprocess.run([py, "-c", "import platform; print(platform.python_version())"],
                                 capture_output=True, text=True, timeout=60).stdout.strip()
            p = subprocess.run([py, "-m", "unittest", "discover", "-s", "tests"], cwd=ROOT,
                               capture_output=True, text=True, timeout=900)
        except (OSError, subprocess.SubprocessError):
            continue
        m = re.search(r"Ran (\d+) tests?", p.stderr)
        runs.append({"python": ver, "count": int(m.group(1)) if m else 0, "passed": p.returncode == 0,
                     "seconds": round(time.perf_counter() - t, 1)})
    first = runs[0] if runs else {"count": 0, "passed": False, "seconds": 0, "python": platform.python_version()}
    return {"count": first["count"], "passed": bool(runs) and all(r["passed"] for r in runs),
            "seconds": first["seconds"], "python": first["python"], "runs": runs}


def _chaos() -> Dict[str, object]:
    from . import chaos
    from .engine import Engine
    d = tempfile.mkdtemp(prefix="kosh-chaos-")
    try:
        exp = chaos.build(os.path.join(d, "chaos"))
        t = time.perf_counter()
        eng = Engine(os.path.join(d, "chaos"), persist=False)
        eng.refresh()
        h = eng.health()
        return {"entries": h["files"], "expected_entries": len(exp), "counts": h["counts"], "crashes": 0,
                "seconds": round(time.perf_counter() - t, 3)}
    finally:
        for dirpath, dirnames, filenames in os.walk(d):
            for name in dirnames + filenames:
                try:
                    os.chmod(os.path.join(dirpath, name), 0o700, follow_symlinks=False)
                except (OSError, NotImplementedError):
                    pass
        shutil.rmtree(d, ignore_errors=True)


def main(args) -> int:
    sizes = [int(s) for s in str(args.sizes).split(",") if s.strip()]
    out_path = os.path.abspath(args.out)
    print(f"Scale Lab: sizes {sizes}, {args.queries} queries each. Real runs on this machine.", flush=True)
    scale = []
    for n in sizes:
        print(f"  generating + measuring {n:,} notes…", flush=True)
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join([os.path.join(ROOT, "src"), env.get("PYTHONPATH", "")])
        p = subprocess.run([sys.executable, "-c",
                            "import json,sys; from kosh.bench import measure_one; "
                            f"print(json.dumps(measure_one({n}, {args.queries})))"],
                           capture_output=True, text=True, env=env, cwd=ROOT)
        if p.returncode != 0:
            print(p.stderr[-2000:], file=sys.stderr)
            return 1
        row = json.loads(p.stdout.strip().splitlines()[-1])
        row["size"] = n
        scale.append(row)
        print(f"    {row['docs']:,} docs indexed in {row['index_seconds']}s · p50 {row['p50_ms']} ms · "
              f"p95 {row['p95_ms']} ms · peak {row['peak_rss_mb']} MB · index {row['index_mb']} MB", flush=True)
    print("  chaos folder…", flush=True)
    chaos_row = _chaos()
    print("  relevance on the demo folder…", flush=True)
    from .engine import Engine
    from .relevance import evaluate
    demo = Engine(os.path.join(ROOT, "src", "kosh", "demo", "semester"), persist=False)
    demo.refresh()
    rel = evaluate(demo)
    print(f"    {rel['hit_at_1']}/{rel['queries']} judged queries have the expected file first · MRR {rel['mrr']}",
          flush=True)
    print("  test suite…", flush=True)
    tests = _tests()
    receipts = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "commit": _git_commit(),
        "machine": _machine(),
        "scale": scale,
        "chaos": chaos_row,
        "relevance": rel,
        "tests": tests,
        "note": "Synthetic Zipf-distributed notes, 40-400 words each, generated deterministically by kosh bench.",
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(receipts, f, indent=2)
    print(f"Wrote {out_path}  (tests: {tests['count']} {'passed' if tests['passed'] else 'FAILED'})")
    return 0
