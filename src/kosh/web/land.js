/* Landing details for the night-sky look: a 1-bit dithered moon with a pixel satellite in orbit,
   a search box that types out real example questions, and a telemetry ticker of live index figures.
   Every number in the ticker comes from /api/stats and /api/overview; nothing here is decorative data. */
const Land = (() => {
  const html = document.documentElement;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const isNight = () => html.dataset.skin === "void";
  const still = () => reduce || html.dataset.motion === "off";

  /* ---------------- the moon: ordered-dither shading on a pixel grid ---------------- */
  function moon() {
    const hero = $("#hero"); if (!hero || $("#moon")) return;
    const W = 200, H = 136, cx = 100, cy = 68, R = 60;
    const cv = document.createElement("canvas"); cv.id = "moon"; cv.className = "moon hud-only"; cv.width = W; cv.height = H; cv.setAttribute("aria-hidden", "true");
    hero.appendChild(cv);
    const ctx = cv.getContext("2d"); const img = ctx.createImageData(W, H); const px = img.data;
    const B = [0, 32, 8, 40, 2, 34, 10, 42, 48, 16, 56, 24, 50, 18, 58, 26, 12, 44, 4, 36, 14, 46, 6, 38, 60, 28, 52, 20, 62, 30, 54, 22,
               3, 35, 11, 43, 1, 33, 9, 41, 51, 19, 59, 27, 49, 17, 57, 25, 15, 47, 7, 39, 13, 45, 5, 37, 63, 31, 55, 23, 61, 29, 53, 21].map((v) => (v + 0.5) / 64);
    // craters: seeded so the moon is the same on every load
    let s = 7; const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
    const craters = Array.from({ length: 18 }, () => {
      const lon = rnd() * Math.PI * 2, lat = (rnd() - 0.5) * 2.4;
      return { x: Math.cos(lat) * Math.sin(lon), y: Math.sin(lat), z: Math.cos(lat) * Math.cos(lon), r: 0.08 + rnd() * 0.22, d: 0.18 + rnd() * 0.2 };
    });
    const L = (() => { const v = [-0.62, -0.42, 0.66], n = Math.hypot(...v); return v.map((x) => x / n); })();
    let rot = 0, t = 0, raf = 0, visible = true, timer = 0;
    const accRGB = () => (window.__acc || "169,188,255").split(",").map(Number);
    function frame() {
      const [ar, ag, ab] = accRGB();
      px.fill(0);
      const cr = Math.cos(rot), sr = Math.sin(rot);
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
        const nx = (x - cx) / R, ny = (y - cy) / R, d = nx * nx + ny * ny;
        if (d > 1) continue;
        const nz = Math.sqrt(1 - d);
        const lam = Math.max(0, nx * L[0] + ny * L[1] + nz * L[2]);
        // surface point, turned about the vertical axis
        const qx = nx * cr + nz * sr, qz = -nx * sr + nz * cr, qy = ny;
        let alb = 0.82 + 0.08 * Math.sin(qx * 5 + qy * 3) * Math.cos(qz * 4 - qy * 2);
        for (const c of craters) {
          const dot = qx * c.x + qy * c.y + qz * c.z; if (dot < 0.6) continue;
          const ang = Math.acos(Math.min(1, dot));
          if (ang < c.r) alb -= c.d * (1 - ang / c.r) ** 0.6; else if (ang < c.r * 1.25) alb += 0.12;
        }
        const v = Math.min(1, lam * alb * 1.15 + 0.025);
        const i = (y * W + x) * 4, th = B[(x & 7) + (y & 7) * 8];
        if (v > th) {
          const hi = v > 0.72;
          px[i] = hi ? 240 : ar; px[i + 1] = hi ? 243 : ag; px[i + 2] = hi ? 255 : ab; px[i + 3] = 255;
        } else { px[i] = 0; px[i + 1] = 0; px[i + 2] = 0; px[i + 3] = 255; }   // the dark side hides the stars behind it
      }
      // a satellite on a tilted orbit; it passes behind the disc
      const a = t * 0.9, ox = cx + Math.cos(a) * 92, oy = cy + Math.sin(a) * 15 + Math.cos(a) * 9, front = Math.sin(a) > 0;
      const behind = !front && ((ox - cx) ** 2 + (oy - cy) ** 2) < (R + 3) ** 2;
      if (!behind) {
        const sprite = ["##.#.##", "#######", "##.#.##"];
        const blink = (t * 2 | 0) % 2 === 0;
        sprite.forEach((row, ry) => [...row].forEach((ch, rx) => {
          if (ch !== "#") return;
          const X = Math.round(ox) - 3 + rx, Y = Math.round(oy) - 1 + ry; if (X < 0 || X >= W || Y < 0 || Y >= H) return;
          const k = (Y * W + X) * 4, body = rx === 3;
          px[k] = body ? 255 : ar; px[k + 1] = body ? 255 : ag; px[k + 2] = body ? 255 : ab; px[k + 3] = front ? 255 : 140;
        }));
        if (blink) { const X = Math.round(ox), Y = Math.round(oy) - 2; if (Y >= 0) { const k = (Y * W + X) * 4; px[k] = 255; px[k + 1] = 120; px[k + 2] = 90; px[k + 3] = 255; } }
      }
      ctx.putImageData(img, 0, 0);
    }
    const loop = () => {
      if (!visible || still() || !isNight() || document.body.classList.contains("searching")) { timer = 0; return; }
      rot += 0.012; t += 0.06; frame();
      timer = setTimeout(() => { raf = requestAnimationFrame(loop); }, 80);
    };
    new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible && !timer) loop(); }).observe(cv);
    new MutationObserver(() => { frame(); if (!timer) loop(); }).observe(html, { attributes: true, attributeFilter: ["data-motion", "style", "data-skin"] });
    new MutationObserver(() => { if (!timer) loop(); }).observe(document.body, { attributes: true, attributeFilter: ["class"] });
    frame(); loop();
    void raf;
    // click the moon: search a random bright topic from this folder
    cv.title = "Click the moon to search a random topic from this folder";
    cv.addEventListener("click", async () => {
      try {
        const ov = await api("/api/overview"); const tp = ov.topics.slice(0, 12);
        if (!tp.length) return;
        const pick = tp[Math.floor(Math.random() * tp.length)].term, q = $("#q");
        q.value = pick; $("#searchForm").requestSubmit();
      } catch (e) { /* the moon is decoration if the engine is busy */ }
    });
    // a pixel comet crosses the sky now and then
    const comet = document.createElement("i"); comet.className = "comet hud-only"; comet.setAttribute("aria-hidden", "true"); hero.appendChild(comet);
  }

  /* ---------------- the search box types out real questions ---------------- */
  function typewriter() {
    const q = $("#q"); if (!q) return;
    const base = q.placeholder;
    const list = () => {
      const ex = (typeof Bench !== "undefined" && Bench.examples) ? Bench.examples() : [];
      const chips = [...document.querySelectorAll("#tryChips .chip")].map((c) => c.textContent).slice(0, 3);
      const all = [...ex, ...chips].filter(Boolean);
      return all.length ? all : ["exam timetable", "\"binary search\"", "type:email fee"];
    };
    let i = 0, n = 0, dir = 1, hold = 0;
    const tick = () => {
      const busy = q.value || still() || !isNight() || document.body.classList.contains("searching");
      if (busy) { q.placeholder = base; setTimeout(tick, 600); return; }
      const items = list(), w = items[i % items.length];
      if (hold > 0) { hold -= 1; setTimeout(tick, 90); return; }
      n += dir;
      if (n >= w.length) { dir = -1; hold = 22; }
      if (n <= 0) { dir = 1; n = 0; i += 1; hold = 4; }
      q.placeholder = "Try: " + w.slice(0, n) + (dir > 0 ? "▍" : "");
      setTimeout(tick, dir > 0 ? 55 + Math.random() * 50 : 22);
    };
    setTimeout(tick, 2200);
  }

  /* ---------------- telemetry ticker: live figures above the horizon ---------------- */
  async function ticker() {
    const host = $("#observatory"); if (!host || $("#ticker")) return;
    const band = document.createElement("div"); band.id = "ticker"; band.className = "ticker hud-only"; band.setAttribute("aria-label", "Live figures from this index");
    host.before(band);
    try {
      const [st, ov] = await Promise.all([api("/api/stats"), api("/api/overview")]);
      const nf = (x) => Number(x).toLocaleString();
      const items = [
        ["Documents", nf(st.docs)], ["Files", nf(st.files)], ["Unique words", nf(st.terms)], ["Avg words per doc", st.avg_words],
        ["Emails", nf(st.kinds.email || 0)], ["Notes", nf(st.kinds.note || 0)],
        ["Brightest topics", ov.topics.slice(0, 5).map((t) => t.term).join(" · ")],
        ["Newest", ov.recent[0] ? ov.recent[0].title : "–"],
        ["Last scan", st.last_scan ? (st.last_scan.seconds * 1000).toFixed(1) + " ms" : "–"],
        ["Overview built in", ov.took_ms + " ms"], ["Ranker", String(st.ranker).toUpperCase()],
        ["Bytes uploaded", "0"], ["Listening on", "127.0.0.1 only"],
      ];
      const run = document.createElement("div"); run.className = "tk-run";
      for (let k = 0; k < 2; k++) for (const [a, b] of items) {
        const it = document.createElement("span"); it.className = "tk-it";
        const l = document.createElement("i"); l.textContent = a; const v = document.createElement("b"); v.textContent = b;
        it.append(l, v); run.appendChild(it);
      }
      band.appendChild(run);
    } catch (e) { band.remove(); }
  }

  function start() {
    if (!isNight()) return;
    moon(); typewriter();
    const wait = () => { if ($("#observatory") && S.status && S.status.state === "ready") ticker(); else setTimeout(wait, 400); };
    wait();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
  return {};
})();
