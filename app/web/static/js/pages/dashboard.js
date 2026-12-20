// @ts-check
// Dashboard charts (survey §6-7): "What Review picks next" bar chart + age slider preview, the odds
// donut and the detail bars. Data comes from <script id="dash-data">; every colour comes from the
// theme's variables, so light/dark and your own colours apply here too.

const D = JSON.parse(/** @type {HTMLElement} */ (document.getElementById("dash-data")).textContent || "{}");
const css = (/** @type {string} */ name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const esc = (/** @type {any} */ s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c] || c);
const pct = (/** @type {number} */ v, /** @type {number=} */ dp) => (v * 100).toFixed(dp ?? (v < 0.001 ? 3 : 1)) + "%";
const num = (/** @type {number} */ n) => n.toLocaleString();

// Kinds group into five families, each with a theme colour.
/** @param {string} k */
const family = (k) => k.startsWith("yt") || k === "youtube" ? "YouTube" : k.startsWith("ig") || k === "instagram" ? "Instagram"
  : k === "spotify" ? "Spotify" : k === "text" ? "Text" : "Other";
const FAMILY_VAR = { YouTube: "--bad", Instagram: "--song-4", Spotify: "--good", Text: "--song-2", Other: "--muted" };
/** @param {string} k */
const kindColour = (k) => css(FAMILY_VAR[/** @type {keyof FAMILY_VAR} */ (family(k))]);
// Database words in plain words.
const WORDS = { spotify: "Spotify", fetched: "found", needs_manual: "needs manual", pending: "waiting", auto_added: "added automatically",
  already_in: "already in", yt_video: "YouTube video", yt_shorts: "YouTube short", yt_music: "YouTube Music",
  ig_reel: "Instagram reel", ig_post: "Instagram post", text: "Text note", other: "Link" };
const word = (/** @type {string} */ k) => WORDS[/** @type {keyof WORDS} */ (k)] || String(k).replace(/_/g, " ");

// ---- the hover box --------------------------------------------------------------------------
const tip = /** @type {HTMLElement} */ (document.getElementById("tip"));
/** @param {string} html @param {number} x @param {number} y */
function showTip(html, x, y) {
  tip.innerHTML = html; tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight, pad = 14;
  let tx = x + pad, ty = y + pad;
  if (tx + w > innerWidth) tx = x - w - pad;
  if (ty + h > innerHeight) ty = y - h - pad;
  tip.style.left = Math.max(4, tx) + "px"; tip.style.top = Math.max(4, ty) + "px";
}
const hideTip = () => { tip.hidden = true; };

// ---- What Review picks next: one bar per waiting item ------------------------------------------
const canvas = /** @type {HTMLCanvasElement} */ (document.getElementById("poolCanvas"));
let scale = localStorage.getItem("poolScale") === "tier" ? "tier" : "global";
const BAR = 4, GAP = 1;

