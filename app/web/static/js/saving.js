// @ts-check
// "Adding 2 of 5…": saving a song waits for every add on YouTube, so this polls how far it is
// meanwhile. The box is _ui/saving.html saving_box().

const $ = (/** @type {string} */ id) => /** @type {HTMLElement} */ (document.getElementById(id));

/**
 * Call right before the form is sent; it needs an op_id input. Returns a function that hides the
 * box (only needed when the page stays).
 * @param {HTMLFormElement} form
 */
export function showSaving(form) {
  const op = Math.random().toString(36).slice(2) + Date.now().toString(36);
  /** @type {HTMLInputElement} */ (form.querySelector("input[name=op_id]")).value = op;
  const box = $("opOverlay"), fill = $("opFill");
  $("opTitle").textContent = "Saving…";
  $("opLabel").textContent = "\u00a0";
  fill.className = "fill busy"; fill.style.width = "";
  const show = setTimeout(() => { box.hidden = false; }, 200);   // quick saves don't flash it
  const poll = setInterval(async () => {
    try {
      const p = await (await fetch("/review/op-progress?op=" + op)).json();
      if (!p.total) return;
      $("opTitle").textContent = `Adding ${Math.min(p.done + 1, p.total)} of ${p.total}…`;
      $("opLabel").textContent = p.label || "";
      fill.className = "fill"; fill.style.width = (100 * p.done / p.total) + "%";
    } catch { /* keep waiting */ }
  }, 350);
  const stop = () => { clearTimeout(show); clearInterval(poll); box.hidden = true; };
  // Back button brings this page back from the cache: don't leave it stuck.
  addEventListener("pageshow", (ev) => { if (ev.persisted) stop(); }, { once: true });
  return stop;
}
