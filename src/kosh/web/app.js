/* Search UI. Vanilla JS, no build step, no network beyond this computer.
   Every piece of file content is inserted with textContent: nothing from your
   files is ever interpreted as HTML. */
"use strict";

const $ = (sel) => document.querySelector(sel);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = text;
  return n;
};

const S = {
  meta: null, status: null, q: "", sort: "relevance", ranker: "bm25",
  results: [], sel: -1, reqId: 0, generation: 0, lastEventAt: Date.now() / 1000,
  viewer: { marks: [], cur: -1 },
};

const KIND = { note: ["📝", "Note"], email: ["✉️", "Email"], doc: ["📄", "Document"], web: ["🌐", "Web page"] };
const TERM_COLORS = ["var(--t1)", "var(--t2)", "var(--t3)", "var(--t4)", "var(--t5)", "var(--t6)"];

async function api(path, params, opts) {
  const url = new URL(path, location.origin);
  if (params) for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, v);
  let res;
  try { res = await fetch(url, opts); } catch (e) { S.serverErrors = (S.serverErrors || 0) + 1; HUD.errors(); throw e; }
  if (res.status >= 500) { S.serverErrors = (S.serverErrors || 0) + 1; HUD.errors(); }
  let data = null;
  try { data = await res.json(); } catch (e) { data = { error: "Unexpected response from the server." }; }
  if (!res.ok) { const err = new Error((data && data.error) || res.statusText); err.status = res.status; throw err; }
  return data;
}
const post = (path, body) => api(path, null, {
  method: "POST", headers: { "Content-Type": "application/json", "X-Kosh": "1" }, body: JSON.stringify(body || {}),
});

