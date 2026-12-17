// @ts-check
/** The labelling page ("Where is each song?", train_label.html).
 *  The timeline does the drawing and editing; this file loads the video's data, lists the marked
 *  songs under it, wires the buttons and the S / C keys, files the item into Do later without a
 *  reload (so marks survive), and fills the save form.
 *  Server side: GET /train/multisong/{id}/data, POST /train/multisong/{id}/do-later,
 *  POST /train/multisong/label (main.py; rules in multisong/detector/service.py).
 */
import "../audio-player.js";
import "../wave-timeline.js";
import { post, clock } from "../ui.js";
import { derive, fromModel, fromShazam } from "../sections.js";

const $ = (/** @type {string} */ id) => /** @type {any} */ (document.getElementById(id));
const box = $("labeller");
const LINK = box.dataset.link;
const tl = $("timeline"), player = $("player");
const CURVES_KEY = "label_curves";

// ---- Do later (no reload: the marks on the page stay) ---------------------------------------
$("doLater").addEventListener("click", async () => {
  const b = $("doLater");
  b.disabled = true;
  try {
    await post(`/train/multisong/${LINK}/do-later`, {});
    b.innerHTML = '<svg class="icon line"><use href="#i-check"/></svg> In Do later';
  } catch (e) {
    const why = String(/** @type {Error} */ (e).message || "");
    if (why.startsWith("Already saved")) { b.title = why; b.textContent = "Already saved"; return; }
    b.disabled = false;
    b.textContent = "Do later (failed, try again)";
  }
});

// ---- the list of marked songs ---------------------------------------------------------------
function render() {
  /** @type {import("../sections.js").Section[]} */
  const secs = tl.sections;
  const list = $("secList");
  list.innerHTML = "";
  const newSong = secs.reduce((m, s) => Math.max(m, s.song), 0) + 1;
  secs.forEach((s, i) => {
    const row = document.createElement("div");
    row.className = "secrow";
    const sw = document.createElement("span");
    sw.className = "swatch";
    sw.style.background = `var(--song-${((s.song - 1) % 8) + 1})`;
    const sel = document.createElement("select");
    sel.setAttribute("aria-label", "Which song this part is");
    for (let n = 1; n <= newSong; n++) {
      const o = document.createElement("option");
      o.value = String(n);
      o.textContent = `Song ${n}${n === newSong ? " (new)" : ""}`;
      o.selected = n === s.song;
      sel.append(o);
    }
    sel.addEventListener("change", () => { s.song = +sel.value; sel.blur(); tl.sections = secs; });
    const go = document.createElement("a");
    go.href = "#"; go.className = "time";
    go.textContent = `${clock(s.start)} – ${clock(s.end)}`;
    go.addEventListener("click", (e) => { e.preventDefault(); player.seek(s.start); player.play(); });
    row.append(sw, sel, go);
    if (i > 0 && secs[i - 1].song !== s.song) {
      const join = document.createElement("button");
      join.type = "button"; join.className = "join"; join.textContent = "Same song as before";
      join.title = "Joins it to the part before: one song if they touch, the same song coming back if there's a gap";
      join.addEventListener("click", () => { s.song = secs[i - 1].song; tl.sections = secs; });
      row.append(join);
    }
    const rm = document.createElement("button");
    rm.type = "button"; rm.className = "rm"; rm.textContent = "Remove";
    rm.setAttribute("aria-label", `Remove the part at ${clock(s.start)}`);
    rm.addEventListener("click", () => { tl.sections = secs.filter((_, j) => j !== i); });
    row.append(rm);
    list.append(row);
  });

  const d = derive(secs, tl.duration);
  $("summary").textContent = secs.length
    ? `${d.songs} song${d.songs === 1 ? "" : "s"} · ${d.cuts.length} song change${d.cuts.length === 1 ? "" : "s"} · `
      + (d.gaps.length ? `no music: ${d.gaps.map((g) => `${clock(g[0])}–${clock(g[1])}`).join(", ")}` : "music all the way through")
    : "";
  $("sectionsField").value = JSON.stringify(secs.map((s) => ({ start: +s.start.toFixed(2), end: +s.end.toFixed(2), song: s.song })));
  const marking = secs.length > 0 || tl.open !== null;
  $("saveSongs").hidden = !marking;
  $("saveSongs").textContent = `Save the songs${secs.length ? ` (${d.songs} song${d.songs === 1 ? "" : "s"})` : ""}`;
  $("quickMulti").hidden = marking;
  $("quickSingle").hidden = marking;
  $("toggle").textContent = tl.open === null ? "Song starts here (S)" : "Song ends here (S)";
}
tl.addEventListener("change", render);

