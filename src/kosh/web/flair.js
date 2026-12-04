/* Flair: the crafted layer on top of the night sky, and the controls that let you make it yours.
   - Boot: a short terminal-style intro with this index's real numbers and an ASCII wordmark
     (drawn from the app's own serif name, so it follows the product name). Once per session; any key skips.
   - Decode: section headings resolve from block glyphs into words as they scroll in.
   - Pixel icons: 12x12 bitmaps whose pixels assemble on reveal (Workbench tiles and tabs).
   - Finale: an ASCII planet that turns, next to the ASCII wordmark, at the end of the page.
   - Make it yours (","): accent colour, text size, result density, CRT scanlines, sky on/off, intro on/off.
   - Saved searches: star a search; it waits on the home page with a live hit count.
   Uses app.js globals ($, el, api, S, runSearch, toast). */
"use strict";

const Flair = (() => {
  const html = document.documentElement;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const isNight = () => html.dataset.skin === "void";
  const appName = () => (S.meta && S.meta.name) || document.title.split("·")[0].trim() || "search";

  /* ---------------- preferences ---------------- */
  const ACCENTS = { ice: ["#a9bcff", "169,188,255"], mint: ["#8ff0c4", "143,240,196"], rose: ["#ff9ec7", "255,158,199"],
                    violet: ["#c7b0ff", "199,176,255"], paper: ["#f3f2ee", "243,242,238"] };
  const DEFAULTS = { accent: "ice", text: "normal", density: "comfortable", scan: "off", sky: "on", boot: "on" };
  let prefs = Object.assign({}, DEFAULTS);
  try { Object.assign(prefs, JSON.parse(localStorage.getItem("kosh-prefs") || "{}")); } catch (e) { /* private mode */ }
  function apply() {
    const a = ACCENTS[prefs.accent] || ACCENTS.ice;
    html.style.setProperty("--blue", a[0]);
    html.style.setProperty("--glow", `rgba(${a[1]},.55)`);
    window.__acc = a[1];
    html.dataset.text = prefs.text; html.dataset.density = prefs.density;
    html.dataset.scan = prefs.scan; html.dataset.sky = prefs.sky;
  }
  function save() { try { localStorage.setItem("kosh-prefs", JSON.stringify(prefs)); } catch (e) { /* private mode */ } apply(); }
  apply();

  /* ---------------- ASCII from the real wordmark ---------------- */
  const RAMP = " .,:;-=+*#%@";
  function asciiWord(text, cols) {
    const c = document.createElement("canvas"), x = c.getContext("2d");
    const fs = 64; x.font = `400 ${fs}px "Bodoni 72", Didot, "Bodoni Moda", serif`;
    const w = Math.ceil(x.measureText(text).width) + 8, h = Math.ceil(fs * 1.15);
    c.width = w; c.height = h; x.font = `400 ${fs}px "Bodoni 72", Didot, "Bodoni Moda", serif`;
    x.fillStyle = "#fff"; x.textBaseline = "alphabetic"; x.fillText(text, 4, fs * 0.92);
    const data = x.getImageData(0, 0, w, h).data;
    const cw = w / cols, ch = cw * 2.05, rows = Math.max(1, Math.round(h / ch));
    const out = [];
    for (let r = 0; r < rows; r++) {
      let line = "";
      for (let k = 0; k < cols; k++) {
        let sum = 0, n = 0;
        for (let yy = Math.floor(r * ch); yy < Math.min(h, (r + 1) * ch); yy += 2)
          for (let xx = Math.floor(k * cw); xx < Math.min(w, (k + 1) * cw); xx += 2) { sum += data[(yy * w + xx) * 4 + 3]; n++; }
        const v = n ? sum / n / 255 : 0;
        line += RAMP[Math.min(RAMP.length - 1, Math.floor(v * (RAMP.length - 0.01)))];
      }
      out.push(line.replace(/\s+$/, ""));
    }
    while (out.length && !out[0].trim()) out.shift();
    while (out.length && !out[out.length - 1].trim()) out.pop();
    return out;
  }

  /* ---------------- boot ---------------- */
  async function boot() {
    if (prefs.boot !== "on" || reduce || !isNight() || sessionStorage.getItem("kosh-booted") || new URLSearchParams(location.search).get("q")) return;
    sessionStorage.setItem("kosh-booted", "1");
    const ov = el("div", "boot"); ov.setAttribute("aria-hidden", "true");
    const pre = el("pre", "boot-art"); const log = el("div", "boot-log"); const bar = el("div", "boot-bar"); const fill = el("i"); bar.appendChild(fill);
    ov.append(pre, log, bar, el("div", "boot-skip", "any key to skip"));
    document.body.appendChild(ov);
    let done = false;
    const finish = () => { if (done) return; done = true; ov.classList.add("out"); setTimeout(() => ov.remove(), 700); removeEventListener("keydown", finish, true); };
    addEventListener("keydown", finish, true); ov.addEventListener("click", finish);
    const art = asciiWord(appName(), Math.min(72, Math.floor(innerWidth / 11)));
    pre.textContent = art.map((l) => l.replace(/[^ ]/g, " ")).join("\n");
    // the wordmark resolves line by line out of noise
    const t0 = performance.now();
    const paint = (now) => {
      if (done) return;
      const p = Math.min(1, (now - t0) / 900);
      pre.textContent = art.map((l, r) => [...l].map((ch, i) => {
        if (ch === " ") return " ";
        const reveal = (i / l.length + r / art.length) / 2;
        return reveal < p ? ch : (Math.random() < 0.5 ? RAMP[1 + Math.floor(Math.random() * (RAMP.length - 1))] : " ");
      }).join("")).join("\n");
      fill.style.width = p * 60 + "%";
      if (p < 1) requestAnimationFrame(paint);
    };
    requestAnimationFrame(paint);
    let st = null;
    try { st = await api("/api/stats"); } catch (e) { /* the app still loads */ }
    const lines = st ? [
      `mounting ${st.root.replace(/^\/Users\/[^/]+/, "~")}`,
      `${st.files.toLocaleString()} files read, ${st.docs.toLocaleString()} documents, ${st.terms.toLocaleString()} words indexed`,
      `ranker ${st.ranker} · index generation ${st.generation}`,
      "0 bytes uploaded. Nothing leaves this computer.",
    ] : ["starting the local index", "0 bytes uploaded. Nothing leaves this computer."];
    for (let i = 0; i < lines.length && !done; i++) {
      await new Promise((r) => setTimeout(r, 230));
      const row = el("div", "boot-line"); row.appendChild(el("b", "", i === lines.length - 1 ? "✓" : ">")); row.appendChild(document.createTextNode(" " + lines[i]));
      log.appendChild(row); fill.style.width = 60 + ((i + 1) / lines.length) * 40 + "%";
    }
    setTimeout(finish, 650);
  }

  /* ---------------- decode headings ---------------- */
  const GLYPHS = "▖▘▝▗▚▞▙▟░▒▓█";
  function decode(node) {
    if (node.dataset.decoded || reduce) return;
    node.dataset.decoded = "1";
    const text = node.textContent; node.setAttribute("aria-label", text);
    const t0 = performance.now(), dur = 900;
    const step = (now) => {
      const p = Math.min(1, (now - t0) / dur);
      node.textContent = [...text].map((ch, i) => (ch === " " || i / text.length < p * 1.15 - 0.15) ? ch : GLYPHS[(Math.random() * GLYPHS.length) | 0]).join("");
      if (p < 1) requestAnimationFrame(step); else node.textContent = text;
    };
    requestAnimationFrame(step);
  }
  new MutationObserver((ms) => { for (const m of ms) if (m.target.classList && m.target.classList.contains("in")) { const h = m.target.querySelector(".o-head h2"); if (h) decode(h); } })
    .observe(document.body, { subtree: true, attributes: true, attributeFilter: ["class"] });

  /* ---------------- pixel icons ---------------- */
  const PIX = {
    answers: ["..########..", ".#........#.", "#..........#", "#.###.####.#", "#..........#", "#.#####.##.#", "#..........#", ".#........#.", "..###..###..", "....#.#.....", ".....#......"],
    privacy: ["....####....", "...#....#...", "..#......#..", "..#......#..", ".##########.", ".#........#.", ".#...##...#.", ".#...##...#.", ".#....#...#.", ".#........#.", ".##########."],
    versions: ["....#######.", "....#.....#.", "..#######.#.", "..#.....#.#.", "#######.#.#.", "#.....#.#.#.", "#.###.#.#.#.", "#.....#.###.", "#.###.#.#...", "#.....###...", "#######....."],
    lost: ["...####.....", "..#....#....", ".#..##..#...", ".#.#..#.#...", ".#..##..#...", "..#....#....", "...####.#...", "........#...", ".........#..", "..........#.", "...........#"],
    dates: ["..#....#....", "############", "#..........#", "############", "#.##.##.##.#", "#.##.##.##.#", "#..........#", "#.##.##.##.#", "#.##.##.##.#", "#..........#", "############"],
  };
  function pixel(name, size) {
    const rows = PIX[name]; if (!rows) return document.createTextNode("");
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", `0 0 12 ${rows.length}`); s.setAttribute("class", "pix"); s.setAttribute("aria-hidden", "true");
    s.style.width = (size || 22) + "px"; s.style.height = (size || 22) * rows.length / 12 + "px";
    let k = 0;
    rows.forEach((r, y) => [...r].forEach((c, x) => {
      if (c !== "#") return;
      const p = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      p.setAttribute("x", x); p.setAttribute("y", y); p.setAttribute("width", 1); p.setAttribute("height", 1);
      p.style.animationDelay = (((x * 7 + y * 13 + k++ * 5) % 23) * 28) + "ms";
      s.appendChild(p);
    }));
    return s;
  }
  function decorateBench() {
    document.querySelectorAll("#benchDlg [data-btab]").forEach((b) => {
      if (b.querySelector(".pix")) return;
      b.prepend(pixel({ privacy: "privacy", versions: "versions", dates: "dates" }[b.dataset.btab], 12));
    });
  }
  decorateBench();

  /* ---------------- finale: ASCII planet + wordmark ---------------- */
  function finale() {
    const host = $("#observatory"); if (!host || $("#finale")) return;
    const sec = el("section", "o-sec finale"); sec.id = "finale"; sec.setAttribute("data-reveal", "");
    const wrap = el("div", "fin-wrap");
    const planet = el("pre", "fin-planet"); planet.setAttribute("aria-hidden", "true");
    const right = el("div", "fin-right");
    const word = el("pre", "fin-word"); word.setAttribute("aria-label", appName());
    const facts = el("div", "fin-facts");
    right.append(word, facts);
    wrap.append(planet, right);
    sec.appendChild(wrap);
    host.appendChild(sec);
    word.textContent = asciiWord(appName(), 58).join("\n");
    api("/api/stats").then((st) => {
      facts.textContent = "";
      for (const [b, l] of [[st.docs.toLocaleString(), "documents"], [st.terms.toLocaleString(), "words indexed"], ["0", "bytes uploaded"], ["100%", "on this laptop"]]) {
        const d = el("div"); d.appendChild(el("b", "", b)); d.appendChild(el("span", "", l)); facts.appendChild(d);
      }
    }).catch(() => {});
    // a turning planet with a ring, shaded with the same ramp as the wordmark
    const W = 64, H = 30;
    let a = 0, raf = 0, visible = false;
    const draw = () => {
      const g = Array.from({ length: H }, () => Array(W).fill(" "));
      const z = Array.from({ length: H }, () => Array(W).fill(-9));
      const R = 11.5, cx = W / 2, cy = H / 2;
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
        const dx = (x - cx) / 2, dy = y - cy, d = dx * dx + dy * dy;
        if (d > R * R) continue;
        const nz = Math.sqrt(R * R - d) / R, nx = dx / R, ny = dy / R;
        const lon = Math.atan2(nx, nz) + a, lat = Math.asin(ny);
        const band = 0.55 + 0.45 * Math.sin(lat * 7 + Math.sin(lon * 2) * 0.8);
        const light = Math.max(0, nx * -0.55 + ny * -0.35 + nz * 0.76);
        const v = Math.min(1, light * (0.55 + 0.45 * band));
        g[y][x] = RAMP[Math.max(1, Math.floor(v * (RAMP.length - 1)))]; z[y][x] = nz;
      }
      for (let t = 0; t < 360; t += 1.2) {
        const th = (t * Math.PI) / 180, rr = 20 + (t % 6 < 3 ? 0 : 1.6);
        const x = Math.round(cx + Math.cos(th) * rr * 2 * 0.98), y = Math.round(cy + Math.sin(th) * rr * 0.28 - Math.cos(th) * 1.4);
        if (x < 0 || x >= W || y < 0 || y >= H) continue;
        const front = Math.sin(th) > 0;
        if (front || z[y][x] === -9) g[y][x] = front ? (t % 6 < 3 ? "=" : "-") : (t % 6 < 3 ? "-" : ".");
      }
      planet.textContent = g.map((r) => r.join("")).join("\n");
      a += 0.035;
      if (visible && !reduce && html.dataset.motion !== "off") raf = requestAnimationFrame(() => setTimeout(draw, 45));
    };
    new IntersectionObserver(([e]) => { visible = e.isIntersecting; cancelAnimationFrame(raf); if (visible) draw(); }).observe(sec);
    draw();
    // the wordmark shimmers: a few characters swap to a neighbour on the ramp
    const base = word.textContent;
    setInterval(() => {
      if (!visible || reduce) return;
      word.textContent = [...base].map((ch) => { const i = RAMP.indexOf(ch); return i > 1 && Math.random() < 0.035 ? RAMP[Math.max(1, i - 1 - ((Math.random() * 2) | 0))] : ch; }).join("");
    }, 120);
  }

  /* ---------------- saved searches ---------------- */
  const saved = () => { try { return JSON.parse(localStorage.getItem("kosh-saved") || "[]"); } catch (e) { return []; } };
  function setSaved(list) { try { localStorage.setItem("kosh-saved", JSON.stringify(list.slice(0, 12))); } catch (e) { /* private mode */ } paintSave(); renderSaved(); }
  const saveBtn = el("button", "save-btn"); saveBtn.type = "button";
  const form = $("#searchForm"); const submit = form.querySelector("button[type=submit], .search-btn");
  form.insertBefore(saveBtn, submit || null);
  function paintSave() {
    const q = ($("#q").value || "").trim(); const on = q && saved().includes(q);
    saveBtn.textContent = on ? "★" : "☆"; saveBtn.title = on ? "Remove from saved searches" : "Save this search (it waits on the home page)";
    saveBtn.setAttribute("aria-pressed", String(!!on)); saveBtn.hidden = !q;
  }
  saveBtn.onclick = () => {
    const q = ($("#q").value || "").trim(); if (!q) return;
    const list = saved();
    if (list.includes(q)) { setSaved(list.filter((x) => x !== q)); toast(`Removed “${q}” from saved searches`); }
    else { list.unshift(q); setSaved(list); toast(`Saved “${q}”. It waits on the home page with a live count.`); }
  };
  $("#q").addEventListener("input", paintSave);
  async function renderSaved() {
    let row = $("#savedRow");
    if (!row) { row = el("div", "saved-row hud-only"); row.id = "savedRow"; const strip = $("#strip"); if (!strip) return; strip.after(row); }
    const list = saved(); row.textContent = "";
    row.hidden = !list.length;
    if (!list.length) return;
    row.appendChild(el("span", "sv-h", "Saved"));
    for (const q of list) {
      const b = el("button", "sv-chip"); b.type = "button"; b.appendChild(el("span", "", q)); const n = el("b", "", "·"); b.appendChild(n);
      b.onclick = () => { $("#q").value = q; paintSave(); runSearch(true); };
      row.appendChild(b);
      api("/api/search", { q, limit: 1 }).then((r) => { n.textContent = r.total; b.title = `${r.total} matching document${r.total === 1 ? "" : "s"} right now`; }).catch(() => { n.textContent = "?"; });
    }
  }

  /* ---------------- make it yours ---------------- */
  const dlg = el("dialog", "dlg prefs"); dlg.id = "prefsDlg"; dlg.setAttribute("aria-label", "Make it yours");
  document.body.appendChild(dlg);
  const GROUPS = [
    ["accent", "Accent", "The colour of matches, links and the lit constellation.", Object.keys(ACCENTS).map((k) => [k, k[0].toUpperCase() + k.slice(1)])],
    ["text", "Text size", "Results, previews and answers.", [["small", "Small"], ["normal", "Normal"], ["large", "Large"]]],
    ["density", "Results", "How much fits on one screen.", [["comfortable", "Comfortable"], ["compact", "Compact"]]],
    ["sky", "Night sky", "The field of words behind the page.", [["on", "On"], ["off", "Off"]]],
    ["scan", "CRT scanlines", "An old-terminal glow over everything.", [["off", "Off"], ["on", "On"]]],
    ["boot", "Intro", "The short start-up sequence, once per session.", [["on", "On"], ["off", "Off"]]],
  ];
  function renderPrefs() {
    dlg.textContent = "";
    const head = el("div", "viewer-head"); const tt = el("div", "viewer-titles"); tt.appendChild(el("div", "v-title", "Make it yours")); tt.appendChild(el("div", "v-path", "Saved in this browser. Press , to come back."));
    const x = el("button", "icon-btn", "✕"); x.onclick = () => dlg.close(); head.append(tt, x); dlg.appendChild(head);
    const body = el("div", "pf-body");
    for (const [key, label, hint, opts] of GROUPS) {
      const row = el("div", "pf-row");
      const l = el("div", "pf-l"); l.appendChild(el("b", "", label)); l.appendChild(el("span", "", hint)); row.appendChild(l);
      const seg = el("div", "pf-seg" + (key === "accent" ? " sw" : ""));
      for (const [v, name] of opts) {
        const b = el("button", ""); b.type = "button"; b.setAttribute("aria-pressed", String(prefs[key] === v));
        if (key === "accent") { const dot = el("i"); dot.style.background = ACCENTS[v][0]; b.appendChild(dot); }
        b.appendChild(document.createTextNode(name));
        b.onclick = () => { prefs[key] = v; save(); renderPrefs(); if (key === "sky" && typeof Cosmos !== "undefined") Cosmos.renderObservatory(); };
        seg.appendChild(b);
      }
      row.appendChild(seg); body.appendChild(row);
    }
    const reset = el("button", "pf-reset", "Reset to defaults"); reset.type = "button"; reset.onclick = () => { prefs = Object.assign({}, DEFAULTS); save(); renderPrefs(); };
    body.appendChild(reset);
    dlg.appendChild(body);
  }
  function openPrefs() { renderPrefs(); if (!dlg.open) dlg.showModal(); }
  const sbBtn = el("button", "sb-cell sb-btn", "Customize"); sbBtn.id = "sbPrefs"; sbBtn.type = "button"; sbBtn.title = "Make it yours (,)";
  sbBtn.onclick = openPrefs;
  const sbMotion = $("#sbMotion"); if (sbMotion) sbMotion.before(sbBtn);
  document.addEventListener("keydown", (e) => {
    const typing = /INPUT|TEXTAREA|SELECT/.test((document.activeElement || {}).tagName || "");
    if (e.key === "," && !typing && !e.metaKey && !e.ctrlKey && !document.querySelector("dialog[open]")) { e.preventDefault(); openPrefs(); }
  });

  /* ---------------- keys light up in the status bar ---------------- */
  document.addEventListener("keydown", (e) => {
    const typing = /INPUT|TEXTAREA|SELECT/.test((document.activeElement || {}).tagName || "");
    if (typing && e.key !== "Escape") return;
    const k = (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k" ? "⌘K" : e.key.length === 1 ? e.key.toUpperCase() : "";
    if (!k) return;
    document.querySelectorAll(".sb-keys kbd").forEach((n) => { if (n.textContent.trim().toUpperCase() === k) { n.classList.remove("flash"); void n.offsetWidth; n.classList.add("flash"); } });
  }, true);

  /* ---------------- start ---------------- */
  function start() {
    boot();
    const tryFinale = () => { if (S.status && S.status.state === "ready" && $("#observatory")) { finale(); renderSaved(); paintSave(); } else setTimeout(tryFinale, 400); };
    tryFinale();
  }
  start();
  return { pixel, openPrefs, decorateBench };
})();
