"""Beyond search: answers, a privacy scan, versions of the same file, and every date in the folder.

All four work on the index that search already uses, with the standard library only, and every result
points back to a file and a line so it can be checked. Nothing here guesses with a model:
answers are sentences copied from your files, never written.
"""
from __future__ import annotations

import hashlib
import re
import time
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

from .text import STOPWORDS, content_tokens

# ===================================================================== answers
QUESTION_WORDS = frozenset("what when where who whom whose which why how is are was were do does did can could "
                           "should would will much many long time date day much cost price".split()) - {"time", "date", "cost", "price"}

MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december|"
          "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec")
_DATE = (rf"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s+)?(?:\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{MONTHS})\.?(?:,?\s+\d{{4}})?"
         rf"|(?:{MONTHS})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?"
         r"|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})")
DATE_RE = re.compile(_DATE, re.I)
TIME_RE = re.compile(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b|\b\d{1,2}:\d{2}\b", re.I)
MONEY_RE = re.compile(r"(?:rs\.?|inr|₹|\$|usd|eur|€)\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:k|lakh|crore|lpa))?"
                      r"|\b\d[\d,]*(?:\.\d+)?\s?(?:rupees|lpa|lakh|crore)\b", re.I)
NUMBER_RE = re.compile(r"\b\d[\d,]*(?:\.\d+)?\b")
PLACE_RE = re.compile(r"\b(?:room|hall|lab|block|building|floor|auditorium|campus|office|library|canteen|venue)\b[^.,;\n]{0,30}", re.I)
NAME_RE = re.compile(r"\b(?:Prof\.?|Dr\.?|Mr\.?|Ms\.?|Mrs\.?|CA)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?")

KINDS = [  # (question cue, answer type, pattern)
    (re.compile(r"\b(when|what date|which date|what day|deadline|due|last date)\b", re.I), "date", DATE_RE),
    (re.compile(r"\b(what time|at what time|timing)\b", re.I), "time", TIME_RE),
    (re.compile(r"\b(how much|cost|price|fee|fees|amount|salary|stipend|budget|pay|paid|fine)\b", re.I), "money", MONEY_RE),
    (re.compile(r"\b(how many|number of|count)\b", re.I), "number", NUMBER_RE),
    (re.compile(r"\b(where|which room|venue|location)\b", re.I), "place", PLACE_RE),
    (re.compile(r"\b(who|whom|whose|which professor|which prof)\b", re.I), "person", NAME_RE),
]

_ABBR = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|No|Rs|vs|Sr|Jr|Co|Ltd|e\.g|i\.e|approx)\.)$", re.I)
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\n+")


def _sentences(text: str) -> List[Tuple[int, str]]:
    """(line number, sentence) for every sentence, keeping the line it starts on."""
    out: List[Tuple[int, str]] = []
    line_starts = [0] + [m.end() for m in re.finditer(r"\n", text)]
    pos = 0
    import bisect
    parts: List[str] = []
    for part in _SENT_SPLIT.split(text):
        # "Mr. Iyer", "Dr. Kapoor", "Rs. 500": an abbreviation is not the end of a sentence
        if parts and _ABBR.search(parts[-1]) and part and not part.startswith("\n"):
            parts[-1] = parts[-1] + " " + part
        else:
            parts.append(part)
    for part in parts:
        if not part:
            continue
        i = text.find(part, pos)
        if i < 0:
            i = pos
        pos = i + len(part)
        s = part.strip(" \t-*#>|")
        if 12 <= len(s) <= 400:
            out.append((bisect.bisect_right(line_starts, i), s))
    return out


