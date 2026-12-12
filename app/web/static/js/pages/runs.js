// @ts-check
// Multi-song runs list: while a run is running, show its live step and progress (polls
// /multisong/progress every second). When it finishes, fetch this same page again and swap in
// just that run's new row, so nothing else on the page moves or reloads.

const running = () => /** @type {HTMLElement[]} */ ([...document.querySelectorAll('.runs .item[data-status="running"]')]);

async function swapFinished(/** @type {HTMLElement[]} */ rows) {
  const html = await (await fetch(location.href)).text();
  const fresh = new DOMParser().parseFromString(html, "text/html");
  for (const row of rows) {
    const next = fresh.querySelector(`.runs .item[data-run="${row.dataset.run}"]`);
    if (next) row.replaceWith(document.importNode(next, true));
  }
}

async function poll() {
  const rows = running();
  if (!rows.length) return;
  try {
    const d = await (await fetch("/multisong/progress")).json();
    const live = d.runs || {};
    const done = [];
    for (const row of rows) {
      const p = live[row.dataset.run || ""];
      if (!p) { done.push(row); continue; }
      const pct = Math.min(100, Math.round(((p.done || 0) / (p.total || 1)) * 100));
      const label = row.querySelector(".run-label");
      const bar = /** @type {HTMLElement | null} */ (row.querySelector(".run-bar"));
      if (label) label.textContent = p.label || p.phase || "Working…";
      if (bar) bar.style.width = pct + "%";
    }
    if (done.length) await swapFinished(done);
  } catch { /* the server is busy or restarting: try again next tick */ }
  setTimeout(poll, 1000);
}
poll();
