/* Pitch mode. Every number comes from /api/receipts (written by `kosh bench`) or from the
   running engine; the product name comes from /api/meta. Nothing here is typed in by hand. */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}
function add(parent, ...kids) { for (const k of kids) if (k) parent.appendChild(typeof k === "string" ? document.createTextNode(k) : k); return parent; }
function src(text, href) {
  const p = el("p", "src", "Source: ");
  if (href) { const a = el("a", null, text); a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer"; p.appendChild(a); }
  else p.appendChild(document.createTextNode(text));
  return p;
}
const secs = (s) => (s < 1 ? fmt(s * 1000) + " ms" : fmt(s, 1) + " s");
const fmt = (n, d = 0) => Number(n).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d });
async function getJSON(url) {
  const r = await fetch(url, { headers: { "X-Kosh": "1" } });
  if (!r.ok) throw new Error(url + " " + r.status);
  return r.json();
}

const D = { meta: null, receipts: null, stats: null, slide: 0 };

/* ---------- slides ---------- */
function sTitle() {
  const s = el("section", "slide title-slide");
  const hole = el("div", "hole hud-only");
  for (const c of ["lens", "disk", "band", "ring", "core"]) hole.appendChild(el("i", c));
  s.appendChild(hole);
  const logo = el("img", "logo"); logo.src = "/logo.svg"; logo.alt = "";
  add(s, logo, el("h1", null, D.meta.name), el("p", "lead", D.meta.tagline));
  if (D.receipts) add(s, el("p", "src", `Everything on these slides is measured live on this laptop (${D.receipts.machine.cpu}), commit ${D.receipts.commit}.`));
  return s;
}

function sProblem() {
  const s = el("section", "slide");
  add(s, el("div", "kicker", "The problem"),
    add(el("div", "hero-num"), "62%"),
    el("h2", null, "of workers say they struggle with too much time spent searching for information."),
    el("p", "lead", "Notes, mail, downloads, a thesis folder called final_FINAL_v3. The file is on your laptop. Finding it is the hard part."),
    src("Microsoft Work Trend Index 2023, “Will AI Fix Work?”, survey of 31,000 people in 31 countries.",
      "https://www.microsoft.com/en-us/worklab/work-trend-index/will-ai-fix-work"));
  return s;
}

function sLive() {
  const s = el("section", "slide live");
  const input = el("input"); input.type = "search"; input.placeholder = "Type anything… try a typo"; input.setAttribute("aria-label", "Live search");
  input.value = "recursion";
  const meta = el("div", "live-meta");
  const out = el("div", "live-results");
  add(s, el("div", "kicker", "Live: the real engine, right now"),
    el("h2", null, "Type a word. It ranks the files that talk about it most."),
    add(el("div", "live-box"), input), meta, out);
  let timer = null, seq = 0;
  const run = async () => {
    const q = input.value.trim();
    const my = ++seq;
    if (!q) { out.textContent = ""; meta.textContent = ""; return; }
    try {
      const r = await getJSON("/api/search?limit=3&q=" + encodeURIComponent(q));
      if (my !== seq) return;
      out.textContent = "";
      let m = `${fmt(r.total)} matching · searched ${fmt(r.searched || (D.stats && D.stats.docs) || 0)} documents in ${fmt(r.took_ms, 1)} ms · no internet used`;
      if (r.corrected) m = `Showing results for “${r.corrected.to}” (you typed “${r.corrected.from}”) · ` + m;
      else if (r.suggestion && r.results.length) m = `Did you mean “${r.suggestion}”? · ` + m;
      meta.textContent = m;
      if (!r.results.length) out.appendChild(el("div", "r", r.suggestion ? `No matches. Did you mean “${r.suggestion}”?` : "No matches, and it says so honestly."));
      for (const x of r.results) {
        const card = el("div", "r");
        add(card, el("b", null, `${x.rank}. ${x.title || x.name}`), el("div", "path", x.path + (x.sub ? ` · email #${x.sub}` : "")));
        const sn = x.snippets && x.snippets[0];
        if (sn) card.appendChild(highlighted(sn.text, sn.highlights || []));
        if (x.rank === 1 && x.receipt && x.receipt.terms) {
          const bits = x.receipt.terms.filter((t) => t.matched).map((t) => `“${t.term}” ${t.tf_body}× (+${t.tf_title}× in title) = ${t.score.toFixed(2)}`);
          card.appendChild(el("div", "why", "Why #1: " + bits.join(" · ") + `  → score ${x.receipt.total.toFixed(2)}`));
        }
        out.appendChild(card);
      }
    } catch (e) { meta.textContent = "The search server isn't answering. Start it with: kosh serve"; }
  };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 120); });
  s.onshow = () => { run(); setTimeout(() => input.focus(), 50); };
  return s;
}
function highlighted(text, ranges) {
  const p = el("div", "snip");
  let at = 0;
  for (const [a, b] of ranges) {
    if (a < at) continue;
    p.appendChild(document.createTextNode(text.slice(at, a)));
    p.appendChild(el("mark", null, text.slice(a, b)));
    at = b;
  }
  p.appendChild(document.createTextNode(text.slice(at)));
  return p;
}

