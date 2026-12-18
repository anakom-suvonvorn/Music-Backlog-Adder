// Interactive widgets shared by several guide pages. Each takes a container element and data
// from docs/guide/data/*.js. The few formulas copied here from the app (peak picking, the picker's
// odds) are checked against the app's own numbers where the data allows, and say so on the page.
(function () {
  "use strict";
  const G = (window.GUIDE = window.GUIDE || {});
  const W = (G.widgets = {});
  const h = (...a) => G.h(...a);

  // ------------------------------------------------------------------ canvas helpers
  function canvas(el, height) {
    const c = h("canvas", { class: "plot" });
    el.append(c);
    const fit = () => {
      const dpr = window.devicePixelRatio || 1;
      // The canvas's own displayed width (its container's minus padding), so pixels are 1:1.
      const w = Math.max(280, Math.round(c.getBoundingClientRect().width) || el.clientWidth);
      c.width = Math.round(w * dpr);
      c.height = Math.round(height * dpr);
      c.style.height = height + "px";
      const ctx = c.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return { ctx, w, h: height };
    };
    return { c, fit };
  }
  const col = (name) => G.css(name) || "#888";
  // Redraw whenever the widget's box changes size (including when the guide's frame is built
  // around it after the first draw, and when a hidden tab becomes visible).
  function watch(el, draw) {
    let last = -1;
    const run = () => { if (el.clientWidth !== last) { last = el.clientWidth; draw(); } };
    if ("ResizeObserver" in window) new ResizeObserver(run).observe(el);
    window.addEventListener("resize", run);
    document.addEventListener("visibilitychange", run);
    G.ready(run);
  }
  // Perceptual dark-to-bright ramp (close to "magma") for spectrogram cells.
  const RAMP = [[0, 0, 4], [28, 16, 68], [79, 18, 123], [129, 37, 129], [181, 54, 122], [229, 80, 100], [251, 135, 97], [254, 194, 135], [252, 253, 191]];
  function ramp(v) {
    const x = Math.max(0, Math.min(1, v)) * (RAMP.length - 1);
    const i = Math.min(RAMP.length - 2, Math.floor(x)), f = x - i;
    return RAMP[i].map((a, k) => Math.round(a + (RAMP[i + 1][k] - a) * f));
  }
  const SONG = ["#3b82f6", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899", "#84cc16", "#f97316", "#64748b"];
  W.songColor = (n) => SONG[(n - 1) % SONG.length];

  // The app's peak picking (signals.peaks): local maxima >= thr, strongest kept when two are
  // closer than 3 s. A line-for-line copy.
  W.peaks = function (probs, thr, stepS, minGapS = 3) {
    const idx = [];
    for (let i = 1; i < probs.length - 1; i++) if (probs[i] >= thr && probs[i] >= probs[i - 1] && probs[i] >= probs[i + 1]) idx.push(i);
    idx.sort((a, b) => probs[b] - probs[a]);
    const kept = [], gap = minGapS / stepS;
    for (const i of idx) if (kept.every((k) => Math.abs(i - k) >= gap)) kept.push(i);
    return kept.sort((a, b) => a - b).map((k) => k * stepS);
  };

  // ------------------------------------------------------------------ spectrogram viewer
  // ex: one entry of GUIDE.detector.examples. opts: {threshold, gapThreshold, show: {...}}
  W.spectro = function (el, examples, opts = {}) {
    if (!examples || !examples.length) { el.append(h("p", { class: "muted" }, "No example data. Run scripts/build_guide_data.py.")); return; }
    let ex = examples[0];
    let thr = opts.threshold ?? 0.5;
    const show = Object.assign({ truth: true, cuts: true, nomusic: true, curve: true }, opts.show || {});
    const bar = h("div", { class: "controls" });
    if (examples.length > 1) {
      const sel = h("select", { "aria-label": "Example video" }, ...examples.map((e, i) => h("option", { value: i }, `#${e.id}: ${e.caption}`)));
      sel.onchange = () => { ex = examples[+sel.value]; draw(); };
      bar.append(h("label", {}, "Video ", sel));
    }
    const out = h("output", {}, thr.toFixed(2));
    const slider = h("input", { type: "range", min: "0.05", max: "0.95", step: "0.01", value: thr, "aria-label": "Peak threshold" });
    slider.oninput = () => { thr = +slider.value; out.textContent = thr.toFixed(2); draw(); };
    if (opts.slider !== false) bar.append(h("label", {}, "Peak threshold ", slider, out));
    for (const [k, label] of [["truth", "your marks"], ["cuts", "predicted cuts"], ["nomusic", "no-music chance"]]) {
      if (opts.toggles === false) break;
      const cb = h("input", { type: "checkbox" });
      cb.checked = show[k];
      cb.onchange = () => { show[k] = cb.checked; draw(); };
      bar.append(h("label", {}, cb, label));
    }
    el.append(bar);
    const box = h("div", { style: "position:relative" });
    el.append(box);
    const cv = canvas(box, opts.height || 330);
    const tip = h("div", { class: "small", style: "min-height:1.6em;margin-top:6px;font-family:var(--mono)" });
    const score = h("div", { class: "small", style: "margin-top:4px" });
    el.append(tip, score, h("div", { class: "legend", html:
      `<span><i class="box" style="background:${SONG[0]}"></i>song sections you marked (gaps hatched)</span>` +
      `<span><i style="background:${col("--c-det")}"></i>change chance every 0.256 s</span>` +
      `<span><i style="background:#ff9f1c"></i>predicted cut (peak above the threshold)</span>` +
      `<span><i style="background:${col("--c-bg")}"></i>no-music chance per second</span>` }));
    let img = null, imgFor = null;
    function spectImage() {
      if (imgFor === ex) return img;
      const { cols, bands, b64 } = ex.mel;
      const raw = atob(b64);
      const off = document.createElement("canvas");
      off.width = cols; off.height = bands;
      const id = off.getContext("2d").createImageData(cols, bands);
      for (let b = 0; b < bands; b++) for (let c = 0; c < cols; c++) {
        const v = raw.charCodeAt(b * cols + c) / 255;
        const [r, g, bl] = ramp(v);
        const p = ((bands - 1 - b) * cols + c) * 4; // low pitch at the bottom
        id.data[p] = r; id.data[p + 1] = g; id.data[p + 2] = bl; id.data[p + 3] = 255;
      }
      off.getContext("2d").putImageData(id, 0, 0);
      img = off; imgFor = ex;
      return img;
    }
    let geom = null;
    function draw() {
      const { ctx, w, h: H } = cv.fit();
      const L = 44, R = 10, Wd = w - L - R;
      const rows = { truth: [6, 20], spec: [32, 150], nomusic: [190, 32], curve: [232, 70], axis: [H - 16, 16] };
      const T = ex.seconds;
      const x = (t) => L + (t / T) * Wd;
      geom = { L, Wd, T, rows };
      ctx.clearRect(0, 0, w, H);
      ctx.font = "12px " + G.css("--sans");
      ctx.fillStyle = col("--muted");
      ctx.textBaseline = "middle";
      const label = (txt, y) => { ctx.fillStyle = col("--muted"); ctx.textAlign = "right"; ctx.fillText(txt, L - 6, y); };
      // truth band
      label("marks", rows.truth[0] + rows.truth[1] / 2);
      ctx.fillStyle = col("--panel-2");
      ctx.fillRect(L, rows.truth[0], Wd, rows.truth[1]);
      if (show.truth && ex.truth) {
        // hatch = no song marked
        ctx.save();
        ctx.beginPath(); ctx.rect(L, rows.truth[0], Wd, rows.truth[1]); ctx.clip();
        ctx.strokeStyle = col("--line-strong");
        for (let xx = L - 30; xx < L + Wd; xx += 6) { ctx.beginPath(); ctx.moveTo(xx, rows.truth[0] + rows.truth[1]); ctx.lineTo(xx + rows.truth[1], rows.truth[0]); ctx.stroke(); }
        ctx.restore();
        for (const s of ex.truth.sections) {
          ctx.fillStyle = W.songColor(s.song);
          ctx.fillRect(x(s.start), rows.truth[0], Math.max(1, x(Math.min(s.end, T)) - x(s.start)), rows.truth[1]);
          ctx.fillStyle = "#fff"; ctx.textAlign = "left";
          if (x(Math.min(s.end, T)) - x(s.start) > 40) ctx.fillText("song " + s.song, x(s.start) + 5, rows.truth[0] + rows.truth[1] / 2);
        }
      }
      // spectrogram
      label("pitch", rows.spec[0] + rows.spec[1] / 2);
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(spectImage(), L, rows.spec[0], Wd, rows.spec[1]);
      ctx.fillStyle = col("--faint"); ctx.textAlign = "right";
      ctx.fillText("high", L - 6, rows.spec[0] + 7); ctx.fillText("low", L - 6, rows.spec[0] + rows.spec[1] - 7);
      // no-music strip
      label("no music", rows.nomusic[0] + rows.nomusic[1] / 2);
      ctx.fillStyle = col("--panel-2"); ctx.fillRect(L, rows.nomusic[0], Wd, rows.nomusic[1]);
      if (show.nomusic && ex.no_music.length) {
        ctx.fillStyle = col("--c-bg");
        ex.no_music.forEach((v, i) => { const hh = v * rows.nomusic[1]; ctx.fillRect(x(i), rows.nomusic[0] + rows.nomusic[1] - hh, Math.max(1, x(i + 1) - x(i)), hh); });
      }
      // boundary curve
      label("change", rows.curve[0] + rows.curve[1] / 2);
      ctx.fillStyle = col("--panel-2"); ctx.fillRect(L, rows.curve[0], Wd, rows.curve[1]);
      const yc = (v) => rows.curve[0] + rows.curve[1] - v * rows.curve[1];
      ctx.strokeStyle = col("--c-det"); ctx.lineWidth = 1.5; ctx.beginPath();
      ex.boundary.forEach((v, i) => { const xx = x(i * ex.step_s); i ? ctx.lineTo(xx, yc(v)) : ctx.moveTo(xx, yc(v)); });
      ctx.stroke();
      ctx.setLineDash([4, 3]); ctx.strokeStyle = col("--muted"); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(L, yc(thr)); ctx.lineTo(L + Wd, yc(thr)); ctx.stroke(); ctx.setLineDash([]);
      // peaks
      const pk = W.peaks(ex.boundary, thr, ex.step_s).filter((t) => t <= T);
      if (show.cuts) {
        ctx.strokeStyle = "#ff9f1c"; ctx.lineWidth = 2;
        for (const t of pk) { ctx.beginPath(); ctx.moveTo(x(t), rows.spec[0]); ctx.lineTo(x(t), rows.curve[0] + rows.curve[1]); ctx.stroke(); }
      }
      if (show.truth && ex.truth) {
        ctx.fillStyle = col("--fg");
        for (const c of ex.truth.cuts) { if (c > T) continue; ctx.beginPath(); ctx.moveTo(x(c) - 5, rows.spec[0] - 1); ctx.lineTo(x(c) + 5, rows.spec[0] - 1); ctx.lineTo(x(c), rows.spec[0] + 7); ctx.fill(); }
      }
      // axis
      ctx.fillStyle = col("--muted"); ctx.textAlign = "center";
      const stepT = T > 150 ? 30 : T > 60 ? 15 : 10;
      for (let t = 0; t <= T; t += stepT) ctx.fillText(t + "s", x(t), rows.axis[0] + 8);
      // score against your marks (±1.5 s)
      if (ex.truth) {
        const truth = ex.truth.cuts.filter((c) => c <= T);
        const used = new Set();
        let tp = 0;
        for (const c of truth) { const j = pk.findIndex((p, k) => !used.has(k) && Math.abs(p - c) <= 1.5); if (j >= 0) { used.add(j); tp++; } }
        score.innerHTML = `At ${thr.toFixed(2)}: <b>${pk.length}</b> predicted cut${pk.length === 1 ? "" : "s"}. Against your ${truth.length} marked change${truth.length === 1 ? "" : "s"} (▼, ±1.5 s): <b>${tp}</b> found, <b>${pk.length - tp}</b> extra, <b>${truth.length - tp}</b> missed. ` +
          `Whole-video verdict: p_multi <b>${ex.p_multi.toFixed(3)}</b> → ${ex.multi ? "<span class='chip warn'>flagged multi</span>" : "<span class='chip'>not flagged</span>"}; you labelled it <span class="chip">${ex.label}</span>.`;
      }
    }
    cv.c.addEventListener("mousemove", (e) => {
      if (!geom) return;
      const r = cv.c.getBoundingClientRect();
      const t = ((e.clientX - r.left - geom.L) / geom.Wd) * geom.T;
      if (t < 0 || t > geom.T) { tip.textContent = ""; return; }
      const b = ex.boundary[Math.round(t / ex.step_s)];
      const nm = ex.no_music[Math.floor(t)];
      const sec = ex.truth && ex.truth.sections.find((s) => s.start <= t && t < s.end);
      tip.textContent = `${t.toFixed(1)} s · change chance ${b != null ? b.toFixed(2) : "–"} · no-music ${nm != null ? nm.toFixed(2) : "–"} · ${sec ? "you marked song " + sec.song : "no song marked"}`;
    });
    watch(el, draw);
    G.onTheme(draw);
    return { redraw: draw, setThreshold(v) { thr = v; slider.value = v; out.textContent = v.toFixed(2); draw(); } };
  };

  // ------------------------------------------------------------------ precision / recall demo
  W.prDemo = function (el, oof, liveThreshold) {
    if (!oof) { el.append(h("p", { class: "muted" }, "No held-out scores yet: they're written by the next training run (oof_scores.json).")); return; }
    const y = oof.y, s = oof.plain;
    let thr = liveThreshold ?? oof.threshold ?? 0.5;
    const out = h("output", {}, thr.toFixed(3));
    const slider = h("input", { type: "range", min: "0.02", max: "0.98", step: "0.001", value: thr, "aria-label": "Flag threshold" });
    const reset = h("button", { class: "btn", type: "button" }, `Use the live threshold (${(liveThreshold ?? oof.threshold).toFixed(3)})`);
    slider.oninput = () => { thr = +slider.value; out.textContent = thr.toFixed(3); draw(); };
    reset.onclick = () => { thr = liveThreshold ?? oof.threshold; slider.value = thr; out.textContent = thr.toFixed(3); draw(); };
    el.append(h("div", { class: "controls" }, h("label", {}, "Flag a video when p_multi ≥ ", slider, out), reset));
    const cv = canvas(el, 210);
    const stats = h("div", { class: "stat-row" });
    el.append(stats, h("div", { class: "legend", html: `<span><i class="box" style="background:${col("--c-det")}"></i>multi-song videos (${y.filter((v) => v).length})</span><span><i class="box" style="background:${col("--c-resolve")}"></i>single-song videos (${y.filter((v) => !v).length})</span><span>each video scored by a model that never trained on it</span>` }));
    const BINS = 40;
    function draw() {
      const { ctx, w, h: H } = cv.fit();
      const L = 8, R = 8, mid = H / 2, Wd = w - L - R;
      const pos = new Array(BINS).fill(0), neg = new Array(BINS).fill(0);
      s.forEach((v, i) => { const b = Math.min(BINS - 1, Math.floor(v * BINS)); (y[i] ? pos : neg)[b]++; });
      const mx = Math.max(...pos, ...neg, 1);
      ctx.clearRect(0, 0, w, H);
      const bw = Wd / BINS;
      for (let b = 0; b < BINS; b++) {
        const on = (b + 0.5) / BINS >= thr;
        ctx.globalAlpha = on ? 1 : 0.35;
        ctx.fillStyle = col("--c-det");
        const hp = (pos[b] / mx) * (mid - 18);
        ctx.fillRect(L + b * bw + 1, mid - hp, bw - 2, hp);
        ctx.fillStyle = col("--c-resolve");
        const hn = (neg[b] / mx) * (mid - 18);
        ctx.fillRect(L + b * bw + 1, mid, bw - 2, hn);
      }
      ctx.globalAlpha = 1;
      ctx.strokeStyle = col("--fg"); ctx.lineWidth = 2;
      const xt = L + thr * Wd;
      ctx.beginPath(); ctx.moveTo(xt, 6); ctx.lineTo(xt, H - 6); ctx.stroke();
      ctx.font = "12px " + G.css("--sans"); ctx.fillStyle = col("--muted"); ctx.textBaseline = "top";
      ctx.textAlign = "left"; ctx.fillText("score 0", L, H - 14);
      ctx.textAlign = "right"; ctx.fillText("score 1", L + Wd, H - 14);
      ctx.fillText("flagged →", Math.min(L + Wd, xt + 64), 4);
      let tp = 0, fp = 0;
      s.forEach((v, i) => { if (v >= thr) (y[i] ? tp++ : fp++); });
      const P = y.filter((v) => v).length, N = y.length - P;
      stats.innerHTML = "";
      const stat = (v, l) => stats.append(h("div", { class: "stat" }, h("b", {}, v), h("span", {}, l)));
      stat(G.fmt(tp + fp), "videos flagged");
      stat(tp + fp ? G.pct(tp / (tp + fp)) : "–", "precision: flags that are right");
      stat(G.pct(tp / P), "recall: multi videos caught");
      stat(G.pct(fp / N), "singles wrongly flagged");
    }
    watch(el, draw);
    G.onTheme(draw);
  };

  // ------------------------------------------------------------------ picker odds simulator
  // A copy of picker.pool_pick_info over the real pool's numbers (no titles). The page shows
  // how far its result is from the app's own odds at the current settings.
  // The app's picker.pool_pick_info, in the browser. p.model "multiply" (D51, the default):
  // weight = same-song part × already-in part × age part (R ^ position, R = 30 ^ |age|) × sends ^ power.
  // "tiers" (the old way): send-count groups, then the age mix (D30).
  W.pickerOdds = function (items, p) {
    const n = items.length;
    const w = items.map((it) => { let x = 1 + (it[1] - 1) * p.dup; if (it[2]) x *= p.already; return Math.max(x, 1e-9); });
    if (p.model === "multiply") {
      const pos = new Array(n).fill(0);   // -1 newest .. +1 oldest; undated items in the middle
      const ages = items.map((it) => it[3]).filter((a) => a != null);
      if (p.age && ages.length >= 2) {
        if (p.by === "order") {
          const steps = [...new Set(ages)].sort((a, b) => a - b), last = Math.max(steps.length - 1, 1);
          const rank = new Map(steps.map((a, i) => [a, i]));
          items.forEach((it, i) => { if (it[3] != null) pos[i] = 2 * rank.get(it[3]) / last - 1; });
        } else {
          const lo = Math.min(...ages), hi = Math.max(...ages);
          if (hi > lo) items.forEach((it, i) => { if (it[3] != null) pos[i] = 2 * (it[3] - lo) / (hi - lo) - 1; });
        }
      }
      const r = Math.pow(30, Math.min(1, Math.abs(p.age))), sign = p.age > 0 ? 1 : -1;
      const ww = items.map((it, i) => Math.max(w[i] * (p.age ? Math.pow(r, sign * pos[i]) : 1) * Math.pow(Math.max(it[0], 1), p.power), 1e-12));
      const tot = ww.reduce((a, b) => a + b, 0) || 1;
      return ww.map((x) => x / tot);
    }
    const tiers = new Map();
    items.forEach((it, i) => { if (!tiers.has(it[0])) tiers.set(it[0], []); tiers.get(it[0]).push(i); });
    const tv = [...tiers.keys()].sort((a, b) => b - a);
    const tw = tv.map((_, i) => Math.pow(1 - p.step, i));
    const ttot = tw.reduce((a, b) => a + b, 0) || 1;
    const prob = new Array(n).fill(0);
    tv.forEach((v, i) => {
      const ids = tiers.get(v);
      const ws = ids.reduce((a, j) => a + w[j], 0) || 1;
      ids.forEach((j) => (prob[j] = (tw[i] / ttot) * w[j] / ws));
    });
    const share = Math.min(1, Math.abs(p.age));
    const dated = items.map((it, i) => [i, it[3]]).filter(([, a]) => a != null);
    if (share && dated.length >= 2) {
      const t = dated.map(([i, a]) => [i, -a]);
      const lo = Math.min(...t.map((x) => x[1])), hi = Math.max(...t.map((x) => x[1]));
      if (hi > lo) {
        const lean = new Array(n).fill(0);
        t.forEach(([i, v]) => (lean[i] = (p.age > 0 ? hi - v : v - lo) / (hi - lo)));
        const tl = lean.reduce((a, b) => a + b, 0) || 1;
        for (let i = 0; i < n; i++) prob[i] = (1 - share) * prob[i] + share * lean[i] / tl;
      }
    }
    return prob;
  };

  W.pickerSim = function (el, pool) {
    if (!pool || !pool.items.length) { el.append(h("p", { class: "muted" }, "No review pool data.")); return; }
    const it = pool.items;
    const cur = pool.settings;
    const p = { step: +cur.picker_stepdown, dup: +cur.pick_dup_bonus, already: +cur.pick_already_in_factor, age: +cur.pick_age_bias,
                model: cur.pick_model || "multiply", power: +(cur.pick_send_power ?? 1), by: cur.pick_age_by || "time" };
    const live = { ...p };
    const defs = [
      ["power", "pick_send_power", "How much sends count", 0, 3, 0.1, "Multiply model: sends part = sends ^ this. 1 = sent 5 times is 5× as likely; 0 = sends don't matter."],
      ["step", "picker_stepdown", "Rarity step-down", 0, 0.95, 0.05, "Old send-groups model: how much less likely each lower send-count tier is: 0 = all tiers equal, 0.5 = each tier half the one above."],
      ["dup", "pick_dup_bonus", "Duplicate bonus", 0, 3, 0.1, "Extra weight per other pending item that resolves to the same song."],
      ["already", "pick_already_in_factor", "Already-in factor", 0, 1, 0.05, "Weight multiplier when the song is already in one of your playlists (less likely, never zero unless 0)."],
      ["age", "pick_age_bias", "Age slider", -1, 1, 0.05, "−1 = favour newer, 0 = off, +1 = favour older. Multiply model: at full, the favoured end is 900× the other. Old model: the share of picks that follow age."],
    ];
    const ctl = h("div", { class: "controls", style: "flex-direction:column;align-items:stretch;gap:8px" });
    // Which model: the same choice as Preferences → "How Review picks the next item".
    const modelBtns = [["multiply", "Multiply (new)"], ["tiers", "Send groups (old)"]].map(([m, label]) => {
      const b = h("button", { class: "btn", type: "button", onclick: () => { p.model = m; syncModel(); draw(); } }, label);
      b._m = m; return b;
    });
    ctl.append(h("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap" }, h("b", {}, "Model "), h("code", {}, "pick_model"), ...modelBtns));
    for (const [k, key, label, mn, mx, st, help] of defs) {
      const o = h("output", {}, p[k].toFixed(2));
      const r = h("input", { type: "range", min: mn, max: mx, step: st, value: p[k], "aria-label": label });
      r.oninput = () => { p[k] = +r.value; o.textContent = p[k].toFixed(2); draw(); };
      ctl.append(h("label", { title: help, style: "justify-content:space-between;flex-wrap:wrap" }, h("span", { style: "min-width:170px" }, h("b", {}, label), " ", h("code", {}, key)), h("span", { style: "display:inline-flex;gap:8px;align-items:center" }, r, o)));
      r._k = k;
    }
    function syncModel() {   // show only the sliders that matter for the chosen model
      modelBtns.forEach((b) => b.classList.toggle("primary", b._m === p.model));
      ctl.querySelectorAll("input").forEach((r) => {
        const off = (r._k === "power" && p.model !== "multiply") || (r._k === "step" && p.model !== "tiers");
        r.closest("label").style.display = off ? "none" : "";
      });
    }
    const resetBtn = h("button", { class: "btn", type: "button", onclick: () => { Object.assign(p, live); ctl.querySelectorAll("input").forEach((r) => { r.value = p[r._k]; r.nextSibling.textContent = p[r._k].toFixed(2); }); syncModel(); draw(); } }, "Back to your current settings");
    ctl.append(h("div", {}, resetBtn));
    el.append(ctl);
    syncModel();
    const stats = h("div", { class: "stat-row" });
    el.append(stats);
    el.append(h("p", { class: "small muted", style: "margin:6px 0 2px" }, "Share of the next pick going to each send-count tier (bars), and how many items are in it:"));
    const cv = canvas(el, 220);
    const check = h("p", { class: "small muted" });
    el.append(check);
    // Faithfulness check: at the live settings, this copy must reproduce the app's numbers.
    const mine = W.pickerOdds(it, live);
    let maxd = 0;
    mine.forEach((v, i) => (maxd = Math.max(maxd, Math.abs(v - it[i][4]))));
    check.innerHTML = `Check: at your current settings this simulator's odds differ from the app's own (computed by <code>picker.pool_pick_info</code> when the data was generated) by at most <b>${maxd.toExponential(1)}</b> per item, so it's the same formula. ${G.fmt(it.length)} items in the pool.`;
    function draw() {
      const prob = W.pickerOdds(it, p);
      const tiers = new Map();
      it.forEach((x, i) => { const t = tiers.get(x[0]) || { n: 0, p: 0 }; t.n++; t.p += prob[i]; tiers.set(x[0], t); });
      const keys = [...tiers.keys()].sort((a, b) => b - a);
      let avgAge = 0, wsum = 0;
      it.forEach((x, i) => { if (x[3] != null) { avgAge += prob[i] * x[3]; wsum += prob[i]; } });
      const top = Math.max(...prob);
      const zero = prob.filter((v) => v <= 1e-12).length;
      const once = tiers.get(1) ? tiers.get(1).p : 0;
      stats.innerHTML = "";
      const stat = (v, l) => stats.append(h("div", { class: "stat" }, h("b", {}, v), h("span", {}, l)));
      stat(G.pct(once, 1), "chance the next item is one you sent once");
      stat(G.pct(1 - once, 1), "chance it's one you re-sent");
      stat(wsum ? Math.round(avgAge / wsum) + " days" : "–", "average age of a pick (before your newest item)");
      stat(G.pct(top, 2), "chance of the single most likely item");
      if (zero) stat(G.fmt(zero), "items with no chance at all (the newest, with the age slider at full)");
      const { ctx, w, h: H } = cv.fit();
      ctx.clearRect(0, 0, w, H);
      const L = 6, B = 34, Wd = w - L * 2, bw = Wd / keys.length;
      const mx = Math.max(...keys.map((k) => tiers.get(k).p));
      ctx.font = "11.5px " + G.css("--sans"); ctx.textAlign = "center";
      keys.forEach((k, i) => {
        const t = tiers.get(k);
        const hh = (t.p / mx) * (H - B - 18);
        ctx.fillStyle = col("--c-review");
        ctx.fillRect(L + i * bw + 2, H - B - hh, bw - 4, hh);
        ctx.fillStyle = col("--fg");
        ctx.fillText((t.p * 100).toFixed(t.p < 0.1 ? 1 : 0) + "%", L + i * bw + bw / 2, H - B - hh - 8);
        ctx.fillStyle = col("--muted");
        ctx.fillText(k + "×", L + i * bw + bw / 2, H - B + 10);
        ctx.fillText(t.n, L + i * bw + bw / 2, H - B + 24);
      });
    }
    watch(el, draw);
    G.onTheme(draw);
  };

  // ------------------------------------------------------------------ searchable table
  // cols: [{key, label, num, render(row) -> html}], rows: [...]
  W.table = function (el, cols, rows, opts = {}) {
    const input = h("input", { type: "search", placeholder: opts.placeholder || "Filter…", "aria-label": "Filter the table" });
    const count = h("span", { class: "small muted" });
    if (opts.search !== false) el.append(h("div", { class: "controls" }, input, count));
    const wrap = h("div", { class: "tablewrap" });
    const table = h("table", {});
    table.append(h("thead", {}, h("tr", {}, ...cols.map((c) => h("th", { class: c.num ? "num" : "" }, c.label)))));
    const tb = h("tbody", {});
    table.append(tb);
    wrap.append(table);
    el.append(wrap);
    const text = rows.map((r) => cols.map((c) => String(c.text ? c.text(r) : r[c.key] ?? "")).join(" ").toLowerCase());
    function draw() {
      const q = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      tb.innerHTML = "";
      let n = 0;
      rows.forEach((r, i) => {
        if (q.length && !q.every((w) => text[i].includes(w))) return;
        n++;
        tb.append(h("tr", {}, ...cols.map((c) => h("td", { class: c.num ? "num" : "", html: c.render ? c.render(r) : G.esc(r[c.key] ?? "") }))));
      });
      count.textContent = `${n} of ${rows.length}`;
    }
    input.addEventListener("input", draw);
    draw();
  };
})();