/* ---------- formatting ---------- */
function fmtSize(n) {
  if (!n && n !== 0) return "";
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(n < 10240 ? 1 : 0) + " KB";
  return (n / 1048576).toFixed(1) + " MB";
}
function fmtDate(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
function shortRoot(p) {
  if (!p) return "No folder";
  const parts = p.split("/").filter(Boolean);
  return parts.length > 2 ? "…/" + parts.slice(-2).join("/") : p;
}
function highlighted(text, ranges, cls) {
  const frag = document.createDocumentFragment();
  let last = 0;
  for (const [a, b] of ranges) {
    if (a < last || b > text.length) continue;
    frag.appendChild(document.createTextNode(text.slice(last, a)));
    const m = el("mark", cls, text.slice(a, b));
    frag.appendChild(m);
    last = b;
  }
  frag.appendChild(document.createTextNode(text.slice(last)));
  return frag;
}
/* Previews read like prose: drop markdown markers (**bold**, *em*, ## headings, `code`) and move the
   highlight offsets with them. The viewer still shows the file exactly as it is. */
function plainPreview(text, ranges) {
  const drop = new Uint8Array(text.length);
  const mark = (re, group) => {
    for (const m of text.matchAll(re)) {
      const start = m.index + (group ? m[0].indexOf(m[group]) : 0);
      const len = group ? m[group].length : m[0].length;
      for (let i = start; i < start + len; i++) drop[i] = 1;
    }
  };
  mark(/\*\*|__|`/g);
  mark(/(?:^|\s)(#{1,6}\s)/g, 1);
  mark(/(?<![\w*])\*(?=[^\s*])|(?<=[^\s*])\*(?![\w*])/g);
  const map = new Int32Array(text.length + 1);
  let out = "";
  for (let i = 0; i < text.length; i++) { map[i] = out.length; if (!drop[i]) out += text[i]; }
  map[text.length] = out.length;
  const r2 = ranges.map(([a, b]) => [map[a], map[Math.min(b, text.length)]]).filter(([a, b]) => b > a);
  return [out, r2];
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.hidden = true; }, 3200);
}

/* ---------- boot ---------- */
async function boot() {
  applyTheme(localStorage.getItem("kosh-theme"));
  try {
    S.meta = await api("/api/meta");
    fillRankers(S.meta);
    document.title = S.meta.name + " · " + S.meta.tagline;
    document.querySelectorAll("[data-app-name]").forEach((n) => (n.textContent = S.meta.name));
    document.querySelectorAll("[data-app-tagline]").forEach((n) => (n.textContent = S.meta.tagline));
    $("#rev").textContent = "REV " + S.meta.version;
  } catch (e) { /* server will tell us more via status */ }
  const params = new URLSearchParams(location.search);
  S.q = params.get("q") || "";
  S.sort = params.get("sort") || "relevance";
  S.ranker = params.get("ranker") || "bm25";
  $("#q").value = S.q;
  $("#sort").value = S.sort;
  $("#ranker").value = S.ranker;
  ["recurion", '"machine learning"', "hostel fee", "type:email interview", "ticket 4821"].forEach((t) => {
    const c = el("button", "chip", t);
    c.onclick = () => { $("#q").value = t; runSearch(true); };
    $("#tryChips").appendChild(c);
  });
  bindEvents();
  HUD.init();
  await pollStatus(true);
  setInterval(pollStatus, 1500);
  if (!S.q) $("#q").focus();   // a shared ?q= link lands ready for J/K/W/R, not typing
  Tour.bind();
  Tour.maybeFirstRun();
}

function fillRankers(meta) {   // built-in rankers plus any loaded with --plugin
  const sel = $("#ranker");
  const live = ((meta && meta.plugins && meta.plugins.rankers) || []).filter((r) => r.status !== "roadmap");
  if (!live.length) return;
  sel.textContent = "";
  for (const r of live) {
    const o = el("option", "", r.name === "bm25" ? "BM25" : r.name === "tfidf" ? "TF-IDF" : r.name);
    o.value = r.name; o.title = r.label || r.name; sel.appendChild(o);
  }
  sel.value = S.ranker;
}

/* ---------- status / live index ---------- */
async function pollStatus(first) {
  let st;
  try { st = await api("/api/status"); } catch (e) { showBanner("error", "Lost contact with the search server. Is it still running?"); return; }
  const prevState = S.status && S.status.state;
  S.status = st;
  HUD.live(st);
  $("#folderName").textContent = st.root ? shortRoot(st.root) : "Choose a folder";
  $("#folderChip").title = (st.root || "") + "  (F to change)";
  if (st.state === "building") {
    renderLoading(st.progress);
    return;
  }
  if (st.state === "error") {
    renderError(st.error);
    return;
  }
  const rw = $("#rootWarn");
  rw.hidden = !st.missing;
  if (st.missing) rw.textContent = "⚠ " + st.error;
  if (first || prevState !== "ready" || st.generation !== S.generation) {
    const changed = !first && prevState === "ready" && st.generation !== S.generation;
    S.generation = st.generation;
    refreshHealthChip();
    HUD.stats();
    if (changed) {
      const ev = (st.events || []).filter((e) => e.at > S.lastEventAt && e.kind === "update").pop();
      if (ev) toast(liveMsg(ev));
    }
    if (prevState === "building" && st.error) showBanner("error", st.error);
    runSearch(false);
  }
  if (st.events && st.events.length) S.lastEventAt = Math.max(S.lastEventAt, st.events[st.events.length - 1].at);
}
function liveMsg(ev) {
  const bits = [];
  if (ev.added) bits.push(ev.added + " new");
  if (ev.changed) bits.push(ev.changed + " changed");
  if (ev.removed) bits.push(ev.removed + " removed");
  return "Index updated live: " + bits.join(", ") + " file" + ((ev.added + ev.changed + ev.removed) === 1 ? "" : "s");
}

async function refreshHealthChip() {
  try {
    const h = await api("/api/health");
    const chip = $("#healthChip");
    chip.textContent = "";
    chip.appendChild(document.createTextNode("Health"));
    const c = h.counts;
    [["indexed", c.indexed + c.warning], ["skipped", c.skipped + c.empty]].forEach(([k, v]) => {
      const dot = el("span", "dot bg-" + k);
      chip.appendChild(dot);
      chip.appendChild(document.createTextNode(v));
    });
    chip.title = `${c.indexed + c.warning} indexed · ${c.empty} empty · ${c.skipped} skipped · ${c.ignored} ignored (H)`;
    S.health = h;
    HUD.health(h);
  } catch (e) { /* ignore */ }
}

/* ---------- search ---------- */
let debounceT = null;
function scheduleSearch() {
  clearTimeout(debounceT);
  debounceT = setTimeout(() => runSearch(true), 140);
}
async function runSearch(pushUrl) {
  S.q = $("#q").value;
  S.sort = $("#sort").value;
  S.ranker = $("#ranker").value;
  if (pushUrl) {
    const u = new URL(location.href);
    S.q ? u.searchParams.set("q", S.q) : u.searchParams.delete("q");
    S.sort !== "relevance" ? u.searchParams.set("sort", S.sort) : u.searchParams.delete("sort");
    S.ranker !== "bm25" ? u.searchParams.set("ranker", S.ranker) : u.searchParams.delete("ranker");
    history.replaceState(null, "", u);
  }
  updateExportLinks();
  if (!/\bafter:\S+/.test(S.q)) $("#when").value = "";
  if (!S.status || S.status.state !== "ready") return;
  if (!S.q.trim()) { renderWelcome(); return; }
  const id = ++S.reqId;
  let res;
  try {
    const exact = S.exactOnce ? "1" : "";
    S.exactOnce = false;
    res = await api("/api/search", { q: S.q, sort: S.sort, ranker: S.ranker, limit: 30, exact });
  } catch (e) {
    if (id === S.reqId) renderError(e.message);
    return;
  }
  if (id !== S.reqId) return; // a newer keystroke won
  renderResults(res);
  HUD.query(res);
  if (typeof Cosmos !== "undefined") Cosmos.searched(res);
  if (typeof Bench !== "undefined") Bench.searched(res);
}
function updateExportLinks() {
  const qs = new URLSearchParams({ q: S.q, sort: S.sort });
  $("#exportCsv").href = "/api/export?format=csv&" + qs;
  $("#exportJson").href = "/api/export?format=json&" + qs;
  $("#exportBox").hidden = !S.q.trim();
}

/* ---------- renderers ---------- */
function clearMain() {
  $("#results").textContent = "";
  $("#welcome").hidden = true;
  $("#banner").hidden = true;
  $("#summary").textContent = "";
}
function showBanner(kind, content) {
  const b = $("#banner");
  b.className = "banner " + (kind || "");
  b.textContent = "";
  if (typeof content === "string") b.textContent = content; else b.appendChild(content);
  b.hidden = false;
}
function renderWelcome() {
  clearMain();
  $("#facets").textContent = "";
  $("#folderFacets").textContent = "";
  $("#welcome").hidden = false;
  document.body.classList.remove("searching");
  const n = S.status ? S.status.docs : 0;
  $("#summary").textContent = n ? `${n.toLocaleString()} documents indexed and ready.` : "";
  S.results = []; S.sel = -1;
  renderXray();
}
/* Folder X-ray: topics (click to search) and the latest files (click to open), before any typing. */
async function renderXray() {
  const box = $("#xray");
  if (!box || !S.status || S.status.state !== "ready") return;
  let o;
  try { o = await api("/api/overview"); } catch (e) { return; }
  box.textContent = "";
  if (o.topics.length) {
    const col = el("div", "xr-col");
    const h = el("div", "xr-h"); h.appendChild(el("b", "", "What this folder is about")); h.appendChild(el("span", "", "words that set files apart · click to search"));
    col.appendChild(h);
    const cloud = el("div", "xr-topics");
    for (const t of o.topics.slice(0, 18)) {
      const c = el("button", "xr-topic", t.term);
      c.style.setProperty("--w", t.weight);
      c.title = `in ${t.df} documents`;
      c.onclick = () => { $("#q").value = t.term; runSearch(true); };
      cloud.appendChild(c);
    }
    col.appendChild(cloud);
    box.appendChild(col);
  }
  if (o.recent.length) {
    const col = el("div", "xr-col");
    const h = el("div", "xr-h"); h.appendChild(el("b", "", "Latest")); h.appendChild(el("span", "", "newest first · click to open"));
    col.appendChild(h);
    for (const r of o.recent) {
      const it = el("button", "xr-recent");
      it.appendChild(el("span", "xr-kind", (KIND[r.kind] || KIND.note)[1]));
      it.appendChild(el("b", "", r.title));
      it.appendChild(el("span", "xr-date", fmtDate(r.date)));
      it.title = r.path;
      it.onclick = () => openDoc(r.id);
      col.appendChild(it);
    }
    box.appendChild(col);
  }
}
function renderLoading(p) {
  clearMain();
  const box = el("div", "loading");
  box.appendChild(el("div", "spinner"));
  box.appendChild(el("div", "", p && p.files ? `Indexing… ${p.files.toLocaleString()} files looked at` : "Indexing your folder…"));
  if (p && p.current) box.appendChild(el("div", "muted", p.current));
  $("#results").appendChild(box);
}
function renderError(msg) {
  clearMain();
  const box = el("div", "empty");
  box.appendChild(el("h2", "", "Can't search this folder"));
  box.appendChild(el("p", "", msg || "Something went wrong."));
  const b = el("button", "btn primary", "Choose another folder");
  b.onclick = openFolderDlg;
  box.appendChild(b);
  $("#results").appendChild(box);
}

function renderResults(res) {
  clearMain();
  S.results = res.results || [];
  S.sel = S.results.length ? 0 : -1;
  renderFacets(res);
  if (res.corrected) {
    const f = document.createDocumentFragment();
    f.appendChild(document.createTextNode("Showing results for "));
    f.appendChild(el("b", "", res.corrected.to));
    f.appendChild(document.createTextNode(" (fixed a word that isn't in any file). "));
    const inst = el("button", "linkish", "Search instead for " + res.corrected.from);
    inst.onclick = () => { S.exactOnce = true; runSearch(true); };
    f.appendChild(inst);
    showBanner("warn", f);
  } else if (res.suggestion) {
    const f = document.createDocumentFragment();
    f.appendChild(document.createTextNode("Did you mean "));
    const a = el("button", "linkish", res.suggestion);
    a.onclick = () => { $("#q").value = res.suggestion; runSearch(true); };
    f.appendChild(a);
    f.appendChild(document.createTextNode("?"));
    showBanner("", f);
  }
  if (res.warnings && res.warnings.length && !res.corrected) {
    const w = el("div", "muted", "Note: " + res.warnings.join(" "));
    $("#summary").before(w);
    setTimeout(() => w.remove(), 0 + 15000);
  }
  if (!S.results.length) {
    const box = el("div", "empty");
    if (typeof Flair !== "undefined") box.appendChild(Flair.pixel("lost", 64));
    box.appendChild(el("h2", "", res.message && res.total === 0 && !res.suggestion ? "Nothing found" : "No matching files"));
    box.appendChild(el("p", "", res.message || "Try fewer or different words."));
    const hb = el("button", "linkish", "Open the Health Report");
    hb.onclick = openHealth;
    if ((S.health && (S.health.counts.skipped || S.health.counts.empty))) {
      const p = el("p", "");
      p.appendChild(document.createTextNode("Some files couldn't be read. "));
      p.appendChild(hb);
      box.appendChild(p);
    }
    $("#results").appendChild(box);
    $("#summary").textContent = `Searched ${res.searched.toLocaleString()} documents in ${res.took_ms} ms.`;
    document.body.classList.add("searching");   // show the empty state where results would be, not below the hero
    return;
  }
  document.body.classList.add("searching");
  const sum = $("#summary");
  sum.textContent = "";
  sum.appendChild(el("b", "", res.total.toLocaleString()));
  // "documents", not files: each email in a mailbox is its own document. No quote marks either:
  // quotes would suggest an exact-phrase search when the words were matched separately.
  sum.appendChild(document.createTextNode(` document${res.total === 1 ? "" : "s"} match `));
  sum.appendChild(el("b", "q-echo", res.corrected ? res.corrected.to : res.query));
  sum.appendChild(document.createTextNode(` · searched ${res.searched.toLocaleString()} documents in ${res.took_ms} ms · ranked by ${res.ranker === "tfidf" ? "TF-IDF" : "BM25"}`));
  if (res.total > S.results.length) sum.appendChild(document.createTextNode(` · showing top ${S.results.length}`));
  const list = $("#results");
  S.results.forEach((r, i) => list.appendChild(renderResult(r, i)));
  list.classList.remove("scan"); void list.offsetWidth; list.classList.add("scan");
  markSel();
}

function renderFolderFacets(res) {
  const box = $("#folderFacets");
  box.textContent = "";
  const folders = Object.entries((res.facets && res.facets.folder) || {}).filter(([k]) => k !== "(top level)");
  if (folders.length < 2 && !/\bin:\S+/.test(S.q)) return;
  const active = new Set((S.q.match(/\bin:(\S+)/g) || []).map((t) => t.slice(3).toLowerCase()));
  box.appendChild(el("span", "lbl", "Folder"));
  for (const [name, n] of folders) {
    const on = active.has(name.toLowerCase());
    const b = el("button", "facet" + (on ? " on" : ""));
    b.appendChild(el("span", "calm-only", "📁 "));
    b.appendChild(document.createTextNode(name));
    b.appendChild(el("span", "n", n));
    // the query language has no spaces in values: use the most distinctive word of the folder name
    const token = name.split(/\s+/).sort((a, b2) => b2.length - a.length)[0];
    b.onclick = () => setToken("in", on ? null : token);
    box.appendChild(b);
  }
}
function setToken(key, value) {
  const re = new RegExp("\\s*\\b" + key + ":\\S+", "g");
  let q = $("#q").value.replace(re, "").trim();
  if (value) q = (q + " " + key + ":" + value).trim();
  $("#q").value = q;
  runSearch(true);
}
function renderFacets(res) {
  renderFolderFacets(res);
  const box = $("#facets");
  box.textContent = "";
  const kinds = (res.facets && res.facets.kind) || {};
  const active = new Set((S.q.match(/type:(\w+)/g) || []).map((t) => t.slice(5)));
  const total = Object.values(kinds).reduce((a, b) => a + b, 0);
  if (!total) return;
  const all = el("button", "facet" + (active.size ? "" : " on"), "All");
  all.appendChild(el("span", "n", total));
  all.onclick = () => setType(null);
  box.appendChild(all);
  for (const k of ["note", "email", "doc", "web"]) {
    if (!kinds[k]) continue;
    const b = el("button", "facet" + (active.has(k) ? " on" : ""));
    b.appendChild(el("span", "calm-only", KIND[k][0] + " "));
    b.appendChild(document.createTextNode(KIND[k][1] + "s"));
    b.appendChild(el("span", "n", kinds[k]));
    b.onclick = () => setType(k);
    box.appendChild(b);
  }
}
function setType(kind) {
  let q = $("#q").value.replace(/\s*type:\w+/g, "").trim();
  if (kind) q = (q + " type:" + kind).trim();
  $("#q").value = q;
  runSearch(true);
}

function renderResult(r, i) {
  const row = el("article", "result");
  row.dataset.index = i;
  const rk = el("div", "rank");
  rk.appendChild(el("span", "calm-only", r.rank));
  rk.appendChild(el("span", "hud-only", String(r.rank).padStart(2, "0")));
  if (r.score !== undefined && r.receipt) rk.appendChild(el("span", "score hud-only", "SCORE " + r.score.toFixed(2)));
  row.appendChild(rk);
  const body = el("div", "r-body");
  const head = el("div", "r-head");
  head.appendChild(el("span", "r-icon", (KIND[r.kind] || KIND.note)[0]));
  head.appendChild(el("span", "r-kind hud-only k-" + r.kind, ((KIND[r.kind] || KIND.note)[1]).toUpperCase()));
  const title = el("button", "r-title", r.title || r.name);
  title.onclick = () => openViewer(i);
  head.appendChild(title);
  body.appendChild(head);
  const path = r.path + (r.sub ? `  ·  email #${r.sub} in mailbox` : "");
  body.appendChild(el("div", "r-path", path));

  for (const sn of r.snippets.slice(0, 3)) {
    const p = el("div", "snip");
    p.appendChild(el("span", "ln", "L" + sn.line));
    p.appendChild(highlighted(...plainPreview(sn.text, sn.highlights)));
    body.appendChild(p);
  }
  body.appendChild(HUD.mix(r));
  if (r.more > 0) body.appendChild(el("div", "more", `+${r.more} more match${r.more === 1 ? "" : "es"} in this file`));

  const meta = el("div", "r-meta");
  if (r.relevance !== null && r.relevance !== undefined) {
    const bar = el("span", "relbar");
    bar.title = `Relevance ${Math.round(r.relevance * 100)}% of the top result`;
    const fill = el("i");
    fill.style.width = Math.max(4, Math.round(r.relevance * 100)) + "%";
    bar.appendChild(fill);
    meta.appendChild(bar);
    meta.appendChild(el("span", "", `${Math.round(r.relevance * 100)}%`));
  }
  meta.appendChild(el("span", "", `${r.matches} match${r.matches === 1 ? "" : "es"}`));
  meta.appendChild(el("span", "", (KIND[r.kind] || KIND.note)[1] + " · " + (r.ext || "").replace(".", "").toUpperCase()));
  meta.appendChild(el("span", "", fmtSize(r.size)));
  meta.appendChild(el("span", "", (r.kind === "email" ? "sent " : "modified ") + fmtDate(r.kind === "email" ? r.date : r.mtime)));
  body.appendChild(meta);

  const actions = el("div", "r-actions");
  const why = el("button", "", "Why this rank?");
  why.onclick = () => toggleReceipt(row, r);
  actions.appendChild(why);
  const open = el("button", "", "Open");
  open.onclick = () => openViewer(i);
  actions.appendChild(open);
  const relb = el("button", "", "Related files");
  relb.title = "Files that talk about the same things (R)";
  relb.onclick = () => toggleRelated(row, r);
  actions.appendChild(relb);
  const copy = el("button", "", "Copy path");
  copy.onclick = () => copyText(r.path, "Path copied");
  actions.appendChild(copy);
  if (S.meta && S.meta.platform === "darwin") {
    const rev = el("button", "", "Show in Finder");
    rev.onclick = () => post("/api/reveal", { id: r.id }).catch((e) => toast(e.message));
    actions.appendChild(rev);
  }
  body.appendChild(actions);
  row.appendChild(body);
  row.addEventListener("click", (e) => { if (e.target === row || e.target.classList.contains("snip")) { S.sel = i; markSel(); } });
  return row;
}

/* Related files: the source's most distinctive words become a weighted query (see Engine.related).
   Shows why each file is related (the shared words), and opens it in the viewer on click. */
async function toggleRelated(row, r) {
  const existing = row.querySelector(".related");
  if (existing) { existing.remove(); return; }
  const box = el("div", "related");
  box.appendChild(el("div", "rel-head", "Finding files that talk about the same things…"));
  row.querySelector(".r-body").appendChild(box);
  let res;
  try { res = await api("/api/related", { id: r.id, limit: 6 }); } catch (e) { box.textContent = e.message; return; }
  box.textContent = "";
  const head = el("div", "rel-head");
  head.appendChild(el("b", "", "Related files"));
  head.appendChild(document.createTextNode(` · found in ${res.took_ms} ms from this file's most distinctive words`));
  box.appendChild(head);
  if (res.terms.length) {
    const tw = el("div", "rel-terms");
    for (const t of res.terms.slice(0, 10)) {
      const c = el("span", "rel-term", t.term);
      c.style.setProperty("--w", t.weight);
      c.title = `weight ${Math.round(t.weight * 100)}% · in ${t.df} documents`;
      tw.appendChild(c);
    }
    box.appendChild(tw);
  }
  if (!res.results.length) { box.appendChild(el("div", "muted", res.note || "No other file shares enough of these words.")); return; }
  const best = res.results[0].score || 1;
  for (const x of res.results) {
    const it = el("button", "rel-item");
    const bar = el("span", "rel-bar"); const f = el("i"); f.style.width = Math.max(4, 100 * x.score / best) + "%"; bar.appendChild(f);
    it.appendChild(bar);
    const txt = el("span", "rel-txt");
    txt.appendChild(el("b", "", x.title));
    txt.appendChild(el("span", "rel-path", x.path + (x.sub ? " · #" + x.sub : "")));
    txt.appendChild(el("span", "rel-why", "shares: " + x.shared.join(", ")));
    it.appendChild(txt);
    it.appendChild(el("span", "rel-pct", Math.round(x.similarity * 100) + "%"));
    it.title = `${x.shared_count} of this file's ${res.terms.length} key words · overlap ${Math.round(x.similarity * 100)}% of the file with itself`;
    it.onclick = () => openDoc(x.id);
    box.appendChild(it);
  }
}

function toggleReceipt(row, r) {
  const existing = row.querySelector(".receipt");
  if (existing) { existing.remove(); return; }
  const rc = r.receipt;
  const box = el("div", "receipt");
  if (!rc || !rc.terms) {
    box.textContent = "Filter-only search: results are listed, not scored.";
    row.querySelector(".r-body").appendChild(box);
    return;
  }
  box.appendChild(el("div", "", `Score ${rc.total.toFixed(2)} = sum of word scores × coverage + bonuses. ` +
    (rc.ranker === "tfidf" ? "TF-IDF weighting." : "BM25 weighting: rare words count more, repeats count less and less, long files don't win just by being long.")));
  const stack = el("div", "stack");
  const parts = [];
  rc.terms.forEach((t, i) => { if (t.matched) parts.push([t.term, t.score * rc.coverage, TERM_COLORS[i % TERM_COLORS.length]]); });
  rc.bonuses.forEach((b) => parts.push([b.label, b.value, "var(--muted)"]));
  for (const [label, v, color] of parts) {
    const s = el("span");
    s.style.width = (100 * v / rc.total) + "%";
    s.style.background = color;
    s.title = `${label}: ${v.toFixed(2)}`;
    stack.appendChild(s);
  }
  box.appendChild(stack);
  const tbl = el("table", "rc-table");
  const add = (cells, cls) => {
    const tr = el("tr", cls || "");
    cells.forEach(([txt, c, color]) => {
      const td = el("td", c || "");
      if (color) { const sw = el("span", "swatch"); sw.style.background = color; td.appendChild(sw); }
      td.appendChild(document.createTextNode(txt));
      tr.appendChild(td);
    });
    tbl.appendChild(tr);
  };
  rc.terms.forEach((t, i) => {
    const color = TERM_COLORS[i % TERM_COLORS.length];
    if (!t.matched) { add([[`“${t.term}”`, "", color], ["not in this file", ""], ["0.00", "num"]]); return; }
    const where = [];
    if (t.tf_body) where.push(`${t.tf_body}× in text`);
    if (t.tf_title) where.push(`${t.tf_title}× in name/title (each adds 2 extra mentions)`);
    let via = t.via && t.via !== t.term ? ` via ${t.via}` : "";
    if (t.exact === false) via += ` (only as “${(t.found_as || []).join("”, “") || "another form"}”${t.variant_coverage < 1 ? ", counts as ¼ word for coverage" : ""})`;
    add([[`“${t.term}”${via}`, "", color],
      [`${where.join(" + ")} · rarity ${t.idf.toFixed(2)} (in ${t.df} of ${S.status ? S.status.docs : "?"} docs) · length ×${t.length_factor.toFixed(2)} of average`, ""],
      [t.score.toFixed(2), "num"]]);
  });
  if (rc.of > 1) add([["Coverage", ""], [`has ${rc.matched} of your ${rc.of} words (a different form counts as a quarter) → ×${rc.coverage.toFixed(2)}`, ""], [rc.base.toFixed(2), "num"]]);
  rc.bonuses.forEach((b) => add([["Bonus", ""], [b.label, ""], ["+" + b.value.toFixed(2), "num"]]));
  add([["Total", ""], ["", ""], [rc.total.toFixed(2), "num"]], "total");
  box.appendChild(tbl);
  row.querySelector(".r-body").appendChild(box);
}

function markSel() {
  document.querySelectorAll(".result").forEach((n) => n.classList.toggle("sel", Number(n.dataset.index) === S.sel));
  const cur = document.querySelector(`.result[data-index="${S.sel}"]`);
  if (cur) cur.scrollIntoView({ block: "nearest" });
}

/* ---------- viewer ---------- */
async function openViewer(i) {
  const r = S.results[i];
  if (!r) return;
  S.sel = i; markSel();
  return openDoc(r.id);
}
async function openDoc(id) {
  let doc;
  try { doc = await api("/api/doc", { id, q: S.q }); } catch (e) { toast(e.message); return; }
  $("#vTitle").textContent = doc.title || doc.name;
  $("#vPath").textContent = doc.path + (doc.sub ? `  ·  email #${doc.sub}` : "");
  const metaBits = [`${(doc.lines || 0).toLocaleString()} lines`, fmtSize(doc.size), "modified " + fmtDate(doc.mtime)];
  if (doc.email && doc.email.from) metaBits.unshift("from " + doc.email.from);
  if (doc.clipped) metaBits.push("very large file: showing the first part");
  $("#vMeta").textContent = metaBits.join(" · ");
  const pre = $("#vText");
  pre.textContent = "";
  // Build line by line so line numbers show; marks never span lines (tokens don't contain newlines).
  const text = doc.text;
  const hl = doc.highlights;
  let h = 0, pos = 0;
  const lines = text.split("\n");
  const frag = document.createDocumentFragment();
  for (const line of lines) {
    const span = el("span", "line");
    const start = pos, end = pos + line.length;
    const local = [];
    while (h < hl.length && hl[h][0] < end) {
      if (hl[h][0] >= start) local.push([hl[h][0] - start, hl[h][1] - start]);
      h++;
    }
    span.appendChild(highlighted(line, local));
    span.appendChild(document.createTextNode("\n"));
    frag.appendChild(span);
    pos = end + 1;
  }
  pre.appendChild(frag);
  S.viewer.marks = Array.from(pre.querySelectorAll("mark"));
  S.viewer.cur = -1;
  $("#vCount").textContent = S.viewer.marks.length ? `${S.viewer.marks.length} match${S.viewer.marks.length === 1 ? "" : "es"}` : "";
  const dlg = $("#viewer");
  if (!dlg.open) dlg.showModal();
  pre.scrollTop = 0;
  if (S.viewer.marks.length) stepMatch(1);
}
function stepMatch(dir) {
  const m = S.viewer.marks;
  if (!m.length) return;
  if (S.viewer.cur >= 0) m[S.viewer.cur].classList.remove("cur");
  S.viewer.cur = (S.viewer.cur + dir + m.length) % m.length;
  const cur = m[S.viewer.cur];
  cur.classList.add("cur");
  cur.scrollIntoView({ block: "center" });
  $("#vCount").textContent = `match ${S.viewer.cur + 1} of ${m.length}`;
}

/* ---------- health ---------- */
async function openHealth() {
  let h;
  try { h = await api("/api/health"); } catch (e) { toast(e.message); return; }
  S.health = h;
  $("#hRoot").textContent = h.root;
  const sum = $("#hSummary");
  sum.textContent = "";
  const stat = (k, label, v) => {
    const d = el("div", "h-stat st-" + k);
    d.appendChild(el("b", "c-" + k, v.toLocaleString()));
    d.appendChild(document.createTextNode(label));
    sum.appendChild(d);
  };
  const c = h.counts;
  stat("indexed", "indexed cleanly", c.indexed);
  stat("warning", "indexed with a note", c.warning);
  stat("empty", "empty", c.empty);
  stat("skipped", "couldn't be read", c.skipped);
  stat("ignored", "ignored on purpose", c.ignored);
  stat("indexed", "searchable documents (each email in a mailbox counts)", h.docs);
  stat("indexed", "crashes", 0);
  const rowsBox = $("#hRows");
  rowsBox.textContent = "";
  (h.notes || []).forEach((n) => rowsBox.appendChild(el("div", "banner warn", n)));
  const titles = { skipped: "Couldn't be read", warning: "Indexed, with a note", empty: "Empty", ignored: "Ignored on purpose", indexed: "Indexed cleanly" };
  let group = null, cur = null;
  for (const r of h.rows) {
    if (r.status !== group) {
      group = r.status;
      cur = el("div", "h-group");
      cur.appendChild(el("h3", "c-" + group, titles[group] || group));
      rowsBox.appendChild(cur);
    }
    const row = el("div", "h-row st-" + r.status);
    row.appendChild(el("div", "p", r.path + (r.docs > 1 ? `  (${r.docs} documents)` : "")));
    if (r.status !== "indexed") row.appendChild(el("div", "why", r.reason + (r.detail ? ` (${r.detail})` : "")));
    cur.appendChild(row);
  }
  const dlg = $("#healthDlg");
  if (!dlg.open) dlg.showModal();
}

/* ---------- folder ---------- */
function openFolderDlg() {
  const dlg = $("#folderDlg");
  $("#folderErr").hidden = true;
  $("#folderInput").value = (S.status && S.status.root) || "";
  const list = $("#recentList");
  list.textContent = "";
  const recent = (S.meta && S.meta.recent) || [];
  if (recent.length) list.appendChild(el("div", "muted", "Recent"));
  recent.forEach((p) => {
    const b = el("button", "", p);
    b.type = "button";
    b.onclick = () => switchFolder(p);
    list.appendChild(b);
  });
  if (!dlg.open) dlg.showModal();
  $("#folderInput").select();
}
async function switchFolder(path) {
  try {
    const r = await post("/api/folder", { path });
    if ($("#folderDlg").open) $("#folderDlg").close();
    S.generation = -1;
    toast(path === ":chaos" ? "Built a folder of nasty files. Indexing it now…" : (r && r.path && !path.startsWith(":") ? `Indexing ${r.path}…` : "Indexing…"));
    if (path === ":chaos") S.openHealthWhenReady = true;
    await pollStatus(false);
    try { S.meta = await api("/api/meta"); } catch (e) { /* ignore */ }
  } catch (e) {
    const err = $("#folderErr");
    err.textContent = e.message;
    err.hidden = false;
  }
}

/* ---------- theme / clipboard ---------- */
function applyTheme(t) {
  if (document.documentElement.dataset.skin === "void") { document.documentElement.dataset.theme = "dark"; return; }
  const theme = t || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  document.documentElement.dataset.theme = theme;
}
/* T or the ◐ button: void (default) -> plain light -> plain dark -> void. */
function cycleLook() {
  const root = document.documentElement;
  const cur = root.dataset.skin === "void" ? "void" : root.dataset.theme === "dark" ? "dark" : "light";
  const next = { void: "light", light: "dark", dark: "void" }[cur];
  try {
    localStorage.setItem("kosh-skin", next === "void" ? "void" : "calm");
    if (next !== "void") localStorage.setItem("kosh-theme", next);
  } catch (e) { /* private mode */ }
  root.dataset.skin = next === "void" ? "void" : "calm";
  root.dataset.theme = next === "void" ? "dark" : next;
  toast(next === "void" ? "Night sky" : "Plain look (" + next + ")");
  HUD.redraw();
}
function copyText(t, msg) {
  (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(() => toast(msg), () => toast(t));
}

/* ---------- events ---------- */
function bindEvents() {
  // Enter searches and leaves the box, so single-key shortcuts (W, H, J/K) work right away; / comes back.
  $("#searchForm").addEventListener("submit", (e) => { e.preventDefault(); clearTimeout(debounceT); runSearch(true); $("#q").blur(); });
  $("#q").addEventListener("input", scheduleSearch);
  $("#sort").addEventListener("change", () => runSearch(true));
  $("#when").addEventListener("change", () => {
    const days = Number($("#when").value);
    if (!days) { setToken("after", null); return; }
    const d = new Date(Date.now() - days * 86400000);
    setToken("after", d.toISOString().slice(0, 10));
  });
  $("#ranker").addEventListener("change", () => runSearch(true));
  $("#folderChip").onclick = openFolderDlg;
  $("#healthChip").onclick = openHealth;
  $("#helpBtn").onclick = () => $("#helpDlg").showModal();
  $("#helpClose").onclick = () => $("#helpDlg").close();
  $("#themeBtn").onclick = cycleLook;
  $("#q").addEventListener("input", () => {
    const f = $("#searchForm");
    f.classList.remove("pulse"); void f.offsetWidth; f.classList.add("pulse");
  });
  $("#folderForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const p = $("#folderInput").value.trim();
    if (p) switchFolder(p);
  });
  $("#folderCancel").onclick = () => $("#folderDlg").close();
  document.querySelectorAll("[data-folder]").forEach((b) => (b.onclick = () => switchFolder(b.dataset.folder)));
  $("#vClose").onclick = () => $("#viewer").close();
  $("#vNext").onclick = () => stepMatch(1);
  $("#vPrev").onclick = () => stepMatch(-1);
  $("#hClose").onclick = () => $("#healthDlg").close();
  // Drag a folder from Finder onto the path box: browsers give us the name only,
  // but text drops (from Terminal or the Finder path bar) carry the full path.
  // Drop a folder anywhere on the page. Browsers hand over only the folder's name for a Finder
  // drag, so the server looks for that name in the usual places (resolve_folder in server.py).
  const zone = el("div", "drop-zone"); zone.id = "dropZone"; zone.setAttribute("aria-hidden", "true");
  zone.appendChild(el("b", "", "Drop a folder to search it"));
  zone.appendChild(el("span", "", "It is read on this computer. Nothing is uploaded."));
  document.body.appendChild(zone);
  const dragging = (e) => [...(e.dataTransfer && e.dataTransfer.types || [])].some((t) => t === "Files" || t === "text/plain" || t === "text/uri-list");
  window.addEventListener("dragover", (e) => { if (!dragging(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = "copy"; document.body.classList.add("dropping"); });
  window.addEventListener("dragleave", (e) => { if (!e.relatedTarget) document.body.classList.remove("dropping"); });
  window.addEventListener("drop", (e) => {
    if (!dragging(e)) return;
    e.preventDefault(); document.body.classList.remove("dropping");
    let path = (e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain") || "").split("\n")[0].trim();
    if (path.startsWith("file://")) path = decodeURIComponent(path.slice(7));
    if (!path) {
      const item = [...e.dataTransfer.items].find((i) => i.kind === "file");
      const entry = item && item.webkitGetAsEntry ? item.webkitGetAsEntry() : null;
      if (entry && entry.isDirectory) path = entry.name;
      else if (entry) { toast("Drop a folder, not a single file."); return; }
    }
    if (path) switchFolder(path);
  });

  // After picking from a dropdown, hand the keyboard back so J/K/W/H/T work straight away.
  document.querySelectorAll("select").forEach((s) => s.addEventListener("change", () => s.blur()));
  document.addEventListener("keydown", (e) => {
    const typing = ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName);
    const anyDialog = document.querySelector("dialog[open]");
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if ($("#viewer").open) {
      if (e.key === "n") { stepMatch(1); e.preventDefault(); }
      else if (e.key === "N") { stepMatch(-1); e.preventDefault(); }
      return;
    }
    if (anyDialog) return;
    if (e.key === "Escape" && typing && document.activeElement.tagName === "SELECT") { document.activeElement.blur(); return; }
    if (e.key === "Escape" && typing && document.activeElement.id === "q") {
      $("#q").blur();   // keep the query and results; the clear button or select-all empties it
      return;
    }
    if (typing) {
      if (document.activeElement.id === "q" && (e.key === "ArrowDown" || e.key === "ArrowUp") && S.results.length) {
        S.sel = Math.max(0, Math.min(S.results.length - 1, S.sel + (e.key === "ArrowDown" ? 1 : -1)));
        markSel(); e.preventDefault();
        $("#q").blur();   // now J/K, W, Enter act on the selection
      }
      return;
    }
    const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;   // Caps Lock must not kill shortcuts
    if (k === "Enter" && ["BUTTON", "A", "SUMMARY"].includes(document.activeElement.tagName)) return;   // let the focused control act
    if (k === "/") { $("#q").focus(); $("#q").select(); e.preventDefault(); }
    else if (k === "j" || k === "ArrowDown") { if (S.results.length) { S.sel = Math.min(S.results.length - 1, S.sel + 1); markSel(); e.preventDefault(); } }
    else if (k === "k" || k === "ArrowUp") { if (S.results.length) { S.sel = Math.max(0, S.sel - 1); markSel(); e.preventDefault(); } }
    else if (k === "Enter" || k === "o") { if (S.sel >= 0) openViewer(S.sel); }
    else if (k === "r") { const row = document.querySelector(`.result[data-index="${S.sel}"]`); if (row) toggleRelated(row, S.results[S.sel]); }
    else if (k === "w") { const row = document.querySelector(`.result[data-index="${S.sel}"]`); if (row) toggleReceipt(row, S.results[S.sel]); }
    else if (k === "h") { e.preventDefault(); openHealth(); }
    else if (k === "a") { e.preventDefault(); if (typeof Bench !== "undefined") Bench.open(); }
    else if (k === "f") { e.preventDefault(); openFolderDlg(); }   // don't type the "f" into the path box
    else if (k === "?") { e.preventDefault(); $("#helpDlg").showModal(); }
    else if (k === "t") { e.preventDefault(); cycleLook(); }
    else if (k === "Escape") { $("#q").focus(); }
  });
}

/* Open the Health Report automatically after the chaos folder finishes indexing. */
setInterval(() => {
  if (S.openHealthWhenReady && S.status && S.status.state === "ready" && S.status.root && S.status.root.indexOf("chaos") !== -1) {
    S.openHealthWhenReady = false;
    openHealth();
  }
}, 500);

/* ---------- HUD: live telemetry. Every number below comes from the engine's API
   (/api/status, /api/stats, /api/health, /api/search, /api/receipts). Search time is the
   engine's own measurement (took_ms); server errors are counted in this browser. ---------- */
const HUD = (() => {
  const on = () => document.documentElement.dataset.skin === "void";
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const nf = (n) => Number(n || 0).toLocaleString();
  const D = { stats: null, health: null, receipts: null, lat: [], queries: 0, last: null };
  const STATUS = [["indexed", "indexed", "var(--fg)"], ["warning", "with a note", "var(--hatch)"], ["empty", "empty", "transparent"],
                  ["skipped", "unreadable", "var(--accent)"], ["ignored", "ignored", "var(--dim)"]];

  function count(node, value, digits) {
    if (!node) return;
    const to = Number(value) || 0;
    const from = Number(node.dataset.v || 0);
    node.dataset.v = to;
    const fmt = (v) => digits ? v.toFixed(digits) : Math.round(v).toLocaleString();
    if (calm.matches || !on() || from === to) { node.textContent = fmt(to); return; }
    const t0 = performance.now();
    clearTimeout(node._snap);
    node._snap = setTimeout(() => { node.textContent = fmt(to); }, 600);   // never leave a half-counted number on screen
    const step = (t) => {
      const k = Math.min(1, (t - t0) / 450);
      node.textContent = fmt(from + (to - from) * (1 - Math.pow(1 - k, 3)));
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  function row(label, frac, val, red) {
    const r = el("div", "row" + (red ? " red" : ""));
    r.appendChild(el("span", "", label));
    const tr = el("span", "track"); const i = el("i"); i.style.width = Math.max(0, Math.min(100, frac * 100)) + "%"; tr.appendChild(i);
    r.appendChild(tr); r.appendChild(el("b", "", val));
    return r;
  }

  async function init() {
    try { D.receipts = await api("/api/receipts"); } catch (e) { D.receipts = null; }
    scale();
  }
  function scale() {
    const r = D.receipts;
    if (!r || !r.scale) { $("#hMachine").textContent = "run kosh bench to measure this machine"; return; }
    const big = r.scale[r.scale.length - 1];
    $("#hCommit").textContent = r.commit || "";
    $("#hP50").textContent = big.p50_ms.toFixed(1) + " ms";
    $("#hP95").textContent = big.p95_ms.toFixed(1) + " ms";
    if (r.relevance) $("#hRel").textContent = `${r.relevance.hit_at_1}/${r.relevance.queries} · MRR ${r.relevance.mrr.toFixed(3)}`;
    if (r.tests) $("#hTests").textContent = `${r.tests.count} on ${(r.tests.runs || []).length || 1} Pythons`;
    const m = r.machine || {};
    $("#hMachine").textContent = `Measured by kosh bench on ${m.cpu || "this machine"} · ${big.docs.toLocaleString()} synthetic notes`;
    ticker();
  }
  function live(st) {
    const p = $("#livePill"), t = $("#liveText");
    if (!p) return;
    const ok = st.state === "ready" && !st.missing;
    p.classList.toggle("off", !ok);
    vitals();
    t.textContent = st.state === "building" ? "INDEXING " + nf(st.progress && st.progress.files) : st.missing ? "FOLDER MISSING" : ok ? "LIVE" : st.state.toUpperCase();
  }
  async function stats() {
    try { D.stats = await api("/api/stats"); } catch (e) { return; }
    const s = D.stats;
    count($("#hDocs"), s.docs); count($("#hFiles"), s.files); count($("#hTerms"), s.terms); count($("#hAvg"), s.avg_words);
    $("#hScan").textContent = s.last_scan ? `${s.last_scan.unchanged + s.last_scan.changed + s.last_scan.added} files · ${(s.last_scan.seconds * 1000).toFixed(1)} ms` : "–";
    $("#hGen").textContent = nf(s.generation);
    $("#hRanker").textContent = s.ranker === "tfidf" ? "TF-IDF" : s.ranker === "bm25" ? "BM25 · k1 1.2 · b 0.6" : String(s.ranker).toUpperCase();
    const k = $("#hKinds"); k.textContent = "";
    const names = { note: "Notes", email: "Emails", doc: "Docs", web: "Web" };
    const max = Math.max(1, ...Object.values(s.kinds || {}));
    for (const [kind, n] of Object.entries(s.kinds || {}).sort((a, b) => b[1] - a[1])) k.appendChild(row(names[kind] || kind, n / max, nf(n), kind === "doc"));
    ticker(); vitals();
  }
  function health(h) {
    D.health = h;
    const c = h.counts, total = STATUS.reduce((a, [k]) => a + (c[k] || 0), 0) || 1;
    const bar = $("#hHealthBar"), leg = $("#hHealthLegend");
    bar.textContent = ""; leg.textContent = "";
    for (const [k, label, bg] of STATUS) {
      const seg = el("span"); seg.style.width = (100 * (c[k] || 0) / total) + "%"; seg.style.background = bg; seg.title = `${c[k] || 0} ${label}`;
      bar.appendChild(seg);
      const li = el("div"); const sw = el("i"); sw.style.background = bg; li.appendChild(sw);
      li.appendChild(document.createTextNode(label)); li.appendChild(el("b", "", nf(c[k] || 0))); leg.appendChild(li);
    }
    $("#hHealthTotal").textContent = nf(total) + " entries";
    ticker(); vitals();
  }
  function errors() {
    const n = S.serverErrors || 0;
    count($("#hCrash"), n);
    $("#hCrash").classList.toggle("red", n > 0);   // red only when something is actually wrong
  }
  function query(res) {
    if (!res || typeof res.took_ms !== "number") return;
    D.queries += 1; D.last = res;
    D.lat.push(res.took_ms); if (D.lat.length > 40) D.lat.shift();
    $("#hLatNow").textContent = res.took_ms + " ms";
    $("#hQn").textContent = nf(D.queries);
    const sorted = [...D.lat].sort((a, b) => a - b);
    $("#hQmed").textContent = `${sorted[Math.floor(sorted.length / 2)]} / ${sorted[sorted.length - 1]} ms`;
    $("#searchForm").dataset.keys = `${res.took_ms} MS · ${nf(res.searched)} DOCS · ${nf(res.total)} HITS`;
    spark();
    $("#hQhits").textContent = nf(res.total) + " hits";
    const box = $("#hTerms2"); box.textContent = "";
    const top = res.results && res.results[0];
    const terms = top && top.receipt && top.receipt.terms;
    if (terms && terms.length) {
      const maxIdf = Math.max(...terms.map((t) => t.idf || 0), 0.01);
      for (const t of terms) box.appendChild(row(t.term.slice(0, 9), (t.idf || 0) / maxIdf, t.matched ? nf(t.df) : "absent", !t.matched));
      box.appendChild(el("div", "note", "bar = rarity (idf) · number = documents containing the word"));
    } else box.appendChild(el("div", "note", res.total ? "filter-only search: listed, not scored" : "no matches"));
    const sp = $("#hSpectrum"); sp.textContent = "";
    for (let i = 0; i < 15; i++) {
      const r = res.results && res.results[i];
      const c = el("i");
      if (r && r.relevance !== null && r.relevance !== undefined) { c.style.opacity = 0.15 + 0.85 * r.relevance; if (i === 0) c.style.background = "var(--accent)"; c.title = `#${r.rank} · ${Math.round(r.relevance * 100)}%`; }
      else c.style.background = "var(--line)";
      sp.appendChild(c);
    }
    ticker();
  }
  function spark() {
    const svg = $("#hSpark");
    if (!svg || !D.lat.length) return;
    const W = svg.clientWidth || 300, H = svg.clientHeight || 64, max = Math.max(...D.lat, 1);
    const n = D.lat.length, dx = n > 1 ? W / (n - 1) : W;
    const pts = D.lat.map((v, i) => `${(i * dx).toFixed(1)},${(H - 4 - (H - 10) * v / max).toFixed(1)}`).join(" ");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const last = D.lat[n - 1];
    svg.innerHTML = `<polyline points="${pts}" fill="none" stroke="rgba(245,245,247,.75)" stroke-width="1.5" stroke-linejoin="round"/>` +
      `<circle cx="${((n - 1) * dx).toFixed(1)}" cy="${(H - 4 - (H - 10) * last / max).toFixed(1)}" r="3.5" fill="#ffb35c"/>` +
      `<text x="4" y="11" fill="#8e8e93" font-size="10" font-family="ui-monospace,monospace">max ${max} ms</text>`;
  }
  function ticker() {
    const tr = $("#tickerTrack");
    if (!tr) return;
    const s = D.stats, h = D.health, r = D.receipts, q = D.last;
    const items = [];
    if (s) items.push(["Documents", nf(s.docs)], ["Files", nf(s.files)], ["Unique terms", nf(s.terms)]);
    if (h) items.push(["Health", `${h.counts.indexed} ok · ${h.counts.warning} note · ${h.counts.empty} empty · ${h.counts.skipped} unreadable · ${h.counts.ignored} ignored`]);
    items.push(["Server errors", nf(S.serverErrors || 0)]);
    if (q) items.push(["Last search", `“${q.query}” ${q.took_ms} ms`]);
    if (r && r.scale) { const big = r.scale[r.scale.length - 1]; items.push([`${nf(big.docs)} notes`, `${big.p50_ms.toFixed(1)} ms typical`]); }
    if (r && r.relevance) items.push(["Relevance", `${r.relevance.hit_at_1}/${r.relevance.queries} right file first`]);
    if (r && r.tests) items.push(["Tests", `${r.tests.count} passing`]);
    if (r && r.chaos) items.push(["Chaos folder", `${r.chaos.entries} entries · ${r.chaos.crashes} crashes`]);
    items.push(["Network", "127.0.0.1 only"], ["Dependencies", "0 · Python standard library"]);
    tr.textContent = "";
    for (let rep = 0; rep < 2; rep++) for (const [k, v] of items) {
      const sp = el("span"); sp.appendChild(document.createTextNode(k + " ")); sp.appendChild(el("b", "", v)); tr.appendChild(sp);
    }
  }
  function mix(r) {
    const wrap = document.createDocumentFragment();
    const rc = r.receipt;
    if (rc && rc.terms && rc.total > 0) {
      const box = el("div", "r-mix hud-only");
      const bar = el("div", "bar");
      const terms = el("div", "terms");
      rc.terms.forEach((t, i) => {
        const color = TERM_COLORS[i % TERM_COLORS.length];
        if (t.matched) { const sg = el("span"); sg.style.width = (100 * t.score * rc.coverage / rc.total) + "%"; sg.style.background = color; sg.title = `${t.term}: ${(t.score * rc.coverage).toFixed(2)}`; bar.appendChild(sg); }
        const lab = el("span"); const sw = el("i"); sw.style.background = color; lab.appendChild(sw);
        lab.appendChild(el("b", "", t.term)); lab.appendChild(document.createTextNode(t.matched ? ` ×${t.tf_body}${t.tf_title ? "+" + t.tf_title + "T" : ""} · idf ${t.idf.toFixed(2)}` : " · absent"));
        terms.appendChild(lab);
      });
      const bonus = rc.bonuses.reduce((a, b) => a + b.value, 0);
      if (bonus > 0) { const sg = el("span"); sg.style.width = (100 * bonus / rc.total) + "%"; sg.style.background = "var(--hatch-red)"; sg.title = "bonuses: " + bonus.toFixed(2); bar.appendChild(sg); }
      box.appendChild(bar);
      box.appendChild(el("span", "lab", bonus > 0 ? `+${bonus.toFixed(2)} bonus · cov ×${rc.coverage.toFixed(2)}` : `cov ×${rc.coverage.toFixed(2)}`));
      box.appendChild(terms);
      wrap.appendChild(box);
    }
    if (r.lines > 1 && r.snippets && r.snippets.length) {
      const map = el("div", "r-map hud-only");
      map.title = "Where the previews sit in the file";
      for (const sn of r.snippets) { const i = el("i"); i.style.left = Math.min(99.5, 100 * (sn.line - 1) / r.lines) + "%"; map.appendChild(i); }
      map.appendChild(el("span", "", `${nf(r.lines)} LINES`));
      wrap.appendChild(map);
    }
    return wrap;
  }
  function vitals() {
    const box = $("#vitals");
    if (!box) return;
    const s = D.stats, h = D.health || S.health, st = S.status;
    box.textContent = "";
    const item = (num, label, cls, title) => {
      const it = el("span", "vt" + (cls ? " " + cls : ""));
      if (title) it.title = title;
      if (num !== null) it.appendChild(el("b", "", num));
      it.appendChild(document.createTextNode(label));
      box.appendChild(it);
    };
    const live = st && st.state === "ready" && !st.missing;
    item(null, live ? "live index" : st && st.state === "building" ? "indexing…" : "offline", live ? "live" : "", "The folder is re-checked every second; changes are searchable within a couple of seconds");
    if (s) { item(nf(s.docs), " documents"); item(nf(s.files), " files"); item(nf(s.terms), " words indexed"); }
    if (h) {
      const bad = (h.counts.skipped || 0) + (h.counts.empty || 0);
      if (bad) item(nf(bad), bad === 1 ? " file explained in Health" : " files explained in Health", "warn", "Empty or unreadable files are listed with a reason, never fatal (H)");
      else item(null, "every file readable", "", "Nothing empty or unreadable in this folder (H opens the Health report)");
    }
    item(null, "nothing leaves 127.0.0.1", "", "The app only listens on this computer and makes no outbound connections");
  }
  function redraw() { spark(); ticker(); }
  addEventListener("resize", spark);
  return { init, live, stats, health, errors, query, mix, redraw, vitals };
})();

boot();