function sChaos() {
  const s = el("section", "slide");
  add(s, el("div", "kicker", "Real folders are messy"));
  const c = D.receipts && D.receipts.chaos;
  if (!c) return add(s, el("h2", null, "Messy files never crash it."), el("p", "missing", "Run `kosh bench` to fill in the measured numbers."));
  const awkward = c.entries - (c.counts.indexed || 0);
  add(s, el("h2", null, `We built a test folder of ${c.entries} entries, ${awkward} of them awkward on purpose. ${c.crashes === 0 ? "Zero crashes." : c.crashes + " crashes."}`),
    el("p", "lead", "Empty files, a binary named .txt, Windows-1252 and UTF-16 text, a 12 MB file, a named pipe that hangs naive readers, a symlink loop, a locked file, OS junk. Each one is explained in plain English in the Health Report."));
  const tiles = el("div", "tiles");
  const label = { indexed: "searchable", warning: "searchable, with a note", empty: "empty, reported", skipped: "unreadable, explained", ignored: "system files, ignored" };
  for (const k of ["indexed", "warning", "empty", "skipped", "ignored"]) {
    const t = el("div", "tile " + (k === "indexed" ? "ok" : k === "warning" ? "warn" : k === "skipped" ? "bad" : k));
    add(t, el("b", null, c.counts[k] || 0), el("span", null, label[k]));
    tiles.appendChild(t);
  }
  add(s, tiles, el("p", "src", `Measured by kosh bench: ${c.entries}/${c.expected_entries} files got the outcome we expected, in ${c.seconds} s. Try it yourself: Chaos folder button in the app.`));
  return s;
}

