/* The night-sky layer: everything that moves, and the observatory you scroll through.
   - Sky: a canvas where every star is a real word from this folder's index (brightness = how many
     files use it). Typing lights up the words you are asking about and joins them into a
     constellation; pressing Enter warps forward into the results.
   - Observatory: the topic constellation, the six-step pipeline and the proof charts, all drawn
     from the engine's API (/api/overview, /api/stats, /api/health, /api/receipts). Nothing is mocked.
   - Command palette (Cmd/Ctrl+K), status bar, scroll progress and section reveals.
   Uses app.js globals ($, el, api, post, S, runSearch, openDoc, openHealth, ...). */
"use strict";

const Cosmos = (() => {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  const html = document.documentElement;
  const isNight = () => html.dataset.skin === "void";
  const nf = (n) => Number(n || 0).toLocaleString();
  const SVGNS = "http://www.w3.org/2000/svg";
  const svg = (tag, attrs) => { const n = document.createElementNS(SVGNS, tag); for (const k in attrs || {}) n.setAttribute(k, attrs[k]); return n; };
  let motion = !reduce.matches && localStorage.getItem("kosh-motion") !== "off";
  const D = { ov: null, stats: null, health: null, rec: null, sample: null, gen: -1 };

  // deterministic pseudo-random from a string, so the sky and the map look the same every visit
  function seed(str) { let h = 2166136261; for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); } return () => { h ^= h << 13; h ^= h >>> 17; h ^= h << 5; return ((h >>> 0) % 100000) / 100000; }; }

  /* ================= SKY ================= */
  const Sky = (() => {
    const cv = $("#sky");
    const ctx = cv.getContext("2d");
    let W = 0, H = 0, dpr = 1, dust = [], words = [], terms = [], warp = 0, raf = 0, last = 0;
    const mouse = { x: 0, y: 0, tx: 0, ty: 0 };
    const FOV = 0.62;

    function resize() {
      dpr = Math.min(2, window.devicePixelRatio || 1);
      W = innerWidth; H = innerHeight;
      cv.width = W * dpr; cv.height = H * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (!motion) draw(0);
    }
    function place(s, rnd, far) {
      const a = rnd() * Math.PI * 2, r = 0.12 + Math.pow(rnd(), 0.7) * 1.25;
      s.x = Math.cos(a) * r * 1.6; s.y = Math.sin(a) * r;
      s.z = far ? 1 : 0.08 + rnd() * 0.92;
    }
    function build(lexicon) {
      const rnd = seed("kosh-sky");
      dust = [];
      for (let i = 0; i < 520; i++) { const s = { b: 0.15 + rnd() * 0.5, tw: rnd() * 6.28 }; place(s, rnd); dust.push(s); }
      const max = Math.log(1 + (lexicon[0] ? lexicon[0][1] : 1));
      words = lexicon.map(([w, df], i) => { const s = { w, df, b: Math.log(1 + df) / max, tw: rnd() * 6.28, hot: 0, i }; place(s, rnd); return s; });
    }
    function setQuery(q) {
      terms = (q || "").toLowerCase().replace(/\b(type|in|filename|after|before):\S*/g, " ").replace(/["*()-]/g, " ")
        .split(/\s+/).filter((t) => t.length >= 2 && t !== "or" && t !== "and");
      // matching words fly to a ring around the headline, so the constellation always forms in view
      const lit = terms.length ? words.filter((w) => matches(w.w)).sort((a, b) => b.df - a.df).slice(0, 14) : [];
      for (const w of words) w.target = null;
      lit.forEach((w, i) => {
        const ang = -Math.PI * 1.04 + Math.PI * 1.08 * (lit.length === 1 ? 0.25 : i / (lit.length - 1));
        const rx = Math.min(W * 0.42, 620), ry = Math.min(H * 0.34, 300);
        const sx = W / 2 + Math.cos(ang) * rx * (0.92 + (i % 3) * 0.05), sy = H * 0.42 + Math.sin(ang) * ry * (0.9 + (i % 2) * 0.12);
        const z = 0.34 + (i % 4) * 0.05, k = FOV / z;
        w.target = { x: (sx - W / 2) / (k * W * 0.5), y: (sy - H * 0.42) / (k * W * 0.5), z };
      });
      if (!motion) { for (const w of lit) Object.assign(w, w.target); draw(0); }
    }
    const matches = (w) => terms.some((t) => w.startsWith(t) || (t.length >= 4 && w.startsWith(t.slice(0, -1))));
    function project(s, ox, oy) {
      const k = FOV / s.z;
      return [W / 2 + (s.x + ox * s.z * 0.0) * k * W * 0.5 + ox / s.z, H * 0.42 + s.y * k * W * 0.5 + oy / s.z, k];
    }
    function draw(dt) {
      const speed = motion ? (0.012 + warp * 0.9) * dt : 0;
      mouse.x += (mouse.tx - mouse.x) * 0.05; mouse.y += (mouse.ty - mouse.y) * 0.05;
      const ox = mouse.x * 14, oy = mouse.y * 10 - (scrollY * 0.02);
      ctx.clearRect(0, 0, W, H);
      const searching = document.body.classList.contains("searching");
      const t = performance.now() / 1000;
      const fade = searching ? 0.18 : Math.max(0.12, 1 - scrollY / (innerHeight * 0.75));
      // dust
      for (const s of dust) {
        const pz = s.z;
        s.z -= speed * 0.6;
        if (s.z < 0.05) { place(s, Math.random); s.z = 1; continue; }
        const [x, y, k] = project(s, ox, oy);
        if (x < -20 || x > W + 20 || y < -20 || y > H + 20) continue;
        const a = Math.min(1, (1 - s.z) * 1.4) * s.b * (0.75 + 0.25 * Math.sin(t * 1.3 + s.tw));
        if (warp > 0.05 && motion) {
          const [px, py] = project({ x: s.x, y: s.y, z: pz + warp * 0.08 }, ox, oy);
          ctx.strokeStyle = `rgba(200,212,255,${a * 0.8})`; ctx.lineWidth = Math.max(0.5, k * 0.6);
          ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(x, y); ctx.stroke();
        } else {
          ctx.fillStyle = `rgba(235,238,255,${a})`;
          const r = Math.max(0.35, k * 0.55);
          ctx.fillRect(x - r / 2, y - r / 2, r, r);
        }
      }
      // words
      const hot = [];
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      for (const s of words) {
        const m = !!s.target;
        s.hot += ((m ? 1 : 0) - s.hot) * 0.08;
        if (m) { const e = motion ? 0.07 : 1; s.x += (s.target.x - s.x) * e; s.y += (s.target.y - s.y) * e; s.z += (s.target.z - s.z) * e; }
        else s.z -= speed;
        if (s.z < 0.06) { place(s, Math.random); s.z = 1; s.hot = 0; continue; }
        const [x, y, k] = project(s, ox, oy);
        if (x < -80 || x > W + 80 || y < -40 || y > H + 40) continue;
        const depth = Math.min(1, (1 - s.z) * 1.25);
        // keep the headline area calm: words behind it fade
        const cx = (x - W / 2) / (W * 0.36), cy = (y - H * 0.42) / (H * 0.26);
        const calm = searching || m ? 1 : Math.min(1, 0.18 + Math.max(0, Math.hypot(cx, cy) - 0.55));
        const dim = terms.length ? 0.35 : 1;
        const a = depth * (0.3 + 0.7 * s.b) * calm * fade * (dim + (1 - dim) * s.hot) * (0.8 + 0.2 * Math.sin(t * 0.9 + s.tw));
        const r = Math.max(0.6, k * (0.5 + s.b * 1.1)) * (1 + s.hot * 1.4);
        if (s.hot > 0.05 && fade > 0.3) {
          const g = ctx.createRadialGradient(x, y, 0, x, y, 18 * s.hot + r * 4);
          const ac = window.__acc || "169,188,255";
          g.addColorStop(0, `rgba(${ac},${0.5 * s.hot})`); g.addColorStop(1, `rgba(${ac},0)`);
          ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, 18 * s.hot + r * 4, 0, 6.283); ctx.fill();
          hot.push([x, y, s]);
        }
        ctx.fillStyle = s.hot > 0.05 ? `rgba(${235 - 66 * s.hot},${238 - 50 * s.hot},255,${Math.min(1, a + s.hot)})` : `rgba(243,242,238,${a})`;
        ctx.beginPath(); ctx.arc(x, y, r, 0, 6.283); ctx.fill();
        const showLabel = (s.hot > 0.3 && fade > 0.3) || (s.z < 0.55 && s.b > 0.2);
        if (showLabel) {
          const la = s.hot > 0.3 ? Math.min(1, s.hot) * fade : Math.min(0.85, a * (0.55 - s.z) * 3.2);
          if (la > 0.03) {
            const fs = Math.max(10, Math.min(30, k * (9 + s.b * 8))) * (1 + s.hot * 0.25);
            ctx.font = `${s.hot > 0.3 ? "italic " : ""}${fs}px "Bodoni 72", Didot, serif`;
            ctx.fillStyle = s.hot > 0.3 ? `rgba(220,228,255,${la})` : `rgba(243,242,238,${la * 0.8})`;
            ctx.fillText(s.w, x, y - r - fs * 0.7);
          }
        }
      }
      // join the lit words into a constellation, in order around the centre
      if (hot.length > 1 && fade > 0.3) {
        hot.sort((a, b) => Math.atan2(a[1] - H * 0.42, a[0] - W / 2) - Math.atan2(b[1] - H * 0.42, b[0] - W / 2));
        ctx.strokeStyle = `rgba(${window.__acc || "169,188,255"},0.35)`; ctx.lineWidth = 0.8; ctx.setLineDash([2, 4]);
        ctx.beginPath(); hot.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); if (hot.length > 2) ctx.closePath(); ctx.stroke();
        ctx.setLineDash([]);
      }
      warp *= 0.94;
    }
    function loop(ts) {
      const dt = last ? Math.min(3, (ts - last) / 16.67) : 1;
      last = ts;
      draw(dt * 0.016);
      raf = motion && isNight() ? requestAnimationFrame(loop) : 0;
    }
    function start() { if (!raf && motion && isNight()) { last = 0; raf = requestAnimationFrame(loop); } else if (!motion) draw(0); }
    function boost() { warp = 1; start(); }
    addEventListener("resize", resize);
    addEventListener("pointermove", (e) => { mouse.tx = e.clientX / innerWidth - 0.5; mouse.ty = e.clientY / innerHeight - 0.5; });
    resize();
    return { build, setQuery, start, boost, redraw: () => draw(0) };
  })();

  /* ================= OBSERVATORY ================= */
  async function load() {
    if (!S.status || S.status.state !== "ready") return false;
    if (D.gen === S.status.generation && D.ov) return true;
    try {
      const [ov, stats, health] = await Promise.all([api("/api/overview"), api("/api/stats"), api("/api/health")]);
      Object.assign(D, { ov, stats, health, gen: S.status.generation });
      try { D.rec = await api("/api/receipts"); } catch (e) { D.rec = null; }
      const probe = (ov.topics[0] && ov.topics[0].term) || "notes";
      try { D.sample = await api("/api/search", { q: probe, limit: 1 }); D.sample.q = probe; } catch (e) { D.sample = null; }
      return true;
    } catch (e) { return false; }
  }

  function countUp(node, to, digits, suffix) {
    const dec = digits || 0;
    if (!motion) { node.textContent = to.toLocaleString(undefined, { minimumFractionDigits: dec, maximumFractionDigits: dec }); if (suffix) node.appendChild(el("small", "", suffix)); return; }
    const t0 = performance.now(), dur = 1400;
    const step = (ts) => {
      const p = Math.min(1, (ts - t0) / dur), e = 1 - Math.pow(1 - p, 4);
      node.textContent = (to * e).toLocaleString(undefined, { minimumFractionDigits: dec, maximumFractionDigits: dec });
      if (suffix) node.appendChild(el("small", "", suffix));
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function renderStrip() {
    const box = $("#strip"); if (!box || !D.stats) return;
    box.textContent = "";
    const h = D.health ? D.health.counts : {};
    const bad = (h.skipped || 0) + (h.empty || 0);
    const cells = [
      ["Documents", D.stats.docs, 0, "", "", `${nf(D.stats.files)} files on disk; each email in a mailbox is its own document`],
      ["Words indexed", D.stats.terms, 0, "", "", "Unique words, each stored with every position it appears at"],
      ["Last search", D.sample ? D.sample.took_ms : 0, 2, "ms", "good", D.sample ? `The engine's own timing for “${D.sample.q}”` : ""],
      ["Unreadable files", bad, 0, bad ? "explained" : "", bad ? "" : "good", "Empty or unreadable files are listed in Health with a reason (H)"],
    ];
    for (const [label, val, dig, suf, cls, title] of cells) {
      const c = el("div", cls); c.title = title;
      c.appendChild(el("span", "", label));
      const b = el("b"); c.appendChild(b); box.appendChild(c);
      countUp(b, val, dig, suf);
    }
  }

  /* 01: topic constellation, laid out by a small deterministic force simulation */
  function renderConstellation() {
    const host = $("#constel"); if (!host || !D.ov) return;
    const topics = D.ov.topics.slice(0, 18), names = new Set(topics.map((t) => t.term));
    const links = D.ov.links.filter((l) => names.has(l.a) && names.has(l.b));
    const Wd = 1000, Ht = 560;
    host.setAttribute("viewBox", `0 0 ${Wd} ${Ht}`);
    host.textContent = "";
    const defs = svg("defs"); const g = svg("radialGradient", { id: "halo" });
    g.appendChild(svg("stop", { offset: "0", "stop-color": "#a9bcff", "stop-opacity": ".55" }));
    g.appendChild(svg("stop", { offset: "1", "stop-color": "#a9bcff", "stop-opacity": "0" }));
    defs.appendChild(g); host.appendChild(defs);
    // a star-chart grid: concentric rings and meridians
    for (const r of [90, 180, 270, 360]) host.appendChild(svg("circle", { class: "ring", cx: Wd / 2, cy: Ht / 2, r }));
    for (let a = 0; a < 6; a++) { const t = a * Math.PI / 6; host.appendChild(svg("line", { class: "ring", x1: Wd / 2 - Math.cos(t) * 400, y1: Ht / 2 - Math.sin(t) * 400, x2: Wd / 2 + Math.cos(t) * 400, y2: Ht / 2 + Math.sin(t) * 400 })); }
    const rnd = seed(topics.map((t) => t.term).join("|"));
    const N = topics.map((t, i) => ({ t, x: Wd / 2 + (rnd() - 0.5) * 600, y: Ht / 2 + (rnd() - 0.5) * 360, vx: 0, vy: 0, r: 3 + 7 * t.weight, i }));
    const idx = Object.fromEntries(N.map((n) => [n.t.term, n]));
    for (let it = 0; it < 420; it++) {
      for (let i = 0; i < N.length; i++) for (let j = i + 1; j < N.length; j++) {
        const a = N[i], b = N[j]; let dx = b.x - a.x, dy = b.y - a.y; const d2 = Math.max(400, dx * dx + dy * dy), f = 5200 / d2, d = Math.sqrt(d2);
        dx /= d; dy /= d; a.vx -= dx * f; a.vy -= dy * f; b.vx += dx * f; b.vy += dy * f;
      }
      for (const l of links) {
        const a = idx[l.a], b = idx[l.b]; const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, want = 150 - 90 * l.jaccard, f = (d - want) * 0.012 * (0.4 + l.jaccard);
        a.vx += dx / d * f; a.vy += dy / d * f; b.vx -= dx / d * f; b.vy -= dy / d * f;
      }
      for (const n of N) { n.vx += (Wd / 2 - n.x) * 0.004; n.vy += (Ht / 2 - n.y) * 0.006; n.x += n.vx; n.y += n.vy; n.vx *= 0.6; n.vy *= 0.6;
        n.x = Math.max(60, Math.min(Wd - 130, n.x)); n.y = Math.max(40, Math.min(Ht - 40, n.y)); }
    }
    const edges = [];
    for (const l of links) {
      const a = idx[l.a], b = idx[l.b], len = Math.hypot(b.x - a.x, b.y - a.y);
      const e = svg("line", { class: "edge", x1: a.x, y1: a.y, x2: b.x, y2: b.y, "stroke-width": (0.6 + 2.6 * l.jaccard).toFixed(2) });
      e.style.setProperty("--len", len.toFixed(1)); e.style.transitionDelay = (0.3 + edges.length * 0.04) + "s";
      e._l = l; edges.push(e); host.appendChild(e);
    }
    const cap = $("#constelCap");
    const idle = `${topics.length} topics, ${links.length} links. Hover a star to see what it shares; click to search it.`;
    cap.textContent = idle;
    for (const n of N) {
      const gN = svg("g", { class: "node", transform: `translate(${n.x.toFixed(1)},${n.y.toFixed(1)})`, tabindex: "0", role: "button", "aria-label": `Search ${n.t.term}, in ${n.t.df} documents` });
      gN.style.transitionDelay = (0.15 + n.i * 0.05) + "s";
      gN.appendChild(svg("circle", { class: "halo", r: n.r * 4 }));
      gN.appendChild(svg("circle", { class: "core", r: n.r * 0.55 }));
      gN.appendChild(svg("circle", { class: "hit", r: Math.max(16, n.r * 2.4) }));
      const lb = svg("text", { class: "lbl", x: n.r + 8, y: 5 }); lb.textContent = n.t.term; gN.appendChild(lb);
      const df = svg("text", { class: "df", x: n.r + 9, y: 20 }); df.textContent = `${n.t.df} docs`; gN.appendChild(df);
      const near = links.filter((l) => l.a === n.t.term || l.b === n.t.term);
      const enter = () => {
        host.classList.add("hovering"); gN.classList.add("hot");
        for (const e of edges) { const on = e._l.a === n.t.term || e._l.b === n.t.term; e.classList.toggle("hot", on); }
        for (const l of near) { const o = idx[l.a === n.t.term ? l.b : l.a]; host.querySelectorAll(".node")[o.i].classList.add("near"); }
        cap.textContent = "";
        cap.appendChild(el("b", "", n.t.term)); cap.appendChild(document.createTextNode(` in ${n.t.df} documents`));
        if (near.length) cap.appendChild(document.createTextNode(" · shares files with " + near.sort((a, b) => b.shared - a.shared).slice(0, 4).map((l) => `${l.a === n.t.term ? l.b : l.a} (${l.shared})`).join(", ")));
      };
      const leave = () => { host.classList.remove("hovering"); host.querySelectorAll(".hot,.near").forEach((x) => x.classList.remove("hot", "near")); cap.textContent = idle; };
      const go = () => { $("#q").value = n.t.term; Sky.setQuery(n.t.term); Sky.boost(); runSearch(true); scrollTo({ top: 0, behavior: motion ? "smooth" : "auto" }); };
      gN.addEventListener("pointerenter", enter); gN.addEventListener("pointerleave", leave);
      gN.addEventListener("focus", enter); gN.addEventListener("blur", leave);
      gN.addEventListener("click", go); gN.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
      host.appendChild(gN);
    }
  }

  function renderSide() {
    const lt = $("#latest"); if (!lt || !D.ov) return;
    lt.textContent = "";
    const letter = { note: "N", email: "E", doc: "D", web: "W" };
    for (const r of D.ov.recent) {
      const b = el("button", "lt"); b.title = r.path;
      b.appendChild(el("i", "", letter[r.kind] || "N")); b.appendChild(el("b", "", r.title)); b.appendChild(el("span", "", fmtDate(r.date)));
      b.onclick = () => openDoc(r.id);
      lt.appendChild(b);
    }
    const km = $("#kindMix"); km.textContent = "";
    const kinds = Object.entries(D.stats.kinds || {}).sort((a, b) => b[1] - a[1]);
    const max = Math.max(1, ...kinds.map((k) => k[1]));
    for (const [k, n] of kinds) {
      const row = el("div", "km"); row.appendChild(el("span", "", (KIND[k] || KIND.note)[1] + "s"));
      const tr = el("span", "tr"); const i = el("i"); tr.appendChild(i); row.appendChild(tr); row.appendChild(el("b", "", n));
      km.appendChild(row); i.dataset.w = (n / max * 100).toFixed(1) + "%";
    }
  }

  /* 02: the pipeline, with this folder's numbers */
  function renderPipeline() {
    const ol = $("#pipeline"); if (!ol || !D.stats) return;
    ol.textContent = "";
    const h = D.health ? D.health.counts : {};
    const sm = D.sample, top = sm && sm.results && sm.results[0];
    const steps = [
      ["Read", D.stats.files, "files read safely", `Pipes, loops and disguised binaries are never opened blindly. ${nf(h.indexed || 0)} indexed, ${nf((h.skipped || 0) + (h.empty || 0))} explained.`],
      ["Extract", D.stats.docs, "documents", "Mailboxes split into emails; Word, Excel, PowerPoint, PDF and web pages become plain text."],
      ["Normalise", Math.round(D.stats.avg_words * D.stats.docs), "words read", "Case, accents and word endings are folded, so searching finds search."],
      ["Index", D.stats.terms, "unique words, with positions", "Every word remembers which files and where, so phrases and closeness can be checked."],
      ["Rank", sm ? sm.took_ms : 0, sm ? `ms for “${sm.q}”` : "ms", "BM25: rare words weigh more, long files don't win by length, phrases and nearby words earn bonuses."],
      ["Explain", top && top.receipt ? top.receipt.terms.length + top.receipt.bonuses.length + 3 : 0, "numbers in each receipt", "Every result shows its arithmetic and its best passages. Press W on any result."],
    ];
    steps.forEach(([title, num, unit, p], i) => {
      const li = el("li"); li.style.setProperty("--i", i);
      li.appendChild(el("div", "st", "Step " + (i + 1)));
      li.appendChild(el("span", "dot"));
      li.appendChild(el("h3", "", title));
      const n = el("div", "num"); n.dataset.to = num; n.dataset.dig = title === "Rank" ? 2 : 0; n.textContent = "0"; li.appendChild(n);
      li.appendChild(el("div", "unit", unit));
      li.appendChild(el("p", "", p));
      ol.appendChild(li);
    });
  }

  /* 03: proof, read from receipts.json */
  function renderProof() {
    const grid = $("#proofGrid"); if (!grid) return;
    grid.textContent = "";
    const R = D.rec;
    if (!R || !R.scale) { grid.appendChild(el("p", "muted", "No receipts.json yet: run kosh bench to measure this machine.")); return; }
    const panel = (cls) => { const p = el("div", "panel pf " + cls); grid.appendChild(p); return p; };
    const big = (p, v, small) => { const b = el("div", "big", v); if (small) b.appendChild(el("small", "", small)); p.appendChild(b); };
    // scale
    const sc = R.scale.slice().sort((a, b) => a.docs - b.docs);
    const biggest = sc[sc.length - 1];
    const p1 = panel("w7");
    big(p1, `${Math.round(biggest.p50_ms)} ms`, `typical search across ${nf(biggest.docs)} notes`);
    const s = svg("svg", { class: "scale-svg", viewBox: "0 0 640 250", preserveAspectRatio: "none" });
    const maxV = Math.max(...sc.map((x) => x.p95_ms)) * 1.15, base = 210, top = 30;
    for (let k = 0; k <= 4; k++) { const y = base - (base - top) * k / 4; s.appendChild(svg("line", { x1: 40, x2: 630, y1: y, y2: y })); const t = svg("text", { x: 34, y: y + 4, "text-anchor": "end" }); t.textContent = Math.round(maxV * k / 4); s.appendChild(t); }
    sc.forEach((x, i) => {
      const cx = 120 + i * 200, h95 = (base - top) * x.p95_ms / maxV, h50 = (base - top) * x.p50_ms / maxV;
      s.appendChild(svg("rect", { class: "bar", x: cx - 34, y: base - h95, width: 30, height: h95 }));
      s.appendChild(svg("rect", { class: "bar p50", x: cx + 4, y: base - h50, width: 30, height: h50 }));
      const l = svg("text", { x: cx, y: base + 22, "text-anchor": "middle" }); l.textContent = `${nf(x.docs)} notes`; s.appendChild(l);
      const v1 = svg("text", { class: "v", x: cx - 19, y: base - h95 - 8, "text-anchor": "middle" }); v1.textContent = x.p95_ms.toFixed(1); s.appendChild(v1);
      const v2 = svg("text", { class: "v", x: cx + 19, y: base - h50 - 8, "text-anchor": "middle" }); v2.textContent = x.p50_ms.toFixed(1); s.appendChild(v2);
    });
    p1.appendChild(s);
    const lg = el("div", "legend-row");
    const li1 = el("span"); const sw1 = el("i"); sw1.style.background = "var(--blue)"; li1.append(sw1, "typical (p50), ms");
    const li2 = el("span"); const sw2 = el("i"); sw2.style.cssText = "border:1px solid rgba(169,188,255,.6);background:rgba(169,188,255,.14)"; li2.append(sw2, "slowest 5% (p95), ms");
    lg.append(li1, li2); p1.appendChild(lg);
    const m = R.machine || {};
    p1.appendChild(el("p", "cap", `${sc.map((x) => x.queries).join(" / ")} queries per size on synthetic notes, ${m.cpu || "this machine"} with ${m.memory_gb || "?"} GB. Peak memory at ${nf(biggest.docs)} notes: ${(biggest.peak_rss_mb / 1024).toFixed(1)} GB, the honest limit; a disk-backed index is next.`));
    // relevance
    const rel = R.relevance;
    if (rel) {
      const p2 = panel("w5");
      big(p2, `${rel.hit_at_1}/${rel.queries}`, "hand-judged searches put the right file first");
      const dots = el("div", "dots");
      const missRank = Object.fromEntries((rel.misses || []).map((x) => [x.query, x.rank]));
      const missList = rel.misses || [];
      for (let i = 0; i < rel.queries; i++) { const d = el("i", i < rel.hit_at_1 ? "hit" : "miss"); d.style.setProperty("--i", i); if (i >= rel.hit_at_1 && missList[i - rel.hit_at_1]) d.title = `“${missList[i - rel.hit_at_1].query}”: right file came ${missList[i - rel.hit_at_1].rank}`; dots.appendChild(d); }
      p2.appendChild(dots);
      p2.appendChild(el("p", "cap", `MRR ${rel.mrr}. The misses are shown, not hidden: ${missList.map((x) => `“${x.query}” (rank ${x.rank})`).join(", ")}. Our own test set; a regression guard, not an industry benchmark.`));
      void missRank;
    }
    // chaos
    const ch = R.chaos;
    if (ch) {
      const p3 = panel("w7");
      big(p3, String(ch.crashes), `crashes on ${ch.entries} entries built to break search tools`);
      const g = el("div", "chaos"); let k = 0;
      for (const st of ["indexed", "warning", "empty", "skipped", "ignored"]) for (let i = 0; i < (ch.counts[st] || 0); i++) { const c = el("i", "c-" + st); c.style.setProperty("--i", k++); c.title = st; g.appendChild(c); }
      p3.appendChild(g);
      const key = el("div", "key");
      for (const [st, lab] of [["indexed", "indexed"], ["warning", "indexed with a note"], ["empty", "empty"], ["skipped", "unreadable, explained"], ["ignored", "system files"]]) {
        const sp = el("span"); const sw = el("i", ""); sw.className = ""; const cell = el("i"); cell.className = ""; void cell;
        sw.style.cssText = { indexed: "background:var(--ink)", warning: "background:var(--hatch)", empty: "", skipped: "background:var(--amber);border-color:var(--amber)", ignored: "background:var(--dim)" }[st];
        sp.append(sw, `${lab} ${ch.counts[st] || 0}`); key.appendChild(sp);
      }
      p3.appendChild(key);
      p3.appendChild(el("p", "cap", `Empty files, a gzip named .txt, UTF-16, a 12 MB file, a named pipe, symlink loops, a locked file. Indexed in ${ch.seconds} s. Try it: F, then Chaos folder.`));
    }
    // tests
    const ts = R.tests;
    if (ts) {
      const p4 = panel("w5");
      big(p4, nf(ts.count), "automated tests, all passing");
      const tl = el("div", "tests-line");
      for (let i = 0; i < Math.min(ts.count, 600); i++) { const b = el("i"); b.style.setProperty("--i", i); tl.appendChild(b); }
      p4.appendChild(tl);
      p4.appendChild(el("p", "cap", `One square per test. Run on ${(ts.runs || []).map((r) => "Python " + r.python).join(" and ")}: corrupted PDFs, zip bombs, hostile inputs, vanishing folders. Receipts from commit ${R.commit}.`));
    }
    $("#proofLede").textContent = `Every figure below is read from receipts.json, written by the benchmark on this machine at commit ${R.commit}.`;
  }

  function renderAsk() {
    const sec = $("#ask"); if (!sec || sec.querySelector(".ask-grid")) return;
    const grid = el("div", "ask-grid o-body");
    const p1 = el("div", "panel"); const h1 = el("div", "p-h"); h1.appendChild(el("b", "", "Try a search")); h1.appendChild(el("span", "", "typos included on purpose")); p1.appendChild(h1);
    p1.appendChild($(".try"));
    const p2 = el("div", "panel"); const h2 = el("div", "p-h"); h2.appendChild(el("b", "", "Search like a pro")); h2.appendChild(el("span", "", "mix and match")); p2.appendChild(h2);
    p2.appendChild($(".syntax"));
    grid.append(p1, p2); sec.appendChild(grid);
  }

  /* reveal on scroll: sections draw themselves once */
  const io = new IntersectionObserver((ents) => {
    for (const e of ents) {
      if (!e.isIntersecting) continue;
      const sec = e.target; sec.classList.add("in"); io.unobserve(sec);
      sec.querySelectorAll(".km .tr i").forEach((i) => (i.style.width = i.dataset.w));
      sec.querySelectorAll(".pipeline .num").forEach((n) => countUp(n, Number(n.dataset.to), Number(n.dataset.dig)));
    }
  }, { threshold: 0.05, rootMargin: "0px 0px -8% 0px" });

  async function renderObservatory() {
    if (!isNight() || document.body.classList.contains("searching")) return;
    if (!(await load())) return;
    if ($("#observatory").dataset.gen === String(D.gen)) return;
    $("#observatory").dataset.gen = D.gen;
    renderStrip(); renderConstellation(); renderSide(); renderPipeline(); renderProof(); renderAsk();
    if (typeof Bench !== "undefined") Bench.renderHome();
    Sky.build(D.ov.lexicon || []); Sky.start();
    document.querySelectorAll("[data-reveal]").forEach((s) => { if (s.classList.contains("in")) { s.querySelectorAll(".km .tr i").forEach((i) => (i.style.width = i.dataset.w)); s.querySelectorAll(".pipeline .num").forEach((n) => countUp(n, Number(n.dataset.to), Number(n.dataset.dig))); } else io.observe(s); });
  }

  /* ================= COMMAND PALETTE ================= */
  const Cmd = (() => {
    const dlg = $("#cmdDlg"), input = $("#cmdInput"), list = $("#cmdList");
    let items = [], sel = 0, fileT = 0, files = [];
    const actions = () => [
      ["Search", "/", "Focus the search box", () => { $("#q").focus(); $("#q").select(); }],
      ["Change folder", "F", "Index another folder on this computer", () => openFolderDlg()],
      ["Health report", "H", "Every file and what happened to it", () => openHealth()],
      ["Open the Chaos folder", "", "33 files built to break search tools", () => switchFolder(":chaos")],
      ["Open the demo notes", "", "A student's semester folder", () => switchFolder(":demo")],
      ["Open the accounting-office demo", "", "A small CA practice: client files, KYC, deadlines", () => switchFolder(":office")],
      ["Privacy scan", "A", "Personal data and secrets in this folder, masked", () => Bench.open("privacy")],
      ["Versions", "", "Files that are copies of each other, and which is newest", () => Bench.open("versions")],
      ["Deadlines", "", "Every date written in this folder, on one timeline", () => Bench.open("dates")],
      ["Workbench", "", "Jump to Beyond search", () => jump("#bench")],
      ["Re-index now", "", "Re-read the folder immediately", async () => { try { const r = await post("/api/reindex", {}); toast(`Re-indexed: ${nf(r.docs || (S.status && S.status.docs))} documents`); } catch (e) { toast(e.message); } }],
      ["Take the tour", "", "Six slides, built from this folder", () => Tour.open()],
      ["Open the pitch deck", "", "Slides that read live numbers from this app", () => { location.href = "/pitch"; }],
      ["Constellations", "", "Jump to the topic map", () => jump("#obs")],
      ["How it works", "", "Jump to the six-step pipeline", () => jump("#pipe")],
      ["Proof", "", "Jump to the measured numbers", () => jump("#proof")],
      [motion ? "Pause the sky" : "Animate the sky", "", "Motion on or off", () => toggleMotion()],
      ["Switch look", "T", "Night sky, plain light, plain dark", () => cycleLook()],
      ["Make it yours", ",", "Accent colour, text size, density, scanlines, sky, intro", () => Flair.openPrefs()],
      ["Keyboard shortcuts", "?", "Everything the keyboard can do", () => $("#helpDlg").showModal()],
    ].concat(S.q && S.q.trim() ? [["Export results as CSV", "", `For “${S.q}”`, () => { location.href = $("#exportCsv").href; }], ["Export results as JSON", "", `For “${S.q}”`, () => { location.href = $("#exportJson").href; }]] : []);
    const fuzzy = (txt, q) => { txt = txt.toLowerCase(); let i = 0; for (const ch of q) { i = txt.indexOf(ch, i); if (i < 0) return false; i++; } return true; };
    function build() {
      const q = input.value.trim().toLowerCase();
      items = []; list.textContent = "";
      const group = (name) => list.appendChild(el("div", "ck-group", name));
      const add = (icon, text, small, key, run) => {
        const b = el("button", "ck-item"); b.setAttribute("role", "option");
        b.appendChild(el("span", "ic", icon));
        const tx = el("span", "tx", text); if (small) tx.appendChild(el("small", "", small)); b.appendChild(tx);
        b.appendChild(key ? el("kbd", "", key) : el("span"));
        const idx = items.length; b.onmouseenter = () => { sel = idx; paint(); }; b.onclick = () => runAt(idx);
        items.push({ b, run }); list.appendChild(b);
      };
      if (q) { group("Search"); add("↵", `Search for “${input.value.trim()}”`, "", "", () => { $("#q").value = input.value.trim(); Sky.setQuery($("#q").value); Sky.boost(); runSearch(true); }); }
      const acts = actions().filter((a) => !q || fuzzy(a[0] + " " + a[2], q));
      if (acts.length) { group("Actions"); for (const [t, k, s, run] of acts) add("›", t, s, k, run); }
      if (files.length && q) { group("Files"); for (const f of files) add({ note: "N", email: "E", doc: "D", web: "W" }[f.kind] || "N", f.title, f.path, "", () => openDoc(f.id)); }
      const tops = (D.ov ? D.ov.topics : []).filter((t) => !q || t.term.includes(q)).slice(0, q ? 6 : 8);
      if (tops.length) { group("Topics in this folder"); for (const t of tops) add("✦", t.term, `${t.df} documents`, "", () => { $("#q").value = t.term; Sky.setQuery(t.term); Sky.boost(); runSearch(true); }); }
      if (!items.length) list.appendChild(el("div", "ck-empty", "Nothing matches. Press Enter to search your files for it."));
      sel = Math.min(sel, Math.max(0, items.length - 1)); paint();
      $("#cmdCount").textContent = `${items.length} result${items.length === 1 ? "" : "s"}`;
    }
    function paint() { items.forEach((it, i) => it.b.classList.toggle("on", i === sel)); const it = items[sel]; if (it) it.b.scrollIntoView({ block: "nearest" }); }
    function runAt(i) { const it = items[i]; if (!it) return; dlg.close(); setTimeout(it.run, 10); }
    function open() { if (dlg.open) return; input.value = ""; files = []; sel = 0; build(); dlg.showModal(); input.focus(); }
    input.addEventListener("input", () => {
      sel = 0; build();
      clearTimeout(fileT);
      const q = input.value.trim();
      if (q.length < 2 || !S.status || S.status.state !== "ready") { files = []; return; }
      fileT = setTimeout(async () => { try { const r = await api("/api/search", { q, limit: 6 }); if (input.value.trim() === q) { files = r.results || []; build(); } } catch (e) { /* the palette still works */ } }, 120);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { sel = Math.min(items.length - 1, sel + 1); paint(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { sel = Math.max(0, sel - 1); paint(); e.preventDefault(); }
      else if (e.key === "Enter") { e.preventDefault(); if (items.length) runAt(sel); }
    });
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
    return { open };
  })();

  function jump(sel) {
    if (document.body.classList.contains("searching")) { $("#q").value = ""; runSearch(true); }
    setTimeout(() => { const n = $(sel); if (n) n.scrollIntoView({ behavior: motion ? "smooth" : "auto", block: "start" }); }, 60);
  }

  /* ================= SUGGESTIONS =================
     Completions come from this folder's own vocabulary (with how many documents contain each
     word), so you know a word exists before you search it. Empty box: your recent searches. */
  const Suggest = (() => {
    const q = $("#q"), box = el("div", "suggest"); box.id = "suggest"; box.setAttribute("role", "listbox");
    $("#searchForm").appendChild(box);
    let rows = [], sel = -1, open = false;
    const recent = () => { try { return JSON.parse(localStorage.getItem("kosh-recent") || "[]"); } catch (e) { return []; } };
    function remember(query) {
      if (!query || !query.trim()) return;
      const r = recent().filter((x) => x !== query); r.unshift(query);
      try { localStorage.setItem("kosh-recent", JSON.stringify(r.slice(0, 8))); } catch (e) { /* private mode */ }
    }
    function hide() { open = false; box.classList.remove("on"); sel = -1; }
    function render() {
      const v = q.value; const m = v.match(/(\S+)$/); const tok = m && !/[:"*]/.test(m[1]) ? m[1].toLowerCase() : "";
      box.textContent = ""; rows = []; sel = -1;
      let list = [];
      if (!v.trim()) list = recent().slice(0, 6).map((r) => ({ kind: "recent", text: r, full: r }));
      else if (tok.length >= 2 && D.ov && D.ov.lexicon) {
        const maxDf = D.ov.lexicon[0] ? D.ov.lexicon[0][1] : 1;
        list = D.ov.lexicon.filter(([w]) => w.toLowerCase().startsWith(tok) && w.toLowerCase() !== tok).slice(0, 6)
          .map(([w, df]) => ({ kind: "word", text: w, df, frac: df / maxDf, full: v.slice(0, v.length - m[1].length) + w }));
      }
      if (!list.length || document.activeElement !== q) { hide(); return; }
      const hd = el("div", "sg-h", list[0].kind === "recent" ? "Recent searches" : "Words in this folder");
      if (list[0].kind === "recent") {
        const clr = el("button", "sg-clear", "Clear"); clr.type = "button";
        clr.onmousedown = (e) => { e.preventDefault(); try { localStorage.removeItem("kosh-recent"); } catch (err) { /* private mode */ } hide(); };
        hd.appendChild(clr);
      }
      box.appendChild(hd);
      list.forEach((it, i) => {
        const b = el("button", "sg-row"); b.type = "button"; b.setAttribute("role", "option");
        b.appendChild(el("span", "sg-ic", it.kind === "recent" ? "↺" : "✦"));
        const t = el("span", "sg-t");
        if (it.kind === "word") { t.appendChild(el("b", "", it.text.slice(0, tok.length))); t.appendChild(document.createTextNode(it.text.slice(tok.length))); } else t.textContent = it.text;
        b.appendChild(t);
        if (it.kind === "word") { const bar = el("span", "sg-bar"); const f = el("i"); f.style.width = Math.max(6, it.frac * 100) + "%"; bar.appendChild(f); b.appendChild(bar); b.appendChild(el("span", "sg-n", `${it.df} doc${it.df === 1 ? "" : "s"}`)); }
        else b.appendChild(el("span", "sg-n", "↵"));
        b.onmousedown = (e) => { e.preventDefault(); pick(i); };
        box.appendChild(b); rows.push({ b, it });
      });
      open = true; box.classList.add("on");
    }
    function paint() { rows.forEach((r, i) => r.b.classList.toggle("on", i === sel)); }
    function pick(i) {
      const r = rows[i]; if (!r) return;
      q.value = r.it.full + (r.it.kind === "word" ? " " : "");
      Sky.setQuery(q.value); hide();
      if (r.it.kind === "recent") { clearTimeout(debounceT); Sky.boost(); runSearch(true); q.blur(); }
      else { q.focus(); scheduleSearch(); setTimeout(render, 0); }
    }
    q.addEventListener("input", render);
    // the empty-box list (recent searches) opens when you click into the box, not on page load
    q.addEventListener("mousedown", () => setTimeout(render, 0));
    q.addEventListener("blur", () => setTimeout(hide, 120));
    q.addEventListener("keydown", (e) => {
      if (!open || !rows.length) return;
      if (e.key === "ArrowDown") { sel = (sel + 1) % rows.length; paint(); e.preventDefault(); e.stopImmediatePropagation(); }
      else if (e.key === "ArrowUp") { if (sel <= 0) { hide(); return; } sel -= 1; paint(); e.preventDefault(); e.stopImmediatePropagation(); }
      else if ((e.key === "Enter" || e.key === "Tab") && sel >= 0) { e.preventDefault(); e.stopImmediatePropagation(); pick(sel); }
      else if (e.key === "Escape") { hide(); }
    }, true);
    $("#searchForm").addEventListener("submit", () => { if (q.value.trim().length >= 3) remember(q.value.trim()); hide(); });
    return { remember, hide };
  })();

  /* ================= STATUS BAR, MOTION, SCROLL ================= */
  function toggleMotion(force) {
    motion = typeof force === "boolean" ? force : !motion;
    localStorage.setItem("kosh-motion", motion ? "on" : "off");
    html.dataset.motion = motion ? "on" : "off";
    $("#sbMotion").textContent = motion ? "Motion on" : "Motion off";
    if (motion) Sky.start(); else Sky.redraw();
    toast(motion ? "Sky moving" : "Sky paused");
  }
  function status() {
    const st = S.status;
    const live = $("#sbLive");
    if (!st) return;
    const ok = st.state === "ready" && !st.missing;
    live.textContent = ok ? "● Live index" : st.state === "building" ? "◌ Indexing…" : "● Offline";
    live.classList.toggle("off", !ok);
    $("#sbDocs").textContent = st.docs !== undefined ? `${nf(st.docs)} docs · ${shortRoot(st.root || "")}` : "";
    if (ok && D.gen !== st.generation && !document.body.classList.contains("searching")) renderObservatory();
  }
  function clock() { const d = new Date(); $("#sbClock").textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) + " " + (Intl.DateTimeFormat().resolvedOptions().timeZone === "Asia/Calcutta" || Intl.DateTimeFormat().resolvedOptions().timeZone === "Asia/Kolkata" ? "IST" : ""); }
  function searched(res) {
    $("#sbLast").textContent = `last search ${res.took_ms} ms · ${nf(res.total)} hit${res.total === 1 ? "" : "s"}`;
  }
  function onScroll() {
    const max = document.documentElement.scrollHeight - innerHeight;
    $("#scrollLine").style.width = (max > 0 ? (scrollY / max) * 100 : 0) + "%";
    let cur = null;
    for (const id of ["obs", "bench", "pipe", "proof"]) { const n = document.getElementById(id); if (n && n.getBoundingClientRect().top < innerHeight * 0.4) cur = id; }
    document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + cur));
    const cue = $("#scrollCue"); if (cue) cue.classList.toggle("gone", scrollY > 80);
    document.body.classList.toggle("deep", scrollY > innerHeight * 0.55);
    if (!motion) Sky.redraw();
  }

  function init() {
    html.dataset.motion = motion ? "on" : "off";
    $("#sbMotion").textContent = motion ? "Motion on" : "Motion off";
    $("#sbMotion").onclick = () => toggleMotion();
    $("#sbLook").onclick = () => cycleLook();
    $("#sbKeys").onclick = () => $("#helpDlg").showModal();
    $("#cmdBtn").onclick = () => Cmd.open();
    document.querySelectorAll("[data-nav]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); jump(a.getAttribute("href")); }));
    $("#scrollCue").addEventListener("click", (e) => { e.preventDefault(); jump("#obs"); });
    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (!isNight()) { /* works in every look */ } Cmd.open(); }
    }, true);
    $("#q").addEventListener("input", () => Sky.setQuery($("#q").value));
    $("#searchForm").addEventListener("submit", () => Sky.boost());
    Sky.setQuery($("#q").value);
    addEventListener("scroll", onScroll, { passive: true });
    // pointer light: panels and results get a soft glow where the pointer is
    document.addEventListener("pointermove", (e) => {
      const t = e.target.closest && e.target.closest(".panel, .result, .answer, .b-stat, .b-file, .b-group");
      if (!t) return;
      const r = t.getBoundingClientRect();
      t.style.setProperty("--mx", (e.clientX - r.left) + "px"); t.style.setProperty("--my", (e.clientY - r.top) + "px");
    }, { passive: true });
    new MutationObserver(() => { if (!document.body.classList.contains("searching")) renderObservatory(); $("#sky").style.opacity = document.body.classList.contains("searching") ? ".4" : "1"; })
      .observe(document.body, { attributes: true, attributeFilter: ["class"] });
    new MutationObserver(() => { if (isNight()) { Sky.start(); renderObservatory(); } }).observe(html, { attributes: true, attributeFilter: ["data-skin"] });
    $("#sky").style.transition = "opacity .8s";
    setInterval(status, 1000); setInterval(clock, 1000); clock();
    Sky.build([]); Sky.start();
  }
  init();
  return { searched, renderObservatory, open: () => Cmd.open() };
})();
