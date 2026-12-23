# The system guide: design notes and how to keep it alive

_Last updated: 2026-12-24 (five pages for the planned song finder)._

This file explains how the guide in this folder was designed, and how to keep it accurate as the app grows. The guide itself is `index.html` (open it in a browser, or go to `/guide` in the running app).

---

## 1. Plan from a clean slate (written BEFORE reading the example projects)

The owner's request (2026-11-21): "the most intensive, super detailed, whole system guide, with visuals and everything", covering every part of the system, including the detector model. They have driven the project by asking for features at the surface level, and don't yet know how anything underneath works: the stack, how the code is laid out, how it runs, or the model. It must keep up as the project changes, with before/after history (e.g. the detector experiments).

### Who it's for
- Someone who can program a bit, but doesn't know web backends, databases, background threads or neural networks.
- They learn best from pictures, worked examples and things they can poke at; long static walls of text don't stick.

### What it must achieve, in order
1. **A mental model first.** One picture of the whole app, and "the journey of one link" from a LINE message to a song in a playlist. Everything else hangs off that.
2. **The stack from zero.** Each tool (Python, FastAPI, Jinja, SQLite, SQLAlchemy, threads, yt-dlp, Shazam, the YouTube APIs, PyTorch, ONNX): what it is, an everyday analogy, what this app uses it for, and where.
3. **Every subsystem in depth.** Ingest, resolution, YouTube Music, review and the picker, the multi-song pipeline, the detector, background work, the web layer, the database, running and operating it.
4. **The model, properly.** Built from real data from this app: a real spectrogram, real boundary curves, real gaps, real numbers. Interactive where that teaches better than prose (step through the layers, move a threshold and see what changes).
5. **Why it's like this.** Decisions and bugs told as short stories, linked from the parts they shaped.
6. **Where to change things.** A cookbook: "I want X → edit these files → then do this".

### Options weighed for the format
| Option | For | Against |
|---|---|---|
| More Markdown in `docs/` | Already the project's memory; easy for Claude to edit | Static, which is exactly what the owner says doesn't stick; diagrams limited to Mermaid |
| A published claude.ai Artifact | Nice to share | Lives outside the repo, so it drifts from the code; every change needs a republish |
| **Static HTML site in `docs/guide/`** | Interactive, real visuals, no build step (matches the project's "vanilla JS, no build" rule), opens from disk, versioned with the code | More effort to write; must be kept current by hand |
| Pages served by the app | Could show live data | Guide is unusable when the app is broken, which is when you need it most |

**Chosen: a static HTML site in `docs/guide/`, also served at `/guide` by the app.** Works from `file://` (so no `fetch()`: data ships as small `.js` files), plain CSS and JS, no libraries needed to read it.

### Staying alive as the project grows (the part most guides get wrong)
- **Generate what can be generated.** A script (`scripts/build_guide_data.py`) reads the real code and data: routes from the FastAPI app, tables and columns from the SQLAlchemy models, settings from `config.DEFAULT_SETTINGS`, the file map with each module's own docstring, model metrics from `metrics.json`, example detector curves from a real video. Rerun it and those parts are current again.
- **Hand-written pages carry a "verified against code" date**, so staleness is visible.
- **A "what's changed" timeline page**, including the detector's experiment history (before/after for each change, e.g. D31's verdict experiment and step 2 when it happens).
- **CLAUDE.md's documentation protocol gains a guide step**, so future sessions update it as part of finishing work.

### Layout of each page (progressive disclosure)
1. A one-paragraph "in short".
2. A diagram.
3. The explanation, with analogies.
4. "In the code": exact files and functions.
5. Collapsible "go deeper" sections for detail that would otherwise bury the main thread.
6. Links to the decisions/bugs that shaped it.

### Planned pages
0. Start here (how to read this; the 60-second version)
1. The big picture + the journey of one link (interactive stepper)
2. The tech stack from zero
3. How the code is organised (clickable file map, generated)
4. How a click becomes a page (web layer: routes, templates, forms → 303)
5. The database (diagram of tables, every column, status lifecycles)
6. Getting items in (ingest)
7. Working out the song (resolution + the worker)
8. Talking to YouTube Music (auth modes, health, dedup, adding)
9. Review and the picker (odds, bins, skip, age slider)
10. Multi-song videos (pipeline, Shazam windows, trace, guard)
11. The detector, part 1: sound to picture to network
12. The detector, part 2: training, scoring, thresholds, gap model, experiment history
13. Background work (threads, screener, progress polling)
14. Running and operating it (launcher, venvs, logs, DB tools, training processes)
15. Why it's built this way (decisions + bugs, as a timeline)
16. Cookbook: where to change things
17. Glossary (also as hover definitions throughout)

