// @ts-check
// Review page behaviour (review.html, review_empty.html; D45 pool, D16 single/multi split).
// Everything that keeps you on the item (Rabbit hole, item tags, the note) saves without a reload,
// so ticks, likes and notes you made on the page stay.
import "../audio-player.js";
import "../settings.js";
import { post } from "../ui.js";

const $ = (/** @type {string} */ sel, /** @type {ParentNode} */ root = document) => /** @type {HTMLElement | null} */ (root.querySelector(sel));
const esc = (/** @type {any} */ t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] || c);

// Messages show once: take them out of the URL so a reload doesn't repeat them.
{
  const u = new URL(location.href);
  if (["msg", "fail", "err", "choose"].some((k) => u.searchParams.has(k))) {
    ["msg", "fail", "err", "choose"].forEach((k) => u.searchParams.delete(k));
    history.replaceState(null, "", u.pathname + (u.search || ""));
  }
}

// ---- Choose what to review -------------------------------------------------------------------
const chooser = $("#chooser"), chip = $("#poolChip");
const chForm = /** @type {HTMLFormElement | null} */ ($("#chooserForm"));
function showChooser(/** @type {boolean} */ open) {
  if (!chooser) return;
  chooser.hidden = !open;
  chip?.setAttribute("aria-expanded", String(open));
  if (open) refreshPool();
  if (open) chooser.scrollIntoView({ block: "nearest" });
}
chip?.addEventListener("click", () => showChooser(!!chooser?.hidden));
$("#openChooser")?.addEventListener("click", () => showChooser(true));
$("#chooserClose")?.addEventListener("click", () => showChooser(false));
/** How many items match, and how many each choice of a filter would leave. */
async function refreshPool() {
  if (!chForm) return;
  const q = new URLSearchParams(/** @type {any} */ (new FormData(chForm))).toString();
  try {
    const r = await (await fetch("/review/pool-count?" + q)).json();
    /** @type {HTMLElement} */ ($("#poolCount")).textContent = `${r.count.toLocaleString()} item${r.count === 1 ? "" : "s"} match`;
    /** @type {HTMLButtonElement} */ ($("#poolGo")).disabled = !r.count;
    for (const i of /** @type {NodeListOf<HTMLInputElement>} */ (chForm.querySelectorAll("[data-ticks] input"))) {
      const opt = /** @type {HTMLElement} */ (i.closest(".opt")), n = r.counts[i.name]?.[i.value] || 0;
      /** @type {HTMLElement} */ (opt.querySelector(".n")).textContent = n.toLocaleString();
      opt.classList.toggle("none", !n && !i.checked);
    }
  } catch { /* the counts are a nicety; Review these still works */ }
}
if (chooser && !chooser.hidden) refreshPool();
if (chForm) {
  // Leave empty boxes out of the URL.
  chForm.addEventListener("submit", () => chForm.querySelectorAll("input").forEach((i) => {
    if (!/** @type {HTMLInputElement} */ (i).value) /** @type {HTMLInputElement} */ (i).disabled = true;
  }));
  const every = /** @type {HTMLInputElement} */ ($("#chEverything"));
  const bins = /** @type {NodeListOf<HTMLInputElement>} */ (chForm.querySelectorAll('input[name="bin"]'));
  let timer = 0;
  chForm.addEventListener("change", (e) => {
    const t = /** @type {HTMLInputElement} */ (e.target);
    if (t === every && every.checked) bins.forEach((b) => { b.checked = false; });
    if (t.name === "bin") every.checked = ![...bins].some((b) => b.checked);
    if (t.name === "order") {
      chForm.querySelectorAll(".seg.pick label").forEach((l) => l.classList.toggle("on", l.contains(t)));
      const lean = $("#leanRow"); if (lean) lean.hidden = t.value !== "random";
    }
    if (t.name === "pick_age_bias") return;   // a setting (settings.js), not part of the pool
    clearTimeout(timer);
    timer = window.setTimeout(refreshPool, 200);
  });
}

const dataTag = $("#review-data");
const D = dataTag ? JSON.parse(dataTag.textContent || "{}") : null;

