// @ts-check
// Save-as-you-go settings (the Settings page, Review's chooser): every control marked data-setting saves
// itself when it changes, by POSTing {key: its name, value} to /settings/set. The row then shows
// "Saved" for a moment, or why it couldn't be saved (and the box goes back to what was saved).
// Other scripts can listen for the "setting-saved" event on document ({detail: {key, value}}).
import { post } from "./ui.js";

/** @param {HTMLElement} el @param {string} text @param {boolean} bad */
function say(el, text, bad) {
  const tick = el.closest(".set-row")?.querySelector(".saved");
  if (!tick) return;
  tick.textContent = text;
  tick.classList.toggle("bad", bad);
  tick.classList.add("show");
  clearTimeout(Number(tick.dataset.t));
  if (!bad) tick.dataset.t = String(setTimeout(() => tick.classList.remove("show"), 1600));
}

// Any control marked data-setting saves itself, wherever it sits on the page.
document.addEventListener("change", async (e) => {
  const el = /** @type {HTMLInputElement} */ (e.target);
  if (!el.name || el.dataset.setting === undefined) return;
  const value = el.type === "checkbox" ? (el.checked ? el.value : el.dataset.off || "") : el.value;
  // Segmented choices: move the highlight to the picked one.
  if (el.type === "radio") el.closest(".pick")?.querySelectorAll("label").forEach((l) => l.classList.toggle("on", l.contains(el)));
  try {
    const res = await post("/settings/set", { key: el.name, value });
    if (el.type === "number" || el.type === "text") { el.value = res.value; el.defaultValue = res.value; }
    say(el, "Saved", false);
    document.dispatchEvent(new CustomEvent("setting-saved", { detail: { key: el.name, value: res.value } }));
  } catch (err) {
    say(el, String(/** @type {Error} */ (err).message), true);
    if (el.type === "number" || el.type === "text") el.value = el.defaultValue;
  }
});
// Settings forms never submit (Enter in a number box would otherwise reload the page).
document.querySelectorAll("form[data-settings]").forEach((f) => f.addEventListener("submit", (e) => e.preventDefault()));

// <div data-show-when="pick_model=tiers">: shown only while that setting has that value (or one of "a|b") (a row that
// only matters for one choice). Follows the control on the page, so it switches as you pick.
function showWhen() {
  for (const el of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll("[data-show-when]"))) {
    const [key, want] = (el.dataset.showWhen || "").split("=");
    const picked = /** @type {HTMLInputElement | null} */ (document.querySelector(`[data-setting][name="${key}"]:checked`));
    if (picked) el.hidden = !want.split("|").includes(picked.value);
  }
}
document.addEventListener("change", showWhen);
showWhen();
