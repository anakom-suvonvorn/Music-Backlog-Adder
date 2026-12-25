// @ts-check
// Settings: the sections (the #hash picks one, so a form's redirect lands back on it), the search over
// all of them, the YouTube reconnect steps, the live progress bars, the playlist search, the listening
// passes editor and the look (theme and your own colours change at once). Settings themselves save
// through settings.js.
import "../settings.js";
import { post } from "../ui.js";

const $ = (/** @type {string} */ id) => /** @type {HTMLElement} */ (document.getElementById(id));

// ---- sections and search ---------------------------------------------------------------
const page = $("settings");
const sections = /** @type {HTMLElement[]} */ ([...page.querySelectorAll(".tab-panel")]);
const finder = /** @type {HTMLInputElement} */ ($("findSetting"));
/** Section names from before the page was regrouped (old links and bookmarks). @type {Record<string, string>} */
const OLD = { ytm: "connections", sources: "files", multisong: "several" };

/** What a row, block or group can be found by. @param {HTMLElement} el */
const textOf = (el) => `${el.dataset.words || ""} ${el.textContent || ""}`.toLowerCase();

function show() {
  const words = finder.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const finding = words.length > 0;
  page.classList.toggle("finding", finding);
  const hash = location.hash.slice(1), want = OLD[hash] || hash;
  const open = sections.some((s) => s.id === want) ? want : sections[0].id;
  document.querySelectorAll(".sec-nav a").forEach((a) => a.classList.toggle("on", !finding && a.getAttribute("href") === `#${open}`));
  let found = 0;
  for (const sec of sections) {
    let any = false;
    for (const group of /** @type {NodeListOf<HTMLElement>} */ (sec.querySelectorAll("[data-group]"))) {
      // A group whose own name or words fit is shown whole; otherwise only the rows that fit.
      const name = `${sec.querySelector(".sec-name")?.textContent} ${group.dataset.words}`.toLowerCase();
      const whole = !finding || words.every((w) => name.includes(w));
      let here = whole;
      for (const row of /** @type {NodeListOf<HTMLElement>} */ (group.querySelectorAll(".set-row, [data-block]"))) {
        if (row.parentElement?.closest("[data-block]")) continue;  // its block is shown or not as one
        const fits = whole || words.every((w) => `${name} ${textOf(row)}`.includes(w));
        row.classList.toggle("not-found", !fits);
        if (fits && finding && !row.hidden && row.matches(".set-row")) found++;
        here = here || fits;
      }
      if (finding && whole && !group.querySelector(".set-row")) found++;
      group.hidden = !here;
      any = any || here;
      const fold = group.querySelector("details.fine");
      if (fold instanceof HTMLDetailsElement) {
        const hit = [...fold.querySelectorAll(".set-row")].some((r) => !r.classList.contains("not-found"));
        fold.classList.toggle("not-found", !hit);
        if (finding) { if (hit && !fold.open) { fold.open = true; fold.dataset.opened = "1"; } }
        else if (fold.dataset.opened) { fold.open = false; delete fold.dataset.opened; }
      }
    }
    sec.hidden = finding ? !any : sec.id !== open;
  }
  $("findNone").hidden = !finding || found > 0;
  $("findCount").textContent = finding && found ? `${found} found` : "";
}
finder.addEventListener("input", show);
finder.addEventListener("keydown", (e) => { if (e.key === "Escape") { finder.value = ""; show(); } });
document.addEventListener("keydown", (e) => {
  if (e.key !== "/" || /** @type {HTMLElement} */ (e.target).matches("input, textarea, select")) return;
  e.preventDefault(); finder.focus();
});
// Picking a section ends the search, also when it's the one that was open.
document.querySelector(".sec-nav")?.addEventListener("click", () => { finder.value = ""; setTimeout(show, 0); });
window.addEventListener("hashchange", () => { finder.value = ""; show(); });
show();