def answer(eng, question: str, k_docs: int = 6) -> Dict[str, object]:
    """Ask a question in plain words; get the sentence from your files that answers it.

    1. The question's type comes from its wording (when -> a date, how much -> money, who -> a name).
    2. Its content words are searched with the normal ranker; the top files are read sentence by sentence.
    3. Each sentence scores: rarity (idf) of the question words it contains, a bonus when it holds the
       right type of answer, and the file's rank. The best sentence is the answer, with its file and line.
    Extractive only: it copies a sentence, it never writes one. No match is reported honestly."""
    t0 = time.perf_counter()
    q = (question or "").strip()
    if not q:
        return {"question": q, "answer": None, "alternatives": [], "reason": "Type a question.", "took_ms": 0}
    kind, pattern = None, None
    for cue, k, pat in KINDS:
        if cue.search(q):
            kind, pattern = k, pat
            break
    words = [t for t in content_tokens(q) if t.surface.lower() not in QUESTION_WORDS]
    terms = {}
    for t in words:
        terms[t.term] = t.surface
    if not terms:
        return {"question": q, "type": kind, "answer": None, "alternatives": [], "took_ms": 0,
                "reason": "Add a word that names the thing you are asking about."}
    res = eng.search(" ".join(terms.values()), limit=k_docs)
    with eng.lock:
        st = eng.store
        n = max(1, st.n_docs)
        idf = {t: eng.ranker.idf(n, max(1, st.df(t))) for t in terms}
        cands = []
        for r in res.get("results", []):
            text = st.text(r["id"])
            if not text:
                continue
            rank_bonus = 1.0 / (1 + 0.35 * (r["rank"] - 1))
            for line, s in _sentences(text):
                toks = {t.term for t in content_tokens(s)}
                hit = [t for t in terms if t in toks]
                if not hit:
                    continue
                score = sum(idf[t] for t in hit) / max(1e-9, sum(idf.values()))
                span = None
                if pattern is not None:
                    m = pattern.search(s)
                    if m:
                        span = [m.start(), m.end()]
                        score += 0.55
                score = score * 0.75 + 0.25 * rank_bonus
                cands.append({"text": s, "line": line, "id": r["id"], "title": r["title"], "path": r["path"],
                              "kind": r["kind"], "matched": [terms[t] for t in hit], "span": span,
                              "score": round(score, 3)})
    cands.sort(key=lambda c: -c["score"])
    seen, best = set(), []
    for c in cands:
        key = c["text"].lower()
        if key in seen:
            continue
        seen.add(key)
        best.append(c)
        if len(best) == 4:
            break
    top = best[0] if best and best[0]["score"] >= 0.3 else None
    reason = None
    if top is None:
        reason = "No sentence in this folder answers that. Try fewer words, or search instead."
    return {"question": q, "type": kind, "terms": list(terms.values()), "answer": top,
            "alternatives": best[1:] if top else best[:3], "files_read": len(res.get("results", [])),
            "reason": reason, "took_ms": round((time.perf_counter() - t0) * 1000, 2)}


# ===================================================================== privacy scan
def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


