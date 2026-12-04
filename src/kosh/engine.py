"""The engine: index a folder, keep it fresh, answer queries with receipts.

Ranking, in plain words:
  score = sum over your words of  rarity x saturating(count in body + 2 x count in title)
          x coverage      (files with ALL your words beat files with some)
          + closeness bonus (your words near each other)
          + phrase bonus    (your words in exactly your order)
Phase 1 scores every candidate with postings only (fast). Phase 2 adds the
position-based bonuses to the top candidates only.
"""
from __future__ import annotations

import gc
import hashlib
import heapq
import json
import os
import re
import tempfile
import threading
import time
from typing import Callable, Dict, List, Optional, Set, Tuple

from . import APP_NAME, APP_SLUG, __version__
from . import extractors as _ext  # registers all extractors  # noqa: F401
from .extractors import BINARY_EXTS, extract_unknown, get_extractor
from .model import (EMPTY, IGNORED, INDEXED, REASONS, SKIPPED, STATUSES, WARNING, ExtractedDoc,
                    FileOutcome, Skip)
from .query import Group, Phrase, Query, Term, parse
from .rank import get_ranker
from .reader import DEFAULT_MAX_BYTES, read_bytes
from .snippets import CHECKPOINT_EVERY, highlight_all, make_snippets
from .registry import extractors, sources, stores
from .sources import Entry
from .spell import Speller
from .store import FORMAT_VERSION, MemoryStore
from .text import content_tokens, is_stop, tokenize

TITLE_WEIGHT = 2.0       # a word in the file name or title line counts as 2 extra mentions
PROXIMITY_WEIGHT = 0.30  # up to +30% when all your words sit side by side
PHRASE_WEIGHT = 0.25     # +25% when they appear in exactly your order...
PHRASE_EXTRA = 0.05      # ...+5% for each further occurrence
PHRASE_EXTRA_CAP = 5     # (capped at +50% in total)
COVERAGE_POWER = 1.5     # matched 1 of 2 words -> x0.35
# 'meet' when you typed 'meeting': with one search word it counts fully (stemming is the point);
# with several words it counts as a quarter of a word when checking 'did the file have all my words?'
VARIANT_COVERAGE = 0.25
VARIANT_FACTOR = 0.85    # and the exact form you typed is mildly preferred over other forms
PHASE2_TOP = 200
VIEWER_MAX_CHARS = 1_500_000


_SURROGATES = re.compile("[\ud800-\udfff]")


class Cancelled(Exception):
    """A newer request superseded this build."""


class RootError(Exception):
    """A folder problem with a friendly, actionable message (never a traceback)."""


def default_index_dir() -> str:
    base = os.environ.get("KOSH_HOME") or os.path.join(os.path.expanduser("~"), ".cache", APP_SLUG)
    return os.path.join(base, "index")


class Unit:
    """One scoreable alternative inside a query group (a word, a prefix expansion or a phrase)."""
    __slots__ = ("label", "body", "title", "df", "idf", "stems", "kind", "surface")

    def __init__(self, label: str, body: Dict[int, int], title: Dict[int, int], df: int, idf: float,
                 stems: List[str], kind: str, surface: str = "") -> None:
        self.label, self.body, self.title, self.df, self.idf = label, body, title, df, idf
        self.stems, self.kind, self.surface = stems, kind, surface