// ---- Rabbit hole: toggles without leaving the page -------------------------------------------
const rabbit = /** @type {HTMLFormElement | null} */ ($("#rabbitForm"));
rabbit?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const b = /** @type {HTMLButtonElement} */ (rabbit.querySelector("button"));
  b.disabled = true;
  try {
    const r = await post("/review/bin", rabbit);
    b.classList.toggle("on", r.in_bin);
    b.textContent = r.in_bin ? "In Rabbit hole · remove" : "Rabbit hole";
  } catch (err) { alert("Couldn't change the Rabbit hole: " + /** @type {Error} */ (err).message); }
  b.disabled = false;
});

// ---- Item tags: search-or-create box, saved at once ------------------------------------------
const tagsEl = $("item-tags");
if (tagsEl) {
  const linkId = tagsEl.dataset.link || "";
  const all = JSON.parse($("#item-tag-data")?.textContent || "[]");
  const list = /** @type {HTMLElement} */ ($(".tag-list", tagsEl)), box = /** @type {HTMLElement} */ ($(".tag-box", tagsEl));
  const input = /** @type {HTMLInputElement} */ ($("input", box)), opts = /** @type {HTMLElement} */ ($(".tag-opts", box));
  const onItem = () => new Set([...list.querySelectorAll(".itag")].map((t) => /** @type {HTMLElement} */ (t).dataset.id));
  // Hovering a tag shows its description, as reject tags do (the descriptions come with #item-tag-data).
  const desc = (/** @type {number} */ id) => (all.find((/** @type {any} */ a) => a.id === id) || {}).d || "";
  /** @param {{id: number, name: string}[]} tags */
  const draw = (tags) => {
    list.innerHTML = tags.map((t) => `<span class="itag" data-id="${t.id}"${desc(t.id) ? ` title="${esc(desc(t.id))}"` : ""}>${esc(t.name)}<button type="button" aria-label="Take off ${esc(t.name)}">×</button></span>`).join("");
  };
  const send = async (/** @type {Record<string, any>} */ body) => {
    try {
      const r = await post("/items/tag", { link_id: linkId, ...body });
      draw(r.tags);
      for (const t of r.tags) if (!all.some((/** @type {any} */ a) => a.id === t.id)) all.push({ ...t, n: 1 });
    } catch (err) { opts.innerHTML = `<p class="bad-text small">${esc(/** @type {Error} */ (err).message)}</p>`; }
  };
  const options = () => {
    const q = input.value.trim().toLowerCase(), have = onItem();
    const hits = all.filter((/** @type {any} */ t) => !have.has(String(t.id)) && t.name.toLowerCase().includes(q)).slice(0, 6);
    const exact = all.some((/** @type {any} */ t) => t.name.toLowerCase() === q);
    opts.innerHTML = hits.map((/** @type {any} */ t) => `<button type="button" class="opt" data-id="${t.id}"${t.d ? ` title="${esc(t.d)}"` : ""}><span class="grow">${esc(t.name)}</span><span class="muted small">on ${t.n} item${t.n === 1 ? "" : "s"}</span></button>`).join("")
      + (q && !exact ? `<button type="button" class="opt new" data-name="${esc(input.value.trim())}">Create new tag "${esc(input.value.trim())}"</button>` : "");
  };
  $(".add-tag", tagsEl)?.addEventListener("click", () => { box.hidden = !box.hidden; if (!box.hidden) { input.value = ""; options(); input.focus(); } });
  input.addEventListener("input", options);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") box.hidden = true;
    if (e.key !== "Enter") return;
    e.preventDefault();
    /** @type {HTMLElement | null} */ (opts.querySelector(".opt"))?.click();
  });
  opts.addEventListener("click", async (e) => {
    const o = /** @type {HTMLElement | null} */ (/** @type {HTMLElement} */ (e.target).closest(".opt"));
    if (!o) return;
    await send(o.dataset.id ? { tag_id: o.dataset.id } : { name: o.dataset.name });
    input.value = ""; options(); input.focus();
  });
  list.addEventListener("click", (e) => {
    const b = /** @type {HTMLElement} */ (e.target).closest("button");
    const t = /** @type {HTMLElement | null} */ (b?.closest(".itag"));
    if (t) send({ tag_id: t.dataset.id, remove: 1 });
  });
}