---

## 2. What the example projects added (filled in after reading them)

Read on 2026-11-21, read-only: the FPGA Tetris project's `docs/learn/` (Markdown walkthroughs plus three big interactive HTML pages), Krungsri ReadyCall's `docs/diagrams/` and `docs/reading/` (69 Mermaid diagrams, about a quarter generated from the running code, plus HTML "reading" notes), and NextGen-AI-3's `dev-documents-claude/` (16 numbered Markdown docs for interns).

**Taken:**
- **"Your questions, and where each one is answered"** as the opening (Tetris `media_visual.html`). The owner's own questions from the chats are mapped to sections on the start page.
- **Each section heading carries the code names it's about** in small monospace (`app/review.py · build_card`), so explanation and code stay tied together (Tetris).
- **Step-through diagrams** with step / back / play / restart for anything that happens in order (Tetris state machines). Used for the journey of one link, a request, the worker loop, the multi-song pipeline and the detector.
- **Real numbers from the real system**, never made-up examples (Tetris "real numbers from the file"; Krungsri measurements). The detector pages draw a real video's spectrogram, boundary curve and gaps.
- **Clickable terms opening a reference panel** (Tetris code reader). Here: every glossary term on every page is underlined; clicking opens its definition beside the text, with links to where it matters.
- **Generated diagrams with a banner saying so and naming their source** (Krungsri `%% GENERATED` / `%% HANDWRITTEN`). Routes, tables, settings, the file map and the model's numbers are generated; flows are hand-drawn and carry a "checked against code on <date>" stamp.
- **"Check it yourself"** at the end of pages: what to open in the app, or what to run, to see the thing being described (Krungsri).
- **"Short on time? Read these two."** (Krungsri reading order) and **numbered reading order with "key takeaways"** (NextGen).
- **Symptom → cause → fix troubleshooting** (NextGen `15-troubleshooting`), built here from `BUG_HISTORY.md`.
- Light/dark colour tokens and a sticky side index on wide screens (Tetris). Since 2026-12-13 the colours are the app's own theme (D47): pages load `/static/css/themes.css` + `/ui/theme.js`, `guide.css` derives its names from the app's; only the part colours `--c-*` are the guide's.

**Done differently, and why:**
- **Many small pages sharing one stylesheet and one script, not one 3,700-line HTML file** (Tetris). This guide has to be edited by future sessions every time the app changes; a page per topic keeps each edit small and safe.
- **No diagram toolchain.** Krungsri renders Mermaid to SVG with a CLI, a build step this project deliberately doesn't have. Here, hand-drawn diagrams are inline SVG, and generated ones are drawn in the browser from small data files that `scripts/build_guide_data.py` writes.
- **No web fonts or CDN libraries.** The guide must work offline, opened straight from disk, even when the app is broken. System fonts only; all JavaScript is local.
- **Not static text only** (NextGen). The owner said plainly that walls of text don't stick, so every page leads with a picture and a short "in short".
- **Kept separate from `docs/*.md`.** Those stay the terse working memory for Claude sessions; the guide is the explained, visual version for a person, and links back to the D#/B# entries rather than copying them.

---

## 3. How it's built

```
docs/guide/
  index.html … reference.html   26 pages, one per topic (order and titles: assets/pages.js)
  assets/guide.css              the guide's stylesheet (after the app's themes.css): its names made from the app's colours, part colours, layout, components
  assets/guide.js               sidebar, search, theme, glossary panel + auto-underlining, step-through diagrams
  assets/widgets.js             shared interactive widgets: spectrogram viewer, threshold demo, picker simulator, tables
  assets/pages.js               THE list of pages (sidebar, prev/next, start-page map all read it)
  assets/glossary.js            every term: definition, other spellings, where it matters
  assets/experiments-data.js    experiments page: the words (every network recipe, rounds, input groups, dictionary)
  assets/experiments-page.js    experiments page, part 1: score demos, network + final-formula drawings, penalty demo
  assets/experiments-page2.js   experiments page, part 2: teaching demos, fingerprint walk-through, full table, stories, searches
  data/*.js                     GENERATED by scripts/build_guide_data.py; never edit by hand
  DESIGN.md                     this file
```

