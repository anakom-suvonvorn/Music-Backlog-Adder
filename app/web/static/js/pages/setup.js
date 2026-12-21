// @ts-check
// Setup: tabs (the #hash picks one, so a form's redirect lands back on its tab), the YouTube
// reconnect steps, the live progress bars (playlist copies, Instagram, matching), the playlist
// search, and the listening passes editor. Settings themselves save through settings.js.
import "../settings.js";
import { post } from "../ui.js";

const $ = (/** @type {string} */ id) => /** @type {HTMLElement} */ (document.getElementById(id));

// ---- tabs ------------------------------------------------------------------------------
const panels = /** @type {HTMLElement[]} */ ([...document.querySelectorAll(".tab-panel")]);
function showTab() {
  const want = location.hash.slice(1);
  const id = panels.some((p) => p.id === want) ? want : "ytm";
  panels.forEach((p) => { p.hidden = p.id !== id; });
  document.querySelectorAll(".setup-tabs a").forEach((a) => a.classList.toggle("on", a.getAttribute("href") === `#${id}`));
}
window.addEventListener("hashchange", showTab);
showTab();

// ---- reconnect YouTube (device code) ------------------------------------------------------
const start = /** @type {HTMLButtonElement | null} */ (document.getElementById("oauthStart"));
const flow = $("oauthFlow");
/** @param {string} html */
const say = (html) => { flow.hidden = false; flow.innerHTML = html; };
async function pollOauth() {
  try {
    const d = await (await fetch("/setup/oauth/poll")).json();
    if (d.status === "connected") { say('<p class="good-text">Connected. Reloading…</p>'); setTimeout(() => location.reload(), 1200); return; }
    if (d.status === "expired") { say('<p class="bad-text">The code expired. Press Reconnect again.</p>'); if (start) start.disabled = false; return; }
    if (d.status === "error") { say(`<p class="bad-text">That didn't work: ${d.detail || "unknown error"}</p>`); if (start) start.disabled = false; return; }
  } catch { /* try again */ }
  setTimeout(pollOauth, 4000);
}
start?.addEventListener("click", async () => {
  start.disabled = true;
  say('<p class="muted">Starting…</p>');
  try {
    const d = await (await fetch("/setup/oauth/start", { method: "POST" })).json();
    if (d.error) { say(`<p class="bad-text">${d.error}</p>`); start.disabled = false; return; }
    say(`<ol class="code-steps">
      <li>Open <a href="${d.verification_url}" target="_blank" rel="noopener">${d.verification_url.replace(/^https?:\/\//, "")}</a></li>
      <li>Enter this code: <code class="device-code">${d.user_code}</code> <button type="button" class="sm" data-copy="${d.user_code}">Copy</button></li>
      <li class="muted">Approve access. Waiting…</li></ol>`);
    pollOauth();
  } catch { say('<p class="bad-text">Couldn\'t start. Try again.</p>'); start.disabled = false; }
});

// ---- progress bars ----------------------------------------------------------------------
/** One labelled bar. @param {string} name @param {string} right @param {number} pct @param {string} cls */
const bar = (name, right, pct, cls) =>
  `<div class="pbar ${cls}"><div class="pbar-top"><span>${name}</span><span class="muted">${right}</span></div><div class="bar wide"><span style="width:${pct}%"></span></div></div>`;
const pct = (/** @type {number} */ a, /** @type {number} */ b) => (b ? Math.min(100, Math.round((a / b) * 100)) : 0);

async function pollCache() {
  const box = $("cacheProgress");
  try {
    const d = await (await fetch("/setup/cache-progress")).json();
    const items = d.items || [];
    if (items.length) {
      box.hidden = false;
      const rows = items.map((/** @type {any} */ it) => it.error ? bar(it.name, "failed", 100, "bad")
        : bar(it.name, it.total ? `${it.cached} / ${it.total}${it.done ? " ✓" : ""}` : (it.done ? "done" : "waiting"),
          it.done ? 100 : pct(it.cached, it.total), it.done ? "good" : "")).join("");
      const finished = !d.active && items.every((/** @type {any} */ i) => i.done);
      let tail = "";
      if (finished) tail = d.error ? `<p class="bad-text">${d.error}</p>`
        : `<p class="good-text">Done: duplicates spotted and preferences learned.${d.verify ? ` Re-checked ${d.verify.checked} added songs, ${d.verify.reverted} sent back to Review.` : ""}</p>`;
      box.innerHTML = rows + tail;
      if (finished) return;
    }
  } catch { /* next tick */ }
  setTimeout(pollCache, 1000);
}
pollCache();

async function pollIg() {
  try {
    const d = await (await fetch("/setup/ig-progress")).json();
    const box = $("igProgress");
    if (!d.total) box.innerHTML = '<p class="muted">No Instagram reels yet.</p>';
    else {
      const active = d.pending > 0;
      box.innerHTML = bar(active ? "Looking at reels…" : "All reels looked at", `${d.processed} / ${d.total} (${pct(d.processed, d.total)}%)`,
        pct(d.processed, d.total), active ? "" : "good") +
        `<p class="muted small">Found ${d.fetched} (Shazam ${d.by_shazam} · caption ${d.by_caption}) · no song found ${d.manual} · couldn't open ${d.failed}${active ? ` · waiting ${d.pending}` : ""}</p>`;
    }
  } catch { /* next tick */ }
  setTimeout(pollIg, 3000);
}
pollIg();