function drawPool() {
  const pool = D.pool || [], n = pool.length;
  const box = /** @type {HTMLElement} */ (canvas.parentElement);
  box.classList.toggle("is-empty", !n);
  if (!n) { canvas.hidden = true; box.dataset.empty = "The review pool is empty."; return; }
  canvas.hidden = false;
  // Width first: a chart wider than its box gets a scrollbar, which takes room off the bottom. Measuring
  // the height before that drew the lowest 15 px behind the scrollbar, hiding every small bar until a
  // redraw. (A tiny height while measuring keeps the old canvas from adding a vertical scrollbar.)
  const W = Math.max(n * (BAR + GAP), box.clientWidth - 2);
  canvas.style.width = W + "px"; canvas.style.height = "1px";
  const H = box.clientHeight || 200;
  const dpr = devicePixelRatio || 1;
  canvas.style.height = H + "px";
  canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  ctx.scale(dpr, dpr);
  const top = 18, plot = H - top - 4;
  const globalMax = Math.max(...pool.map((/** @type {any} */ x) => x.p)) || 1;
  /** @type {Record<number, number>} */ const tierMax = {};
  for (const x of pool) tierMax[x.m] = Math.max(tierMax[x.m] || 0, x.p);
  pool.forEach((/** @type {any} */ x, /** @type {number} */ i) => {
    const h = Math.max((x.p / (scale === "tier" ? tierMax[x.m] || 1 : globalMax)) * plot, 2);
    ctx.fillStyle = kindColour(x.k);
    ctx.fillRect(i * (BAR + GAP), top + plot - h, BAR, h);
  });
  // A line and an "N×" label where each times-sent group starts.
  ctx.font = `600 ${parseFloat(css("font-size")) * 0.6875 || 10}px Manrope, system-ui, sans-serif`;
  ctx.textBaseline = "top";
  pool.forEach((/** @type {any} */ x, /** @type {number} */ i) => {
    if (i && x.m === pool[i - 1].m) return;
    const at = i * (BAR + GAP);
    if (i) { ctx.fillStyle = css("--line"); ctx.fillRect(at - 1, 0, 1, H); }
    ctx.fillStyle = css("--muted"); ctx.fillText(x.m + "×", at + 3, 3);
  });
  document.querySelectorAll("#scaleSeg button").forEach((b) => b.classList.toggle("on", /** @type {HTMLElement} */ (b).dataset.scale === scale));
}

/** @param {MouseEvent} e */
const barAt = (e) => Math.floor((e.clientX - canvas.getBoundingClientRect().left) / (BAR + GAP));
canvas.addEventListener("mousemove", (e) => {
  const x = (D.pool || [])[barAt(e)];
  if (!x) return hideTip();
  const more = x.n > 1 ? ` <span class="dim">+${x.n - 1} more song${x.n > 2 ? "s" : ""}</span>` : "";
  showTip(`<b>${esc(x.t)}</b>${more}<br><span class="dim">#${x.id} · ${esc(word(x.k))}${x.d ? " · first sent " + esc(x.d) : ""}</span><br>`
    + `Sent ${x.m}× · shown-next chance <b>${pct(x.p, 2)}</b>`
    + (x.dup > 1 ? `<br><span class="dim">This song is in ${x.dup} waiting items (boosted)</span>` : "")
    + (x.already_in ? `<br><span class="dim">Already in a playlist (comes up less)</span>` : "")
    + `<br><span class="dim">About 1 in ${x.p > 0 ? num(Math.round(1 / x.p)) : "∞"} picks · click to review</span>`, e.clientX, e.clientY);
});
canvas.addEventListener("mouseleave", hideTip);
canvas.addEventListener("click", (e) => { const x = (D.pool || [])[barAt(e)]; if (x?.id != null) location.href = "/review?link_id=" + x.id; });
document.getElementById("scaleSeg")?.addEventListener("click", (e) => {
  const b = /** @type {HTMLElement} */ (e.target).closest("button");
  if (!b) return;
  scale = b.dataset.scale || "global";
  localStorage.setItem("poolScale", scale);
  drawPool();
});

function drawLegend() {
  const fams = [...new Set((D.pool || []).map((/** @type {any} */ x) => family(x.k)))];
  /** @type {HTMLElement} */ (document.getElementById("kindLegend")).innerHTML = fams.map((f) =>
    `<span><i class="sw fam-${f.toLowerCase()}"></i>${f}</span>`).join("");
}

