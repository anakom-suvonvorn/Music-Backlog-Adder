// @ts-check
// Train page: while a training runs, show its log (every 2 s); when it ends, come back to the
// page with how it went (?done=ok / fail), which the server turns into the result message.

const log = /** @type {HTMLElement | null} */ (document.getElementById("jobLog"));

if (log && log.dataset.active) {
  const timer = setInterval(async () => {
    try {
      const d = await (await fetch("/train/job-progress")).json();
      log.hidden = false;
      log.textContent = d.tail || "";
      log.scrollTop = log.scrollHeight;
      if (!d.active) {
        clearInterval(timer);
        location.href = `/train?done=${d.ok ? "ok" : "fail"}`;
      }
    } catch { /* busy server: next tick */ }
  }, 2000);
}
