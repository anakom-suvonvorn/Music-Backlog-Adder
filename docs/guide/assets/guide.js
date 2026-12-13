// The guide's shared script: sidebar, search, theme, glossary panel, step-through diagrams,
// and small helpers pages use. Plain JavaScript, no libraries, works from file:// too.
(function () {
  "use strict";
  const G = (window.GUIDE = window.GUIDE || {});

  // ------------------------------------------------------------------ helpers
  G.h = function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "html") el.innerHTML = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : String(kid));
    return el;
  };
  G.fmt = (n, d = 0) => (n == null || isNaN(n) ? "–" : Number(n).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d }));
  G.pct = (x, d = 0) => (x == null || isNaN(x) ? "–" : (x * 100).toFixed(d) + "%");
  G.esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  // Tiny Markdown for text copied from docs/*.md: `code`, **bold**, *italic*.
  G.md = (s) => G.esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/(^|\W)\*([^*\s][^*]*)\*/g, "$1<i>$2</i>");
  G.css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  G.store = {
    get(k) { try { return localStorage.getItem("mba-guide-" + k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem("mba-guide-" + k, v); } catch (e) { /* private window */ } },
  };
  G.pages = () => (G.groups || []).flatMap((g) => g.pages);
  G.pageTitle = (file) => (G.pages().find((p) => p.file === file) || {}).title || file;
  // Run after the page's own data scripts have loaded.
  G.ready = (fn) => (document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", fn) : fn());
  // Redraw canvases when the theme flips.
  G.onTheme = (fn) => { (G._themeFns = G._themeFns || []).push(fn); };

  // ------------------------------------------------------------------ theme
  // Served by the app, the app's /ui/theme.js has already set data-theme / data-mode (and
  // data-mode-pref) from Preferences, so the guide looks like the app. Opened from disk there is no
  // app: then the guide's own light / dark / auto button decides, remembered in this browser.
  const root = document.documentElement;
  const fromApp = root.hasAttribute("data-mode-pref");
  function applyTheme(t) {
    if (fromApp) return;
    const dark = t === "dark" || (t !== "light" && !!window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches);
    root.setAttribute("data-mode", dark ? "dark" : "light");
  }
  applyTheme(G.store.get("theme"));
  if (!fromApp && window.matchMedia) matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => applyTheme(G.store.get("theme")));
  // Canvases draw with the colours of the moment: redraw them when the mode or theme flips.
  new MutationObserver(() => (G._themeFns || []).forEach((f) => { try { f(); } catch (e) { console.error(e); } }))
    .observe(root, { attributes: true, attributeFilter: ["data-mode", "data-theme"] });

  // ------------------------------------------------------------------ sidebar + page frame
  const here = (location.pathname.split("/").pop() || "index.html").replace(/\?.*$/, "") || "index.html";

  function buildFrame() {
    const main = document.querySelector("main");
    if (!main || document.querySelector(".layout")) return;
    const info = G.pages().find((p) => p.file === here);
    if (info) document.documentElement.style.setProperty("--part", `var(--c-${info.part})`);

    const side = G.h("nav", { class: "side", "aria-label": "Guide contents" });
    side.append(G.h("a", { class: "brand", href: "index.html", html:
      `<svg class="logo" viewBox="0 0 100 100" aria-hidden="true"><path fill-rule="evenodd" fill="var(--logo-accent, #E4572E)" d="M28,60 A28,28 0 1,0 84,60 A28,28 0 1,0 28,60 Z M42,60 A14,14 0 1,0 70,60 A14,14 0 1,0 42,60 Z"/><path fill="var(--fg, #1A1A1A)" d="M54,52 H58 V58 H64 V62 H58 V68 H54 V62 H48 V58 H54 Z"/><g transform="translate(3,0)"><path d="M22,16 V66 L33,78" fill="none" stroke="var(--panel, #FFFFFF)" stroke-width="13" stroke-linejoin="round"/><path d="M22,16 V66 L33,78" fill="none" stroke="var(--fg, #1A1A1A)" stroke-width="8" stroke-linejoin="round"/><path d="M27.6,81.7 L37.1,72.9 L43.9,80.2 L34.3,89 Z" fill="var(--fg, #1A1A1A)" stroke="var(--panel, #FFFFFF)" stroke-width="3" stroke-linejoin="round"/><circle cx="22" cy="16" r="8" fill="var(--fg, #1A1A1A)"/></g></svg>` +
      `<span><b>Music Backlog Adder</b><small>The system guide</small></span>` }));

    // search
    const search = G.h("div", { class: "search", role: "search" });
    search.innerHTML = `<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M11 11l4 4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>` +
      `<input type="search" placeholder="Search the guide (press /)" aria-label="Search the guide"><div class="results" role="listbox"></div>`;
    side.append(search);
    wireSearch(search);

    let n = 0;
    for (const g of G.groups || []) {
      side.append(G.h("h4", {}, g.name));
      for (const p of g.pages) {
        const a = G.h("a", { class: "nav" + (p.file === here ? " here" : ""), href: p.file, title: p.blurb },
          G.h("span", { class: "num" }, String(n).padStart(2, "0")),
          G.h("span", { class: "dot", style: `background:var(--c-${p.part})` }),
          G.h("span", {}, p.title));
        n++;
        side.append(a);
        if (p.file === here) {
          const toc = G.h("div", { class: "toc" });
          main.querySelectorAll("h2[id]").forEach((h2) => {
            const label = [...h2.childNodes].filter((c) => !(c.classList && c.classList.contains("names"))).map((c) => c.textContent).join("").trim();
            toc.append(G.h("a", { href: "#" + h2.id, "data-id": h2.id }, label));
          });
          if (toc.children.length) side.append(toc);
        }
      }
    }
    const tools = G.h("div", { class: "tools" });
    if (fromApp) {
      tools.append(G.h("a", { class: "btn", href: "/preferences", title: "The guide uses the app's theme", style: "text-decoration:none;color:inherit" }, "◐ Theme: in Preferences"));
    } else {
      const themeBtn = G.h("button", { type: "button", title: "Light, dark, or follow the system" });
      const labels = { null: "◐ Theme: auto", light: "☀ Theme: light", dark: "☾ Theme: dark" };
      const setLabel = () => (themeBtn.textContent = labels[G.store.get("theme")] || labels.null);
      setLabel();
      themeBtn.addEventListener("click", () => {
        const cur = G.store.get("theme");
        const next = cur === null || cur === "auto" ? "light" : cur === "light" ? "dark" : "auto";
        G.store.set("theme", next);
        applyTheme(next);
        setLabel();
      });
      tools.append(themeBtn);
    }
    if (location.protocol.startsWith("http")) tools.append(G.h("a", { class: "btn", href: "/", style: "text-decoration:none;color:inherit" }, "← Back to the app"));
    side.append(tools);

    const layout = G.h("div", { class: "layout" });
    main.before(layout);
    const top = G.h("div", { class: "topbar" },
      G.h("button", { class: "btn", type: "button", "aria-label": "Open contents", onclick: () => document.body.classList.toggle("nav-open") }, "☰"),
      G.h("b", {}, info ? info.title : "System guide"));
    const col = G.h("div", {});
    col.append(top, main);
    layout.append(side, col);
    document.body.addEventListener("click", (e) => {
      if (document.body.classList.contains("nav-open") && !e.target.closest(".side") && !e.target.closest(".topbar")) document.body.classList.remove("nav-open");
    });

    // prev / next + footer
    const flat = G.pages();
    const i = flat.findIndex((p) => p.file === here);
    const wrap = main.querySelector(".wrap") || main;
    if (i >= 0) {
      const nav = G.h("nav", { class: "pagenav", "aria-label": "Previous and next page" });
      if (i > 0) nav.append(G.h("a", { href: flat[i - 1].file }, G.h("small", {}, "← Previous"), flat[i - 1].title));
      if (i < flat.length - 1) nav.append(G.h("a", { class: "next", href: flat[i + 1].file }, G.h("small", {}, "Next →"), flat[i + 1].title));
      wrap.append(nav);
    }
    const m = G.meta || {};
    wrap.append(G.h("p", { class: "foot" }, `Generated parts of this guide were built on ${m.generated_at || "?"} from commit ${m.commit || "?"} by scripts/build_guide_data.py. Hand-written parts say when they were last checked against the code.`));

    // Fill "generated on" badges.
    document.querySelectorAll("[data-gen-date]").forEach((el) => (el.textContent = m.generated_at || "?"));

    // scrollspy for the on-page contents
    const links = side.querySelectorAll(".toc a");
    if (links.length && "IntersectionObserver" in window) {
      const io = new IntersectionObserver((ents) => {
        ents.forEach((en) => {
          if (en.isIntersecting) links.forEach((a) => a.classList.toggle("on", a.dataset.id === en.target.id));
        });
      }, { rootMargin: "0px 0px -70% 0px" });
      main.querySelectorAll("h2[id]").forEach((h2) => io.observe(h2));
    }
  }

  // ------------------------------------------------------------------ search
  function wireSearch(box) {
    const input = box.querySelector("input");
    const out = box.querySelector(".results");
    let sel = -1;
    function run() {
      const q = input.value.trim().toLowerCase();
      out.innerHTML = "";
      sel = -1;
      if (q.length < 2) { box.classList.remove("open"); return; }
      const words = q.split(/\s+/).filter(Boolean);
      const hits = [];
      for (const [key, t] of Object.entries(G.glossary || {})) {
        const hay = (t.term + " " + (t.aka || []).join(" ")).toLowerCase();
        if (words.every((w) => hay.includes(w))) hits.push({ score: 50, kind: "term", key, title: t.term, sub: "Glossary: " + stripTags(t.def).slice(0, 90) });
      }
      for (const s of G.search || []) {
        const head = (s.heading || "").toLowerCase();
        const text = (s.text || "").toLowerCase();
        if (!words.every((w) => head.includes(w) || text.includes(w) || s.title.toLowerCase().includes(w))) continue;
        let score = 0;
        for (const w of words) score += (head.includes(w) ? 10 : 0) + (text.split(w).length - 1);
        const at = text.indexOf(words[0]);
        const snip = at >= 0 ? (s.text.slice(Math.max(0, at - 40), at + 90)) : s.text.slice(0, 120);
        hits.push({ score, kind: "page", href: s.page + (s.id ? "#" + s.id : ""), title: (s.heading || s.title), sub: G.pageTitle(s.page) + " · …" + snip + "…" });
      }
      hits.sort((a, b) => b.score - a.score);
      const re = new RegExp("(" + words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")", "gi");
      for (const hit of hits.slice(0, 14)) {
        const a = G.h("a", { href: hit.href || "#", html: G.esc(hit.title).replace(re, "<mark>$1</mark>") + `<small>${G.esc(hit.sub).replace(re, "<mark>$1</mark>")}</small>` });
        if (hit.kind === "term") a.addEventListener("click", (e) => { e.preventDefault(); openTerm(hit.key); box.classList.remove("open"); });
        out.append(a);
      }
      if (!hits.length) out.append(G.h("a", { href: "#" }, "Nothing found", G.h("small", {}, "Try fewer or different words.")));
      box.classList.add("open");
    }
    input.addEventListener("input", run);
    input.addEventListener("focus", run);
    input.addEventListener("keydown", (e) => {
      const items = [...out.querySelectorAll("a")];
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        sel = Math.max(0, Math.min(items.length - 1, sel + (e.key === "ArrowDown" ? 1 : -1)));
        items.forEach((a, j) => a.classList.toggle("sel", j === sel));
      } else if (e.key === "Enter" && items[Math.max(sel, 0)]) {
        items[Math.max(sel, 0)].click();
      } else if (e.key === "Escape") {
        box.classList.remove("open");
        input.blur();
      }
    });
    document.addEventListener("click", (e) => { if (!box.contains(e.target)) box.classList.remove("open"); });
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); input.focus(); }
    });
  }
  const stripTags = (s) => String(s || "").replace(/<[^>]+>/g, "");

  // ------------------------------------------------------------------ glossary
  let panel;
  function openTerm(key) {
    const t = (G.glossary || {})[key];
    if (!t) return;
    if (!panel) {
      panel = G.h("aside", { class: "ref", "aria-label": "Definition", tabindex: "-1" });
      document.body.append(panel);
      document.addEventListener("keydown", (e) => { if (e.key === "Escape") panel.classList.remove("open"); });
      document.addEventListener("click", (e) => {
        if (panel.classList.contains("open") && !panel.contains(e.target) && !e.target.closest(".t") && !e.target.closest(".search")) panel.classList.remove("open");
      });
    }
    panel.innerHTML = "";
    panel.append(G.h("button", { class: "btn x", type: "button", "aria-label": "Close", onclick: () => panel.classList.remove("open") }, "✕"));
    panel.append(G.h("h3", {}, t.term));
    if (t.aka && t.aka.length) panel.append(G.h("div", { class: "aka" }, "Also: " + t.aka.join(", ")));
    panel.append(G.h("div", { class: "def", html: t.def }));
    const seen = G.h("div", { class: "seen" });
    if (t.see && t.see.length) {
      seen.append(G.h("h4", {}, "Where it matters"));
      const ul = G.h("ul", {});
      t.see.forEach((s) => {
        const [file, id] = s.split("#");
        ul.append(G.h("li", {}, G.h("a", { href: s }, G.pageTitle(file) + (id ? " → " + id.replace(/-/g, " ") : ""))));
      });
      seen.append(ul);
    }
    // Every page that uses the word, from the search index.
    const names = [t.term, ...(t.aka || [])].map((x) => x.toLowerCase());
    const pages = [...new Set((G.search || []).filter((s) => names.some((nm) => (s.text || "").toLowerCase().includes(nm))).map((s) => s.page))];
    if (pages.length) {
      seen.append(G.h("h4", {}, "Mentioned on"));
      seen.append(G.h("p", {}, ...pages.flatMap((p, i) => [i ? " · " : "", G.h("a", { href: p }, G.pageTitle(p))])));
    }
    seen.append(G.h("p", { class: "small" }, G.h("a", { href: "glossary.html#" + key }, "All terms →")));
    panel.append(seen);
    panel.classList.add("open");
    panel.focus({ preventScroll: true });
  }
  G.openTerm = openTerm;

  // Underline the first use of each glossary term in every h2 section, so clicking any word you
  // don't know explains it. Explicit <span class="t" data-t="key"> works too.
  function linkTerms() {
    const gl = G.glossary || {};
    const pairs = [];
    // `auto` (if given) lists the only spellings to underline automatically; everyday words
    // like "run" or "stack" are linked by hand with <span class="t" data-t="…"> instead.
    for (const [key, t] of Object.entries(gl)) for (const a of (t.auto || [t.term, ...(t.aka || [])])) if (a && a.length > 2) pairs.push([a, key]);
    if (!pairs.length) return;
    pairs.sort((a, b) => b[0].length - a[0].length);
    const byLower = new Map(pairs.map(([a, k]) => [a.toLowerCase(), k]));
    const re = new RegExp("(?<![\\p{L}\\p{N}_./-])(" + pairs.map(([a]) => a.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")(?![\\p{L}\\p{N}_])", "giu");
    const root = document.querySelector("main .wrap") || document.querySelector("main");
    if (!root) return;
    const skip = "code,pre,a,button,h1,h2,h3,h4,svg,.t,.nolink,summary,th,label,.ctl,script,style,textarea,input,select,.chip,.names,.kicker,.badge-gen,.badge-hand,.pagenav,.foot";
    let used = new Set();
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    const jobs = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (node.nodeType === 1) { if (node.tagName === "H2") used = new Set(); continue; }
      if (!node.nodeValue.trim() || node.parentElement.closest(skip)) continue;
      re.lastIndex = 0;
      let m;
      const marks = [];
      while ((m = re.exec(node.nodeValue))) {
        const key = byLower.get(m[1].toLowerCase());
        if (key && !used.has(key)) { used.add(key); marks.push([m.index, m[1], key]); }
      }
      if (marks.length) jobs.push([node, marks]);
    }
    for (const [node, marks] of jobs) {
      const frag = document.createDocumentFragment();
      let at = 0;
      const text = node.nodeValue;
      for (const [i, word, key] of marks) {
        frag.append(text.slice(at, i), G.h("button", { class: "t", type: "button", "data-t": key, title: "What's this?" }, word));
        at = i + word.length;
      }
      frag.append(text.slice(at));
      node.replaceWith(frag);
    }
  }
  document.addEventListener("click", (e) => {
    const t = e.target.closest(".t");
    if (t && t.dataset.t) { e.preventDefault(); openTerm(t.dataset.t); }
  });

  // ------------------------------------------------------------------ step-through diagrams
  // <figure class="diagram stepfig"> … elements with data-k="name" (and optional data-from="3" to
  // appear from step 3) … <div class="stepper"><ol class="steps"><li data-hl="a b">…</li></ol></div>
  function wireSteppers() {
    document.querySelectorAll(".stepper").forEach((st) => {
      const fig = st.closest("figure") || st.parentElement;
      const steps = [...st.querySelectorAll("ol.steps > li")];
      if (!steps.length) return;
      let i = 0, timer = null;
      const say = G.h("div", { class: "say", "aria-live": "polite" });
      const count = G.h("span", { class: "count" });
      const dots = G.h("div", { class: "dots" });
      const play = G.h("button", { class: "btn", type: "button" }, "▶ Play");
      const back = G.h("button", { class: "btn", type: "button" }, "◀ Back");
      const next = G.h("button", { class: "btn primary", type: "button" }, "Next step ▶");
      const restart = G.h("button", { class: "btn", type: "button" }, "↺ Restart");
      steps.forEach((_, j) => dots.append(G.h("button", { type: "button", "aria-label": "Step " + (j + 1), onclick: () => { stop(); go(j); } })));
      st.prepend(G.h("div", { class: "ctl" }, back, next, play, restart, count), dots, say);
      function go(j) {
        i = Math.max(0, Math.min(steps.length - 1, j));
        const li = steps[i];
        const hl = new Set((li.dataset.hl || "").split(/\s+/).filter(Boolean));
        fig.querySelectorAll("[data-k]").forEach((el) => {
          const ks = el.dataset.k.split(/\s+/);
          el.classList.toggle("dim", hl.size > 0 && !ks.some((k) => hl.has(k)));
          el.classList.toggle("hl", ks.some((k) => hl.has(k)));
        });
        fig.querySelectorAll("[data-from]").forEach((el) => el.classList.toggle("hide", i + 1 < +el.dataset.from));
        fig.querySelectorAll("[data-only]").forEach((el) => el.classList.toggle("hide", !el.dataset.only.split(",").map(Number).includes(i + 1)));
        say.innerHTML = li.innerHTML;
        count.textContent = `step ${i + 1} of ${steps.length}`;
        [...dots.children].forEach((d, k) => d.classList.toggle("on", k <= i));
        back.disabled = i === 0;
        next.disabled = i === steps.length - 1;
        fig.dispatchEvent(new CustomEvent("step", { detail: { i, li } }));
      }
      function stop() { clearInterval(timer); timer = null; play.textContent = "▶ Play"; }
      back.onclick = () => { stop(); go(i - 1); };
      next.onclick = () => { stop(); go(i + 1); };
      restart.onclick = () => { stop(); go(0); };
      play.onclick = () => {
        if (timer) return stop();
        if (i === steps.length - 1) go(0);
        play.textContent = "❚❚ Pause";
        timer = setInterval(() => { if (i >= steps.length - 1) stop(); else go(i + 1); }, 3600);
      };
      fig.tabIndex = fig.tabIndex >= 0 ? fig.tabIndex : 0;
      fig.addEventListener("keydown", (e) => {
        if (e.target.closest("input,select,textarea")) return;
        if (e.key === "ArrowRight") { stop(); go(i + 1); }
        if (e.key === "ArrowLeft") { stop(); go(i - 1); }
      });
      go(0);
    });
  }

  // Draw an arrowhead marker once per SVG that asks for it (<svg data-arrows>).
  function arrows() {
    document.querySelectorAll("svg[data-arrows]").forEach((svg) => {
      if (svg.querySelector("marker")) return;
      const ns = "http://www.w3.org/2000/svg";
      const defs = document.createElementNS(ns, "defs");
      defs.innerHTML = `<marker id="${svg.id || "s"}-ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" class="arrowhead"/></marker>`;
      svg.prepend(defs);
      svg.querySelectorAll(".wire:not([marker-end]):not(.noarrow)").forEach((w) => w.setAttribute("marker-end", `url(#${svg.id || "s"}-ah)`));
    });
  }

  G.ready(() => {
    buildFrame();
    arrows();
    linkTerms();     // before the steppers copy their step text, so terms work in there too
    wireSteppers();
    if (location.hash) {
      const el = document.getElementById(decodeURIComponent(location.hash.slice(1)));
      if (el) setTimeout(() => el.scrollIntoView(), 30);
    }
  });
})();