class Engine:
    def __init__(self, root: str, ranker: str = "bm25", max_bytes: int = DEFAULT_MAX_BYTES,
                 include_hidden: bool = False, index_dir: Optional[str] = None, persist: bool = True,
                 max_files: int = 200_000, store: str = "memory") -> None:
        self.root = self._check_root(root)
        self.store_cls = _live(stores, store, "index store")
        self.ranker_name = ranker
        self.ranker = get_ranker(ranker)
        self.max_bytes = max_bytes
        self.include_hidden = include_hidden
        self.max_files = max_files
        self.persist = persist
        self.index_dir = index_dir or default_index_dir()
        self.lock = threading.RLock()
        self.store = self.store_cls()
        self.files: Dict[str, dict] = {}         # rel path -> {key, outcome, docs}
        self.notes: List[str] = []               # engine-level notices (cache rebuilt, not saved...)
        self.persist_error: Optional[str] = None
        self.last_scan: Dict[str, object] = {}
        self.generation = 0                      # bumps whenever the index changes
        self._speller: Optional[Speller] = None
        self._loaded_from_cache = False
        self.root_missing = False
        self._unsaved = False
        if persist:
            self._load_cache()

    # ================================================================ root handling
    @staticmethod
    def _check_root(root: str) -> str:
        if root is None or not str(root).strip():
            raise RootError("No folder given. Pass a folder path, for example: kosh serve ~/Documents/notes")
        if "\x00" in str(root):
            raise RootError("That folder path contains an invalid (null) character.")
        path = os.path.abspath(os.path.expanduser(str(root).strip().strip('"').strip("'")))
        if not os.path.exists(path):
            if os.path.islink(path):
                raise RootError(f"'{path}' is a shortcut to something that no longer exists.")
            raise RootError(f"Folder not found: {path}\nCheck the spelling, or drag the folder into the "
                            f"terminal to paste its exact path.")
        if os.path.isdir(path):
            if not os.access(path, os.R_OK | os.X_OK):
                raise RootError(f"{APP_NAME} doesn't have permission to open {path}. On macOS, allow your terminal "
                                f"under System Settings > Privacy & Security > Files and Folders.")
            return path
        if os.path.isfile(path):
            ext = os.path.splitext(path)[1].lower()
            if get_extractor(path) is not None or ext == "":
                return path  # a single file (e.g. a mailbox) is a valid source
            raise RootError(f"'{os.path.basename(path)}' is a file {APP_NAME} can't read. Point {APP_NAME} at the folder "
                            f"that contains your notes instead.")
        raise RootError(f"'{path}' is not a folder or a regular file.")

    def _source(self):
        if os.path.isdir(self.root):
            return _live(sources, "folder", "source")(self.root, include_hidden=self.include_hidden,
                                                       max_files=self.max_files)
        return _live(sources, "file", "source")(self.root)

    # ================================================================ cache
    def _cache_path(self) -> str:
        h = hashlib.sha1(self.root.encode("utf-8", "surrogateescape")).hexdigest()[:16]
        return os.path.join(self.index_dir, f"{h}.json")

    def _settings_sig(self) -> str:
        # Which reader handles which extension is part of the index: a plug-in that adds or replaces
        # a reader (say .rtf) must not be served an index built without it.
        readers = ",".join(f"{n}={getattr(f, '__module__', '')}.{getattr(f, '__qualname__', '')}"
                           for n, f in sorted(extractors._items.items()))
        rsig = hashlib.sha256(readers.encode("utf-8")).hexdigest()[:12]
        return f"{FORMAT_VERSION}|{__version__}|{self.max_bytes}|{int(self.include_hidden)}|{self.max_files}|{rsig}"

    def _load_cache(self) -> None:
        """Load the saved index. File format: one JSON header line (with a SHA-256 of the body), then the
        body. Anything unexpected (corrupt, truncated, tampered, old format) means: rebuild from scratch."""
        path = self._cache_path()
        if not os.path.exists(path):
            return
        try:
            with open(path, "rb") as f:
                header = json.loads(f.readline().decode("utf-8"))
                body = f.read()
            if not isinstance(header, dict) or header.get("root") != self.root:
                raise ValueError("cache was built for a different folder")
            if header.get("settings") != self._settings_sig():
                # a newer version or different settings: an expected rebuild, not damage
                self.notes.append("Index was saved by a different version, settings or plug-ins; rebuilt it for this one.")
                self.store, self.files = self.store_cls(), {}
                try:
                    os.remove(path)
                except OSError:
                    pass
                return
            if hashlib.sha256(body).hexdigest() != header.get("sha256"):
                raise ValueError("checksum mismatch")
            data = json.loads(body.decode("utf-8"))
            store = self.store_cls.from_json(data["store"])
            files = data["files"]
            _validate(store, files)
            self.store, self.files = store, files
            self._loaded_from_cache = True
        except Exception as e:  # never trust the cache more than the files themselves
            self.notes.append(f"Saved index was unreadable ({type(e).__name__}); rebuilt it from scratch.")
            self.store, self.files = self.store_cls(), {}
            try:
                os.remove(path)
            except OSError:
                pass

    def save(self) -> bool:
        if not self.persist:
            return False
        path = self._cache_path()
        tmp = None
        try:
            os.makedirs(self.index_dir, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.index_dir, prefix=".tmp-", suffix=".json")
            placeholder = "0" * 64
            header = json.dumps({"root": self.root, "settings": self._settings_sig(), "sha256": placeholder},
                                ensure_ascii=False).encode("utf-8")
            digest = hashlib.sha256()
            with os.fdopen(fd, "wb") as f:
                f.write(header + b"\n")

                def write(chunk: str) -> None:
                    b = chunk.encode("utf-8")
                    digest.update(b)
                    f.write(b)

                with self.lock:  # a consistent snapshot; streamed so a big index isn't copied in memory
                    _stream_json(write, {"files": self.files, "store": self.store.to_json()})
                    self._unsaved = False
                f.seek(header.rindex(placeholder.encode()))  # sha256 is the last key
                f.write(digest.hexdigest().encode())
            os.replace(tmp, path)   # atomic: a crash mid-write never leaves a half index
            tmp = None
            self.persist_error = None
            return True
        except OSError as e:
            self._unsaved = True
            self.persist_error = (f"Index not saved ({e.strerror or e}); search still works, it will just "
                                  f"re-index next time.")
            return False
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    # ================================================================ indexing
    def refresh(self, progress: Optional[Callable[[int, str], None]] = None, save: bool = True,
                cancelled: Optional[Callable[[], bool]] = None) -> Dict[str, object]:
        """Scan the source; (re)index only new or changed files; drop deleted ones.

        cancelled: checked every 50 files; when it returns True the scan stops with Cancelled
        (used when the user switches folder mid-build, so the old build stops burning CPU)."""
        if not os.path.exists(self.root):
            self.root_missing = True
            raise RootError(f"The folder {self.root} was moved or deleted. Results shown are from the last "
                            f"scan; choose another folder or put it back.")
        self.root_missing = False
        t0 = time.perf_counter()
        seen: Set[str] = set()
        added = changed = removed = unchanged = 0
        n = 0
        links: List[Entry] = []
        for entry in self._source():
            n += 1
            if cancelled is not None and n % 50 == 0 and cancelled():
                raise Cancelled()
            if progress and n % 200 == 0:
                progress(n, entry.rel_path)
            rel = entry.rel_path
            seen.add(rel)
            if entry.outcome is not None:
                old = self.files.get(rel)
                if old is None or old.get("outcome", {}).get("code") != entry.outcome.code or old.get("docs"):
                    with self.lock:
                        self._set_file(rel, None, entry.outcome, [])
                continue
            if entry.is_link:
                links.append(entry)
                continue
            key = self._file_key(entry.abs_path)
            old = self.files.get(rel)
            if old is not None and key is not None and old.get("key") == key:
                unchanged += 1
                continue
            outcome, docs = self._process(entry.abs_path, rel)
            with self.lock:
                self._set_file(rel, key, outcome, docs)
            if old is None:
                added += 1
            else:
                changed += 1
        root_real = os.path.realpath(self.root)
        for entry in links:
            rel = entry.rel_path
            target = os.path.realpath(entry.abs_path)
            if os.path.exists(entry.abs_path) and not target.startswith(root_real + os.sep):
                # A shortcut to /etc/passwd must not make that file searchable here.
                with self.lock:
                    if (self.files.get(rel) or {}).get("outcome", {}).get("code") != "outside_folder":
                        self._set_file(rel, None, FileOutcome(rel, SKIPPED, "outside_folder", "points to " + target), [])
                continue
            if target.startswith(root_real + os.sep):
                target_rel = os.path.relpath(target, root_real).replace(os.sep, "/")
                if target_rel in self.files and self.files[target_rel].get("docs"):
                    with self.lock:
                        if (self.files.get(rel) or {}).get("outcome", {}).get("code") != "duplicate":
                            self._set_file(rel, None, FileOutcome(rel, IGNORED, "duplicate", "same as " + target_rel), [])
                    continue
            key = self._file_key(entry.abs_path)
            old = self.files.get(rel)
            if old is not None and key is not None and old.get("key") == key:
                unchanged += 1
                continue
            outcome, docs = self._process(entry.abs_path, rel)
            with self.lock:
                self._set_file(rel, key, outcome, docs)
            added += old is None
            changed += old is not None
        with self.lock:
            for rel in [r for r in self.files if r not in seen]:
                for d in self.files[rel].get("docs", []):
                    self.store.remove(d)
                del self.files[rel]
                removed += 1
            dirty = bool(added or changed or removed) or not self._loaded_from_cache
            if dirty:
                self.generation += 1
                self._speller = None
        elapsed = time.perf_counter() - t0
        self.last_scan = {"added": added, "changed": changed, "removed": removed, "unchanged": unchanged,
                          "seconds": round(elapsed, 4), "at": time.time()}
        if dirty:
            _settle_heap()
            self._unsaved = True
            self._loaded_from_cache = True
            if save:
                self.save()
        return self.last_scan

    @staticmethod
    def _file_key(path: str) -> Optional[List[int]]:
        try:
            st = os.stat(path)
            return [st.st_mtime_ns, st.st_size, st.st_ino]
        except OSError:
            try:  # broken link or loop: key on the link itself so it isn't re-read every scan
                st = os.lstat(path)
                return [st.st_mtime_ns, -1, st.st_ino]
            except OSError:
                return None

    def _set_file(self, rel: str, key, outcome: FileOutcome, docs: List[Tuple[ExtractedDoc, dict]]) -> None:
        old = self.files.get(rel)
        if old:
            for d in old.get("docs", []):
                self.store.remove(d)
        ids = [self._index_doc(edoc, base) for edoc, base in docs]
        outcome.docs = len(ids)
        self.files[rel] = {"key": key, "outcome": outcome.to_dict(), "docs": ids}

    def _process(self, abs_path: str, rel: str) -> Tuple[FileOutcome, List[Tuple[ExtractedDoc, dict]]]:
        """Read + extract one file. Never raises."""
        ext = os.path.splitext(rel)[1].lower()
        fn = get_extractor(rel)
        size = 0
        try:
            if fn is None and ext in BINARY_EXTS:
                try:
                    size = os.stat(abs_path).st_size
                except OSError:
                    pass
                raise Skip(SKIPPED, "unsupported", (ext or "no extension") + " files aren't searchable yet")
            raw = read_bytes(abs_path, self.max_bytes)
            size = raw.size
            edocs = (fn or extract_unknown)(abs_path, raw)
            for ed in edocs:   # a reader (or plug-in) emitting lone surrogates must not break saving the index
                ed.text = _SURROGATES.sub("", ed.text)
                if ed.title:
                    ed.title = _SURROGATES.sub("", ed.title)
            warnings: List[Tuple[str, str]] = []
            for d in edocs:
                warnings.extend(d.warnings)
            if raw.truncated:
                warnings.append(("truncated", f"indexed the first {self.max_bytes // (1024 * 1024)} MB "
                                              f"of {raw.size / (1024 * 1024):.1f} MB"))
            if raw.changed:
                warnings.append(("changed_during_read", ""))
            edocs = [d for d in edocs if d.text.strip() or d.title]
            if not edocs:
                raise Skip(EMPTY, "whitespace_only")
            base = {"path": rel, "abs": abs_path, "ext": ext, "size": raw.size, "mtime": raw.mtime}
            if warnings:
                seen_codes: List[str] = []
                for c, _ in warnings:
                    if c not in seen_codes:
                        seen_codes.append(c)
                detail = "; ".join(d for _, d in warnings if d)
                outcome = FileOutcome(rel, WARNING, seen_codes[0], detail, raw.size)
            else:
                outcome = FileOutcome(rel, INDEXED, "ok", "", raw.size)
            return outcome, [(d, base) for d in edocs]
        except Skip as s:
            if not size:
                try:
                    size = os.lstat(abs_path).st_size
                except OSError:
                    size = 0
            return FileOutcome(rel, s.status, s.code, s.detail, size), []
        except MemoryError:
            return FileOutcome(rel, SKIPPED, "read_error", "not enough memory to read this file", size), []
        except OSError as e:
            return FileOutcome(rel, SKIPPED, "read_error", e.strerror or type(e).__name__, size), []
        except KeyboardInterrupt:
            raise
        except BaseException as e:  # a bug in a reader (even sys.exit in a plug-in) must never stop the build
            return FileOutcome(rel, SKIPPED, "reader_failed", f"{type(e).__name__} in the {ext or 'plain'} reader",
                               size), []

    def _index_doc(self, edoc: ExtractedDoc, base: dict) -> int:
        text = edoc.text
        body: Dict[str, List[int]] = {}
        surfaces: Set[str] = set()
        checkpoints: List[int] = []
        length = 0
        for tok in tokenize(text):
            if tok.pos % CHECKPOINT_EVERY == 0:
                checkpoints.append(tok.start)
            if is_stop(tok.surface):
                continue
            body.setdefault(tok.term, []).append(tok.pos)
            surfaces.add(tok.surface)
            length += 1
        name = os.path.basename(base["path"])
        stem_name = os.path.splitext(name)[0].replace("_", " ").replace("-", " ").replace(".", " ")
        title_terms: Dict[str, int] = {}
        for src in (stem_name, edoc.title or ""):
            for t in {t.term for t in content_tokens(src)}:
                title_terms[t] = title_terms.get(t, 0) + 1
                surfaces.update(x.surface for x in content_tokens(src))
        meta = {
            "path": base["path"], "ext": base["ext"], "mtime": base["mtime"],
            # a message inside a mailbox reports its own size, not the whole mailbox's
            "size": len(text.encode("utf-8")) if edoc.sub_id else base["size"],
            "name": name, "title": edoc.title or name, "kind": edoc.kind, "sub": edoc.sub_id,
            "date": edoc.date or base["mtime"], "length": length, "lines": text.count("\n") + 1,
            "meta": edoc.meta,
        }
        return self.store.add(meta, text, body, title_terms, surfaces, checkpoints)

    # ================================================================ search
    def search(self, raw: str, limit: int = 20, offset: int = 0, sort: str = "relevance",
               ranker: Optional[str] = None, correct: bool = True) -> Dict[str, object]:
        t0 = time.perf_counter()
        limit = max(1, min(int(limit or 20), 200))
        offset = max(0, int(offset or 0))
        rk = get_ranker(ranker) if ranker else self.ranker
        q = parse(raw if isinstance(raw, str) else "")
        with self.lock:
            out = self._search_locked(q, rk, limit, offset, sort)
            # A suggestion exists only when some word matches nothing in the whole folder (a typo, most
            # likely), so search for the fixed words, with a one-click way back to what was typed.
            if correct and out.get("suggestion"):
                fixed = self._search_locked(parse(out["suggestion"]), rk, limit, offset, sort)
                if fixed["total"] > 0:
                    fixed["corrected"] = {"from": raw, "to": out["suggestion"]}
                    fixed["suggestion"] = None
                    out = fixed
        out["query"] = raw
        out["ranker"] = rk.name
        out["took_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        out["searched"] = self.store.n_docs
        return out

    def _units(self, q: Query, rk) -> List[List[Unit]]:
        st = self.store
        n = max(st.n_docs, 1)
        groups: List[List[Unit]] = []
        for g in q.groups:
            units: List[Unit] = []
            for alt in g.alts:
                if isinstance(alt, Term) and alt.prefix:
                    from .text import stem as _stem
                    exp = st.prefix_terms(alt.stem)
                    alt_stem = _stem(alt.stem)
                    if alt_stem != alt.stem:
                        exp = sorted(set(exp) | set(st.prefix_terms(alt_stem)))
                    for t in exp:
                        df = st.df(t)
                        units.append(Unit(t + " (from " + alt.surface + ")", st.body_tf(t), st.title_tf(t), df,
                                          rk.idf(n, df), [t], "prefix"))
                elif isinstance(alt, Term):
                    df = st.df(alt.stem)
                    units.append(Unit(alt.surface, st.body_tf(alt.stem), st.title_tf(alt.stem), df,
                                      rk.idf(n, df), [alt.stem], "word", alt.surface))
                else:
                    counts = self._phrase_counts(alt)
                    idf = sum(rk.idf(n, st.df(s)) for s, _ in alt.terms)
                    units.append(Unit('"' + alt.text + '"', counts, {}, len(counts), idf,
                                      [s for s, _ in alt.terms], "phrase"))
            groups.append(units)
        return groups

    def _phrase_counts(self, ph: Phrase, docs: Optional[Set[int]] = None) -> Dict[int, int]:
        st = self.store
        if not ph.terms:
            return {}
        cand: Optional[Set[int]] = None
        if docs is not None:   # a few known docs (receipts): look them up instead of building big sets
            cand = {d for d in docs if all(d in st.postings.get(s, ()) for s, _ in ph.terms)}
        else:
            for s, _ in sorted(ph.terms, key=lambda t: len(st.postings.get(t[0], ()))):  # rarest first
                plist = st.postings.get(s, ())
                cand = set(plist) if cand is None else {d for d in cand if d in plist}
                if not cand:
                    return {}
        out: Dict[int, int] = {}
        first, rest = ph.terms[0], ph.terms[1:]
        for d in cand or ():
            others = [(set(st.positions(s, d)), off) for s, off in rest]
            c = sum(1 for p in st.positions(first[0], d) if all((p + off) in ps for ps, off in others))
            if c:
                out[d] = c
        return out

    def _excluded(self, q: Query) -> Set[int]:
        out: Set[int] = set()
        for alt in q.excludes:
            if isinstance(alt, Phrase):
                out.update(self._phrase_counts(alt))
            elif alt.prefix:
                for t in self.store.prefix_terms(alt.stem):
                    out.update(self.store.docs_with(t))
            else:
                out.update(self.store.docs_with(alt.stem))
        return out

    def _passes_filters(self, meta: dict, f: Dict[str, object], skip: Tuple[str, ...] = ()) -> bool:
        if "type" not in skip and "type" in f and meta["kind"] not in f["type"]:  # type: ignore[operator]
            return False
        if "ext" in f and meta["ext"] not in f["ext"]:  # type: ignore[operator]
            return False
        if "name" in f:
            hay = (meta["name"] + " " + (meta.get("title") or "")).casefold()
            if not all(v in hay for v in f["name"]):  # type: ignore[union-attr]
                return False
        if "path" not in skip and "path" in f and not all(v in meta["path"].casefold()
                                                          for v in f["path"]):  # type: ignore[union-attr]
            return False
        if "after" in f and (meta.get("date") or 0) < f["after"]:  # type: ignore[operator]
            return False
        if "before" in f and (meta.get("date") or 0) >= f["before"]:  # type: ignore[operator]
            return False
        return True

    def _search_locked(self, q: Query, rk, limit: int, offset: int, sort: str) -> Dict[str, object]:
        st = self.store
        out: Dict[str, object] = {"results": [], "total": 0, "warnings": list(q.warnings), "suggestion": None,
                                  "corrected": None, "facets": {"kind": {}, "folder": {}}, "message": None}
        if q.stopwords_only:
            out["message"] = ("Those are all very common words (like 'the' or 'and') that appear everywhere, "
                              f"so {APP_NAME} ignores them. Add a more specific word.")
            return out
        if q.empty:
            if not q.raw.strip():
                out["message"] = "Type a word or phrase to search."
            elif q.excludes:
                out["message"] = ("Add a word to search for: a minus word like -" + (getattr(q.excludes[0], "surface", None) or "\"%s\"" % getattr(q.excludes[0], "text", "")) +
                                  " only removes files from the results.")
            else:
                out["message"] = "Nothing searchable in that query (only punctuation or symbols). Try a word."
            return out

        groups = self._units(q, rk)
        avgdl = st.avgdl
        n_groups = len(groups)

        # ---------- phase 1: score every candidate from postings
        # Hot loop (runs once per matching document per word): keep it allocation-free. A cell is
        # (score, unit, tf_body, tf_title, exact); the receipt's detail is recomputed only for shown rows.
        scores: Dict[int, List[Optional[tuple]]] = {}
        meta_of = st.meta
        term_score = rk.term_score
        for gi, units in enumerate(groups):
            for u in units:
                body, title, idf = u.body, u.title, u.idf
                check_form = u.kind == "word" and bool(u.surface)
                cands = body.keys() | title.keys() if (title and u.kind != "phrase") else body.keys()
                for d in cands:
                    meta = meta_of.get(d)
                    if meta is None:
                        continue
                    tf_b = body.get(d, 0)
                    tf_t = title.get(d, 0) if u.kind != "phrase" else 0
                    sc = term_score(tf_b + TITLE_WEIGHT * tf_t, idf, meta["length"], avgdl)[0]
                    exact = True
                    if check_form and not st.has_surface(d, u.surface):
                        exact = False   # only a different form of the word (stemming) matched
                        sc *= VARIANT_FACTOR
                    row = scores.get(d)
                    if row is None:
                        row = scores[d] = [None] * n_groups
                    cur = row[gi]
                    if cur is None or sc > cur[0]:
                        row[gi] = (sc, u, tf_b, tf_t, exact)

        if not groups:  # filter-only query: list everything that passes the filters
            scores = {d: [] for d in st.meta}

        excluded = self._excluded(q) if q.excludes else set()
        required = [gi for gi, g in enumerate(q.groups) if g.required]
        kind_facet: Dict[str, int] = {}
        folders: Dict[str, int] = {}
        base: List[Tuple[float, int]] = []
        for d, row in scores.items():
            if d in excluded or any(row[gi] is None for gi in required):
                continue
            meta = st.meta[d]
            # Each facet counts as if its own filter were off, so you can switch between values.
            if self._passes_filters(meta, q.filters, skip=("type",)):
                kind_facet[meta["kind"]] = kind_facet.get(meta["kind"], 0) + 1
            if self._passes_filters(meta, q.filters, skip=("path",)):
                p = meta["path"]
                top = p.split("/", 1)[0] if "/" in p else "(top level)"
                folders[top] = folders.get(top, 0) + 1
            if not self._passes_filters(meta, q.filters):
                continue
            matched = _matched(row)
            raw_sum = sum(c[0] for c in row if c is not None)
            cov = (matched / n_groups) ** COVERAGE_POWER if n_groups > 1 else 1.0
            base.append((raw_sum * cov, d))

        out["total"] = len(base)
        out["facets"]["kind"] = kind_facet  # type: ignore[index]
        out["facets"]["folder"] = dict(sorted(folders.items(), key=lambda kv: (-kv[1], kv[0]))[:12])  # type: ignore[index]

        out["suggestion"] = self._suggest(q, groups)
        if not base:
            if not out["suggestion"]:
                out["message"] = "No files match. Try fewer words, a prefix like recur*, or check the Health Report " \
                                 f"for files {APP_NAME} couldn't read."
            return out

        # ---------- phase 2: position bonuses for the top candidates
        base.sort(key=lambda x: (-x[0], st.meta[x[1]]["path"], st.meta[x[1]].get("sub") or ""))
        if sort == "date":   # order is known without scores: only the visible page needs a receipt
            base.sort(key=lambda x: (-(st.meta[x[1]].get("date") or 0), st.meta[x[1]]["path"]))
        elif sort == "name":
            base.sort(key=lambda x: (st.meta[x[1]]["name"].casefold(), st.meta[x[1]]["path"]))
        if sort == "relevance":
            head = base[:max(PHASE2_TOP, offset + limit)]
        else:
            head = base[offset:offset + limit]
        final: List[Tuple[float, int, dict]] = []
        for s_cov, d in head:
            receipt = self._receipt(d, scores[d], groups, q, s_cov, rk) if groups else {"total": 0.0}
            final.append((receipt["total"], d, receipt))
        if sort == "relevance":
            tail = [(s, d, None) for s, d in base[len(head):]]
        else:
            tail = []
            final = [(s, d, None) for s, d in base[:offset]] + final + [(s, d, None) for s, d in base[offset + limit:]]

        def key_rel(x):
            m = st.meta[x[1]]
            return (-round(x[0], 9), m["path"], m.get("sub") or "")

        if sort == "relevance":
            final.sort(key=key_rel)
        ordered = final + tail
        top_score = max((x[0] for x in final if x[2] is not None), default=0.0) or 1.0
        stems = self._match_stems(groups)
        is_match = (lambda t: t in stems)

        for rank, (score, d, receipt) in enumerate(ordered[offset:offset + limit], start=offset + 1):
            meta = st.meta[d]
            hits = []
            row = scores.get(d) or []
            for gi, units in enumerate(groups):
                if gi < len(row) and row[gi] is not None:
                    for u in units:
                        for s in u.stems:
                            hits.extend((p, gi) for p in st.positions(s, d))
            snip = make_snippets(st.text(d), st.checkpoints.get(d, []), hits, is_match)
            out["results"].append({  # type: ignore[union-attr]
                "rank": rank, "id": d, "path": meta["path"], "name": meta["name"], "title": meta["title"],
                "kind": meta["kind"], "ext": meta["ext"], "sub": meta.get("sub"), "size": meta["size"],
                "mtime": meta["mtime"], "date": meta.get("date"), "lines": meta.get("lines"),
                "email": meta.get("meta") or None,
                "score": round(score, 4), "relevance": round(score / top_score, 4) if groups else None,
                "matches": len(hits), "snippets": snip["snippets"], "more": snip["more"],
                "receipt": receipt,
            })
        return out

    def _match_stems(self, groups: List[List[Unit]]) -> Set[str]:
        return {s for units in groups for u in units for s in u.stems}

    def _receipt(self, d: int, row, groups: List[List[Unit]], q: Query, s_cov: float, rk) -> dict:
        st = self.store
        n_groups = len(groups)
        terms = []
        raw_sum = 0.0
        for gi, cell in enumerate(row):
            label = q.groups[gi].label
            if cell is None:
                terms.append({"term": label, "matched": False, "score": 0.0})
                continue
            s, u, tf_b, tf_t, exact = cell
            tf_eff = tf_b + TITLE_WEIGHT * tf_t
            _, det = rk.term_score(tf_eff, u.idf, st.meta[d]["length"], st.avgdl or 1.0)
            raw_sum += s
            terms.append({"term": label, "matched": True, "via": u.label, "kind": u.kind,
                          "tf_body": tf_b, "tf_title": tf_t, "tf_eff": round(tf_eff, 3),
                          "df": u.df, "idf": round(u.idf, 4), "tf_part": det["tf_part"],
                          "length_factor": det["length_factor"], "exact": exact,
                          "found_as": [] if exact else self._forms(d, u.stems[0]),
                          "variant_coverage": VARIANT_COVERAGE if n_groups > 1 else 1.0,
                          "variant_factor": VARIANT_FACTOR,
                          "score": round(s, 4)})
        matched = _matched(row)
        cov = (matched / n_groups) ** COVERAGE_POWER if n_groups > 1 else 1.0
        base_score = raw_sum * cov
        bonuses = []
        # closeness: smallest window containing one position from every matched group
        pos_lists = []
        for gi, cell in enumerate(row):
            if cell is None:
                continue
            ps: List[int] = []
            for u in groups[gi]:
                for s in u.stems:
                    ps.extend(st.positions(s, d))
            if ps:
                pos_lists.append(sorted(set(ps)))
        if len(pos_lists) >= 2:
            span = _min_window(pos_lists)
            k = len(pos_lists)
            b = PROXIMITY_WEIGHT * base_score * k / span
            if b > 1e-9:
                bonuses.append({"label": f"words close together (within {span} words)", "value": round(b, 4),
                                "span": span})
        if len(q.plain_seq) >= 2:
            ph = Phrase(terms=q.plain_seq, text="")
            hits = self._phrase_counts(ph, {d}).get(d, 0)
            if hits:
                w = PHRASE_WEIGHT + PHRASE_EXTRA * min(hits - 1, PHRASE_EXTRA_CAP)
                times = "once" if hits == 1 else f"{hits} times"
                bonuses.append({"label": f"exact phrase, in your order ({times})", "value": round(w * base_score, 4)})
        total = base_score + sum(b["value"] for b in bonuses)
        return {"terms": terms, "matched": round(matched, 2), "of": n_groups, "coverage": round(cov, 4),
                "base": round(base_score, 4), "bonuses": bonuses, "total": round(total, 4),
                "ranker": self.ranker_name, "avgdl": round(st.avgdl, 1), "length": st.meta[d]["length"]}

    def _forms(self, d: int, stem_: str) -> List[str]:
        """The word forms in document d that reduce to this stem (for the receipt)."""
        import bisect
        from .text import stem as _stem
        surf = self.store.doc_surfaces.get(d, [])
        i = bisect.bisect_left(surf, stem_[:3])
        out = []
        while i < len(surf) and surf[i].startswith(stem_[:3]) and len(out) < 3:
            if _stem(surf[i]) == stem_:
                out.append(surf[i])
            i += 1
        return out

    def _suggest(self, q: Query, groups: List[List[Unit]]) -> Optional[str]:
        fixes: Dict[str, str] = {}
        for g, units in zip(q.groups, groups):
            if len(g.alts) == 1 and isinstance(g.alts[0], Term) and not g.alts[0].prefix \
                    and g.alts[0].surface.isalpha():   # don't 'fix' c++, ticket numbers or emails
                if units and units[0].df == 0:
                    if self._speller is None:
                        self._speller = Speller(self.store.surfaces())
                    fix = self._speller.suggest(g.alts[0].surface)
                    if fix:
                        fixes[g.label] = fix
        if not fixes:
            return None
        words = []
        for w in q.raw.split():
            core = w.lstrip("+")
            words.append(w.replace(core, fixes[core]) if core in fixes else w)
        return " ".join(words)

    # ================================================================ documents / reports
    def document(self, doc_id: int, raw_query: str = "") -> Optional[dict]:
        with self.lock:
            meta = self.store.doc(int(doc_id))
            if meta is None:
                return None
            text = self.store.text(int(doc_id))
            q = parse(raw_query or "")
            stems = set(q.all_stems())
            prefixes = [a.stem for g in q.groups for a in g.alts if isinstance(a, Term) and a.prefix]
        clipped = len(text) > VIEWER_MAX_CHARS
        shown = text[:VIEWER_MAX_CHARS]

        def is_match(t: str) -> bool:
            return t in stems or any(t.startswith(p) for p in prefixes)

        hl = highlight_all(shown, is_match) if (stems or prefixes) else []
        return {"id": meta["id"], "path": meta["path"], "name": meta["name"], "title": meta["title"],
                "kind": meta["kind"], "sub": meta.get("sub"), "size": meta["size"], "mtime": meta["mtime"],
                "lines": meta.get("lines"), "email": meta.get("meta") or None, "text": shown,
                "clipped": clipped, "highlights": hl, "abs": meta.get("abs")}

    # ================================================================ related files
    def related(self, doc_id: int, limit: int = 6, k_terms: int = 16) -> Optional[dict]:
        """Files that talk about the same things as this one, and the words that link them.

        The source's most distinctive words (BM25 weight in the source: frequent there, rare in the
        folder) become a weighted query; every other document is scored on those words with the same
        ranker as search. Similarity = that score / the source's score against itself, so 100% means
        "uses these words as heavily as the source does". Deterministic, explainable, no AI."""
        t0 = time.perf_counter()
        d = int(doc_id)
        with self.lock:
            st = self.store
            meta = st.doc(d)
            if meta is None:
                return None
            n, avgdl, rk = st.n_docs, st.avgdl, self.ranker

            def tf(term: str, doc: int) -> float:
                return len(st.postings.get(term, {}).get(doc, ())) + 2 * st.titles.get(term, {}).get(doc, 0)

            def dl(doc: int) -> int:
                m = st.doc(doc)
                return (m or {}).get("length", 1) or 1

            cands = []
            for term in st.doc_terms.get(d, []):
                df = st.df(term)
                if df < 2 or df > max(2, n // 2) or term.isdigit() or len(term) < 3 or ":" in term:   # ":" = clock times
                    continue      # unique to this file (links nothing) or everywhere (links everything)
                idf = rk.idf(n, df)
                w, _ = rk.term_score(tf(term, d), idf, dl(d), avgdl)
                cands.append((w, term, idf))
            cands.sort(reverse=True)
            top = cands[:k_terms]
            if not top:
                return {"source": {"id": d, "title": meta["title"], "path": meta["path"]}, "terms": [],
                        "results": [], "took_ms": round((time.perf_counter() - t0) * 1000, 2),
                        "note": "This file has no words it shares with other files."}
            wmax = top[0][0]
            self_score = sum(w * (w / wmax) for w, _, _ in top)
            scores: Dict[int, float] = {}
            shared: Dict[int, List[Tuple[float, str]]] = {}
            for w, term, idf in top:
                for e in st.docs_with(term) | set(st.titles.get(term, {})):
                    if e == d:
                        continue
                    s, _ = rk.term_score(tf(term, e), idf, dl(e), avgdl)
                    c = s * (w / wmax)
                    scores[e] = scores.get(e, 0.0) + c
                    shared.setdefault(e, []).append((c, term))
            # Coverage, like search: a file sharing one or two minor words is a coincidence, not a relative.
            total_w = sum(w / wmax for w, _, _ in top)
            wt = {t: w / wmax for w, t, _ in top}
            for e in list(scores):
                cov = sum(wt[t] for _, t in shared[e]) / total_w
                if len(shared[e]) < 2:
                    del scores[e]
                    continue
                scores[e] *= cov ** 0.5
            ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:max(1, min(int(limit), 20))]
            out = []
            for e, s in ranked:
                m = st.doc(e)
                words = [self._label(e, t) for _, t in sorted(shared[e], reverse=True)[:5]]
                out.append({"id": e, "title": m["title"], "path": m["path"], "kind": m["kind"], "sub": m.get("sub"),
                            "score": round(s, 3), "similarity": round(min(1.0, s / self_score), 3),
                            "shared": words, "shared_count": len(shared[e])})
            terms = [{"term": self._label(d, t), "weight": round(w / wmax, 3), "df": st.df(t)} for w, t, _ in top]
        return {"source": {"id": d, "title": meta["title"], "path": meta["path"]}, "terms": terms, "results": out,
                "took_ms": round((time.perf_counter() - t0) * 1000, 2)}

    def _label(self, d: int, stem_: str) -> str:
        forms = self._forms(d, stem_)
        return forms[0] if forms else stem_

    def health(self) -> dict:
        with self.lock:
            rows = [f["outcome"] for f in self.files.values()]
        counts = {s: 0 for s in STATUSES}
        by_code: Dict[str, int] = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
            by_code[r["code"]] = by_code.get(r["code"], 0) + 1
        order = {s: i for i, s in enumerate((SKIPPED, WARNING, EMPTY, IGNORED, INDEXED))}
        rows.sort(key=lambda r: (order.get(r["status"], 9), r["code"], r["path"]))
        return {"root": self.root, "files": len(rows), "counts": counts, "by_code": by_code,
                "docs": self.store.n_docs, "rows": rows, "notes": self.notes + ([self.persist_error] if
                                                                              self.persist_error else []),
                "crashes": 0, "reasons": REASONS}

    def overview(self) -> dict:
        """Folder X-ray: what this folder is about before you type anything.

        Topics are the words that best split the folder into groups: present in several files but
        not most of them (df x idf, the same rarity the ranker uses), and repeated inside the files
        that use them (burstiness: mentions per file), which separates "recursion" from "every".
        Cached per index generation."""
        key = (self.generation, self.store.n_docs)
        if getattr(self, "_overview_key", None) == key:
            return self._overview
        t0 = time.perf_counter()
        with self.lock:
            st = self.store
            n = st.n_docs
            cands = []
            for term, plist in st.postings.items():
                df = len(plist)
                if df < 3 or df > max(3, n // 4) or len(term) < 4 or not term.isalpha():
                    continue
                burst = sum(len(p) for p in plist.values()) / df
                cands.append((df * self.ranker.idf(n, df) * (burst - 0.5), df, term))
            cands.sort(reverse=True)
            topics = []
            for score, df, term in cands[:24]:
                first = next(iter(st.postings[term]))
                topics.append({"term": self._label(first, term), "df": df, "weight": round(score, 2)})
            if topics:
                top = topics[0]["weight"] or 1
                for t in topics:
                    t["weight"] = round(t["weight"] / top, 3)
            # constellation lines: two topics are linked when they share files (Jaccard on doc sets)
            sets = {t["term"]: set(st.postings[c[2]].keys()) for t, c in zip(topics, cands[:24])}
            names = list(sets)
            links = []
            for i in range(len(names)):
                for j in range(i + 1, len(names)):
                    a_, b_ = sets[names[i]], sets[names[j]]
                    inter = len(a_ & b_)
                    if inter >= 2:
                        links.append({"a": names[i], "b": names[j], "shared": inter, "jaccard": round(inter / len(a_ | b_), 3)})
            links.sort(key=lambda x: -x["jaccard"])
            links = links[:40]
            # the sky: the folder's vocabulary, every word a star (df = brightness)
            lex = []
            for term, plist in st.postings.items():
                df = len(plist)
                if len(term) >= 3 and term.isalpha():
                    lex.append((df, term))
            lex.sort(key=lambda x: (-x[0], x[1]))
            lexicon = [[self._label(next(iter(st.postings[t])), t), df] for df, t in lex[:1400]]
            metas = list(st.docs())
            recent = sorted(metas, key=lambda m: (-(m.get("date") or m.get("mtime") or 0), m["id"]))[:5]
            recent = [{"id": m["id"], "title": m["title"], "path": m["path"], "kind": m["kind"],
                       "date": m.get("date") or m.get("mtime")} for m in recent]
        self._overview = {"topics": topics, "links": links, "lexicon": lexicon, "recent": recent,
                          "took_ms": round((time.perf_counter() - t0) * 1000, 2)}
        self._overview_key = key
        return self._overview

    def stats(self) -> dict:
        with self.lock:
            kinds: Dict[str, int] = {}
            for m in self.store.docs():
                kinds[m.get("kind", "note")] = kinds.get(m.get("kind", "note"), 0) + 1
            return {"root": self.root, "docs": self.store.n_docs, "files": len(self.files),
                    "terms": self.store.term_count(), "avg_words": round(self.store.avgdl, 1),
                    "kinds": kinds, "ranker": self.ranker_name, "last_scan": self.last_scan,
                    "generation": self.generation, "index_file": self._cache_path() if self.persist else None,
                    "root_missing": self.root_missing,
                    "persist_error": self.persist_error}


def _stream_json(write: Callable[[str], None], obj, depth: int = 0) -> None:
    """json.dumps(obj), written in pieces: the top three levels of dicts are walked item by item
    (keys become strings, as json does), so saving a 50,000-note index never builds one giant string."""
    if isinstance(obj, dict) and depth <= 2:
        write("{")
        buf: List[str] = []
        for i, (k, v) in enumerate(obj.items()):
            key = json.dumps(k if isinstance(k, str) else str(k), ensure_ascii=False)
            if depth < 2 and isinstance(v, dict):
                if buf:
                    write("".join(buf))
                    buf = []
                write(("," if i else "") + key + ":")
                _stream_json(write, v, depth + 1)
            else:
                buf.append(("," if i else "") + key + ":" + json.dumps(v, ensure_ascii=False, separators=(",", ":")))
                if len(buf) >= 2000:
                    write("".join(buf))
                    buf = []
        if buf:
            write("".join(buf))
        write("}")
    else:
        write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))


