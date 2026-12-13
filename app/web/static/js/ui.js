// @ts-check
/** Small behaviours every page gets (D44). Loaded by base.html as a module.
 *
 *  - <button data-pop="id">  opens/closes the popover with that id (class "pop"); a click
 *    outside or Escape closes it.
 *  - <button data-copy="text">  copies the text and says "Copied" for a moment.
 *  - <form data-confirm="question">  asks before submitting.
 *  - Exports `post()` for the no-reload actions (fetch POST of a form or an object).
 */

// Narrow windows: the Menu button opens the sidebar's links under the top bar.
document.querySelector(".menu-btn")?.addEventListener("click", (e) => {
  const side = /** @type {HTMLElement} */ (/** @type {HTMLElement} */ (e.currentTarget).closest(".side"));
  const open = side.classList.toggle("open");
  /** @type {HTMLElement} */ (e.currentTarget).setAttribute("aria-expanded", String(open));
});

// Boxes marked data-scroll-end open scrolled to the bottom (Logs: newest line).
for (const el of document.querySelectorAll("[data-scroll-end]")) el.scrollTop = el.scrollHeight;

/** @type {HTMLElement | null} */
let openPop = null;

function closePop() {
  if (openPop) { openPop.hidden = true; openPop = null; }
}

document.addEventListener("click", (e) => {
  const t = /** @type {HTMLElement} */ (e.target);
  const opener = /** @type {HTMLElement | null} */ (t.closest("[data-pop]"));
  if (opener) {
    const pop = document.getElementById(opener.dataset.pop || "");
    if (!pop) return;
    const wasOpen = pop === openPop;
    closePop();
    if (!wasOpen) { pop.hidden = false; openPop = pop; }
    e.preventDefault();
    return;
  }
  if (openPop && !openPop.contains(t)) closePop();

  const copier = /** @type {HTMLElement | null} */ (t.closest("[data-copy]"));
  if (copier) {
    navigator.clipboard.writeText(copier.dataset.copy || "").then(() => {
      const old = copier.innerHTML;
      copier.textContent = "Copied";
      setTimeout(() => { copier.innerHTML = old; }, 1200);
    });
  }
});

document.addEventListener("keydown", (e) => { if (e.key === "Escape") closePop(); });

// Filter boxes: picking an option applies it at once; a preset fills a from-to range.
document.addEventListener("change", (e) => {
  const el = /** @type {HTMLInputElement} */ (e.target);
  if (el.matches("[data-autosubmit]") && el.form) el.form.requestSubmit();
});
document.addEventListener("click", (e) => {
  const b = /** @type {HTMLElement} */ (e.target).closest("[data-range]");
  if (!b) return;
  const [lo, hi] = (/** @type {HTMLElement} */ (b).dataset.range || "|").split("|");
  const box = /** @type {HTMLElement} */ (b.closest(".pop"));
  const ins = box.querySelectorAll("input[type=number], input[type=date]");
  /** @type {HTMLInputElement} */ (ins[0]).value = lo;
  /** @type {HTMLInputElement} */ (ins[1]).value = hi;
  /** @type {HTMLInputElement} */ (ins[0]).form?.requestSubmit();
});

document.addEventListener("submit", (e) => {
  const form = /** @type {HTMLFormElement} */ (e.target);
  // <button data-confirm-click="Sure?">: asks only when that button sent the form (e.g. a
  // Delete next to a Save in the same form).
  const by = /** @type {HTMLElement | null} */ (/** @type {SubmitEvent} */ (e).submitter);
  if (by && by.dataset.confirmClick && !confirm(by.dataset.confirmClick)) { e.preventDefault(); return; }
  const q = form.dataset.confirm;
  if (q && !confirm(q)) { e.preventDefault(); return; }
  if (form.dataset.inline !== undefined) { e.preventDefault(); inlineSubmit(form); return; }
  // <form data-busy="Working…">: a slow action; say so on its button while the page loads.
  if (form.dataset.busy) {
    const b = /** @type {HTMLButtonElement | null} */ (form.querySelector("button[type=submit], button:not([type])"));
    if (b) { b.textContent = form.dataset.busy; setTimeout(() => { b.disabled = true; }, 0); }
  }
});

/**
 * <form data-inline="Removed {title} from Do later." data-title="Idol · YOASOBI">: sends the form
 * in the background and replaces its row (the closest .item) with that message and an Undo
 * button. The server answers {ok, error?, undo: {url, fields}} (routes/shared._inline). Nothing else on the
 * page changes, so whatever you marked elsewhere stays.
 * @param {HTMLFormElement} form
 */
async function inlineSubmit(form) {
  const row = /** @type {HTMLElement} */ (form.closest(".item") || form);
  const before = row.innerHTML;
  const btns = form.querySelectorAll("button");
  btns.forEach((b) => { b.disabled = true; });
  try {
    const res = await post(form.action, form);
    if (res.ok === false) throw new Error(res.error || "That didn't work.");
    const msg = (form.dataset.inline || "Done.").replace("{title}", form.dataset.title || "it");
    row.classList.add("removed");
    row.innerHTML = "";
    const text = document.createElement("div");
    text.className = "grow";
    text.textContent = msg;
    row.append(text);
    if (res.undo) {
      const undo = document.createElement("button");
      undo.type = "button"; undo.className = "link"; undo.textContent = "Undo";
      undo.addEventListener("click", async () => {
        undo.disabled = true;
        try {
          await post(res.undo.url, res.undo.fields);
          row.classList.remove("removed");
          row.innerHTML = before;
          row.querySelectorAll("button").forEach((b) => { b.disabled = false; });
        } catch (err) { undo.disabled = false; text.textContent = String(/** @type {Error} */ (err).message); }
      });
      row.append(undo);
    }
  } catch (err) {
    btns.forEach((b) => { b.disabled = false; });
    alert(/** @type {Error} */ (err).message);
  }
}

/**
 * POST without reloading the page. `body` is a form element or a plain object.
 * Resolves to the parsed JSON (or text) answer; throws with the server's message on failure.
 * @param {string} url
 * @param {HTMLFormElement | Record<string, string | number | boolean>} body
 * @returns {Promise<any>}
 */
export async function post(url, body) {
  let data;
  if (body instanceof HTMLFormElement) data = new FormData(body);
  else {
    data = new FormData();
    for (const [k, v] of Object.entries(body)) data.append(k, String(v));
  }
  const r = await fetch(url, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" } });
  const type = r.headers.get("content-type") || "";
  const answer = type.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((answer && answer.error) || String(answer) || r.statusText);
  return answer;
}

/** Format seconds as m:ss. @param {number} s */
export function clock(s) {
  if (!isFinite(s) || s < 0) s = 0;
  const m = Math.floor(s / 60);
  return `${m}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
}
