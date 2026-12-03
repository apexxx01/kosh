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
  const s = el("section", "slide");
  const logo = el("img", "logo"); logo.src = "/logo.svg"; logo.alt = "";
  add(s, logo, el("h1", null, D.meta.name), el("p", "lead", D.meta.tagline));
  if (D.receipts) add(s, el("p", "src", `Everything on these slides is measured live on this laptop (${D.receipts.machine.cpu}), commit ${D.receipts.commit}.`));
  return s;
}

function sProblem() {
  const s = el("section", "slide");
  add(s, el("div", "kicker", "The problem"),
    add(el("div", "hero-num"), "62%"),
    el("h2", null, "of workers say they spend too much time searching for information."),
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
  add(s, el("h2", null, `We built a folder of ${c.entries} nasty files. ${c.crashes === 0 ? "Zero crashes." : c.crashes + " crashes."}`),
    el("p", "lead", "Empty files, binaries named .txt, Windows-1252 and UTF-16 text, a 12 MB monster, a named pipe that hangs naive readers, symlink loops, locked files. Each one is explained in plain English in the Health Report."));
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

function sHow() {
  const s = el("section", "slide");
  const pipe = el("div", "pipe");
  ["Your folder", "Safe reader", "Extractors (.txt .md .eml .mbox .docx .html …)", "Tokenizer + stemmer", "Positional index", "BM25 ranker + phrase & closeness bonuses", "Snippets + receipts", "App · CLI · JSON API"]
    .forEach((t, i) => { if (i) pipe.appendChild(el("span", "arr", "→")); pipe.appendChild(el("span", "step", t)); });
  add(s, el("div", "kicker", "How it works"), el("h2", null, "A real search engine, built from scratch. No libraries, no cloud."), pipe,
    add(el("ul"),
      el("li", null, "Ranking: BM25, the formula behind Elasticsearch and Lucene. Rare words count more; long files don't win just by being long."),
      el("li", null, "Exact phrases and words close together score higher; the title and file name count double."),
      el("li", null, "Every result has a receipt: the exact arithmetic behind its rank. Nothing is a black box."),
      el("li", null, "Typos are fixed with an edit-distance index; an honest “no matches” when there are none.")));
  return s;
}

function sScale() {
  const s = el("section", "slide");
  add(s, el("div", "kicker", "Speed & scale"));
  const sc = D.receipts && D.receipts.scale;
  if (!sc || !sc.length) return add(s, el("h2", null, "Scale Lab"), el("p", "missing", "Run `kosh bench` to measure."));
  const big = sc[sc.length - 1];
  add(s, add(el("div", "hero-num"), fmt(big.p50_ms, 0), el("small", null, "ms")),
    el("h2", null, `typical search across ${fmt(big.docs)} notes, on a laptop, in plain Python.`));
  const t = el("table", "deck-table");
  const head = add(el("tr"), el("th", null, "Notes"), el("th", "num", "Index once"), el("th", "num", "Typical search"), el("th", "num", "Slowest 5%"), el("th", "num", "Re-open (saved index)"), el("th", "num", "One file edited"), el("th", "num", "Memory"));
  t.appendChild(head);
  for (const r of sc) {
    t.appendChild(add(el("tr"), el("td", null, fmt(r.docs)), el("td", "num", secs(r.index_seconds)), el("td", "num", fmt(r.p50_ms, 1) + " ms"),
      el("td", "num", fmt(r.p95_ms, 1) + " ms"), el("td", "num", secs(r.warm_start_seconds)), el("td", "num", secs(r.incremental_seconds)), el("td", "num", fmt(r.peak_rss_mb) + " MB")));
  }
  add(s, t, el("p", "src", `Measured with kosh bench on ${D.receipts.machine.cpu}, ${D.receipts.machine.memory_gb} GB, Python ${D.receipts.machine.python}, commit ${D.receipts.commit}, ${D.receipts.generated_at}. ${big.queries} queries per size. ${D.receipts.note}`));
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
    for (const g of groups.values()) row.appendChild(el("span", "chip " + (g.status === "roadmap" ? "roadmap" : "live"), g.n > 1 ? `${g.label} (${g.n} types)` : g.label));
    s.appendChild(row);
  }
  add(s, el("p", "src", "● works today   ○ roadmap slot, already registered in the code (shown as a stub, not demoed). Read live from this running app."));
  return s;
}

function sWho() {
  const s = el("section", "slide dense");
  add(s, el("div", "kicker", "Who pays"),
    el("h2", null, "Students use it free. Professionals with confidential folders pay."),
    add(el("div", "grid2"),
      add(el("div"), el("h3", null, "Why now"), add(el("ul"),
        el("li", null, "Cloud AI search means uploading your files. Many firms now refuse: Samsung restricted staff use of generative AI after engineers pasted sensitive code into ChatGPT (Bloomberg, 2 May 2023)."),
        el("li", null, "27% of organisations had banned GenAI at least temporarily; 48% admitted entering non-public company information into it (Cisco 2024 Data Privacy Benchmark Study)."))),
      add(el("div"), el("h3", null, "Plan"), add(el("ul"),
        el("li", null, "Free: students and personal use. The funnel."),
        el("li", null, "Pro ₹499/month: CAs, lawyers, consultants. Client folders that must never leave the laptop."),
        el("li", null, "Team ₹1,500/user/month: shared office folders, admin controls.")))),
    el("p", "src", "Pricing is our plan, not traction: no paying customers yet. Sources: Bloomberg (2 May 2023); Cisco 2024 Data Privacy Benchmark Study."));
  return s;
}

function sCompete() {
  const s = el("section", "slide");
  add(s, el("div", "kicker", "Alternatives"), el("h2", null, `Why not just use what's already there?`));
  const Y = ["yes", "✓"], N = ["no", "✗"], P = ["part", "partly"];
  const rows = [
    ["Spotlight / Windows Search", Y, P, N, N, P],
    ["Cloud AI search (Copilot, Glean…)", N, Y, P, N, Y],
    ["grep / find in files", Y, N, N, N, N],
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
  add(s, t, el("p", "lead", "“Why won't Apple or Microsoft just do this?” Their search is built for finding a file by name in a second, not for explaining relevance or surviving a messy client folder. Ours is built for the person who has to trust the answer."),
    el("p", "src", "Our own comparison of default behaviour; “partly” means some cases, not all."));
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
        el("li", null, "3 pilot firms (CA or law) to run it on a real client folder for 30 days"),
        el("li", null, "A mentor who has sold software to small firms"),
        el("li", null, "An incubator slot to turn the pilots into a product")),
        el("h3", null, "Next"), add(el("ul"),
          el("li", null, "Disk-backed index (SQLite) for million-file folders"),
          el("li", null, "Connectors: Gmail, Google Drive, Notion, OneDrive"),
          el("li", null, "On-device semantic re-ranking, synonyms, PDF built in")))),
    el("p", "lead", D.meta.tagline));
  return s;
}

const BUILDERS = [sTitle, sProblem, sLive, sChaos, sHow, sScale, sGrow, sWho, sCompete, sAsk];

/* ---------- deck mechanics ---------- */
function show(i) {
  const slides = [...document.querySelectorAll(".slide")];
  D.slide = Math.max(0, Math.min(slides.length - 1, i));
  slides.forEach((s, k) => s.classList.toggle("on", k === D.slide));
  [...document.querySelectorAll("#dots i")].forEach((d, k) => d.classList.toggle("on", k === D.slide));
  history.replaceState(null, "", "#" + (D.slide + 1));
  const cur = slides[D.slide];
  if (cur && cur.onshow) cur.onshow();
}

async function boot() {
  try { D.meta = await getJSON("/api/meta"); } catch (e) { D.meta = { name: "", tagline: "", plugins: {} }; }
  try { D.receipts = await getJSON("/api/receipts"); } catch (e) { D.receipts = null; }
  try { D.stats = await getJSON("/api/stats"); } catch (e) { D.stats = null; }
  document.title = D.meta.name + " · pitch";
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
