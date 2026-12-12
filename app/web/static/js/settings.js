// @ts-check
// Save-as-you-go settings (Preferences, Setup): inside <form data-settings>, every control saves
// itself when it changes, by POSTing {key: its name, value} to /settings/set. The row then shows
// "Saved" for a moment, or why it couldn't be saved (and the box goes back to what was saved).
// Other scripts can listen for the "setting-saved" event on the form ({detail: {key, value}}).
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

for (const form of /** @type {NodeListOf<HTMLFormElement>} */ (document.querySelectorAll("form[data-settings]"))) {
  form.addEventListener("submit", (e) => e.preventDefault());
  form.addEventListener("change", async (e) => {
    const el = /** @type {HTMLInputElement} */ (e.target);
    if (!el.name || el.dataset.nosave !== undefined) return;
    const value = el.type === "checkbox" ? (el.checked ? el.value : el.dataset.off || "") : el.value;
    // Segmented choices: move the highlight to the picked one.
    if (el.type === "radio") el.closest(".pick")?.querySelectorAll("label").forEach((l) => l.classList.toggle("on", l.contains(el)));
    try {
      const res = await post("/settings/set", { key: el.name, value });
      if (el.type === "number" || el.type === "text") { el.value = res.value; el.defaultValue = res.value; }
      say(el, "Saved", false);
      form.dispatchEvent(new CustomEvent("setting-saved", { detail: { key: el.name, value: res.value } }));
    } catch (err) {
      say(el, String(/** @type {Error} */ (err).message), true);
      if (el.type === "number" || el.type === "text") el.value = el.defaultValue;
    }
  });
}