- **Pages** are plain HTML: a `<main><div class="wrap">…</div></main>`, then the shared scripts, then the page's own small script. The sidebar, prev/next and footer are added by `guide.js`.
- **Generated data** ships as `.js` files that set `GUIDE.<name>`, so pages work from `file://` (no `fetch`). Data: routes, schema (+ row counts), counts, settings, files (docstrings + functions), history (D#/B#/commits), detector (meta, metrics, every training run on disk, held-out scores, three real example videos), pool (the review pool's numbers, no titles), search (an index of these pages).
- **Privacy:** generated data holds numbers and code facts only: no song titles, captions, URLs or names. The guide is committed to git, `data/*.js` included (it holds numbers only, so pages work from a fresh clone).
- **Step-through diagrams:** a `<figure class="stepfig">` with an SVG whose parts have `data-k="name"`, and `<ol class="steps"><li data-hl="name …">` inside `.stepper`. Optional `data-from="3"` / `data-only="2,4"` on SVG parts. The figure fires a `step` event for page scripts.
- **Glossary terms** are underlined automatically (first use per section). A term's `auto` list limits which spellings are auto-linked; everyday words (run, stack, label) are linked by hand with `<span class="t" data-t="key">`.
- **Faithfulness checks:** where a page copies an app formula into JavaScript (the picker's odds, peak picking, `normalize_item`, `sections_to_labels`), it either verifies against the app's own numbers on the page (the picker simulator reports its max difference, ~1e-8) or says it's a teaching copy.
- **Served** at `/guide/` by the app (a `StaticFiles` mount in `main.py`, `📖 Guide` in the menu), and also opens straight from disk.

## 4. How to keep this guide current

Part of finishing any change (also in `CLAUDE.md`'s documentation protocol):

1. **Regenerate the data:** `.venv/Scripts/python.exe scripts/build_guide_data.py` (2–5 s, read-only). That refreshes every generated list, number and the search index. New routes, tables, columns, settings, files, D#/B# entries, commits and training runs appear by themselves.
2. **If how something works changed**, edit the page that explains it, and bump its `Hand-drawn, checked against the code <date>` badge. If you can't update it now, note it in `docs/NEXT_SESSION.md`.
   The five `plan-*.html` pages (2026-12-24) describe the PLANNED song finder (`docs/PLAN_SINGLE_SONG_REWORK.md`), with their own `assets/plan.js` (flow diagrams, charts, simulator), `plan.css` and `plan-data.js` (test numbers only). When it's built: move what became true into `resolve.html` / `review.html`, then drop the "planned" banner or the page.
3. **If a new kind of thing appeared** (a new subsystem, a new model), add a page: copy a similar one, add it to `assets/pages.js`.
4. **New jargon** → `assets/glossary.js`.
5. **Detector experiments:** each `--out` run shows up in the training page's notebook table automatically; add a hand-written entry to the notebook timeline (before / after / what it showed) for anything worth remembering, newest first. The planned "step 2" entry should be updated when it happens.
6. **Check it:** open every page with the app running and look at the console, or run the link check below. Phone width (375 px) must not scroll sideways.

**Link check** (paste in the browser console on any guide page, served by the app): loads every page in a hidden frame and lists links to pages or sections that don't exist. Used on 2026-11-21: 0 broken.

```js
const pages = GUIDE.pages().map(p => p.file), info = {};
for (const p of pages) { const f = document.createElement("iframe"); f.style.cssText = "position:absolute;left:-9999px;width:1200px;height:800px";
  document.body.append(f); f.src = p; await new Promise(r => f.onload = r); await new Promise(r => setTimeout(r, 900));
  info[p] = { ids: [...f.contentDocument.querySelectorAll("[id]")].map(e => e.id), hrefs: [...f.contentDocument.querySelectorAll("a[href]")].map(a => a.getAttribute("href")) }; f.remove(); }
const bad = [], check = (from, href) => { if (/^(https?:|\/)/.test(href) || href === "#") return; let [file, id] = href.split("#"); file = file || from;
  if (!info[file]) bad.push([from, href]); else if (id && !info[file].ids.includes(decodeURIComponent(id))) bad.push([from, href]); };
Object.entries(info).forEach(([p, v]) => v.hrefs.forEach(h => check(p, h)));
Object.entries(GUIDE.glossary).forEach(([k, t]) => (t.see || []).forEach(s => check("glossary:" + k, s)));
bad;
```
