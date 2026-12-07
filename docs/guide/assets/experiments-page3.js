// experiments.html, third part: the separate fingerprint model (4-5 Dec) and the round on top of the
// live model (data/detector/phase3). Numbers only from GUIDE.experiments: p3_runs (phase3/compare.json),
// fp_model (data/detector/fingerprint/<version>/results.json + its log) and the combo_p3* rows of grid.
// Teaching demos (made-up sound pictures, toy likenesses) say so in their captions.
(function () {
  const P = window.EXPPAGE; if (!P) return;
  const { G, h, E, S, f3, mean, $, apPlot } = P;
  const P3 = E.p3_runs || {}, FPM = E.fp_model || {}, GRID = E.grid || [];
  const SONGC = ["var(--c-det)", "var(--c-resolve)", "var(--c-review)", "var(--c-sources)", "var(--c-multi)", "var(--c-web)"];
  const pc = (v) => (v == null ? "–" : Math.round(v * 100) + "%");
  const n0 = (v) => (v == null ? "–" : String(Math.round(v)));
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";

  // ------------------------------------------------------------------ names (no code names on the page)
  const NETS = [
    { k: "p3-live", pre: "live", name: "Live recipe", short: "Live recipe",
      desc: "Exactly the live model's recipe: clean pieces, real pauses, ±32 s, your marked sections. No no-music output (the app uses the separate no-music model). Its first training run is the live model's own." },
    { k: "p3-nm", pre: "nm", name: "+ no-music output (shares everything)", short: "+ no-music",
      desc: "The live recipe plus a no-music output that shares every layer with the others, and the old rule at pauses." },
    { k: "p3-div", pre: "div", name: "+ no-music output + divider rule", short: "+ divider rule",
      desc: "Your divider rule: every pause edge is marked, and the no-music output says which side is music. Needs the no-music output." },
    { k: "p3-ins", pre: "ins", name: "+ no-music output + inside rule", short: "+ inside rule",
      desc: "The inside rule: only song changes inside continuous music are marked; the edges of pauses are taught as \"not a change\"." },
    { k: "p3-nm-head-valve", pre: "nm-head-valve", name: "+ no-music output behind a one-way valve", short: "valve on the output", stage: 2, br: "valve",
      desc: "The no-music output gets 2 small layers of its own, reading the shared time layers through a one-way valve: its lesson can't change anything shared." },
    { k: "p3-nm-tcn", pre: "nm-tcn", name: "+ no-music output with its own time layers", short: "own time layers", stage: 2, br: "tcn",
      desc: "The no-music output branches off after the shared projection and gets its own 6 time layers. Trained together: its lesson still trains the encoder and projection." },
    { k: "p3-nm-tcn-valve", pre: "nm-tcn-valve", name: "+ no-music output with its own time layers, behind a valve", short: "own time layers + valve", stage: 2, br: "tcn-valve",
      desc: "Own time layers, and a one-way valve where it branches off: nothing shared learns from it." },
    { k: "p3-nm-proj", pre: "nm-proj", name: "+ no-music output with its own projection and time layers", short: "own projection + time layers", stage: 2, br: "proj",
      desc: "Branches off right after the encoder, with its own projection and its own time layers. Trained together." },
  ];
  const NK = Object.fromEntries(NETS.map((n) => [n.k, n]));
  const runsOf = (n) => [0, 10, 20].map((s) => `${n.pre}-s${s}`).filter((r) => P3[r]);
  const avg = (n, pick) => { const v = runsOf(n).map((r) => pick(P3[r])).filter((x) => x != null && !isNaN(x)); return v.length ? mean(v) : null; };
  const each = (n, pick) => runsOf(n).map((r) => pick(P3[r]));

  const FPV = [
    { k: "v1b", name: "First design", desc: "6-second slices, full width (about 1.24 million learned numbers), every sound tweak." },
    { k: "small", name: "Half width", desc: "Every layer half as wide, so about a quarter of the learned numbers (327,601). With this little data, does a smaller model do better on new videos?" },
    { k: "noaug", name: "No sound tweaks", desc: "The first design trained without any sound tweaks. Do the tweaks help?" },
    { k: "tile", name: "Plus short repeated pieces", desc: "A quarter of the training slices are a 2–5 s piece repeated to fill 6 s, which is how short stretches are fingerprinted when checking. Aimed at its weak spot, short stretches." },
    { k: "win3b", name: "3-second slices", desc: "Half the audio per fingerprint: more slices fit inside short stretches, but each hears less melody." },
    { k: "win10b", name: "10-second slices", desc: "More audio per fingerprint: more melody, but short stretches can't hold a slice, and fewer song stretches are long enough to learn from." },
  ].filter((v) => FPM[v.k] && FPM[v.k].model);
  const TESTS = [
    { k: "halves vs different neighbours", name: "Halves vs different neighbours", flat: true },
    { k: "other video", name: "Same song in another video" },
    { k: "same song across a pause vs different across a pause", name: "Across a pause" },
    { k: "touching", name: "Touching (no pause)" }];
  const tv = (res, t) => { if (!res) return null; const x = res[t.k]; return x == null ? null : typeof x === "number" ? x : x.auc; };
  const tn = (res, t) => (res && res[t.k] && typeof res[t.k] === "object" ? res[t.k] : null);

  // grid rows of this round: stage 1 files first, then the stage 2 ones
  function g3(recipe, inputs, model, fp) {
    const files = fp ? [`combo_p3_fp_${fp}`, `combo_p3s2_fp_${fp}`] : ["combo_p3_nofp", "combo_p3s2_nofp"];
    for (const f of files) { const r = GRID.find((x) => x.file === f && x.recipe === recipe && x.inputs === inputs && x.model === model); if (r) return r; }
    return null;
  }
  const gS0 = (file, recipe, inputs, model) => { const r = GRID.find((x) => x.file === file && x.recipe === recipe && x.inputs === inputs && x.model === model); return r ? r.per_run[0] : null; };
  const INW = { B: "16 basic", BT: "basic + caption", BTL: "basic + caption + length", BF: "basic + fingerprint", BTF: "basic + caption + fingerprint", BTLF: "basic + caption + length + fingerprint" };

  // ------------------------------------------------------------------ what a fingerprint is for (toy)
  (function () {
    const svg = $("fpj-svg"); if (!svg) return;
    let mode = "same";
    const X = (t) => 40 + t * 8.2;
    function draw() {
      svg.innerHTML = "";
      const segs = [[0, 40, 0, "song A"], [40, 58, null, "talk"], [58, 100, mode === "same" ? 0 : 1, mode === "same" ? "song A again" : "song B"]];
      segs.forEach(([a, b, c, t]) => {
        svg.append(S("rect", { x: X(a), y: 30, width: X(b) - X(a) - 2, height: 34, rx: 4, fill: c == null ? "var(--panel-2)" : SONGC[c], "fill-opacity": c == null ? 1 : 0.75, stroke: c == null ? "var(--line-strong)" : "none", "stroke-dasharray": c == null ? "3 3" : null }));
        svg.append(S("text", { x: (X(a) + X(b)) / 2, y: 52, "text-anchor": "middle", "font-size": 12.5, "font-weight": 700, fill: c == null ? "var(--muted)" : "#fff" }, t));
      });
      // what the song-change network sees: two edges, the same in both cases
      [40, 58].forEach((t) => {
        svg.append(S("path", { d: `M${X(t)} 70v18`, stroke: "var(--warn)", "stroke-width": 2.5 }));
        svg.append(S("text", { x: X(t), y: 102, "text-anchor": "middle", "font-size": 11, fill: "var(--warn)" }, t === 40 ? "music stops" : "music starts"));
      });
      svg.append(S("text", { x: X(49), y: 120, "text-anchor": "middle", "font-size": 11.5, class: "muted" }, "the song-change network: \"the sound changed here\" in both cases"));
      // the fingerprint compares before vs after
      const yb = 150;
      svg.append(S("rect", { x: X(28), y: yb, width: X(40) - X(28), height: 16, rx: 3, fill: "none", stroke: "var(--fg)", "stroke-width": 1.5 }));
      svg.append(S("rect", { x: X(58), y: yb, width: X(70) - X(58), height: 16, rx: 3, fill: "none", stroke: "var(--fg)", "stroke-width": 1.5 }));
      svg.append(S("path", { d: `M${X(34)} ${yb + 16}C${X(34)} ${yb + 38} ${X(64)} ${yb + 38} ${X(64)} ${yb + 16}`, fill: "none", stroke: "var(--fg)", "stroke-dasharray": "4 3" }));
      svg.append(S("text", { x: X(34), y: yb - 5, "text-anchor": "middle", "font-size": 11 }, "12 s before"));
      svg.append(S("text", { x: X(64), y: yb - 5, "text-anchor": "middle", "font-size": 11 }, "12 s after"));
      const like = mode === "same" ? "0.9" : "0.2";
      svg.append(S("text", { x: X(72), y: yb + 13, "font-size": 12.5, "font-weight": 700, fill: mode === "same" ? "var(--ok)" : "var(--bad)" },
        `fingerprints alike? ${like} → ${mode === "same" ? "same song" : "a new song"}`));
      $("fpj-say").innerHTML = mode === "same"
        ? "Same song after the pause: the fingerprint of the music before the talk and after it come out alike (here 0.9 out of 1). This video is <b>one</b> song, with talk in the middle."
        : "A new song after the pause: the fingerprints come out unlike (here 0.2). This video has <b>two</b> songs. The song-change network saw exactly the same two edges both times.";
    }
    $("fpj-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; mode = b.dataset.k; [...$("fpj-seg").children].forEach((x) => x.classList.toggle("on", x === b)); draw(); });
    draw();
  })();

  // ------------------------------------------------------------------ where the examples come from (toy) + counts
  (function () {
    const svg = $("fpe-svg"); if (!svg) return;
    const X = (t) => 210 + t * 6.4;
    const vids = [
      { y: 30, name: "Video 1 (you marked it)", segs: [[0, 30, 0, "song 1"], [30, 62, 1, "song 2"], [62, 100, 0, "song 1"]], shz: [[8, "K7", 0], [70, "K7", 0], [40, "K3", 1]] },
      { y: 110, name: "Video 2 (single-song)", segs: [[0, 100, 0, "its one song"]], shz: [[20, "K7", 0], [60, "K7", 0]] },
      { y: 190, name: "Video 3 (multi, not marked)", segs: [[0, 100, null, ""]], shz: [[15, "K3", 1], [55, "K9", null]] }];
    vids.forEach((v) => {
      svg.append(S("text", { x: 8, y: v.y + 22, "font-size": 12, "font-weight": 700 }, v.name));
      v.segs.forEach(([a, b, c, t]) => {
        svg.append(S("rect", { x: X(a), y: v.y, width: X(b) - X(a) - 2, height: 34, rx: 4, fill: c == null ? "var(--panel-2)" : SONGC[c], "fill-opacity": c == null ? 1 : 0.35, stroke: c == null ? "var(--line-strong)" : SONGC[c], "stroke-width": c == null ? 1 : 2.5 }));
        if (t) svg.append(S("text", { x: X(a) + 6, y: v.y + 14, "font-size": 11 }, t));
      });
      v.shz.forEach(([t, key, c]) => {
        svg.append(S("rect", { x: X(t), y: v.y + 18, width: X(t + 10) - X(t), height: 13, rx: 2, fill: c == null ? "var(--line)" : SONGC[c], stroke: "var(--fg)", "stroke-width": 0.6 }));
        svg.append(S("text", { x: X(t + 5), y: v.y + 28, "text-anchor": "middle", "font-size": 10, fill: c == null ? "var(--muted)" : "#fff", "font-weight": 700 }, key));
      });
    });
    // the joined identities
    const yb = 258;
    svg.append(S("text", { x: 8, y: yb, "font-size": 12, "font-weight": 700, fill: SONGC[0] }, "Identity A = video 1's song 1 + Shazam K7 + video 2"));
    svg.append(S("text", { x: 470, y: yb, "font-size": 12, "font-weight": 700, fill: SONGC[1] }, "Identity B = video 1's song 2 + Shazam K3 (video 3)"));
    svg.append(S("text", { x: 8, y: yb + 20, "font-size": 11.5, class: "muted" }, "Shazam slices: K7 is heard twice in one video and in 2 videos (trusted); K3 in 2 videos (trusted); K9 once (not trusted)."));
    const d = (FPM.v1b || {}).data;
    $("fpe-say").innerHTML = d ? `<p><b>On your data</b> (labels as of 4 December): ${d.videos} videos, of which ${d.marked} have hand-marked sections, and ${d.shazam_windows.toLocaleString("en")} trusted Shazam slices. Joined, that gives <b>${d.segments.toLocaleString("en")} training stretches</b> long enough to hold a 6-second slice (6.5 s or more), belonging to <b>${d.songs} song identities</b>. Only <b>${d.songs_multi_video}</b> of those identities appear in 2 or more videos, so "same song, different recording" is rare, and it's the most useful kind.</p>` : "";
  })();

  // ------------------------------------------------------------------ the parts (clickable)
  (function () {
    const svg = $("fpp-svg"); if (!svg) return;
    const PARTS = [
      { t: "6-second slice", sz: "64 × 187", c: "var(--c-sources)",
        info: "<b>What it hears.</b> 6 seconds of the same sound picture the network uses: 64 pitch rows (low to high) × 187 moments (one every 0.032 s). Each slice is shifted and scaled so its average is 0 and its spread is 1, so loudness doesn't matter." },
      { t: "Pattern block 1", sz: "32 × 32 × 93", c: "var(--c-det)",
        info: "<b>Pattern blocks</b>: each is two layers of small 3 × 3 pattern detectors (a detector looks at 3 pitch rows × 3 moments at a time), then a halving of the picture's size. Block 1 has 32 detectors, so the slice becomes 32 pictures of 32 pitch rows × 93 moments. Early detectors find simple things: a note starting, a drum hit, a held tone." },
      { t: "Pattern block 2", sz: "64 × 16 × 46", c: "var(--c-det)", info: "<b>Block 2</b>: 64 detectors over block 1's pictures, halved again: 64 × 16 × 46. Detectors now combine simple things into chords, rhythm patterns and instrument textures." },
      { t: "Pattern block 3", sz: "128 × 8 × 23", c: "var(--c-det)", info: "<b>Block 3</b>: 128 detectors, halved again: 128 × 8 × 23. Each of the 23 moments now covers about a quarter second." },
      { t: "Pattern block 4", sz: "128 × 4 × 23", c: "var(--c-det)",
        info: "<b>Block 4</b>: 128 detectors; this time only the pitch is halved, to <b>4 pitch rows</b>. Many sound models squeeze pitch away completely here. This one deliberately keeps 4 rows, because the key and the instruments' colour live in pitch, and they're a large part of what tells two songs apart." },
      { t: "Time layers", sz: "256 × 23", c: "var(--c-review)",
        info: "<b>Two time layers.</b> The 128 × 4 numbers per moment are laid side by side (512), and two layers each look at a moment and its neighbours (the second one at neighbours 2 steps away), giving 256 numbers per moment. They pick up rhythm and short melodic shapes across about 1.5 seconds." },
      { t: "Attention", sz: "23 weights", c: "var(--c-multi)",
        info: "<b>Attention.</b> A tiny layer gives every moment one number: how much it should count. These become weights that add up to 1. The model learns which moments say the most about the song, such as a vocal line counting more than a silence or a drum fill." },
      { t: "Average + spread", sz: "512", c: "var(--c-multi)",
        info: "<b>Average and spread.</b> The weighted average of each of the 256 numbers over the 23 moments, plus how much each one varies (weighted spread): 512 numbers. Averaging over time is why it doesn't matter <i>where</i> in the 6 seconds the hook falls." },
      { t: "Fingerprint", sz: "128, length 1", c: "var(--ok)",
        info: "<b>The fingerprint.</b> One last mixing layer turns the 512 numbers into 128, which are then scaled to length 1, so every fingerprint is a point on a ball. Two fingerprints' likeness is how closely they point the same way: 1 = identical, 0 = unrelated, below 0 = opposite. In all, the model has <b>1,240,289</b> learned numbers (the network has 449,620)." },
      { t: "A stretch's fingerprint", sz: "1 per stretch", c: "var(--ok)",
        info: "<b>From slices to stretches.</b> Along a video, a slice is fingerprinted every second. A stretch (a song section, or the 12 seconds before a pause) gets the average of the slices that lie fully inside it, scaled to length 1 again. A stretch shorter than one slice uses only its own audio, repeated to fill 6 seconds, so it can never borrow sound from its neighbour (one of the mistakes below)." }];
    let sel = 0;
    const BW = 84, GAP = 14, x0 = 10;
    function draw() {
      svg.innerHTML = "";
      PARTS.forEach((p, i) => {
        const x = x0 + i * (BW + GAP), hgt = i === 0 ? 120 : i < 5 ? 120 - i * 16 : i < 8 ? 60 : 44, y = 110 - hgt / 2;
        const g = S("g", { class: "part" + (i === sel ? " sel" : ""), style: "cursor:pointer" });
        g.append(S("rect", { class: "pbox", x, y, width: BW, height: hgt, rx: 8, fill: `color-mix(in srgb, ${p.c} 22%, var(--panel))`, stroke: p.c, "stroke-width": 1.6 }));
        const words = p.t.split(" "), lines = [];
        words.forEach((w) => { const l = lines[lines.length - 1]; if (l && (l + " " + w).length <= 11) lines[lines.length - 1] = l + " " + w; else lines.push(w); });
        lines.forEach((l, j) => g.append(S("text", { x: x + BW / 2, y: 110 - (lines.length - 1) * 7 + j * 14, "text-anchor": "middle", "font-size": 11.5, "font-weight": 700 }, l)));
        g.append(S("text", { x: x + BW / 2, y: 196, "text-anchor": "middle", "font-size": 10.5, class: "muted" }, p.sz));
        if (i < PARTS.length - 1) svg.append(S("path", { d: `M${x + BW + 1} 110h${GAP - 3}`, stroke: "var(--line-strong)", "stroke-width": 1.6, "marker-end": "url(#fpp-arr)" }));
        g.addEventListener("click", () => { sel = i; draw(); });
        svg.append(g);
      });
      const defs = S("defs"); const m = S("marker", { id: "fpp-arr", viewBox: "0 0 10 10", refX: 8, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto" });
      m.append(S("path", { d: "M0 0L10 5L0 10z", fill: "var(--line-strong)" })); defs.append(m); svg.prepend(defs);
      svg.append(S("text", { x: 10, y: 236, "font-size": 11.5, class: "muted" }, "Sizes: detectors × pitch rows × moments, for one 6-second slice."));
      $("fpp-info").innerHTML = `<h4>Part ${sel + 1} of ${PARTS.length}: ${PARTS[sel].t}</h4><p style="margin:0">${PARTS[sel].info}</p>`;
      document.dispatchEvent(new CustomEvent("fpp-sel", { detail: sel }));  // experiments-page4.js draws the real picture
    }
    $("fpp-prev").onclick = () => { sel = Math.max(0, sel - 1); draw(); };
    $("fpp-next").onclick = () => { sel = Math.min(PARTS.length - 1, sel + 1); draw(); };
    draw();
  })();

  // ------------------------------------------------------------------ the lesson on a toy (the real formula)
  (function () {
    const svg = $("fpl-svg"); if (!svg) return;
    const NS = 6, K = 4, cx = 190, cy = 150, R = 115;
    let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    // songs 2 and 3 sound alike (a hard pair): their final directions are close
    const home = [0.2, 1.25, 2.05, 2.45, 3.9, 5.1];
    const pts = []; for (let s = 0; s < NS; s++) for (let k = 0; k < K; k++) pts.push({ s, a0: rnd() * 6.283, a1: home[s] + (rnd() - 0.5) * 0.28 });
    let temp = 0.1, showHard = false;
    const angAt = (p, t) => { let d = p.a1 - p.a0; d = Math.atan2(Math.sin(d), Math.cos(d)); return p.a0 + d * t; };
    function loss(ang) {
      // supervised contrastive: for each point, -mean over its same-song points of log softmax(sim / temp)
      let tot = 0;
      ang.forEach((a, i) => {
        const sims = ang.map((b, j) => (j === i ? null : Math.cos(a - b) / temp));
        const mx = Math.max(...sims.filter((v) => v != null));
        const lse = mx + Math.log(sims.reduce((s, v) => (v == null ? s : s + Math.exp(v - mx)), 0));
        let acc = 0, n = 0; sims.forEach((v, j) => { if (v != null && pts[j].s === pts[i].s) { acc += v - lse; n++; } });
        tot += -acc / n;
      });
      return tot / ang.length;
    }
    function draw() {
      const t = +$("fpl-r").value / 100; $("fpl-o").textContent = Math.round(t * 100) + "%";
      const ang = pts.map((p) => angAt(p, t));
      svg.innerHTML = "";
      svg.append(S("circle", { cx, cy, r: R, fill: "none", stroke: "var(--line-strong)" }));
      let hard = null;
      if (showHard) {
        ang.forEach((a, i) => ang.forEach((b, j) => { if (j > i && pts[i].s !== pts[j].s) { const sm = Math.cos(a - b); if (!hard || sm > hard.sm) hard = { i, j, sm }; } }));
        if (hard) svg.append(S("path", { d: `M${cx + R * Math.cos(ang[hard.i])} ${cy + R * Math.sin(ang[hard.i])}L${cx + R * Math.cos(ang[hard.j])} ${cy + R * Math.sin(ang[hard.j])}`, stroke: "var(--bad)", "stroke-width": 2.5 }));
      }
      ang.forEach((a, i) => svg.append(S("circle", { cx: cx + R * Math.cos(a), cy: cy + R * Math.sin(a), r: 7, fill: SONGC[pts[i].s], stroke: "var(--fg)", "stroke-width": 0.8 })));
      const L = loss(ang), L0 = Math.log(NS * K - 1);
      svg.append(S("text", { x: 380, y: 60, "font-size": 13, "font-weight": 700 }, `Lesson value: ${L.toFixed(2)}`));
      svg.append(S("text", { x: 380, y: 82, "font-size": 12, class: "muted" }, `(a model that can't tell anything apart: about ${L0.toFixed(2)})`));
      // the share of each point's "attention" that lands on its own song
      const share = mean(ang.map((a, i) => { const e = ang.map((b, j) => (j === i ? 0 : Math.exp(Math.cos(a - b) / temp))); const tot = e.reduce((s, v) => s + v, 0); return e.reduce((s, v, j) => (pts[j].s === pts[i].s ? s + v : s), 0) / tot; }));
      svg.append(S("text", { x: 380, y: 116, "font-size": 12.5 }, `Each slice's pick of "most alike": its own song ${Math.round(share * 100)}% of the time`));
      svg.append(S("text", { x: 380, y: 138, "font-size": 12.5, class: "muted" }, "(the lesson pushes this towards 100%)"));
      if (hard) svg.append(S("text", { x: 380, y: 176, "font-size": 12.5, fill: "var(--bad)" }, `Red line: the closest pair of different songs, likeness ${hard.sm.toFixed(2)}`));
      $("fpl-say").innerHTML = t < 0.05
        ? "At the start the fingerprints are random: same-song points (same colour) are scattered, and the lesson value is high."
        : t > 0.95 ? `Trained: each song's 4 slices sit together. The two songs that sound alike (the middle two colours) stay closest; with sharpness ${temp}, the lesson ${temp <= 0.1 ? "still cares a lot about that close pair, so it keeps pushing them apart" : "barely notices that close pair, because a blunt lesson is already satisfied"}.`
          : "Training moves every point a little each step: same-song points are pulled together, different-song points are pushed apart.";
    }
    $("fpl-r").addEventListener("input", draw);
    $("fpl-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; temp = +b.dataset.k; [...$("fpl-seg").children].forEach((x) => x.classList.toggle("on", x === b)); draw(); });
    $("fpl-hard").onclick = () => { showHard = !showHard; $("fpl-hard").textContent = showHard ? "Hide the hardest wrong pair" : "Show the hardest wrong pair"; draw(); };
    draw();

    // the real loss curve of the first design: 8 points per held-out group
    const lc = (FPM.v1b || {}).loss_curve || [], per = 8, box = $("fpl-curve");
    if (lc.length >= per) {
      const groups = []; for (let i = 0; i + per <= lc.length; i += per) groups.push(lc.slice(i, i + per));
      const W = 700, H = 220, l = 50, b = 30, t0 = 14, hi = Math.max(5, Math.ceil(Math.max(...lc))), Xs = (i) => l + (i / (per - 1)) * (W - l - 20), Ys = (v) => t0 + (1 - v / hi) * (H - t0 - b);
      const s = S("svg", { viewBox: `0 0 ${W} ${H}`, style: "min-width:520px", role: "img", "aria-label": "Lesson value during training" });
      for (let v = 0; v <= hi; v++) { s.append(S("line", { x1: l, x2: W - 20, y1: Ys(v), y2: Ys(v), stroke: "var(--line)", "stroke-width": 0.6 })); s.append(S("text", { x: l - 6, y: Ys(v) + 4, "text-anchor": "end", "font-size": 11, class: "muted" }, String(v))); }
      for (let i = 0; i < per; i++) s.append(S("text", { x: Xs(i), y: H - 10, "text-anchor": "middle", "font-size": 11, class: "muted" }, String((i + 1) * 250)));
      const rand = Math.log(127);
      s.append(S("line", { x1: l, x2: W - 20, y1: Ys(rand), y2: Ys(rand), stroke: "var(--warn)", "stroke-dasharray": "5 4" }));
      s.append(S("text", { x: W - 22, y: Ys(rand) - 5, "text-anchor": "end", "font-size": 11, fill: "var(--warn)" }, `random fingerprints ≈ ${rand.toFixed(1)}`));
      groups.forEach((g, gi) => s.append(S("path", { d: g.map((v, i) => `${i ? "L" : "M"}${Xs(i)} ${Ys(v)}`).join(""), fill: "none", stroke: SONGC[gi % SONGC.length], "stroke-width": 2 })));
      box.innerHTML = ""; box.append(h("div", { class: "scroll" }, s));
      const ends = groups.map((g) => g[g.length - 1]);
      $("fpl-cap").textContent = `The real lesson's value while the first design trained, every 250 steps, one line per held-out group (steps along the bottom). Random fingerprints would score about ${rand.toFixed(1)} (1 right guess in 127); after 2,000 steps the five models end between ${Math.min(...ends).toFixed(2)} and ${Math.max(...ends).toFixed(2)}. It never reaches 0: slices of one song really do differ, and the tweaks keep it from being easy. It wobbles because every step sees a different random batch.`;
    }
  })();

  // ------------------------------------------------------------------ the sound tweaks (made-up sound picture)
  (function () {
    const cv = $("fpt-cv"); if (!cv) return;
    const NM = 64, NT = 120;
    let seed = 3; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    // a made-up song: a bass line, chord tones with harmonics, drum hits, in dB-like units 0..1
    const base = [];
    for (let t = 0; t < NT; t++) {
      const col = new Array(NM).fill(0.08);
      const note = [10, 10, 13, 13, 8, 8, 12, 12][Math.floor(t / 15) % 8];
      for (let hm = 1; hm <= 5; hm++) { const r = Math.round(note * (1 + Math.log2(hm) * 1.6)); if (r < NM) col[r] = Math.max(col[r], 0.85 / Math.sqrt(hm)); }
      const mel = [30, 34, 37, 34, 32, 30, 27, 30][Math.floor(t / 7.5) % 8];
      if (t % 15 < 12) { col[mel] = 0.9; if (mel + 1 < NM) col[mel + 1] = 0.5; if (mel + 12 < NM) col[mel + 12] = 0.45; }
      if (t % 10 === 0 || t % 10 === 1) for (let r = 40; r < NM; r++) col[r] = Math.max(col[r], 0.55 - (r - 40) * 0.008 + rnd() * 0.08);
      base.push(col.map((v) => Math.min(1, v + rnd() * 0.05)));
    }
    const talk = []; seed = 99;
    for (let t = 0; t < NT; t++) { const col = new Array(NM).fill(0); const f0 = 14 + Math.round(3 * Math.sin(t / 5)); const on = Math.sin(t / 3.3) > -0.3;
      if (on) for (let hm = 1; hm <= 8; hm++) { const r = Math.round(f0 * (1 + Math.log2(hm) * 1.4)); if (r < NM) col[r] = 0.75 - hm * 0.05 + rnd() * 0.1; } talk.push(col); }
    const TW = {
      none: (m) => m,
      talk: (m) => m.map((c, t) => c.map((v, r) => Math.min(1, Math.max(v, talk[t][r] * 0.9)))),
      tilt: (m) => m.map((c) => c.map((v, r) => Math.max(0, Math.min(1, v + 0.22 * (1 - r / (NM / 2)) )))),
      pitch: (m) => m.map((c) => c.map((_, r) => c[Math.max(0, Math.min(NM - 1, r - 1))])),
      band: (m) => { const avg = mean(m.flat()); return m.map((c) => c.map((v, r) => (r >= 26 && r < 32 ? avg : v))); },
      tempo: (m) => Array.from({ length: NT }, (_, t) => m[Math.min(NT - 1, Math.floor(t * 1.08))]),
    };
    TW.all = (m) => TW.tempo(TW.band(TW.pitch(TW.tilt(TW.talk(m)))));
    const SAY = {
      none: "The original slice: a bass line at the bottom, a melody in the middle, drum hits as bright vertical stripes.",
      talk: "Talk laid on top: the voice's own pitch lines appear in the middle. The model has to learn that the song underneath is still the same song.",
      tilt: "Tone tilt: the low rows are brighter and the high rows darker (or the reverse), like a phone speaker or a bass-heavy edit.",
      pitch: "Pitch nudge: everything one row up, like a slightly sped-up edit. Small enough to be the same song.",
      band: "A band blanked: a few neighbouring rows flattened, as if an instrument or a frequency range went missing.",
      tempo: "Tempo stretch: the slice is a little faster (or slower) and squeezed back to the same length. Notes and drum hits move closer together.",
      all: "All at once. Each training slice gets a random mix of these, at random strengths, every time it's used.",
    };
    let mode = "none";
    function draw() {
      const ctx = cv.getContext("2d"), W = cv.width, H = cv.height, m = TW[mode](base), cw = (W - 20) / NT, ch = (H - 20) / NM;
      ctx.clearRect(0, 0, W, H);
      const lo = css("--panel"), hi = css("--c-det");
      for (let t = 0; t < NT; t++) for (let r = 0; r < NM; r++) {
        ctx.fillStyle = hi; ctx.globalAlpha = Math.max(0.04, Math.min(1, m[t][r]));
        ctx.fillRect(10 + t * cw, H - 10 - (r + 1) * ch, Math.ceil(cw), Math.ceil(ch));
      }
      ctx.globalAlpha = 1; ctx.strokeStyle = css("--line-strong"); ctx.strokeRect(10, 10, W - 20, H - 20);
      $("fpt-say").textContent = SAY[mode]; void lo;
    }
    $("fpt-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; mode = b.dataset.k; [...$("fpt-seg").children].forEach((x) => x.classList.toggle("on", x === b)); draw(); });
    G.onTheme(draw); draw();
  })();

  // ------------------------------------------------------------------ the four tests: counts
  (function () {
    const t = $("fpj-tests"); if (!t) return;
    const m = (FPM.v1b || {}).model || {};
    const why = {
      "halves vs different neighbours": ["First half vs second half of every section of 16 s or more", "Neighbouring sections of different songs (with or without a pause)", "The in-network fingerprint's test, so the two attempts can be compared directly."],
      "other video": ["Two trusted Shazam slices with the same song code, in two different videos", "Random trusted slices with different codes, in different videos", "The hardest: a different recording, edit and room."],
      "same song across a pause vs different across a pause": ["Neighbouring sections of the same song with 3+ s of pause between", "Neighbouring sections of different songs with 3+ s of pause between", "The real job. Very few same-song examples in your marks."],
      "touching": ["Neighbouring sections of the same song with no pause between", "Neighbouring sections of different songs with no pause", "Mostly short stretches. Very few same-song examples."] };
    t.innerHTML = "<thead><tr><th>Test</th><th>Same-song pairs</th><th>Different-song pairs</th><th>Why it matters</th></tr></thead>";
    const tb = h("tbody");
    TESTS.forEach((x) => {
      const c = tn(m, x), w = why[x.k];
      const same = x.flat ? (FPM.v1b.model.touching || {}).same : null;
      const sameTxt = x.flat ? `${w[0]}` : `${w[0]}: <b>${c ? c.same : "–"}</b>`;
      const diffTxt = x.flat ? `${w[1]}` : `${w[1]}: <b>${c ? c.different : "–"}</b>`;
      const tr = h("tr"); tr.innerHTML = `<td><b>${x.name}</b></td><td style="white-space:normal;text-align:left">${sameTxt}</td><td style="white-space:normal;text-align:left">${diffTxt}</td><td style="white-space:normal;text-align:left">${w[2]}</td>`; tb.append(tr); void same;
    });
    t.append(tb);
  })();

  // ------------------------------------------------------------------ mistakes caught
  (function () {
    const box = $("fpm-list"); if (!box) return;
    const sm = FPM.smoke || {}, v1 = FPM.v1 || {}, v1b = FPM.v1b || {};
    const halves = (r) => r && r["halves vs different neighbours"];
    const ov = (r) => (r && r["other video"]) || {};
    const touch = (r) => (r && r.touching) || {};
    const items = [
      ["Model and no-learning method checked on different pairs",
        `The quick first look (1 group of held-out videos, 250 training steps) scored ${f3(halves(sm.model))} on the halves test, and the no-learning method ${f3(halves(sm.baseline_all))}. But the model's number came from 1 group and the no-learning one from all 5, and some pairs could only be judged by one of the two. <b>Fix:</b> both are now scored only on pairs that both can judge, in the same groups. Every comparison on this page is like for like.`],
      ["Too few \"same song in another video\" examples",
        `In the quick look, a Shazam song code was trusted only when heard twice in the same video. That left only ${ov(sm.model).same ?? "–"} same-song pairs across videos in its group, and ${ov(sm.baseline_all).same ?? "–"} over all 5 groups. <b>Fix:</b> a code is also trusted when it's heard in 2 or more different videos, since two independent answers agreeing is strong evidence. That gives <b>${ov(v1.model).same ?? "–"}</b> same-song pairs across videos.`],
      ["Short stretches borrowed sound from their neighbour",
        `The first full run scored only <b>${f3(touch(v1.model).auc)}</b> on the touching test, far below the no-learning method (${f3(touch(v1.baseline).auc)}). The cause: a stretch shorter than 6 s has no slice fully inside it, so the slice centred on it was used, and that slice reached into the next song. Two different touching songs then shared audio and looked alike. <b>Fix:</b> a short stretch is fingerprinted from its own audio only, repeated to fill the slice. Touching rose to <b>${f3(touch(v1b.model).auc)}</b>, and the halves test rose from ${f3(halves(v1.model))} to ${f3(halves(v1b.model))}, because its different-song side includes those touching neighbours. Touching is still its weakest test: the two same-song pairs it gets wrong there are 3–5 s stretches of one video.`],
      ["The slice length changed which videos were held out",
        "Videos that share a song are grouped by their stretches long enough to hold a slice. With 3-second slices, more short stretches counted, so the groups came out differently, and the 3 s and 10 s versions were checked on other videos and pairs than the first design. Their first results looked better than the first design's, but that was partly a different test. <b>Fix:</b> the groups are always made from stretches of 6.5 s or more, whatever the slice length. Both versions were thrown away and trained again; only the re-runs are shown."]];
    box.innerHTML = "<ol>" + items.map(([t, d], i) => `<li><b>${t}.</b> ${d}<div class="scroll"><svg id="fpm-d${i}" viewBox="0 0 900 170" style="min-width:600px;margin-top:6px" role="img" aria-label="Drawing of mistake ${i + 1}"></svg></div></li>`).join("") + "</ol>";
  })();

  // ------------------------------------------------------------------ every version
  (function () {
    const t = $("fpv-table"); if (!t || !FPV.length) return;
    const heat = (v, lo, hi) => (v == null ? "" : `background:color-mix(in srgb, var(--c-det) ${Math.round(Math.max(0, Math.min(1, (v - lo) / (hi - lo))) * 55)}%, transparent)`);
    t.innerHTML = `<thead><tr><th>Version</th>${TESTS.map((x) => `<th>${x.name}</th>`).join("")}<th>Learned numbers</th></tr></thead>`;
    const tb = h("tbody");
    const rows = FPV.map((v) => ({ name: v.name, desc: v.desc, res: FPM[v.k].model, n: v.k === "small" ? "327,601" : "1,240,289" }));
    rows.push({ name: "No learning", desc: "Average, spread and change per pitch row; nothing trained.", res: (FPM.v1b || {}).baseline, n: "0" });
    const cols = TESTS.map((x) => rows.map((r) => tv(r.res, x)).filter((v) => v != null));
    rows.forEach((r) => {
      const tr = h("tr");
      tr.innerHTML = `<td><b>${r.name}</b><span class="runs" style="white-space:normal">${r.desc}</span></td>` +
        TESTS.map((x, i) => { const v = tv(r.res, x); const best = v != null && v === Math.max(...cols[i]); return `<td class="c" style="${heat(v, Math.min(...cols[i]), Math.max(...cols[i]))}">${best ? "<b>" + f3(v) + "</b>" : f3(v)}</td>`; }).join("") +
        `<td>${r.n}</td>`;
      tb.append(tr);
    });
    t.append(tb);
    // chart: one row per test, a dot per version, a tick for no learning
    const box = $("fpv-chart"), W = 900, rowH = 46, l = 250, pw = 520, top = 34;
    const svg = S("svg", { viewBox: `0 0 ${W} ${top + TESTS.length * rowH + 50}`, style: "min-width:640px", role: "img", "aria-label": "Every fingerprint version on every test" });
    const lo = 0.6, hi = 1.0, Xp = (v) => l + ((v - lo) / (hi - lo)) * pw;
    for (let v = lo; v <= hi + 1e-9; v += 0.05) { svg.append(S("line", { x1: Xp(v), x2: Xp(v), y1: top - 6, y2: top + TESTS.length * rowH, stroke: "var(--line)", "stroke-width": 0.6 })); svg.append(S("text", { x: Xp(v), y: 16, "text-anchor": "middle", "font-size": 11, class: "muted" }, v.toFixed(2))); }
    TESTS.forEach((x, i) => {
      const y = top + i * rowH + 22;
      svg.append(S("text", { x: 6, y: y + 4, "font-size": 12.5, "font-weight": 700 }, x.name));
      const b = tv((FPM.v1b || {}).baseline, x);
      if (b != null) { svg.append(S("line", { x1: Xp(Math.max(lo, b)), x2: Xp(Math.max(lo, b)), y1: y - 12, y2: y + 12, stroke: "var(--fg)", "stroke-width": 3 })); }
      FPV.forEach((v, j) => { const val = tv(FPM[v.k].model, x); if (val == null) return;
        const c = S("circle", { cx: Xp(Math.max(lo, val)), cy: y + (j - 2.5) * 3, r: 6, fill: SONGC[j], stroke: "var(--panel)", "stroke-width": 1 }); c.append(S("title", {}, `${v.name}: ${f3(val)}`)); svg.append(c); });
    });
    const ly = top + TESTS.length * rowH + 20;
    FPV.forEach((v, j) => { const x = 6 + j * 145; svg.append(S("circle", { cx: x + 6, cy: ly, r: 6, fill: SONGC[j] })); svg.append(S("text", { x: x + 16, y: ly + 4, "font-size": 11.5 }, v.name)); });
    svg.append(S("line", { x1: 6, x2: 6, y1: ly + 14, y2: ly + 30, stroke: "var(--fg)", "stroke-width": 3 })); svg.append(S("text", { x: 14, y: ly + 26, "font-size": 11.5 }, "no learning (below 0.60 is drawn at 0.60)"));
    box.innerHTML = ""; box.append(h("div", { class: "scroll" }, svg));
    const R = (k) => FPM[k] && FPM[k].model;
    const val = (k, i) => tv(R(k), TESTS[i]);
    const halvesAll = FPV.map((v) => val(v.k, 0)), otherAll = FPV.map((v) => val(v.k, 1));
    const bl = (FPM.v1b || {}).baseline;
    $("fpv-say").innerHTML = `<p><b>What it shows.</b></p><ul>
<li><b>Every version is far better than no learning</b> on the two big tests: halves ${f3(Math.min(...halvesAll))}–${f3(Math.max(...halvesAll))} against ${f3(tv(bl, TESTS[0]))}, and same song in another video ${f3(Math.min(...otherAll))}–${f3(Math.max(...otherAll))} against ${f3(tv(bl, TESTS[1]))}. The in-network fingerprint managed at most 0.74 on the halves test.</li>
<li><b>The versions are about equal</b> on those two tests. The differences are a few thousandths to two hundredths, about what a second training of the same version would give.</li>
<li><b>Slice length matters for short stretches.</b> 3-second slices did best on the pause (${f3(val("win3b", 2))}) and touching (${f3(val("win3b", 3))}) tests; 10-second slices did worst there (${f3(val("win10b", 2))}, ${f3(val("win10b", 3))}). Shorter slices fit inside short stretches.</li>
<li><b>Training on short repeated pieces didn't help</b> short stretches (touching ${f3(val("tile", 3))}, the same as the half-width version). <b>Without the sound tweaks</b> it did as well as with them (touching even ${f3(val("noaug", 3))}), and it does as well in the decision test below too. The tweaks made no measurable difference anywhere: these videos are all the same kind of reels, so a model that never heard a tilted or talked-over copy still copes.</li>
<li><b>No learning beats every version only on the touching test</b> (${f3(tv(bl, TESTS[3]))}). It measures the overall sound colour, and two touching songs usually differ in that, while one song continues with the same colour. With only ${(tn(R("v1b"), TESTS[3]) || {}).same ?? "–"} same-song pairs, that test is very shaky.</li>
</ul><p>Since these checks can't separate the versions, the deciding test is the next one: which version helps the final yes/no most.</p>`;
  })();

  // ------------------------------------------------------------------ the 7 numbers, live on a toy likeness square
  (function () {
    const cv = $("fpi-cv"); if (!cv) return;
    // Each video: segments [start, end, kind] with kind = song index or "t" (talk). One slice per second.
    const VIDS = {
      talky: { len: 90, segs: [[0, 35, 0], [35, 55, "t"], [55, 90, 0]], peaks: [35, 55], truth: "one song" },
      pause: { len: 90, segs: [[0, 40, 0], [40, 50, "t"], [50, 90, 1]], peaks: [40, 50], truth: "two songs" },
      back: { len: 90, segs: [[0, 30, 0], [30, 45, "t"], [45, 90, 0]], peaks: [30, 45], truth: "one song" },
      touch: { len: 90, segs: [[0, 45, 0], [45, 90, 1]], peaks: [45], truth: "two songs" } };
    let key = "talky";
    function kindAt(v, t) { const s = v.segs.find(([a, b]) => t >= a && t < b); return s ? s[2] : v.segs[v.segs.length - 1][2]; }
    function music(v, t) { let m = 0, n = 0; for (let x = t - 3; x < t + 3; x += 0.5) { n++; if (kindAt(v, Math.max(0, Math.min(v.len - 0.01, x))) !== "t") m++; } return m / n; }
    function like(v, a, b) {
      // made-up likenesses: same song ~0.85, different songs ~0.25, talk vs anything ~0.1, talk vs talk ~0.55
      const ka = kindAt(v, a), kb = kindAt(v, b), r = (Math.sin(a * 12.9898 + b * 78.233) * 43758.5453) % 1, n = (Math.abs(r) - 0.5) * 0.12;
      const mixA = music(v, a), mixB = music(v, b);
      let base = ka === "t" && kb === "t" ? 0.55 : ka === "t" || kb === "t" ? 0.1 : ka === kb ? 0.86 : 0.25;
      if (ka !== "t" && kb !== "t" && (mixA < 1 || mixB < 1)) base = base * Math.min(mixA, mixB) + 0.1 * (1 - Math.min(mixA, mixB));
      return Math.max(-0.2, Math.min(1, base + n));
    }
    const pct = (arr, p) => { const s = [...arr].sort((x, y) => x - y); return s.length ? s[Math.min(s.length - 1, Math.floor((p / 100) * (s.length - 1)))] : 1; };
    function draw() {
      const v = VIDS[key], only = $("fpi-music").checked, ctx = cv.getContext("2d"), W = cv.width, H = cv.height;
      const cen = []; for (let t = 3; t <= v.len - 3; t += 1) cen.push(t);
      const keep = cen.filter((t) => music(v, t) > 0.5);
      const use = only && keep.length >= 2 ? keep : cen;
      ctx.clearRect(0, 0, W, H);
      const N = cen.length, side = H - 40, cell = side / N, x0 = 40, y0 = 10, hi = css("--c-det");
      for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
        const used = use.includes(cen[i]) && use.includes(cen[j]);
        ctx.fillStyle = hi; ctx.globalAlpha = used ? Math.max(0.03, like(v, cen[i], cen[j])) : 0.02;
        ctx.fillRect(x0 + j * cell, y0 + i * cell, Math.ceil(cell), Math.ceil(cell));
      }
      ctx.globalAlpha = 1;
      // the timeline along the top-left edges
      v.segs.forEach(([a, b, k]) => {
        const ia = Math.max(0, a - 3), ib = Math.min(N, b - 3);
        ctx.fillStyle = k === "t" ? css("--line-strong") : css(k === 0 ? "--c-det" : "--c-resolve");
        ctx.fillRect(x0 + ia * cell, y0 + side + 6, (ib - ia) * cell - 1, 10);
        ctx.fillRect(x0 - 16, y0 + ia * cell, 10, (ib - ia) * cell - 1);
      });
      ctx.strokeStyle = css("--line-strong"); ctx.strokeRect(x0, y0, side, side);
      // legend at the right
      ctx.fillStyle = css("--fg"); ctx.font = "13px system-ui, sans-serif";
      const lx = x0 + side + 30;
      ctx.fillText("Along the edges: the video's time.", lx, 30);
      ctx.fillText("Blue/green = songs, grey = talk.", lx, 50);
      ctx.fillText(only ? "Faded rows/columns: slices that" : "Every slice is compared.", lx, 80);
      if (only) ctx.fillText("aren't mostly music (left out).", lx, 98);
      // the 7 numbers
      const s2 = use.filter((_, i) => i % 2 === 0), far = [];
      s2.forEach((a, i) => s2.forEach((b, j) => { if (j > i && Math.abs(a - b) >= 8) far.push(like(v, a, b)); }));
      const stretch = (a, b) => use.filter((t) => t - 3 >= a - 0.5 && t + 3 <= b + 0.5);
      const simS = (A, B) => (A.length && B.length ? mean(A.flatMap((a) => B.map((b) => like(v, a, b)))) : null);
      const cuts = v.peaks.map((t) => simS(stretch(t - 12, t - 1), stretch(t + 1, t + 12))).filter((x) => x != null);
      const pauses = v.segs.filter(([a, b, k]) => k === "t" && a >= 3 && b <= v.len - 3).map(([a, b]) => simS(stretch(Math.max(0, a - 12), a), stretch(b, Math.min(v.len, b + 12)))).filter((x) => x != null);
      const nums = [pct(far, 5), pct(far, 25), far.length ? far.filter((x) => x < 0.5).length / far.length : 0,
        cuts.length ? Math.min(...cuts) : 1, cuts.filter((x) => x < 0.5).length, pauses.length ? Math.min(...pauses) : 1, pauses.filter((x) => x < 0.5).length];
      const lab = ["Whole video: likeness at the bottom 5%", "Whole video: likeness at the bottom 25%", "Whole video: share of pairs below 0.5",
        "At predicted changes: lowest likeness", "At predicted changes: how many below 0.5", "Across pauses: lowest likeness", "Across pauses: how many below 0.5"];
      const looks = nums[0] < 0.5 || nums[5] < 0.5;
      $("fpi-say").innerHTML = `<div class="tablewrap"><table class="matrix"><tbody>${lab.map((l, i) => `<tr><td>${l}</td><td class="c">${i === 4 || i === 6 ? n0(nums[i]) : i === 2 ? pc(nums[i]) : nums[i].toFixed(2)}</td></tr>`).join("")}</tbody></table></div>
<p style="margin:6px 0 0">This video is really <b>${v.truth}</b>. To a reader of these 7 numbers it looks like <b>${looks ? "two songs or more" : "one song"}</b>${(looks ? "two" : "one") === v.truth.split(" ")[0] ? " ✓" : " ✗"}.${(key === "talky" || key === "back") && !only ? " The talk slices are unlike everything, so the likenesses drop even though there's only one song. That's why the mostly-music rule was added: tick the box." : ""}${key === "touch" ? " No pause here, so the two pause numbers say nothing; the whole-video and song-change numbers carry the evidence." : ""}</p>`;
    }
    $("fpi-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; key = b.dataset.k; [...$("fpi-seg").children].forEach((x) => x.classList.toggle("on", x === b)); draw(); });
    $("fpi-music").addEventListener("change", draw);
    G.onTheme(draw); draw();
  })();

  // ------------------------------------------------------------------ does it help?
  (function () {
    const box = $("fph-out"); if (!box) return;
    const S1 = NETS.filter((n) => !n.stage);
    const all = (n) => gS0("combo_p3_s0_fp", n.k, "BTLF", "mlp"), mus = (n) => gS0("combo_p3_s0_fpm", n.k, "BTLF", "mlp"), none = (n) => gS0("combo_p3_s0_fp", n.k, "BTL", "mlp");
    const tAll = (n) => (GRID.find((x) => x.file === "combo_p3_s0_fp" && x.recipe === n.k && x.inputs === "BTLF" && x.model === "mlp") || {}).talk_flagged;
    const tNone = (n) => (GRID.find((x) => x.file === "combo_p3_s0_fp" && x.recipe === n.k && x.inputs === "BTL" && x.model === "mlp") || {}).talk_flagged;
    const tMus = (n) => (GRID.find((x) => x.file === "combo_p3_s0_fpm" && x.recipe === n.k && x.inputs === "BTLF" && x.model === "mlp") || {}).talk_flagged;
    const first = `<p><b>First check: all slices vs mostly-music slices</b> (first training run of each network only, first fingerprint design, the live final formula: small neural net over the basic inputs + caption + length, with and without the 7 numbers). "Talky singles flagged" is the share of single-song videos with talk that the formula flags, at the app's flagging setting (as far down the list as at least 70% of the flagged videos are really multi-song).</p>
<div class="tablewrap"><table class="matrix"><thead><tr><th>Network</th><th>No fingerprint</th><th>+ 7 numbers, all slices</th><th>+ 7 numbers, mostly-music slices</th><th>Talky singles flagged: none / all / mostly-music</th></tr></thead><tbody>
${S1.map((n) => `<tr><td>${n.name}</td><td class="c">${f3(none(n))}</td><td class="c">${f3(all(n))}</td><td class="c"><b>${f3(mus(n))}</b></td><td class="c">${pc(tNone(n))} / ${pc(tAll(n))} / ${pc(tMus(n))}</td></tr>`).join("")}
</tbody></table></div>
<p class="note">The talky-singles share here is the final formula's (from the formula tests), not the network-only measure in the next chapter, which uses the simple formula.</p>`;
    // all versions x networks, BTLF mlp, 3 runs
    const rows = S1.map((n) => {
      const vals = FPV.map((v) => g3(n.k, "BTLF", "mlp", v.k));
      return { n, none: g3(n.k, "BTL", "mlp", ""), vals };
    });
    const flat = rows.flatMap((r) => r.vals.map((x) => x && x.ap)).filter((v) => v != null), lo = Math.min(...flat), hi = Math.max(...flat);
    const heat = (v) => (v == null ? "" : `background:color-mix(in srgb, var(--c-det) ${Math.round(Math.max(0, Math.min(1, (v - lo) / (hi - lo || 1))) * 55)}%, transparent)`);
    const second = `<p><b>The full check</b> (all 3 training runs of each network, each fingerprint version, mostly-music slices, the live final formula). Each cell is the decision score averaged over the 3 runs; the small numbers under it are the 3 runs.</p>
<div class="tablewrap"><table class="matrix heat"><thead><tr><th>Network</th><th>No fingerprint</th>${FPV.map((v) => `<th>${v.name}</th>`).join("")}</tr></thead><tbody>
${rows.map((r) => `<tr><td>${r.n.name}</td><td class="c">${f3(r.none && r.none.ap)}<span class="runs">${r.none ? r.none.per_run.map(f3).join(" ") : ""}</span></td>${r.vals.map((x) => `<td class="c" style="${heat(x && x.ap)}">${f3(x && x.ap)}<span class="runs">${x ? x.per_run.map(f3).join(" ") : ""}</span></td>`).join("")}</tr>`).join("")}
</tbody></table></div>`;
    const gain = (k) => { const r = rows.find((x) => x.n.k === k); return mean(r.vals.map((x) => x && x.ap).filter((v) => v != null)) - r.none.ap; };
    const vm = FPV.map((v, j) => ({ v, m: mean(rows.map((r) => r.vals[j] && r.vals[j].ap).filter((x) => x != null)) })).sort((a, b) => b.m - a.m);
    const third = `<p><b>What it shows.</b></p><ul>
<li><b>The fingerprint is the biggest gain of this whole round.</b> Averaged over its versions, it adds ${f3(gain("p3-live"))} to the live recipe, ${f3(gain("p3-nm"))} with the no-music output, ${f3(gain("p3-div"))} with the divider rule and ${f3(gain("p3-ins"))} with the inside rule. It helps most where the network was weakest at pauses, which is exactly its job.</li>
<li><b>Mostly-music slices beat all slices</b> on ${S1.filter((n) => mus(n) > all(n)).length} of the 4 networks, and lowered talky single-song videos flagged on ${S1.filter((n) => tMus(n) < tAll(n)).length} of 4.</li>
<li><b>Fingerprint versions barely differ here either.</b> Average over the networks: ${vm.map((x) => `${x.v.name} ${f3(x.m)}`).join(", ")}. The spread between versions is about the spread between training runs of one version. The half-width one is the only one that is consistently a little lower.</li>
</ul>`;
    box.innerHTML = first + second + third;
  })();

  // ------------------------------------------------------------------ the round: the list of networks
  (function () {
    const box = $("r5-list"); if (!box) return;
    box.innerHTML = `<ul>${NETS.filter((n) => !n.stage).map((n) => `<li><b>${n.name}.</b> ${n.desc}</li>`).join("")}</ul><p>Then four more, with the no-music output on its own branch (<a href="#r5-branches">below</a>).</p>`;
  })();

  // ------------------------------------------------------------------ every measure
  const MEAS = [
    ["Decision score (simple formula, 16 basic inputs)", (r) => r.ap, f3, "higher"],
    ["Song changes inside music found (of " + ((P3["live-s0"] || {}).cuts || {}).of + ")", (r) => r.cuts && r.cuts.found, n0, "higher"],
    ["… of those less than 3 s apart", (r) => r.cuts && r.cuts.by_spacing && r.cuts.by_spacing["<3s"], pc, "higher"],
    ["How often a marked change is real", (r) => r.cuts && r.cuts.precision, (v) => (v == null ? "–" : v.toFixed(2)), "higher"],
    ["False marks at music edges", (r) => r.cuts && r.cuts.edge_fp, n0, "lower"],
    ["False marks inside music", (r) => r.cuts && r.cuts.music_fp, n0, "lower"],
    ["Talky single-song videos flagged", (r) => r.talk_flagged, pc, "lower"],
    ["No music caught, at 2% of music wrongly marked", (r) => r.nomusic && r.nomusic.head_caught, pc, "higher"]];
  function measTable(tid, nets, showRuns) {
    const t = $(tid); if (!t) return;
    t.innerHTML = `<thead><tr><th>Measure</th>${nets.map((n) => `<th style="white-space:normal;min-width:110px">${n.short}</th>`).join("")}</tr></thead>`;
    const tb = h("tbody");
    MEAS.forEach(([lab, pick, fmt, better]) => {
      const vals = nets.map((n) => avg(n, pick)), ok = vals.filter((v) => v != null);
      const best = ok.length ? (better === "higher" ? Math.max(...ok) : Math.min(...ok)) : null;
      const tr = h("tr");
      tr.innerHTML = `<td>${lab}</td>` + nets.map((n, i) => {
        const v = vals[i], runs = showRuns ? `<span class="runs">${each(n, pick).map(fmt).join(" · ")}</span>` : "";
        return `<td class="c">${v != null && v === best ? "<b>" + fmt(v) + "</b>" : fmt(v)}${runs}</td>`;
      }).join("");
      tb.append(tr);
    });
    const gtr = h("tr"); gtr.innerHTML = `<td>The separate no-music model the app uses now, same measure</td>` + nets.map((n) => `<td class="c">${pc(avg(n, (r) => r.nomusic && r.nomusic.gap_caught) ?? avg(NK["p3-nm"], (r) => r.nomusic && r.nomusic.gap_caught))}</td>`).join("");
    tb.append(gtr);
    t.append(tb);
  }
  const S1 = NETS.filter((n) => !n.stage);
  function drawMeas() { measTable("r5m-table", S1, $("r5m-runs").checked); }
  if ($("r5m-runs")) { $("r5m-runs").addEventListener("change", drawMeas); drawMeas(); }
  (function () {
    const box = $("r5m-say"); if (!box) return;
    const a = (k, pick) => avg(NK[k], pick);
    const ap = (r) => r.ap, fd = (r) => r.cuts && r.cuts.found, ed = (r) => r.cuts && r.cuts.edge_fp, pr = (r) => r.cuts && r.cuts.precision, tk = (r) => r.talk_flagged, nm = (r) => r.nomusic && r.nomusic.head_caught;
    box.innerHTML = `<p class="note">Bold = best in its row. Values are averages of the 3 training runs (tick the box to see each one). The live recipe's first run is the live model itself.</p>
<p><b>What it shows.</b></p><ul>
<li><b>On its own, the live recipe is still the best at finding song changes and at the decision score</b> (${f3(a("p3-live", ap))}). Adding the no-music output costs a little: ${f3(a("p3-nm", ap))}, ${n0(a("p3-live", fd) - a("p3-nm", fd))} fewer changes found, ${n0(a("p3-nm", ed) - a("p3-live", ed))} more false marks at music edges.</li>
<li><b>Your divider rule is the cleanest by far:</b> ${n0(a("p3-div", ed))} false marks at music edges instead of ${n0(a("p3-live", ed))}, more of its marks are real (${a("p3-div", pr).toFixed(2)} vs ${a("p3-live", pr).toFixed(2)}), and fewer talky singles flagged (${pc(a("p3-div", tk))} vs ${pc(a("p3-live", tk))}). In exchange it finds ${n0(a("p3-live", fd) - a("p3-div", fd))} fewer changes, and its decision score is lower (${f3(a("p3-div", ap))}).</li>
<li><b>The inside rule</b> is clean too, but lowest on changes found and on the decision score: the same result as in the first round.</li>
<li><b>The no-music output itself is excellent</b> on every network: it catches ${pc(a("p3-nm", nm))} of no-music time when only 2% of music is wrongly marked, against ${pc(avg(NK["p3-nm"], (r) => r.nomusic && r.nomusic.gap_caught))} for the separate no-music model the app uses now. That alone is a reason to want it.</li>
<li><b>Training runs differ.</b> The no-music network's decision score ranged ${each(NK["p3-nm"], ap).map(f3).join(", ")} over its 3 runs, so differences of 0.01 between networks are within luck.</li></ul>`;
  })();

  // ------------------------------------------------------------------ the branches: drawing + table
  (function () {
    const svg = $("r5b-svg"); if (!svg) return;
    const opts = [{ k: "p3-nm", br: "head", t: "Shares everything" }, ...NETS.filter((n) => n.stage).map((n) => ({ k: n.k, br: n.br, t: n.short }))];
    let sel = "p3-nm-head-valve";
    const seg = $("r5b-seg");
    opts.forEach((o) => seg.append(h("button", { type: "button", "data-k": o.k, class: o.k === sel ? "on" : "" }, o.t[0].toUpperCase() + o.t.slice(1))));
    const box = (x, y, w, hh, t, c, extra = {}) => { const g = S("g"); g.append(S("rect", Object.assign({ x, y, width: w, height: hh, rx: 8, fill: `color-mix(in srgb, ${c} 20%, var(--panel))`, stroke: c, "stroke-width": 1.6 }, extra))); t.split("\n").forEach((l, i, a) => g.append(S("text", { x: x + w / 2, y: y + hh / 2 + 4 - (a.length - 1) * 7 + i * 14, "text-anchor": "middle", "font-size": 12, "font-weight": 700 }, l))); svg.append(g); };
    const line = (d, dash) => svg.append(S("path", { d, fill: "none", stroke: "var(--line-strong)", "stroke-width": 1.8, "stroke-dasharray": dash || null }));
    const valve = (x, y) => { svg.append(S("circle", { cx: x, cy: y, r: 10, fill: "var(--panel)", stroke: "var(--warn)", "stroke-width": 2.2 })); svg.append(S("path", { d: `M${x - 5} ${y - 4}l5 8l5 -8`, fill: "none", stroke: "var(--warn)", "stroke-width": 2 })); };
    function draw() {
      svg.innerHTML = "";
      const o = opts.find((x) => x.k === sel), br = o.br;
      box(10, 100, 110, 50, "Sound\npicture", "var(--c-sources)");
      box(150, 100, 120, 50, "Encoder", "var(--c-det)");
      box(300, 100, 120, 50, "Projection", "var(--c-det)");
      box(450, 100, 140, 50, "6 time layers", "var(--c-review)");
      line("M120 125h30"); line("M270 125h30"); line("M420 125h30");
      // shared outputs
      box(700, 20, 200, 40, "Song change here?", "var(--c-multi)");
      box(700, 75, 200, 40, "Multi-song piece?", "var(--c-multi)");
      line("M590 125C640 125 650 40 700 40"); line("M590 125C640 125 650 95 700 95");
      // no-music branch
      const nmC = "var(--ok)";
      if (br === "head" || br === "valve") {
        if (br === "valve") { box(640, 175, 80, 40, "2 own\nlayers", nmC, { "stroke-dasharray": "6 4" }); line("M590 125C615 125 610 195 640 195"); valve(615, 165); line("M720 195h20"); box(740, 175, 160, 40, "No music here?", nmC); }
        else { line("M590 125C640 125 650 195 700 195"); box(700, 175, 200, 40, "No music here?", nmC); }
      } else if (br === "tcn" || br === "tcn-valve") {
        line("M420 125C440 125 440 205 470 205"); box(470, 185, 140, 40, "6 own time layers", nmC, { "stroke-dasharray": "6 4" });
        if (br === "tcn-valve") valve(440, 170);
        line("M610 205h90"); box(700, 185, 200, 40, "No music here?", nmC);
      } else if (br === "proj") {
        line("M270 125C285 125 285 215 300 215"); box(300, 195, 120, 40, "Own projection", nmC, { "stroke-dasharray": "6 4" });
        line("M420 215h30"); box(450, 195, 140, 40, "6 own time layers", nmC, { "stroke-dasharray": "6 4" });
        line("M590 215h110"); box(700, 195, 200, 40, "No music here?", nmC);
      }
      svg.append(S("text", { x: 10, y: 250, "font-size": 11.5, class: "muted" }, "Dashed boxes: parts only the no-music output uses. Orange valve: its lesson can't flow back into the shared parts."));
      const n = NK[sel] || NK["p3-nm"];
      $("r5b-say").innerHTML = `<b>${n.name}.</b> ${sel === "p3-nm" ? "The plain version from the table above: one small output reading the shared time layers, and its lesson trains everything shared." : n.desc}`;
    }
    seg.addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; sel = b.dataset.k; [...seg.children].forEach((x) => x.classList.toggle("on", x === b)); draw(); });
    draw();
    measTable("r5b-table", [NK["p3-live"], NK["p3-nm"], ...NETS.filter((x) => x.stage)], false);
    const a = (k, pick) => avg(NK[k], pick), ap = (r) => r.ap, fd = (r) => r.cuts && r.cuts.found, ed = (r) => r.cuts && r.cuts.edge_fp, nm = (r) => r.nomusic && r.nomusic.head_caught;
    const same = each(NK["p3-nm-head-valve"], ap).map((v, i) => v === each(NK["p3-live"], ap)[i]);
    $("r5b-out").innerHTML = `<p><b>What it shows.</b></p><ul>
<li><b>No branch gives everything at once.</b> The branches that keep the no-music output's lesson connected (own time layers ${pc(a("p3-nm-tcn", nm))}, own projection ${pc(a("p3-nm-proj", nm))}) keep its excellent catch, but still find fewer song changes than the live recipe (${n0(a("p3-nm-tcn", fd))} and ${n0(a("p3-nm-proj", fd))} vs ${n0(a("p3-live", fd))}). Own time layers behind a valve sits in between (${n0(a("p3-nm-tcn-valve", fd))} found, ${pc(a("p3-nm-tcn-valve", nm))} caught).</li>
<li><b>The valve on the output leaves the network exactly as it was.</b> Its song-change results match the live recipe's${same.filter(Boolean).length >= 2 ? `, and in ${same.filter(Boolean).length} of 3 training runs the decision score is identical to the last digit` : ""}: with the valve, nothing the no-music output learns can reach the shared layers, so the shared part trains exactly as the live recipe did. It is, in effect, <b>the live network plus a no-music reader on top</b>. The price: the reader can only use what the network already learned for other jobs, so it catches ${pc(a("p3-nm-head-valve", nm))}, not ~80%. That's still well above the separate no-music model's ${pc(avg(NK["p3-nm"], (r) => r.nomusic && r.nomusic.gap_caught))}.</li>
<li>So the earlier "the no-music output costs a little" is real. It comes from its lesson pulling the shared layers towards its own job. Wherever that pull is blocked, the cost disappears, and so does part of the no-music skill.</li></ul>`;
  })();

  // ------------------------------------------------------------------ every final formula on every network
  (function () {
    const t = $("r5f-table"); if (!t) return;
    const fpSel = $("r5f-fp");
    FPV.forEach((v) => fpSel.append(h("option", { value: v.k }, v.name)));
    fpSel.value = "v1b";
    function draw() {
      const model = $("r5f-model").value, fp = fpSel.value;
      const cols = [["B", ""], ["BT", ""], ["BTL", ""], ["BF", fp], ["BTF", fp], ["BTLF", fp]];
      const rows = NETS.map((n) => ({ n, cells: cols.map(([inp, f]) => g3(n.k, inp, model, f)) }));
      const vals = rows.flatMap((r) => r.cells.map((c) => c && c.ap)).filter((v) => v != null), lo = Math.min(...vals), hi = Math.max(...vals);
      const heat = (v) => (v == null ? "" : `background:color-mix(in srgb, var(--c-det) ${Math.round(Math.max(0, Math.min(1, (v - lo) / (hi - lo || 1))) * 55)}%, transparent)`);
      t.innerHTML = `<thead><tr><th>Network</th>${cols.map(([inp, f]) => `<th style="white-space:normal;min-width:100px">${INW[inp]}${f ? "" : ""}</th>`).join("")}</tr></thead>`;
      const tb = h("tbody");
      rows.forEach((r, i) => {
        if (i === 4) { const g = h("tr", { class: "grp" }); g.innerHTML = `<td colspan="${cols.length + 1}">The no-music output on its own branch</td>`; tb.append(g); }
        if (i === 0) { const g = h("tr", { class: "grp" }); g.innerHTML = `<td colspan="${cols.length + 1}">Live recipe and the three rules</td>`; tb.append(g); }
        const best = Math.max(...r.cells.map((c) => (c ? c.ap : -1)));
        const tr = h("tr");
        tr.innerHTML = `<td>${r.n.name}</td>` + r.cells.map((c) => `<td class="c" style="${heat(c && c.ap)}">${c ? (c.ap === best ? "<b>" + f3(c.ap) + "</b>" : f3(c.ap)) + `<span class="runs">${c.per_run.map(f3).join(" ")}</span>` : "<span class='muted'>not run</span>"}</td>`).join("");
        tb.append(tr);
      });
      t.append(tb);
      $("r5f-note").textContent = "Each cell: average of the 3 training runs (5 groups × 3 re-splits each); small numbers = each run. Bold = best in the row. \"Not run\": the branch networks were only scored with the two fingerprint versions that were ahead at the time (first design and short repeated pieces), and only with all inputs.";
    }
    $("r5f-model").addEventListener("change", draw); fpSel.addEventListener("change", draw); draw();
    const m = (k, fp) => { const r = g3(k, fp ? "BTLF" : "BTL", "mlp", fp || ""); return r && r.ap; };
    const best = NETS.map((n) => ["v1b", "tile"].map((v) => ({ n, v, ap: m(n.k, v) }))).flat().filter((x) => x.ap != null).sort((a, b) => b.ap - a.ap);
    const vName = (k) => (FPV.find((v) => v.k === k) || {}).name;
    $("r5f-say").innerHTML = `<p><b>What it shows</b> (live final formula, all inputs):</p><ul>
<li><b>Without the fingerprint</b>: ${[...NETS].sort((x, y) => (m(y.k) || 0) - (m(x.k) || 0)).map((n) => `${n.short} ${f3(m(n.k))}`).join(", ")}. The live recipe and the two valve networks (whose shared parts can't be changed by the no-music lesson) lead; the divider and inside rules trail.</li>
<li><b>With the fingerprint</b> the order changes, and everything moves up. Top 5: ${best.slice(0, 5).map((x) => `${x.n.short} with ${vName(x.v).toLowerCase()} ${f3(x.ap)}`).join("; ")}. The live recipe gets ${f3(m("p3-live", "v1b"))}–${f3(m("p3-live", "tile"))}.</li>
<li><b>Why the valve network gains more than the live recipe</b>, even though its network is the same: the 7 fingerprint numbers compare only mostly-music slices, and "mostly music" comes from the no-music output when the network has one. The valve network's reader is better at that than the separate no-music model, so the fingerprint compares better slices.</li>
<li><b>Most differences among the top networks are smaller than the training-run spread</b> (look at the small numbers). The valve network with short-repeated-pieces fingerprints stands out mostly for being <b>steady</b>: its 3 runs are within a few thousandths of each other.</li></ul>`;
  })();

  // ------------------------------------------------------------------ what it means
  (function () {
    const box = $("r5-means-box"); if (!box) return;
    const m = (k, fp, inp = "BTLF") => { const r = g3(k, fp ? inp : "BTL", "mlp", fp || ""); return r && r.ap; };
    const a = (k, pick) => avg(NK[k], pick), fd = (r) => r.cuts && r.cuts.found, ed = (r) => r.cuts && r.cuts.edge_fp, nm = (r) => r.nomusic && r.nomusic.head_caught;
    box.innerHTML = `<div class="tablewrap"><table class="where"><thead><tr><th>Option</th><th>Decision score (live formula + fingerprint)</th><th>Song changes found · false marks at edges</th><th>No music caught</th><th>In words</th></tr></thead><tbody>
<tr><td><b>Recommended:</b> the live network unchanged + a no-music reader behind a valve + the fingerprint model (mostly-music slices) + the live formula with the 7 numbers</td><td>${f3(m("p3-nm-head-valve", "tile"))} (${f3(m("p3-nm-head-valve", "v1b"))} with the first design)</td><td>${n0(a("p3-nm-head-valve", fd))} · ${n0(a("p3-nm-head-valve", ed))} (same as live)</td><td>${pc(a("p3-nm-head-valve", nm))}</td><td>The highest and steadiest score. It finds song changes exactly as well as today's model, because the network doesn't change, and adds a no-music reader that beats the separate no-music model.</td></tr>
<tr><td>Divider rule + fingerprint</td><td>${f3(m("p3-div", "tile"))} (${f3(m("p3-div", "v1b"))})</td><td>${n0(a("p3-div", fd))} · <b>${n0(a("p3-div", ed))}</b></td><td>${pc(a("p3-div", nm))}</td><td>About the same score, with by far the cleanest marks and the best no-music output, but ${n0(a("p3-live", fd) - a("p3-div", fd))} fewer song changes found. The better pick if exact song-change marks start to matter (for example, cutting a video into its songs).</td></tr>
<tr><td>No-music output shared + fingerprint</td><td>${f3(m("p3-nm", "tile"))} (${f3(m("p3-nm", "v1b"))})</td><td>${n0(a("p3-nm", fd))} · ${n0(a("p3-nm", ed))}</td><td>${pc(a("p3-nm", nm))}</td><td>As good a score and the best no-music output, but the most false marks at edges.</td></tr>
<tr><td>Live recipe + fingerprint</td><td>${f3(m("p3-live", "tile"))} (${f3(m("p3-live", "v1b"))})</td><td>${n0(a("p3-live", fd))} · ${n0(a("p3-live", ed))}</td><td>(uses the separate model: ${pc(avg(NK["p3-nm"], (r) => r.nomusic && r.nomusic.gap_caught))})</td><td>The smallest change from today, but its mostly-music choice relies on the weaker separate no-music model.</td></tr>
<tr><td>What's live now (no fingerprint)</td><td>${f3(m("p3-live"))}</td><td>${n0(a("p3-live", fd))} · ${n0(a("p3-live", ed))}</td><td>${pc(avg(NK["p3-nm"], (r) => r.nomusic && r.nomusic.gap_caught))}</td><td>For comparison, on the same videos.</td></tr>
</tbody></table></div>
<p><b>Nothing here changed the app.</b> Putting any of these live needs your yes. It would also take some building: a final fingerprint model trained on all your videos, the app fingerprinting every video (a slice per second), the 7 numbers in the app's code, retraining the final formula, and the usual replay check on the app's stored videos before switching.</p>`;
  })();
})();
