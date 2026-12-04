/* First-run walkthrough: six short slides that introduce the page before it is used.
   Every example on the slides is fetched live from the open folder (a real search, its real
   score receipt, real related files, real health counts), so nothing here is a mock-up.
   Shown once per browser; the Tour button or the help window brings it back. */
"use strict";

const Tour = (() => {
  const KEY = "kosh-tour";
  let i = 0, slides = [], data = null;

  const nf = (n) => Number(n || 0).toLocaleString();

  async function gather() {
    const d = { stats: null, health: null, top: null, related: null, q: "" };
    try { d.stats = await api("/api/stats"); } catch (e) { /* folder may still be indexing */ }
    try { d.health = await api("/api/health"); } catch (e) { /* ignore */ }
    const candidates = ["hostel fee", "recursion", "notes", "email"];
    for (const q of candidates) {
      try {
        const r = await api("/api/search", { q, limit: 1 });
        if (r.results && r.results.length && r.results[0].receipt) { d.top = r.results[0]; d.q = q; d.searched = r.searched; break; }
      } catch (e) { /* try the next one */ }
    }
    if (d.top) { try { d.related = await api("/api/related", { id: d.top.id, limit: 3 }); } catch (e) { /* ignore */ } }
    return d;
  }

  function visualWelcome() {
    const v = el("div", "tv tv-hole");
    v.appendChild(el("div", "mini-hole"));
    if (data.stats) {
      const row = el("div", "tv-stats");
      for (const [n, l] of [[data.stats.docs, "documents"], [data.stats.files, "files"], [data.stats.terms, "words indexed"]]) {
        const c = el("div", ""); c.appendChild(el("b", "", nf(n))); c.appendChild(el("span", "", l)); row.appendChild(c);
      }
      v.appendChild(row);
      v.appendChild(el("div", "tv-cap", "Your folder, right now. Nothing was uploaded to get these numbers."));
    }
    return v;
  }
  function visualSearch() {
    const v = el("div", "tv");
    const box = el("div", "tv-search"); box.appendChild(el("span", "tv-caret", data.q || "recursion")); v.appendChild(box);
    const g = el("div", "tv-syntax");
    for (const [code, what] of [['"exact phrase"', "words in order"], ["-word", "leave out"], ["a OR b", "either"],
                                 ["recur*", "starts with"], ["type:email", "only emails"], ["after:2026-11-01", "by date"]]) {
      const c = el("div", ""); c.appendChild(el("code", "", code)); c.appendChild(el("span", "", what)); g.appendChild(c);
    }
    v.appendChild(g);
    v.appendChild(el("div", "tv-cap", "Typos are fixed for you, and it tells you, with one click to search what you typed."));
    return v;
  }
  function visualReceipt() {
    const v = el("div", "tv");
    const t = data.top;
    if (!t) { v.appendChild(el("div", "tv-cap", "Search anything, then press W on a result.")); return v; }
    v.appendChild(el("div", "tv-label", `Live example · top result for “${data.q}”`));
    v.appendChild(el("div", "tv-title", t.title));
    const rc = t.receipt;
    const tbl = el("div", "tv-rc");
    for (const term of rc.terms.filter((x) => x.matched)) {
      const r = el("div", "");
      r.appendChild(el("b", "", term.term));
      r.appendChild(el("span", "", `${term.tf_body}× in text${term.tf_title ? ` + ${term.tf_title}× in title` : ""}`));
      r.appendChild(el("span", "", `in ${term.df} of ${nf(data.searched)} docs`));
      r.appendChild(el("em", "", (term.score * rc.coverage).toFixed(2)));
      tbl.appendChild(r);
    }
    for (const b of rc.bonuses) { const r = el("div", "bonus"); r.appendChild(el("b", "", b.label)); r.appendChild(el("span", "", "")); r.appendChild(el("span", "", "")); r.appendChild(el("em", "", "+" + b.value.toFixed(2))); tbl.appendChild(r); }
    const tot = el("div", "total"); tot.appendChild(el("b", "", "score")); tot.appendChild(el("span", "", "")); tot.appendChild(el("span", "", "")); tot.appendChild(el("em", "", rc.total.toFixed(2))); tbl.appendChild(tot);
    v.appendChild(tbl);
    return v;
  }
  function visualRelated() {
    const v = el("div", "tv");
    const rel = data.related;
    if (!rel || !rel.results.length) { v.appendChild(el("div", "tv-cap", "Press R on any result.")); return v; }
    v.appendChild(el("div", "tv-label", `Live example · related to “${rel.source.title}”`));
    for (const x of rel.results.slice(0, 3)) {
      const r = el("div", "tv-rel");
      r.appendChild(el("b", "", x.title));
      r.appendChild(el("span", "", "shares: " + x.shared.slice(0, 4).join(", ")));
      v.appendChild(r);
    }
    v.appendChild(el("div", "tv-cap", `Found in ${rel.took_ms} ms. No AI, no upload: the same words, weighted by how rare they are.`));
    return v;
  }
  function visualHealth() {
    const v = el("div", "tv");
    const h = data.health;
    if (!h) return v;
    const row = el("div", "tv-stats five");
    for (const [k, l] of [["indexed", "indexed"], ["warning", "with a note"], ["empty", "empty"], ["skipped", "unreadable"], ["ignored", "ignored"]]) {
      const c = el("div", k === "skipped" && h.counts[k] ? "warn" : ""); c.appendChild(el("b", "", nf(h.counts[k]))); c.appendChild(el("span", "", l)); row.appendChild(c);
    }
    v.appendChild(row);
    v.appendChild(el("div", "tv-cap", "Try the Chaos folder (F): 33 deliberately broken files, zero crashes, each one explained."));
    return v;
  }
  function visualKeys() {
    const v = el("div", "tv tv-keys");
    for (const [k, l] of [["/", "search"], ["J K", "move"], ["↵", "open"], ["W", "why this rank"], ["R", "related files"],
                          ["H", "health report"], ["F", "change folder"], ["⌘K", "every action"]]) {
      const c = el("div", ""); c.appendChild(el("kbd", "", k)); c.appendChild(el("span", "", l)); v.appendChild(c);
    }
    return v;
  }

  function build() {
    const name = (S.meta && S.meta.name) || "";
    slides = [
      ["Welcome", `${name}: Google for your own files`, "Private, offline, and it shows its work. Every star in the sky behind the page is a real word from this folder; type, and the ones you ask about light up.", visualWelcome],
      ["Search", "Type what you remember", "A word, a phrase, a half-remembered name. Suggestions come from the folder's own words, with how many files use each. Results are ranked by how much each file talks about it.", visualSearch],
      ["Why this rank", "Every result shows its math", "Press W on a result to see exactly why it ranked there: how often each word appears, how rare it is, and the bonuses. You can check the arithmetic.", visualReceipt],
      ["Related files", "Find what you didn't search for", "Press R on a result to find files that talk about the same things: the follow-up email, the receipt, the older draft.", visualRelated],
      ["Messy folders", "Nothing breaks it", "Empty files, broken documents, disguised binaries, locked files: each one is listed in the Health report (H) with a reason in plain English.", visualHealth],
      ["Ready", "Live, private, keyboard-first", "Save a file and it's searchable within seconds. Nothing leaves this computer. Scroll down the home page for the topic map and the proof. These keys do almost everything:", visualKeys],
    ];
  }

  function render() {
    const dlg = $("#tourDlg");
    const [kicker, title, body, visual] = slides[i];
    const stage = $("#tourStage");
    stage.textContent = "";
    stage.appendChild(el("div", "t-kicker", `${String(i + 1).padStart(2, "0")} / ${String(slides.length).padStart(2, "0")} · ${kicker}`));
    stage.appendChild(el("h2", "t-title", title));
    stage.appendChild(el("p", "t-body", body));
    stage.appendChild(visual());
    stage.classList.remove("in"); void stage.offsetWidth; stage.classList.add("in");
    const dots = $("#tourDots"); dots.textContent = "";
    slides.forEach((_, k) => { const d = el("button", k === i ? "on" : ""); d.setAttribute("aria-label", "Slide " + (k + 1)); d.onclick = () => go(k); dots.appendChild(d); });
    $("#tourBack").disabled = i === 0;
    $("#tourNext").textContent = i === slides.length - 1 ? "Start searching" : "Next";
    dlg.dataset.step = i;
  }
  function go(k) { i = Math.max(0, Math.min(slides.length - 1, k)); render(); }
  function close() {
    try { localStorage.setItem(KEY, "done"); } catch (e) { /* private mode */ }
    const dlg = $("#tourDlg");
    if (dlg.open) dlg.close();
    $("#q").focus();
  }
  async function open() {
    const dlg = $("#tourDlg");
    data = await gather();
    build();
    i = 0;
    render();
    if (!dlg.open) dlg.showModal();
    $("#tourNext").focus();
  }
  function bind() {
    $("#tourNext").onclick = () => (i === slides.length - 1 ? close() : go(i + 1));
    $("#tourBack").onclick = () => go(i - 1);
    $("#tourSkip").onclick = close;
    $("#tourDlg").addEventListener("cancel", (e) => { e.preventDefault(); close(); });
    $("#tourDlg").addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight") { e.preventDefault(); i === slides.length - 1 ? close() : go(i + 1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); go(i - 1); }
    });
    const b = $("#tourBtn"); if (b) b.onclick = open;
    const h = $("#helpTour"); if (h) h.onclick = () => { $("#helpDlg").close(); open(); };
  }
  function maybeFirstRun() {
    let seen = true;
    try { seen = localStorage.getItem(KEY) === "done"; } catch (e) { /* private mode: don't nag */ }
    if (seen || new URLSearchParams(location.search).get("q")) return;
    const wait = setInterval(() => {      // the live examples need a ready index
      if (S.status && S.status.state === "ready") { clearInterval(wait); open(); }
    }, 300);
  }
  return { open, bind, maybeFirstRun };
})();