def _settle_heap() -> None:
    """After (re)indexing, move the long-lived index objects out of the garbage collector's way.

    The index is millions of small dicts/lists that live for the whole session. Without this, Python's
    full GC pass re-walks all of them every so often and a random search stalls for 100-300 ms.
    """
    gc.collect()
    if hasattr(gc, "freeze"):
        gc.freeze()


def _live(registry, name: str, what: str):
    """Look a plug-in up by name; roadmap placeholders (registered as None) give a clear error."""
    obj = registry.get(name)
    if obj is None:
        known = ", ".join(n for n in registry.names() if registry.get(n) is not None)
        raise RootError(f"The {what} '{name}' isn't available"
                        + (" yet (it's on the roadmap)." if name in registry else f". Available: {known}."))
    return obj


def _validate(store: MemoryStore, files: dict) -> None:
    """Structural checks on a loaded index (cheap: proportional to documents, not words)."""
    if not isinstance(files, dict):
        raise ValueError("bad files table")
    need = {"path": str, "name": str, "kind": str, "ext": str, "length": int, "size": int}
    for d, m in store.meta.items():
        if not isinstance(m, dict) or any(not isinstance(m.get(k), t) for k, t in need.items()):
            raise ValueError(f"bad document record {d}")
        if not isinstance(store.texts.get(d), str):
            raise ValueError(f"missing text for document {d}")
        cps = store.checkpoints.get(d, [])
        if not isinstance(cps, list) or any(type(c) is not int for c in cps):
            raise ValueError(f"bad checkpoints for document {d}")
    ids = set(store.meta)
    for table in (store.postings, store.titles):
        for term, plist in table.items():
            if not isinstance(plist, dict) or not ids.issuperset(plist):
                raise ValueError(f"posting list for {term!r} points at unknown documents")
    for rel, f in files.items():
        if not isinstance(f, dict) or not isinstance(f.get("outcome"), dict) or \
                not ids.issuperset(f.get("docs") or []):
            raise ValueError(f"bad file record {rel!r}")


def _matched(row) -> float:
    """How many query words a document has: 1 each when exact, a half when only another form matched."""
    return sum((1.0 if c[4] else VARIANT_COVERAGE) for c in row if c is not None)


def _min_window(lists: List[List[int]]) -> int:
    """Smallest span (in words) containing one element from each sorted list."""
    heap = [(lst[0], i, 0) for i, lst in enumerate(lists)]
    heapq.heapify(heap)
    hi = max(lst[0] for lst in lists)
    best = hi - heap[0][0] + 1
    while True:
        lo, i, j = heapq.heappop(heap)
        best = min(best, hi - lo + 1)
        if best == len(lists):
            return best
        if j + 1 >= len(lists[i]):
            return best
        nxt = lists[i][j + 1]
        hi = max(hi, nxt)
        heapq.heappush(heap, (nxt, i, j + 1))