// ---- reconnect YouTube (device code) ------------------------------------------------------
const start = /** @type {HTMLButtonElement | null} */ (document.getElementById("oauthStart"));
const flow = $("oauthFlow");
/** @param {string} html */
const say = (html) => { flow.hidden = false; flow.innerHTML = html; };
async function pollOauth() {
  try {
    const d = await (await fetch("/settings/oauth/poll")).json();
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
    const d = await (await fetch("/settings/oauth/start", { method: "POST" })).json();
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
    const d = await (await fetch("/settings/cache-progress")).json();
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
    const d = await (await fetch("/settings/ig-progress")).json();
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
    const d = await (await fetch("/settings/match-progress")).json();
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
    await post("/settings/restart-server", {});
  } catch (e) {
    note.textContent = String(/** @type {Error} */ (e).message || e);
    restartBtn.disabled = false;
    return;
  }
  await new Promise((r) => setTimeout(r, 1500)); // the old app is still closing
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch("/settings", { method: "HEAD", cache: "no-store" });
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
  const d = await (await fetch("/settings/models/progress")).json();
  box.hidden = false;
  if (d.error) { box.innerHTML = `<p class="bad-text">${d.error}</p>`; if (dl) dl.disabled = false; return; }
  if (!d.missing.length) { box.innerHTML = '<p class="good-text">Downloaded. Reloading…</p>'; setTimeout(() => location.reload(), 1000); return; }
  const mb = (/** @type {number} */ b) => `${Math.round(b / 1e6)} MB`;
  box.innerHTML = bar(d.file || "Starting…", d.total_bytes ? `${mb(d.done_bytes)} / ${mb(d.total_bytes)}` : "", pct(d.done_bytes, d.total_bytes), "");
  if (d.active) setTimeout(pollModels, 800);
}
if (dl) dl.addEventListener("click", async () => {
  dl.disabled = true;
  await post("/settings/models/download", {});
  pollModels();
});

// ---- the look: theme and your own colours, saved per mode ---------------------------------
const root = document.documentElement;
const dark = window.matchMedia("(prefers-color-scheme: dark)");
const styleTag = /** @type {HTMLStyleElement} */ (document.getElementById("custom-colours"));
/** The colours saved as your own: {light: {name: "#hex"}, dark: {...}}. @type {any} */
let custom = { light: {}, dark: {} };

const mode = () => root.dataset.mode === "dark" ? "dark" : "light";

/** Rewrite the <style> block that holds your own colours. */
function writeCustom() {
  styleTag.textContent = ["light", "dark"].map((m) => {
    const cols = Object.entries(custom[m] || {});
    return cols.length ? `:root[data-mode="${m}"] { ${cols.map(([k, v]) => `--${k}:${v};`).join(" ")} }` : "";
  }).join(" ");
}

/** Fill each colour box with the colour in use now. */
function fillColours() {
  const cs = getComputedStyle(root), m = mode();
  document.getElementById("colourMode").textContent = m === "dark" ? "dark mode" : "light mode";
  for (const row of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll(".colour"))) {
    const key = row.dataset.key || "";
    const now = cs.getPropertyValue(`--${key}`).trim().toUpperCase();
    /** @type {HTMLInputElement} */ (row.querySelector("input")).value = /^#[0-9A-F]{6}$/.test(now) ? now : "#000000";
    /** @type {HTMLElement} */ (row.querySelector(".hex")).textContent = now;
    /** @type {HTMLElement} */ (row.querySelector(".reset")).hidden = !(custom[m] && custom[m][key]);
  }
}

// Read what the server rendered into the <style> block, so Reset knows what is yours.
for (const m of /** @type {const} */ (["light", "dark"])) {
  const rule = new RegExp(`:root\\[data-mode="${m}"\\] \\{([^}]*)\\}`).exec(styleTag.textContent || "");
  if (rule) for (const [, k, v] of rule[1].matchAll(/--([\w-]+):(#[0-9A-Fa-f]{6})/g)) custom[m][k] = v;
}

document.addEventListener("setting-saved", (/** @type {any} */ e) => {
  const { key, value } = e.detail;
  if (key === "ui_mode") {
    root.dataset.modePref = value;
    root.dataset.mode = value === "system" ? (dark.matches ? "dark" : "light") : value;
  }
  if (key === "ui_theme") {
    root.dataset.theme = value;
    custom = { light: {}, dark: {} };   // the server dropped them too
    writeCustom();
    document.querySelectorAll(".theme-card").forEach((c) => c.classList.toggle("on", /** @type {HTMLElement} */ (c).dataset.theme === value));
  }
  if (key === "ui_mode" || key === "ui_theme") fillColours();
});
dark.addEventListener("change", () => setTimeout(fillColours, 0));

/** @param {string} key @param {string} value  "" = back to the theme's colour */
async function saveColour(key, value) {
  const res = await post("/settings/colour", { key, mode: mode(), value });
  custom = res.custom;
  writeCustom();
  fillColours();
}

document.querySelectorAll(".colour").forEach((row) => {
  const key = /** @type {HTMLElement} */ (row).dataset.key || "";
  const input = /** @type {HTMLInputElement} */ (row.querySelector("input"));
  // Live while dragging the picker; saved when it's let go.
  input.addEventListener("input", () => root.style.setProperty(`--${key}`, input.value));
  input.addEventListener("change", async () => { root.style.removeProperty(`--${key}`); await saveColour(key, input.value.toUpperCase()); });
  row.querySelector(".reset")?.addEventListener("click", () => saveColour(key, ""));
});
fillColours();
