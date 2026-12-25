// @ts-check
// Tags page: a tag's name or description turns into a box when clicked (or Enter on it) and saves
// itself when you click away or press Enter; Esc puts it back. No Save buttons, nothing cut off.
import { post } from "../ui.js";

/** @param {HTMLElement} el */
function startEdit(el) {
  if (el.querySelector("input, textarea")) return;
  const row = /** @type {HTMLElement} */ (el.closest(".tag-row"));
  const field = el.dataset.field || "name";
  const old = el.dataset.value || "";
  const shown = el.innerHTML;
  const box = field === "name" ? document.createElement("input") : document.createElement("textarea");
  box.value = old;
  if (box instanceof HTMLTextAreaElement) box.rows = Math.max(2, Math.ceil(old.length / 70));
  if (field === "description") box.placeholder = "What it means (optional)";
  el.textContent = "";
  el.appendChild(box);
  box.focus();
  box.select();
  let done = false;
  const show = (/** @type {string} */ v) => {
    if (field === "description") {
      el.textContent = v || "No description yet (click to add one)";
      el.classList.toggle("empty", !v);
    } else el.textContent = v;
  };
  const cancel = () => { done = true; el.innerHTML = shown; };
  const save = async () => {
    if (done) return;
    done = true;
    const v = box.value.trim();
    if (v === old) { el.innerHTML = shown; return; }
    const other = /** @type {HTMLElement} */ (row.querySelector(`[data-field="${field === "name" ? "description" : "name"}"]`));
    const body = { kind: row.dataset.kind || "reject", tag_id: row.dataset.tag || "",
      name: field === "name" ? v : (other.dataset.value || ""),
      description: field === "description" ? v : (other.dataset.value || "") };
    const tick = /** @type {HTMLElement} */ (row.querySelector(".saved"));
    try {
      await post("/tags/edit", body);
      el.dataset.value = v;
      show(v);
      tick.textContent = "Saved"; tick.classList.remove("bad");
    } catch (e) {
      el.innerHTML = shown;
      tick.textContent = String(/** @type {Error} */ (e).message || "Didn't save").replace(/^another tag/, "Another tag");
      tick.classList.add("bad");
    }
    tick.classList.add("show");
    setTimeout(() => tick.classList.remove("show"), 2500);
  };
  box.addEventListener("blur", save);
  box.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); cancel(); }
    else if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); box.blur(); }
  });
}

document.addEventListener("click", (e) => {
  const el = /** @type {HTMLElement | null} */ (/** @type {HTMLElement} */ (e.target).closest(".tag-row .edit-me"));
  if (el) startEdit(el);
});
document.addEventListener("keydown", (e) => {
  const el = /** @type {HTMLElement} */ (e.target);
  if (e.key === "Enter" && el.classList?.contains("edit-me") && el.closest(".tag-row")) { e.preventDefault(); startEdit(el); }
});

// What rejecting with a tag leads to: saved the moment it's chosen.
document.querySelectorAll("select.tag-means").forEach((el) => el.addEventListener("change", async () => {
  const pick = /** @type {HTMLSelectElement} */ (el);
  const saved = pick.closest(".tag-row")?.querySelector(".saved");
  try {
    await post("/tags/means", { tag_id: pick.dataset.tag, means: pick.value });
    if (saved) saved.textContent = "Saved";
  } catch (e) { if (saved) saved.textContent = /** @type {Error} */ (e).message; }
}));
