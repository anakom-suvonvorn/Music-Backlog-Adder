# CLAUDE.md — instructions for future Claude sessions

This file is the behavioral guide for working on **Music Backlog Adder** (a local, single-user
Python/FastAPI web app that ingests a personal music backlog, resolves each item to a song,
dedups against the user's YouTube Music playlists, and provides a review-and-add loop).

The `docs/` folder is the **project's permanent memory**. Treat it as authoritative — more so
than any chat history, which gets compacted and lost. Keep it accurate.

---

## Session startup (READ THIS ORDER, don't over-read)

Reading all docs every session wastes tokens. Use this tiered approach:

1. **Always read `docs/NEXT_SESSION.md`** first (it's short — the live working state, priorities, and landmines).
2. **Skim the doc index below** to know what's where.
3. **Read the specific doc(s) on-demand**, only when the task touches that area:
   - Touching data model / features / "what exists" → `docs/PROJECT_STATE.md`
   - Touching how something works / adding a feature / tracing a flow → `docs/ARCHITECTURE.md`
   - About to reverse or question a design choice → `docs/DECISIONS.md`
   - Hitting a bug or weird behavior → `docs/BUG_HISTORY.md` (search it FIRST — it may already be solved)
4. **Before making changes, briefly state your understanding** of the relevant part (one or two sentences), so the user can catch a wrong assumption early.
5. Do **not** assume chat history holds important facts that aren't in these docs. If you discover something important that isn't written down, write it down (see Documentation protocol).

Doc index:
| File | Contains |
|---|---|
| `docs/NEXT_SESSION.md` | Current working state, priorities, immediate next steps, live landmines. Read every session. |
| `docs/PROJECT_STATE.md` | Purpose, features (done/in-progress), components, file map, DB overview, services, limits, roadmap, data scale. |
| `docs/ARCHITECTURE.md` | How it all works: process model, request/data flow, worker/concurrency, auth, dedup, review loop, multi-song pipeline, lifecycles, ER. |
| `docs/DECISIONS.md` | Why it's built this way (D1…). Consult before reversing a decision. |
| `docs/BUG_HISTORY.md` | Solved bugs (B1…). Search before debugging. |
| `docs/DETECTOR_EXPLAINED.md` | Plain-language guide to the multi-song detector + gap model: features, network, training, thresholds, where to change things. |
| `docs/DETECTOR_ROADMAP.md` | The planned detector changes (owner's 2026-12-01 ideas + measured facts + phased plan). Read before any detector work. |
| `docs/DETECTOR_WORK_EXPLAINED.md` | Plain-language story of detector phases 0-2 (2026-12) for the owner: what was tried, what shipped, why. Explain from this. |
| `docs/design/` | The approved UI design: Figma file `mtZNsnFoRuCnoHMGYUnEz1` (page "Step 2: site look"), the per-page surveys made before the redesign, `logo.svg`, the draft `themes.css`. |
| `docs/MULTISONG_DETECTOR.md` | The detector's November design history (how it works now: `DETECTOR_EXPLAINED.md`). |
| `docs/guide/` | The owner's **visual, interactive system guide** (21 HTML pages, served at `/guide/`; `experiments.html` explains the 2026-12 detector experiments). Explains everything for a person, with generated data. How it's built and kept current: `docs/guide/DESIGN.md`. |

(There is also a separate personal auto-memory under `~/.claude/.../memory/` with high-level pointers; the repo `docs/` is the detailed source of truth.)

---

## Documentation protocol (update as you go)

Keep the docs current **as part of finishing work**, not as an afterthought:

- **Always update `docs/NEXT_SESSION.md`** at the end of a working session: what you did, what's unfinished, next steps, any new landmine. Keep it short — it's the fast-start file.
- **Fixed a non-trivial bug?** Add a `B#` entry to `docs/BUG_HISTORY.md` (symptoms → root cause → investigation → fix → verification → lesson).
- **Made a real engineering choice** (or reversed one)? Add a `D#` entry to `docs/DECISIONS.md`. Never silently reverse a decision — write a new entry explaining why.
- **Changed features / components / DB / roadmap?** Update the relevant section of `docs/PROJECT_STATE.md`.
- **Changed how a flow works?** Update `docs/ARCHITECTURE.md`.
- **Keep the system guide current** (`docs/guide/`, the owner's main way of understanding the app): rerun `.venv/Scripts/python.exe scripts/build_guide_data.py` after any change to routes, tables, settings, files, docs D#/B# or the detector; if how something works changed, update the page that explains it and its "checked against the code" date. New page → `docs/guide/assets/pages.js`; new jargon → `assets/glossary.js`; a detector experiment → the notebook in `training.html`. Details: `docs/guide/DESIGN.md` §4.
- Bump the "Last updated" date at the top of any file you edit.
- Prefer editing the right existing section over appending duplicates. Keep entries comprehensive but not repetitive across files (link/reference instead of copying).

Rule of thumb: if a future you with no memory would need it to avoid re-learning or re-debugging, it belongs in the docs.

---

## Hard invariants — do NOT break these (they were bought with real bugs)

1. **A side-effect is only "done" once the external system confirms it.** `add_song_to_playlists` records an add ONLY when the live YouTube add succeeds. (B11/D10)
2. **Resolution is serialized and idempotent.** Only one resolution pass at a time (`workers._pass_lock` / `run_exclusive`); never create songs for a link that already has some (`resolve_link` guard); the only way past it is `links.look_again` (looking again after a rejection, D61). (B10/D9)
3. **`connection_health()` is the source of truth for "is YT Music working"** — NOT `is_configured()`/`is_ready()` (they only check a file exists). Transient network errors self-heal and must NOT be treated as auth expiry. (B12/B13/D11)
4. **The session is `autoflush=False`.** Flush before any query whose correctness needs pending rows; compute "already in playlist" via query, not stale ORM relationships. (B14)
5. **Commit per item** in any loop doing slow IO (IG/Shazam/network) — never hold the SQLite write lock across a batch. (B1)
6. **A song's decision lives on `SongPlaylist.status`, not `Song.status`.** The picker's `_DECIDED` set is what removes an item from review. Don't invent new "hide" rules; respect `already_in_behavior`. (B15)
7. **Ingest idempotency keys are position- and path-independent** (source-id + content-based). Don't reintroduce path- or line-number-based hashing. (B9/D8)
8. **Don't generalize the single vs multi review UI.** Single-song (count==1) uses the original per-song UI; multi uses the combined form. (D16)
9. **The multi-song pipeline stays plain Python with a full trace** — its debug screen's trustworthiness depends on recording every step. (D7)

---

## Coding conventions & style

- **Match the surrounding code.** Terse, purposeful docstrings that explain *why* (often noting the bug/decision they encode). Comment density and naming follow existing modules.
- **Routes are thin; logic lives in services** (`app/review.py`, `app/ytmusic/*`, `app/resolve/*`, `app/ingest/*`, `app/multisong/*`). Don't put business logic in the route handlers (`app/web/routes/*.py`, one module per area; `app/main.py` only starts the app and plugs them in, D46).
- **Mutations = form POST → 303 redirect** (with `?msg=`/`?err=`). JSON endpoints for polling/live-search, plus the no-reload variant: the same route answers JSON when `shared._inline(request)` (header `X-Requested-With: fetch`, sent by `ui.js` `post()` / `<form data-inline>`), so a click doesn't lose what the user ticked (D44). No new SPA-style patterns.
- **No build step, no inline CSS/JS (D44).** Styles: `app/web/static/css/` (`themes.css` colours, `base.css`, `components.css`), colours only through the theme variables (never a hex code), sizes in rem. Scripts: vanilla JS files in `app/web/static/js/` (one per shared part) and `static/js/pages/<page>.js`, each starting `// @ts-check`; data handed over in `<script type="application/json">`. Shared markup: macros in `templates/_ui/`. Check pages at ~1366, ~683 and 2560 px wide.
- **Times:** stored in UTC, shown in this computer's zone: `{{ x|local }}` in templates, `app/web/times.local` in code, never a bare `strftime` (B47).
- **Settings are runtime** (`settings` table via `get_setting`/`set_setting`, seeded from `config.DEFAULT_SETTINGS`) — not hardcoded. New tunables go there + `app/settings_spec.py` `SPEC` (what the value may be) + a `data-setting` field on Settings (saves as it changes via `/settings/set`).
- **DB schema changes:** add the column to `app/db/models.py` AND an idempotent `ALTER TABLE`/`CREATE INDEX` to `_MIGRATIONS` in `app/db/session.py` (SQLite; migrations are "add column, ignore if exists"). Backfill in `init_db` if needed.
- **Background work** = a daemon thread + a module-level progress dict + a JSON poll endpoint + a progress bar (follow the `cache_progress` / multisong `_PROGRESS` pattern).
- Windows environment: PowerShell primary, Bash available; the app path has spaces — quote carefully.

---

## Workflow expectations

- **The user drives; act when you have enough info, ask only when genuinely blocked.** For the multi-song accuracy work specifically, do NOT tune unprompted — the user inspects the debug screen and directs.
- **Verify your changes for real:** run the code (scripts against the venv, `curl`/`Invoke-WebRequest` against the running server), and report actual results. Don't claim success from reading code alone. Use throwaway scripts in the scratchpad or `data/_*.txt` (then delete them).
- **When mutating the real DB** (migrations, cleanups, repairs): do a **dry run first** (count/sample what would change, no writes), show it, then run for real. Prefer keeping user-decided data (real adds, confirmations, rejections). Clean up test data you create.
- **Look at page changes in the preview copy** (`.claude/launch.json` "preview": `scripts/run_preview.py`, port 8079, its own DB copy, no worker), never by driving the owner's real app on 8077.
- **Restart the server after Python changes** when testing (no `--reload` in prod launch). The owner's app: ask them to press Settings → App → "Restart the app" (never "stop, then start"). By hand: stop via the Settings button or by killing pythonw; start via the launcher or `Start-Process pythonw run_server.py`.
- Confirm before hard-to-reverse or outward-facing actions.

## Debugging philosophy

- **Search `docs/BUG_HISTORY.md` first** — many classes of bug here (concurrency, autoflush, phantom side-effects, network-vs-auth) are already solved and documented.
- **Find the root cause, then fix defensively.** Most bugs here were concurrency/idempotency/side-effect-honesty issues; the fixes are guards + serialization + "only record real success" + "distinguish transient from fatal".
- Reproduce with a minimal script against the venv; dump non-ASCII to a UTF-8 file (the Windows console is cp1252 and will crash on Japanese/emoji).
- When in doubt about DB state, query it (or open Drizzle Studio) rather than guessing.

## Testing expectations

- No formal test suite. "Tested" means: ran the code path (script or HTTP) and observed the expected result, ideally including an edge case. Report the observation.
- For data-integrity changes, verify invariants explicitly (e.g. "0 duplicate groups remaining", "failed add wrote 0 rows", "re-import → 0 new").

## Things to never change casually

- The idempotency/serialization guards, the "only record real adds" rule, the WAL/commit-per-item pattern, the content-hash scheme, the auth health/self-heal logic, and the single/multi review split. Each encodes a fixed bug — changing it needs a new `DECISIONS.md` entry and re-verification.
- The DB schema without a migration + backfill.
- The launcher/stop mechanism quoting (it's fragile and finally works).