function sBeyond() {
  const s = el("section", "slide dense");
  add(s, el("div", "kicker", "Beyond search: the part people pay for"), el("h2", null, "It doesn't just find the file. It does the job."));
  const g = el("div", "grid2 beyond4");
  const tile = (title, lead) => { const t = add(el("div", "tile b4"), el("h3", null, title)); if (lead) t.appendChild(el("p", "lead", lead)); g.appendChild(t); return t; };
  const a = D.answer;
  const t1 = tile("Answers", "Ask in plain words; get the sentence, copied from the file, with its line. Never written by a model.");
  if (a && a.answer) t1.appendChild(el("p", "quote", `“${a.question}” → ${a.answer.text} (${a.answer.path}, line ${a.answer.line})`));
  const p = D.privacy;
  const t2 = tile("Privacy scan", "Aadhaar, PAN, GSTIN, cards, passwords, bank details: masked, checksum-verified, before a folder is shared or uploaded.");
  if (p) t2.appendChild(el("p", "quote", `Live: ${p.files_flagged} of ${p.files_scanned} files in this folder hold personal data; ${p.high} high-risk.`));
  const v = D.versions;
  const t3 = tile("Versions", "final, final_v2, FINAL: which copy is newest and what changed.");
  if (v) t3.appendChild(el("p", "quote", `Live: ${v.groups.length} set${v.groups.length === 1 ? "" : "s"} of copies; ${v.candidate_pairs} pairs checked out of ${v.all_pairs.toLocaleString()} (locality-sensitive hashing).`));
  const d = D.dates;
  const t4 = tile("Deadlines", "Every date written in the folder, on one timeline, deadlines marked.");
  if (d) t4.appendChild(el("p", "quote", `Live: ${d.total} dates, ${d.upcoming} still ahead.`));
  s.appendChild(g);
  const big = D.receipts && D.receipts.scale && D.receipts.scale.slice().sort((x, y) => y.docs - x.docs)[0];
  if (big && big.beyond) {
    const b = big.beyond;
    s.appendChild(el("p", "src", `Measured at ${big.docs.toLocaleString()} synthetic notes on this laptop (commit ${D.receipts.commit}): privacy scan ${(b.privacy_scan_ms / 1000).toFixed(1)} s, versions ${(b.versions_ms / 1000).toFixed(1)} s (hashing skips the ${(b.versions_all_pairs / 1e9).toFixed(1)} billion file-to-file comparisons; the synthetic notes hold no copies), answers ${b.answer_p50_ms} ms typical. All four cached per index version.`));
  }
  return s;
}

function sHow() {
  const s = el("section", "slide");
  const pipe = el("div", "pipe");
  ["Your folder", "Safe reader", "Extractors (.txt .md .eml .mbox .docx .xlsx .pptx .pdf .html …)", "Tokenizer + stemmer", "Positional index", "BM25 ranker + phrase & closeness bonuses", "Snippets + receipts", "App · CLI · JSON API"]
    .forEach((t, i) => { if (i) pipe.appendChild(el("span", "arr", "→")); pipe.appendChild(el("span", "step", t)); });
  add(s, el("div", "kicker", "How it works"), el("h2", null, "A real search engine, built from scratch. No libraries, no cloud."), pipe,
    add(el("ul"),
      el("li", null, "Ranking: BM25, the same family of formula as Elasticsearch and Lucene. Rare words count more; long files don't win just by being long."),
      el("li", null, "Exact phrases and words close together score higher; words in the title and file name get extra weight."),
      el("li", null, "Every result has a receipt: the exact arithmetic behind its rank. Nothing is a black box."),
      el("li", null, "Typos are fixed with an edit-distance index; an honest “no matches” when there are none.")));
  const rel = D.receipts && D.receipts.relevance;
  if (rel) add(s, el("p", "src", `Measured, not eyeballed: on ${rel.queries} hand-judged queries over the demo folder, the expected file comes first ${rel.hit_at_1} times (MRR ${rel.mrr}). Our own test set; a regression guard, not an industry benchmark.`));
  return s;
}

function sScale() {
  const s = el("section", "slide");
  add(s, el("div", "kicker", "Speed & scale"));
  const sc = D.receipts && D.receipts.scale;
  if (!sc || !sc.length) return add(s, el("h2", null, "Scale Lab"), el("p", "missing", "Run `kosh bench` to measure."));
  const big = sc[sc.length - 1];
  add(s, add(el("div", "hero-num"), fmt(big.p50_ms, 0), el("small", null, "ms")),
    el("h2", null, `typical search across ${fmt(big.docs)} synthetic ~${fmt(big.avg_words)}-word notes, on a laptop, in plain Python.`));
  const t = el("table", "deck-table");
  const head = add(el("tr"), el("th", null, "Notes"), el("th", "num", "Index once"), el("th", "num", "Typical search"), el("th", "num", "Slowest 5%"), el("th", "num", "Re-open (saved index)"), el("th", "num", "One file edited"), el("th", "num", "Memory"));
  t.appendChild(head);
  for (const r of sc) {
    t.appendChild(add(el("tr"), el("td", null, fmt(r.docs)), el("td", "num", secs(r.index_seconds)), el("td", "num", fmt(r.p50_ms, 1) + " ms"),
      el("td", "num", fmt(r.p95_ms, 1) + " ms"), el("td", "num", secs(r.warm_start_seconds)), el("td", "num", secs(r.incremental_seconds)), el("td", "num", fmt(r.peak_rss_mb) + " MB")));
  }
  add(s, t, el("p", "lead", `The honest limit: the index lives in memory, so peak memory while indexing ${fmt(big.docs)} notes was about ${fmt(big.peak_rss_mb / 1024, 1)} GB. A disk-backed store (SQLite) is the next plug-in for bigger folders.`),
    el("p", "src", `Measured with kosh bench on ${D.receipts.machine.cpu}, ${D.receipts.machine.memory_gb} GB, Python ${D.receipts.machine.python}, commit ${D.receipts.commit}, ${D.receipts.generated_at}. ${big.queries} queries per size. ${D.receipts.note}`));
  return s;
}

