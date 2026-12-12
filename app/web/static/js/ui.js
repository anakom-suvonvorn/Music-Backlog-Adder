// @ts-check
/** Small behaviours every page gets (D44). Loaded by base.html as a module.
 *
 *  - <button data-pop="id">  opens/closes the popover with that id (class "pop"); a click
 *    outside or Escape closes it.
 *  - <button data-copy="text">  copies the text and says "Copied" for a moment.
 *  - <form data-confirm="question">  asks before submitting.
 *  - Exports `post()` for the no-reload actions (fetch POST of a form or an object).
 */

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

document.addEventListener("submit", (e) => {
  const form = /** @type {HTMLFormElement} */ (e.target);
  const q = form.dataset.confirm;
  if (q && !confirm(q)) e.preventDefault();
});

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
