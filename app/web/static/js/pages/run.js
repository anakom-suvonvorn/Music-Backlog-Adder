// @ts-check
// A run's details (multisong_debug.html). In a smart run's Shazam step: fetch the whole video's
// waveform, draw it with the run's parts, gaps, cuts and clips (the JSON inside <wave-timeline>),
// make "Play from 0:16" jump the one player there, and highlight the clip under the playhead in
// both the timeline and the list.
import "../audio-player.js";
import "../wave-timeline.js";

const tl = /** @type {any} */ (document.getElementById("runtl"));
const player = /** @type {any} */ (document.getElementById("runplayer"));
const status = document.getElementById("tlStatus");

async function loadTimeline() {
  if (!tl) return;
  const known = JSON.parse(tl.querySelector('script[type="application/json"]')?.textContent || "{}");
  try {
    const res = await fetch(tl.dataset.src);
    const wave = await res.json();
    if (!res.ok) throw new Error(wave.error || "The waveform couldn't be made.");
    tl.data = { ...known, duration: wave.duration, energy: wave.energy };
    if (status) status.hidden = true;
  } catch (err) {
    if (status) status.textContent = String(/** @type {Error} */ (err).message);
  }
}

if (tl) {
  loadTimeline();

  const rows = /** @type {HTMLElement[]} */ ([...document.querySelectorAll(".clip-row")]);
  // The timeline says which clip the playhead is in; light up that row.
  tl.addEventListener("clip", (/** @type {CustomEvent} */ e) => {
    rows.forEach((r) => r.classList.toggle("playing", Number(r.dataset.clip) === e.detail.index));
  });

  document.addEventListener("click", (e) => {
    const b = /** @type {HTMLElement | null} */ (/** @type {HTMLElement} */ (e.target).closest("[data-seek]"));
    if (!b || !player) return;
    player.seek(Number(b.dataset.seek));
    player.play();
  });

  const sw = /** @type {HTMLInputElement | null} */ (document.getElementById("runCurves"));
  sw?.addEventListener("change", () => { tl.curves = sw.checked; tl.draw(); });
}
