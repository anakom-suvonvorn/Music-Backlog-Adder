// experiments.html, fifth part (owner's questions, 2026-12-08): a fair divider (the live network with only
// the divider rule, its marks read with the separate no-music model), short pauses, the spacing between
// marks, and the fingerprint's halves test with 13 s sections. Every number from GUIDE.experiments
// (thr_sweep, p3_runs, grid, pauses, spacing, fp_halves13); the words are hand-written.
(function () {
  const P = window.EXPPAGE; if (!P) return;
  const { E, f3, mean, $ } = P;
  const P3 = E.p3_runs || {}, GRID = E.grid || [], SW = E.thr_sweep || {};
  const pc = (v, d = 0) => (v == null || isNaN(v) ? "–" : (v * 100).toFixed(d) + "%");
  const n0 = (v) => (v == null || isNaN(v) ? "–" : Math.round(v).toString());
  const SEEDS = [0, 10, 20];
  const runs = (rec) => SEEDS.map((s) => P3[`${rec}-s${s}`]).filter(Boolean);
  const avg = (rec, f) => { const v = runs(rec).map(f).filter((x) => x != null); return v.length ? mean(v) : null; };
  // marks at a setting, mean of the 3 training runs (threshold_sweep.json)
  const marks = (rec, thr) => {
    const rows = SEEDS.map((s) => (SW[`${rec}-s${s}`] || []).find((r) => Math.abs(r.thr - thr) < 1e-6)).filter(Boolean);
    if (!rows.length) return null;
    const g = (k) => mean(rows.map((r) => r[k]));
    return { found: g("found"), of: rows[0].of, peaks: g("peaks"), edge: g("edge"), music: g("inside_music"), prec: g("found") / g("peaks") };
  };
  const row = (rec, inputs, file) => GRID.find((g) => g.file === file && g.recipe === rec && g.inputs === inputs && g.model === "mlp");
  const ap = (x) => (x ? f3(x.ap) : "–");
  const per = (x) => (x ? x.per_run.map(f3).join(", ") : "–");

  // the networks compared, in order: recipe, name, where its formula scores are, how its marks are read
  const NETS = [
    { rec: "live", name: "Live network", nm: "none inside; the separate no-music model beside it",
      fp: { 0.5: ["p3-live", "combo_p4_fp_tile_strict"], 0.45: ["p3-live", "combo_p4_thr0.45_fp"], 0.4: ["p3-live", "combo_p4_thr0.4_fp"] },
      fpSep: { 0.5: ["p3-live", "combo_p4_nmonly_fp_tile"], 0.45: ["p3-live", "combo_p5_nmonly_thr0.45_fp"], 0.4: ["p3-live", "combo_p5_nmonly_thr0.4_fp"] },
      nofp: ["p3-live", "combo_p3_nofp"] },
    { rec: "div", name: "Old divider (its own no-music output inside)", nm: "its own, shared with the network",
      fp: { 0.5: ["p3-div", "combo_p4_fp_tile_strict"], 0.45: ["p3-div", "combo_p4_thr0.45_fp"], 0.4: ["p3-div", "combo_p4_thr0.4_fp"] }, nofp: ["p3-div", "combo_p3_nofp"] },
    { rec: "div-readnm", name: "Old divider, read with the separate no-music model", nm: "its own inside (still trained), but marks read with the separate model",
      fp: { 0.5: ["p3-div-readnm", "combo_p5_fp_tile"], 0.45: ["p3-div-readnm", "combo_p5_thr0.45_fp"], 0.4: ["p3-div-readnm", "combo_p5_thr0.4_fp"] }, nofp: ["p3-div-readnm", "combo_p5_nofp"] },
    { rec: "div-sepnm", name: "Fair divider", nm: "none inside; the separate no-music model",
      fp: { 0.5: ["p3-div-sepnm", "combo_p5_fp_tile"], 0.45: ["p3-div-sepnm", "combo_p5_thr0.45_fp"], 0.4: ["p3-div-sepnm", "combo_p5_thr0.4_fp"] }, nofp: ["p3-div-sepnm", "combo_p5_nofp"] },
    { rec: "div-sepnm3", name: "Fair divider, short pauses read as music", nm: "none inside; the separate no-music model, ignoring its no-music stretches under 3 s",
      fp: { 0.5: ["p3-div-sepnm3", "combo_p5b_fp_tile"], 0.45: ["p3-div-sepnm3", "combo_p5b_thr0.45_fp"], 0.4: ["p3-div-sepnm3", "combo_p5b_thr0.4_fp"] }, nofp: ["p3-div-sepnm3", "combo_p5b_nofp"] }];
  const fpRow = (n, t, sep) => { const k = (sep ? n.fpSep : n.fp) || {}; return k[t] ? row(k[t][0], "BTLF", k[t][1]) : null; };

  const box = $("r7-box"); if (!box) return;
  let h = "";

  // ---- why, and what was run
  h += `<h3 id="r7-why">Why the divider network had its own no-music output</h3>
  <p>The divider rule teaches the network to mark <b>every</b> edge of a pause, not only song changes. To read those marks, a mark counts as a song change only if there's music on both sides of it: the marks' curve is multiplied by "how sure there's music" in the 1.5 seconds before and the 1.5 seconds after. That needs a no-music curve. When the divider rule was built (2 December), the plan was a no-music output inside the network, so the divider network was always trained with one. On 7 December the separate no-music model turned out best, but the divider network was never rebuilt to use it. So it carried the no-music lesson in its shared layers, while the live network in option 1 got the separate model. You were right: not a fair comparison.</p>
  <p>Three things were run, all on the same 525 videos, every video judged by models that never saw it:</p>
  <ol><li><b>Re-read (no training):</b> the old divider networks' marks, read with the separate no-music model's curve instead of their own. The networks themselves are unchanged.</li>
  <li><b>The fair divider (3 new training runs, 8 December 02:08–03:37):</b> the live network's exact design and recipe, with only the divider rule changed. No no-music output, no no-music lesson inside. Its marks are read with the separate no-music model, the same one option 1 uses.</li>
  <li><b>Then, from your short-pause question (no training):</b> the fair divider read again, with the separate model's no-music stretches under 3 seconds ignored (<a href="#r7-pauses">why, below</a>).</li></ol>`;

  // ---- marks
  const SETS = [["live", 0.5], ["div", 0.5], ["div", 0.45], ["div-readnm", 0.5], ["div-readnm", 0.45], ["div-sepnm", 0.5], ["div-sepnm", 0.45], ["div-sepnm", 0.4], ["div-sepnm3", 0.5], ["div-sepnm3", 0.45]];
  const nm = (rec) => NETS.find((n) => n.rec === rec);
  const cols = SETS.map(([r, t]) => ({ r, t, m: marks(r, t) })).filter((c) => c.m);
  const sepCaught = avg("nm-only", (x) => x.nomusic && x.nomusic.head_caught);
  h += `<h3 id="r7-marks">The marks</h3>
  <p>Mean of 3 training runs. "Found" = song changes inside music with a mark close enough (of ${cols.length ? cols[0].m.of : "–"} on your marked videos). A setting is how high the curve must rise to make a mark (0.5 = as used so far).</p>
  <div class="tablewrap"><table class="matrix"><thead><tr><th></th>${cols.map((c) => `<th>${nm(c.r).name}<br><small>setting ${c.t}</small></th>`).join("")}</tr></thead><tbody>
  <tr><td>Song changes found</td>${cols.map((c) => `<td><b>${n0(c.m.found)}</b></td>`).join("")}</tr>
  <tr><td>Marks in total</td>${cols.map((c) => `<td>${n0(c.m.peaks)}</td>`).join("")}</tr>
  <tr><td>False marks at pause edges</td>${cols.map((c) => `<td>${n0(c.m.edge)}</td>`).join("")}</tr>
  <tr><td>False marks inside music</td>${cols.map((c) => `<td>${n0(c.m.music)}</td>`).join("")}</tr>
  <tr><td>Share of marks that are real</td>${cols.map((c) => `<td>${pc(c.m.prec)}</td>`).join("")}</tr>
  <tr><td>No-music time caught (at 2% of music wrongly flagged)</td>${cols.map((c) => { const own = avg(c.r, (x) => x.nomusic && x.nomusic.head_caught); return `<td>${c.r === "live" ? `separate model: ${pc(sepCaught)}` : c.r === "div" ? `own output: ${pc(own)}` : `separate model: ${pc(sepCaught)}`}</td>`; }).join("")}</tr>
  </tbody></table></div>`;

  // ---- decision score
  h += `<h3 id="r7-score">The decision score (is it a multi-song video?)</h3>
  <p>Average precision, mean of 3 training runs, scored the one way used on this whole page. "With fingerprint" = the live final formula (small neural net, 1 layer of 16) over the basic inputs, the caption model, the length and the 7 fingerprint numbers (fingerprint version "short repeated pieces", mostly-music slices only). The setting here is the one the formula's mark-based inputs use.</p>
  <div class="tablewrap"><table class="matrix"><thead><tr><th></th><th>Option 1: live network + separate no-music model</th>${NETS.map((n) => `<th>${n.name}</th>`).join("")}</tr></thead><tbody>
  <tr><td>Network alone (simple formula, basic inputs)</td><td>${f3(avg("live", (x) => x.ap))}</td>${NETS.map((n) => `<td>${f3(avg(n.rec, (x) => x.ap))}</td>`).join("")}</tr>
  <tr><td>Live final formula, no fingerprint</td><td>–</td>${NETS.map((n) => `<td>${ap(row(n.nofp[0], "BTL", n.nofp[1]))}</td>`).join("")}</tr>
  ${[0.5, 0.45, 0.4].map((t) => `<tr><td>With fingerprint, setting ${t}</td><td><b>${ap(fpRow(NETS[0], t, true))}</b></td>${NETS.map((n) => `<td>${ap(fpRow(n, t))}</td>`).join("")}</tr>`).join("")}
  <tr><td>… each training run, setting 0.45</td><td>${per(fpRow(NETS[0], 0.45, true))}</td>${NETS.map((n) => `<td>${per(fpRow(n, 0.45))}</td>`).join("")}</tr>
  <tr><td>Multi-song videos caught (with fingerprint, 0.5)</td><td>${pc((fpRow(NETS[0], 0.5, true) || {}).recall)}</td>${NETS.map((n) => `<td>${pc((fpRow(n, 0.5) || {}).recall)}</td>`).join("")}</tr>
  <tr><td>Talky single-song videos flagged (with fingerprint, 0.5)</td><td>${pc((fpRow(NETS[0], 0.5, true) || {}).talk_flagged, 1)}</td>${NETS.map((n) => `<td>${pc((fpRow(n, 0.5) || {}).talk_flagged, 1)}</td>`).join("")}</tr>
  </tbody></table></div>
  <p class="small muted">The "live network" column (no separate no-music model) is here for reference: it is what's live today plus the fingerprint. Scores within about ±0.01 of each other are within the wobble between training runs.</p>`;

  // ---- why the score didn't move
  const em = (rec, k) => avg(rec, (x) => x.cuts && x.cuts.edge_marked && x.cuts.edge_marked[k]);
  h += `<h3 id="r7-whynot">Why better marks didn't raise the decision score</h3>
  <p>The likely reason, measured: when a pause sits between two <b>different</b> songs (126 such pause edges on your marked videos), the live network puts a mark at the pause edge ${pc(em("live", "song differs across gap"))} of the time (and ${pc(em("live", "talk, or same song resumes"))} when it's talk or the same song coming back). The fair divider marks ${pc(em("div-sepnm", "song differs across gap"))} of them, on purpose: that's the rule. For the decision "one song or several", those marks are useful evidence, even if they're in the wrong place as song-change marks. The fingerprint's numbers across pauses (does the music after the pause sound like the music before?) were meant to carry this, but they don't fully replace it. Not tested yet: giving the final formula a count of "pauses with a different song after" from the fingerprint.</p>`;

  // ---- full comparison of the two options
  const o2 = NETS.find((n) => n.rec === "div-sepnm3"), o2m = marks("div-sepnm3", 0.5), o1m = marks("live", 0.5);
  const o2s = fpRow(o2, 0.5), o1s = fpRow(NETS[0], 0.5, true), o1s45 = fpRow(NETS[0], 0.45, true);
  h += `<h3 id="r7-options">The two options, side by side, every part</h3>
  <div class="tablewrap"><table class="where"><thead><tr><th></th><th>Option 1: best score</th><th>Option 2: cleanest marks (fair divider)</th></tr></thead><tbody>
  <tr><td>Song-change network</td><td>The live network, unchanged: pattern blocks, projection, 6 time layers (±32 s), the song-change curve and the multi-song output. 449,523 learned numbers. Trained with clean pieces, real pauses and your sections; marks song changes and both edges of a pause between different songs.</td><td>The same design and recipe (449,523 learned numbers), trained with the divider rule: marks song changes and every edge of a pause of 3 s or more, whatever follows.</td></tr>
  <tr><td>No-music</td><td colspan="2">The separate no-music model: the same design again, trained only on no-music (${pc(sepCaught)} of no-music time caught at 2% of music wrongly flagged; today's gap model: 28%).</td></tr>
  <tr><td>Reading the marks</td><td>A mark is a song change.</td><td>A mark counts only with music on both sides (1.5 s each side, from the no-music model), ignoring its no-music stretches under 3 s.</td></tr>
  <tr><td>Fingerprint</td><td colspan="2">The separate fingerprint model ("short repeated pieces" version, 6-second slices, one every second), comparing mostly-music slices only.</td></tr>
  <tr><td>Final formula</td><td colspan="2">A small neural net (1 layer of 16) over the 16 basic inputs, the caption model, the length numbers and the 7 fingerprint numbers.</td></tr>
  <tr><td>Networks run per video</td><td colspan="2">3: the song-change network, the no-music model, the fingerprint model (today: 1 network + the small gap model).</td></tr>
  <tr><td>Mark setting</td><td colspan="2">0.5 (lower settings: more changes found and more marks, no better decision score; tables above)</td></tr>
  <tr><td>Decision score</td><td><b>${ap(o1s)}</b> (${ap(o1s45)} with the formula's setting at 0.45)</td><td>${ap(o2s)}</td></tr>
  <tr><td>Song changes found (of ${o1m ? o1m.of : "–"})</td><td>${o1m ? n0(o1m.found) : "–"}</td><td>${o2m ? n0(o2m.found) : "–"}</td></tr>
  <tr><td>Marks in total</td><td>${o1m ? n0(o1m.peaks) : "–"}</td><td>${o2m ? n0(o2m.peaks) : "–"}</td></tr>
  <tr><td>False marks at pause edges</td><td>${o1m ? n0(o1m.edge) : "–"}</td><td>${o2m ? n0(o2m.edge) : "–"}</td></tr>
  <tr><td>Share of marks that are real</td><td>${o1m ? pc(o1m.prec) : "–"}</td><td>${o2m ? pc(o2m.prec) : "–"}</td></tr>
  <tr><td>Multi-song videos caught</td><td>${pc((o1s || {}).recall)}</td><td>${pc((o2s || {}).recall)}</td></tr>
  <tr><td>Talky single-song videos flagged</td><td>${pc((o1s || {}).talk_flagged, 1)}</td><td>${pc((o2s || {}).talk_flagged, 1)}</td></tr>
  </tbody></table></div>`;

  // ---- short pauses
  const PA = E.pauses;
  if (PA) {
    const B = PA.buckets, lab = (b) => (b.to_s ? `${b.from_s}–${b.to_s} s` : `${b.from_s} s or more`);
    const nets = PA.nets || {};
    h += `<h3 id="r7-pauses">Short pauses (under 3 seconds)</h3>
    <p>Your worry: in fast videos a 1–2 second pause doesn't count as a pause, so it gets folded into short song sections. What your marks show (pauses between two marked sections, ${PA.pauses} in ${PA.videos} videos):</p>
    <div class="tablewrap"><table class="matrix"><thead><tr><th>Pause length</th>${B.map((b) => `<th>${lab(b)}</th>`).join("")}</tr></thead><tbody>
    <tr><td>Pauses</td>${B.map((b) => `<td>${b.n}</td>`).join("")}</tr>
    <tr><td>… a different song after it</td>${B.map((b) => `<td>${b.different_song_after}</td>`).join("")}</tr>
    <tr><td>… in videos whose sections are under 20 s (median)</td>${B.map((b) => `<td>${b.in_fast_videos}</td>`).join("")}</tr>
    <tr><td>The separate no-music model sees it (its curve passes 0.5 somewhere inside)</td>${B.map((b) => `<td>${pc(b.no_music_model_sees)}</td>`).join("")}</tr>
    <tr><td>… share of the pause's seconds it calls no-music</td>${B.map((b) => `<td>${pc(b.share_of_pause_seconds)}</td>`).join("")}</tr>
    </tbody></table></div>
    <p>So pauses under 3 s are common (${B.filter((b) => b.to_s && b.to_s <= 3).reduce((a, b) => a + b.n, 0)} of ${PA.pauses}), and almost all pauses, short or long, are in fast videos. What the 3-second rule does, everywhere it's used:</p>
    <ul><li><b>Training rule (live and divider alike):</b> a pause under 3 s between two different songs gets <b>one</b> mark in its middle; the same song on both sides gets none. That part is right: marks need 3 s between them, so a 2-second pause can't hold two.</li>
    <li><b>The no-music lesson:</b> every marked pause counts as no music, but only in whole seconds (a pause from 10.3 to 11.8 s covers no whole second), and on top of that the seconds around each marked edge are left out. That second part rested on an assumption written into the code on 2 December, that hand marks are only good to about a second. It was never checked, and it's wrong for your marks: they're saved to a hundredth of a second and you place them carefully. Together, a 2-second pause leaves almost nothing to learn from, a 1-second pause nothing. Being fixed (plan of 8 December). That's why the no-music model barely sees them (table above). It never learned to.</li>
    <li><b>Reading the divider's marks:</b> here the short pauses did real harm. The fair divider puts a mark at ${n0(nets["div-sepnm"] && nets["div-sepnm"].found_before_reading)} of the ${PA.changes_across_short_pauses} song changes across short pauses before the "music on both sides" check, but only ${n0(nets["div-sepnm"] && nets["div-sepnm"].found_within_3s)} after it: whenever the no-music model does see the short pause, the check thinks the mark is a pause edge and drops it. Live marks ${n0(nets.live && nets.live.found_within_3s)}. Fixed by ignoring the no-music model's stretches under 3 s when reading (the training rule's own limit): ${n0(nets["div-sepnm3"] && nets["div-sepnm3"].found_within_3s)} kept, and ${marks("div-sepnm3", 0.5) ? n0(marks("div-sepnm3", 0.5).found) : "–"} changes found overall instead of ${marks("div-sepnm", 0.5) ? n0(marks("div-sepnm", 0.5).found) : "–"} (the last column of the tables above).</li>
    <li><b>The fingerprint:</b> it compares slices from 1 s to 12 s either side of a mark. The marks at changes across short pauses sit inside the pause ${pc(nets.live && nets.live.mark_inside_pause)} of the time (half a second of slack), ${nets.live ? nets.live.median_offset_s.toFixed(1) : "–"} s from its middle typically. So a pause up to 2 s long is skipped, not mixed in. Its "across a pause" numbers only use pauses of 3 s or more; a shorter one counts as music (and as a change, if a mark sits there).</li>
    <li><b>The final formula's pause inputs:</b> 3 s too, the same way. <b>The app's Shazam skipping</b> uses today's gap model with its own 5-second limit, not this rule.</li></ul>
    <p>Not tried yet (needs training): teach the no-music model short pauses by not leaving out the edge seconds when a pause is short.</p>`;
  }

  // ---- spacing
  const SP = E.spacing;
  if (SP) {
    const spc = [3.0, 2.0, 1.5, 1.0], key = (r, t, s) => SP[`${r}|${t}|${s.toFixed(1)}`];
    h += `<h3 id="r7-spacing">Marks closer than 3 seconds</h3>
    <p>Of two peaks closer than the spacing, only the stronger becomes a mark. Re-counted at 3, 2, 1.5 and 1 s (no training), mean of 3 training runs:</p>
    <div class="tablewrap"><table class="where"><thead><tr><th>Network, setting</th>${spc.map((s) => `<th>${s} s</th>`).join("")}</tr></thead><tbody>
    ${[["live", 0.5], ["live", 0.45], ["div-sepnm", 0.5], ["div-sepnm", 0.45]].map(([r, t]) => `<tr><td>${nm(r).name}, ${t}</td>${spc.map((s) => { const x = key(r, t, s); return `<td>${x ? `${n0(x.found)} found, ${n0(x.marks)} marks; changes under 3 s apart: ${n0(x.close_found)} of ${x.close_of}` : "–"}</td>`; }).join("")}</tr>`).join("")}
    </tbody></table></div>
    <p>A shorter spacing finds at most 3 more changes. Changes under 3 s from the next one are found ${(() => { const v = Object.values(SP).map((x) => x.close_found); return v.length ? `${n0(Math.min(...v))}–${n0(Math.max(...v))}` : "–"; })()} of ${(() => { const x = key("live", 0.5, 3.0); return x ? x.close_of : "–"; })()} times at every spacing and setting: the spacing isn't what loses them. The curve doesn't rise twice for two changes that close.</p>`;
  }

  // ---- 13 s halves
  const HV = E.fp_halves13;
  if (HV) {
    const vs = [["tile", "short repeated pieces"], ["v1b", "first design"]].filter(([v]) => HV[v]);
    h += `<h3 id="r7-halves">The halves test with 13-second sections</h3>
    <p>Where 16 s came from: the first fingerprint attempt (inside the network) compared 8-second windows, and each half of a section had to hold one. The separate model's slices are 6 s, so two halves of 6.5 s (13 s sections) are enough. The same saved fingerprints, no training; the score is the chance a same-song pair (the two halves) looks more alike than a pair of different neighbouring songs:</p>
    <div class="tablewrap"><table class="matrix"><thead><tr><th>Fingerprint version</th><th>16 s sections</th><th>13 s sections</th><th>Only the 13–16 s sections</th></tr></thead><tbody>
    ${vs.map(([v, name]) => { const x = HV[v]; return `<tr><td>${name}</td><td>${f3(x["16 s"].model)} <small>(${x["16 s"]["halves pairs"]} pairs; no-learning method ${f3(x["16 s"]["no-learning method"])})</small></td><td>${f3(x["13 s"].model)} <small>(${x["13 s"]["halves pairs"]} pairs; ${f3(x["13 s"]["no-learning method"])})</small></td><td>${f3(x["13-16 s sections only"].model)} <small>(${x["13-16 s sections only"].pairs} pairs; ${f3(x["13-16 s sections only"]["no-learning method"])})</small></td></tr>`; }).join("")}
    </tbody></table></div>
    <p>13-s sections add ${vs.length ? HV[vs[0][0]]["13-16 s sections only"].pairs : "–"} pairs. They score a little lower (shorter halves = fewer slices to average), still far above the no-learning method. Nothing changes in the conclusions about the fingerprint.</p>`;
  }

  // ---- the proposal
  const o2b = fpRow(o2, 0.45);
  h += `<h3 id="r7-proposal">The proposal, updated again</h3>
  <p>With the fair comparison, the two options cost the same (3 networks per video) and differ only in the song-change network's training rule and how its marks are read. What the measurements say:</p>
  <ul><li><b>Decision score: option 1 wins.</b> ${ap(o1s)} against ${ap(o2s)}, higher in every training run (${per(o1s)} against ${per(o2s)}). No version of the divider got closer: the old one ${ap(fpRow(NETS[1], 0.5))}, re-read ${ap(fpRow(NETS[2], 0.5))}, fair ${ap(fpRow(NETS[3], 0.5))}, fair with short pauses as music ${ap(o2s)} (${ap(o2b)} at setting 0.45).</li>
  <li><b>Marks: option 2 wins.</b> ${o2m ? n0(o2m.found) : "–"} song changes found against ${o1m ? n0(o1m.found) : "–"}, with ${o2m ? n0(o2m.edge) : "–"} false marks at pause edges instead of ${o1m ? n0(o1m.edge) : "–"}, and fewer marks in total.</li>
  <li><b>Talky single-song videos flagged:</b> ${pc((o1s || {}).talk_flagged, 1)} with option 1, ${pc((o2s || {}).talk_flagged, 1)} with option 2. Multi-song videos caught: ${pc((o1s || {}).recall)} and ${pc((o2s || {}).recall)}.</li>
  <li><b>Where the marks are used.</b> The app asks Shazam about the stretches between marks, but it leaves out no-music stretches of 5 s or more (the skipping limit) and ignores any mark within 3 s of one (it probes the music either side of such a pause separately). So with a good no-music model, a false mark at the edge of a pause of 5 s or more costs nothing there; at a shorter pause it can still split a probe in two. Where it does show is the orange lines on your labelling page. False marks <b>inside</b> music (which both options have, about the same number) are what cost extra Shazam calls.</li></ul>
  <p><b>My recommendation: option 1</b> (live network + separate no-music model + fingerprint), because the multi-song decision is what starts automatic runs and what you review, and its weak spot (marks at pause edges) mostly stops mattering for Shazam once the no-music model replaces today's gap model (it catches 81% of no-music time instead of 28%). Option 2 stays the better choice if you care most about the marks themselves. Not tried yet, and could get both: give the final formula a count of "pauses where a different song follows" (from the fingerprint), which is the evidence the divider rule throws away (<a href="#r7-whynot">above</a>).</p>
  <p>Either way, going live means: train the final models on all your labels, export the no-music and fingerprint models for the app, compute the 7 fingerprint numbers in the app, retrain the final formula, and replay it on your stored videos before switching. Nothing goes live without your yes.</p>`;

  box.innerHTML = h;
})();