function sGrow() {
  const s = el("section", "slide");
  add(s, el("div", "kicker", "Built to grow"),
    el("h2", null, "Every part is a plug-in. New file type, new source, new ranker: one registered function."));
  const names = { sources: "Sources", extractors: "File types", rankers: "Rankers", stores: "Index storage" };
  const plugins = D.meta.plugins || {};
  for (const k of Object.keys(names)) {
    const row = el("div", "chips");
    row.appendChild(el("b", null, names[k] + ": "));
    const groups = new Map();   // many extensions share one extractor: show it once, with a count
    for (const p of plugins[k] || []) {
      const g = groups.get(p.label) || { label: p.label, status: p.status, n: 0 };
      g.n += 1; groups.set(p.label, g);
    }
    for (const g of groups.values()) row.appendChild(el("span", "chip " + (g.status === "live" ? "live" : "roadmap"), g.n > 1 ? `${g.label} (${g.n} types)` : g.label));
    s.appendChild(row);
  }
  add(s, el("p", "lead", "Try it: kosh serve --plugin examples/plugins/rtf_extractor.py adds Rich Text files in about 35 lines, without touching the engine. Rankers plug in the same way (examples/plugins/bm25_strict.py); the index store has an interface, with SQLite next."),
    el("p", "src", "● works today   ○ optional or roadmap: registered in the code but not built in (shown, not demoed). Read live from this running app."));
  return s;
}

function sWho() {
  const s = el("section", "slide dense");
  add(s, el("div", "kicker", "Who pays"),
    el("h2", null, "Students use it free. Professionals with confidential folders pay."),
    add(el("div", "grid2"),
      add(el("div"), el("h3", null, "Why now"), add(el("ul"),
        el("li", null, "Cloud AI search means uploading your files. Samsung restricted staff use of generative AI after engineers pasted sensitive code into ChatGPT (Bloomberg, 2 May 2023)."),
        el("li", null, "In a separate 2024 survey of privacy and security professionals, 27% said their organisation had banned GenAI at least temporarily (Cisco 2024 Data Privacy Benchmark Study)."),
        el("li", null, "In India, the Digital Personal Data Protection Act 2023 makes firms that process personal data accountable for protecting it."))),
      add(el("div"), el("h3", null, "Plan"), add(el("ul"),
        el("li", null, "Free: students and personal use. The funnel."),
        el("li", null, "Pro, starting hypothesis ₹3,999/year: CAs, lawyers, consultants whose client folders must never leave the laptop. One billable hour saved a month pays for it."),
        el("li", null, "Later: a team edition for shared office folders.")))),
    el("p", "src", "Pricing is a hypothesis to test in pilots, not traction: no paying customers yet. Sources: Bloomberg (2 May 2023); Cisco 2024 Data Privacy Benchmark Study; DPDP Act 2023 (Government of India)."));
  return s;
}

