// experiments.html, second half: the teaching demos, the fingerprint walk-through, the full table, the
// scoreboard, the stories, the searches and the summary. Numbers only from GUIDE.experiments.
(function () {
  const P = window.EXPPAGE; if (!P) return;
  const { G, h, E, X, RUNS, GRID, S, f3, mean, $, RK, cell, bestRow, hasGrid, fullGrid, doneRuns, avgRuns, BAND, apPlot, showNet, simpleRuns } = P;
  const SONGC = ["var(--c-det)", "var(--c-resolve)", "var(--c-review)", "var(--c-sources)", "var(--c-multi)", "var(--c-web)", "var(--c-yt)", "var(--c-db)"];
  const W = X.inputsWords;
  const runsOf = (k, inp, model) => (cell(RK[k].grid, inp, model) || {}).per_run || [];
  const ap = (k, inp, model) => (cell(RK[k].grid, inp, model) || {}).ap;
  const A = (k, inp = "B", model = "simple") => f3(ap(k, inp, model));
  const meas = (k) => {
    const rec = RK[k];
    return { found: avgRuns(rec, (r) => r.cuts && r.cuts.found), prec: avgRuns(rec, (r) => r.cuts && r.cuts.precision),
      edge: avgRuns(rec, (r) => r.cuts && r.cuts.edge_fp), talk: avgRuns(rec, (r) => r.talk_flagged),
      fast: avgRuns(rec, (r) => r.cuts && r.cuts.by_spacing && r.cuts.by_spacing["<3s"]),
      nm: avgRuns(rec, (r) => r.nomusic && r.nomusic.head_caught), gap: avgRuns(rec, (r) => r.nomusic && r.nomusic.gap_caught),
      fpH: avgRuns(rec, (r) => r.fingerprint && r.fingerprint.halves_auc), fpX: avgRuns(rec, (r) => r.fingerprint && r.fingerprint.across_gap_auc), ap5: avgRuns(rec, (r) => r.ap) };
  };
  // per run, the second check's simple-formula score without → with the fingerprint's comparisons as inputs
  const fpIn = (k) => { const rs = doneRuns(RK[k]).map((r) => RUNS[r]).filter((r) => r.fingerprint && r.fingerprint.with_inputs_ap != null);
    return rs.map((r) => `${f3(r.ap)} → ${f3(r.fingerprint.with_inputs_ap)}`).join(", ") + ` (average ${f3(mean(rs.map((r) => r.ap)))} → <b>${f3(mean(rs.map((r) => r.fingerprint.with_inputs_ap)))}</b>)`; };
  const pc = (v) => (v == null ? "–" : Math.round(v * 100) + "%");
  // result files name settings tersely ("MLP 2 layers 64-32, penalty 10", "SVM ... C 0.3"): say them in words
  function plain(s) {
    return String(s)
      .replace(/^MLP (\d) layers? ([\d-]+)/, (_, n, w) => `neural net, ${n} hidden layer${n > 1 ? "s" : ""} of ${w.split("-").join(", ")}`)
      .replace(/penalty (\d+\.\d+)/g, (_, v) => "penalty " + (+v >= 10 ? Math.round(+v) : (+v).toFixed(1)))
      .replace(/SVM \(curved boundary\) C ([\d.]+)/, (_, c) => `curved-boundary formula, penalty ${+(1 / c).toFixed(1)}`)
      .replace(/nearest neighbours k (\d+)/, "nearest neighbours: vote of the $1 most similar videos")
      .replace(/depth any/, "no depth limit").replace(/depth (\d)/, "$1 levels deep").replace(/leaf (\d+)/, "at least $1 videos per end box")
      .replace(/boosted trees (\d) levels deep/, "boosted trees, $1 levels deep")
      .replace("any MLP shape", "any neural net shape").replace("; int8 encoder", "")
      .replace("phase 0 caption score (what every earlier table used)", "the caption score every earlier table used (from the first caption tests)");
  }
  const n0 = (v) => (v == null ? "–" : Math.round(v));

  // ------------------------------------------------------------------ made-up clip demo
  function strip(svg, segs, x0, y, w, hgt, total) {
    const X0 = (t) => x0 + (t / total) * w;
    segs.forEach(([a, b, s]) => {
      const isGap = s === null || s === "s";
      svg.append(S("rect", { x: X0(a), y, width: Math.max(1, X0(b) - X0(a) - 1), height: hgt, rx: 3, fill: isGap ? "var(--panel-2)" : SONGC[s % SONGC.length], "fill-opacity": isGap ? 1 : 0.75, stroke: isGap ? "var(--line-strong)" : "none", "stroke-dasharray": isGap ? "3 3" : null }));
      if (X0(b) - X0(a) > 26) svg.append(S("text", { x: (X0(a) + X0(b)) / 2, y: y + hgt / 2 + 4, "text-anchor": "middle", "font-size": 11.5, fill: isGap ? "var(--muted)" : "#fff", "font-weight": 700 }, isGap ? (s === "s" ? "silence" : "talk") : "song " + "ABCDEFGH"[s]));
    });
    return X0;
  }
  const CLIPS = {
    base: { segs: [[0, 14, 0], [14, 35, 1], [35, 60, 2]], cuts: [14, 35], say: "The November network: 2–7 pieces of about 1.5–30 s each, cut from different single-song videos, sometimes with a quick crossfade. Every boundary between two pieces is a known song change (▼). A piece can contain its video's own talk, so \"talk → song\" sometimes happens inside one piece with no mark." },
    short: { segs: [[0, 9, 0], [9, 11, 1], [11, 12.4, 2], [12.4, 15, 3], [15, 16.3, 4], [16.3, 18.5, 5], [18.5, 20, 6], [20, 33, 7], [33, 34.5, 1], [34.5, 37, 3], [37, 60, 2]], cuts: [9, 11, 12.4, 15, 16.3, 18.5, 20, 33, 34.5, 37], say: "Very short + rapid-fire: pieces down to 1 s, and 15% of multi-song clips are rapid runs of 6–20 pieces of 0.8–3 s. Meant to teach fast changes; random rapid edits turned out not to sound like your real fast-change videos." },
    clean: { segs: [[0, 16, 0], [16, 24, null], [24, 44, 1], [44, 48, "s"], [48, 60, 1]], cuts: [16, 24], say: "Clean pieces + real pauses: pieces skip their own video's talk and silence, and real talk or silence cut from your marked videos (grey) is glued in, including \"song B, pause, song B again\" (the same song, so no mark there under the old rule)." },
    sections: { segs: [[0, 18, 0], [18, 31, 3], [31, 38, null], [38, 60, 4]], cuts: [18, 31, 38], say: "+ your marked sections: 30% of the pieces come from the song sections you marked by hand (in multi- and single-song videos), trimmed 0.5 s at each end. Two sections of the same song never meet as a fake \"song change\", and a video's sections are never used to train the network that scores that video." },
  };
  (function () {
    const csvg = $("clip-svg");
    function draw(k) {
      const c = CLIPS[k]; csvg.innerHTML = "";
      const X0 = strip(csvg, c.segs, 20, 30, 860, 40, 60);
      c.cuts.forEach((t) => csvg.append(S("path", { d: `M${X0(t) - 6} 80L${X0(t) + 6} 80L${X0(t)} 90Z`, fill: "var(--c-det)" })));
      [0, 15, 30, 45, 60].forEach((t) => csvg.append(S("text", { x: X0(t), y: 108, "text-anchor": "middle", "font-size": 10.5, class: "muted" }, t + " s")));
      csvg.append(S("text", { x: 20, y: 20, "font-size": 11.5, class: "muted" }, "one made-up 60-second training clip (illustration) · ▼ = \"a song changes here\" (old rule)"));
      $("clip-say").textContent = c.say;
    }
    document.querySelectorAll("#clip-seg button").forEach((b) => b.addEventListener("click", () => { document.querySelectorAll("#clip-seg button").forEach((x) => x.classList.toggle("on", x === b)); draw(b.dataset.k); }));
    draw("base");
  })();

  // ------------------------------------------------------------------ the rule at pauses
  (function () {
    const RSEGS = [[0, 20, 0], [20, 44, null], [44, 62, 1], [62, 67, "s"], [67, 75, 1], [75, 90, 2]];
    const RULES = {
      legacy: { yes: [20, 44, 75], no: [], view: 20,
        say: "<b>Old rule (the November network):</b> a change across a pause gets a mark at <i>both</i> edges of the pause (end of A, start of B), plus B → C. Nothing at B – silence – B (same song). The catch is the mark at 20 s: a moment sees only ±16 s (shaded), and B doesn't start until 44 s. The network is told \"a song changes here\" with no way to see why, so all it can learn is \"music stopping = song change\": the false alarm on talky videos." },
      inside: { yes: [75], no: [20, 44, 62, 67], view: null,
        say: "<b>Inside rule:</b> only changes inside continuous music get a mark (B → C). Every place music starts or stops is taught as <b>not a change</b> (○). Everything taught is visible to the network. \"A, talk, B: is that a new song?\" is left to the fingerprint." },
      divider: { yes: [20, 44, 62, 67, 75], no: [], view: null, nm: true,
        say: "<b>Your divider rule:</b> <b>every</b> edge of a pause of 3 s or more gets a mark, whatever follows, so the song-change output becomes \"something changes here\". The no-music output (grey band) says which sides are music: a <i>song</i> change is a mark with music on both sides (only 75 s here), and \"same song or not across a pause\" is again left to the fingerprint. The training script refuses the divider rule without the no-music output." },
    };
    const rsvg = $("rule-svg");
    function draw(k) {
      const r = RULES[k]; rsvg.innerHTML = "";
      const X0 = strip(rsvg, RSEGS, 20, 40, 860, 40, 90);
      if (r.view != null) {
        rsvg.append(S("rect", { x: X0(r.view - 16), y: 30, width: X0(32) - X0(0), height: 60, fill: "var(--accent)", "fill-opacity": 0.12, stroke: "var(--accent)", "stroke-dasharray": "4 3" }));
        rsvg.append(S("text", { x: X0(r.view), y: 24, "text-anchor": "middle", "font-size": 11, fill: "var(--accent)" }, "what the network can see from 20 s (±16 s)"));
      }
      if (r.nm) RSEGS.forEach(([a, b, s]) => { if (s === null || s === "s") rsvg.append(S("rect", { x: X0(a), y: 92, width: X0(b) - X0(a), height: 10, fill: "var(--c-bg)", "fill-opacity": 0.55, rx: 2 })); });
      if (r.nm) rsvg.append(S("text", { x: 884, y: 101, "text-anchor": "end", "font-size": 10.5, class: "muted" }, "no-music output"));
      r.yes.forEach((t) => rsvg.append(S("path", { d: `M${X0(t) - 7} 108L${X0(t) + 7} 108L${X0(t)} 120Z`, fill: "var(--c-det)" })));
      r.no.forEach((t) => rsvg.append(S("circle", { cx: X0(t), cy: 114, r: 6, fill: "none", stroke: "var(--muted)", "stroke-width": 2 })));
      [0, 20, 44, 62, 67, 75, 90].forEach((t) => rsvg.append(S("text", { x: X0(t), y: 138, "text-anchor": "middle", "font-size": 10.5, class: "muted" }, t + "s")));
      rsvg.append(S("path", { d: "M20 160l7 0l-3.5 7z", fill: "var(--c-det)" }), S("text", { x: 32, y: 168, "font-size": 11.5 }, "taught: \"a song changes here\""));
      rsvg.append(S("circle", { cx: 250, cy: 164, r: 5, fill: "none", stroke: "var(--muted)", "stroke-width": 2 }), S("text", { x: 260, y: 168, "font-size": 11.5 }, "taught: \"NOT a change\" (on purpose)"));
      rsvg.append(S("text", { x: 520, y: 168, "font-size": 11.5, class: "muted" }, "no mark = not a change"));
      $("rule-say").innerHTML = r.say;
    }
    document.querySelectorAll("#rule-seg button").forEach((b) => b.addEventListener("click", () => { document.querySelectorAll("#rule-seg button").forEach((x) => x.classList.toggle("on", x === b)); draw(b.dataset.k); }));
    draw("legacy");
  })();

  // ------------------------------------------------------------------ lessons and the one-way valve
  (function () {
    const svg = $("valve-svg");
    const defs = S("defs"); defs.innerHTML = '<marker id="valve-ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" class="arrowhead"/></marker><marker id="valve-bh" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="var(--warn)"/></marker>'; svg.append(defs);
    const box = (x, y, w, hh, t, cls) => { svg.append(S("rect", { x, y, width: w, height: hh, rx: 8, class: "pbox " + (cls || "p-det") })); svg.append(S("text", { x: x + w / 2, y: y + hh / 2 + 4, "text-anchor": "middle", "font-size": 12, "font-weight": 700 }, t)); };
    box(10, 100, 90, 44, "clip"); box(130, 100, 100, 44, "encoder"); box(260, 100, 100, 44, "projection"); box(390, 100, 120, 44, "time layers");
    box(600, 20, 150, 36, "song-change"); box(600, 70, 150, 36, "multi-song"); box(600, 120, 150, 36, "no-music", "p-bg"); box(600, 200, 150, 36, "fingerprint", "p-multi");
    const f = S("g", { "data-k": "fwd" }); svg.append(f);
    ["M100 122H128", "M230 122H258", "M360 122H388", "M510 122C550 122 560 38 598 38", "M510 122C550 122 560 88 598 88", "M510 122H598", "M310 144C310 218 560 218 598 218"].forEach((d) => f.append(S("path", { d, class: "wire", "marker-end": "url(#valve-ah)" })));
    const l = S("g", { "data-k": "lessons" }); svg.append(l);
    [["marks from the rule", 38], ["2+ songs? yes / no", 88], ["no music here? × 0.5", 138], ["same song? × 0.3", 218]].forEach(([t, y]) => { l.append(S("rect", { x: 770, y: y - 13, width: 180, height: 26, rx: 13, fill: "var(--accent-soft)", stroke: "var(--accent)" })); l.append(S("text", { x: 860, y: y + 4, "text-anchor": "middle", "font-size": 11.5 }, t)); });
    const b = S("g", { "data-k": "back" }); svg.append(b);
    ["M598 44C560 44 550 130 512 130", "M598 94C560 94 556 130 512 130", "M598 140H512", "M388 132H362", "M258 132H232"].forEach((d) => b.append(S("path", { d, fill: "none", stroke: "var(--warn)", "stroke-width": 2, "stroke-dasharray": "5 4", "marker-end": "url(#valve-bh)" })));
    b.append(S("text", { x: 300, y: 84, "text-anchor": "middle", "font-size": 11.5, fill: "var(--warn)" }, "\"how to change\" flows back"));
    const v = S("g", { "data-k": "valve" }); svg.append(v);
    v.append(S("path", { d: "M598 228C560 228 420 236 330 236", fill: "none", stroke: "var(--warn)", "stroke-width": 2, "stroke-dasharray": "5 4" }));
    v.append(S("circle", { cx: 322, cy: 214, r: 12, fill: "var(--panel)", stroke: "var(--c-multi)", "stroke-width": 2 }));
    v.append(S("path", { d: "M314 214h16M322 206v16", stroke: "var(--c-multi)", "stroke-width": 2.4 }));
    v.append(S("text", { x: 340, y: 255, "font-size": 11.5, fill: "var(--c-multi)" }, "one-way valve: the fingerprint's lesson stops here"));
  })();

  // ------------------------------------------------------------------ the fingerprint, one training step
  (function () {
    const svg = $("fp-svg");
    const C = { A: SONGC[0], B: SONGC[1], C: SONGC[2], D: SONGC[3], E: SONGC[4] };
    const clips = [
      { y: 40, name: "made-up clip", segs: [[0, 18, "A"], [18, 26, null], [26, 40, "A"], [40, 60, "B"]] },
      { y: 100, name: "real single-song video", segs: [[0, 22, "C"], [22, 34, null], [34, 60, "C"]] },
      { y: 160, name: "a video you marked", segs: [[0, 20, "D"], [20, 42, "E"], [42, 60, "D"]] }];
    const X0 = (t) => 150 + t * 6.2;
    const gc = S("g", { "data-k": "clips labels samples" }); svg.append(gc);
    clips.forEach((c) => {
      gc.append(S("text", { x: 10, y: c.y + 18, "font-size": 11.5, "font-weight": 700 }, c.name));
      c.segs.forEach(([a, b, s]) => {
        gc.append(S("rect", { x: X0(a), y: c.y, width: X0(b) - X0(a) - 1, height: 28, rx: 3, fill: s ? C[s] : "var(--panel-2)", "fill-opacity": s ? 0.7 : 1, stroke: s ? "none" : "var(--line-strong)", "stroke-dasharray": s ? null : "3 3" }));
        gc.append(S("text", { x: (X0(a) + X0(b)) / 2, y: c.y + 18, "text-anchor": "middle", "font-size": 11, fill: s ? "#fff" : "var(--muted)", "font-weight": 700 }, s ? "song " + s : "talk"));
      });
    });
    // labels: ticks per second, grey (no label) near edges and in talk
    const gl = S("g", { "data-k": "labels samples", "data-from": 2 }); svg.append(gl);
    clips.forEach((c) => {
      for (let t = 0.5; t < 60; t += 1) {
        const seg = c.segs.find(([a, b]) => t >= a && t < b), s = seg && seg[2], edge = c.segs.some(([a, b]) => Math.abs(t - a) < 1.1 && a > 0 || Math.abs(t - b) < 1.1 && b < 60);
        gl.append(S("rect", { x: X0(t) - 2, y: c.y + 31, width: 4, height: 8, fill: s && !edge ? C[s] : "var(--line)" }));
      }
    });
    // samples: up to 24 per clip (fewer drawn)
    const gs = S("g", { "data-k": "samples", "data-from": 3 }); svg.append(gs);
    const picks = [];
    let seed = 11; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    clips.forEach((c, ci) => {
      let n = 0;
      while (n < 7) {
        const t = 1 + rnd() * 58, seg = c.segs.find(([a, b]) => t >= a + 1.1 && t < b - 1.1);
        if (!seg || !seg[2]) continue;
        picks.push({ s: seg[2], ci }); n++;
        gs.append(S("circle", { cx: X0(t), cy: c.y + 47, r: 4.5, fill: C[seg[2]], stroke: "var(--fg)", "stroke-width": 1 }));
      }
    });
    gs.append(S("text", { x: 150, y: 228, "font-size": 11, class: "muted" }, "• picked moments (up to 24 per clip; 7 drawn)"));
    // the "ball": before (scattered) and after (gathered)
    const cx = 700, cy = 330, R = 82;
    const sp = S("g", { "data-k": "space before after pairs", "data-from": 4 }); svg.append(sp);
    sp.append(S("circle", { cx, cy, r: R, fill: "none", stroke: "var(--line-strong)" }));
    sp.append(S("text", { x: cx, y: cy - R - 10, "text-anchor": "middle", "font-size": 11.5, "font-weight": 700 }, "each moment's 32 numbers, as a point"));
    const ang0 = { A: 0.3, B: 1.5, C: 2.6, D: 3.9, E: 5.1 };
    const before = picks.map(() => rnd() * 6.283), after = picks.map((p) => ang0[p.s] + (rnd() - 0.5) * 0.35);
    const gb = S("g", { "data-k": "before", "data-only": "4,5" }); svg.append(gb);
    const ga = S("g", { "data-k": "after", "data-from": 6 }); svg.append(ga);
    const dot = (g, a, p) => g.append(S("circle", { cx: cx + R * Math.cos(a), cy: cy + R * Math.sin(a), r: 5, fill: C[p.s], stroke: "var(--fg)", "stroke-width": 0.8 }));
    picks.forEach((p, i) => { dot(gb, before[i], p); dot(ga, after[i], p); });
    gb.append(S("text", { x: cx, y: cy + R + 22, "text-anchor": "middle", "font-size": 11, class: "muted" }, "start: scattered at random"));
    ga.append(S("text", { x: cx, y: cy + R + 22, "text-anchor": "middle", "font-size": 11, class: "muted" }, "after many steps: same song gathers"));
    // pairs: a similarity grid, green = same song (pull), red = different (push)
    const gp = S("g", { "data-k": "pairs", "data-from": 5 }); svg.append(gp);
    const sub = picks.filter((_, i) => i % 2 === 0).slice(0, 10), cell = 13, gx = 330, gy = 262;
    gp.append(S("text", { x: gx, y: gy - 8, "font-size": 11.5, "font-weight": 700 }, "every pair compared"));
    sub.forEach((a, i) => sub.forEach((b, j) => { if (i !== j) gp.append(S("rect", { x: gx + j * cell, y: gy + i * cell, width: cell - 1, height: cell - 1, fill: a.s === b.s ? "var(--ok)" : "var(--bad)", "fill-opacity": a.s === b.s ? 0.75 : 0.25 })); }));
    sub.forEach((a, i) => { gp.append(S("circle", { cx: gx - 8, cy: gy + i * cell + 6, r: 4, fill: C[a.s] })); gp.append(S("circle", { cx: gx + i * cell + 6, cy: gy + sub.length * cell + 8, r: 4, fill: C[a.s] })); });
    gp.append(S("text", { x: gx, y: gy + sub.length * cell + 28, "font-size": 11 }, "green: same song → pull together"));
    gp.append(S("text", { x: gx, y: gy + sub.length * cell + 43, "font-size": 11 }, "red: different songs → push apart"));
    // judging
    const gj = S("g", { "data-k": "judge", "data-from": 7 }); svg.append(gj);
    gj.append(S("rect", { x: 10, y: 250, width: 290, height: 160, rx: 10, fill: "var(--panel-2)", stroke: "var(--line)" }));
    gj.append(S("text", { x: 20, y: 272, "font-size": 12, "font-weight": 700 }, "Judging, on videos it never saw"));
    const js = [[0, 22, "D"], [22, 46, "E"]], JX = (t) => 20 + t * 5.6;
    js.forEach(([a, b, s]) => gj.append(S("rect", { x: JX(a), y: 290, width: JX(b) - JX(a) - 2, height: 22, rx: 3, fill: C[s], "fill-opacity": 0.7 })));
    gj.append(S("path", { d: `M${JX(11)} 290V284`, stroke: "var(--fg)" }));
    gj.append(S("text", { x: JX(5.5), y: 330, "text-anchor": "middle", "font-size": 10.5 }, "1st half"));
    gj.append(S("text", { x: JX(16.5), y: 330, "text-anchor": "middle", "font-size": 10.5 }, "2nd half"));
    gj.append(S("text", { x: 20, y: 352, "font-size": 11 }, "same song: 1st half vs 2nd half of a section"));
    gj.append(S("text", { x: 20, y: 368, "font-size": 11 }, "different: neighbouring sections (D vs E)"));
    gj.append(S("text", { x: 20, y: 390, "font-size": 11, "font-weight": 700 }, "score = chance different > same apart"));
  })();

  // ------------------------------------------------------------------ the full table
  const MXCOLS = [["B", "simple", "Simple formula", "16 basic inputs"], ["BT", "simple", "Simple formula", "+ caption model"], ["BT", "mlp", "Small neural net", "+ caption model"],
    ["BTL", "mlp", "Small neural net", "+ caption + length (the app's kind)"], ["BTN", "mlp", "Small neural net", "+ caption + no-music amount"]];
  let mxSel = null;
  function heat(v) { if (v == null) return ""; const t = Math.max(0, Math.min(1, (v - 0.68) / 0.1)); return `background:color-mix(in srgb, var(--c-det) ${Math.round(t * 55)}%, transparent)`; }
  function drawMatrix() {
    const tb = $("matrix"), showRuns = $("mx-runs").checked; tb.innerHTML = "";
    tb.append(h("thead", {}, h("tr", {}, h("th", {}, "Network (training runs)"), ...MXCOLS.map(([, , a, b]) => h("th", {}, a, h("br"), h("span", { class: "small muted" }, b))),
      h("th", {}, "Best combination found", h("br"), h("span", { class: "small muted" }, "small neural net")), h("th", {}, "Best", h("br"), h("span", { class: "small muted" }, "boosted trees")))));
    const body = h("tbody");
    X.ROUNDS.forEach((rn, ri) => {
      body.append(h("tr", { class: "grp" }, h("td", { colspan: 8 }, rn)));
      X.R.filter((r) => r.round === ri).forEach((rec) => {
        const tr = h("tr", { class: mxSel === rec.k ? "sel" : "", style: "cursor:pointer" });
        tr.append(h("td", {}, rec.name, h("span", { class: "small muted" }, ` (${doneRuns(rec).length}${doneRuns(rec).length < rec.runs.length ? " of " + rec.runs.length : ""})`)));
        MXCOLS.forEach(([inp, m]) => {
          const c = cell(rec.grid, inp, m);
          tr.append(h("td", { class: "c", style: heat(c && c.ap), title: c ? `${W(inp)}, ${P.MODELW[m]}: ${c.per_run.map(f3).join(", ")}` : "not tested" }, c ? f3(c.ap) : "–", c && showRuns ? h("span", { class: "runs" }, c.per_run.map(f3).join(" ")) : ""));
        });
        const b = fullGrid(rec.grid) ? bestRow(rec.grid, "mlp") : null, t = fullGrid(rec.grid) ? bestRow(rec.grid, "trees") : null;
        tr.append(h("td", { class: "c", style: heat(b && b.ap), title: b ? W(b.inputs) : "" }, b ? f3(b.ap) : "–", b ? h("span", { class: "runs" }, W(b.inputs)) : ""));
        tr.append(h("td", { class: "c", style: heat(t && t.ap) }, t ? f3(t.ap) : "–", t ? h("span", { class: "runs" }, W(t.inputs)) : ""));
        tr.addEventListener("click", () => select(rec.k));
        body.append(tr);
      });
    });
    tb.append(body);
    $("mx-note").innerHTML = `Every cell: 5 groups × 3 re-splits on each training run's held-out curves, averaged over the runs (each run's own score in small). "Small neural net" here = 1 hidden layer of 8 or 16 units with its penalty picked automatically inside each split, as used up to 3 December (the shape search below tries deeper ones). "–" = not tested. "Best combination" only for networks where every combination of input groups was tried. The link-source input was also tried on the November network with 5 re-splits: see "Every input combination".`;
  }
  $("mx-runs").addEventListener("change", drawMatrix);
  function select(k) { mxSel = k; drawMatrix(); showNet(k); openStory(k, false); drawBoard(); }

  // every combination on one network
  (function () {
    const pick = $("ec-pick"), mdl = $("ec-model");
    X.R.filter((r) => fullGrid(r.grid)).forEach((r) => pick.append(h("option", { value: r.grid }, r.name)));
    function draw() {
      const rows = GRID.filter((r) => r.recipe === pick.value && (!mdl.value || r.model === mdl.value)).sort((a, b) => b.ap - a.ap);
      const t = $("ec-table"); t.innerHTML = "";
      t.append(h("thead", {}, h("tr", {}, h("th", {}, "Inputs (always + the 16 basic)"), h("th", {}, "Formula"), h("th", {}, "Score"), h("th", {}, "Each training run"), h("th", {}, "Talky singles flagged"), h("th", {}, "Re-splits"))));
      const b = h("tbody");
      rows.forEach((r) => b.append(h("tr", {}, h("td", {}, W(r.inputs)), h("td", {}, P.MODELW[r.model]), h("td", { class: "c", style: heat(r.ap) }, f3(r.ap)), h("td", {}, r.per_run.map(f3).join(", ")), h("td", {}, pc(r.talk_flagged)), h("td", {}, r.resplits === 3 ? "3" : "5 (link-source check)"))));
      t.append(b);
    }
    pick.addEventListener("change", draw); mdl.addEventListener("change", draw); draw();
  })();

  // other measures
  (function () {
    const t = $("measures");
    t.append(h("thead", {}, h("tr", {}, ...["Network", "Song changes found (of 354)", "Marks that were right", "False marks at music edges", "Fast changes found (< 3 s apart)", "Talky singles flagged", "No-music caught (its own output / separate model)"].map((x) => h("th", {}, x)))));
    const b = h("tbody");
    X.ROUNDS.forEach((rn, ri) => {
      b.append(h("tr", { class: "grp" }, h("td", { colspan: 7 }, rn)));
      X.R.filter((r) => r.round === ri).forEach((rec) => {
        const m = meas(rec.k);
        b.append(h("tr", {}, h("td", {}, rec.name), h("td", {}, n0(m.found)), h("td", {}, pc(m.prec)), h("td", {}, n0(m.edge)), h("td", {}, pc(m.fast)), h("td", {}, pc(m.talk)), h("td", {}, m.nm != null ? `${pc(m.nm)} / ${pc(m.gap)}` : "– / " + pc(m.gap))));
      });
    });
    t.append(b);
  })();

  // ------------------------------------------------------------------ scoreboard
  function drawBoard() {
    const which = $("sb-pick").value, rows = [];
    X.ROUNDS.forEach((rn, ri) => {
      rows.push({ head: rn });
      X.R.filter((r) => r.round === ri).forEach((rec) => {
        const hol = which === "best" ? (fullGrid(rec.grid) ? (bestRow(rec.grid, "mlp") || {}).per_run : null) : (cell(rec.grid, which, "mlp") || {}).per_run;
        rows.push({ id: rec.k, label: (mxSel === rec.k ? "▶ " : "") + rec.name, aps: simpleRuns(rec), ghost: hol || [] });
      });
    });
    apPlot($("board"), rows, { labelW: 380, plotW: 460, minW: 780, onClick: (k) => openStory(k, true) });
  }
  $("sb-pick").addEventListener("change", drawBoard);

  // ------------------------------------------------------------------ the stories
  const TAG = { live: ["ok", "live in the app"], best: ["ok", "best so far"], kept: ["info", "kept for later"], drop: ["bad", "dropped"], tie: ["warn", "level"], none: ["warn", "no gain"], base: ["", "the reference"], done: ["ok", "done"], pending: ["warn", "still running"] };
  const runsLine = (k) => {
    const rec = RK[k], s = simpleRuns(rec), m = runsOf(k, "BTL", "mlp");
    return s.length ? `Simple formula, each training run: <b>${s.map(f3).join(", ")}</b> (average ${f3(mean(s))}; the November network: ${A("app")}).${m.length ? ` Small neural net + caption + length: <b>${m.map(f3).join(", ")}</b> (average ${f3(mean(m))}; the November network: ${A("app", "BTL", "mlp")}).` : ""}` : "Not scored yet.";
  };
  const cutsLine = (k) => { const m = meas(k), a = meas("app"); return `Song changes found ${n0(m.found)} of 354 (November network ${n0(a.found)}), ${pc(m.prec)} of marks right (${pc(a.prec)}), false marks at music edges ${n0(m.edge)} (${n0(a.edge)}).`; };
  const ST = [
    { k: "app", net: "app", v: "base", idea: "Before changing anything, score the app's detector honestly, and build a report of where its song-change marks land.", why: "Without a trustworthy starting number you can't tell if anything helps.",
      what: "Nothing changed. Trained 3 times with different dice, to see how much it moves on its own.",
      res: () => `${runsLine("app")} ${cutsLine("app")} It finds only ${pc(meas("app").fast)} of song changes that come less than 3 s after another.` },
    { k: "bug", v: "live", title: "The blank captions (found 1 Dec)", idea: "While testing captions, a mismatch showed up: 91 videos you labelled on the labelling page had been given to the final formula with <b>blank captions</b> (that page's data path didn't carry them).",
      why: "Most of those 91 were single-song, so the formula had learned a fake rule: \"no caption → probably single\".",
      what: "The real captions were put back and only the final formula re-learned (minutes, same network). Checked on the app's own data before going live.",
      res: () => "The fake rule had made the old score look better than reality (0.750 with the bug, 0.723 without, on the second check with 5 re-splits) and wrongly flagged more talky single-song videos (13.1% vs 6.5%). Live since 1 December." },
    { k: "short", net: "short", v: "drop", idea: "Help the network catch fast song changes: made-up pieces down to 1 s, plus rapid-fire runs of tiny pieces.", why: `The November network finds only ${pc(meas("app").fast)} of changes under 3 s apart.`,
      what: "Piece lengths in the made-up clips (see \"The made-up clips\").", res: () => `${runsLine("short")} Fast changes found: ${pc(meas("short").fast)}. Worse overall, and barely better at the thing it was for.` },
    { k: "rapid", net: "rapid", v: "drop", idea: "Which half of the previous test hurt? Only the rapid-fire runs, normal piece lengths otherwise.", why: "To know what to drop.", what: "Only the rapid-fire clips.",
      res: () => `${runsLine("rapid")} Also worse: the rapid-fire clips did the damage. Random rapid edits don't sound like your real fast-change videos, and they teach a kind of \"multi-song\" real videos don't have.` },
    { k: "clean", net: "clean", v: "kept", idea: "Stop teaching the network that talk is a song change: clean pieces, and real talk/silence glued into the made-up clips.", why: "Talky single-song videos were the biggest complaint at the time.",
      what: "The made-up clips (see \"The made-up clips\"). Rule at pauses unchanged.", res: () => `${runsLine("clean")} ${cutsLine("clean")} A small step the right way, and the base every later network builds on.` },
    { k: "inside", net: "inside", v: "tie", idea: "Stop marking pause edges as song changes at all (inside rule).", why: "Under the old rule, a mark sits where the next song is out of sight (see \"The rule at pauses\").",
      what: "The rule at pauses.", res: () => `${runsLine("inside")} ${cutsLine("inside")} Does what it should at music edges; the main score drops because \"song A, pause, song B\" no longer makes a mark and nothing else says so yet.` },
    { k: "inside_nm", net: "inside_nm", v: "kept", idea: "Your idea: a no-music output from the same network.", why: "It sees ±16 s instead of the separate model's ~3 s, and could replace that model.",
      what: "A third output, trained on your marked no-music stretches.", res: () => `${runsLine("inside_nm")} No-music seconds caught: ${pc(meas("inside_nm").nm)} vs ${pc(meas("inside_nm").gap)} for the separate model. The first of its runs looked like a big gain (its first run alone); the other two didn't: the wobble lesson.` },
    { k: "inside_fp", net: "inside_fp", v: "drop", idea: "A song fingerprint sharing all the layers, so \"same song after a pause?\" can be judged.", why: "The inside and divider rules leave that question to something else.",
      what: "A fingerprint output (weight 0.3) + per-crop \"multi-song\" labels.", res: () => `${runsLine("inside_fp")} Worse: the fingerprint's lesson grew to about three quarters of the total, so the shared layers served it at the others' expense. Fingerprint score ${f3(meas("inside_fp").fpH)} (halves vs different songs).` },
    { k: "inside_fp05", net: "inside_fp05", v: "drop", idea: "The same fingerprint, at a much smaller lesson weight (0.05).", why: "Maybe it only hurt because it was too loud.", what: "Lesson weight 0.3 → 0.05, no per-crop labels.",
      res: () => `${runsLine("inside_fp05")} Still worse: training the shared layers toward \"same song = same fingerprint\" costs the other outputs even when quiet.` },
    { k: "inside_crop", net: "inside_crop", v: "drop", idea: "\"Multi-song\" per 60-s crop, from your marks inside the crop, instead of the whole video's label.", why: "A 60-s crop of a multi-song video can contain only one song.", what: "Only the labels of real crops.", res: () => `${runsLine("inside_crop")} Worse too.` },
    { k: "inside_valve", net: "inside_valve", v: "drop", idea: "The fingerprint behind a one-way valve, with 2 layers of its own.", why: "So it can't pull the shared layers.", what: "The valve (see \"What each output is told\").",
      res: () => `${runsLine("inside_valve")} The fingerprint was weak (across a pause ${f3(meas("inside_valve").fpX)}). And since a valved fingerprint can't change the rest, this run is effectively the no-music network with other dice, yet it scored differently: proof that single runs wobble a lot.` },
    { k: "divider_fp", net: "divider_fp", v: "tie", idea: "Your divider rule instead of the inside rule (with the strong shared fingerprint).", why: "Your rule: every pause edge is a mark, the no-music output says which side is music.", what: "The rule at pauses.", res: () => `${runsLine("divider_fp")} Level with the inside rule.` },
    { k: "divider_fp05", net: "divider_fp05", v: "tie", idea: "The same with the quiet fingerprint.", why: "The fair pair for the inside rule's quiet version.", what: "Lesson weight 0.05.", res: () => `${runsLine("divider_fp05")} Level again; the divider slightly ahead on the marks.` },
    { k: "divider", net: "divider", v: "kept", idea: "Your divider rule with the no-music output, no fingerprint: the clean comparison.", why: "To judge the rule without the fingerprint's damage.", what: "Clean pieces + real pauses + no-music output + divider rule.",
      res: () => `${runsLine("divider")} ${cutsLine("divider")} No-music caught ${pc(meas("divider").nm)}. Slightly lower main score than the November network, but by far the cleanest marks and the best no-music output: kept for later.` },
    { k: "formula", v: "none", title: "Changing only the final formula (1–2 Dec)", idea: "Before retraining anything: does a smarter final formula, or more inputs, help on the November network?", why: "Changing the formula takes seconds; a network takes an hour.",
      what: "On the November network: the small neural net and boosted trees instead of the simple formula; extra inputs (per-minute scores, pause inputs, the caption model, length, no-music amount).",
      res: () => `With the 16 basic inputs alone: simple formula ${A("app")}, small neural net ${A("app", "B", "mlp")}, best trees ${f3((P.bestRow("base", "trees") || {}).ap)}. Each extra group alone with the simple formula: per-minute ${A("app", "BC")}, pause inputs ${A("app", "BG")}, caption model ${A("app", "BT")}, length ${A("app", "BL")}, no-music amount ${A("app", "BN")}. Alone, almost nothing helps; the caption model a little. Tried together, see the next stories.` },
    { k: "wide", net: "wide", v: "tie", idea: "Your idea: more numbers per moment (160 instead of 96).", why: "Maybe the network is too small.", what: "Width 96 → 160 (about twice the learned numbers).", res: () => `${runsLine("wide")} Level with the November network.` },
    { k: "big", net: "big", v: "drop", idea: "Your three size ideas at once: wider, extra encoder layers, two-step projection.", why: "If this doesn't beat the November network, testing the parts separately is pointless.", what: "About 1.07 million learned numbers instead of 403,000.",
      res: () => `${runsLine("big")} Slightly worse, and it flags more talky singles (${pc(meas("big").talk)}): it gets better at the made-up clips without getting better at your videos. Size isn't the limit.` },
    { k: "divider_wide", net: "divider_wide", v: "drop", idea: "Your notes: the kept items were never trained together. Divider network, wider.", why: "Maybe they add up.", what: "Divider network at 160 wide.", res: () => `${runsLine("divider_wide")} They don't add up as networks.` },
    { k: "clean_wide", net: "clean_wide", v: "tie", idea: "Clean pieces + real pauses, wider.", why: "The clean network was the best at the time.", what: "Width 160.", res: () => `${runsLine("clean_wide")} No gain from width here either.` },
    { k: "clean_nm", net: "clean_nm", v: "drop", idea: "Does the no-music output help without changing the rule at pauses?", why: "To separate the output from the rule.", what: "Clean pieces + real pauses + no-music output, old rule.", res: () => `${runsLine("clean_nm")} No.` },
    { k: "together", v: "live", title: "Formulas and inputs together → live (2 Dec)", idea: "Your notes: maybe a smarter formula only pays off with several new inputs at once.", why: "Phases before tried each input alone, mostly with the simple formula.",
      what: "Every formula × every combination of input groups, on every network (the full table above).",
      res: () => `On the November network the small neural net + caption model + length scored ${A("app", "BTL", "mlp")} vs ${A("app")} for the simple formula with the basic inputs: each alone did nothing, together they helped. "Everything" was worse (${A("app", "BCTNGL", "mlp")}): more inputs past two or three good ones add noise. Checked on the app's own data (2,535 stored videos): single-song videos flagged 7.9% → 5.6%, 2+ song videos caught 77.6% → 75.7%. <b>Live since 2 December, 21:00</b>: the small neural net (1 layer of 16, penalty 10) over the 16 basic inputs + caption model + length.` },
    { k: "kind", v: "none", title: "Your idea 1: tell it the link source", idea: "\"YouTube videos look mostly single.\"", why: "If true, the source is a cheap input.",
      what: "Three yes/no inputs (YouTube video, YouTube short, Instagram post; an Instagram reel = all three no).",
      res: () => { const a = GRID.find((r) => r.recipe === "base" && r.file === "combo_kind" && r.inputs === "BTL" && r.model === "mlp"), b = GRID.find((r) => r.recipe === "base" && r.file === "combo_kind" && r.inputs === "BTLK" && r.model === "mlp");
        return `On the November network, small neural net + caption + length: ${f3(a && a.ap)} without, ${f3(b && b.ap)} with the source (5 re-splits). No gain: in your labelled videos, YouTube videos were multi-song about as often as reels, and length already says most of what source would.`; } },
    { k: "curves", v: "done", title: "Your idea 2: the curves on the labelling page", idea: "Show the song-change and no-music curves while labelling, switchable.", why: "To see what the detector thinks while you mark.", what: "A checkbox under the labelling timeline.", res: () => "Done. The no-music curve there is the separate no-music model's, until a network with its own no-music output goes live." },
    { k: "ctx", net: "ctx", v: "kept", idea: "Your idea 3: let every moment see further (±32 s).", why: "\"Song A, long pause, song B\": B is out of sight today.", what: "A 6th time layer (see the network drawing).", res: () => `${runsLine("ctx")} A small step the right way on its own (within the wobble).` },
    { k: "sec", net: "sec", v: "kept", idea: "Your idea 5: use the song sections you marked as made-up clip pieces.", why: "Real song sections, including from multi-song videos, are better material than whole single-song videos.", what: "30% of pieces from your marked sections, with no leaks.", res: () => `${runsLine("sec")} A small step the right way, and the steadiest between runs.` },
    { k: "best", net: "best", v: "best", idea: "Your ideas 3 and 5 together.", why: "Both pointed the same way.", what: "Clean pieces + real pauses + longer context + your sections.",
      res: () => `${runsLine("best")} ${cutsLine("best")} They stack: the biggest jump of any network change. The wobble is still large (one run is much lower), so a real version gets checked on the app's own data before going live.` },
    { k: "best_nm", net: "best_nm", v: "drop", idea: "Add the no-music output to the best network (old rule).", why: "It helps the divider networks and could replace the separate model.", what: "+ the no-music output.", res: () => `${runsLine("best_nm")} Worse than without it, as on the clean network.` },
    { k: "fp_tv", net: "fp_tv", v: "drop", idea: "Your idea 4, step 1: the fingerprint with its own time layers, behind the valve.", why: "So the other outputs keep the shared time layers to themselves.", what: "See the network drawing (pick this network).",
      res: () => `Fingerprint score per run: ${doneRuns(RK.fp_tv).map((r) => f3(RUNS[r].fingerprint && RUNS[r].fingerprint.halves_auc)).join(", ")} (shared, earlier: about 0.69). Not better at its job. ${runsLine("fp_tv")}` },
    { k: "fp_tj", net: "fp_tj", v: "drop", idea: "Step 2: the same wiring, trained together (no valve).", why: "Maybe it needs to shape the shared layers.", what: "No valve.",
      res: () => `Fingerprint score per run: ${doneRuns(RK.fp_tj).map((r) => f3(RUNS[r].fingerprint && RUNS[r].fingerprint.halves_auc)).join(", ")}. Slightly better at its job, and it costs the main score: ${runsLine("fp_tj")}` },
    { k: "fp_pv", net: "fp_pv", v: "drop", idea: "Step 3: its own projection too, behind the valve.", why: "Split off even earlier.", what: "Own projection + own time layers, from the encoder's output.",
      res: () => `Fingerprint score per run: ${doneRuns(RK.fp_pv).map((r) => f3(RUNS[r].fingerprint && RUNS[r].fingerprint.halves_auc)).join(", ")}. The main score is identical to step 1, run for run, as it must be: behind the valve, the fingerprint can't change anything else. ${runsLine("fp_pv")}` },
    { k: "best_div", net: "best_div", v: "drop", idea: "Your notes: the divider rule was never tried on the best network.", why: "Adding the no-music output alone made the best network worse, but that didn't prove the divider rule would.", what: "Best network + no-music output + divider rule.",
      res: () => (doneRuns(RK.best_div).length ? `${runsLine("best_div")} ${cutsLine("best_div")} No-music caught ${pc(meas("best_div").nm)}. The same trade as on the earlier networks: far fewer false marks at music edges (${n0(meas("best_div").edge)} vs ${n0(meas("best").edge)} for the best network), but a lower main score (simple formula ${f3(mean(simpleRuns(RK.best_div)))} vs ${f3(mean(simpleRuns(RK.best)))}). The rule helps where the marks land, not whether a video is multi-song. Dropped as a candidate; the best network without it stays the candidate.` : "Training on the graphics card now.") },
    { k: "fp_pj", net: "fp_pj", v: "drop", idea: "Your idea 4, the skipped step: own projection + own time layers, trained together.", why: "Your order was valve first, then together, then own projection; own projection was only tried with the valve.", what: "No valve.",
      res: () => (doneRuns(RK.fp_pj).length ? `Fingerprint score per run: <b>${doneRuns(RK.fp_pj).map((r) => f3(RUNS[r].fingerprint && RUNS[r].fingerprint.halves_auc)).join(", ")}</b> (0.5 = guessing, 1 = perfect; shared fingerprint about 0.69). The best fingerprint of any wiring, but still far too weak to say \"same song after a pause?\", and on its own it costs the main score: ${runsLine("fp_pj")} One new thing: it is the first wiring where giving the final formula the fingerprint's comparisons <i>helped</i> (second check, simple formula: ${fpIn("fp_pj")}), ending a little above the divider network without a fingerprint (${f3(meas("divider").ap5)}) but well below the best network (${f3(meas("best").ap5)}). Your idea 4 has now been tried in every wiring of one network. The last step in your order, a separate fingerprint model trained on real \"same song across a pause\" examples you marked, is not started.` : "Queued on the graphics card.") },
    { k: "shapes", v: "done", title: "The final formula's shape (3–4 Dec)", idea: "Your notes: why only one hidden layer? Try 1–4 layers with different widths, and other kinds of formula.", why: "", what: "See \"Searching the final formula's shape\".", res: () => "One hidden layer at penalty 10 (what is live) is right: deeper nets score the same at best and worse otherwise, and every other kind of formula scored lower. Details and every setting in that section.", link: "formula-search" },
    { k: "capshapes", v: "none", title: "The caption model's formula (3–4 Dec)", idea: "Your notes: the caption model's formula is a simple formula over 392 numbers; try neural nets too.", why: "", what: "See \"Searching the caption model's formula\".", res: () => "No change worth making: the best new caption formula moves the final score by a few thousandths, less than the wobble between training runs. Details in that section.", link: "caption-search" },
    { k: "peak", v: "none", title: "The 1st peak (3–4 Dec)", idea: "Your question: why do the length inputs use the 2nd and 3rd peak, not the 1st?", why: "", what: "See \"The length problem\".", res: () => "No gain: adding the 1st peak left the score the same or slightly lower on both networks. The table is in that section.", link: "length" },
    { k: "golive", v: "live", title: "The next model goes live (4 Dec)", idea: "You said yes: build the best network for real and switch if it holds up.", why: "Every number above is a test on a frozen copy of your labels; a real model trains on all of them, and must be checked on the app's own videos before it replaces anything.",
      what: "The best network's recipe (clean pieces + real pauses + longer context + your sections) with the live final formula (1 hidden layer of 16, penalty 10), trained on all 525 of your labelled videos (130 multi-song; the tests had 441 and 90). The caption model was retrained on the same labels (alone: 0.686).",
      res: () => "Checked on the app's 2,299 stored videos that the app resolved but you never labelled (hand-written from the comparison run, not from the files this page reads): how well it ranks them overall was the same as the old model; its most confident flags were clearly more often right (0.529 → 0.611, better in 99% of resamples), which matters because automatic runs take the highest scores first; same share of 2+ song videos caught (72.3%), a few more single-song videos flagged (4.6% → 6.4%) at the trainer's own threshold. Cleaner song-change marks too. <b>Live since 4 December, 05:08</b>; the old model is backed up and can be put back in seconds." },
  ];
  ST.forEach((s) => { const r = s.net && RK[s.net]; s.round = r ? r.round : { bug: 1, formula: 1, together: 3, kind: 4, curves: 4, shapes: 5, capshapes: 5, peak: 5, golive: 5 }[s.k]; s.title = s.title || (r && r.name); });
  const ORDER = [...ST].sort((a, b) => a.round - b.round);
  let cur = 0;
  function openStory(k, scroll) {
    const i = ORDER.findIndex((s) => s.k === k || s.net === k); if (i < 0) return;
    cur = i; drawStory(); if (scroll) $("stories").scrollIntoView({ behavior: "smooth" });
  }
  function drawStory() {
    const s = ORDER[cur], list = $("xlist"); list.innerHTML = "";
    X.ROUNDS.forEach((rn, ri) => {
      const grp = h("div", { class: "grp" }, h("b", {}, rn));
      ORDER.forEach((x, j) => { if (x.round === ri) { const b = h("button", { type: "button", class: j === cur ? "on" : "" }, x.title.length > 48 ? x.title.slice(0, 46) + "…" : x.title); b.addEventListener("click", () => { cur = j; drawStory(); }); grp.append(b); } });
      list.append(grp);
    });
    const tag = TAG[s.v] || TAG.none, card = $("xcard"), rec = s.net && RK[s.net];
    card.innerHTML = "";
    card.append(h("h3", {}, s.title, " ", h("span", { class: "chip " + tag[0] }, tag[1])));
    if (rec) card.append(h("p", { class: "small muted", style: "margin:2px 0 0" }, rec.desc));
    const dl = h("dl");
    [["The idea", s.idea], ["Why", s.why], ["What changed", s.what], ["What happened", s.res()]].forEach(([a, b]) => { if (b) { dl.append(h("dt", {}, a)); const dd = h("dd"); dd.innerHTML = b; dl.append(dd); } });
    card.append(dl);
    if (rec && simpleRuns(rec).length) { const box = h("div"); card.append(box); apPlot(box, [{ label: "The November network", aps: simpleRuns(RK.app), ghost: runsOf("app", "BTL", "mlp") }, { label: rec.name, aps: simpleRuns(rec), ghost: runsOf(rec.k, "BTL", "mlp") }], { labelW: 330, plotW: 380, minW: 640, rowH: 30 }); card.append(h("p", { class: "note" }, "Filled: simple formula with the 16 basic inputs. Hollow: small neural net + caption + length. One dot per training run.")); }
    if (s.link) card.append(h("p", {}, h("a", { href: "#" + s.link }, "Go to that section ↓")));
    $("xshow").style.display = rec ? "" : "none";
    $("xshow").onclick = () => { if (rec) showNet(rec.k); };
  }
  $("xprev").addEventListener("click", () => { cur = Math.max(0, cur - 1); drawStory(); });
  $("xnext").addEventListener("click", () => { cur = Math.min(ORDER.length - 1, cur + 1); drawStory(); });
  $("xfig").addEventListener("keydown", (e) => { if (e.key === "ArrowRight") $("xnext").click(); if (e.key === "ArrowLeft") $("xprev").click(); });
  window.EXPPAGE.ST = ST;

  // ------------------------------------------------------------------ the shape searches, the peak test, the fingerprint
  window.EXPPAGE.render2 = function () {
    // final formula shapes
    const SV = E.shapes_verdict;
    if (SV) {
      const pick = $("fs-pick");
      const cells = [...new Set(SV.rows.map((r) => r.recipe + "|" + r.inputs))];
      cells.forEach((c) => { const [rg, inp] = c.split("|"), rec = X.R.find((r) => r.grid === rg); pick.append(h("option", { value: c }, `${rec ? rec.name : rg} · ${W(inp)}`)); });
      const draw = () => {
        const [rg, inp] = pick.value.split("|"), rows = SV.rows.filter((r) => r.recipe === rg && r.inputs === inp);
        const pens = [...new Set(rows.filter((r) => r.family === "mlp").map((r) => r.penalty))].sort((a, b) => a - b);
        const shapes = [...new Set(rows.filter((r) => r.family === "mlp").map((r) => r.shape.join("-")))];
        const t = $("fs-heat"); t.innerHTML = "";
        t.append(h("thead", {}, h("tr", {}, h("th", {}, "Small neural net shape (units per layer)"), ...pens.map((p) => h("th", {}, `penalty ${p}`)))));
        const b = h("tbody");
        shapes.forEach((sh) => {
          const tr = h("tr", {}, h("td", {}, `${sh.split("-").length} layer${sh.includes("-") ? "s" : ""}: ${sh}`));
          pens.forEach((p) => { const r = rows.find((x) => x.family === "mlp" && x.shape.join("-") === sh && x.penalty === p); tr.append(h("td", { class: "c", style: heat(r && r.ap), title: r ? plain(r.name) + ": " + r.ap_per_run.map(f3).join(", ") : "" }, r ? f3(r.ap) : "–")); });
          b.append(tr);
        });
        t.append(b);
        const fam = $("fs-fam"); fam.innerHTML = "";
        const FAM = [["lr", "Simple formula"], ["mlp", "Small neural net"], ["forest", "Random forest"], ["extra", "Extra-random trees"], ["boost", "Boosted trees"], ["svm", "Curved boundary (SVM)"], ["knn", "Nearest neighbours"]];
        const tf = h("table", { class: "matrix" }, h("thead", {}, h("tr", {}, h("th", {}, "Kind of formula"), h("th", {}, "Best setting"), h("th", {}, "Score"), h("th", {}, "Each training run"))));
        const bb = h("tbody");
        FAM.forEach(([f, n]) => { const r = rows.filter((x) => x.family === f).sort((a, b2) => b2.ap - a.ap)[0]; if (r) bb.append(h("tr", {}, h("td", {}, n), h("td", {}, plain(r.name)), h("td", { class: "c", style: heat(r.ap) }, f3(r.ap)), h("td", {}, r.ap_per_run.map(f3).join(", ")))); });
        tf.append(bb); fam.append(h("h4", {}, "Best of each kind (fixed setting, best of its settings)"), h("div", { class: "tablewrap" }, tf));
      };
      pick.addEventListener("change", draw); draw();
      const fair = $("fs-fair"), FS = SV.fair_summary || {};
      const rows = [];
      Object.entries(FS).forEach(([k, v]) => { const [rg, inp, choice] = k.split(" | "), rec = X.R.find((r) => r.grid === rg); rows.push({ label: `${rec ? rec.name : rg}: ${plain(choice)}`, aps: v.per_run }); });
      if (rows.length) apPlot(fair, rows, { labelW: 470, plotW: 330, minW: 700, label: "Fair pick" });
      // best per depth x penalty, and the words, all from the file
      const say = $("fs-say"); say.innerHTML = "";
      [["base", "BTL"], ["v2+ctx6+sections", "BTL"]].forEach(([rg, inp]) => {
        const rr = SV.rows.filter((r) => r.recipe === rg && r.inputs === inp), m = rr.filter((r) => r.family === "mlp");
        const pens = [...new Set(m.map((r) => r.penalty))].sort((a, b) => a - b), rec = X.R.find((r) => r.grid === rg);
        const t = h("table", { class: "matrix" }, h("thead", {}, h("tr", {}, h("th", {}, "Hidden layers (best width)"), ...pens.map((p) => h("th", {}, `penalty ${p}`)))));
        const b = h("tbody");
        [1, 2, 3, 4].forEach((dpt) => { const tr = h("tr", {}, h("td", {}, `${dpt} layer${dpt > 1 ? "s" : ""}`)); pens.forEach((p) => { const best = m.filter((r) => r.shape.length === dpt && r.penalty === p).sort((a, c) => c.ap - a.ap)[0]; tr.append(h("td", { class: "c", style: heat(best && best.ap), title: best ? plain(best.name) : "" }, best ? f3(best.ap) : "–")); }); b.append(tr); });
        t.append(b);
        say.append(h("h4", {}, `${rec ? rec.name : rg}, ${W(inp)}: the best of each depth at each penalty`), h("div", { class: "tablewrap" }, t));
      });
      const FS2 = SV.fair_summary, g = (rg, c) => (FS2[`${rg} | BTL | ${c}`] || {}).ap;
      const c1 = "1 layer of 8 or 16 (as before)", cA = "any MLP shape (1-4 layers)", cS = "simple formula, penalty picked";
      const anyPicks = SV.fair.filter((f) => f.choice === cA).flatMap((f) => f.picked), deep = anyPicks.filter((p) => !/1 layer/.test(p)).length;
      const weakP = anyPicks.filter((p) => +(p.match(/penalty ([\d.]+)/) || [0, 10])[1] < 10).length;
      const p = h("div"); p.innerHTML = `<p><b>What it shows.</b> At the penalty that works best (10), one to four hidden layers score the same, within a few thousandths: extra layers add nothing. With a weaker penalty, deeper nets get <i>worse</i> (they have more numbers to bend around the 441 videos, and memorise them). With a stronger one, deeper nets collapse (the penalty pushes every number to zero and the output stops depending on the video). Only one hidden layer is safe across the whole range.</p>
<p><b>The fair test.</b> A table like the one above is optimistic: it shows the best setting <i>after</i> seeing the held-out scores. To be fair, the setting has to be chosen using only the training part of each split, then judged on the held-out part. Letting it choose among <b>every</b> shape and penalty gave ${f3(g("base", cA))} on the November network and ${f3(g("v2+ctx6+sections", cA))} on the best network, worse than choosing among the few one-layer options (${f3(g("base", c1))} and ${f3(g("v2+ctx6+sections", c1))}). With only 441 videos, choosing among many options picks whichever got lucky on the check: of its ${anyPicks.length} choices (one per split and training run), ${deep} were deeper nets and ${weakP} had a weaker penalty than 10, and together they scored lower. The simple formula with its penalty chosen the same way: ${f3(g("base", cS))} and ${f3(g("v2+ctx6+sections", cS))}, on the best network as good as the neural net.</p>
<p><b>Other kinds of formula.</b> Random forest, extra-random trees, boosted trees, a curved-boundary formula and nearest neighbours were all below the small neural net in every case (best of each kind in the table above). Trees split the inputs into boxes and need many examples per box; 441 videos with 90 multi-song ones are too few.</p>
<p><b>So:</b> the one-layer net the app uses is the right shape. Deeper didn't help and is riskier. The penalty (10) is right too.</p>`;
      say.append(p);
    } else $("fs-fam").innerHTML = "<p class='muted'>The shape search is still running.</p>";
    // caption formula shapes
    const SC = E.shapes_caption;
    if (SC) {
      const out = $("cs-out");
      const t = h("table", { class: "matrix" }, h("thead", {}, h("tr", {}, h("th", {}, "Caption formula"), h("th", {}, "Caption alone: score"), h("th", {}, "Each re-split"))));
      const b = h("tbody");
      SC.caption_formulas.slice(0, 15).forEach((r) => b.append(h("tr", {}, h("td", {}, plain(r.name)), h("td", { class: "c" }, f3(r.ap)), h("td", {}, r.ap_per_resplit.map(f3).join(", ")))));
      t.append(b);
      out.append(h("h4", {}, `The caption alone: top 15 of ${SC.caption_formulas.length} formulas (your ${SC.n_real} labelled videos, ${SC.repeats} re-splits)`), h("div", { class: "tablewrap" }, t));
      const t2 = h("table", { class: "matrix" }, h("thead", {}, h("tr", {}, h("th", {}, "Caption score from"), h("th", {}, "Network"), h("th", {}, "Final formula"), h("th", {}, "Score"), h("th", {}, "Each training run"))));
      const b2 = h("tbody");
      SC.final_decision.forEach((r) => { const rec = X.R.find((x) => x.grid === r.recipe); b2.append(h("tr", {}, h("td", {}, plain(r.caption)), h("td", {}, rec ? rec.name : r.recipe), h("td", {}, r.model.startsWith("MLP") ? "small neural net + caption + length" : "simple formula + caption"), h("td", { class: "c", style: heat(r.ap) }, f3(r.ap)), h("td", {}, r.ap_per_run.map(f3).join(", ")))); });
      t2.append(b2);
      out.append(h("h4", {}, "What it does to the final decision"), h("div", { class: "tablewrap" }, t2));
      const fd = (c, rg) => (SC.final_decision.find((r) => r.caption.startsWith(c) && r.recipe === rg && r.inputs === "BTL") || {}).ap;
      const top = SC.caption_formulas[0], topLR = SC.caption_formulas.find((r) => r.family === "lr");
      const newBest = (rg) => Math.max(...SC.final_decision.filter((r) => r.recipe === rg && r.inputs === "BTL" && !/^live|^phase 0/.test(r.caption)).map((r) => r.ap));
      const weakTop = SC.caption_formulas.slice(0, 5).filter((r) => r.weak > 0).length;
      $("cs-say").innerHTML = `<p><b>What the caption model is.</b> The caption goes through a small sentence model (it reads many languages) that turns it into 384 numbers describing its meaning. 8 simple rule counts are added (list items, timestamps, "top N", playlist words, number of lines, length, "Artist – Song" dash lines, @handles). Those 392 numbers go into a <b>simple formula</b> (one weight per number, no hidden layer), with its penalty picked automatically by an inner check. It learns from your 441 labelled videos plus about 2,400 "weak" examples: links the app already resolved (2+ songs found = multi, 1 = single), counted at 0.3 of a real label because they are sometimes wrong. It is judged like everything else: held-out scores, never on a video it learned from.</p>
<p><b>What the search found.</b> On the caption alone, the best was a ${plain(top.name)} at ${f3(top.ap)}, and the best simple formula ${f3(topLR.ap)} (${plain(topLR.name)}). For comparison, the live caption model scores 0.615 alone and the caption score every earlier table used 0.626, on the same 441 videos. ${weakTop} of the top 5 used the weak examples, so those clearly help. Bigger and deeper nets did not: the best were one layer with a strong penalty.</p>
<p><b>What it does to the final decision</b> (small neural net + caption + length): on the November network, the live caption model gives ${f3(fd("live", "base"))}, the best new caption formula ${f3(newBest("base"))}; on the best network ${f3(fd("live", "v2+ctx6+sections"))} vs ${f3(newBest("v2+ctx6+sections"))}. Differences of a few thousandths, inside the wobble. <b>So the caption model's formula is not the bottleneck</b>; nothing to change there. One side finding: the live caption model gives the final formula a slightly better score than the older caption numbers the tables on this page use (November network ${f3(fd("live", "base"))} vs ${f3(fd("phase 0", "base"))}), so every final-formula score here is, if anything, a little pessimistic, and equally so for every network.</p>`;
    } else $("cs-out").innerHTML = "<p class='muted'>The caption search is still running.</p>";
    // the fingerprint, every version
    const FPR = ["inside_fp", "inside_fp05", "inside_valve", "divider_fp", "divider_fp05", "fp_tv", "fp_tj", "fp_pv", "fp_pj"];
    const FPL = { inside_fp: "Inside rule · shared · strong lesson", inside_fp05: "Inside rule · shared · quiet lesson", inside_valve: "Inside rule · 2 own layers · valve",
      divider_fp: "Divider rule · shared · strong lesson", divider_fp05: "Divider rule · shared · quiet lesson", fp_tv: "Divider · own time layers · valve",
      fp_tj: "Divider · own time layers · together", fp_pv: "Divider · own projection + time layers · valve", fp_pj: "Divider · own projection + time layers · together" };
    const fpRows = [];
    FPR.forEach((k) => { const rec = RK[k], rs = doneRuns(rec).map((r) => RUNS[r].fingerprint).filter(Boolean); fpRows.push({ id: k, label: FPL[k], aps: rs.map((f) => f.halves_auc), ghost: rs.map((f) => f.across_gap_auc) }); });
    apPlot($("fp-chart"), fpRows, { lo: 0.5, hi: 1.0, noBand: true, labelW: 330, plotW: 380, minW: 700, onClick: (k) => openStory(k, true) });
    $("fp-chart").prepend(h("p", { class: "note", style: "margin:0 0 4px" }, "Filled: halves vs different songs (the hard case). Hollow: across a pause (the easy case). 0.5 = coin flip, 1.0 = perfect."));
    const rows2 = [{ id: "divider", label: "Divider network, no fingerprint", aps: simpleRuns(RK.divider) }];
    FPR.forEach((k) => { const rec = RK[k]; rows2.push({ id: k, label: FPL[k], aps: simpleRuns(rec), ghost: doneRuns(rec).map((r) => RUNS[r].fingerprint && RUNS[r].fingerprint.with_inputs_ap).filter((v) => v != null) }); });
    apPlot($("fp-chart2"), rows2, { labelW: 330, plotW: 380, minW: 700, onClick: (k) => openStory(k, true) });
    // the 1st-peak test
    const PT = E.peak_test, ps = $("peak-say");
    if (PT && PT.rows && PT.rows.length) {
      const t = h("table", { class: "matrix" }, h("thead", {}, h("tr", {}, h("th", {}, "Network"), h("th", {}, "Final formula"), h("th", {}, "Caption + length (as live)"), h("th", {}, "… + the 1st peak"), h("th", {}, "Each training run (without → with)"))));
      const b = h("tbody");
      ["base", "v2+ctx6+sections"].forEach((rg) => ["mlp", "simple"].forEach((m) => {
        const rs = PT.rows.filter((r) => r.recipe === rg && r.model === m), a = rs.find((r) => !r.inputs.includes("1st")), c = rs.find((r) => r.inputs.includes("1st"));
        if (!a || !c) return;
        const rec = X.R.find((r) => r.grid === rg);
        b.append(h("tr", {}, h("td", {}, rec ? rec.name : rg), h("td", {}, P.MODELW[m]), h("td", { class: "c" }, f3(a.ap)), h("td", { class: "c", style: heat(c.ap) }, f3(c.ap) + ` (${c.ap >= a.ap ? "+" : "−"}${Math.abs(c.ap - a.ap).toFixed(3)})`), h("td", {}, a.per_run.map((v, i) => `${f3(v)} → ${f3(c.per_run[i])}`).join(", "))));
      }));
      t.append(b); ps.innerHTML = ""; ps.append(h("div", { class: "tablewrap" }, t));
      const d = (rg, m) => { const rs = PT.rows.filter((r) => r.recipe === rg && r.model === m); const a = rs.find((r) => !r.inputs.includes("1st")), c = rs.find((r) => r.inputs.includes("1st")); return a && c ? c.ap - a.ap : null; };
      const diffs = ["base", "v2+ctx6+sections"].flatMap((rg) => ["mlp", "simple"].map((m) => d(rg, m))).filter((v) => v != null);
      const best = Math.max(...diffs);
      ps.append(h("p", {}, best <= 0.003
        ? `Result: no gain anywhere (changes between ${diffs.map((v) => (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(3)).sort().join(", ")}, all smaller than what a retrain moves on its own). The 1st peak adds nothing the other inputs don't already say, so the length inputs stay as they are. The real cure for the length problem is more labelled long videos of both kinds: with only 41 videos of 2–4 minutes (10 multi-song), no formula can learn the difference well.`
        : `Result: the 1st peak helps by up to ${best.toFixed(3)}; see the table.`));
    } else ps.innerHTML = "<p class='muted'>The 1st-peak test is still running.</p>";
    // length bars (from the 2 December check of the November network; DETECTOR_ROADMAP section 9)
    const lb = $("len-bars"); lb.innerHTML = "";
    [["under 30 s", 0.02], ["30–60 s", 0.07], ["1–2 min", 0.08], ["2–4 min (31 single-song videos)", 0.26]].forEach(([l, v], i) => lb.append(h("div", { style: "display:grid;grid-template-columns:1fr 54px;gap:2px 8px;align-items:center;font-size:13.5px;margin:8px 0" },
      h("span", { style: "grid-column:1 / -1" }, l), h("div", { style: "height:16px;background:var(--panel-2);border-radius:4px;position:relative" }, h("div", { style: `position:absolute;left:0;top:0;bottom:0;width:${(v / 0.3) * 100}%;background:${i === 3 ? "var(--warn)" : "var(--c-det)"};border-radius:4px` })), h("b", { style: "text-align:right" }, pc(v)))));
  };

  // ------------------------------------------------------------------ the length demo
  (function () {
    const svg = $("len-svg"), r = $("len-r");
    let s = 7; const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
    const STEP = 0.256, N = Math.round(240 / STEP), curve = [];
    for (let i = 0; i < N; i++) curve.push(0.03 + 0.07 * rnd());
    [[37, 0.32], [88, 0.58], [131, 0.41], [176, 0.83], [212, 0.47]].forEach(([t, p]) => { const c = Math.round(t / STEP); for (let k = -4; k <= 4; k++) if (curve[c + k] != null) curve[c + k] = Math.max(curve[c + k], p * Math.exp(-(k * k) / 5)); });
    function draw() {
      const L = +r.value, n = Math.round(L / STEP); svg.innerHTML = "";
      $("len-o").textContent = L >= 60 ? `${Math.floor(L / 60)} min ${L % 60 ? (L % 60) + " s" : ""}` : L + " s";
      const X0 = (i) => 20 + (i / N) * 860, Y = (p) => 100 - p * 80;
      svg.append(S("rect", { x: 20, y: 18, width: X0(n) - 20, height: 84, fill: "var(--panel-2)" }));
      svg.append(S("line", { x1: 20, x2: 880, y1: Y(0.5), y2: Y(0.5), stroke: "var(--line-strong)", "stroke-dasharray": "3 3" }));
      svg.append(S("text", { x: 878, y: Y(0.5) - 4, "text-anchor": "end", "font-size": 10.5, class: "muted" }, "strong peak: above 0.5"));
      let d = ""; for (let i = 0; i < n; i++) d += (i ? "L" : "M") + X0(i).toFixed(1) + " " + Y(curve[i]).toFixed(1);
      svg.append(S("path", { d, fill: "none", stroke: "var(--c-det)", "stroke-width": 1.6 }));
      svg.append(S("text", { x: 22, y: 14, "font-size": 11, class: "muted" }, "one single song: chance of a song change over time"));
      const pk = []; for (let i = 1; i < n - 1; i++) if (curve[i] >= curve[i - 1] && curve[i] >= curve[i + 1] && curve[i] > 0.15) pk.push(curve[i]);
      pk.sort((a, b) => b - a);
      const nor = 1 - pk.reduce((a, p) => a * (1 - p), 1), strong = pk.filter((p) => p >= 0.5).length;
      $("len-say").innerHTML = `"Chance at least one change": <b>${G.pct(nor)}</b> · strong peaks: <b>${strong}</b> · 1st / 2nd / 3rd peak: <b>${[0, 1, 2].map((i) => (pk[i] || 0).toFixed(2)).join(" / ")}</b>. ` +
        (nor > 0.85 ? "For a long single this looks like a real multi-song video on the first input; the 2nd and 3rd peaks are what give it away." : nor > 0.5 ? "Getting suspicious." : "Short: no strong spike yet, so it looks single.");
    }
    r.addEventListener("input", draw); draw();
  })();

  // ------------------------------------------------------------------ dictionary
  (function () {
    const tb = $("dict");
    X.DICT.forEach(([a, b, c]) => tb.append(h("tr", {}, h("td", {}, a), h("td", {}, b), h("td", {}, c))));
  })();

  // ------------------------------------------------------------------ "in short", the status cards, the fingerprint and the ending
  window.EXPPAGE.render3 = function () {
    const live = ap("app", "BTL", "mlp"), before = ap("app", "B", "simple"), best = ap("best", "BTL", "mlp");
    const nNet = new Set(X.R.flatMap((r) => doneRuns(r))).size;
    const SV = E.shapes_verdict || {}, SC = E.shapes_caption || {};
    const nForm = GRID.length + (SV.rows || []).length + (SC.caption_formulas || []).length + (SC.final_decision || []).length;
    const FPK = ["inside_fp", "inside_fp05", "inside_valve", "divider_fp", "divider_fp05", "fp_tv", "fp_tj", "fp_pv", "fp_pj"];
    const fpOf = (k, f) => doneRuns(RK[k]).map((r) => RUNS[r].fingerprint && RUNS[r].fingerprint[f]).filter((v) => v != null);
    const fpH = FPK.flatMap((k) => fpOf(k, "halves_auc")), fpX = FPK.flatMap((k) => fpOf(k, "across_gap_auc"));
    const lo = Math.min(...fpH), hi = Math.max(...fpH);
    const avgFp = (k) => f3(mean(fpOf(k, "halves_auc")));
    // the 4-5 December round (phase 3): the live final formula with and without the separate fingerprint
    const g3 = (rec, inp, file) => (GRID.find((r) => r.file === file && r.recipe === rec && r.inputs === inp && r.model === "mlp") || {}).ap;
    const p3live = g3("p3-live", "BTL", "combo_p3_nofp"), p3valve = g3("p3-nm-head-valve", "BTLF", "combo_p3s2_fp_tile"), p3liveFp = g3("p3-live", "BTLF", "combo_p3_fp_tile");
    const FM = E.fp_model || {}, fpHalves = Object.entries(FM).filter(([k, v]) => v.model && k !== "smoke" && k !== "v1").map(([, v]) => v.model["halves vs different neighbours"]);

    // status cards
    const st = $("status"); st.innerHTML = "";
    [["var(--ok)", "Live since 4 December", f3(best), "The best network's recipe (clean pieces, real pauses, longer context, your marked sections) with the small neural net over the basic inputs, caption model and length. Test score of the recipe.", "#where"],
     ["var(--c-det)", "Live 2–4 December", f3(live), `The November network with the same final formula. Before 2 December (simple formula): ${f3(before)}.`, "#stories"],
     ["var(--c-multi)", "Networks trained", String(nNet), "Every one shown as a dot on the scoreboard; most ideas trained 3 times.", "#scoreboard"],
     ["var(--c-review)", "Final formulas scored", nForm.toLocaleString("en"), "Every formula × input combination × network, plus the two shape searches.", "#all"],
     ["var(--ok)", "Proposed (needs your yes)", f3(p3valve), `The live network + a no-music reader behind a valve + the separate fingerprint model. On the 4 December labels, against ${f3(p3live)} for what's live now.`, "#r5-means"]]
      .forEach(([c, t, n, txt, href]) => { const a = h("a", { class: "card", href, style: `--part:${c}` }); a.innerHTML = `<h4>${t}</h4><div class="big-num">${n}</div><p class="what">${txt}</p>`; st.append(a); });

    // in short
    $("inshort").innerHTML = [
      `<b>New since 4 December: the separate fingerprint model</b> (<a href="#fingerprint">its chapter</a>). Built from scratch for one job, "is this the same song?". It learns from real audio, including the same song found by Shazam in two different videos. At telling two halves of one song from two different songs it scores ${f3(Math.min(...fpHalves))}–${f3(Math.max(...fpHalves))} in every version, where the fingerprint inside the network managed ${f3(lo)}–${f3(hi)}.`,
      `<b>New since 4 December: the next round on top of the live model</b> (<a href="#round5">its chapter</a>). Added to the final formula, the fingerprint is the biggest gain of the round: the live formula on the live recipe goes from ${f3(p3live)} to ${f3(p3liveFp)}. The no-music output costs the network a little unless it sits behind a valve; with a valve it adds a no-music reader for free. The best combination scores ${f3(p3valve)}. Nothing has changed in the app: it's a proposal waiting for your yes.`,
      `<b>What is live</b> (since 4 December, with your yes): the best network found here, trained on clean pieces, real pauses, longer context and your marked sections, with a small neural net (1 hidden layer of 16) as the final formula over the 16 basic inputs + the caption model + length. Its recipe scores <b>${f3(best)}</b> in the tests, against ${f3(live)} for the model live from 2 to 4 December and ${f3(before)} before that. It was trained on all 525 of your labelled videos and checked on the app's own videos before the switch (see "The next model goes live").`,
      `<b>Your questions from 3 December, answered by tests:</b> 2–4 hidden layers and other kinds of formula (forests, boosted trees and more) were no better than the live one-layer net; the caption model's formula is not the bottleneck; the 1st peak adds nothing; the divider rule on the best network gives cleaner marks but a lower score.`,
      `<b>The fingerprint</b> (your idea 4) was tried in every wiring inside one network. At telling two halves of one song from two different songs it scored ${f3(lo)} to ${f3(hi)} (0.5 = guessing, 1 = perfect): too weak to rely on.`,
      `<b>Size is not the limit:</b> wider and bigger networks scored the same or lower. What helped was better training material: your marked sections, real pauses, and seeing further.`,
    ].map((t) => `<li>${t}</li>`).join("");

    // the fingerprint, in words
    const pjIn = mean(fpOf("fp_pj", "with_inputs_ap")), pjAp = avgRuns(RK.fp_pj, (r) => r.ap);
    $("fp-say").innerHTML = `<p><b>What it shows.</b> At the real job, telling the two halves of one song from two different songs, every wiring and every run scored between <b>${f3(lo)}</b> and <b>${f3(hi)}</b>, where 0.5 is guessing. The easy case, two different songs with a pause between them, scored ${f3(Math.min(...fpX))} to ${f3(Math.max(...fpX))}, but in the made-up clips a pause usually means a new song, so that case can be passed by noticing the pause rather than the music.</p>
<p>Giving the fingerprint more layers of its own did not help it while it sat behind the valve (own time layers ${avgFp("fp_tv")}, own projection too ${avgFp("fp_pv")}). Training it together with the rest helped it a little (${avgFp("fp_tj")} and ${avgFp("fp_pj")}), and lowered the network's own score each time (second chart). The one bright spot: with its own projection and trained together, its comparisons helped the final formula for the first time (${f3(pjAp)} → ${f3(pjIn)}). That is still well below the best network without any fingerprint (${f3(meas("best").ap5)}).</p>
<p><b>Conclusion of the first attempt.</b> Inside one network, trained on made-up clips, the fingerprint doesn't get good enough to answer "is this the same song after the pause?". So the last step of your idea 4 was taken: a separate model, next.</p>`;

    // where it ends up
    $("where-box").innerHTML = `<div class="tablewrap"><table class="where"><thead><tr><th>What</th><th>Status</th><th>Why</th></tr></thead><tbody>
<tr><td>Clean pieces + real pauses + longer context + your sections, with the small neural net (1 layer of 16) over basic inputs, caption model and length</td><td><b>Live</b> since 4 December</td><td>${f3(best)} in the tests, the best of every network. Trained on all 525 of your labels, checked on the app's stored videos first (the story "The next model goes live"). The shape search confirmed the final formula: nothing deeper or different scored higher.</td></tr>
<tr><td>The November network with the same final formula</td><td>Live 2–4 December, backed up</td><td>${f3(live)} in the tests. Can be put back in seconds if the new one disappoints.</td></tr>
<tr><td>The separate fingerprint model and its 7 numbers in the final formula, the separate no-music model, and either the live network (option 1) or the fair divider network (option 2)</td><td><b>Proposed</b>, waiting for your yes</td><td>Two options, compared part by part and on every measure in <a href="#r7-options">the 8 December section</a>, with <a href="#r7-proposal">the proposal as it stands</a>. Earlier versions of the proposal (a no-music reader behind a valve, ${f3(p3valve)} against ${f3(p3live)}) are kept in <a href="#r5-means">the 4–5 December round</a>. Needs building into the app first.</td></tr>
<tr><td>Divider rule + no-music output, now with the fingerprint</td><td>The alternative</td><td>With the fingerprint it scores about the same as the proposal, with by far the cleanest marks, but finds fewer song changes (<a href="#r5-means">the comparison</a>).</td></tr>
<tr><td>Rapid-fire clips, bigger and wider networks, a shared fingerprint, labels per 60-s crop, the link source, the 1st peak, deeper final formulas, trees and other formula kinds</td><td>Dropped</td><td>Each scored the same or lower; details in its story above.</td></tr>
</tbody></table></div>
<p class="note">The tests on this page didn't change the app. The live model changed once, on 4 December, after your yes. "A shared fingerprint" under "Dropped" is the first attempt, inside the network.</p>`;
  };

  drawMatrix(); drawBoard(); drawStory(); window.EXPPAGE.render2(); window.EXPPAGE.render3();
})();
