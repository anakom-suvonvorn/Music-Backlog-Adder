// @ts-check
// Rejected: "Save it" puts a song you still want in playlists and/or Liked Music. It stays rejected.
import { showSaving } from "../saving.js";
import { post } from "../ui.js";

for (const btn of /** @type {NodeListOf<HTMLButtonElement>} */ (document.querySelectorAll("[data-save]"))) {
  const form = /** @type {HTMLFormElement} */ (document.getElementById(btn.dataset.save || ""));
  const msg = /** @type {HTMLElement} */ (form.querySelector(".save-msg"));
  const likeChip = () => /** @type {HTMLElement | null} */ (form.querySelector(".like-chip"));
  const say = (/** @type {string} */ text) => { msg.textContent = text; msg.hidden = !text; };
  const liked = () => {
    const badge = document.createElement("span");
    badge.className = "liked-badge sm"; badge.textContent = "Liked";
    likeChip()?.replaceWith(badge);
  };
  const savedIn = (/** @type {string} */ names) => {
    const line = /** @type {HTMLElement} */ (form.parentElement?.querySelector(".saved-in"));
    line.hidden = false;
    line.textContent = (line.textContent ? line.textContent + ", " : "Saved in: ") + names;
  };
  const open = (/** @type {boolean} */ on) => {
    form.hidden = !on;
    btn.setAttribute("aria-expanded", String(on));
    if (!on) /** @type {any} */ (form.querySelector("yt-player"))?.pause();
    if (!on || form.dataset.asked || !likeChip()) return;
    form.dataset.asked = "1";   // is it liked already? A network call, so only once it's opened
    post("/rejected/liked", { song_id: form.dataset.song || "" })
      .then((d) => { if (d.liked) { liked(); savedIn("Liked Music"); } }).catch(() => {});
  };
  btn.addEventListener("click", () => open(!!form.hidden));
  form.querySelector("[data-close]")?.addEventListener("click", () => open(false));
  form.addEventListener("change", () => say(""));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!form.querySelector("input:checked")) { say("Tick a playlist or Like first."); return; }
    const done = showSaving(form);
    try {
      const d = await post("/rejected/save", form);
      if (d.saved) savedIn(d.saved);
      if (d.ok) { open(false); btn.remove(); return; }
      // Some didn't go through: take the ones that did off the list, so only the rest is sent again.
      for (const id of d.added) form.querySelector(`[name=playlist_ids][value="${id}"]`)?.closest(".pl-row")?.remove();
      if (d.liked) liked();
      say("Didn't go through: " + d.failed);
    } catch (err) { say(/** @type {Error} */ (err).message); } finally { done(); }
  });
}
