// @ts-check
// Quick add page (D50): the Want slider says what it means, Ctrl+Enter adds, and rows whose song is
// still being looked up refresh themselves until the song finder has had its go.

const data = JSON.parse(document.getElementById("quick-data")?.textContent || "{}");
/** {send count: how many items have it} @type {Record<string, number>} */
const spread = data.spread || {};

const form = /** @type {HTMLFormElement | null} */ (document.querySelector(".quick-form"));
const box = /** @type {HTMLTextAreaElement | null} */ (form?.querySelector("textarea[name=text]") || null);
const want = /** @type {HTMLInputElement | null} */ (document.getElementById("want"));
const out = document.getElementById("wantOut");
const hint = document.getElementById("wantHint");

/** How many items were sent at least `n` times. @param {number} n */
function itemsAtLeast(n) {
  let c = 0;
  for (const [sends, count] of Object.entries(spread)) if (Number(sends) >= n) c += count;
  return c;
}

function showWant() {
  if (!want || !out || !hint) return;
  const n = Number(want.value);
  out.textContent = n === 1 ? "Counts as 1 send" : `Counts as ${n} sends`;
  if (n === 1) { hint.textContent = "Like sending it once."; hint.classList.remove("warn-text"); return; }
  const k = itemsAtLeast(n);
  const total = itemsAtLeast(1);
  hint.textContent = k
    ? `Like sending it ${n} times. Only ${k.toLocaleString()} of your ${total.toLocaleString()} items were sent ${n}+ times, so it will come up in Review much sooner.`
    : `Like sending it ${n} times. Nothing else was sent that often, so it goes to the very front of Review's odds.`;
  hint.classList.toggle("warn-text", n >= 3);
}
want?.addEventListener("input", showWant);
showWant();

box?.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form?.requestSubmit(); }
});

// Rows still waiting on the song finder: ask every few seconds, for up to three minutes.
const WAITING = new Set(["looking", "matching"]);
const started = Date.now();
async function refresh() {
  const cells = /** @type {HTMLElement[]} */ ([...document.querySelectorAll("[data-state-for]")])
    .filter((c) => WAITING.has(c.dataset.state || ""));
  if (!cells.length || Date.now() - started > 180_000) return;
  const ids = [...new Set(cells.map((c) => c.dataset.stateFor))].join(",");
  try {
    const r = await fetch(`/quick-add/states?ids=${ids}`);
    if (r.ok) {
      /** @type {Record<string, {state: string, html: string}>} */
      const st = await r.json();
      for (const c of cells) {
        const s = st[c.dataset.stateFor || ""];
        if (s && s.state !== c.dataset.state) { c.dataset.state = s.state; c.innerHTML = s.html; }
      }
    }
  } catch { /* the app restarting: try again next time */ }
  setTimeout(refresh, 4000);
}
setTimeout(refresh, 3000);