// ---- The note on a single-song item: saved when you leave the box ----------------------------
const note = /** @type {HTMLInputElement | null} */ ($("#itemNote"));
note?.addEventListener("change", async () => {
  const said = /** @type {HTMLElement} */ ($("#noteSaved"));
  try { await post("/review/note", { link_id: note.dataset.link || "", note: note.value }); said.textContent = "Saved"; }
  catch { said.textContent = "Couldn't save the note"; }
  setTimeout(() => { said.textContent = ""; }, 1600);
});

if (D) {
  // ---- Panels that open in place of the "Not the right song?" row ----------------------------
  const notRight = $("#notRight");
  document.addEventListener("click", (e) => {
    const t = /** @type {HTMLElement} */ (e.target);
    const opener = /** @type {HTMLElement | null} */ (t.closest("[data-open]"));
    if (opener) {
      const panel = $("#" + opener.dataset.open);
      if (panel && notRight) { notRight.hidden = true; panel.hidden = false; /** @type {HTMLElement | null} */ (panel.querySelector("input[type=search], input[type=text]"))?.focus(); }
    }
    const closer = t.closest("[data-close]");
    if (closer) {
      const panel = /** @type {HTMLElement} */ (closer.closest(".inset-panel"));
      panel.hidden = true;
      panel.querySelectorAll("yt-player").forEach((p) => p.remove());   // stop anything playing in it
      if (notRight) notRight.hidden = false;
    }
    // "+ N more" playlists on a multi-song card.
    const more = /** @type {HTMLElement | null} */ (t.closest(".more-pl"));
    if (more) {
      const open = /** @type {HTMLElement} */ (more.closest(".pl-chips")).classList.toggle("all");
      more.textContent = (open ? more.dataset.less : more.dataset.more) || "";
    }
  });

  // ---- Single song: the Add button says how many playlists are ticked -----------------------
  const addForm = /** @type {HTMLFormElement | null} */ ($("#addForm"));
  const addBtn = /** @type {HTMLButtonElement | null} */ (addForm?.querySelector("[data-add-btn]") || null);
  const label = () => {
    if (!addForm || !addBtn) return;
    const n = addForm.querySelectorAll("input[name=playlist_ids]:checked").length;
    const confirm = addBtn.dataset.confirmLabel;
    addBtn.textContent = confirm ? (n ? `Confirm + add to ${n}` : confirm) : (n ? `Add to ${n} playlist${n === 1 ? "" : "s"}` : "Add to selected");
    const warn = /** @type {HTMLElement | null} */ (addForm.querySelector(".pick-warn"));
    if (warn && n) warn.hidden = true;
  };
  addForm?.addEventListener("change", label);
  label();

  // "Add" needs a tick (unless the song is already saved); Like and Confirm don't.
  document.querySelectorAll("form.add-form").forEach((f) => f.addEventListener("submit", (e) => {
    const form = /** @type {HTMLFormElement} */ (f);
    const act = /** @type {HTMLButtonElement | null} */ (/** @type {SubmitEvent} */ (e).submitter)?.value || "add";
    if (act === "add" && form.dataset.requirePick !== undefined && !form.querySelectorAll("input[name=playlist_ids]:checked").length) {
      e.preventDefault();
      const w = /** @type {HTMLElement | null} */ (form.querySelector(".pick-warn")); if (w) w.hidden = false;
      return;
    }
    overlay(form);
  }));

  // ---- "Adding 2 of 5": the POST waits for every add, so poll its progress meanwhile ----------
  /** @param {HTMLFormElement} form */
  function overlay(form) {
    const op = Math.random().toString(36).slice(2) + Date.now().toString(36);
    /** @type {HTMLInputElement} */ (form.querySelector("input[name=op_id]")).value = op;
    const ov = /** @type {HTMLElement} */ ($("#opOverlay")), fill = /** @type {HTMLElement} */ ($("#opFill"));
    /** @type {HTMLElement} */ ($("#opTitle")).textContent = "Saving…";
    fill.className = "fill busy"; fill.style.width = "";
    const show = setTimeout(() => { ov.hidden = false; }, 200);   // quick saves don't flash it
    const poll = setInterval(async () => {
      try {
        const p = await (await fetch("/review/op-progress?op=" + op)).json();
        if (!p.total) return;
        /** @type {HTMLElement} */ ($("#opTitle")).textContent = `Adding ${Math.min(p.done + 1, p.total)} of ${p.total}…`;
        /** @type {HTMLElement} */ ($("#opLabel")).textContent = p.label || "";
        fill.className = "fill"; fill.style.width = (100 * p.done / p.total) + "%";
      } catch { /* keep waiting */ }
    }, 350);
    // Back button brings this page back from the cache: don't leave it stuck.
    addEventListener("pageshow", (ev) => { if (ev.persisted) { clearTimeout(show); clearInterval(poll); ov.hidden = true; } }, { once: true });
  }

  // ---- "Wrong, but add it anyway": the playlists ticked above and Like go along with the rejection --
  const rejecting = /** @type {HTMLFormElement | null} */ ($("#rejectPanel")), anywayBox = $("#anywayBox");
  if (rejecting && anywayBox) {
    const ticked = () => /** @type {HTMLInputElement[]} */ ([...document.querySelectorAll('#addForm [name="playlist_ids"]:checked')]);
    const anyway = () => !!rejecting.querySelector('[data-means="want_anyway"]:checked');
    const liking = () => !!rejecting.querySelector('[name="like"]:checked');
    const update = () => {
      const n = ticked().length;
      const to = [n && (n === 1 ? "the playlist you ticked above" : `the ${n} playlists you ticked above`), liking() && "Liked Music"].filter(Boolean).join(" and ");
      anywayBox.hidden = !anyway();
      /** @type {HTMLElement} */ ($("#anywayMsg")).textContent = to ? `Adds it to ${to}, then rejects it.`
        : `Tick playlists above${rejecting.querySelector('[name="like"]') ? " or Like here" : ""} to save it too. Without that, it's only rejected.`;
    };
    rejecting.addEventListener("change", update);
    addForm?.addEventListener("change", update);
    rejecting.addEventListener("submit", () => {
      rejecting.querySelectorAll("input[data-go-along]").forEach((i) => i.remove());
      if (!anyway()) return;
      for (const p of ticked()) {
        const i = Object.assign(document.createElement("input"), { type: "hidden", name: "playlist_ids", value: p.value });
        i.dataset.goAlong = "1"; rejecting.append(i);
      }
      if (ticked().length || liking()) overlay(rejecting);
    });
  }

  // ---- Another version of the same song, from the results found for it ----------------------
  document.addEventListener("click", async (e) => {
    const b = /** @type {HTMLButtonElement | null} */ (/** @type {HTMLElement} */ (e.target).closest("[data-swap]"));
    const note = /** @type {HTMLElement | null} */ (b?.closest(".match-note"));
    if (!b || !note) return;
    b.disabled = true;
    try {
      const d = await post("/review/swap", { song_id: note.dataset.song || "", video_id: b.dataset.swap || "" });
      const old = $(`yt-player[data-main="${note.dataset.song}"]`), now = document.createElement("yt-player");
      now.setAttribute("video", d.video);
      now.dataset.main = note.dataset.song;
      old?.replaceWith(now);
      const name = b.closest(".other")?.querySelector("p")?.textContent?.trim();
      note.innerHTML = `<div class="saved-line"><i class="dot good"></i><span>You picked this version</span></div>`
        + `<p class="muted small">On YouTube Music: ${esc(name)}</p>`
        + (d.already_in.length ? `<p class="good-text small">Already in: ${esc(d.already_in.join(", "))}</p>` : "");
    } catch (err) {
      b.disabled = false;
      b.insertAdjacentHTML("afterend", ` <span class="bad-text small">${esc(/** @type {Error} */ (err).message)}</span>`);
    }
  });

  // ---- Search YouTube Music + YouTube -------------------------------------------------------
  /** @param {string} q */
  async function search(q) {
    if (!q.trim()) return { ytmusic: [], youtube: [] };
    try {
      const d = await (await fetch("/review/search?q=" + encodeURIComponent(q))).json();
      return { ytmusic: d.ytmusic || [], youtube: d.youtube || [] };
    } catch { return { ytmusic: [], youtube: [] }; }
  }
  /**
   * Results as cards, each with a player and its buttons.
   * @param {HTMLElement} res @param {any} data @param {[string, string][]} buttons [action, label]
   * @param {(m: any, action: string) => void} onPick
   */
  function drawResults(res, data, buttons, onPick) {
    const group = (/** @type {any[]} */ list, /** @type {string} */ title, /** @type {string} */ src) => !list.length ? "" :
      `<h3 class="over">${title}</h3>` + list.map((m, i) => {
        const inPl = (m.already_in || []).map((/** @type {any} */ p) => p.name).join(", ");
        return `<div class="result" data-src="${src}" data-i="${i}"><p><b>${esc(m.title)}</b> <span class="muted">${esc(m.artist || "")}</span>`
          + `${m.duration ? ` <span class="mono muted small">${esc(m.duration)}</span>` : ""}</p>`
          + (inPl ? `<p class="good-text small">already in: ${esc(inPl)}</p>` : "")
          + (m.videoId ? `<yt-player video="${esc(m.videoId)}"></yt-player>` : "")
          + `<div class="row">${buttons.map(([a, l]) => `<button type="button" class="sm" data-act="${a}">${l}</button>`).join("")}</div></div>`;
      }).join("");
    res.innerHTML = (group(data.ytmusic, "YouTube Music", "ytmusic") + group(data.youtube, "YouTube", "youtube"))
      || '<p class="muted small">No matches. Try other words.</p>';
    res.onclick = (e) => {
      const b = /** @type {HTMLElement | null} */ (/** @type {HTMLElement} */ (e.target).closest("[data-act]"));
      const card = /** @type {HTMLElement | null} */ (b?.closest(".result"));
      if (!b || !card) return;
      const m = data[card.dataset.src || "ytmusic"][Number(card.dataset.i)];
      m.source = card.dataset.src;
      onPick(m, b.dataset.act || "");
    };
  }
  /** Fill one of the hidden forms (replace / add another) and send it. @param {string} id @param {any} m */
  function sendSong(id, m) {
    const f = /** @type {HTMLFormElement} */ ($("#" + id));
    /** @type {HTMLInputElement} */ (f.elements.namedItem("video_id")).value = m.videoId || "";
    /** @type {HTMLInputElement} */ (f.elements.namedItem("title")).value = m.title || "";
    /** @type {HTMLInputElement} */ (f.elements.namedItem("artist")).value = m.artist || "";
    f.submit();
  }

  const sp = $("#searchPanel");
  if (sp) {
    const q = /** @type {HTMLInputElement} */ ($(".q", sp)), res = /** @type {HTMLElement} */ ($(".res", sp));
    const run = async () => {
      res.innerHTML = '<p class="muted small">Searching…</p>';
      drawResults(res, await search(q.value), [["replace", "Replace detection"], ["add", "Add as another song"]],
        (m, act) => sendSong(act === "replace" ? "mrForm" : "maForm", m));
    };
    $(".go", sp)?.addEventListener("click", run);
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); run(); } });
  }

  // The item's own YouTube video as a song (single: add too / use instead).
  $("#srcAddBoth")?.addEventListener("click", () => sendSong("maForm", D.source_video));
  $("#srcReplace")?.addEventListener("click", () => sendSong("mrForm", D.source_video));

  // ---- Multi-song: songs you search for and add -------------------------------------------------
  // The search runs in "A song is missing?"; picking a result adds a song card to the list, like the
  // detected songs (number, player, playlists, Like, Remove, note). Its fields are m_*_<i>; the
  // active indices travel in m_indices.
  const wrap = $("#manualSongs"), indices = /** @type {HTMLInputElement | null} */ ($("#m_indices"));
  const active = new Set();
  const sync = () => { if (indices) indices.value = [...active].join(","); };
  const renumber = () => { let n = 0; document.querySelectorAll("#resolveForm .song-card .num").forEach((el) => { el.textContent = String(++n); }); };
  let counter = 0;
  /** A song card for a picked result, placed after the other songs. @param {any} m */
  function addCard(m) {
    const i = counter++;
    const already = new Set((m.already_in || []).map((/** @type {any} */ p) => p.id));
    const chips = D.playlists.map((/** @type {any} */ p, /** @type {number} */ n) =>
      `<label class="pchip${n >= 3 ? " extra" : ""}"><input type="checkbox" name="m_add_${i}" value="${p.id}"${already.has(p.id) ? " checked" : ""}>${esc(p.name)}</label>`).join("");
    const extra = D.playlists.length - 3;
    const card = document.createElement("section");
    card.className = "panel song-card added-card";
    card.innerHTML = `<div class="song-line"><span class="num"></span><span class="song-title">${esc(m.title)}</span><span class="song-artist">${esc(m.artist || "")}</span>`
      + `<span class="mono muted sure">you searched</span><span class="grow"></span><span class="chip you-added">You added</span></div>`
      + `<div class="song-body">`
      + (m.videoId ? `<yt-player video="${esc(m.videoId)}"></yt-player>` : "")
      + `<input type="hidden" name="m_vid_${i}" value="${esc(m.videoId || "")}"><input type="hidden" name="m_title_${i}" value="${esc(m.title || "")}">`
      + `<input type="hidden" name="m_artist_${i}" value="${esc(m.artist || "")}">`
      + (already.size ? `<p class="good-text small">already in: ${esc((m.already_in || []).map((/** @type {any} */ p) => p.name).join(", "))} (stays there)</p>` : "")
      + `<div class="pl-chips"><span class="muted">Add to:</span>${chips}`
      + (extra > 0 ? `<button type="button" class="link more-pl" data-more="+ ${extra} more" data-less="… all ${D.playlists.length} · Show fewer">+ ${extra} more</button>` : "") + `</div>`
      + `<div class="row nowrap song-acts"><span class="slot-like"><label class="pchip like-chip"><input type="checkbox" name="m_like_${i}" value="1">Like</label></span>`
      + `<button type="button" class="sm ghost rm" title="Takes it out of the list">Remove (takes it out of the list)</button>`
      + `<input type="text" name="m_note_${i}" placeholder="Note for this song (optional)" class="grow"></div></div>`;
    const anchor = document.querySelector("#resolveForm .not-found") || document.querySelector("#resolveForm .missing");
    anchor?.before(card);
    active.add(i); sync(); renumber();
    $(".rm", card)?.addEventListener("click", () => { active.delete(i); sync(); card.remove(); renumber(); });
    if (m.videoId) {   // don't offer Like for something already liked
      fetch("/review/like-status?vids=" + encodeURIComponent(m.videoId)).then((r) => r.json()).then((d) => {
        const box = $(".slot-like", card);
        if (box && (d.ratings || {})[m.videoId] === "like") box.innerHTML = '<span class="liked-badge sm">Liked</span>';
      }).catch(() => {});
    }
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    return card;
  }
  /** A search box inside "A song is missing?"; picking a result turns into a card. @param {string} [prefill] */
  function makeSlot(prefill) {
    if (!wrap) return null;
    const slot = document.createElement("div");
    slot.className = "slot";
    slot.innerHTML = `<div class="row nowrap"><input type="search" class="q grow" placeholder="Song title and artist">`
      + `<button type="button" class="primary sm go">Search</button><button type="button" class="sm ghost rm">Cancel</button></div>`
      + `<div class="res"></div>`;
    wrap.appendChild(slot);
    const q = /** @type {HTMLInputElement} */ ($(".q", slot)), res = /** @type {HTMLElement} */ ($(".res", slot));
    const run = async () => {
      res.innerHTML = '<p class="muted small">Searching…</p>';
      drawResults(res, await search(q.value), [["pick", "Use this one"]], (/** @type {any} */ m) => { slot.remove(); addCard(m); });
    };
    $(".go", slot)?.addEventListener("click", run);
    $(".rm", slot)?.addEventListener("click", () => slot.remove());
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); run(); } });
    if (prefill) { q.value = prefill; run(); }
    q.focus();
    return slot;
  }
  $("#addManualSlot")?.addEventListener("click", () => makeSlot());
  document.querySelectorAll("[data-search-for]").forEach((b) => b.addEventListener("click", () => {
    makeSlot(/** @type {HTMLElement} */ (b).dataset.searchFor)?.scrollIntoView({ behavior: "smooth", block: "center" });
  }));
  $("#srcToSlot")?.addEventListener("click", () => {
    addCard(D.source_video);
    /** @type {HTMLElement} */ ($("#srcActions")).hidden = true;
  });

  // ---- Which songs are already liked? Asked after the page loads (a network call, B17) --------
  if (D.ytm_ok && document.querySelector("[data-like-song]")) {
    post("/review/like-check", { link_id: D.link_id }).then((d) => {
      for (const [sid, liked] of Object.entries(d.liked || {})) {
        if (!liked) continue;
        document.querySelectorAll(`[data-like-song="${sid}"]`).forEach((el) => {
          const badge = document.createElement("span");
          badge.className = "liked-badge" + (el.classList.contains("pchip") ? " sm" : "");
          badge.textContent = "Liked";
          const form = /** @type {HTMLFormElement | null} */ (el.closest("#addForm"));
          el.replaceWith(badge);
          if (form) {   // single song: liked counts as saved, so Add becomes Confirm
            delete form.dataset.requirePick;
            const b = /** @type {HTMLButtonElement | null} */ (form.querySelector("[data-add-btn]"));
            if (b) { b.dataset.confirmLabel = "Confirm"; label(); }
          }
        });
      }
    }).catch(() => {});
  }

  // ---- The song label: looked up when asked (it can take some seconds: Instagram is asked gently) --
  $(".item-col")?.addEventListener("click", async (ev) => {
    const b = /** @type {HTMLButtonElement | null} */ (/** @type {HTMLElement} */ (ev.target).closest("#labelLookup"));
    if (!b) return;
    const msg = /** @type {HTMLElement} */ ($("#labelMsg"));
    b.disabled = true;
    msg.textContent = "Looking it up…";
    try {
      const box = /** @type {HTMLElement} */ ($("#songLabel"));
      box.outerHTML = (await post("/review/label", { link_id: D.link_id })).html;
    } catch (e) {
      msg.textContent = /** @type {Error} */ (e).message;
      b.disabled = false;
    }
  });

  // ---- A new reject tag without leaving the item --------------------------------------------
  const tagBtn = $("#addTagBtn"), tagIn = /** @type {HTMLInputElement | null} */ ($("#newTagName"));
  const addRejectTag = async () => {
    const name = (tagIn?.value || "").trim(), msg = /** @type {HTMLElement} */ ($("#tagMsg"));
    if (!name) { tagIn?.focus(); return; }
    try {
      const d = await post("/tags/create-json", { name });
      let cb = /** @type {HTMLInputElement | null} */ ($(`input[name=tag_ids][value="${d.id}"]`));
      if (!cb) {
        const l = document.createElement("label");
        l.className = "rchip";
        l.innerHTML = `<input type="checkbox" name="tag_ids" value="${d.id}">${esc(d.name)}`;
        $("#tagList")?.appendChild(l);
        cb = /** @type {HTMLInputElement} */ (l.querySelector("input"));
      }
      cb.checked = true;
      if (tagIn) tagIn.value = "";
      msg.textContent = d.existed ? "That tag already existed: ticked it." : "";
    } catch (err) { msg.textContent = /** @type {Error} */ (err).message; }
  };
  tagBtn?.addEventListener("click", addRejectTag);
  tagIn?.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addRejectTag(); } });
}