// ---- donut: odds of being shown next ----------------------------------------------------------
const DONUT = ["--accent", "--button", "--warn", "--song-4", "--song-2", "--good"];
function drawDonut() {
  const el = /** @type {HTMLElement} */ (document.getElementById("probDonut"));
  const slices = D.prob_slices || [], total = slices.reduce((/** @type {number} */ a, /** @type {any} */ s) => a + s.value, 0);
  if (!slices.length || total <= 0) { el.innerHTML = '<p class="empty">No data yet.</p>'; return; }
  const colour = (/** @type {any} */ s, /** @type {number} */ i) => s.id == null ? css("--line") : css(DONUT[i % DONUT.length]);
  const NS = "http://www.w3.org/2000/svg", R = 50, r = 30;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  let a0 = -Math.PI / 2;
  const pt = (/** @type {number} */ rad, /** @type {number} */ a) => `${50 + rad * Math.cos(a)} ${50 + rad * Math.sin(a)}`;
  slices.forEach((/** @type {any} */ s, /** @type {number} */ i) => {
    const a1 = a0 + Math.min(s.value / total, 0.9999) * 2 * Math.PI, big = a1 - a0 > Math.PI ? 1 : 0;
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", `M${pt(R, a0)} A${R} ${R} 0 ${big} 1 ${pt(R, a1)} L${pt(r, a1)} A${r} ${r} 0 ${big} 0 ${pt(r, a0)} Z`);
    p.setAttribute("fill", colour(s, i));
    p.addEventListener("mousemove", (e) => showTip(`<b>${esc(s.label)}</b><br>${pct(s.value / total, 2)} of picks`
      + (s.id != null ? '<br><span class="dim">click to review</span>' : ""), e.clientX, e.clientY));
    p.addEventListener("mouseleave", hideTip);
    if (s.id != null) p.addEventListener("click", () => { location.href = "/review?link_id=" + s.id; });
    svg.appendChild(p);
    a0 = a1;
  });
  const legend = slices.map((/** @type {any} */ s, /** @type {number} */ i) => {
    const sw = `<i class="sw" data-c="${i}"></i>`;
    const name = `<span class="cut">${esc(s.label)}</span><span class="muted">${pct(s.value / total)}</span>`;
    return s.id != null ? `<a href="/review?link_id=${s.id}">${sw}${name}</a>` : `<span>${sw}${name}</span>`;
  }).join("");
  el.innerHTML = `<div class="donut-legend">${legend}</div>`;
  el.prepend(svg);
  el.querySelectorAll(".sw").forEach((sw) => { /** @type {HTMLElement} */ (sw).style.background = colour(slices[Number(/** @type {HTMLElement} */ (sw).dataset.c)], Number(/** @type {HTMLElement} */ (sw).dataset.c)); });
}

// ---- horizontal bars --------------------------------------------------------------------------
/** @param {string} id @param {{label: string, value: number, text?: string, colour?: string, tipText?: string}[]} rows */
function hbars(id, rows) {
  const el = /** @type {HTMLElement} */ (document.getElementById(id));
  if (!rows.length) { el.innerHTML = '<p class="empty">No data yet.</p>'; return; }
  const max = Math.max(...rows.map((r) => r.value), 1);
  el.innerHTML = rows.map((r, i) => `<div class="hb" data-i="${i}"><span class="cut">${esc(r.label)}</span>`
    + `<span class="track"><i></i></span><span class="v">${r.text ?? num(r.value)}</span></div>`).join("");
  el.querySelectorAll(".hb").forEach((row) => {
    const r = rows[Number(/** @type {HTMLElement} */ (row).dataset.i)];
    const fill = /** @type {HTMLElement} */ (row.querySelector("i"));
    fill.style.width = (r.value / max) * 100 + "%";
    if (r.colour) fill.style.background = r.colour;
    row.addEventListener("mousemove", (e) => showTip(`<b>${esc(r.label)}</b><br>${r.tipText || num(r.value)}`, /** @type {MouseEvent} */ (e).clientX, /** @type {MouseEvent} */ (e).clientY));
    row.addEventListener("mouseleave", hideTip);
  });
}
const pairs = (/** @type {[string, number][]} */ arr) => arr.map(([k, v]) => ({ label: word(k), value: v }));

function drawHist() {
  hbars("hist", (D.tier_hist || []).slice().sort((/** @type {any} */ a, /** @type {any} */ b) => b.m - a.m)
    .map((/** @type {any} */ t) => ({ label: `${t.m}× sent`, value: t.c, colour: css("--good"),
      text: `${num(t.c)} · ${pct(t.share, 0)}`, tipText: `${num(t.c)} items · ${pct(t.share)} of picks` })));
}

