// experiments.html, fourth part (owner's notes, 2026-12-07): attention drawn (toy + the real weights of
// the live network's multi-song output and of the fingerprint model), the fingerprint's parts as real
// pictures, the checks and the four mistakes drawn, the 7 numbers on a real video, the threshold sweep,
// and the experiments still running. Real examples: data/fp_examples.js (scripts/guide_fp_examples.py);
// numbers: GUIDE.experiments (thr_sweep, queues, grid, p3_runs, fp_model). Toys say so in their captions.
(function () {
  const P = window.EXPPAGE; if (!P) return;
  const { G, E, S, f3, mean, $ } = P;
  const X = (window.GUIDE || {}).fpExamples;
  const FPM = E.fp_model || {}, P3 = E.p3_runs || {}, GRID = E.grid || [];
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim() || "#888";
  const SONGV = ["--c-det", "--c-resolve", "--c-review", "--c-sources", "--c-multi", "--c-web", "--c-yt"];
  const songv = (k) => SONGV[(k - 1) % SONGV.length];
  const pc = (v, d = 0) => (v == null || isNaN(v) ? "–" : (v * 100).toFixed(d) + "%");
  const sig = (z) => 1 / (1 + Math.exp(-z));
  const RAMP = [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]];
  const ramp = (v) => { v = Math.max(0, Math.min(1, v)); const x = v * 4, i = Math.min(3, Math.floor(x)), f = x - i, a = RAMP[i], b = RAMP[i + 1]; return `rgb(${a.map((c, k) => Math.round(c + (b[k] - c) * f)).join(",")})`; };
  function heat(ctx, x, y, w, hgt, rows, flip, val) {
    const R = rows.length, C = rows[0].length, cw = w / C, ch = hgt / R;
    for (let r = 0; r < R; r++) for (let c = 0; c < C; c++) {
      ctx.fillStyle = ramp(val ? val(rows[r][c]) : rows[r][c] / 99);
      ctx.fillRect(x + c * cw, flip ? y + hgt - (r + 1) * ch : y + r * ch, cw + 0.6, ch + 0.6);
    }
  }
  function cv(id) {
    const c = $(id); if (!c) return null; const ctx = c.getContext("2d");
    ctx.clearRect(0, 0, c.width, c.height); ctx.font = "12px system-ui, sans-serif"; ctx.textBaseline = "alphabetic"; ctx.lineWidth = 1;
    return ctx;
  }
  const txt = (ctx, s, x, y, o = {}) => { ctx.save(); ctx.fillStyle = o.c || css("--fg"); ctx.font = `${o.b ? "700 " : ""}${o.size || 12}px system-ui, sans-serif`; ctx.textAlign = o.al || "left"; ctx.fillText(s, x, y); ctx.restore(); };
  function seg(id, fn) {
    const el = $(id); if (!el) return;
    el.addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b || !el.contains(b)) return; [...el.querySelectorAll("button")].forEach((x) => x.classList.toggle("on", x === b)); fn(b.dataset.k); });
  }
  const T = (x, y, s, o = {}) => S("text", { x, y, "font-size": o.size || 12, "font-weight": o.b ? 700 : null, "text-anchor": o.al || null, fill: o.c || null, class: o.cls || null }, s);
  // The example video's song changes (between touching sections) and pause edges, for the drawings.
  const V = X && X.video;
  const changes = V ? V.secs.slice(1).map((s, i) => ({ t: (V.secs[i].b + s.a) / 2, kind: s.a - V.secs[i].b >= 3 ? "pause" : "change" })) : [];
  const edges = V ? V.gaps.flatMap(([a, b]) => [a, b]).filter((t) => t > 0.5 && t < V.dur - 0.5) : [];
  const inGap = (t) => V && V.gaps.some(([a, b]) => t >= a && t <= b);

  // ------------------------------------------------------------------ attention: the toy
  (function () {
    const svg = $("att-svg"); if (!svg) return;
    const kinds = ["music", "music", "music", "talk", "talk", "music", "music", "music"];
    const desc = [[0.70, 0.62], [0.62, 0.70], [0.74, 0.55], [0.22, 0.25], [0.30, 0.18], [0.80, 0.78], [0.58, 0.60], [0.68, 0.72]];
    const PRE = { even: [0, 0, 0, 0, 0, 0, 0, 0], one: [0, 0, 0, 0, 0, 3, 0, 0], music: [2, 2, 2, -1, -1, 2, 2, 2] };
    let sc = PRE.even.slice();
    const X0 = 120, DX = 58;
    function draw() {
      svg.innerHTML = "";
      const ex = sc.map((s) => Math.exp(s)), tot = ex.reduce((a, b) => a + b, 0), w = ex.map((e) => e / tot), emax = Math.max(...ex);
      [["Moment", 30], ["Score", 82], ["e^score", 150], ["Weight", 250]].forEach(([l, y]) => svg.append(T(10, y, l, { b: true })));
      kinds.forEach((k, i) => {
        const x = X0 + i * DX;
        svg.append(S("circle", { cx: x, cy: 26, r: 9, fill: `var(${k === "music" ? "--c-det" : "--c-web"})` }));
        svg.append(T(x, 48, k, { al: "middle", size: 10.5, cls: "muted" }));
        svg.append(T(x, 87, String(sc[i]), { al: "middle", size: 14, b: true }));
        const up = S("path", { d: `M${x - 7} 68l7 -9l7 9z`, fill: "var(--accent)", style: "cursor:pointer" }); up.addEventListener("click", () => { sc[i] = Math.min(5, sc[i] + 1); draw(); });
        const dn = S("path", { d: `M${x - 7} 96l7 9l7 -9z`, fill: "var(--accent)", style: "cursor:pointer" }); dn.addEventListener("click", () => { sc[i] = Math.max(-3, sc[i] - 1); draw(); });
        svg.append(up, dn);
        const eh = (ex[i] / emax) * 40; svg.append(S("rect", { x: x - 12, y: 170 - eh, width: 24, height: eh, fill: "var(--line-strong)" }));
        svg.append(T(x, 184, ex[i] < 10 ? ex[i].toFixed(2) : ex[i].toFixed(0), { al: "middle", size: 10.5 }));
        const wh = (w[i] / Math.max(...w)) * 80; svg.append(S("rect", { x: x - 12, y: 300 - wh, width: 24, height: wh, fill: `var(${kinds[i] === "music" ? "--c-det" : "--c-web"})` }));
        svg.append(T(x, 316, pc(w[i]), { al: "middle", size: 11, b: true }));
      });
      svg.append(T(X0 - 20, 205, `total of e^score = ${tot.toFixed(2)}; weight = e^score ÷ total, so the weights add up to 100%`, { size: 11, cls: "muted" }));
      // right: descriptions, weighted average, weighted spread
      const bx = 600, by = 30, bw = 280, bh = 280, px = (v) => bx + v * bw, py = (v) => by + bh - v * bh;
      svg.append(S("rect", { x: bx, y: by, width: bw, height: bh, fill: "none", stroke: "var(--line)" }));
      svg.append(T(bx + 4, by + 14, "each moment's description (2 of its numbers)", { size: 10.5, cls: "muted" }));
      const mu = [0, 1].map((d) => desc.reduce((a, p, i) => a + w[i] * p[d], 0));
      const sd = [0, 1].map((d) => Math.sqrt(desc.reduce((a, p, i) => a + w[i] * (p[d] - mu[d]) ** 2, 0)));
      svg.append(S("rect", { x: px(mu[0] - sd[0]), y: py(mu[1] + sd[1]), width: Math.max(1, sd[0] * 2 * bw), height: Math.max(1, sd[1] * 2 * bh), fill: "none", stroke: "var(--c-multi)", "stroke-dasharray": "5 4", "stroke-width": 1.5 }));
      desc.forEach((p, i) => svg.append(S("circle", { cx: px(p[0]), cy: py(p[1]), r: 3 + w[i] * 26, fill: `var(${kinds[i] === "music" ? "--c-det" : "--c-web"})`, "fill-opacity": 0.55, stroke: "var(--fg)", "stroke-width": 0.6 })));
      svg.append(S("path", { d: `M${px(mu[0]) - 7} ${py(mu[1]) - 7}l14 14M${px(mu[0]) + 7} ${py(mu[1]) - 7}l-14 14`, stroke: "var(--fg)", "stroke-width": 2.5 }));
      svg.append(T(bx + 4, by + bh + 16, `average (✕) = (${mu[0].toFixed(2)}, ${mu[1].toFixed(2)}); spread (box) = ±(${sd[0].toFixed(2)}, ${sd[1].toFixed(2)})`, { size: 10.5 }));
      const talkW = w[3] + w[4];
      $("att-say").innerHTML = sc.every((s) => s === sc[0])
        ? `All scores equal: every moment gets ${pc(w[0], 1)}, which is just a plain average. The 2 talk moments pull the average towards them (they hold ${pc(talkW)} of the weight) and make the spread big.`
        : `Now the talk moments hold ${pc(talkW, 1)} of the weight. The weighted average sits ${talkW < 0.1 ? "among the music moments: the talk barely counts" : talkW > 0.3 ? "between music and talk" : "close to the music moments"}. A score only 1 higher already counts e ≈ 2.7 times as much; 3 higher, e<sup>3</sup> ≈ 20 times.`;
    }
    seg("att-seg", (k) => { sc = PRE[k].slice(); draw(); });
    draw();
  })();

  // ------------------------------------------------------------------ attention: the live network's multi-song output, real
  (function () {
    const svg = $("attc-svg"); if (!svg || !X) { if ($("attc-say")) $("attc-say").textContent = "(example data missing: run scripts/guide_fp_examples.py)"; return; }
    const C = X.clip, x0 = 120, x1 = 880, tx = (t) => x0 + (t / V.dur) * (x1 - x0);
    svg.append(T(10, 32, "Your marks", { b: true, size: 11.5 }));
    V.gaps.forEach(([a, b]) => svg.append(S("rect", { x: tx(a), y: 20, width: tx(b) - tx(a), height: 16, fill: "var(--line)" })));
    V.secs.forEach((s) => { svg.append(S("rect", { x: tx(s.a), y: 20, width: tx(s.b) - tx(s.a), height: 16, fill: `var(${songv(s.song)})` })); svg.append(T((tx(s.a) + tx(s.b)) / 2, 50, `song ${s.song}`, { al: "middle", size: 9.5, cls: "muted" })); });
    const wmax = Math.max(...C.chunks.flatMap((c) => c.w));
    const kept = C.chunks.reduce((b, c, i) => (c.logit > C.chunks[b].logit ? i : b), 0);
    const marks = [...changes.map((c) => c.t), ...edges];
    const stats = [];
    C.chunks.forEach((c, k) => {
      const y0 = 70 + k * 72, base = y0 + 52;
      svg.append(T(10, y0 + 22, `Piece ${k + 1}`, { b: true, size: 11.5 }));
      svg.append(T(10, y0 + 38, `${c.start.toFixed(0)}–${(c.start + C.chunk_s).toFixed(0)} s`, { size: 10.5, cls: "muted" }));
      svg.append(S("line", { x1: tx(c.start), x2: tx(Math.min(V.dur, c.start + C.chunk_s)), y1: base, y2: base, stroke: "var(--line-strong)" }));
      let near = 0, gapw = 0, nearT = 0, gapT = 0;
      c.w.forEach((w, i) => {
        const t = c.start + (i + 0.5) * C.step_s; if (t > V.dur) return;
        const hgt = (w / wmax) * 50;
        svg.append(S("rect", { x: tx(t) - 1, y: base - hgt, width: Math.max(1.2, tx(C.step_s) - tx(0) - 0.4), height: hgt, fill: inGap(t) ? "var(--muted)" : "var(--c-multi)" }));
        const isNear = marks.some((m) => Math.abs(m - t) <= 2);
        if (isNear) { near += w; nearT++; } if (inGap(t)) { gapw += w; gapT++; }
      });
      const n = c.w.length, top = c.w.indexOf(Math.max(...c.w));
      stats.push({ k, near, nearShare: nearT / n, gapw, gapShare: gapT / n, top: c.start + (top + 0.5) * C.step_s, topw: c.w[top], p: sig(c.logit) });
      svg.append(T(x1 + 4 > 860 ? 890 : x1, y0 + 22, `multi-song ${pc(sig(c.logit))}${k === kept ? " ★" : ""}`, { al: "end", size: 11, b: k === kept }));
    });
    marks.forEach((m) => svg.append(S("line", { x1: tx(m), x2: tx(m), y1: 38, y2: 70 + C.chunks.length * 72 - 18, stroke: "var(--fg)", "stroke-opacity": 0.25, "stroke-dasharray": "2 3" })));
    svg.append(T(x0, 292, "Dashed lines: your marked song changes and pause edges. Purple bars: weight in music; grey: weight inside a pause.", { size: 10.5, cls: "muted" }));
    const even = 1 / C.chunks[0].w.length;
    $("attc-say").innerHTML = `<ul>${stats.map((s) => `<li><b>Piece ${s.k + 1}</b> (multi-song chance ${pc(s.p)}${s.k === kept ? ", the highest, so this is the one the app keeps" : ""}): its strongest moment, at ${s.top.toFixed(0)} s, gets ${pc(s.topw, 1)} of the weight, ${(s.topw / even).toFixed(0)} times an even share. The moments within 2 s of a song change or pause edge are ${pc(s.nearShare)} of the piece but get <b>${pc(s.near)}</b> of the weight; the moments inside pauses are ${pc(s.gapShare)} of it and get ${pc(s.gapw)}.</li>`).join("")}</ul>
      <p>So the multi-song output's attention is <b>sharp</b>: a few moments get many times an even share. It has learned to <b>look away from pauses</b> (they get far less than their share of the weight) and to look a bit more than their share at places where the music changes. That suits its question ("is there more than one song in here?"), where talk says nothing and a clear change says a lot. This video changes so often that "within 2 s of a change" already covers about half of it, so the second effect looks smaller here than the first.</p>`;
  })();

  // ------------------------------------------------------------------ attention: the fingerprint model, real slices
  (function () {
    const c = $("attf-cv"); if (!c || !X) return;
    function draw(k) {
      const sl = X.slices[k] || X.slices.music, ctx = cv("attf-cv");
      const x0 = 60, W = 780, n = sl.att.length, t0 = sl.start, tx = (t) => x0 + ((t - t0) / 6) * W;
      heat(ctx, x0, 14, W, 150, sl.mel, true);
      txt(ctx, "pitch", 8, 90, { size: 11, c: css("--muted") });
      const stop = k === "edge" ? V.gaps.map((g) => g[0]).find((a) => a > t0 && a < t0 + 6) : null;
      if (stop != null) { ctx.fillStyle = "rgba(0,0,0,0.35)"; ctx.fillRect(tx(stop), 14, x0 + W - tx(stop), 150); txt(ctx, "song stops: no music from here", tx(stop) + 6, 30, { c: "#fff", b: true }); }
      const even = 1 / n, wmax = Math.max(...sl.att, even * 2.2), base = 280;
      sl.att.forEach((w, i) => { const hgt = (w / wmax) * 95; ctx.fillStyle = css("--c-multi"); ctx.fillRect(x0 + (i / n) * W + 2, base - hgt, W / n - 4, hgt); });
      const ey = base - (even / wmax) * 95; ctx.strokeStyle = css("--fg"); ctx.setLineDash([5, 4]); ctx.beginPath(); ctx.moveTo(x0, ey); ctx.lineTo(x0 + W, ey); ctx.stroke(); ctx.setLineDash([]);
      txt(ctx, `even share ${pc(even, 1)}`, x0 + W + 4, ey + 4, { size: 10.5 });
      txt(ctx, "weight", 8, 240, { size: 11, c: css("--muted") });
      for (let s = 0; s <= 6; s++) txt(ctx, `${(t0 + s).toFixed(0)} s`, x0 + (s / 6) * W, 178, { size: 10, al: "center", c: css("--muted") });
      const mx = Math.max(...sl.att), mn = Math.min(...sl.att);
      let say = `<p>The 23 weights run from ${pc(mn, 1)} to ${pc(mx, 1)}, against an even share of ${pc(even, 1)}: <b>almost even</b>. The highest ones sit at the slice's two ends, which is more about the slice's edges than about the music. `;
      if (stop != null) {
        let wm = 0, tm = 0; sl.att.forEach((w, i) => { if (t0 + ((i + 0.5) / n) * 6 < stop) { wm += w; tm++; } });
        say += `Here the music is ${pc(tm / n)} of the slice and gets ${pc(wm)} of the weight: the attention does <b>not</b> learn to skip the pause.</p>`;
      } else say += "</p>";
      say += `<p>Compare the multi-song output above, where single moments get 15–40 times an even share. The fingerprint model's attention ended up acting as a <b>plain average</b>. That is why talk and silence still got into the fingerprints, and why comparing only <a href="#fp-into">mostly-music slices</a> had to be added outside the model. Teaching it to skip talk is a possible later idea (train with more talk mixed in, or give it the no-music curve).</p>`;
      $("attf-say").innerHTML = say;
    }
    let cur = "music"; seg("attf-seg", (k) => { cur = k; draw(k); }); draw(cur);
  })();

  // ------------------------------------------------------------------ the parts: the real pictures
  (function () {
    const c = $("fpp-cv"); if (!c || !X) return;
    const sl = X.slices.music;
    const SAY = [
      `The real slice: 6 seconds from inside song 7 (${sl.start.toFixed(1)}–${(sl.start + 6).toFixed(1)} s). Low pitches at the bottom. Vertical stripes are notes or drum hits starting; horizontal lines are held tones.`,
      "Block 1's output: 3 of its 32 detector pictures (the 3 that vary most), each now 32 pitch rows × 93 moments. One detector reacts to onsets (vertical stripes), another to held tones.",
      "Block 2: 3 of 64 pictures, 16 × 46. Each detector now combines block 1's patterns, so the pictures get blockier and more abstract.",
      "Block 3: 3 of 128 pictures, 8 × 23. Each of the 23 columns is now about a quarter second.",
      "Block 4: 3 of 128 pictures, only 4 pitch rows × 23 moments. The pitch is squeezed but not thrown away: low, low-middle, high-middle and high are still separate.",
      "The time layers' output: 24 of its 256 numbers (rows) at each of the 23 moments (columns). The highlighted column reads the 3 moments around it in the first layer, and the second layer reads 2 steps further each way, so each output moment has heard about 7 moments, roughly 2 seconds.",
      "Attention: the 23 weights for this slice (the same as in the attention section above). Nearly even, so the next step is close to a plain average.",
      "Average and spread, for the same 24 numbers: each row's 23 values are the dots, the tick is the weighted average, the bar is the weighted spread around it. The model keeps both for all 256 numbers: 512.",
      "The fingerprint: 128 numbers, some positive, some negative, scaled so that their squares add up to 1. This is the point on the ball.",
      "Along the video, a slice every second. A stretch's fingerprint is the average of the slices fully inside it: here song 7's stretch, with the slices that fit inside it highlighted."];
    function draw(sel) {
      const ctx = cv("fpp-cv"); if (!ctx) return;
      const W = 900, Hh = 330;
      if (sel === 0) { heat(ctx, 50, 10, 820, 290, sl.mel, true); txt(ctx, "pitch ↑", 4, 150, { size: 11 }); txt(ctx, "time → (6 s)", 460, 322, { al: "center", size: 11 }); }
      else if (sel >= 1 && sel <= 4) {
        const b = sl.blocks[sel - 1], f = b.shape[1], t = b.shape[2], w = 270, hgt = Math.min(260, Math.max(36, w * f / t * 1.6));
        b.maps.forEach((m, i) => { heat(ctx, 20 + i * 295, 20, w, hgt, m, true); txt(ctx, `detector picture ${i + 1}`, 20 + i * 295, 20 + hgt + 16, { size: 11 }); });
        txt(ctx, `${b.shape[0]} pictures of ${f} pitch rows × ${t} moments; 3 shown`, 20, Hh - 10, { size: 11, c: css("--muted") });
      } else if (sel === 5) {
        heat(ctx, 60, 10, 780, 280, sl.time, false);
        const n = sl.time[0].length, cw = 780 / n, k = 11;
        ctx.strokeStyle = css("--fg"); ctx.lineWidth = 2; ctx.strokeRect(60 + k * cw, 8, cw, 284);
        ctx.setLineDash([4, 3]); ctx.strokeRect(60 + (k - 3) * cw, 6, cw * 7, 288); ctx.setLineDash([]); ctx.lineWidth = 1;
        txt(ctx, "one moment", 60 + (k + 0.5) * cw, 306, { al: "center", size: 11, b: true });
        txt(ctx, "what it has heard (7 moments ≈ 2 s)", 60 + (k + 0.5) * cw, 322, { al: "center", size: 11 });
      } else if (sel === 6) {
        heat(ctx, 60, 10, 780, 150, sl.mel, true);
        const n = sl.att.length, mx = Math.max(...sl.att);
        sl.att.forEach((w, i) => { const hgt = (w / mx) * 120; ctx.fillStyle = css("--c-multi"); ctx.fillRect(60 + (i / n) * 780 + 2, 300 - hgt, 780 / n - 4, hgt); txt(ctx, pc(w, 0), 60 + ((i + 0.5) / n) * 780, 316, { al: "center", size: 9.5 }); });
      } else if (sel === 7) {
        const rows = sl.time, n = rows[0].length, att = sl.att, rh = 300 / rows.length;
        rows.forEach((r, j) => {
          const y = 12 + j * rh + rh / 2, xv = (v) => 80 + (v / 99) * 760;
          const mu = r.reduce((a, v, i) => a + att[i] * v, 0), sd = Math.sqrt(r.reduce((a, v, i) => a + att[i] * (v - mu) ** 2, 0));
          ctx.fillStyle = css("--c-multi"); ctx.globalAlpha = 0.25; ctx.fillRect(xv(mu - sd), y - rh * 0.35, xv(mu + sd) - xv(mu - sd), rh * 0.7); ctx.globalAlpha = 1;
          r.forEach((v) => { ctx.fillStyle = css("--muted"); ctx.fillRect(xv(v) - 1, y - 1, 2.5, 2.5); });
          ctx.fillStyle = css("--fg"); ctx.fillRect(xv(mu) - 1.5, y - rh * 0.45, 3, rh * 0.9);
          if (j % 4 === 0) txt(ctx, `number ${j + 1}`, 4, y + 4, { size: 10, c: css("--muted") });
        });
        void n;
      } else if (sel === 8) {
        const f = sl.fp, n = f.length, mx = Math.max(...f.map(Math.abs)), y0 = 165, bw = 820 / n;
        ctx.strokeStyle = css("--line-strong"); ctx.beginPath(); ctx.moveTo(40, y0); ctx.lineTo(860, y0); ctx.stroke();
        f.forEach((v, i) => { const hgt = (v / mx) * 140; ctx.fillStyle = v >= 0 ? css("--c-det") : css("--c-web"); ctx.fillRect(40 + i * bw + 0.5, hgt >= 0 ? y0 - hgt : y0, bw - 1, Math.abs(hgt)); });
        txt(ctx, `128 numbers; the sum of their squares = ${f.reduce((a, v) => a + v * v, 0).toFixed(3)}`, 40, 322, { size: 11 });
      } else if (sel === 9) {
        const x0 = 40, x1 = 880, tx = (t) => x0 + (t / V.dur) * (x1 - x0), s7 = V.secs[V.secs.length - 1];
        V.gaps.forEach(([a, b]) => { ctx.fillStyle = css("--line"); ctx.fillRect(tx(a), 20, tx(b) - tx(a), 18); });
        V.secs.forEach((s) => { ctx.fillStyle = css(songv(s.song)); ctx.fillRect(tx(s.a), 20, tx(s.b) - tx(s.a), 18); });
        V.centres.forEach((cc, i) => {
          const inside = cc - 3 >= s7.a - 0.5 && cc + 3 <= s7.b + 0.5, y = 60 + (i % 12) * 20;
          ctx.fillStyle = inside ? css("--c-multi") : css("--line-strong"); ctx.globalAlpha = inside ? 0.9 : 0.35; ctx.fillRect(tx(cc - 3), y, tx(6) - tx(0), 12); ctx.globalAlpha = 1;
        });
        const nin = V.centres.filter((cc) => cc - 3 >= s7.a - 0.5 && cc + 3 <= s7.b + 0.5).length;
        txt(ctx, `song 7: ${s7.a.toFixed(1)}–${s7.b.toFixed(1)} s → the average of ${nin} slices`, x1, 318, { al: "end", size: 11, b: true });
        txt(ctx, "Each bar is one 6-second slice (one per second, stacked so the overlaps show).", x0, 318, { size: 11 });
      }
      $("fpp-real").innerHTML = SAY[sel] || "";
    }
    document.addEventListener("fpp-sel", (e) => draw(e.detail));
    draw(0);
  })();

  // ------------------------------------------------------------------ how it's checked, drawn
  (function () {
    const svg = $("fjv-svg"); if (!svg || !X) return;
    const PAIRS = X.pairs, GR = X.groups;
    const TESTS = [["halves", "Halves vs different neighbours"], ["other video", "Same song in another video"], ["across a pause", "Across a pause"], ["touching", "Touching (no pause)"]];
    let step = "groups", test = "other video", meth = "model", picks = [], wins = 0, tries = 0;
    const ctl = $("fjv-ctl");
    const auc = (p, n) => { let s = 0; p.forEach((a) => n.forEach((b) => { s += a > b ? 1 : a === b ? 0.5 : 0; })); return s / (p.length * n.length); };
    function controls() {
      if (step !== "score") { ctl.innerHTML = ""; return; }
      ctl.innerHTML = `<span class="seg" id="fjv-test">${TESTS.map(([k, n]) => `<button type="button" data-k="${k}" class="${k === test ? "on" : ""}">${n}</button>`).join("")}</span>
        <span class="seg" id="fjv-meth"><button type="button" data-k="model" class="${meth === "model" ? "on" : ""}">Fingerprint model</button><button type="button" data-k="base" class="${meth === "base" ? "on" : ""}">No learning</button></span>
        <button class="btn primary" type="button" id="fjv-pick">Pick one pair from each row</button> <button class="btn" type="button" id="fjv-1000">Pick 1,000 times</button>`;
      seg("fjv-test", (k) => { test = k; picks = []; wins = tries = 0; draw(); });
      seg("fjv-meth", (k) => { meth = k; picks = []; wins = tries = 0; draw(); });
      $("fjv-pick").onclick = () => { pick(1); draw(); };
      $("fjv-1000").onclick = () => { pick(1000); draw(); };
    }
    function rows() { const d = PAIRS[test]; return meth === "model" ? [d.same, d.diff] : [d.bsame, d.bdiff]; }
    function pick(n) {
      const [p, q] = rows();
      for (let i = 0; i < n; i++) { const a = Math.floor(Math.random() * p.length), b = Math.floor(Math.random() * q.length); tries++; wins += p[a] > q[b] ? 1 : p[a] === q[b] ? 0.5 : 0; picks = [a, b]; }
    }
    function draw() {
      svg.innerHTML = ""; let say = "";
      if (step === "groups") {
        svg.append(T(20, 24, "Videos that share a song (through Shazam or your marks) are tied together:", { b: true }));
        let x = 30; GR.biggest.forEach((n, g) => {
          for (let i = 0; i < n; i++) { if (i) svg.append(S("line", { x1: x + (i - 1) * 18, x2: x + i * 18, y1: 56, y2: 56, stroke: `var(${SONGV[g % SONGV.length]})`, "stroke-width": 3 })); }
          for (let i = 0; i < n; i++) svg.append(S("circle", { cx: x + i * 18, cy: 56, r: 6, fill: `var(${SONGV[g % SONGV.length]})` }));
          x += n * 18 + 26;
        });
        svg.append(T(x, 60, `… ${GR.groups - GR.alone} such bundles, ${GR.together} videos in all`, { size: 11.5 }));
        svg.append(T(20, 96, `The other ${GR.alone} videos stand alone. Each bundle or lone video goes into one of 5 groups, biggest bundles first, each into the emptiest group:`, { size: 11.5 }));
        GR.per_fold.forEach((n, f) => {
          const bx = 20 + f * 176; svg.append(S("rect", { x: bx, y: 112, width: 164, height: 196, rx: 8, fill: "none", stroke: "var(--line-strong)" }));
          svg.append(T(bx + 82, 130, `Group ${f + 1}: ${n} videos`, { al: "middle", b: true, size: 11.5 }));
          for (let i = 0; i < n; i++) svg.append(S("circle", { cx: bx + 10 + (i % 16) * 9.6, cy: 144 + Math.floor(i / 16) * 13, r: 3, fill: i < 12 ? `var(${SONGV[(i + f) % SONGV.length]})` : "var(--line-strong)" }));
        });
        svg.append(T(20, 330, "Each model learns from 4 groups and is tested on the 5th. A song never sits on both sides, so the model can't pass a test by remembering a song it learned from another video.", { size: 11 }));
        say = `<p>${GR.videos} videos in all. Most stand alone; ${GR.together} share a song with at least one other video and are bundled (the biggest bundle has ${GR.biggest[0]} videos). Without bundling, a song could be learned from video 1 and then "recognised" in video 2 during the test, which would flatter the model.</p>`;
      } else if (step === "tests") {
        const x0 = 74, sc = 12.4, tx = (t) => x0 + t * sc;
        const v1 = [["A", 0, 22, 1], ["B", 22, 26, 2], ["", 26, 32, 0], ["B", 32, 44, 2], ["C", 44, 64, 3]];
        svg.append(T(10, 14, "Teaching example (not a real video).", { b: true, size: 11.5 })); svg.append(T(10, 66, "Video 1", { b: true, size: 11.5 }));
        v1.forEach(([l, a, b, k]) => { svg.append(S("rect", { x: tx(a), y: 50, width: tx(b) - tx(a), height: 24, fill: k ? `var(${SONGV[k - 1]})` : "var(--line)" })); svg.append(T((tx(a) + tx(b)) / 2, 67, l || "talk", { al: "middle", size: 11, b: !!l, c: l ? "#fff" : null })); });
        svg.append(T(10, 136, "Video 2", { b: true, size: 11.5 }));
        [["D", 0, 8, 5], ["A", 8, 30, 1], ["E", 30, 50, 6]].forEach(([l, a, b, k]) => { svg.append(S("rect", { x: tx(a), y: 120, width: tx(b) - tx(a), height: 24, fill: `var(${SONGV[k - 1]})` })); svg.append(T((tx(a) + tx(b)) / 2, 137, l, { al: "middle", size: 11, b: true, c: "#fff" })); });
        const arc = (a, b, y, same, label, up = true) => {
          const xa = tx(a), xb = tx(b), my = up ? y - 18 : y + 18;
          svg.append(S("path", { d: `M${xa} ${y}Q${(xa + xb) / 2} ${my} ${xb} ${y}`, fill: "none", stroke: same ? "var(--ok)" : "var(--bad)", "stroke-width": 2.5 }));
          svg.append(T((xa + xb) / 2, up ? my - 2 : my + 12, label, { al: "middle", size: 10.5, c: same ? "var(--ok)" : "var(--bad)", b: true }));
        };
        arc(5.5, 16.5, 50, true, "halves (same)"); arc(24, 38, 50, true, "across a pause (same)"); arc(38, 54, 50, false, "touching (different)", true);
        arc(20, 24, 74, false, "", false);
        svg.append(T(tx(25), 98, "A | B touching (different)", { size: 10.5, c: "var(--bad)", b: true }));
        svg.append(S("path", { d: `M${tx(12)} 76C${tx(12)} 100 ${tx(19)} 104 ${tx(19)} 120`, fill: "none", stroke: "var(--ok)", "stroke-width": 2.5, "stroke-dasharray": "6 3" }));
        svg.append(T(tx(26), 160, "other video (same): a trusted Shazam slice of A in each video", { size: 10.5, c: "var(--ok)", b: true }));
        // the user's question: a-pause-b vs a-b
        svg.append(T(10, 186, "Your question: A–pause–B and A–B compare exactly the same two stretches. So why two tests?", { b: true }));
        const y2 = 208, x2 = 40, s2 = 10, t2 = (t) => 70 + t * s2;
        svg.append(T(x2 - 30, y2 - 4, "Across a pause:", { size: 11 }));
        [["B", 4, 16, 2], ["", 16, 22, 0], ["C", 22, 36, 3]].forEach(([l, a, b, k]) => svg.append(S("rect", { x: t2(a), y: y2, width: (b - a) * s2, height: 16, fill: k ? `var(${SONGV[k - 1]})` : "var(--line)" })));
        svg.append(T(x2 - 30, y2 + 36, "Touching:", { size: 11 }));
        [["A", 4, 16, 1], ["B", 16, 20, 2], ["C", 20, 36, 3]].forEach(([l, a, b, k]) => svg.append(S("rect", { x: t2(a), y: y2 + 40, width: (b - a) * s2, height: 16, fill: `var(${SONGV[k - 1]})` })));
        svg.append(S("rect", { x: t2(15), y: y2 + 60, width: 6 * s2, height: 10, fill: "none", stroke: "var(--bad)", "stroke-width": 2 }));
        svg.append(T(t2(4), y2 + 84, "a 6-s slice centred on a 4-s stretch reaches into both neighbours", { size: 10.5, c: "var(--bad)" }));
        svg.append(T(520, y2 + 10, "The comparison is identical. What differs is", { size: 11.5 }));
        svg.append(T(520, y2 + 26, "where these pairs come from in your marks:", { size: 11.5 }));
        svg.append(T(520, y2 + 46, "• touching sections are mostly short, quick edits", { size: 11.5 }));
        svg.append(T(520, y2 + 62, "  (3–5 s), too short to hold a 6-s slice;", { size: 11.5 }));
        svg.append(T(520, y2 + 78, "• across a pause, sections tend to be longer.", { size: 11.5 }));
        svg.append(T(520, y2 + 98, "Splitting the tests showed where it struggles:", { size: 11.5, b: true }));
        svg.append(T(520, y2 + 114, "short stretches, not pauses.", { size: 11.5, b: true }));
        say = `<p>Four kinds of pairs: green = same song, red = different songs. A pair is two stretches; each stretch's fingerprint is the average of the slices inside it, and the pair's likeness is how closely the two fingerprints point the same way.</p><p>A real example of the short-stretch problem is in your video above: song 3 (5.8 s) and song 4 (4.0 s) touch at 52.9 s. Neither can hold a whole 6-second slice, so they are fingerprinted from their own audio, repeated (mistake 3 below explains why).</p>`;
      } else if (step === "score") {
        const [p, q] = rows(), xv = (v) => 70 + ((v + 0.6) / 1.6) * 800;
        svg.append(T(10, 24, `${TESTS.find((t) => t[0] === test)[1]}, ${meth === "model" ? "the fingerprint model" : "the no-learning method"}: every real pair's likeness`, { b: true }));
        [-0.5, 0, 0.5, 1].forEach((v) => { svg.append(S("line", { x1: xv(v), x2: xv(v), y1: 40, y2: 250, stroke: "var(--line)" })); svg.append(T(xv(v), 266, v.toFixed(1), { al: "middle", size: 10.5, cls: "muted" })); });
        svg.append(T(470, 284, "likeness (1 = identical, 0 = unrelated)", { al: "middle", size: 10.5, cls: "muted" }));
        const lane = (vals, y, col, label) => {
          svg.append(T(10, y + 4, label, { size: 11, b: true, c: col }));
          vals.forEach((v, i) => svg.append(S("circle", { cx: xv(v), cy: y + ((i * 37) % 23) - 11, r: vals.length > 200 ? 2.2 : 3.2, fill: col, "fill-opacity": 0.55 })));
        };
        lane(p, 90, "var(--ok)", `same (${p.length})`); lane(q, 200, "var(--bad)", `diff. (${q.length})`);
        if (picks.length) {
          const a = p[picks[0]], b = q[picks[1]];
          svg.append(S("circle", { cx: xv(a), cy: 90, r: 8, fill: "none", stroke: "var(--fg)", "stroke-width": 2.5 }));
          svg.append(S("circle", { cx: xv(b), cy: 200, r: 8, fill: "none", stroke: "var(--fg)", "stroke-width": 2.5 }));
          svg.append(S("line", { x1: xv(a), y1: 98, x2: xv(b), y2: 192, stroke: "var(--fg)", "stroke-dasharray": "4 3" }));
          svg.append(T(470, 318, `Last pick: same pair ${a.toFixed(2)} vs different pair ${b.toFixed(2)}: ${a > b ? "the same-song pair is more alike: a win" : a === b ? "a tie (half a win)" : "the different-song pair looks more alike: a loss"}`, { al: "middle", size: 11.5, b: true }));
        }
        const exact = auc(p, q);
        say = `<p><b>The score is a contest.</b> Pick one same-song pair and one different-song pair at random: does the same-song pair look more alike? The score is how often it does, over every possible combination (${p.length} × ${q.length} = ${(p.length * q.length).toLocaleString()} here). 0.5 = a coin flip, 1.0 = always.</p>
          <p>${tries ? `Your picks so far: <b>${pc(wins / tries, 1)}</b> wins out of ${tries.toLocaleString()}. ` : ""}Over every combination: <b>${exact.toFixed(3)}</b> for ${meth === "model" ? "the model" : "the no-learning method"}${meth === "model" ? `; the no-learning method gets ${auc(PAIRS[test].bsame, PAIRS[test].bdiff).toFixed(3)} on exactly the same pairs` : `; the model gets ${auc(PAIRS[test].same, PAIRS[test].diff).toFixed(3)} on exactly the same pairs`}.${test === "touching" || test === "across a pause" ? ` With only ${p.length} same-song pairs, one pair more or less moves this score a lot.` : ""}</p>`;
      } else if (step === "base") {
        const sl = X.slices.music, b = sl.baseline, n = 64;
        svg.append(T(10, 20, "The no-learning method on the same real slice:", { b: true }));
        svg.append(T(10, 38, "1. The sound picture", { size: 11.5 }));
        const img = S("g"); svg.append(img);
        const cw = 200 / sl.mel[0].length, ch = 220 / n;
        for (let r = 0; r < n; r += 2) for (let c = 0; c < sl.mel[0].length; c += 3) img.append(S("rect", { x: 10 + c * cw, y: 50 + (n - 1 - r) * ch - ch, width: cw * 3 + 0.3, height: ch * 2 + 0.3, fill: ramp(sl.mel[r][c] / 99) }));
        const prof = (k, x, label, col) => {
          const v = b.slice(k * n, k * n + n), mx = Math.max(...v.map(Math.abs)) || 1;
          svg.append(T(x, 38, label, { size: 11.5 }));
          v.forEach((val, r) => svg.append(S("rect", { x: x + (val < 0 ? 60 + (val / mx) * 60 : 60), y: 50 + (n - 1 - r) * ch, width: Math.abs(val / mx) * 60, height: ch * 0.85, fill: col })));
          svg.append(S("line", { x1: x + 60, x2: x + 60, y1: 50, y2: 270, stroke: "var(--line-strong)" }));
        };
        prof(0, 230, "2. average per row", "var(--c-det)"); prof(1, 370, "3. spread per row", "var(--c-review)"); prof(2, 510, "4. change per row", "var(--c-sources)");
        svg.append(T(230, 292, "64 + 64 + 64 = 192 numbers describe the stretch. Nothing is learned.", { size: 11.5 }));
        // angle drawing
        const ox = 760, oy = 230;
        svg.append(T(660, 38, "5. Subtract the average of all", { size: 11.5 })); svg.append(T(660, 54, "stretches, compare directions", { size: 11.5 }));
        const arrow = (ang, col, l) => { const x2 = ox + Math.cos(ang) * 110, y2 = oy - Math.sin(ang) * 110; svg.append(S("line", { x1: ox, y1: oy, x2, y2, stroke: col, "stroke-width": 3 })); svg.append(T(x2 + 4, y2, l, { size: 11, c: col, b: true })); };
        arrow(0.35, "var(--c-det)", "stretch 1"); arrow(0.6, "var(--ok)", "same song"); arrow(1.75, "var(--bad)", "other song");
        svg.append(T(660, 262, "small angle = alike (likeness near 1)", { size: 11 })); svg.append(T(660, 278, "right angle = unrelated (0)", { size: 11 }));
        svg.append(T(10, 320, "The same likeness measure (the cosine of the angle) is used for the model's fingerprints; only the 192 numbers are replaced by 128 learned ones.", { size: 11 }));
        say = `<p>It's a strong opponent because songs differ a lot in which pitches are loud (the key, the instruments) and how busy they are. It nearly matches the model "across a pause" and beats it on "touching" (short stretches). Where it fails is <b>the same song in another video</b>: another recording, room or phone shifts exactly these averages, and the model's sound tweaks taught it to ignore that.</p>`;
      }
      $("fjv-say").innerHTML = say;
    }
    seg("fjv-seg", (k) => { step = k; controls(); draw(); });
    controls(); draw();
  })();

  // ------------------------------------------------------------------ mistakes, drawn
  (function () {
    const sm = FPM.smoke || {}, v1 = FPM.v1 || {}, v1b = FPM.v1b || {};
    const d0 = $("fpm-d0");
    if (d0) {
      d0.append(S("circle", { cx: 300, cy: 85, r: 70, fill: "var(--c-det)", "fill-opacity": 0.18, stroke: "var(--c-det)" }));
      d0.append(S("circle", { cx: 420, cy: 85, r: 70, fill: "var(--c-review)", "fill-opacity": 0.18, stroke: "var(--c-review)" }));
      d0.append(T(250, 20, "pairs the model judged", { al: "middle", size: 11.5, b: true })); d0.append(T(250, 34, "(1 group, quick look)", { al: "middle", size: 10.5 }));
      d0.append(T(470, 20, "pairs no-learning judged", { al: "middle", size: 11.5, b: true })); d0.append(T(470, 34, "(all 5 groups)", { al: "middle", size: 10.5 }));
      d0.append(T(360, 90, "both", { al: "middle", size: 12, b: true }));
      d0.append(T(560, 70, "Before: each scored on its own pairs → not comparable.", { size: 11.5 }));
      d0.append(T(560, 92, "Now: both scored only on the overlap,", { size: 11.5, b: true })); d0.append(T(560, 108, "the pairs both can judge, in the same groups.", { size: 11.5, b: true }));
    }
    const d1 = $("fpm-d1");
    if (d1) {
      const ov = (r) => ((r || {})["other video"] || {}).same;
      const bars = [["Quick look, its group", ov(sm.model)], ["Quick look, all 5 groups", ov(sm.baseline_all)], ["After the fix, all 5 groups", ov(v1.model)]];
      const mx = Math.max(...bars.map((b) => b[1] || 0), 1);
      bars.forEach(([l, v], i) => { const y = 24 + i * 44; d1.append(T(10, y + 16, l, { size: 11.5 })); d1.append(S("rect", { x: 230, y, width: ((v || 0) / mx) * 560, height: 24, fill: i === 2 ? "var(--ok)" : "var(--line-strong)" })); d1.append(T(236 + ((v || 0) / mx) * 560, y + 17, String(v ?? "–"), { size: 12, b: true })); });
      d1.append(T(10, 162, "Same-song pairs across two videos. Trusting a Shazam code heard in 2+ different videos (not only twice in one video) multiplied them.", { size: 11 }));
    }
    const d2 = $("fpm-d2");
    if (d2) {
      const tx = (t) => 30 + t * 22;
      const draw = (y, fixed) => {
        [["A", 0, 12, 1], ["B", 12, 16, 2], ["C", 16, 30, 3]].forEach(([l, a, b, k]) => { d2.append(S("rect", { x: tx(a), y, width: tx(b) - tx(a), height: 22, fill: `var(${SONGV[k - 1]})` })); d2.append(T((tx(a) + tx(b)) / 2, y + 16, l, { al: "middle", b: true, c: "#fff" })); });
        if (!fixed) {
          d2.append(S("rect", { x: tx(11), y: y + 28, width: tx(6) - tx(0), height: 14, fill: "none", stroke: "var(--bad)", "stroke-width": 2 }));
          d2.append(S("rect", { x: tx(11), y: y + 28, width: tx(1) - tx(0), height: 14, fill: "var(--bad)", "fill-opacity": 0.4 }));
          d2.append(S("rect", { x: tx(16), y: y + 28, width: tx(1) - tx(0), height: 14, fill: "var(--bad)", "fill-opacity": 0.4 }));
          d2.append(T(tx(31), y + 14, "Before: B's slice holds 1 s of A and 1 s of C,", { size: 11.5 })); d2.append(T(tx(31), y + 30, "so B looks a bit like both neighbours.", { size: 11.5 }));
        } else {
          for (let k = 0; k < 2; k++) d2.append(S("rect", { x: tx(12.5) + k * (tx(3) - tx(0)), y: y + 28, width: tx(3) - tx(0) - 1, height: 14, fill: `var(${SONGV[1]})`, "fill-opacity": 0.7 }));
          d2.append(T(tx(31), y + 14, "After: B's own 3 s (minus 0.5 s each end),", { size: 11.5 })); d2.append(T(tx(31), y + 30, "repeated to fill 6 s. Nothing borrowed.", { size: 11.5 }));
        }
      };
      draw(10, false); draw(90, true);
      const tch = (r) => ((r || {}).touching || {}).auc;
      d2.append(T(10, 166, `Touching test: ${f3(tch(v1.model))} before → ${f3(tch(v1b.model))} after.`, { size: 11.5, b: true }));
    }
    const d3 = $("fpm-d3");
    if (d3) {
      const vid = (x, y, l) => { d3.append(S("rect", { x, y, width: 150, height: 26, rx: 4, fill: "var(--panel)", stroke: "var(--line-strong)" })); d3.append(T(x + 6, y + 17, l, { size: 11 })); };
      const col = (x, title, tied) => {
        d3.append(T(x, 16, title, { b: true, size: 11.5 }));
        vid(x, 28, "video 1"); vid(x, 80, "video 2");
        d3.append(S("rect", { x: x + 90, y: 33, width: 30, height: 16, fill: "var(--c-review)" })); d3.append(S("rect", { x: x + 30, y: 85, width: 30, height: 16, fill: "var(--c-review)" }));
        d3.append(T(x + 160, 62, "a shared 4-s stretch", { size: 10.5 }));
        if (tied) { d3.append(S("path", { d: `M${x + 105} 50L${x + 45} 84`, stroke: "var(--bad)", "stroke-width": 2.5 })); d3.append(T(x, 130, "counts (≥ 3.5 s): tied, same group", { size: 11, c: "var(--bad)", b: true })); }
        else d3.append(T(x, 130, "too short (< 6.5 s): free to split", { size: 11, b: true }));
      };
      col(20, "With 3-second slices:", true); col(470, "With 6-second slices:", false);
      d3.append(T(20, 160, "So the groups, and with them the test pairs, depended on the slice length. Now the groups always use the 6.5-s rule.", { size: 11 }));
    }
  })();

  // ------------------------------------------------------------------ the 7 numbers on a real video
  (function () {
    const c = $("fpx-cv"); if (!c || !V) return;
    let step = "slices";
    const x0 = 70, x1 = 880, tx = (t) => x0 + (t / V.dur) * (x1 - x0);
    const near = (t) => [...changes.map((x) => x.t), ...edges].some((m) => Math.abs(m - t) <= 2);
    function top(ctx, mo) {
      txt(ctx, "marks", 4, 30, { size: 11 });
      V.gaps.forEach(([a, b]) => { ctx.fillStyle = css("--line"); ctx.fillRect(tx(a), 18, tx(b) - tx(a), 16); });
      V.secs.forEach((s) => { ctx.fillStyle = css(songv(s.song)); ctx.fillRect(tx(s.a), 18, tx(s.b) - tx(s.a), 16); txt(ctx, String(s.song), (tx(s.a) + tx(s.b)) / 2, 30, { al: "center", size: 10, c: "#fff", b: true }); });
      txt(ctx, "song change", 4, 62, { size: 11 }); txt(ctx, "curve", 4, 75, { size: 11 });
      ctx.strokeStyle = css("--line"); ctx.beginPath(); ctx.moveTo(x0, 92 - 25); ctx.lineTo(x1, 92 - 25); ctx.stroke();
      ctx.strokeStyle = css("--c-det"); ctx.lineWidth = 1.5; ctx.beginPath(); V.curve.forEach((p, i) => { const x = tx(i + 0.5), y = 92 - p * 50; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }); ctx.stroke(); ctx.lineWidth = 1;
      V.peaks.forEach((t) => { ctx.fillStyle = near(t) ? css("--ok") : css("--bad"); ctx.beginPath(); ctx.moveTo(tx(t), 40); ctx.lineTo(tx(t) - 5, 32 + 4); ctx.lineTo(tx(t) + 5, 36); ctx.fill(); });
      txt(ctx, "mostly music", 4, 108, { size: 11 });
      V.centres.forEach((cc, i) => { ctx.fillStyle = V.music[i] ? css("--c-det") : css("--line-strong"); ctx.globalAlpha = mo && !V.music[i] ? 0.25 : 0.8; ctx.fillRect(tx(cc) - 1, 100, Math.max(2, tx(1) - tx(0) - 0.5), 10); ctx.globalAlpha = 1; });
      for (let s = 0; s <= V.dur; s += 10) txt(ctx, `${s}s`, tx(s), 124, { al: "center", size: 9.5, c: css("--muted") });
    }
    function sideRow(ctx, y, r, label, t, sim) {
      txt(ctx, label, 4, y + 12, { size: 11, b: true });
      ctx.fillStyle = css("--line"); ctx.globalAlpha = 0.5; ctx.fillRect(x0, y, x1 - x0, 18); ctx.globalAlpha = 1;
      const draw = (cs, col) => cs.forEach((cc, k) => { ctx.fillStyle = col; ctx.globalAlpha = 0.5; ctx.fillRect(tx(cc - 3), y + 2 + (k % 3) * 5, tx(6) - tx(0), 4); ctx.globalAlpha = 1; });
      draw(r.left, css("--c-review")); draw(r.right, css("--c-sources"));
      ctx.strokeStyle = css("--fg"); ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(tx(t[0]), y - 2); ctx.lineTo(tx(t[0]), y + 20); if (t[1] != null) { ctx.moveTo(tx(t[1]), y - 2); ctx.lineTo(tx(t[1]), y + 20); } ctx.stroke(); ctx.lineWidth = 1;
      txt(ctx, sim == null ? "–" : sim.toFixed(2), x1 + 4, y + 13, { size: 11.5, b: true, c: sim != null && sim < 0.5 ? css("--bad") : css("--fg") });
    }
    function draw() {
      const ctx = cv("fpx-cv"), mo = $("fpx-music").checked; top(ctx, mo); let say = "";
      if (step === "slices") {
        const a = 20, b = 52, zx = (t) => x0 + ((t - a) / (b - a)) * (x1 - x0);
        txt(ctx, `Zoom on ${a}–${b} s: one bar per slice (6 s each, one starting every second, stacked so they don't hide each other)`, x0, 150, { size: 11.5, b: true });
        V.secs.forEach((s) => { if (s.b < a || s.a > b) return; ctx.fillStyle = css(songv(s.song)); ctx.globalAlpha = 0.25; ctx.fillRect(zx(Math.max(a, s.a)), 160, zx(Math.min(b, s.b)) - zx(Math.max(a, s.a)), 250); ctx.globalAlpha = 1; });
        V.centres.forEach((cc, i) => {
          if (cc - 3 < a || cc + 3 > b) return; const y = 166 + (i % 10) * 24;
          ctx.fillStyle = V.music[i] ? css("--c-det") : css("--line-strong"); ctx.globalAlpha = mo && !V.music[i] ? 0.25 : 0.85; ctx.fillRect(zx(cc - 3), y, zx(cc + 3) - zx(cc - 3), 16); ctx.globalAlpha = 1;
          txt(ctx, `${cc.toFixed(0)}s`, zx(cc), y + 12, { al: "center", size: 9.5, c: "#fff" });
        });
        say = `<p>The fingerprint model makes one fingerprint per slice: ${V.centres.length} slices for this ${V.dur.toFixed(0)}-second video. Every second of audio is in up to 6 slices. Grey slices are <b>not mostly music</b> (the no-music curve says more than half of their 6 seconds is talk or silence): ${V.music.filter((m) => !m).length} of ${V.music.length} here, because this video talks between its songs. With "mostly-music slices only" ticked they're left out of every comparison.</p>
          <p>Top: your marks, the song-change curve, and its predicted changes (triangles: green within 2 s of a real change or pause edge, red otherwise).</p>`;
      } else if (step === "square") {
        const sub = V.sub, n = sub.length, sz = 280, cw = sz / n, ox = 70, oy = 140;
        const keep = sub.map((i) => !mo || V.music[i]);
        const vals = [];
        for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
          const far = Math.abs(V.centres[sub[i]] - V.centres[sub[j]]) >= 8, ok = keep[i] && keep[j];
          const v = V.square[i][j] / 100;
          ctx.fillStyle = ramp((v + 0.2) / 1.2); ctx.globalAlpha = far && ok ? 1 : 0.18; ctx.fillRect(ox + j * cw, oy + i * cw, cw + 0.5, cw + 0.5); ctx.globalAlpha = 1;
          if (far && ok && j > i) vals.push(v);
        }
        txt(ctx, "slice →", ox + sz / 2, oy - 6, { al: "center", size: 11 }); txt(ctx, "slice ↓", 4, oy + sz / 2, { size: 11 });
        vals.sort((p, q) => p - q);
        const qt = (p) => vals[Math.min(vals.length - 1, Math.floor(p * vals.length))];
        // histogram
        const hx = 420, hw = 440, hy = 380, bins = 24, cnt = Array(bins).fill(0);
        vals.forEach((v) => cnt[Math.max(0, Math.min(bins - 1, Math.floor(((v + 0.2) / 1.2) * bins)))]++);
        const mx = Math.max(...cnt, 1);
        cnt.forEach((k, i) => { const hh = (k / mx) * 200; ctx.fillStyle = ramp((i + 0.5) / bins); ctx.fillRect(hx + (i / bins) * hw + 1, hy - hh, hw / bins - 2, hh); });
        const vx = (v) => hx + ((v + 0.2) / 1.2) * hw;
        [[qt(0.05), "5%"], [qt(0.25), "25%"], [0.5, "0.5"]].forEach(([v, l]) => { ctx.strokeStyle = css("--fg"); ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.moveTo(vx(v), hy - 215); ctx.lineTo(vx(v), hy); ctx.stroke(); ctx.setLineDash([]); txt(ctx, l, vx(v), hy - 220, { al: "center", size: 10.5, b: true }); });
        txt(ctx, "likeness of every counted pair", hx, hy + 16, { size: 10.5, c: css("--muted") });
        const share = vals.filter((v) => v < 0.5).length / Math.max(1, vals.length);
        say = `<p>The square compares every 2nd slice with every other one (${n} × ${n}). Bright = alike. Faded cells don't count: pairs <b>less than 8 seconds apart</b> (the band along the diagonal; neighbouring slices share audio, so they're always alike)${mo ? ", and slices that aren't mostly music" : ""}. That leaves ${vals.length} pairs. One song would make the whole square bright; here the blocks show 7 songs.</p>
          <p>From the square drawn: 5% of the counted pairs are below <b>${qt(0.05).toFixed(2)}</b>, 25% below <b>${qt(0.25).toFixed(2)}</b>, and <b>${pc(share)}</b> are below 0.5. Those are the 3 whole-video numbers. (The app's rule picks every 2nd slice <i>after</i> leaving out the talky ones, so its exact numbers, listed in step 4, differ slightly.)</p>`;
      } else if (step === "cuts" || step === "pauses") {
        const list = step === "cuts" ? V.cuts : V.pauses;
        list.forEach((x, k) => {
          const r = mo ? x.music : x.all, y = 150 + k * 46, t = step === "cuts" ? [x.t] : [x.a, x.b];
          sideRow(ctx, y, r, step === "cuts" ? `${x.t.toFixed(0)} s` : `${x.a.toFixed(0)}–${x.b.toFixed(0)} s`, t, r.sim);
          const real = step === "cuts" ? near(x.t) : true;
          txt(ctx, step === "cuts" ? (real ? "real change" : "false mark") : "", 4, y + 30, { size: 10, c: real ? css("--ok") : css("--bad") });
          if (r.near) txt(ctx, "nearest slice (none fits)", x1 - 140, y + 32, { size: 9.5, c: css("--muted") });
        });
        txt(ctx, "Purple: slices averaged for the side before; orange: after. Number at right: their likeness.", x0, 410, { size: 10.5, c: css("--muted") });
        const sims = list.map((x) => (mo ? x.music : x.all).sim).filter((v) => v != null).sort((p, q) => p - q);
        const low = (i) => (sims[i] == null ? "1 (none)" : sims[i].toFixed(2));
        say = step === "cuts"
          ? `<p>At each predicted change (a peak of 0.5 or more), the slices fully inside the 11 seconds before (from 12 s to 1 s before) are averaged into one fingerprint, and the same after. A real change should come out <b>low</b> (different songs), a false mark <b>high</b>. The 2 numbers: the lowest likeness, <b>${low(0)}</b>, and how many are below 0.5: <b>${sims.filter((v) => v < 0.5).length}</b>. Your idea would add the 2nd and 3rd lowest: <b>${low(1)}</b> and <b>${low(2)}</b>.</p>
             ${(() => { const c53 = V.cuts.find((x) => Math.abs(x.t - 53) < 1.5); return c53 ? `<p>Look at the 53 s change (song 3 → 4, touching): both songs are under 6 s, so few slices fit. With all slices, the "before" side is mostly the talk before song 3, and the likeness comes out ${c53.all.sim.toFixed(2)}: looks like the same song, wrong. With mostly-music slices only it drops to ${c53.music.sim.toFixed(2)}. That's the short-stretch weakness again.</p>` : ""; })()}`
          : `<p>For each pause of 3 s or more (from the no-music curve) with music on both sides, up to 12 s before and after are compared. Same song coming back → high, a new song → low. The 2 numbers: lowest <b>${low(0)}</b>, below 0.5: <b>${sims.filter((v) => v < 0.5).length}</b>.</p>`;
        const s7 = mo ? V.seven_music : V.seven_all;
        say += `<p><b>All 7 numbers for this video</b> (${mo ? "mostly-music slices only" : "all slices"}, with the fixed fallback): whole video ${s7.slice(0, 3).map((v) => v.toFixed(2)).join(", ")}; at predicted changes ${s7[3].toFixed(2)} and ${s7[4]}; across pauses ${s7[5].toFixed(2)} and ${s7[6]}.</p>`;
      }
      $("fpx-say").innerHTML = say;
    }
    seg("fpx-seg", (k) => { step = k; draw(); });
    $("fpx-music").addEventListener("change", draw);
    draw();
  })();

  // ------------------------------------------------------------------ threshold sweep
  const NAMES = { live: "Live recipe", nm: "+ no-music output", div: "+ divider rule", ins: "+ inside rule", "nm-head-valve": "no-music behind a valve",
    "nm-tcn": "no-music, own time layers", "nm-tcn-valve": "no-music, own time layers + valve", "nm-proj": "no-music, own projection + time layers",
    "nm-w25": "no-music, lesson weight 0.25", "nm-w10": "no-music, lesson weight 0.1", "nm-proj-valve": "no-music, own projection + time layers + valve", "nm-only": "the separate no-music model",
    "div-readnm": "divider, read with the separate no-music model", "div-sepnm": "fair divider (no no-music inside)", "div-sepnm3": "fair divider, short pauses read as music" };
  const COLS = { live: "--fg", nm: "--c-web", div: "--c-det", ins: "--c-review", "nm-head-valve": "--c-multi", "nm-tcn": "--c-sources", "nm-tcn-valve": "--c-resolve", "nm-proj": "--c-yt", "nm-w25": "--warn", "nm-w10": "--c-db", "nm-proj-valve": "--accent", "div-readnm": "--muted", "div-sepnm": "--ok", "div-sepnm3": "--bad" };
  (function () {
    const svg = $("thr-svg"), SW = E.thr_sweep; if (!svg || !SW) return;
    const byRec = {};
    Object.entries(SW).forEach(([run, rows]) => { const rec = run.replace(/-s\d+$/, ""); (byRec[rec] = byRec[rec] || []).push({ run, rows }); });
    const recs = Object.keys(NAMES).filter((r) => byRec[r]);
    const avgRows = (rec) => byRec[rec][0].rows.map((r0, i) => { const g = (k) => mean(byRec[rec].map((x) => x.rows[i][k])); return { thr: r0.thr, found: g("found"), peaks: g("peaks"), edge: g("edge"), of: r0.of }; });
    let mode = "all", show = new Set(["live", "div", "div-sepnm", "div-sepnm3", "nm"]);
    function draw() {
      svg.innerHTML = "";
      const runs = $("thr-runs").checked, fx = (r) => (mode === "all" ? r.peaks - r.found : r.edge);
      const allX = recs.flatMap((r) => avgRows(r).map(fx)), xm = Math.max(...allX), ym = 480, y0 = 330, x0 = 70, W = 620;
      const sx = (v) => x0 + (v / xm) * W, sy = (v) => y0 - ((v - 150) / (ym - 150)) * 300;
      for (let v = 150; v <= ym; v += 50) { svg.append(S("line", { x1: x0, x2: x0 + W, y1: sy(v), y2: sy(v), stroke: "var(--line)" })); svg.append(T(x0 - 6, sy(v) + 4, String(v), { al: "end", size: 10.5, cls: "muted" })); }
      const step = mode === "all" ? 200 : 20;
      for (let v = 0; v <= xm; v += step) { svg.append(T(sx(v), y0 + 16, String(v), { al: "middle", size: 10.5, cls: "muted" })); svg.append(S("line", { x1: sx(v), x2: sx(v), y1: y0, y2: y0 + 4, stroke: "var(--line-strong)" })); }
      svg.append(T(x0 + W / 2, y0 + 34, mode === "all" ? "false marks (all kinds)" : "false marks at pause edges", { al: "middle", size: 11 }));
      svg.append(T(14, 20, "changes found (of 627)", { size: 11 }));
      recs.filter((r) => show.has(r)).forEach((rec) => {
        const col = `var(${COLS[rec]})`;
        if (runs) byRec[rec].forEach((x) => { const pts = x.rows.map((r) => `${sx(fx(r))},${sy(r.found)}`).join(" "); svg.append(S("polyline", { points: pts, fill: "none", stroke: col, "stroke-opacity": 0.35, "stroke-width": 1 })); });
        const rows = avgRows(rec);
        svg.append(S("polyline", { points: rows.map((r) => `${sx(fx(r))},${sy(r.found)}`).join(" "), fill: "none", stroke: col, "stroke-width": 2.2 }));
        rows.forEach((r) => { svg.append(S("circle", { cx: sx(fx(r)), cy: sy(r.found), r: r.thr === 0.5 ? 6 : 3, fill: r.thr === 0.5 ? "var(--panel)" : col, stroke: col, "stroke-width": 2 })); });
        const lab = rows.find((r) => r.thr === 0.3); if (lab) svg.append(T(sx(fx(lab)) + 8, sy(lab.found) - 6, "0.3", { size: 9.5, cls: "muted" }));
      });
      // legend (clickable)
      recs.forEach((rec, i) => {
        const y = 30 + i * 24, on = show.has(rec), g = S("g", { style: "cursor:pointer" });
        g.append(S("rect", { x: 712, y: y - 10, width: 14, height: 14, fill: on ? `var(${COLS[rec]})` : "none", stroke: `var(${COLS[rec]})`, "stroke-width": 2 }));
        g.append(T(732, y + 2, NAMES[rec], { size: 10.5 }));
        g.addEventListener("click", () => { on ? show.delete(rec) : show.add(rec); draw(); }); svg.append(g);
      });
      svg.append(T(712, 30 + recs.length * 24 + 6, "(click to show or hide)", { size: 10, cls: "muted" }));
    }
    seg("thr-seg", (k) => { mode = k; draw(); }); $("thr-runs").addEventListener("change", draw); draw();
    // the table at matched numbers of marks
    const L = avgRows("live").find((r) => r.thr === 0.5);
    const t = $("thr-table");
    t.innerHTML = "<thead><tr><th>Network</th><th>Setting</th><th>Marks</th><th>Changes found</th><th>False marks</th><th>…at pause edges</th><th>Share of marks that are real</th></tr></thead>";
    const tb = document.createElement("tbody");
    const match = {};
    recs.forEach((rec) => {
      const rows = avgRows(rec), m = rows.reduce((b, r) => (Math.abs(r.peaks - L.peaks) < Math.abs(b.peaks - L.peaks) ? r : b));
      match[rec] = m;
      [m].concat(rec === "live" || m.thr === 0.5 ? [] : rows.filter((r) => r.thr === 0.5)).forEach((r, j) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td>${j ? "" : `<b>${NAMES[rec]}</b>`}</td><td>${r.thr.toFixed(2)}${j || r.thr === 0.5 ? " (as used so far)" : " (≈ same marks as live)"}</td><td>${r.peaks.toFixed(0)}</td><td>${r.found.toFixed(0)}</td><td>${(r.peaks - r.found).toFixed(0)}</td><td>${r.edge.toFixed(0)}</td><td>${pc(r.found / r.peaks)}</td>`;
        tb.append(tr);
      });
    });
    t.append(tb);
    const D = match.div, I = match.ins;
    $("thr-say").innerHTML = D ? `<p><b>What it shows.</b> At every setting, the divider and inside networks sit <b>above and to the left</b> of the live network when counted against false marks at pause edges, and slightly above when counted against all false marks. Matched on the number of marks (about ${L.peaks.toFixed(0)}, what the live network makes at 0.5), the divider network at ${D.thr.toFixed(2)} finds <b>${D.found.toFixed(0)}</b> changes against the live network's ${L.found.toFixed(0)}, with <b>${D.edge.toFixed(0)}</b> false marks at pause edges against ${L.edge.toFixed(0)}${I ? `; the inside network at ${I.thr.toFixed(2)} finds ${I.found.toFixed(0)} with ${I.edge.toFixed(0)}` : ""}.</p>
      <p>So your hunch was right: the divider network's "fewer changes found" was mostly its <b>setting</b>, not the network. Its curve is simply lower everywhere, so 0.5 is a stricter setting for it. Lowered to match, it finds as many changes as the live network, with its false marks inside music like everyone's, and almost none at pause edges. Most false marks of every network are inside music, so the share of real marks only moves a few points.</p>
      <p><b>The catch:</b> the final formula also reads "how many marks" and the 2 fingerprint numbers at marks, all at 0.5. Whether a lower setting helps the yes/no is a separate question, <a href="#round6">being checked now</a>.</p>` : "";
  })();

  // ------------------------------------------------------------------ running now (stage 3 and the formula runs)
  (function () {
    const box = $("r6-box"); if (!box) return;
    const Q = E.queues || {}, st3 = Q.stage3 || [], fq = Q.formula || [];
    const status = (prefix) => { const runs = [0, 10, 20].map((s) => `${prefix}-s${s}`); const done = runs.filter((r) => P3[r] || st3.some((j) => j.name === r && j.done)).length; const started = runs.filter((r) => st3.some((j) => j.name === r)).length; return { done, started, runs }; };
    const fdone = (f) => fq.some((j) => j.name === f && j.done);
    const row = (rec, inputs, file, model = "mlp") => GRID.find((g) => g.file === file && g.recipe === rec && g.inputs === inputs && g.model === model);
    const stTxt = (s) => (s.done === 3 ? "done" : s.started ? `running (${s.done} of 3 training runs done)` : "queued");
    const ITEMS = [
      ["A lighter no-music lesson", "The no-music output's lesson counted half as much as the song-change lesson (weight 0.5). Two lighter weights: 0.25 and 0.1. If the no-music output pulls the rest down because its lesson is loud, a lighter one should pull less, while still catching most no-music time.", ["nm-w25", "nm-w10"]],
      ["Own projection + own time layers + valve", "The one branch not tried yet: the no-music output gets its own projection and own time layers, behind the one-way valve, so nothing shared learns from it.", ["nm-proj-valve"]],
      ["A separate no-music model, built like the network", "The network's whole design (pattern blocks, projection, 6 time layers), trained from scratch on the no-music lesson only. The live network stays untouched, and its no-music curve comes from this model instead. To beat: the valve reader catches 47% of no-music time, the joint outputs about 80%, the gap model 28%, each at 2% of music wrongly flagged.", ["nm-only"]]];
    let html = "<ol>";
    ITEMS.forEach(([t, d, recs]) => {
      html += `<li><b>${t}.</b> ${d}<br>${recs.map((r) => { const s = status(r); let res = ""; const rs = s.runs.filter((x) => P3[x]); if (rs.length) { const m = (f) => mean(rs.map((x) => f(P3[x])).filter((v) => v != null)); const fr = r === "nm-only" ? row("p3-live", "BTLF", "combo_p4_nmonly_fp_tile") : row(`p3-${r}`, "BTLF", "combo_p4s3_fp_tile");
          res = r === "nm-only"
            ? ` No-music caught: <b>${pc(m((x) => x.nomusic && x.nomusic.head_caught))}</b> (at 2% of music wrongly flagged). Its song-change outputs were never trained, so only its no-music curve is used: <b>the live network + this model's no-music curve + the fingerprint</b> scores ${f3(fr && fr.ap)} with the live final formula (training runs ${fr ? fr.per_run.map(f3).join(", ") : "–"}).`
            : ` Network alone (simple formula): ${f3(m((x) => x.ap))}; changes found ${m((x) => x.cuts && x.cuts.found).toFixed(0)}; edge false marks ${m((x) => x.cuts && x.cuts.edge_fp).toFixed(0)}; no-music caught ${pc(m((x) => x.nomusic && x.nomusic.head_caught))}. With the live final formula and the fingerprint: ${f3(fr && fr.ap)}.`; } return `<i>${NAMES[r] || r}</i>: ${stTxt(s)}.${res}`; }).join("<br>")}</li>`;
    });
    const fpFiles = [["tile", "short repeated pieces"], ["v1b", "first design"]];
    html += `<li><b>The fingerprint numbers: the fixed fallback, and the 2nd and 3rd lowest.</b> First the 7 numbers again with the fix your question found (the fallback slice now stays on its own side of the change), then 11 numbers: the same plus the 2nd and 3rd lowest likeness at predicted changes and across pauses ("alike" = 1 when there are fewer). Final formula as live (small neural net), mean of 3 training runs:<br>`;
    fpFiles.forEach(([v, name]) => {
      const fs = `combo_p4_fp_${v}_strict`, fe = `combo_p4_fp_${v}_extra`;
      html += `<i>Fingerprint version "${name}"</i>: ${fdone(fs) ? "" : "running or queued. "}${["p3-live", "p3-div", "p3-nm-head-valve", "p3-nm"].map((rec) => { const o = row(rec, "BTLF", `combo_p3_fp_${v}`) || row(rec, "BTLF", `combo_p3s2_fp_${v}`), a = row(rec, "BTLF", fs), b = row(rec, "BTLF", fe); return a || b ? `${({ "p3-live": "live", "p3-div": "divider", "p3-nm-head-valve": "valve", "p3-nm": "no-music" })[rec]} ${f3(o && o.ap)} → fixed ${f3(a && a.ap)} → 11 numbers ${f3(b && b.ap)}` : null; }).filter(Boolean).join("; ") || ""}<br>`;
    });
    html += "</li>";
    html += `<li><b>A lower setting inside the final formula.</b> The final formula's mark count and the fingerprint numbers at marks use the setting too. Re-scored at 0.45, 0.4 and 0.35 for the live, divider and inside networks, without and with the fingerprint:<br>`;
    [0.45, 0.4, 0.35].forEach((t) => {
      const fn = `combo_p4_thr${t}_nofp`, ff = `combo_p4_thr${t}_fp`;
      const cell = (rec) => { const a = row(rec, "BTL", fn), b = row(rec, "BTLF", ff); return a || b ? `${({ "p3-live": "live", "p3-div": "divider", "p3-ins": "inside" })[rec]} ${f3(a && a.ap)} / ${f3(b && b.ap)}` : null; };
      const cells = ["p3-live", "p3-div", "p3-ins"].map(cell).filter(Boolean);
      html += `<i>Setting ${t}</i>: ${cells.length ? cells.join("; ") + " (without / with fingerprint)" : fdone(ff) ? "done" : "queued"}<br>`;
    });
    html += "</li></ol>";
    const R = (rec, file) => row(rec, "BTLF", file), ap = (x) => (x ? x.ap : null);
    const nmo = R("p3-live", "combo_p4_nmonly_fp_tile"), val = R("p3-nm-head-valve", "combo_p4_fp_tile_strict"), pv = R("p3-nm-proj-valve", "combo_p4s3_fp_tile");
    const dv = R("p3-div", "combo_p4_fp_tile_strict"), dv45 = R("p3-div", "combo_p4_thr0.45_fp");
    const nmoC = mean([0, 10, 20].map((s) => P3[`nm-only-s${s}`]).filter(Boolean).map((x) => x.nomusic.head_caught));
    if (nmo) html += `<h3 id="r6-means">What these results mean</h3><ul>
      <li><b>A lighter no-music lesson</b> didn't solve it. At 0.1 the network's song-change measures come back to the live network's level, but the no-music output then catches less, and the decision score is no better than the valve version's. Lighter lessons trade one for the other.</li>
      <li><b>The missing branch</b> (own projection + time layers + valve) scores ${f3(ap(pv))} with the fingerprint, level with the valve version (${f3(ap(val))}), and catches more no-music time. Because of the valve, its song-change part is a plain live-recipe network; the small differences in its measures are training-run wobble.</li>
      <li><b>The separate no-music model</b> is the best no-music detector so far: it catches ${pc(nmoC)} of no-music time, about as much as the outputs that share the network, without touching the network at all. With it, the live network and the fingerprint score <b>${f3(ap(nmo))}</b>, the highest of everything on this page (all within the wobble of the valve version, though).</li>
      <li><b>The 2nd and 3rd lowest likeness</b> made every network slightly worse (by 0.002 to 0.009). The lowest one already carries the information, and 4 more inputs give the small formula more to overfit on 525 videos. Not kept.</li>
      <li><b>The fixed fallback</b> (no slice reaching across a change) changed the scores by at most 0.003: right in principle, no measurable effect. It will be kept, because it's correct.</li>
      <li><b>A lower setting inside the final formula</b> made no difference to any decision score (the divider network: ${f3(ap(dv))} at 0.5, ${f3(ap(dv45))} at 0.45). So the setting only matters for the marks themselves, where the <a href="#r5-thr">sweep above</a> showed the divider network at 0.45 is the cleanest.</li></ul>
      <h3 id="r6-proposal">The proposal, updated</h3>
      <p>Two options now stand out, and both need your yes:</p>
      <ol><li><b>Best score:</b> the live network unchanged + the separate no-music model + the separate fingerprint model (mostly-music slices) + the live final formula with the 7 fingerprint numbers: ${f3(ap(nmo))}. It catches the most no-music time, which also helps later uses (skipping pauses when asking Shazam). Cost: the app runs a second network of the same size on every video, so detection takes roughly twice as long. The valve version (${f3(ap(val))}) is nearly as good and cheaper (one network), but catches only about half the no-music time.</li>
      <li><b>Cleanest marks:</b> the divider network at a setting of 0.45 + the fingerprint: ${f3(ap(dv45))}, within the wobble of option 1, with about 6 false marks at pause edges instead of about 85 and as many changes found. The marks are what you see on the labelling page and what the app asks Shazam about.</li></ol>
      <p>Either way, going live means: train the final models on all your labels, export the fingerprint model (and the no-music model, for option 1) for the app, compute the 7 numbers in the app, retrain the final formula, and replay it on your stored videos before switching.</p>`;
    const last = st3.filter((j) => j.done).length;
    html += `<p class="small muted">Training runs finished: ${last} of 12. Formula runs finished: ${fq.filter((j) => j.done).length} of 10. Each training run takes about 25 minutes, so the training queue finishes about 5 hours after it started.</p>`;
    box.innerHTML = html;
  })();
})();
