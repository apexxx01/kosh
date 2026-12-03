"""Relevance check on the bundled demo folder: does the right file come first?

A small judged query set, written by hand: for each query, the file(s) a person would
expect at the top. Emails inside the mailbox are written as "mail/inbox.mbox#N".
`kosh bench` records the score in receipts.json and a test keeps it from regressing.
This is our own judged set on our own demo data: a regression guard, not a benchmark claim.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

QRELS: List[Tuple[str, Tuple[str, ...]]] = [
    ("recursion", ("lectures/dsa-recursion.md",)),
    ("recurion", ("lectures/dsa-recursion.md",)),
    ("binary search", ("lectures/dsa-binary-search.md", "assignments/lab3-binary-search-tree.md")),
    ("binary search tree", ("assignments/lab3-binary-search-tree.md",)),
    ("searching", ("lectures/dsa-binary-search.md", "assignments/lab3-binary-search-tree.md")),
    ("merge sort", ("lectures/dsa-sorting-merge-sort.md",)),
    ("linked list", ("lectures/dsa-linked-lists.md",)),
    ("big o notation", ("lectures/dsa-big-o.md",)),
    ("time complexity", ("lectures/dsa-big-o.md",)),
    ("newton's laws", ("lectures/physics-newtons-laws.md",)),
    ("optics lens", ("lectures/physics-optics.md",)),
    ("inflation", ("lectures/econ-inflation.md",)),
    ("demand and supply", ("lectures/econ-demand-supply.md",)),
    ("induction proof", ("lectures/discrete-induction.md",)),
    ("graph theory", ("lectures/discrete-graphs.md",)),
    ("machine learning", ("lectures/ml-intro.md",)),
    ("docker", ("clubs/docker-setup.md",)),
    ("laptop repair", ("personal/laptop-repair.txt", "mail/inbox.mbox#20")),
    ("ticket 4821", ("personal/laptop-repair.txt", "mail/inbox.mbox#14", "mail/inbox.mbox#20")),
    ("goa trip", ("personal/trip-to-goa-plan.md",)),
    ("maggi", ("personal/maggi-recipes.md",)),
    ("monthly budget", ("personal/budget.txt",)),
    ("scholarship", ("mail/scholarship-confirmation.eml", "mail/inbox.mbox#21", "mail/inbox.mbox#27")),
    ("scholarsip amount", ("mail/scholarship-confirmation.eml", "mail/inbox.mbox#27")),
    ("internship offer", ("mail/inbox.mbox#44",)),
    ("cover letter", ("docs/internship-cover-letter.docx",)),
    ("project proposal", ("docs/project-proposal.docx",)),
    ("hostel rules", ("web/hostel-rules.html",)),
    ("course syllabus", ("web/course-syllabus.html",)),
    ("fee receipt", ("mail/fee-receipt.eml", "mail/inbox.mbox#32")),
    ("resume", ("career/resume-points.md",)),
    ("gym", ("personal/gym-log.txt",)),
    ("birthday", ("personal/birthday-list.txt", "mail/inbox.mbox#7")),
    ("reading list", ("personal/reading-list.md",)),
    ("hackathon", ("clubs/hackathon-prep.md",)),
    ("coding club meeting", ("clubs/coding-club-meeting-notes.md", "mail/inbox.mbox#5")),
    ("drama rehearsal", ("mail/inbox.mbox#46", "clubs/drama-club.txt")),
    ("exam timetable", ("mail/inbox.mbox#41",)),
    ("water supply", ("mail/inbox.mbox#8",)),
    ("power cut", ("mail/inbox.mbox#31",)),
    ("deadlines", ("assignments/deadlines.md",)),
]


def _key(r: dict) -> str:
    return r["path"] + ("#" + str(r["sub"]) if r.get("sub") else "")


def evaluate(engine, k: int = 10) -> Dict[str, object]:
    """hit@1 = share of queries whose first result is an expected file; MRR@k = mean of 1/rank."""
    rows = []
    rr_sum = 0.0
    hits = 0
    for q, want in QRELS:
        res = engine.search(q, limit=k)["results"]
        rank = next((i + 1 for i, r in enumerate(res) if _key(r) in want), None)
        rr_sum += 1.0 / rank if rank else 0.0
        hits += 1 if rank == 1 else 0
        rows.append({"query": q, "rank": rank, "top": _key(res[0]) if res else None})
    n = len(QRELS)
    return {"queries": n, "hit_at_1": hits, "hit_at_1_rate": round(hits / n, 4),
            "mrr": round(rr_sum / n, 4), "misses": [r for r in rows if r["rank"] != 1]}


if __name__ == "__main__":  # pragma: no cover
    import json
    import os

    from .engine import Engine
    eng = Engine(os.path.join(os.path.dirname(__file__), "demo", "semester"), persist=False)
    eng.refresh()
    print(json.dumps(evaluate(eng), indent=2))
