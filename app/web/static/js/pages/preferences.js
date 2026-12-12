// @ts-check
// Preferences: settings.js saves each setting; this file makes the look change at once
// (light/dark, theme) and runs "Your own colours", which saves per mode via /preferences/colour.
import "../settings.js";
import { post } from "../ui.js";

const root = document.documentElement;
const form = /** @type {HTMLFormElement} */ (document.getElementById("prefs"));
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
  const res = await post("/preferences/colour", { key, mode: mode(), value });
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

// Rows that only matter for one choice: "How many" needs a snooze; the Others boxes per mode.
function showRows() {
  const val = (/** @type {string} */ n) => /** @type {HTMLInputElement | null} */ (form.querySelector(`input[name="${n}"]:checked`))?.value;
  const hide = (/** @type {string} */ k, /** @type {boolean} */ h) => {
    const r = /** @type {HTMLElement | null} */ (form.querySelector(`[data-row="${k}"]`)); if (r) r.hidden = h;
  };
  hide("skip_delay_value", val("skip_delay_mode") === "off");
  const cov = val("others_mode") === "coverage";
  hide("others_threshold", cov); hide("others_coverage", !cov); hide("others_buffer", !cov);
}
form.addEventListener("change", showRows);
showRows();
fillColours();