async function pollMatch() {
  try {
    const d = await (await fetch("/setup/match-progress")).json();
    const box = $("matchProgress");
    if (!d.total) box.innerHTML = '<p class="muted">No songs to find yet.</p>';
    else {
      const active = d.pending > 0;
      box.innerHTML = bar(active ? "Finding songs on YouTube Music…" : "Songs found on YouTube Music", `${d.matched} / ${d.total} (${pct(d.matched, d.total)}%)`,
        pct(d.matched, d.total), active ? "" : "good") +
        `<p class="muted small">${active ? `${d.pending} waiting · ` : ""}${d.failed ? `${d.failed} couldn't be found.` : "Nothing failed."}</p>`;
      const retry = document.getElementById("retryUnmatched");
      if (retry) retry.textContent = d.failed ? `Try the ${d.failed} again` : "Try the failed ones again";
    }
  } catch { /* next tick */ }
  setTimeout(pollMatch, 3000);
}
pollMatch();

// ---- playlists: search + ticked count ------------------------------------------------------
const search = /** @type {HTMLInputElement | null} */ (document.getElementById("plSearch"));
search?.addEventListener("input", () => {
  const q = search.value.trim().toLowerCase();
  document.querySelectorAll(".pl-list label").forEach((l) => { /** @type {HTMLElement} */ (l).hidden = !!q && !(l.textContent || "").toLowerCase().includes(q); });
});
document.querySelector(".pl-list")?.addEventListener("change", () => {
  $("tickedCount").textContent = String(document.querySelectorAll('.pl-list input:checked').length);
});

// ---- listening passes ---------------------------------------------------------------------
const passes = document.getElementById("passes");
const passTick = document.getElementById("passesSaved");
async function savePasses() {
  if (!passes || !passTick) return;
  const pairs = [...passes.querySelectorAll(".pass")].map((p) => [...p.querySelectorAll("input")].map((i) => i.value));
  try {
    await post("/settings/shazam-passes", { pairs: JSON.stringify(pairs) });
    passTick.textContent = "Saved"; passTick.className = "saved show";
    setTimeout(() => passTick.classList.remove("show"), 1600);
  } catch (err) { passTick.textContent = String(/** @type {Error} */ (err).message); passTick.className = "saved show bad"; }
}
passes?.addEventListener("change", savePasses);
passes?.addEventListener("click", (e) => {
  const rm = /** @type {HTMLElement} */ (e.target).closest(".rm");
  if (rm) { rm.closest(".pass")?.remove(); savePasses(); }
});
document.getElementById("addPass")?.addEventListener("click", () => {
  const first = passes?.querySelector(".pass");
  if (!passes || !first) return;
  const row = /** @type {HTMLElement} */ (first.cloneNode(true));
  row.querySelectorAll("input").forEach((i) => { i.value = i.getAttribute("aria-label") === "Step" ? "2" : "5"; });
  passes.append(row);
  savePasses();
});

// ---- "Add a new source": the file button shows the picked file's name ----------------------
document.querySelectorAll(".file-pick input[type=file]").forEach((inp) => inp.addEventListener("change", () => {
  const f = /** @type {HTMLInputElement} */ (inp).files?.[0];
  const label = /** @type {HTMLElement} */ (inp.closest(".file-pick"));
  const span = /** @type {HTMLElement} */ (label.querySelector("[data-file-name]"));
  span.textContent = f ? f.name : "Choose file…";
  label.classList.toggle("picked", !!f);
  label.title = f ? f.name : "";
}));

// ---- restart the app -------------------------------------------------------------------
// The server starts a helper and exits; wait for it to answer again, then reload.
const restartBtn = /** @type {HTMLButtonElement | null} */ (document.getElementById("restartApp"));
restartBtn?.addEventListener("click", async () => {
  if (!confirm("Restart Music Backlog Adder? Anything running (like a matching pass) stops; it takes a few seconds.")) return;
  const note = $("restartNote");
  note.hidden = false;
  note.textContent = "Restarting…";
  restartBtn.disabled = true;
  try {
    await post("/setup/restart-server", {});
  } catch (e) {
    note.textContent = String(/** @type {Error} */ (e).message || e);
    restartBtn.disabled = false;
    return;
  }
  await new Promise((r) => setTimeout(r, 1500)); // the old app is still closing
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch("/setup", { method: "HEAD", cache: "no-store" });
      if (r.ok || r.status === 405) { location.reload(); return; }
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 1000));
  }
  note.textContent = "It hasn't come back after a minute. Start it with the \"Start Music Backlog Adder\" shortcut.";
});

// ---- caption model download (D54) --------------------------------------------------------
const dl = /** @type {HTMLButtonElement | null} */ (document.getElementById("modelsDownload"));
async function pollModels() {
  const box = $("modelsProgress");
  const d = await (await fetch("/setup/models/progress")).json();
  box.hidden = false;
  if (d.error) { box.innerHTML = `<p class="bad-text">${d.error}</p>`; if (dl) dl.disabled = false; return; }
  if (!d.missing.length) { box.innerHTML = '<p class="good-text">Downloaded. Reloading…</p>'; setTimeout(() => location.reload(), 1000); return; }
  const mb = (/** @type {number} */ b) => `${Math.round(b / 1e6)} MB`;
  box.innerHTML = bar(d.file || "Starting…", d.total_bytes ? `${mb(d.done_bytes)} / ${mb(d.total_bytes)}` : "", pct(d.done_bytes, d.total_bytes), "");
  if (d.active) setTimeout(pollModels, 800);
}
if (dl) dl.addEventListener("click", async () => {
  dl.disabled = true;
  await post("/setup/models/download", {});
  pollModels();
});