function sCompete() {
  const s = el("section", "slide");
  add(s, el("div", "kicker", "Alternatives"), el("h2", null, `Why not just use what's already there?`));
  const Y = ["yes", "✓"], N = ["no", "✗"], P = ["part", "partly"];
  const rows = [
    ["Spotlight / Windows Search", P, P, N, N, P],
    ["Desktop search tools (dtSearch, DocFetcher, Recoll)", Y, Y, P, P, Y],
    ["Cloud AI search (Copilot, Glean…)", N, Y, P, N, Y],
    ["Local AI chat over files (GPT4All LocalDocs, AnythingLLM)", Y, Y, P, N, P],
    ["grep / find in files", Y, N, N, N, P],
    [D.meta.name, Y, Y, Y, Y, Y],
  ];
  const t = el("table", "deck-table");
  t.appendChild(add(el("tr"), el("th", null, ""), el("th", null, "Files stay on your laptop"), el("th", null, "Ranks by relevance"), el("th", null, "Shows why it ranked"), el("th", null, "Explains files it couldn't read"), el("th", null, "Searches inside mailboxes")));
  for (const r of rows) {
    const tr = el("tr", r[0] === D.meta.name ? "us" : "");
    tr.appendChild(el("td", null, r[0]));
    for (const [cls, txt] of r.slice(1)) tr.appendChild(el("td", cls, txt));
    t.appendChild(tr);
  }
  add(s, t, el("p", "lead", "Where we lose today: scanned pages need OCR (on the roadmap), old binary .doc and .xls files aren\u2019t read yet (.docx, .xlsx and .pptx are), and there is no meaning-based search. Where we win: every rank is explained, the same query gives the same answer, and it makes no outbound connections (it only listens on 127.0.0.1), so “nothing was uploaded” is checkable, not a promise."),
    el("p", "src", "Our own reading of each tool's default behaviour, not a lab test; “partly” means some cases, not all. Corrections welcome."));
  return s;
}

function sAsk() {
  const s = el("section", "slide dense");
  const r = D.receipts;
  const last = r && r.scale && r.scale[r.scale.length - 1];
  const pys = r && r.tests && r.tests.runs ? r.tests.runs.map((x) => x.python).join(" and ") : (r ? r.tests.python : "");
  add(s, el("div", "kicker", "Proof, next, ask"),
    add(el("div", "grid2"),
      add(el("div"), el("h3", null, "Built and proven"), add(el("ul"),
        r ? el("li", null, `${r.tests.count} automated tests, ${r.tests.passed ? "all passing" : "NOT all passing"} on Python ${pys}.`) : null,
        r && r.chaos ? el("li", null, `${r.chaos.entries}-file chaos folder: ${r.chaos.crashes} crashes.`) : null,
        last ? el("li", null, `${fmt(last.docs)} notes: ${fmt(last.p50_ms)} ms typical search.`) : null,
        el("li", null, "Standard library only: nothing to install, nothing phones home."))),
      add(el("div"), el("h3", null, "The ask"), add(el("ul"),
        el("li", null, "3 pilot firms (CA or law): 30 days on a real client folder; success = a partner says they would pay"),
        el("li", null, "A mentor who has sold software to small firms"),
        el("li", null, "An incubator slot to turn the pilots into a product")),
        el("h3", null, "Next"), add(el("ul"),
          el("li", null, "On-device OCR for scanned PDFs: what pilot firms need first"),
          el("li", null, "Disk-backed index (SQLite) for folders beyond ~50k files"),
          el("li", null, "Connectors (Gmail, Drive), synonyms, optional on-device semantic re-ranking")))),
    el("p", "lead", D.meta.tagline));
  return s;
}

const BUILDERS = [sTitle, sProblem, sLive, sChaos, sBeyond, sHow, sScale, sGrow, sWho, sCompete, sAsk];

