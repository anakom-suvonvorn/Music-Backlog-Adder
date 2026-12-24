// Shared by the plan pages (plan-*.html): flow diagrams from a short list of boxes and arrows, the
// draggable charts, the listening demo and the "what happens to this item" simulator.
// Load it after guide.js (it uses GUIDE.h) and before the page's own script: guide.js wires the
// steppers once the page is ready, so diagrams drawn here can be stepped through.
(function () {
  "use strict";
  const G = window.GUIDE, h = G.h, P = (G.planui = {}), NS = "http://www.w3.org/2000/svg";
  const $ = (id) => document.getElementById(id);
  const s = (tag, a = {}, ...kids) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(a)) if (v != null) e.setAttribute(k, v); for (const k of kids.flat()) if (k != null) e.append(k.nodeType ? k : String(k)); return e; };
  P.s = s;

  // ------------------------------------------------------------------ flow diagrams
  // nodes: {k, x, y, w, h, p: part colour, t: title, l: [small lines], to: link}
  // wires: [from, side, to, side, label?, {dash, at}] with sides r l t b
  P.flow = function (id, vb, nodes, wires, minw) {
    const el = $(id); if (!el) return;
    const svg = s("svg", { id: id + "-svg", "data-arrows": "", viewBox: `0 0 ${vb[0]} ${vb[1]}`, style: `min-width:${minw || 720}px`, role: "img", "aria-label": el.dataset.label || "Flow diagram" });
    const by = Object.fromEntries(nodes.map((n) => [n.k, n]));
    const pt = (n, side, off = 0) => ({ r: [n.x + n.w, n.y + n.h / 2 + off], l: [n.x, n.y + n.h / 2 + off], t: [n.x + n.w / 2 + off, n.y], b: [n.x + n.w / 2 + off, n.y + n.h] })[side];
    for (const [a, sa, b, sb, label, o = {}] of wires) {
      const [x1, y1] = pt(by[a], sa, o.oa), [x2, y2] = pt(by[b], sb, o.ob), hor = (c) => c === "r" || c === "l"; let d, lx, ly;
      const gap = (c) => (c === "r" || c === "b" ? 3 : -3), ex = hor(sb) ? x2 + gap(sb) : x2, ey = hor(sb) ? y2 : y2 + gap(sb);
      if (hor(sa) && hor(sb)) { const m = o.at ?? (x1 + x2) / 2; d = Math.abs(y1 - y2) < 1 ? `M${x1} ${y1}H${ex}` : `M${x1} ${y1}H${m}V${y2}H${ex}`; lx = Math.abs(y1 - y2) < 1 ? m : m; ly = Math.abs(y1 - y2) < 1 ? y1 : (y1 + y2) / 2; }
      else if (!hor(sa) && !hor(sb)) { const m = o.at ?? (y1 + y2) / 2; d = Math.abs(x1 - x2) < 1 ? `M${x1} ${y1}V${ey}` : `M${x1} ${y1}V${m}H${x2}V${ey}`; lx = (x1 + x2) / 2; ly = m; }
      else if (hor(sa)) { d = `M${x1} ${y1}H${x2}V${ey}`; lx = (x1 + x2) / 2; ly = y1; }
      else { d = `M${x1} ${y1}V${y2}H${ex}`; lx = x1; ly = (y1 + y2) / 2; }
      if (o.d) d = o.d;
      const g = s("g", { "data-k": `${a}>${b}` }, s("path", { d, class: "wire" + (o.dash ? " dash" : "") }));
      if (label) { const w = label.length * 6.3 + 10; g.append(s("rect", { x: (o.lx ?? lx) - w / 2, y: (o.ly ?? ly) - 9, width: w, height: 18, rx: 5, style: "fill:var(--panel)" }), s("text", { x: o.lx ?? lx, y: (o.ly ?? ly) + 4, "text-anchor": "middle", "font-size": 12, class: "muted" }, label)); }
      svg.append(g);
    }
    for (const n of nodes) {
      const lines = n.l || [], top = n.y + n.h / 2 - (lines.length * 16) / 2 + 5, g = s("g", { "data-k": n.k, class: n.p ? "p-" + n.p : null });
      g.append(s("rect", { x: n.x, y: n.y, width: n.w, height: n.h, rx: n.end ? n.h / 2 : 9, class: n.p ? "pbox box" : "box", style: n.p ? "fill:var(--ps);stroke:var(--pc)" : null }));
      g.append(s("text", { x: n.x + n.w / 2, y: top, "text-anchor": "middle", "font-weight": 700, "font-size": 13.5 }, n.t));
      lines.forEach((t, i) => g.append(s("text", { x: n.x + n.w / 2, y: top + 17 + i * 16, "text-anchor": "middle", "font-size": 12, class: "muted" }, t)));
      svg.append(n.to ? s("a", { href: n.to }, g) : g);
    }
    el.append(svg);
  };

  // ------------------------------------------------------------------ small controls
  P.pick = function (el, options, value, on) {
    const box = h("div", { class: "pick", role: "group" }); let cur = value;
    const draw = () => box.replaceChildren(...options.map(([v, t]) => h("button", { type: "button", class: v === cur ? "on" : "", "aria-pressed": String(v === cur), onclick: () => { cur = v; draw(); on(v); } }, t)));
    draw(); el.append(box); return box;
  };
  P.range = function (el, label, min, max, step, value, unit, on) {
    const out = h("output", {}, value + unit), i = h("input", { type: "range", min, max, step, value, "aria-label": label, oninput: () => { out.textContent = i.value + unit; on(+i.value); } });
    el.append(h("label", {}, label, i, out)); return i;
  };
  P.word = (k) => ({ proven: ["proven", "proven"], twice: ["twice", "heard twice"], once: ["once", "heard once"], fits: ["fits", "name fits"], label: ["fits", "label only"], check: ["check", "check this"], manual: ["manual", "needs you"], multi: ["twice", "multi-song"] })[k];
  P.chip = (k) => { const w = P.word(k); return h("span", { class: "word " + w[0] }, w[1]); };
  document.querySelectorAll("[data-word]").forEach((e) => e.replaceWith(P.chip(e.dataset.word)));

  // ------------------------------------------------------------------ dot rows with a limit you can drag
  // rows: [{name, vals, good}]; log scale. Every dot is one real comparison.
  P.dots = function (id, rows, o) {
    const el = $(id); if (!el) return; const W = 860, L = 170, R = 20, rowH = 58, H = rows.length * rowH + 34, max = o.max, lx = (v) => L + (Math.log10(Math.max(1, v)) / Math.log10(max)) * (W - L - R);
    const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, style: "min-width:640px", role: "img", "aria-label": o.label }), lim = s("line", { class: "limit", y1: 4, y2: H - 28 }), say = h("p", { class: "ans" });
    for (const g of [1, 3, 10, 30, 100, 300, 1000, 3000, 10000]) if (g <= max) svg.append(s("line", { class: "grid", x1: lx(g), x2: lx(g), y1: 4, y2: H - 28 }), s("text", { x: lx(g), y: H - 12, "text-anchor": "middle", "font-size": 12, class: "muted" }, g.toLocaleString("en-US")));
    rows.forEach((r, i) => {
      const y = i * rowH + 30; svg.append(s("text", { x: 0, y: y + 1, "font-size": 13, "font-weight": 600 }, r.name), s("text", { x: 0, y: y + 17, "font-size": 12, class: "muted" }, r.vals.length + " compared"));
      const seen = {}; r.vals.forEach((v) => { const k = Math.round(lx(v) / 5); seen[k] = (seen[k] || 0) + 1; const n = seen[k]; if (n > 14) return; svg.append(s("circle", { cx: lx(v), cy: y + (n % 2 ? 1 : -1) * Math.floor(n / 2) * 3.4, r: 3.2, class: r.good ? "good" : "poor", opacity: .72 })); });
    });
    svg.append(lim);
    const set = (v) => { lim.setAttribute("x1", lx(v)); lim.setAttribute("x2", lx(v)); say.replaceChildren(...o.say(v, rows)); };
    const c = h("div", { class: "controls" }); const sc = h("div", { class: "scroll" }); sc.append(svg); el.append(sc, c, say); P.range(c, o.slider, o.smin, o.smax, 1, o.start, "", set); set(o.start);
  };

  // ------------------------------------------------------------------ where Shazam listens
  P.spots = function (d) {     // the same rule as in the plan and in the test script
    const W = 10; if (d <= W + 1) return [0];
    let a = [(d - W) / 2, 0, d - W]; if (d < 14) a = a.slice(0, 2);
    while (a.length < 10) { const o = [...a].sort((x, y) => x - y); let g = [0, 0]; for (let i = 0; i + 1 < o.length; i++) if (o[i + 1] - o[i] - W > g[0] + 1e-6) g = [o[i + 1] - o[i] - W, o[i] + W]; if (g[0] < 15) break; a.push(g[1] + g[0] / 2 - W / 2); }
    return a;
  };
  P.listen = function (id) {
    const el = $(id); if (!el) return; let d = 60, from = 38, to = 60; const W = 860, box = h("div", { class: "scroll" }), say = h("div", { class: "ans" }), c = h("div", { class: "controls" }); let rf, rt;
    function draw() {
      const x = (v) => 10 + (v / d) * (W - 20), a = Math.min(from, d - 3), b = Math.max(a + 3, Math.min(to, d)), sp = P.spots(d); let hit = -1;
      sp.forEach((p, i) => { if (hit < 0 && Math.min(b, p + 10) - Math.max(a, p) >= Math.min(6, d)) hit = i; });
      const svg = s("svg", { viewBox: `0 0 ${W} 150`, style: "min-width:620px", role: "img", "aria-label": "Where Shazam listens" });
      svg.append(s("text", { x: 10, y: 14, "font-size": 12, class: "muted" }, "the video, start to end"), s("rect", { x: 10, y: 24, width: W - 20, height: 26, rx: 6, class: "box2" }), s("rect", { x: x(a), y: 24, width: x(b) - x(a), height: 26, rx: 6, class: "good", opacity: .35 }), s("text", { x: (x(a) + x(b)) / 2, y: 41, "text-anchor": "middle", "font-size": 12 }, x(b) - x(a) > 70 ? "the song" : "♪"));
      sp.forEach((p, i) => { const used = hit < 0 || i <= hit, y = 66 + (i % 3) * 22, w = Math.max(16, x(Math.min(d, p + 10)) - x(p)); svg.append(s("g", { opacity: used ? 1 : .25 }, s("rect", { x: x(p), y, width: w, height: 18, rx: 5, class: i === hit ? "good" : "part", opacity: i === hit ? 1 : .55 }), s("text", { x: x(p) + w / 2, y: y + 13, "text-anchor": "middle", "font-size": 12, "font-weight": 700, style: "fill:var(--panel)" }, i + 1))); });
      svg.append(s("text", { x: 10, y: 146, "font-size": 12, class: "muted" }, "0 s"), s("text", { x: W - 10, y: 146, "text-anchor": "end", "font-size": 12, class: "muted" }, d + " s"));
      box.replaceChildren(svg);
      say.replaceChildren(h("p", {}, h("b", {}, hit >= 0 ? `Heard on listen ${hit + 1}.` : `Not heard in ${sp.length} listens.`), ` A ${d} s video gets at most ${sp.length}: middle, start, end, then the biggest unheard gap, until no gap of 15 s is left.` + (sp.length ? ` Today's app would only do listen 1` + (hit === 0 ? ", and would have found it too." : ", and would have missed it.") : "")));
    }
    el.append(box, c, say);
    P.range(c, "Video length", 8, 300, 1, d, " s", (v) => { d = v; rf.max = rt.max = v; draw(); });
    rf = P.range(c, "Song starts at", 0, d, 1, from, " s", (v) => { from = v; draw(); }); rt = P.range(c, "Song ends at", 0, d, 1, to, " s", (v) => { to = v; draw(); }); draw();
  };

  // ------------------------------------------------------------------ what happens to this item?
  P.sim = function (id) {
    const el = $(id); if (!el) return;
    const v = { kind: "reel", label: "none", pred: "one", hear: "first", sound: "whole", gap: "none", again: "none", title: "yes", fits: "yes" };
    const Q = {
      kind: ["What did you save?", [["reel", "Reel"], ["short", "Short"], ["video", "YouTube video"], ["post", "Photo post"], ["ytm", "YouTube Music link"], ["text", "Typed text"], ["spotify", "Spotify"]]],
      label: ["Does it carry a song label?", [["none", "No"], ["right", "Yes, the right song"], ["other", "Yes, but another song plays"]]],
      pred: ["Several-songs prediction says", [["one", "One song"], ["many", "Several"]]],
      hear: ["Shazam hears a song", [["first", "At the first spot"], ["later", "At the third spot"], ["never", "Nowhere"]]],
      sound: ["Sound check against that song", [["whole", "Lines up, whole video"], ["part", "Lines up, only part"], ["no", "Doesn't line up"]]],
      gap: ["Listening in the uncovered part", [["none", "Nothing, or the same song"], ["other", "Another song"]]],
      again: ["Listening once more, far away", [["same", "Same song"], ["none", "Nothing"], ["other", "Another song"]]],
      title: ["The song named in the title or caption", [["yes", "Lines up"], ["no", "Doesn't line up"], ["none", "No song name in it"]]],
      fits: ["Name on YouTube Music", [["yes", "Fits"], ["no", "Doesn't fit"]]],
    };
    const left = h("div", {}), right = h("div", {}); el.append(h("div", { class: "sim" }, left, right));
    function run() {
      const p = [], ask = ["kind"]; let t = 0, z = 0, end;
      const add = (b, d, sec = 0, sh = 0) => { p.push([b, d]); t += sec; z += sh; }, done = (w, d) => (end = [w, d]);
      const match = (what) => add("Search YouTube Music, then compare the sound", what, 11);
      const multi = (why) => { add("Hand over to the multi-song pipeline", why + " It gets this chance once.", 0); done("multi", "All its songs come to Review together. If it finds nothing solid, the item comes back here with the song it had."); };
      const covered = () => { ask.push("gap"); add("Listen in the biggest part the song doesn't cover", "10 s or more of the video is something else: talking, silence, or another song.", 6.5, 1); if (v.gap === "other") multi("Two different songs were heard."); else done("proven", "The song is certain. Review notes that it only covers part of the video."); };
      const media = () => {
        const yt = v.kind !== "reel"; if (v.kind !== "video") { ask.push("label"); add("Read the song label", v.label === "none" ? "Nothing useful there (\"Original audio\")." : "It names a song. Only remembered for now.", yt ? 1 : 3); }
        add("Download the sound and keep it", "Kept until the item is finished, so nothing is ever downloaded twice.", 8); ask.push("pred"); add("Several-songs prediction", v.pred === "many" ? "It expects more than one song." : "It expects one song.", 1); if (v.pred === "many") return multi("Predicted: several songs.");
        if (v.kind !== "video" && v.label !== "none") { if (v.label === "right") { ask.push("sound"); match("The label's song is compared with the video itself."); if (v.sound === "whole") return done("proven", "Shazam was never needed."); if (v.sound === "part") return covered(); } else match("The label's song doesn't line up, so it isn't trusted alone. On to listening."); }
        if (v.kind === "video") { ask.push("title"); match("Full videos nearly always name their song, so the title goes before listening."); if (v.title === "yes") return done("proven", "The title was right, the sound proves it, and it fills the whole video. No Shazam needed."); }
        ask.push("hear"); const n = v.hear === "first" ? 1 : v.hear === "later" ? 3 : 5; add(`Listen: ${n} ${n === 1 ? "piece" : "pieces"} of 10 s`, v.hear === "never" ? "Middle, start, end, then the gaps: Shazam knows none of them (a 1-minute video)." : "Stops at the first piece that has a song.", n * 6.5, n);
        if (v.hear !== "never") {
          const known = v.kind !== "video" && v.label === "right";   // the label's song was compared already and didn't line up
          if (known) add("Same song as the label", "It was compared already and didn't line up, so that isn't done again. But two sources agree now.", 0); else { ask.push("sound"); match("Is what Shazam named really what plays here, and where?"); }
          if (!known && v.sound === "whole") return done("proven", "Right song, and it fills the whole video, so there's no second song to look for."); if (!known && v.sound === "part") return covered();
          ask.push("again"); add("Listen once more, far from the first spot", "It may be sped up, a cover or a live version: those never line up, even when they're right.", 6.5, 1);
          if (v.again === "same") return done("twice", "Shazam agrees with itself in two places."); if (v.again === "other") return multi("Two different songs were heard."); if (known) return done("twice", "Heard once, and the label says the same."); return done("once", "One answer and nothing that backs it up.");
        }
        if (v.kind !== "video") { ask.push("title"); if (v.title === "none") add("Read the title or caption", "Not written like a song name, so it isn't used as a guess."); else { match("Shazam knows nothing here, but the text is written like a song name, so it gets a try."); if (v.title === "yes") return done("proven", "The text was right, and the sound proves it."); } }
        add("AI evidence step (built later)", "Comments, on-screen text, title and caption, with a source for every claim. Its answer is compared by sound too.", 0);
        if (v.kind !== "video" && v.label !== "none") return done("label", "Only the label is left to go on."); if (v.title === "no") return done("check", "The text is all there is, so it's marked as a guess."); done("manual", "Goes to the Manual bin, with the list of everything that was tried.");
      };
      if (v.kind === "ytm") { add("Use the link's own video", "No search and no guessing: the link already is the song.", 1); done("proven", "Exactly the video you saved."); }
      else if (v.kind === "text" || v.kind === "spotify") { ask.push("fits"); add(v.kind === "text" ? "Your text is the search" : "Read title and artist from Spotify", v.kind === "text" ? "Same as today." : "Today only the title is used.", 1); add("Search YouTube Music, compare the names", "There's no sound to compare, so names are all there is.", 1); done(v.fits === "yes" ? "fits" : "check", v.fits === "yes" ? "Title, artist and version agree." : "The first result, with the others one click away."); }
      else if (v.kind === "post") { ask.push("label"); add("Read Instagram's song label", "Photos have no sound to download. The label is the song the uploader picked.", 3); if (v.label === "none") done("manual", "No music on it, or the post is gone."); else { match("Instagram also gives the song's own file, so even a photo post can be compared."); done("proven", "Review can play the part the post uses."); } }
      else media();
      left.replaceChildren(...ask.map((k) => { const d = h("div", { class: "q" }, h("span", {}, Q[k][0])); P.pick(d, (k === "label" && v.kind === "post") || (k === "title" && v.kind === "video") ? Q[k][1].slice(0, 2) : Q[k][1], v[k], (x) => { v[k] = x; if (k === "kind" && x === "video" && v.title === "none") v.title = "no"; if (k === "kind" && x === "post" && v.label === "other") v.label = "right"; run(); }); return d; }));
      right.replaceChildren(h("ol", { class: "path" }, ...p.map(([b, d]) => h("li", {}, h("b", {}, b), d)), h("li", { class: "end" + (end[0] === "manual" || end[0] === "check" ? " stuck" : "") }, h("b", {}, "Result: ", P.chip(end[0])), end[1])),
        h("p", { class: "sum" }, `About ${Math.round(t)} s of work, ${z} Shazam ${z === 1 ? "call" : "calls"}` + (end[0] === "multi" ? ", plus the multi-song run." : ".") + " Times are estimates from the tests."));
    }
    run();
  };
})();