// ---- buttons and keys -------------------------------------------------------------------------
$("toggle").addEventListener("click", () => tl.markAt(player.currentTime));
$("split").addEventListener("click", () => tl.cutAt(player.currentTime));
$("useModel").addEventListener("click", () => { tl.sections = fromModel(tl.data.guessCuts || [], tl.data.gapGuess || [], tl.duration); });
$("useShazam").addEventListener("click", () => { tl.sections = fromShazam(tl.data.matches || [], tl.duration); });
$("clearAll").addEventListener("click", () => { tl.open = null; tl.sections = []; });

/** Typing into a real text box blocks the keys; sliders, checkboxes and dropdowns don't. */
const typing = (/** @type {any} */ el) => el && (el.isContentEditable || el.tagName === "TEXTAREA"
  || (el.tagName === "INPUT" && !["range", "checkbox", "radio", "button", "submit"].includes(el.type)));
window.addEventListener("keydown", (ev) => {
  if (typing(ev.target) || ev.repeat || ev.ctrlKey || ev.metaKey || ev.altKey) return;
  const k = ev.key.toLowerCase();
  if (k !== "s" && k !== "c") return;
  ev.preventDefault();
  if (k === "s") tl.markAt(player.currentTime);
  else tl.cutAt(player.currentTime);
}, true);

// The detector's curves, remembered between visits.
function setCurves(/** @type {boolean} */ on) {
  tl.curves = on;
  $("showCurves").checked = on;
  $("curveKey").hidden = !on;
  localStorage.setItem(CURVES_KEY, on ? "1" : "0");
  tl.draw();
}
$("showCurves").addEventListener("change", () => setCurves($("showCurves").checked));

// "How to mark" stays folded once you've closed it.
const howto = $("howto");
howto.open = localStorage.getItem("label_howto") !== "closed";
howto.addEventListener("toggle", () => localStorage.setItem("label_howto", howto.open ? "open" : "closed"));

// Saving with a song still open means it ends here, rather than quietly losing it.
$("labelForm").addEventListener("submit", () => { if (tl.open !== null) tl.markAt(player.currentTime); });

// ---- load --------------------------------------------------------------------------------------
let tries = 0, waited = false;
async function load() {
  /** @type {any} */
  let d;
  try {
    d = await (await fetch(`/train/multisong/${LINK}/data`)).json();
  } catch {
    // The server can be busy while it downloads the audio: try again for a while.
    if (++tries < 30) setTimeout(load, 2000);
    else $("loading").textContent = "Couldn't get this video's data. Reload the page to try again.";
    return;
  }
  if (d.audio === "fetching") { waited = true; setTimeout(load, 2000); return; }
  $("loading").hidden = true;
  // The player asked for the audio when the page opened. If the server was still downloading it,
  // that answer was "not found": the player showed 0:00 and couldn't play until a hard reload.
  if (waited || !(player.duration > 0)) player.reload();
  if (d.audio === "failed") { $("failed").hidden = false; return; }
  $("ready").hidden = false;
  $("durationField").value = d.duration.toFixed(2);
  if (d.p_multi != null) { $("pm").hidden = false; $("pm").textContent = `Model: ${Math.round(d.p_multi * 100)}% multi-song`; }
  if (!(d.cuts || []).length && !(d.gap_guess || []).length) $("useModel").hidden = true;
  if (!(d.segments || []).length) $("useShazam").hidden = true;
  tl.data = {
    duration: d.duration, energy: d.energy, matches: d.segments, guessCuts: d.cuts, gapGuess: d.gap_guess,
    probs: d.probs, probsStep: d.probs_step, gapProbs: d.gap_probs,
  };
  tl.sections = ((d.saved || {}).sections || []).map((/** @type {any} */ s) => ({ ...s }));
  setCurves(localStorage.getItem(CURVES_KEY) === "1");
  render();
}
load();