function drawAll() {
  drawPool(); drawLegend(); drawDonut(); drawHist();
  hbars("byKind", (D.by_kind || []).map((/** @type {[string, number]} */ [k, v]) => ({ label: word(k), value: v, colour: kindColour(k) })));
  hbars("linkStatus", pairs(D.link_status || []));
  hbars("songStatus", pairs(D.song_status || []));
  hbars("resMethod", pairs(D.res_method || []));
  hbars("decisions", pairs(D.decisions || []));
  hbars("bySource", (D.by_source || []).map((/** @type {any} */ s) => ({ label: s.name, value: s.mentions,
    text: `${num(s.mentions)} · ${num(s.links)} items`, tipText: `${num(s.mentions)} mentions, ${num(s.links)} unique items` })));
  hbars("playlists", (D.playlists || []).map((/** @type {any} */ p) => ({ label: p.name, value: p.cached,
    text: `${num(p.cached)} · +${num(p.added)}`, tipText: `${num(p.cached)} songs in it, ${num(p.added)} added from here` })));
}

// ---- "Random leans to": previews live, saved only on Apply --------------------------------------
const slider = /** @type {HTMLInputElement} */ (document.getElementById("ageBias"));
const ageText = /** @type {HTMLElement} */ (document.getElementById("ageText"));
const ageBtns = /** @type {HTMLElement} */ (document.getElementById("ageBtns"));
const saved = Number(slider.value);
// Far end of the slider in the multiply model: picker.MAX_AGE_RATIO (the favoured end is 30x the middle).
const MAX_AGE_RATIO = 30;
/** @param {number} v @param {any} split */
function describe(v, split) {
  const share = Math.round(Math.abs(v) * 100);
  let what;
  if (D.pick_model === "multiply") {   // D51: age multiplies each item's weight
    const ends = Math.round(MAX_AGE_RATIO ** (2 * Math.abs(v)));
    what = v === 0 ? "Off: age doesn't change the odds."
      : `The ${v > 0 ? "oldest" : "newest"} item is about ${ends.toLocaleString()}× as likely as the ${v > 0 ? "newest" : "oldest"}, all else equal.`;
  } else {   // old send-groups model: age is a share of the picks
    what = v === 0 ? "Off: the usual odds."
      : `${share}% of picks favour ${v > 0 ? "older" : "newer"} items` + (share === 100 ? " (age alone decides)." : "; the rest use the usual odds.");
  }
  return what + (split?.average ? ` A pick was first sent around ${split.average} on average.` : "");
}
ageText.textContent = describe(saved, D.age_split);
let timer = 0, seq = 0;
slider.addEventListener("input", () => {
  const v = Number(slider.value), moved = Math.abs(v - saved) > 1e-9;
  ageBtns.hidden = !moved;
  ageText.textContent = describe(v, null) + " Updating…";
  clearTimeout(timer);
  timer = window.setTimeout(async () => {
    const mine = ++seq;
    try {
      const r = await (await fetch("/dashboard/odds?age_bias=" + v)).json();
      if (mine !== seq) return;   // a newer position is already on its way
      Object.assign(D, { pool: r.pool, tier_hist: r.tier_hist, prob_slices: r.prob_slices });
      drawPool(); drawLegend(); drawDonut(); drawHist();
      ageText.textContent = describe(v, r.age_split) + (moved ? " Preview only until you apply it." : "");
    } catch { ageText.textContent = describe(v, null) + " (the preview failed)"; }
  }, 150);
});
document.getElementById("ageReset")?.addEventListener("click", () => { slider.value = String(saved); slider.dispatchEvent(new Event("input")); });

drawAll();
addEventListener("resize", () => drawPool());
// Light/dark or your own colours changed in another tab: redraw with the new colours.
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => setTimeout(drawAll, 0));
