/* The Workbench: what the app does beyond finding files.
   - Answers: ask a question in plain words; the sentence that answers it, copied from your file, with the line.
   - Privacy scan: personal data and secrets in the folder, masked, before you share or upload it.
   - Versions: files that are copies of each other (final, final_v2, FINAL), which is newest, what differs.
   - Deadlines: every date written in the folder on one timeline.
   All four come from the running engine (/api/answer, /api/privacy, /api/versions, /api/dates).
   Uses app.js globals ($, el, api, S, openDoc, toast). */
"use strict";

const Bench = (() => {
  const nf = (n) => Number(n || 0).toLocaleString();
  const dlg = $("#benchDlg"), body = $("#benchBody");
  let tab = "privacy", gen = -1;
  const C = {};
  const QUESTION = /^(what|when|where|who|whom|whose|which|why|how|is|are|was|were|does|do|did|can|should)\b|\?\s*$/i;
  const SEV = { 3: "high", 2: "medium", 1: "low" };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  async function data(kind) {
    const g = S.status ? S.status.generation : 0;
    if (g !== gen) { for (const k in C) delete C[k]; gen = g; }
    if (!C[kind]) C[kind] = await api("/api/" + kind);
    return C[kind];
  }
  function mark(text, span) {
    const p = el("span");
    if (!span) { p.textContent = text; return p; }
    p.appendChild(document.createTextNode(text.slice(0, span[0])));
    p.appendChild(el("mark", "ans-span", text.slice(span[0], span[1])));
    p.appendChild(document.createTextNode(text.slice(span[1])));
    return p;
  }
  function openBtn(id, label) { const b = el("button", "b-open", label || "Open"); b.type = "button"; b.onclick = (e) => { e.stopPropagation(); dlg.close(); openDoc(id); }; return b; }

  /* ---------------- answers ---------------- */
  function answerCard(a) {
    const card = el("article", "answer");
    card.id = "answerCard";
    const head = el("div", "ans-head");
    head.appendChild(el("span", "ans-k", "Answer from your files"));
    head.appendChild(el("span", "ans-m", `read ${a.files_read} files · ${a.took_ms} ms`));
    card.appendChild(head);
    if (!a.answer) {
      card.appendChild(el("p", "ans-none", a.reason || "No sentence in this folder answers that."));
      return card;
    }
    const t = a.answer;
    const q = el("blockquote", "ans-text"); q.appendChild(mark(t.text, t.span)); card.appendChild(q);
    const foot = el("div", "ans-foot");
    const src = el("button", "ans-src"); src.type = "button";
    src.appendChild(el("b", "", t.title)); src.appendChild(el("span", "", `${t.path} · line ${t.line}`));
    src.onclick = () => openDoc(t.id);
    foot.appendChild(src);
    const cp = el("button", "ans-copy", "Copy with source"); cp.type = "button";
    cp.onclick = async () => { try { await navigator.clipboard.writeText(`${t.text}\n(${t.path}, line ${t.line})`); cp.textContent = "Copied"; setTimeout(() => (cp.textContent = "Copy with source"), 1400); } catch (e) { toast("Couldn't copy: the browser blocked the clipboard."); } };
    foot.appendChild(cp);
    const why = el("span", "ans-why", (a.type ? `looked for a ${a.type} · ` : "") + "matched " + t.matched.join(", "));
    foot.appendChild(why);
    card.appendChild(foot);
    if (a.alternatives && a.alternatives.length) {
      const d = el("details", "ans-alt");
      d.appendChild(el("summary", "", `${a.alternatives.length} other sentence${a.alternatives.length === 1 ? "" : "s"} that could answer it`));
      for (const x of a.alternatives) {
        const r = el("button", "ans-alt-row"); r.type = "button";
        r.appendChild(mark(x.text, x.span)); r.appendChild(el("small", "", `${x.path} · line ${x.line}`));
        r.onclick = () => openDoc(x.id);
        d.appendChild(r);
      }
      card.appendChild(d);
    }
    card.appendChild(el("p", "ans-note", "Copied word for word from the file, never written by a model. Click the source to check it."));
    return card;
  }
  async function searched(res) {
    const old = $("#answerCard"); if (old) old.remove();
    const q = (res.query || "").trim();
    if (!QUESTION.test(q) || q.split(/\s+/).length < 3) return;
    let a;
    try { a = await api("/api/answer", { q }); } catch (e) { return; }
    if ((S.q || "").trim() !== q) return;   // the user has typed something else since
    const r = $("#results"); if (!r) return;
    const prev = $("#answerCard"); if (prev) prev.remove();
    const card = answerCard(a);
    const head = r.querySelector(".results-head, .summary, .res-head");
    if (head && head.nextSibling) r.insertBefore(card, head.nextSibling); else r.prepend(card);
  }

  /* ---------------- privacy ---------------- */
  function renderPrivacy(p) {
    body.textContent = "";
    const top = el("div", "b-summary");
    const big = (n, l, cls) => { const d = el("div", "b-stat " + (cls || "")); d.appendChild(el("b", "", nf(n))); d.appendChild(el("span", "", l)); return d; };
    top.appendChild(big(p.files_flagged, `of ${nf(p.files_scanned)} documents hold personal data or secrets`, p.files_flagged ? "warn" : ""));
    top.appendChild(big(p.high, "documents with high-risk items (ID numbers, cards, passwords)", p.high ? "bad" : ""));
    top.appendChild(big(p.took_ms, "ms to scan the whole folder"));
    body.appendChild(top);
    const det = el("div", "b-detectors");
    const max = Math.max(1, ...p.detectors.map((d) => d.count));
    for (const d of p.detectors) {
      const row = el("div", "b-det sev-" + SEV[d.severity] + (d.count ? "" : " zero"));
      row.title = d.why;
      row.appendChild(el("span", "b-det-l", d.label));
      const bar = el("span", "b-bar"); const f = el("i"); f.style.width = (d.count / max) * 100 + "%"; bar.appendChild(f); row.appendChild(bar);
      row.appendChild(el("span", "b-det-n", nf(d.count)));
      row.appendChild(el("span", "b-det-s", SEV[d.severity]));
      det.appendChild(row);
    }
    body.appendChild(det);
    const list = el("div", "b-list");
    if (!p.files.length) list.appendChild(el("p", "b-empty", "Nothing found. No ID numbers, cards, passwords, phone numbers or email addresses in this folder."));
    for (const f of p.files.slice(0, 60)) {
      const r = el("div", "b-file");
      const h = el("div", "b-file-h");
      const lvl = Math.max(...f.findings.map((x) => (p.detectors.find((d) => d.code === x.code) || {}).severity || 1));
      h.appendChild(el("span", "b-risk sev-" + SEV[lvl], SEV[lvl]));
      h.appendChild(el("b", "", f.title)); h.appendChild(el("span", "b-path", f.path));
      h.appendChild(openBtn(f.id));
      r.appendChild(h);
      const chips = el("div", "b-chips");
      for (const x of f.findings.slice(0, 12)) {
        const lab = (p.detectors.find((d) => d.code === x.code) || {}).label || x.code;
        const c = el("span", "b-chip c-" + x.code); c.appendChild(el("em", "", lab)); c.appendChild(el("code", "", x.masked)); c.appendChild(el("small", "", "L" + x.line));
        chips.appendChild(c);
      }
      if (f.findings.length > 12) chips.appendChild(el("span", "b-more", `+${f.findings.length - 12} more`));
      r.appendChild(chips);
      list.appendChild(r);
    }
    body.appendChild(list);
    body.appendChild(el("p", "b-note", "Values are masked on screen; the scan never copies, changes or uploads a file. Aadhaar numbers must pass the Verhoeff checksum and card numbers the Luhn checksum, so random digits are not flagged. It helps you find personal data (the first step under India's DPDP Act, 2023); it is not legal advice."));
  }

  /* ---------------- versions ---------------- */
  function renderVersions(v) {
    body.textContent = "";
    const top = el("div", "b-summary");
    const big = (n, l, cls) => { const d = el("div", "b-stat " + (cls || "")); d.appendChild(el("b", "", n)); d.appendChild(el("span", "", l)); return d; };
    const extra = v.groups.reduce((a, g) => a + g.members.length - 1, 0);
    top.appendChild(big(nf(v.groups.length), "sets of files that are versions of each other", v.groups.length ? "warn" : ""));
    top.appendChild(big(nf(extra), "older copies you could archive"));
    top.appendChild(big(nf(v.candidate_pairs), `pairs compared, out of ${nf(v.all_pairs)} possible`));
    body.appendChild(top);
    const list = el("div", "b-list");
    if (!v.groups.length) list.appendChild(el("p", "b-empty", "No near-duplicate files here. Every file says something the others don't."));
    for (const g of v.groups) {
      const card = el("div", "b-group");
      const h = el("div", "b-group-h");
      h.appendChild(el("b", "", `${g.members.length} versions`));
      h.appendChild(el("span", "b-sim", `${Math.round(g.similarity * 100)}% the same text`));
      card.appendChild(h);
      for (const m of g.members) {
        const r = el("div", "b-ver" + (m.newest ? " newest" : ""));
        r.appendChild(el("span", "b-tag", m.newest ? "Newest" : "Older"));
        const n = el("div", "b-ver-n"); n.appendChild(el("b", "", m.title)); n.appendChild(el("span", "b-path", m.path)); r.appendChild(n);
        const diff = el("span", "b-diff");
        if (m.newest) diff.textContent = "keep this one";
        else { diff.appendChild(el("i", "plus", `${m.only_here} line${m.only_here === 1 ? "" : "s"} only here`)); diff.appendChild(el("i", "minus", `${m.missing} missing vs newest`)); }
        r.appendChild(diff);
        r.appendChild(el("span", "b-date", m.date ? fmtDate(m.date) : ""));
        r.appendChild(openBtn(m.id));
        card.appendChild(r);
      }
      list.appendChild(card);
    }
    body.appendChild(list);
    body.appendChild(el("p", "b-note", `Each file becomes a set of 4-word phrases summarised by a 64-number MinHash signature; locality-sensitive hashing proposes only likely pairs (${nf(v.candidate_pairs)} here instead of ${nf(v.all_pairs)}), then exact overlap (Jaccard ≥ ${Math.round(v.threshold * 100)}%) confirms them. Work grows with the number of files, not its square. ${v.took_ms} ms.`));
  }

  /* ---------------- deadlines ---------------- */
  function renderDates(d) {
    body.textContent = "";
    const top = el("div", "b-summary");
    const big = (n, l, cls) => { const x = el("div", "b-stat " + (cls || "")); x.appendChild(el("b", "", nf(n))); x.appendChild(el("span", "", l)); return x; };
    top.appendChild(big(d.upcoming, `dates from today (${d.today}) onwards`, d.upcoming ? "warn" : ""));
    top.appendChild(big(d.deadlines, "sound like deadlines (due, by, until, exam…)"));
    top.appendChild(big(d.total, `dates found in ${d.took_ms} ms`));
    body.appendChild(top);
    // month histogram: one bar per month, today's month outlined
    if (d.months.length) {
      const W = 760, H = 54, n = d.months.length, bw = Math.min(46, (W - 20) / n - 6), mx = Math.max(...d.months.map((m) => m[1]));
      const s = svgEl("svg", { viewBox: `0 0 ${W} ${H + 22}`, class: "b-hist", role: "img", "aria-label": "Dates per month" });
      const cur = d.today.slice(0, 7);
      d.months.forEach(([ym, c], i) => {
        const x = 10 + i * ((W - 20) / n), h = Math.max(3, (c / mx) * H);
        const r = svgEl("rect", { x, y: H - h, width: bw, height: h, class: ym === cur ? "now" : ym > cur ? "future" : "past" });
        const t = svgEl("title", {}); t.textContent = `${ym}: ${c} date${c === 1 ? "" : "s"}`; r.appendChild(t);
        s.appendChild(r);
        const lab = svgEl("text", { x: x + bw / 2, y: H + 15, "text-anchor": "middle" }); lab.textContent = MONTHS[Number(ym.slice(5)) - 1] + (i === 0 || ym.endsWith("-01") ? " " + ym.slice(2, 4) : "");
        s.appendChild(lab);
      });
      body.appendChild(s);
    }
    const list = el("div", "b-list b-timeline");
    let lastMonth = "", todayDrawn = false;
    // what is coming first (soonest at the top), then everything earlier, newest first
    const up = d.items.filter((i) => i.date >= d.today).sort((a, b) => (a.date < b.date ? -1 : 1));
    const past = d.items.filter((i) => i.date < d.today).sort((a, b) => (a.date > b.date ? -1 : 1));
    const items = up.concat(past);
    if (up.length) list.appendChild(el("div", "b-month b-section", "Coming up"));
    for (const it of items) {
      if (!todayDrawn && it.date < d.today) { const t = el("div", "b-today"); t.appendChild(el("span", "", "Today · " + d.today + " · earlier dates below")); list.appendChild(t); todayDrawn = true; lastMonth = ""; }
      const ym = it.date.slice(0, 7);
      if (ym !== lastMonth) { list.appendChild(el("div", "b-month", MONTHS[Number(ym.slice(5)) - 1] + " " + ym.slice(0, 4))); lastMonth = ym; }
      const r = el("div", "b-ev" + (it.date >= d.today ? " up" : " past") + (it.deadline ? " due" : ""));
      r.appendChild(el("span", "b-day", it.date.slice(8)));
      const tx = el("div", "b-ev-t"); tx.appendChild(mark(it.text, it.span)); tx.appendChild(el("small", "", `${it.path} · line ${it.line}`)); r.appendChild(tx);
      if (it.deadline) r.appendChild(el("span", "b-tag", "Deadline"));
      r.appendChild(openBtn(it.id));
      list.appendChild(r);
    }
    if (!items.length) list.appendChild(el("p", "b-empty", "No dates written in this folder."));
    body.appendChild(list);
    body.appendChild(el("p", "b-note", "Dates are read from the text (\"15 December 2026\", \"Aug 26\", \"2026-12-15\"). A date without a year takes the year written in the same file; email send dates are skipped. Click any line to open the file at it."));
  }
  const svgEl = (tag, attrs) => { const n = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in attrs) n.setAttribute(k, attrs[k]); return n; };

  async function show(t) {
    tab = t || tab;
    dlg.querySelectorAll("[data-btab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.btab === tab)));
    body.textContent = ""; body.appendChild(el("p", "b-empty", "Reading the folder…"));
    try {
      if (tab === "privacy") renderPrivacy(await data("privacy"));
      else if (tab === "versions") renderVersions(await data("versions"));
      else renderDates(await data("dates"));
    } catch (e) { body.textContent = ""; body.appendChild(el("p", "b-empty", e.message || "Couldn't read the folder. Is the index still building?")); }
    body.scrollTop = 0;
  }
  function open(t) { if (!dlg.open) dlg.showModal(); show(t); }

  /* ---------------- home section: four live tiles ---------------- */
  function examples() {
    const root = (S.status && S.status.root) || "";
    if (/demo[\\/]office/.test(root)) return ["When is GSTR-3B due?", "How much is the Sharma engagement fee?", "What is the late fee for a belated return?"];
    if (/demo[\\/]semester/.test(root)) return ["When is the hostel fee due?", "How much will the mess fee increase?", "What time is the online interview?"];
    return [];
  }
  async function renderHome() {
    const grid = $("#benchGrid"); if (!grid) return;
    const g = S.status ? S.status.generation : -1;
    if (grid.dataset.gen === String(g)) return;
    grid.dataset.gen = g;
    grid.textContent = "";
    const tile = (cls, title, sub, onclick) => {
      const t = el("div", "b-tile panel " + cls); t.tabIndex = 0;
      const h = el("div", "p-h");
      const pn = { "t-ask": "answers", "t-priv": "privacy", "t-ver": "versions", "t-dates": "dates" }[cls];
      const tb = el("b", "", title);
      if (pn && typeof Flair !== "undefined") tb.prepend(Flair.pixel(pn, 20));
      h.appendChild(tb); h.appendChild(el("span", "", sub)); t.appendChild(h);
      if (onclick) { t.onclick = onclick; t.onkeydown = (e) => { if (e.key === "Enter") onclick(); }; }
      grid.appendChild(t); return t;
    };
    // Ask
    const ask = tile("t-ask", "Ask a question", "get the sentence, not just the file");
    const form = el("form", "b-ask"); const inp = el("input"); inp.placeholder = "e.g. When is the fee due?"; inp.setAttribute("aria-label", "Ask a question"); form.appendChild(inp);
    const go = el("button", "", "Ask"); go.type = "submit"; form.appendChild(go); ask.appendChild(form);
    const out = el("div", "b-ask-out"); ask.appendChild(out);
    const chips = el("div", "b-ask-chips"); ask.appendChild(chips);
    const run = async (q) => {
      inp.value = q; out.textContent = ""; out.appendChild(el("p", "b-empty", "Reading…"));
      try { const a = await api("/api/answer", { q }); out.textContent = ""; out.appendChild(answerCard(a)); } catch (e) { out.textContent = e.message; }
    };
    form.onsubmit = (e) => { e.preventDefault(); if (inp.value.trim()) run(inp.value.trim()); };
    const ex = examples();
    ex.forEach((q) => { const c = el("button", "chip", q); c.type = "button"; c.onclick = () => run(q); chips.appendChild(c); });
    if (ex.length) run(ex[0]);
    // Privacy, Versions, Deadlines
    const [p, v, d] = await Promise.all([data("privacy").catch(() => null), data("versions").catch(() => null), data("dates").catch(() => null)]);
    const pv = tile("t-priv", "Privacy scan", "before you share or upload this folder", () => open("privacy"));
    if (p) {
      const s = el("div", "b-tile-big"); s.appendChild(el("b", p.files_flagged ? "warn" : "", nf(p.files_flagged))); s.appendChild(el("span", "", `documents hold personal data or secrets · ${nf(p.high)} high-risk`)); pv.appendChild(s);
      const mini = el("div", "b-mini");
      for (const x of p.detectors.filter((x) => x.count)) { const r = el("span", "sev-" + SEV[x.severity]); r.appendChild(el("i", "", "")); r.appendChild(document.createTextNode(`${x.label} ${x.count}`)); mini.appendChild(r); }
      if (!mini.children.length) mini.appendChild(el("span", "", "nothing sensitive found"));
      pv.appendChild(mini);
    }
    pv.appendChild(el("span", "b-cta", "Open the scan"));
    const vv = tile("t-ver", "Versions", "final, final_v2, FINAL: which one is real?", () => open("versions"));
    if (v) {
      const s = el("div", "b-tile-big"); s.appendChild(el("b", v.groups.length ? "warn" : "", nf(v.groups.length))); s.appendChild(el("span", "", `sets of near-identical files · ${nf(v.groups.reduce((a, g) => a + g.members.length - 1, 0))} older copies`)); vv.appendChild(s);
      vv.appendChild(el("div", "b-mini", `${nf(v.candidate_pairs)} pairs checked instead of ${nf(v.all_pairs)} (MinHash + LSH)`));
    }
    vv.appendChild(el("span", "b-cta", "See the versions"));
    const dv = tile("t-dates", "Deadlines", "every date in the folder, on one line", () => open("dates"));
    if (d) {
      const s = el("div", "b-tile-big"); s.appendChild(el("b", d.upcoming ? "warn" : "", nf(d.upcoming))); s.appendChild(el("span", "", `dates still ahead · ${nf(d.total)} found`)); dv.appendChild(s);
      const next = d.items.filter((i) => i.date >= d.today).slice(0, 3);
      const ul = el("div", "b-next");
      for (const i of next) { const r = el("div"); r.appendChild(el("b", "", i.date.slice(5).replace("-", "/"))); r.appendChild(el("span", "", i.text.length > 64 ? i.text.slice(0, 62) + "…" : i.text)); ul.appendChild(r); }
      if (!next.length) ul.appendChild(el("div", "b-empty", d.total ? "All dates here are in the past." : "No dates in this folder."));
      dv.appendChild(ul);
    }
    dv.appendChild(el("span", "b-cta", "Open the timeline"));
  }

  dlg.querySelectorAll("[data-btab]").forEach((b) => (b.onclick = () => show(b.dataset.btab)));
  $("#benchClose").onclick = () => dlg.close();
  document.addEventListener("keydown", (e) => {
    if (!dlg.open || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    const order = ["privacy", "versions", "dates"]; const i = order.indexOf(tab);
    show(order[(i + (e.key === "ArrowRight" ? 1 : 2)) % 3]); e.preventDefault();
  });
  return { open, searched, renderHome, examples };
})();