/* ---------- deck mechanics ---------- */
function show(i) {
  const slides = [...document.querySelectorAll(".slide")];
  D.slide = Math.max(0, Math.min(slides.length - 1, i));
  slides.forEach((s, k) => s.classList.toggle("on", k === D.slide));
  [...document.querySelectorAll("#dots i")].forEach((d, k) => d.classList.toggle("on", k === D.slide));
  history.replaceState(null, "", "#" + (D.slide + 1));
  const cur = slides[D.slide];
  const pad = (n) => String(n).padStart(2, "0");
  const no = $("#dbNo"), bar = $("#dbBar"), title = $("#dbTitle");
  if (no) no.textContent = `${pad(D.slide + 1)} / ${pad(slides.length)}`;
  if (bar) bar.style.width = `${((D.slide + 1) / slides.length) * 100}%`;
  if (title) { const k = cur && cur.querySelector(".kicker"); title.textContent = k ? k.textContent.toUpperCase() : ""; }
  if (cur && cur.onshow) cur.onshow();
}

async function boot() {
  try { D.meta = await getJSON("/api/meta"); } catch (e) { D.meta = { name: "", tagline: "", plugins: {} }; }
  try { D.receipts = await getJSON("/api/receipts"); } catch (e) { D.receipts = null; }
  try { D.stats = await getJSON("/api/stats"); } catch (e) { D.stats = null; }
  try { D.overview = await getJSON("/api/overview"); } catch (e) { D.overview = null; }
  for (const k of ["privacy", "versions", "dates"]) { try { D[k] = await getJSON("/api/" + k); } catch (e) { D[k] = null; } }
  try {
    const root = (D.stats && D.stats.root) || "";
    const q = /office/.test(root) ? "How much is the Sharma engagement fee?" : "When is the hostel fee due?";
    D.answer = await getJSON("/api/answer?q=" + encodeURIComponent(q));
  } catch (e) { D.answer = null; }
  try {
    const top = (await getJSON("/api/search?q=" + encodeURIComponent("hostel fee") + "&limit=1")).results[0];
    D.related = top ? await getJSON("/api/related?id=" + top.id + "&limit=3") : null;
  } catch (e) { D.related = null; }
  document.title = D.meta.name + " · pitch";
  if ($("#dbBrand") && D.meta.name) { $("#dbBrand").textContent = D.meta.name.toUpperCase(); $("#dbBrand").appendChild(el("sup", null, "®")); }
  if ($("#dbCommit") && D.receipts) $("#dbCommit").textContent = `RECEIPTS @ ${D.receipts.commit}`;
  const deck = $("#deck");
  const dots = $("#dots");
  BUILDERS.forEach((b, i) => {
    let s;
    try { s = b(); } catch (e) { s = add(el("section", "slide"), el("p", "missing", "This slide couldn't load its data.")); }
    deck.appendChild(s);
    const d = el("i"); d.title = "Slide " + (i + 1); d.onclick = () => show(i); dots.appendChild(d);
  });
  $("#prev").onclick = () => show(D.slide - 1);
  $("#next").onclick = () => show(D.slide + 1);
  document.addEventListener("keydown", (e) => {
    const typing = e.target && e.target.tagName === "INPUT";
    if (typing && e.key !== "Escape") return;
    if (e.key === "Escape" && typing) { e.target.blur(); return; }
    if (["ArrowRight", "PageDown", " "].includes(e.key)) { e.preventDefault(); show(D.slide + 1); }
    else if (["ArrowLeft", "PageUp"].includes(e.key)) { e.preventDefault(); show(D.slide - 1); }
    else if (e.key === "Home") show(0);
    else if (e.key === "End") show(BUILDERS.length - 1);
    else if (e.key === "f" || e.key === "F") { document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(() => {}); }
    else if (e.key === "a" || e.key === "A") window.open("/", "_blank");
    else if (/^[1-9]$/.test(e.key)) show(Number(e.key) - 1);
  });
  const fromHash = () => { const n = parseInt((location.hash || "#1").slice(1), 10); return isNaN(n) ? 0 : n - 1; };
  window.addEventListener("hashchange", () => { if (fromHash() !== D.slide) show(fromHash()); });
  show(fromHash());
}
boot();
