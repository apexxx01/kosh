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
  const res = await fetch(url, opts);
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
  } catch (e) { /* server will tell us more via status */ }
  const params = new URLSearchParams(location.search);
  S.q = params.get("q") || "";
  S.sort = params.get("sort") || "relevance";
  S.ranker = params.get("ranker") || "bm25";
  $("#q").value = S.q;
  $("#sort").value = S.sort;
  $("#ranker").value = S.ranker;
  ["demo notes", "recurion", '"machine learning"', "hostel fee", "type:email interview", "ticket 4821"].forEach((t) => {
    const c = el("button", "chip", t);
    c.onclick = () => { $("#q").value = t; runSearch(true); };
    $("#tryChips").appendChild(c);
  });
  $("#tryChips").firstChild.remove();
  bindEvents();
  await pollStatus(true);
  setInterval(pollStatus, 1500);
  $("#q").focus();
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
  const n = S.status ? S.status.docs : 0;
  $("#summary").textContent = n ? `${n.toLocaleString()} documents indexed and ready.` : "";
  S.results = []; S.sel = -1;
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
    return;
  }
  const sum = $("#summary");
  sum.textContent = "";
  sum.appendChild(el("b", "", res.total.toLocaleString()));
  sum.appendChild(document.createTextNode(` file${res.total === 1 ? "" : "s"} matched `));
  sum.appendChild(el("b", "", "“" + (res.corrected ? res.corrected.to : res.query) + "”"));
  sum.appendChild(document.createTextNode(` · searched ${res.searched.toLocaleString()} documents in ${res.took_ms} ms · ranked by ${res.ranker === "tfidf" ? "TF-IDF" : "BM25"}`));
  if (res.total > S.results.length) sum.appendChild(document.createTextNode(` · showing top ${S.results.length}`));
  const list = $("#results");
  S.results.forEach((r, i) => list.appendChild(renderResult(r, i)));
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
    const b = el("button", "facet" + (on ? " on" : ""), "📁 " + name);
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
    const b = el("button", "facet" + (active.has(k) ? " on" : ""), KIND[k][0] + " " + KIND[k][1] + "s");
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
  row.appendChild(el("div", "rank", r.rank));
  const body = el("div", "r-body");
  const head = el("div", "r-head");
  head.appendChild(el("span", "r-icon", (KIND[r.kind] || KIND.note)[0]));
  const title = el("button", "r-title", r.title || r.name);
  title.onclick = () => openViewer(i);
  head.appendChild(title);
  body.appendChild(head);
  const path = r.path + (r.sub ? `  ·  email #${r.sub} in mailbox` : "");
  body.appendChild(el("div", "r-path", path));

  for (const sn of r.snippets.slice(0, 3)) {
    const p = el("div", "snip");
    p.appendChild(el("span", "ln", "L" + sn.line));
    p.appendChild(highlighted(sn.text, sn.highlights));
    body.appendChild(p);
  }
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
    if (t.tf_title) where.push(`${t.tf_title}× in name/title (counts double)`);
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
  let doc;
  try { doc = await api("/api/doc", { id: r.id, q: S.q }); } catch (e) { toast(e.message); return; }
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
    await post("/api/folder", { path });
    $("#folderDlg").close();
    S.generation = -1;
    toast(path === ":chaos" ? "Built a folder of nasty files. Indexing it now…" : "Indexing…");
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
  const theme = t || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  document.documentElement.dataset.theme = theme;
}
function copyText(t, msg) {
  (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(() => toast(msg), () => toast(t));
}

/* ---------- events ---------- */
function bindEvents() {
  $("#searchForm").addEventListener("submit", (e) => { e.preventDefault(); clearTimeout(debounceT); runSearch(true); });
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
  $("#themeBtn").onclick = () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("kosh-theme", next);
    applyTheme(next);
  };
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
  $("#folderInput").addEventListener("drop", (e) => {
    const t = e.dataTransfer.getData("text/plain");
    if (t) { e.preventDefault(); $("#folderInput").value = t.replace(/^file:\/\//, "").trim(); }
  });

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
    if (e.key === "Escape" && typing && document.activeElement.id === "q") {
      if ($("#q").value) { $("#q").value = ""; runSearch(true); } else { $("#q").blur(); }
      return;
    }
    if (typing) {
      if (document.activeElement.id === "q" && (e.key === "ArrowDown" || e.key === "ArrowUp") && S.results.length) {
        S.sel = Math.max(0, Math.min(S.results.length - 1, S.sel + (e.key === "ArrowDown" ? 1 : -1)));
        markSel(); e.preventDefault();
      }
      return;
    }
    const k = e.key;
    if (k === "/") { $("#q").focus(); $("#q").select(); e.preventDefault(); }
    else if (k === "j" || k === "ArrowDown") { if (S.results.length) { S.sel = Math.min(S.results.length - 1, S.sel + 1); markSel(); e.preventDefault(); } }
    else if (k === "k" || k === "ArrowUp") { if (S.results.length) { S.sel = Math.max(0, S.sel - 1); markSel(); e.preventDefault(); } }
    else if (k === "Enter" || k === "o") { if (S.sel >= 0) openViewer(S.sel); }
    else if (k === "w") { const row = document.querySelector(`.result[data-index="${S.sel}"]`); if (row) toggleReceipt(row, S.results[S.sel]); }
    else if (k === "h") openHealth();
    else if (k === "f") openFolderDlg();
    else if (k === "?") $("#helpDlg").showModal();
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

boot();
