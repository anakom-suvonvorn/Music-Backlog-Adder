// experiments.html: every drawing, table and chart. Numbers come ONLY from GUIDE.experiments (generated
// from the result files) and GUIDE.detector; words from EXP (experiments-data.js). If a number is missing
// (a run still training), the page says so instead of inventing one.
(function () {
  const G = GUIDE, h = G.h, E = G.experiments || {}, D = G.detector || {}, X = window.EXP;
  const RUNS = E.runs || {}, GRID = E.grid || [];
  const ns = "http://www.w3.org/2000/svg";
  const S = (tag, attrs, text) => { const e = document.createElementNS(ns, tag); for (const [k, v] of Object.entries(attrs || {})) if (v != null) e.setAttribute(k, v); if (text != null) e.textContent = text; return e; };
  const f3 = (v) => (v == null || isNaN(v) ? "–" : v.toFixed(3));
  const mean = (a) => (a && a.length ? a.reduce((s, v) => s + v, 0) / a.length : null);
  const $ = (id) => document.getElementById(id);
  const RK = Object.fromEntries(X.R.map((r) => [r.k, r]));

  // ------------------------------------------------------------------ data access
  // One procedure everywhere: rows from 5-fold x 3 re-split files. The link-source check on the app's
  // network was done with 5 re-splits (combo_kind); those rows are only used where nothing else exists.
  function cell(gkey, inputs, model) {
    const rows = GRID.filter((r) => r.recipe === gkey && r.inputs === inputs && r.model === model);
    return rows.find((r) => r.resplits === 3) || rows[0] || null;
  }
  function bestRow(gkey, model) {
    let b = null;
    GRID.forEach((r) => { if (r.recipe === gkey && r.resplits === 3 && (!model || r.model === model) && (!b || r.ap > b.ap)) b = r; });
    return b;
  }
  const hasGrid = (gkey) => GRID.some((r) => r.recipe === gkey);
  const fullGrid = (gkey) => new Set(GRID.filter((r) => r.recipe === gkey).map((r) => r.inputs)).size > 8;
  const runOf = (name) => RUNS[name] || null;
  const doneRuns = (rec) => rec.runs.filter((r) => RUNS[r]);
  function avgRuns(rec, pick) { const v = doneRuns(rec).map((r) => pick(RUNS[r])).filter((x) => x != null && !isNaN(x)); return v.length ? mean(v) : null; }
  const MODELW = { simple: "simple formula", mlp: "small neural net", trees: "boosted trees" };
  const APP = cell("base", "B", "simple");
  const BAND = APP ? [Math.min(...APP.per_run), Math.max(...APP.per_run), APP.ap] : [0.716, 0.722, 0.719];

  // ------------------------------------------------------------------ toy ranking
  function apOf(order) { let hit = 0, sum = 0; order.forEach((y, i) => { if (y) { hit++; sum += hit / (i + 1); } }); return hit ? sum / hit : 0; }
  (function () {
    const PRE = { perfect: [0, 1, 2, 3], ours: [0, 1, 5, 9], random: [2, 8, 13, 18] };
    let toy = [];
    const svg = $("toy-svg");
    function set(k) { toy = Array(20).fill(0); PRE[k].forEach((i) => (toy[i] = 1)); draw(); }
    function draw() {
      svg.innerHTML = "";
      svg.append(S("text", { x: 10, y: 14, "font-size": 11.5, class: "muted" }, "highest number  →"), S("text", { x: 850, y: 14, "font-size": 11.5, class: "muted", "text-anchor": "end" }, "←  lowest number"));
      toy.forEach((y, i) => {
        const g = S("g", { class: "rank-sq", tabindex: 0, role: "button", "aria-label": `Video at place ${i + 1}, ${y ? "multi-song" : "single-song"}: move up` });
        g.append(S("rect", { x: 10 + i * 42, y: 22, width: 36, height: 36, rx: 6, fill: y ? "var(--c-det)" : "var(--panel-2)", stroke: y ? "var(--c-det)" : "var(--line-strong)" }));
        g.append(S("text", { x: 28 + i * 42, y: 45, "text-anchor": "middle", "font-size": 12, fill: y ? "#fff" : "var(--muted)", "font-weight": 700 }, y ? "M" : "S"));
        g.append(S("text", { x: 28 + i * 42, y: 76, "text-anchor": "middle", "font-size": 10.5, class: "muted" }, String(i + 1)));
        const up = () => { if (i > 0) { [toy[i - 1], toy[i]] = [toy[i], toy[i - 1]]; draw(); } };
        g.addEventListener("click", up); g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); up(); } });
        svg.append(g);
      });
      const walk = $("toy-walk"); walk.innerHTML = "";
      let hit = 0;
      toy.forEach((y, i) => { if (y) { hit++; walk.append(h("span", {}, `M at place ${i + 1}: ${hit}/${i + 1} = ${(hit / (i + 1)).toFixed(2)}`)); } });
      const ap = apOf(toy);
      $("toy-say").innerHTML = `Average of those: <b class="big-num" style="font-size:22px">${ap.toFixed(3)}</b> &nbsp;` +
        (ap > 0.99 ? "Perfect: every multi-song video above every single-song one." : ap > 0.6 ? "Most multi-song videos near the top, a couple further down. Roughly where the detector is." : ap > 0.35 ? "Multi-song videos spread through the list." : "Scattered: about what guessing gets with 1 in 5 multi-song.");
    }
    document.querySelectorAll("#toy-presets button").forEach((b) => b.addEventListener("click", () => {
      document.querySelectorAll("#toy-presets button").forEach((x) => x.classList.toggle("on", x === b)); set(b.dataset.k);
    }));
    set("ours");
  })();

  // ------------------------------------------------------------------ the real list
  (function () {
    const o = D.oof, rs = $("real-svg"), say = $("real-say");
    if (!o || !o.y || !(o.chosen || o.plain)) { say.textContent = "No held-out scores found (run scripts/build_guide_data.py)."; return; }
    const sc = o.chosen || o.plain;
    const rows = o.y.map((y, i) => ({ y, s: sc[i] })).sort((a, b) => b.s - a.s);
    const n = rows.length, W = 880 / n, thr = o.threshold;
    let cut = rows.findIndex((r) => r.s < thr); if (cut < 0) cut = n;
    rows.forEach((r, i) => rs.append(S("rect", { x: 10 + i * W, y: r.y ? 24 : 48, width: Math.max(W - 0.3, 0.8), height: 40, fill: r.y ? "var(--c-det)" : "var(--line-strong)", "fill-opacity": r.y ? 1 : 0.7 })));
    rs.append(S("line", { x1: 10 + cut * W, x2: 10 + cut * W, y1: 14, y2: 96, stroke: "var(--fg)", "stroke-width": 1.5, "stroke-dasharray": "4 3" }));
    rs.append(S("text", { x: 14 + cut * W, y: 108, "font-size": 11.5 }, `← flagged (${cut})   ·   not flagged →`));
    rs.append(S("text", { x: 10, y: 14, "font-size": 11.5, class: "muted" }, "highest number →"));
    rs.append(S("text", { x: 890, y: 14, "font-size": 11.5, class: "muted", "text-anchor": "end" }, "pink = really multi-song · grey = really single-song"));
    const ys = rows.map((r) => r.y), pos = ys.reduce((a, b) => a + b, 0), tp = ys.slice(0, cut).reduce((a, b) => a + b, 0);
    say.innerHTML = `This is the app's detector as it is now (the best network's recipe with the small neural net + caption model + length, live since 4 December), each of your ${o.y.length} labelled videos scored held out with one split into 5 groups. Score of this one list: <b>${apOf(ys).toFixed(3)}</b>. The app flags the ${cut} left of the dashed line: ${tp} of them really multi-song (${G.pct(tp / cut)} right), catching ${tp} of the ${pos} multi-song videos (${G.pct(tp / pos)}). Pink bars far right are multi-song videos it misses; grey ones on the left are false flags.`;
  })();

  // ------------------------------------------------------------------ how one score is made
  (function () {
    const svg = $("pipe-svg");
    const g = (k) => { const e = S("g", { "data-k": k }); svg.append(e); return e; };
    const vids = g("vids folds"), FOLDC = ["var(--c-det)", "var(--c-resolve)", "var(--c-review)", "var(--c-sources)", "var(--c-multi)"];
    // 441 squares, 90 of them multi (pink); fold colours as an outline from step 2.
    for (let i = 0; i < 441; i++) {
      const x = 10 + (i % 21) * 7.4, y = 40 + Math.floor(i / 21) * 7.4, multi = (i * 37) % 441 < 90;
      vids.append(S("rect", { x, y, width: 6, height: 6, rx: 1, fill: multi ? "var(--c-det)" : "var(--line-strong)", "fill-opacity": multi ? 1 : 0.55 }));
      const f = S("rect", { x: x - 0.6, y: y - 0.6, width: 7.2, height: 7.2, rx: 1.4, fill: "none", stroke: FOLDC[(i * 7) % 5], "stroke-width": 1.2, "data-from": 2 });
      vids.append(f);
    }
    vids.append(S("text", { x: 10, y: 28, "font-size": 12, "font-weight": 700 }, "441 labelled videos"));
    vids.append(S("text", { x: 10, y: 214, "font-size": 11, class: "muted" }, "pink = multi-song (90)"));
    vids.append(S("text", { x: 10, y: 230, "font-size": 11, class: "muted", "data-from": 2 }, "outline colour = its group (5)"));
    const nets = g("nets");
    for (let k = 0; k < 5; k++) {
      const y = 36 + k * 36;
      nets.append(S("rect", { x: 205, y, width: 150, height: 28, rx: 6, class: "pbox", style: `--pc:${FOLDC[k]};--ps:var(--panel-2)` }));
      nets.append(S("text", { x: 280, y: y + 18, "text-anchor": "middle", "font-size": 11.5 }, `network without group ${k + 1}`));
    }
    nets.append(S("text", { x: 280, y: 228, "text-anchor": "middle", "font-size": 11, class: "muted" }, "each scores only its left-out group"));
    const inputs = g("inputs");
    inputs.append(S("rect", { x: 385, y: 70, width: 120, height: 110, rx: 8, class: "pbox p-resolve" }));
    ["every video:", "21–47 numbers", "(curve summaries,", "caption, length)"].forEach((t, i) => inputs.append(S("text", { x: 445, y: 100 + i * 17, "text-anchor": "middle", "font-size": i ? 11.5 : 12.5, "font-weight": i ? 400 : 700 }, t)));
    const form = g("formula");
    for (let k = 0; k < 5; k++) {
      const y = 36 + k * 36;
      form.append(S("rect", { x: 535, y, width: 150, height: 28, rx: 6, class: "pbox p-det" }));
      form.append(S("text", { x: 610, y: y + 18, "text-anchor": "middle", "font-size": 11.5 }, `formula without group ${k + 1}`));
    }
    form.append(S("text", { x: 610, y: 228, "text-anchor": "middle", "font-size": 11, class: "muted" }, "→ every video gets a held-out score"));
    const rs = g("resplit");
    [0, 1, 2].forEach((k) => { rs.append(S("rect", { x: 715 + k * 8, y: 60 + k * 8, width: 92, height: 70, rx: 7, class: "pbox p-det" })); });
    rs.append(S("text", { x: 777, y: 106, "text-anchor": "middle", "font-size": 12, "font-weight": 700 }, "3 re-splits"));
    rs.append(S("text", { x: 777, y: 160, "text-anchor": "middle", "font-size": 11.5 }, "→ average"));
    const runs = g("runs");
    [0, 1, 2].forEach((k) => {
      runs.append(S("rect", { x: 850, y: 50 + k * 42, width: 100, height: 32, rx: 7, class: "pbox p-review" }));
      runs.append(S("text", { x: 900, y: 70 + k * 42, "text-anchor": "middle", "font-size": 11.5 }, `training run ${k + 1}`));
    });
    runs.append(S("text", { x: 900, y: 196, "text-anchor": "middle", "font-size": 12, "font-weight": 700 }, "→ shown one by one"));
    runs.append(S("text", { x: 900, y: 212, "text-anchor": "middle", "font-size": 11.5 }, "and averaged"));
    [["M175 130H200"], ["M358 125H382"], ["M508 125H532"], ["M688 125H712"], ["M825 110H846"]].forEach(([d]) => svg.append(S("path", { d, class: "wire", "marker-end": "url(#pipe-ah)" })));
    const defs = S("defs"); defs.innerHTML = '<marker id="pipe-ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" class="arrowhead"/></marker>'; svg.prepend(defs);
    svg.append(S("text", { x: 480, y: 280, "text-anchor": "middle", "font-size": 12, class: "muted" }, "nothing ever scores a video it learned from"));
  })();

  // ------------------------------------------------------------------ dot plots
  // rows: {label, aps (filled, one per training run), ghost (hollow, one per run), id, head, note}
  function apPlot(box, rows, opt = {}) {
    const all = rows.flatMap((r) => [...(r.aps || []), ...(r.ghost || [])]).filter((v) => v != null);
    const LO = opt.lo ?? Math.floor((Math.min(...all, BAND[0]) - 0.005) * 100) / 100;
    const HI = opt.hi ?? Math.ceil((Math.max(...all, BAND[1]) + 0.005) * 100) / 100;
    const LW = opt.labelW || 330, PW = opt.plotW || 470, W = LW + PW + 120, RH = opt.rowH || 30, top = 42;
    let H = top + 10; rows.forEach((r) => (H += r.head ? 30 : RH));
    const svg = S("svg", { viewBox: `0 0 ${W} ${H}`, style: `min-width:${opt.minW || 700}px`, role: "img", "aria-label": opt.label || "Scores" });
    const Xp = (v) => LW + ((Math.max(LO, Math.min(HI, v)) - LO) / (HI - LO)) * PW;
    if (!opt.noBand) {
      svg.append(S("rect", { x: Xp(BAND[0]), y: top - 6, width: Xp(BAND[1]) - Xp(BAND[0]), height: H - top, fill: "var(--c-det-soft)" }));
      svg.append(S("text", { x: Xp(BAND[2]), y: 32, "text-anchor": "middle", "font-size": 11.5, fill: "var(--c-det)", "font-weight": 700 }, opt.bandLabel || "November network, simple formula"));
    }
    const step = HI - LO > 0.25 ? 0.05 : HI - LO > 0.12 ? 0.02 : 0.01;
    for (let v = Math.ceil(LO / step) * step; v <= HI + 1e-9; v += step) {
      svg.append(S("line", { x1: Xp(v), x2: Xp(v), y1: top - 6, y2: H - 4, stroke: "var(--line)", "stroke-width": 0.6 }));
      svg.append(S("text", { x: Xp(v), y: 15, "text-anchor": "middle", "font-size": 11.5, class: "muted" }, v.toFixed(2)));
    }
    let y = top;
    rows.forEach((r) => {
      if (r.head) { svg.append(S("text", { x: 4, y: y + 20, "font-size": 12, "font-weight": 700, fill: "var(--c-det)", "letter-spacing": ".05em" }, r.head.toUpperCase())); y += 30; return; }
      const g = S("g", { style: r.id ? "cursor:pointer" : null });
      g.append(S("rect", { x: 0, y, width: W, height: RH, fill: "transparent" }));
      const lab = r.label.length > 52 ? r.label.slice(0, 50) + "…" : r.label;
      g.append(S("text", { x: 4, y: y + 19, "font-size": 13 }, lab));
      const aps = (r.aps || []).filter((v) => v != null), gh = (r.ghost || []).filter((v) => v != null);
      [[aps, "var(--line-strong)", "var(--fg)"], [gh, "var(--c-det)", "var(--c-det)"]].forEach(([vs, line, tick]) => {
        if (vs.length > 1) g.append(S("line", { x1: Xp(Math.min(...vs)), x2: Xp(Math.max(...vs)), y1: y + 14, y2: y + 14, stroke: line, "stroke-width": 1.6 }));
        if (vs.length) { const m = mean(vs); g.append(S("line", { x1: Xp(m), x2: Xp(m), y1: y + 4, y2: y + 24, stroke: tick, "stroke-width": 2 })); }
      });
      aps.forEach((v) => g.append(S("circle", { cx: Xp(v), cy: y + 14, r: 6, fill: "var(--fg)", "fill-opacity": 0.75, stroke: "var(--panel)", "stroke-width": 1 })));
      gh.forEach((v) => g.append(S("circle", { cx: Xp(v), cy: y + 14, r: 5.5, fill: "var(--panel)", stroke: "var(--c-det)", "stroke-width": 2 })));
      const t = [aps.length ? f3(mean(aps)) : null, gh.length ? f3(mean(gh)) : null].filter(Boolean).join(" → ");
      g.append(S("text", { x: LW + PW + 10, y: y + 19, "font-size": 12.5, class: "muted" }, r.note || t || "not run yet"));
      g.append(S("title", {}, `${r.label}\n${aps.length ? "filled: " + aps.map(f3).join(", ") : ""}${gh.length ? "\nhollow: " + gh.map(f3).join(", ") : ""}`));
      if (r.id && opt.onClick) g.addEventListener("click", () => opt.onClick(r.id));
      svg.append(g); y += RH;
    });
    box.innerHTML = ""; box.append(h("div", { class: "scroll" }, svg));
  }
  const simpleRuns = (rec) => (cell(rec.grid, "B", "simple") || {}).per_run || [];
  apPlot($("dice"), ["app", "clean", "divider", "wide", "best"].map((k) => RK[k]).map((rec) => ({ label: `${rec.name} (${simpleRuns(rec).length} runs)`, aps: simpleRuns(rec) })),
    { labelW: 400, plotW: 380, minW: 660, label: "The same recipe, trained 3 times" });

  // ------------------------------------------------------------------ the network, part by part
  const NP = E.net_parts || null;
  const LIVE_O = { width: 96, nm_head: false, id_dim: 0, id_detach: false, enc_extra: false, proj2: 0, tcn_layers: 5, id_branch: "head",
    clean: false, real_gaps: false, policy: "legacy", sec_share: 0, pieces: "legacy", crop_labels: false, id_weight: 0.3 };
  function optsOf(rec) { const r = doneRuns(rec).map((n) => RUNS[n])[0]; return Object.assign({}, LIVE_O, (r && r.options) || {}, rec.opt || {}); }
  function shapeOf(rec) {
    if (!NP) return null;
    for (const run of rec.runs) { const i = NP.shape_of_run[run]; if (i != null) return NP.shapes[i]; }
    return null;
  }
  const netPick = $("net-pick");
  // The live network (since 4 Dec) = the best network's recipe trained on all 525 labels: same
  // structure and settings, so its drawing comes from that recipe's runs; scores aren't on this
  // page's scale (more labels), so it has no grid of its own.
  RK.live = Object.assign({}, RK.best, { k: "live", name: "The live network (in the app since 4 December)",
    desc: "The best network's recipe (clean pieces + real pauses + longer context + your marked sections), trained once more on all 525 of your labelled videos (130 multi-song) and switched on in the app on 4 December. Same structure as \"… longer context + your sections\" below." });
  { const og = h("optgroup", { label: "In the app" });
    og.append(h("option", { value: "live" }, "The live network (since 4 December)"));
    og.append(h("option", { value: "app" }, "The November network (live until 4 December)"));
    netPick.append(og); }
  X.ROUNDS.forEach((rn, ri) => {
    const og = h("optgroup", { label: rn });
    X.R.filter((r) => r.round === ri).forEach((r) => og.append(h("option", { value: r.k }, r.name + (doneRuns(r).length ? "" : " (still training)"))));
    netPick.append(og);
  });
  let netSel = "live", partSel = "encoder";
  const PART_INFO = {
    sound: (o, s) => `<h4>The sound picture</h4><p>The audio, resampled to 16,000 samples a second, becomes a <span class="t" data-t="spectrogram">spectrogram</span>: <b>64 rows of pitch</b> (low at the bottom), one column every 32 ms (about <b>31 columns a second</b>). Bright = loud. The network reads it <b>60 seconds at a time</b> (1,875 columns); longer videos are read in overlapping 60-s pieces and the curves are averaged where pieces overlap. This picture is a real one, from one of your videos.</p>`,
    encoder: (o, s) => `<h4>The encoder: spotting sound patterns</h4><p>Four blocks. Each block has ${o.enc_extra ? "<b>4</b>" : "<b>2</b>"} layers of small pattern detectors, each looking at a 3 × 3 patch (3 pitch rows × 3 columns), followed by a "shrink" step that keeps the strongest value in each 2 × 2 patch. The first block learns 16 simple patterns (a drum hit, a held note), the next 32, then 64 and 64 combinations of those ("a beat with a bass line"). After the four shrinks, 64 pitch rows have become 4, and 8 columns (0.256 s) have become 1: <b>one step = a quarter second</b>, described by 4 × 64 = <b>256 numbers</b>.${o.enc_extra ? " This version has 2 extra pattern layers in every block (your idea), without extra shrinking." : ""}</p><p class="small muted">Learned numbers: ${G.fmt(s && s.parts.encoder)}.</p>`,
    projection: (o, s) => `<h4>The projection: one description per moment</h4><p>For every quarter second, the 256 numbers are mixed into a shorter list of <b>${o.width}</b> numbers ("width ${o.width}")${o.proj2 ? `, in two steps (256 → ${o.proj2} → ${o.width}, your idea)` : ""}. From here on, everything works with this one list per moment.</p><p class="small muted">Learned numbers: ${G.fmt(s && s.parts.projection)}.</p>`,
    time: (o, s) => `<h4>The time layers: comparing before with after</h4><p>A song change only makes sense in context. Each of the <b>${o.tcn_layers}</b> layers lets every moment look at 5 moments around it, spaced ${(s ? s.dilations : []).join(", ")} steps apart (one layer each), and adds what it found to what it already had. Stacked, they let each moment see about <b>±${s ? s.reach_s : "?"} s</b> around it. Anything further away is out of sight, which matters for "song A, long pause, song B".${o.tcn_layers > 5 ? " This version has the 6th layer (your idea 3), doubling the reach." : ""}</p><p class="small muted">Learned numbers: ${G.fmt(s && s.parts["time layers"])}.</p>`,
    sc: (o, s) => `<h4>The song-change output</h4><p>For every quarter second, one number: the chance a song changes here. Its high points ("peaks", above 0.5) become the predicted song changes, which the app uses to pick Shazam's probe spots, and its peaks are summarised for the final formula. Taught with the marks from the rule at pauses (${o.policy === "legacy" ? "the old rule" : o.policy === "inside" ? "the inside rule" : "your divider rule"} here).</p><p class="small muted">Learned numbers: ${G.fmt(s && s.parts["song-change head"])} (one weight per number of the moment's description, plus one).</p>`,
    multi: (o, s) => `<h4>The multi-song output</h4><p>Gives each moment an "importance" weight, takes the weighted average of all moments' descriptions in the 60-s piece, and turns that into one number: "is this piece multi-song?". The app keeps the highest over a video's pieces. Taught with "this clip has 2+ songs" yes or no${o.crop_labels ? " (here per 60-s crop, from your marks)" : ""}.</p><p class="small muted">Learned numbers: ${G.fmt(s && s.parts["multi-song head"])}.</p>`,
    nm: (o, s) => `<h4>The no-music output</h4><p>For every quarter second, the chance there's no music here (talk, silence). It sees ±${s ? s.reach_s : 16} s of context, where the separate no-music model sees about 3 s. Taught from the no-music stretches you marked and from the made-up clips' glued-in pauses; its lesson counts 0.5 next to the others.</p><p class="small muted">Learned numbers: ${G.fmt(s && s.parts["no-music head"])}.</p>`,
    fp: (o, s) => `<h4>The fingerprint output</h4><p>For every quarter second, a list of <b>32 numbers</b> that should be the same for the same song (see "How the fingerprint is trained"). ${o.id_branch === "head" ? (o.id_detach ? "Here it reads the shared time layers through a one-way valve, with 2 layers of its own." : "Here it shares every layer with the other outputs, so its lesson also changes them.") : o.id_branch === "tcn" ? "Here it has its own time layers, branching off after the shared projection." : "Here it has its own projection and time layers, branching off right after the encoder."} ${o.id_detach ? "One-way valve: its lesson can't change the shared parts." : "No valve: its lesson also changes the shared parts it reads from."} Lesson weight ${o.id_weight}.</p><p class="small muted">Learned numbers: ${G.fmt(s && (s.parts["fingerprint head"] || 0) + (s.parts["fingerprint's own time layers"] || 0) + (s.parts["fingerprint's own projection"] || 0))} (head${s && s.parts["fingerprint's own time layers"] ? " + own time layers" : ""}${s && s.parts["fingerprint's own projection"] ? " + own projection" : ""}).</p>`,
    valve: () => `<h4>The one-way valve</h4><p>The fingerprint reads what flows past here, but its lesson's "how to change" signal is stopped here on its way back. Everything still trains at the same time, from scratch.</p>`,
  };
  function drawNet() {
    const rec = RK[netSel], o = optsOf(rec), s = shapeOf(rec), svg = $("net-svg"), live = LIVE_O;
    svg.innerHTML = "";
    const defs = S("defs"); defs.innerHTML = '<marker id="net-ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" class="arrowhead"/></marker>'; svg.append(defs);
    const wire = (d, cls) => svg.append(S("path", { d, class: "wire" + (cls ? " " + cls : ""), "marker-end": "url(#net-ah)" }));
    const part = (k, st, box, lines, cls) => {
      const g = S("g", { class: `part ${cls || "p-det"}${st ? " " + st : ""}${partSel === k ? " sel" : ""}`, tabindex: 0, role: "button" });
      g.append(S("rect", { class: "pbox", x: box[0], y: box[1], width: box[2], height: box[3], rx: 9 }));
      lines.forEach((t, i) => g.append(S("text", { x: box[0] + box[2] / 2, y: box[1] + 18 + i * 15, "text-anchor": "middle", "font-size": i ? 11 : 12.5, "font-weight": i ? 400 : 700 }, t)));
      if (st) g.append(S("text", { class: st === "chg" ? "tagchg" : "tagadd", x: box[0] + 4, y: box[1] - 4 }, st === "chg" ? "CHANGED" : "ADDED"));
      const pick = () => { partSel = k; drawNet(); };
      g.addEventListener("click", pick); g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
      svg.append(g); return g;
    };
    // the sound picture: a real spectrogram from the guide's first example video
    const ex = (D.examples || [])[0];
    const sp = part("sound", null, [10, 120, 104, 170], ["Sound picture"], "p-det");
    if (ex && ex.mel) {
      try {
        const m = ex.mel, bin = atob(m.b64), cols = Math.min(m.cols, 234), c = document.createElement("canvas");
        c.width = cols; c.height = m.bands; const ctx = c.getContext("2d"), img = ctx.createImageData(cols, m.bands);
        for (let b = 0; b < m.bands; b++) for (let t = 0; t < cols; t++) {
          const v = bin.charCodeAt(b * m.cols + t), p = ((m.bands - 1 - b) * cols + t) * 4;
          img.data[p] = 40 + v * 0.8; img.data[p + 1] = 20 + v * 0.45; img.data[p + 2] = 70 + v * 0.55; img.data[p + 3] = 255;
        }
        ctx.putImageData(img, 0, 0);
        sp.append(S("image", { href: c.toDataURL(), x: 16, y: 146, width: 92, height: 92, preserveAspectRatio: "none" }));
      } catch (e) { /* no picture, the box still works */ }
    }
    sp.append(S("text", { x: 62, y: 256, "text-anchor": "middle", "font-size": 10.5 }, "64 pitch rows"));
    sp.append(S("text", { x: 62, y: 270, "text-anchor": "middle", "font-size": 10.5 }, "× 31 columns/s"));
    sp.append(S("text", { x: 62, y: 284, "text-anchor": "middle", "font-size": 10.5 }, "60 s at a time"));
    // encoder
    const encSt = o.enc_extra ? "chg" : null;
    const eg = part("encoder", encSt, [132, 100, 266, 210], ["Encoder: spotting sound patterns"]);
    const HS = [128, 96, 64, 40], CH = [16, 32, 64, 64], SH = ["32 × 937", "16 × 468", "8 × 234", "4 × 234"];
    HS.forEach((hh, i) => {
      const x = 144 + i * 64, y = 205 - hh / 2;
      for (let k = 2; k >= 0; k--) eg.append(S("rect", { x: x + k * 3, y: y - k * 3, width: 44, height: hh, rx: 3, fill: "var(--panel)", stroke: "var(--c-det)", "stroke-width": 1 }));
      eg.append(S("text", { x: x + 22, y: 209, "text-anchor": "middle", "font-size": 12, "font-weight": 700 }, CH[i]));
      eg.append(S("text", { x: x + 25, y: 285, "text-anchor": "middle", "font-size": 9.5, class: "muted" }, SH[i]));
    });
    eg.append(S("text", { x: 265, y: 300, "text-anchor": "middle", "font-size": 10, class: "muted" }, `patterns per block · pitch × time after each shrink${o.enc_extra ? " · 4 layers/block" : " · 2 layers/block"}`));
    wire("M114 205H130");
    // projection
    const pj = part("projection", o.width !== live.width || o.proj2 ? "chg" : null, [418, 140, 84, 130], ["Projection", "256 →", o.proj2 ? `${o.proj2} →` : "", `${o.width} numbers`, "per ¼ s"].filter(Boolean));
    wire("M398 205H416");
    // time layers: one bar per layer, length = what a moment can see after that layer
    const tl = part("time", o.tcn_layers !== live.tcn_layers || o.width !== live.width ? "chg" : null, [524, 92, 180, 226], ["Time layers"]);
    const dil = s ? s.dilations : Array.from({ length: o.tcn_layers }, (_, i) => 2 ** i);
    let reach = 0;
    dil.forEach((d, i) => {
      // each layer looks 2 x d steps (of 0.256 s) each way; full bar width = +/-32.3 s (6 layers)
      reach += 2 * d * 0.256; const y = 122 + i * 30, w = Math.max(6, (reach / 32.3) * 160);
      tl.append(S("rect", { x: 614 - w / 2, y: y, width: w, height: 10, rx: 3, fill: "var(--c-det)", "fill-opacity": 0.25 + 0.12 * i }));
      tl.append(S("text", { x: 530, y: y + 22, "font-size": 9.5, class: "muted" }, `layer ${i + 1}: steps ${d} apart · sees ±${reach.toFixed(1)} s`));
    });
    tl.append(S("line", { x1: 614, x2: 614, y1: 116, y2: 300, stroke: "var(--fg)", "stroke-dasharray": "2 3", "stroke-width": 0.8 }));
    wire("M502 205H522");
    // heads
    const heads = [["sc", "Song-change output", "chance of a change, every ¼ s", true, null],
      ["multi", "Multi-song output", "one number per 60-s piece", true, o.crop_labels ? "chg" : null],
      ["nm", "No-music output", "chance of no music, every ¼ s", o.nm_head, "add"],
      ["fp", "Fingerprint output", "32 numbers every ¼ s", o.id_dim > 0, "add"]];
    let hy = 96;
    heads.forEach(([k, t, sub, on, st]) => {
      if (!on) return;
      const own = k === "fp" && o.id_branch !== "head";
      const y = own ? 400 : hy;
      part(k, k === "sc" ? (o.policy !== live.policy ? "chg" : null) : st, [770, y, 170, 48], [t, sub], k === "nm" ? "p-bg" : k === "fp" ? "p-multi" : "p-det");
      if (!own) { wire(`M704 205C735 205 740 ${y + 24} 768 ${y + 24}`); hy += 62; }
    });
    if (o.id_dim > 0 && o.id_branch === "head" && o.id_detach) {
      const fy = 96 + 62 * (2 + (o.nm_head ? 1 : 0)) + 24;
      const vg = part("valve", "add", [736, fy - 12, 26, 24], [""], "p-multi");
      vg.append(S("path", { d: `M742 ${fy}h14M749 ${fy - 7}v14`, stroke: "var(--c-multi)", "stroke-width": 2.2 }));
    }
    // the fingerprint's own branch, on a lower lane
    if (o.id_dim > 0 && o.id_branch !== "head") {
      const fromX = o.id_branch === "proj" ? 398 : 502, fromY = o.id_branch === "proj" ? 290 : 262;
      const ownProj = o.id_branch === "proj";
      if (ownProj) part("projection", "add", [418, 380, 84, 76], ["Own", "projection", `256 → ${o.width}`], "p-multi");
      part("time", "add", [524, 380, 180, 76], ["Own time layers", `${dil.length} layers · ±${s ? s.reach_s : "?"} s`, "(same shape as the shared ones)"], "p-multi");
      const vx = ownProj ? 404 : 510;
      wire(`M${fromX} ${fromY}V${ownProj ? 360 : 352}`);
      if (o.id_detach) {
        const vy = ownProj ? 364 : 360;
        const vg = part("valve", "add", [vx - 13, vy - 4, 26, 24], [""], "p-multi");
        vg.append(S("path", { d: `M${vx - 7} ${vy + 8}h14M${vx} ${vy + 1}v14`, stroke: "var(--c-multi)", "stroke-width": 2.2 }));
        svg.append(S("text", { x: vx + 18, y: vy + 12, "font-size": 10.5, fill: "var(--c-multi)" }, "one-way valve"));
      }
      wire(ownProj ? "M404 386V418H416" : "M510 386V418H522");
      if (ownProj) wire("M502 418H522");
      wire("M704 418H768");
    }
    // size bar, to scale
    if (s) {
      const P = s.parts, keys = Object.keys(P), tot = s.total, W = 980;
      let x = 10;
      const COL = { encoder: "var(--c-det)", projection: "var(--c-resolve)", "time layers": "var(--c-review)", "fingerprint's own time layers": "var(--c-multi)", "fingerprint's own projection": "var(--c-multi)" };
      svg.append(S("text", { x: 10, y: 474, "font-size": 11.5, "font-weight": 700 }, `Learned numbers: ${G.fmt(tot)} in total (bar to scale)`));
      keys.forEach((k, i) => {
        const w = (P[k] / tot) * W;
        svg.append(S("rect", { x, y: 480, width: Math.max(w, 1.5), height: 14, fill: COL[k] || "var(--fg)", "fill-opacity": 0.75 }, null));
        if (w > 60) svg.append(S("text", { x: x + 4, y: 491, "font-size": 10, fill: "#fff" }, `${k} ${G.fmt(P[k])}`));
        x += w;
      });
      const small = keys.filter((k) => (P[k] / tot) * W <= 60).map((k) => `${k} ${G.fmt(P[k])}`).join(" · ");
      svg.append(S("text", { x: 990, y: 474, "font-size": 10.5, class: "muted", "text-anchor": "end" }, small));
    } else svg.append(S("text", { x: 10, y: 480, "font-size": 11.5, class: "muted" }, "Sizes appear once this network's training runs are recorded (scripts/net_parts.py)."));
    // training chips
    const ch = $("net-train"); ch.innerHTML = "";
    const chip = (t, on, chg) => ch.append(h("span", { class: (on ? "on" : "") + (chg ? " chg" : "") }, t));
    chip(o.pieces === "short" ? "very short + rapid-fire pieces" : o.pieces === "rapid" ? "rapid-fire pieces" : "normal piece lengths", true, o.pieces !== "legacy");
    chip(o.clean ? "clean pieces ✓" : "clean pieces ✗", o.clean, o.clean);
    chip(o.real_gaps ? "real pauses glued in ✓" : "real pauses ✗", o.real_gaps, o.real_gaps);
    chip(o.sec_share ? `your marked sections: ${Math.round(o.sec_share * 100)}% of pieces` : "your marked sections ✗", !!o.sec_share, !!o.sec_share);
    chip(`rule at pauses: ${o.policy === "legacy" ? "old" : o.policy === "inside" ? "inside" : "your divider"}`, true, o.policy !== "legacy");
    if (o.id_dim) chip(`fingerprint lesson weight ${o.id_weight}`, true, true);
    if (netSel === "live") chip("● live in the app since 4 December", true, false);
    else if (netSel === "app") chip("live 5 November – 4 December", true, false);
    chip(netSel === "live" ? "trained on 525 labelled videos (tests: 441)" : `${doneRuns(rec).length} of ${rec.runs.length} training runs done`, true, false);
    $("net-info").innerHTML = `<p style="margin:0 0 6px"><b>${rec.name}.</b> ${rec.desc}</p>` + (PART_INFO[partSel] ? PART_INFO[partSel](o, s) : "");
  }
  netPick.addEventListener("change", () => { netSel = netPick.value; drawNet(); });
  function showNet(k) { if (!RK[k]) return; netSel = k; netPick.value = k; drawNet(); }
  drawNet();

  // ------------------------------------------------------------------ the final formula
  const SV = E.shapes_verdict || null;
  const FF = { groups: new Set(["B", "T", "L"]), model: "mlp16", net: "best" };
  const FFMODELS = [["simple", "Simple formula (weighted sum)", null], ["mlp16", "Small neural net, 1 layer of 16, penalty 10 (what the app uses)", [16]]];
  [[4], [8], [16], [32], [64], [8, 8], [16, 8], [16, 16], [32, 16], [32, 32], [64, 32], [8, 16, 12], [16, 12, 8], [16, 16, 16], [32, 16, 8], [32, 32, 32], [64, 32, 16], [16, 16, 16, 16], [32, 16, 8, 4], [32, 32, 32, 32], [64, 32, 16, 8]]
    .forEach((s) => FFMODELS.push([`mlp:${s.join("-")}`, `Small neural net, ${s.length} layer${s.length > 1 ? "s" : ""}: ${s.join("-")}`, s]));
  FFMODELS.push(["trees", "Boosted trees", null], ["forest", "Random forest", null]);
  const ffm = $("ff-model"); FFMODELS.forEach(([k, t]) => ffm.append(h("option", { value: k }, t)));
  const ffn = $("ff-net"); X.R.filter((r) => hasGrid(r.grid)).forEach((r) => ffn.append(h("option", { value: r.k }, r.name)));
  const fg = $("ff-groups");
  X.GROUPS.forEach((gr) => {
    const id = "ffg-" + gr.g, cb = h("input", { type: "checkbox", id });
    cb.checked = FF.groups.has(gr.g); cb.disabled = !!gr.always;
    cb.addEventListener("change", () => { cb.checked ? FF.groups.add(gr.g) : FF.groups.delete(gr.g); drawFF(); });
    fg.append(h("label", { for: id, style: "margin-right:12px;white-space:nowrap" }, cb, ` ${gr.name} (${gr.n})`));
  });
  function ffPreset(k) {
    FF.groups = new Set(k === "basic" ? ["B"] : ["B", "T", "L"]); FF.model = k === "basic" ? "simple" : "mlp16"; FF.net = k === "now" ? "best" : "app";
    document.querySelectorAll("#ff-presets button").forEach((b) => b.classList.toggle("on", b.dataset.k === k));
    X.GROUPS.forEach((gr) => ($("ffg-" + gr.g).checked = FF.groups.has(gr.g)));
    ffm.value = FF.model; ffn.value = FF.net; drawFF();
  }
  document.querySelectorAll("#ff-presets button").forEach((b) => b.addEventListener("click", () => ffPreset(b.dataset.k)));
  const noPreset = () => document.querySelectorAll("#ff-presets button").forEach((b) => b.classList.remove("on"));
  ffm.addEventListener("change", () => { FF.model = ffm.value; noPreset(); drawFF(); });
  ffn.addEventListener("change", () => { FF.net = ffn.value; noPreset(); drawFF(); });
  function ffScore(inputs) {
    const rec = RK[FF.net], m = FF.model;
    if (m === "simple" || m === "trees") { const c = cell(rec.grid, inputs, m); return c && { ap: c.ap, runs: c.per_run, how: `${MODELW[m]}, 3 training runs × 3 re-splits` }; }
    if (m === "mlp16") { const c = cell(rec.grid, inputs, "mlp"); return c && { ap: c.ap, runs: c.per_run, how: "small neural net with 1 layer of 8 or 16 units and its penalty picked automatically for each split (the app's own shape came out of this), 3 training runs × 3 re-splits" }; }
    if (m.startsWith("mlp:") && SV) {
      const sh = m.slice(4), rows = SV.rows.filter((r) => r.recipe === rec.grid && r.inputs === inputs && r.family === "mlp" && (r.shape || []).join("-") === sh);
      if (!rows.length) return null;
      const b = rows.reduce((a, r) => (r.ap > a.ap ? r : a));
      return { ap: b.ap, runs: b.ap_per_run, how: `best of ${rows.length} penalties (best: ${b.penalty}); 3 runs × 3 re-splits. Picking the best penalty afterwards flatters it slightly (see the fair check)` };
    }
    if (m === "forest" && SV) {
      const rows = SV.rows.filter((r) => r.recipe === rec.grid && r.inputs === inputs && r.family === "forest");
      if (!rows.length) return null; const b = rows.reduce((a, r) => (r.ap > a.ap ? r : a));
      return { ap: b.ap, runs: b.ap_per_run, how: `best of ${rows.length} settings (${b.name})` };
    }
    return null;
  }
  function drawFF() {
    const svg = $("ff-svg"); svg.innerHTML = "";
    const order = "BCTNGLK", inputs = [...order].filter((c) => FF.groups.has(c)).join("");
    const items = []; X.GROUPS.forEach((gr) => { if (FF.groups.has(gr.g)) gr.items.forEach(([n, d]) => items.push({ g: gr.g, gname: gr.name, n, d })); });
    const N = items.length, top = 30, H = 470, sp = Math.min(18, (H - top) / Math.max(N, 1));
    const GC = { B: "var(--c-det)", C: "var(--c-review)", T: "var(--c-resolve)", N: "var(--c-bg)", G: "var(--c-sources)", L: "var(--c-multi)", K: "var(--c-yt)" };
    const ys = items.map((_, i) => top + i * sp + sp / 2);
    // group brackets + every input's name (small)
    let i0 = 0;
    X.GROUPS.forEach((gr) => {
      if (!FF.groups.has(gr.g)) return;
      const a = ys[i0] - sp / 2 + 1, b = ys[i0 + gr.n - 1] + sp / 2 - 1;
      svg.append(S("rect", { x: 4, y: a, width: 6, height: b - a, rx: 2, fill: GC[gr.g] }));
      svg.append(S("text", { x: 16, y: (a + b) / 2 + 4, "font-size": 11.5, "font-weight": 700 }, `${gr.name} (${gr.n})`));
      i0 += gr.n;
    });
    items.forEach((it, i) => {
      const c = S("circle", { cx: 200, cy: ys[i], r: Math.min(4.5, sp / 2.6), fill: GC[it.g] });
      c.append(S("title", {}, `${it.gname}: ${it.n}${it.d ? " — " + it.d : ""}`)); svg.append(c);
      if (sp >= 11) svg.append(S("text", { x: 192, y: ys[i] + 3.5, "text-anchor": "end", "font-size": Math.min(10, sp - 2), class: "muted" }, it.n.length > 26 ? it.n.slice(0, 25) + "…" : it.n));
    });
    svg.append(S("text", { x: 200, y: 18, "text-anchor": "middle", "font-size": 11.5, "font-weight": 700 }, `${N} inputs`));
    svg.append(S("text", { x: 200, y: 506, "text-anchor": "middle", "font-size": 10.5, class: "muted" }, "each rescaled to the same range first"));
    const m = FF.model, model = FFMODELS.find((x) => x[0] === m), layers = model && model[2];
    let learned = 0, cols = [];
    if (layers) {
      const xs = layers.map((_, i) => 300 + ((i + 1) * 460) / (layers.length + 1));
      cols = layers.map((n, i) => {
        const shown = Math.min(n, 32), spy = (H - top) / shown;
        return { x: xs[i], n, ys: Array.from({ length: shown }, (_, k) => top + k * spy + spy / 2) };
      });
      const all = [{ x: 200, ys }, ...cols, { x: 820, ys: [250] }];
      for (let i = 0; i < all.length - 1; i++) {
        const A = all[i], B = all[i + 1], op = Math.max(0.04, Math.min(0.35, 60 / (A.ys.length * B.ys.length)));
        A.ys.forEach((ya) => B.ys.forEach((yb) => svg.append(S("line", { x1: A.x, y1: ya, x2: B.x, y2: yb, stroke: "var(--c-det)", "stroke-opacity": op, "stroke-width": 0.7 }))));
      }
      cols.forEach((c, i) => {
        c.ys.forEach((y) => svg.append(S("circle", { cx: c.x, cy: y, r: 4, fill: "var(--panel)", stroke: "var(--c-det)", "stroke-width": 1.4 })));
        svg.append(S("text", { x: c.x, y: 18, "text-anchor": "middle", "font-size": 11.5, "font-weight": 700 }, `layer ${i + 1}: ${c.n} units`));
        if (c.n > 32) svg.append(S("text", { x: c.x, y: H + 18, "text-anchor": "middle", "font-size": 10.5, class: "muted" }, `(32 of ${c.n} drawn)`));
      });
      let prev = N; layers.forEach((n) => { learned += prev * n + n; prev = n; }); learned += prev + 1;
    } else if (m === "simple") {
      ys.forEach((y) => svg.append(S("line", { x1: 200, y1: y, x2: 560, y2: 250, stroke: "var(--c-det)", "stroke-opacity": 0.35, "stroke-width": 0.8 })));
      svg.append(S("circle", { cx: 575, cy: 250, r: 18, class: "box" })); svg.append(S("text", { x: 575, y: 256, "text-anchor": "middle", "font-size": 17 }, "Σ"));
      svg.append(S("text", { x: 575, y: 290, "text-anchor": "middle", "font-size": 11, class: "muted" }, "weight × input, added up"));
      svg.append(S("path", { d: "M593 250H806", class: "wire" }));
      learned = N + 1;
    } else {
      const forest = m === "forest";
      ys.forEach((y) => svg.append(S("line", { x1: 200, y1: y, x2: 360, y2: 250, stroke: "var(--c-det)", "stroke-opacity": 0.2 })));
      [0, 1, 2].forEach((k) => {
        const x = 390 + k * 130, y = 200;
        svg.append(S("rect", { x: x, y: y, width: 100, height: 20, rx: 4, class: "box" })); svg.append(S("text", { x: x + 50, y: y + 14, "text-anchor": "middle", "font-size": 10 }, "input > value?"));
        svg.append(S("path", { d: `M${x + 30} ${y + 20}L${x + 15} ${y + 50}M${x + 70} ${y + 20}L${x + 85} ${y + 50}`, class: "wire" }));
        svg.append(S("rect", { x: x - 5, y: y + 50, width: 40, height: 18, rx: 4, class: "box2" })); svg.append(S("rect", { x: x + 65, y: y + 50, width: 40, height: 18, rx: 4, class: "box2" }));
      });
      svg.append(S("text", { x: 585, y: 310, "text-anchor": "middle", "font-size": 12 }, forest ? "300 trees, each from a random part of the videos, vote" : "150 small trees, each fixing the previous ones' mistakes"));
      svg.append(S("path", { d: "M770 250H806", class: "wire" }));
    }
    svg.append(S("circle", { cx: 820, cy: 250, r: 12, fill: "var(--c-det)" }));
    svg.append(S("text", { x: 840, y: 246, "font-size": 12, "font-weight": 700 }, "chance"));
    svg.append(S("text", { x: 840, y: 261, "font-size": 12, "font-weight": 700 }, "multi-song"));
    svg.append(S("rect", { x: 838, y: 280, width: 150, height: 40, rx: 8, class: "pbox p-review" }));
    svg.append(S("text", { x: 913, y: 298, "text-anchor": "middle", "font-size": 11.5 }, "flag if high enough"));
    svg.append(S("text", { x: 913, y: 313, "text-anchor": "middle", "font-size": 10.5, class: "muted" }, "(app: 0.33, set at 70% right)"));
    const sc = ffScore(inputs), rec = RK[FF.net];
    $("ff-info").innerHTML = `<p style="margin:0"><b>${N} inputs</b> (${X.inputsWords(inputs)}) · <b>${model ? model[1] : ""}</b>${learned ? ` · <b>${G.fmt(learned)}</b> learned numbers` : " · learned numbers: depends on the trees grown"}.</p>` +
      (sc ? `<p style="margin:4px 0 0">Tested on <i>${rec.name}</i>: score <b>${f3(sc.ap)}</b> <span class="muted">(training runs: ${(sc.runs || []).map(f3).join(", ")}; ${sc.how})</span>.</p>`
        : `<p class="muted" style="margin:4px 0 0">This exact combination wasn't tested on <i>${rec.name}</i>${m.startsWith("mlp:") || m === "forest" ? " (the shape search used the November network and the best one, with caption + length or caption + no-music amount)" : ""}.</p>`);
    // The network doesn't change the drawing (same inputs, same formula), only what the inputs carry:
    // so show this formula + inputs on every network, the chosen one marked.
    const rows = [];
    X.ROUNDS.forEach((rn, ri) => {
      const rs = X.R.filter((r) => r.round === ri && hasGrid(r.grid));
      const got = rs.map((r) => { const save = FF.net; FF.net = r.k; const v = ffScore(inputs); FF.net = save; return [r, v]; }).filter(([, v]) => v && v.runs && v.runs.length);
      if (!got.length) return;
      rows.push({ head: rn });
      got.forEach(([r, v]) => rows.push({ id: r.k, label: (r.k === FF.net ? "▶ " : "") + r.name + (r.k === "best" ? " (the live recipe)" : ""), aps: v.runs }));
    });
    const box = $("ff-nets"); box.innerHTML = "";
    if (rows.length) {
      box.append(h("p", { class: "note", style: "margin:8px 0 2px" }, "The network changes the numbers these inputs carry, not the drawing. This formula with these inputs, on every network where it was tested (one dot per training run; ▶ = the one chosen above; click a row to choose it):"));
      apPlot(box, rows, { noBand: true, labelW: 380, plotW: 420, minW: 760, rowH: 24, onClick: (k) => { FF.net = k; ffn.value = k; noPreset(); drawFF(); } });
    }
  }
  ffPreset("now");
  (function () {
    const tb = document.querySelector("#inputs-table tbody");
    X.GROUPS.forEach((gr) => gr.items.forEach(([n, d], i) => tb.append(h("tr", {}, h("td", {}, i ? "" : `${gr.name} (${gr.n})`), h("td", {}, n), h("td", {}, d || "")))));
  })();

  // ------------------------------------------------------------------ penalty demo (a real tiny model, trained in the browser)
  (function () {
    let s = 3; const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
    const pts = (n, off) => Array.from({ length: n }, () => { const a = rnd() * 6.283, r = Math.sqrt(rnd()); const y = rnd() < 0.5 ? 1 : 0;
      const cx = y ? 0.25 : -0.2, cy = y ? 0.15 : -0.1; return { x: cx + 0.55 * r * Math.cos(a) + off * (rnd() - 0.5), y: cy + 0.55 * r * Math.sin(a) + off * (rnd() - 0.5), c: y }; });
    const train = pts(36, 0.5), test = pts(200, 0.5);
    const feats = (x, y) => [1, x, y, x * x, y * y, x * y, x * x * x, y * y * y, x * x * y, x * y * y, x ** 4, y ** 4, x * x * y * y, x ** 5, y ** 5];
    function fit(lam) {
      let w = new Array(15).fill(0);
      const F = train.map((p) => feats(p.x * 2, p.y * 2));
      for (let it = 0; it < 2500; it++) {
        const g = new Array(15).fill(0);
        F.forEach((f, i) => { const z = f.reduce((a, v, k) => a + v * w[k], 0), p = 1 / (1 + Math.exp(-z)), e = p - train[i].c; f.forEach((v, k) => (g[k] += e * v / F.length)); });
        for (let k = 0; k < 15; k++) w[k] -= 0.9 * (g[k] + (k ? lam * w[k] : 0));
      }
      return w;
    }
    const pr = (w, p) => 1 / (1 + Math.exp(-feats(p.x * 2, p.y * 2).reduce((a, v, k) => a + v * w[k], 0)));
    const svg = $("pen-svg"), r = $("pen-r");
    function draw() {
      const v = +r.value, lam = v === 0 ? 0 : 10 ** (-5 + (v / 100) * 5.5); $("pen-o").textContent = v === 0 ? "none" : lam < 0.01 ? lam.toExponential(0) : lam.toFixed(2);
      const w = fit(lam); svg.innerHTML = "";
      const X0 = (x) => 230 + x * 200, Y0 = (y) => 110 - y * 100;
      for (let gx = -1.05; gx < 1.05; gx += 0.05) for (let gy = -1.05; gy < 1.05; gy += 0.05) {
        if (pr(w, { x: gx, y: gy }) > 0.5) svg.append(S("rect", { x: X0(gx), y: Y0(gy) - 10, width: 10.5, height: 10.5, fill: "var(--c-det)", "fill-opacity": 0.13 }));
      }
      train.forEach((p) => svg.append(S("circle", { cx: X0(p.x), cy: Y0(p.y), r: 5, fill: p.c ? "var(--c-det)" : "var(--line-strong)", stroke: "var(--panel)" })));
      const acc = (set) => set.filter((p) => (pr(w, p) > 0.5) === !!p.c).length / set.length, size = Math.sqrt(w.slice(1).reduce((a, x) => a + x * x, 0));
      svg.append(S("text", { x: 480, y: 50, "font-size": 13 }, `right on the ${train.length} dots it learned from: ${G.pct(acc(train))}`));
      svg.append(S("text", { x: 480, y: 74, "font-size": 13, "font-weight": 700 }, `right on ${test.length} new dots: ${G.pct(acc(test))}`));
      svg.append(S("text", { x: 480, y: 98, "font-size": 13, class: "muted" }, `size of its weights: ${size.toFixed(1)}`));
      $("pen-say").textContent = v < 15 ? "No or tiny penalty: the shaded area twists around individual dots. It scores well on the dots it learned from, worse on new ones: memorising." :
        v > 85 ? "Huge penalty: the weights are crushed toward zero, so it can barely bend at all and calls almost everything the same. Too careful to learn." :
        "In between: a smooth shape that follows the broad pattern. Usually best on new dots. The searches below look for this sweet spot automatically.";
    }
    r.addEventListener("input", draw); draw();
  })();

  // ------------------------------------------------------------------ side models
  (function () {
    const cap = $("cap-svg");
    const bx = (svg, x, y, w, hh, t, sub, cls) => { svg.append(S("rect", { x, y, width: w, height: hh, rx: 8, class: "pbox " + cls })); svg.append(S("text", { x: x + w / 2, y: y + hh / 2 - (sub ? 2 : -4), "text-anchor": "middle", "font-size": 11.5, "font-weight": 700 }, t)); if (sub) svg.append(S("text", { x: x + w / 2, y: y + hh / 2 + 13, "text-anchor": "middle", "font-size": 10.5 }, sub)); };
    const ar = (svg, d) => svg.append(S("path", { d, class: "wire" }));
    bx(cap, 4, 60, 80, 44, "title +", "caption", "p-resolve"); bx(cap, 110, 10, 130, 50, "sentence model", "384 numbers (fixed)", "p-resolve"); bx(cap, 110, 108, 130, 50, "8 caption rules", "8 numbers", "p-resolve");
    bx(cap, 268, 58, 70, 50, "simple", "formula", "p-det"); bx(cap, 352, 58, 64, 50, "1 number", "", "p-det");
    ar(cap, "M84 76L110 40"); ar(cap, "M84 90L110 130"); ar(cap, "M240 36L268 76"); ar(cap, "M240 132L268 92"); ar(cap, "M338 83H352");
    const gap = $("gap-svg");
    bx(gap, 4, 60, 80, 44, "sound", "picture", "p-det"); bx(gap, 106, 60, 112, 44, "10 measurements", "per second", "p-bg"); bx(gap, 240, 60, 80, 44, "simple", "formula", "p-bg"); bx(gap, 336, 54, 80, 56, "no music?", "smoothed 5 s", "p-bg");
    ar(gap, "M84 82H106"); ar(gap, "M218 82H240"); ar(gap, "M320 82H336");
    gap.append(S("text", { x: 210, y: 140, "text-anchor": "middle", "font-size": 10.5, class: "muted" }, "loudness · its wobble · bass · treble · speech rhythm · flatness …"));
  })();

  // hand over to the second half of the page
  window.EXPPAGE = { G, h, E, D, X, RUNS, GRID, S, f3, mean, $, RK, cell, bestRow, hasGrid, fullGrid, doneRuns, avgRuns, MODELW, BAND, apPlot, showNet, simpleRuns };
})();