_VD = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
       [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
       [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
       [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_VP = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
       [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
       [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def _verhoeff(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VD[c][_VP[i % 8][int(ch)]]
    return c == 0


_G36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _gstin_ok(g: str) -> bool:
    """GSTIN check character (mod 36), so a random 15-character code is not flagged."""
    total = 0
    for i, ch in enumerate(g[:14]):
        v = _G36.index(ch) * (2 if i % 2 else 1)
        total += v // 36 + v % 36
    return _G36[(36 - total % 36) % 36] == g[14]


# (code, label, why it matters, severity, pattern, validator)
DETECTORS = [
    ("aadhaar", "Aadhaar number", "National ID. Checksum-verified (Verhoeff), so random 12-digit numbers are not flagged.", 3,
     re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)"), lambda s: _verhoeff(re.sub(r"\D", "", s))),
    ("pan", "PAN", "Income-tax ID: five letters, four digits, a letter; the 4th letter says who holds it.", 3,
     re.compile(r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b"), None),
    ("card", "Payment card number", "Luhn-verified 13 to 19 digits.", 3,
     re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)"), lambda s: _luhn(re.sub(r"\D", "", s)) and len(set(re.sub(r"\D", "", s))) > 1),
    ("secret", "Password or key", "A password, private key or API token written in a file.", 3,
     re.compile(r"(?i)\b(?:password|passwd|pwd|passcode|api[_ -]?key|secret|token)\s*[:=]\s*\S{4,}"
                r"|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"), None),
    ("gstin", "GSTIN", "GST registration: state code, the holder's PAN, and a check character (verified).", 2,
     re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b"), _gstin_ok),
    ("bank", "Bank account / IFSC", "IFSC codes and account numbers next to the word 'account'.", 2,
     re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b|(?i:\b(?:a/c|account)\s*(?:no\.?|number|#)?\s*[:\-]?\s*\d{9,18}\b)"), None),
    ("phone", "Phone number", "Indian mobile numbers (+91 or 10 digits starting 6 to 9).", 1,
     re.compile(r"(?<![\d+])(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)"), None),
    ("email", "Email address", "Personal contact data under India's DPDP Act, 2023.", 1,
     re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), None),
]


def _mask(code: str, s: str) -> str:
    """Never show the full value: the scan proves it found something without repeating it."""
    s = s.strip()
    if code == "email":
        user, _, dom = s.partition("@")
        return (user[:1] + "•" * max(2, len(user) - 1)) + "@" + dom
    if code == "secret":
        m = re.match(r"(?i)([a-z_ -]*\s*[:=]\s*)", s)
        head = m.group(1) if m else s[:4]
        return head + "•" * 8
    keep = 4 if code in ("aadhaar", "card", "bank", "phone", "gstin") else 2
    vis = s[-keep:]
    return re.sub(r"[A-Za-z0-9]", "•", s[:-keep]) + vis


def privacy(eng) -> Dict[str, object]:
    """Find personal and secret data in every indexed file before you share the folder.

    Each finding is masked (the scan never repeats the full value), with its file and line.
    Validators cut false alarms: Aadhaar needs a valid Verhoeff checksum, cards a valid Luhn
    checksum. Cached per index version, so re-opening it is instant."""
    key = (eng.generation, eng.store.n_docs)
    if getattr(eng, "_privacy_key", None) == key:
        return eng._privacy
    t0 = time.perf_counter()
    totals = {d[0]: 0 for d in DETECTORS}
    files: Dict[int, dict] = {}
    with eng.lock:
        metas = list(eng.store.docs())
        texts = {m["id"]: eng.store.text(m["id"]) for m in metas}
    for m in metas:
        text = texts[m["id"]] or ""
        taken: List[Tuple[int, int]] = []
        found = []
        for code, label, _why, sev, pat, ok in DETECTORS:
            for mt in pat.finditer(text):
                a, b = mt.span()
                if any(a < y and b > x for x, y in taken):
                    continue
                val = mt.group(0)
                if ok is not None and not ok(val):
                    continue
                taken.append((a, b))
                totals[code] += 1
                if len(found) < 40:
                    found.append({"code": code, "masked": _mask(code, val), "line": text.count("\n", 0, a) + 1})
        if found:
            risk = sum(next(d[3] for d in DETECTORS if d[0] == f["code"]) for f in found)
            files[m["id"]] = {"id": m["id"], "title": m["title"], "path": m["path"], "kind": m["kind"],
                              "findings": found, "risk": risk}
    rows = sorted(files.values(), key=lambda r: (-r["risk"], r["path"]))
    out = {"detectors": [{"code": c, "label": l, "why": w, "severity": s, "count": totals[c]} for c, l, w, s, _p, _o in DETECTORS],
           "files": rows, "files_scanned": len(metas), "files_flagged": len(rows),
           "high": sum(1 for r in rows if any(next(d[3] for d in DETECTORS if d[0] == f["code"]) == 3 for f in r["findings"])),
           "took_ms": round((time.perf_counter() - t0) * 1000, 2)}
    eng._privacy, eng._privacy_key = out, key
    return out


# ===================================================================== versions (near-duplicates)
_NPERM = 64
_BANDS, _ROWS = 16, 4


def _shingles(terms: List[str], k: int = 4) -> set:
    if len(terms) < k:
        return {" ".join(terms)} if terms else set()
    return {" ".join(terms[i:i + k]) for i in range(len(terms) - k + 1)}


def _minhash(sh: set) -> List[int]:
    """One-permutation MinHash with densification (Shrivastava and Li, 2014): one hash per
    phrase, split into 64 bins, the minimum of each bin is a signature slot. One pass instead
    of 64; empty bins borrow from the next filled bin so similar sets still collide."""
    sig = [_EMPTY] * _NPERM
    for x in sh:
        h = int.from_bytes(hashlib.blake2b(x.encode(), digest_size=8).digest(), "big")
        b, v = h & 63, h >> 6
        if v < sig[b]:
            sig[b] = v
    if _EMPTY in sig:
        filled = [i for i in range(_NPERM) if sig[i] != _EMPTY]
        if not filled:
            return [0] * _NPERM
        for i in range(_NPERM):
            if sig[i] == _EMPTY:
                j = next((k for k in filled if k > i), filled[0])
                sig[i] = sig[j] ^ (i * 0x9E3779B97F4A7C15 & 0xFFFFFFFFFFFFFFFF)
    return sig


_EMPTY = 1 << 64
_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> List[str]:
    """Fast words for near-duplicate detection: lowercase, no stemming, common words dropped."""
    return [w for w in _WORD.findall(text.lower()) if w not in STOPWORDS]


def _name_rank(name: str) -> float:
    """What the file name says about its version: FINAL > v3 > v2 > draft."""
    n = name.lower()
    v = re.findall(r"(?:^|[^a-z])v(?:er(?:sion)?)?[ _-]?(\d+)", n)
    r = float(max(map(int, v))) if v else 1.0
    if "final" in n:
        r += 100
    if "draft" in n or "old" in n or "copy" in n:
        r -= 0.5
    return r


def _recency(m: dict) -> Tuple[float, float]:
    """Newest first: the modified time (to the minute), and the file name when the times tie."""
    t = m.get("date") or m.get("mtime") or 0
    return (round(t / 60), _name_rank(m.get("name") or m.get("path") or ""))


class _Lazy:
    def __init__(self, fn):
        self.fn = fn

    def __getitem__(self, d):
        return self.fn(d)


def versions(eng, threshold: float = 0.5) -> Dict[str, object]:
    """Groups of files that are versions of each other (final.docx, final_v2.docx, final_FINAL.docx).

    Every file becomes a set of 4-word shingles, summarised by a 64-slot MinHash signature.
    Locality-sensitive hashing (16 bands of 4) proposes candidate pairs, so the folder is never
    compared all-against-all: work grows with the number of files, not its square. Candidates
    are then confirmed with exact Jaccard similarity. Each group says which copy is newest and
    how many lines differ."""
    key = (eng.generation, eng.store.n_docs)
    if getattr(eng, "_versions_key", None) == key:
        return eng._versions
    t0 = time.perf_counter()
    with eng.lock:
        metas = [m for m in eng.store.docs() if m.get("length", 0) >= 25]
        texts = {m["id"]: eng.store.text(m["id"]) for m in metas}
    # Only the 64-slot signature is kept per file; phrases are rebuilt for candidate pairs alone,
    # so memory stays at a few hundred bytes per file however big the folder is.
    buckets, kept = {}, 0
    for m in metas:
        s = _shingles(_words(texts[m["id"]] or ""))
        if not s:
            continue
        kept += 1
        sig = _minhash(s)
        del s
        for b in range(_BANDS):
            buckets.setdefault((b, tuple(sig[b * _ROWS:(b + 1) * _ROWS])), []).append(m["id"])
    pairs = set()
    for ids in buckets.values():
        if 1 < len(ids) <= 50:
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    pairs.add((min(ids[i], ids[j]), max(ids[i], ids[j])))
    parent = {}

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x
    sims = {}
    cache: Dict[int, set] = {}

    def phrases(d: int) -> set:
        if d not in cache:
            cache[d] = _shingles(_words(texts[d] or ""))
        return cache[d]
    sh = _Lazy(phrases)
    for a, b in pairs:
        j = len(sh[a] & sh[b]) / len(sh[a] | sh[b])
        if j >= threshold:
            sims[(a, b)] = j
            parent[find(a)] = find(b)
    groups: Dict[int, List[int]] = {}
    for a, b in sims:
        for x in (a, b):
            groups.setdefault(find(x), [])
            if x not in groups[find(x)]:
                groups[find(x)].append(x)
    bym = {m["id"]: m for m in metas}
    out = []
    for ids in groups.values():
        ids.sort(key=lambda d: _recency(bym[d]), reverse=True)
        newest = ids[0]
        nl = set(l.strip() for l in (texts[newest] or "").splitlines() if l.strip())
        members = []
        for d in ids:
            m = bym[d]
            ol = set(l.strip() for l in (texts[d] or "").splitlines() if l.strip())
            best = max((v for (a, b), v in sims.items() if d in (a, b)), default=1.0)
            members.append({"id": d, "title": m["title"], "path": m["path"], "kind": m["kind"], "size": m.get("size"),
                            "date": m.get("date") or m.get("mtime"), "newest": d == newest,
                            "similarity": round(best, 3), "only_here": len(ol - nl), "missing": len(nl - ol)})
        out.append({"members": members, "similarity": round(max(sims.get((min(a, b), max(a, b)), 0) for a in ids for b in ids if a != b), 3)})
    out.sort(key=lambda g: -g["similarity"])
    res = {"groups": out, "files_compared": kept, "candidate_pairs": len(pairs),
           "all_pairs": kept * (kept - 1) // 2, "threshold": threshold,
           "took_ms": round((time.perf_counter() - t0) * 1000, 2)}
    eng._versions, eng._versions_key = res, key
    return res


# ===================================================================== dates
_MON = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_YEAR_RE = re.compile(r"\b(20\d\d)\b")
DUE_RE = re.compile(r"(?i)\b(due|deadline|last date|submit|submission|exam|interview|renew|expires?|pay by|before|by|until|must)\b")


def _parse(s: str, fallback_year: int) -> Optional[date]:
    s0 = s.lower().replace(",", " ").replace(".", " ")
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s0)
    try:
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", s0)
        if m:
            y = int(m.group(3))
            return date(y + 2000 if y < 100 else y, int(m.group(2)), int(m.group(1)))
        day = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\b", s0)
        mon = re.search(r"\b(" + MONTHS + r")\b", s0)
        yr = re.search(r"\b(\d{4})\b", s0)
        if day and mon:
            return date(int(yr.group(1)) if yr else fallback_year, _MON[mon.group(1)[:3]], int(day.group(1)))
    except ValueError:
        return None
    return None


def dates(eng, limit: int = 400) -> Dict[str, object]:
    """Every date written in the folder, with the sentence around it, on one timeline.

    A date with no year takes the year written elsewhere in the same file (or the file's own
    date). Sentences with words like due, deadline, exam or interview are marked as deadlines."""
    key = (eng.generation, eng.store.n_docs)
    if getattr(eng, "_dates_key", None) == key:
        return eng._dates
    t0 = time.perf_counter()
    with eng.lock:
        metas = list(eng.store.docs())
        texts = {m["id"]: eng.store.text(m["id"]) for m in metas}
    items, seen = [], set()
    for m in metas:
        text = texts[m["id"]] or ""
        if not DATE_RE.search(text):
            continue
        ys = _YEAR_RE.findall(text)
        stamp = m.get("date") or m.get("mtime") or 0
        fy = int(max(set(ys), key=ys.count)) if ys else (datetime.fromtimestamp(stamp).year if stamp else date.today().year)
        explicit = [d for d in (_parse(x.group(0), fy) for x in DATE_RE.finditer(text) if _YEAR_RE.search(x.group(0))) if d]
        anchor = max(explicit) if explicit else None
        for line, s in _sentences(text):
            if re.match(r"(?i)(date|sent|received):", s):
                continue  # email headers: when it was sent, not a date it talks about
            for mt in DATE_RE.finditer(s):
                d = _parse(mt.group(0), fy)
                if d is None or not (2000 <= d.year <= 2100):
                    continue
                if anchor and not _YEAR_RE.search(mt.group(0)) and (anchor - d).days > 150:
                    try:  # "10 January" in notes written in December means next January
                        d = d.replace(year=d.year + 1)
                    except ValueError:
                        pass
                k = (m["id"], d, s[:60])
                if k in seen:
                    continue
                seen.add(k)
                items.append({"date": d.isoformat(), "id": m["id"], "title": m["title"], "path": m["path"], "kind": m["kind"],
                              "line": line, "text": s, "span": [mt.start(), mt.end()], "deadline": bool(DUE_RE.search(s))})
    items.sort(key=lambda x: (x["date"], x["path"]))
    today = date.today().isoformat()
    months: Dict[str, int] = {}
    for it in items:
        months[it["date"][:7]] = months.get(it["date"][:7], 0) + 1
    res = {"items": items[:limit], "total": len(items), "deadlines": sum(1 for i in items if i["deadline"]),
           "upcoming": sum(1 for i in items if i["date"] >= today), "today": today,
           "months": sorted(months.items()), "took_ms": round((time.perf_counter() - t0) * 1000, 2)}
    eng._dates, eng._dates_key = res, key
    return res
