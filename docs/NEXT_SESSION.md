# NEXT_SESSION

_The live working state. READ THIS FIRST every session. Keep it short and current — update it whenever you finish or start something._
_Last updated: 2026-08-14._

---

## Where things stand right now

The app is **stable and in daily use**. Recent sessions added the docs system, the dashboard visualizations + Explore filters, the affinity-weighted picker, the ♥ Like button + single-song replace/add, and (this session) investigated a crash and added the **app action log** (`/logs`). Everything is verified and the server is running (windowless via the launcher).

No task is mid-flight. **One known intermittent risk:** a big source Update can trigger a heavy Instagram-resolution batch that has hard-crashed the process once (B19, native/OOM — no traceback). Data is safe (import + resolution complete; a restart recovers). If it recurs, read `data/app.log` / `/logs` — the last `resolving link N [...]` line names the culprit reel.

## Most recent completed work (for continuity)

- **Crash investigated + app logging added** (B19/D22): the server hard-crashed (no Python traceback → native fault/OOM) during the heavy IG work a big LINE-export Update kicks off. Exact crash point unclear (LINE `last_imported` was still 07-30, so it may have died before that Update's import even committed). Re-uploading on 08-14 worked fine; a restart recovered, no data lost. Added `data/app.log` (rotating, `app/logsetup.py`): HTTP request middleware, **per-link resolve logging** (crash fingerprint), worker passes, import results, unhandled-error tracebacks; the worker's previously-swallowed loop exception now logs. `/logs` viewer page + nav link. Silenced yt-dlp progress spam (`noprogress`) so `server.log` is readable. Data scale now ~3,931 links / ~5,606 mentions / fetch_status: 2,832 fetched · 682 needs_manual · 412 failed.
- **♥ Like button + single-song replace/add** (D21): Like rates the song via Data API `videos.rate` (→ YT Music "Liked Music"); recorded as an add to a local `is_selected=False` "Liked Music" stand-in playlist (so it's decided + in history). `verify_added_songs` now skips non-selected playlists (so LM rows aren't reverted as phantoms). Single-song manual search now offers **Replace detection** OR **Add as another (keep both)** (`manual_add`, item→multi-song). Add-form guard checks `event.submitter` so it blocks only Add, not Like. Verified without performing a real like (stubbed DB test + synthetic submit events).
- **Dashboard chart refinements**: pool bar **height = pick chance** (was send count), grouped into send-count tiers with divider lines + `N×` labels, sorted by chance within a tier. Donut "Others" fold is now configurable (`others_mode` threshold|coverage + `others_threshold`/`others_coverage`/`others_buffer` settings; coverage adds whole tie-groups until ~X of the chart, with overshoot buffer + always-show-≥1 guard). Explore send filter is now a `min_sends`–`max_sends` range.
  - **Landmine fixed:** `barCanvas` scaled heights with `Math.max(...values, 1)`; fine for send counts (ints ≥1) but for probabilities (all <1) it pinned max to 1 → every bar rode the floor. Now `Math.max(...values) || 1`. Verify canvas bar heights by scanning pixels FROM THE BOTTOM UP — scanning from the top hits the `N×` tier label and gives a false "full height" reading (that mistake shipped a wrong verification once). Top bar now ~0.95 of plot height, lows scale proportionally.
  - **Height-scale toggle** on the pool chart (`.scalebtn`, `poolOpts.scaleMode` global|tier, `renderPool()`, localStorage `poolScale`): global = one max; tier = each send-count tier scaled to its own max (every tier's top bar fills the height). Verified: global tier-tops `[0.95,0.14,0,0.01]` → per-tier `[0.96,0.96,0.96,0.96]`.
- **Picker weighting redesign** (D20): within each send-count tier, items are now weighted by song affinity — `weight = (1 + (dup-1)*pick_dup_bonus) * (pick_already_in_factor if already_in else 1)`. `dup` = #undecided pool items resolving to the same song (videoId); already-in songs are damped (not hidden). `picker.pool_pick_info` is the ONE source of truth (picker draws from it, dashboard displays it). Removed dead `picker_top_chance`. New settings `pick_dup_bonus`(1.0)/`pick_already_in_factor`(0.5). Verified: probs sum to 1, 2× boost / 0.5× penalty exact, neutralized→old behavior, tier curve exact. Dashboard tooltip shows ↑/↓ reasons.
- **Inline tag creation in review** + **"Add to selected" needs ≥1 playlist** guard (client + server `?err=nopick`). New `POST /tags/create-json`.
- **Dashboard Explore/filter panel**: `analytics.explore_items` + a GET filter bar on `/` (params: `q`, `kind`, `resolution_method`, `source_id`, `status`, `min_sends`). Full-text `q` spans song fields + link text_key/canonical_url/metadata_json/user_note (so it hits the original video title/caption/uploader too). Results table (top 300 by sends, exact count, Review→ link when in pool). Overview charts stay global. **Jinja gotcha hit & fixed:** a dict key named `items` collides with `dict.items()` in `data.explore.items` — renamed to `rows`. Verified: kind/source/resolution/min_sends/text all filter correctly + combine.
- **Auto-dedup twins on add** (B18): adding a song now immediately flags its still-pending duplicates (same videoId; +norm_key in `videoid_name` mode) as `already_present`, so copies of a song you just added stop showing in review without a manual cache refresh. `review._flag_added_twins`, called from `add_song_to_playlists`. The add-time cache write itself was already correct (verified 317/317). Cross-videoId dups still need `videoid_name` mode. Backlog has ~339 same-videoId twin groups.
- **Dashboard interactivity + history grouping**: (1) clicking a review-pool bar, a probability-donut slice, or a legend name on the Dashboard jumps to `/review?link_id=<id>` (that exact item — the route already supported `link_id`); analytics now carries `id` on pool items and individual donut slices ("Others" has none). (2) Fixed the donut legend overflowing its card — the flexbox ellipsis gotcha: needed `min-width:0` down the whole flex chain (`#probDonut`/`.legend`/`.lgrow`/`.lgl`) plus `.legend` min-width to wrap below the donut, and `.card{overflow:hidden}` as backstop. (3) History page now groups a single review action that added one song to several playlists into ONE row (adjacent `AddHistory` rows with same song+action+mode within 120s → playlist pills + "· N playlists"). **Paginates by group** (group whole history, then slice) so an action is never split across pages — verified 318 rows → 173 groups → pages of 100+73.
- **`/llm` + `/setup` slow-load fix** (B17): both pages ran a blocking dead-Ollama liveness probe (~4.5s) on every render. Now `local_ollama.available_cached()` serves the status stale-while-revalidate (warmed at startup); `connection_health` also warmed at startup. Repeat loads ~35–96 ms. Probe uses `127.0.0.1` + short timeout. Landmine: never put a network probe on a render path (Windows loopback doesn't fast-refuse).
- **Dashboard visualizations** (D19): new `app/analytics.py::dashboard_data(s)` (read-only aggregates) feeds a rewritten `dashboard.html`. Dependency-free vanilla-JS charts (canvas bars + SVG donut + CSS bars, shared hover tooltip): the review-pool send-count distribution (side-scroll, hover→song/sends/pick-chance, colour=kind), a next-pick probability donut (<1%→"Others"), a send-count histogram with per-tier chance, and breakdowns by kind / link status / song status / resolution method / playlist decision / source / playlist. **The pick-chance math mirrors the picker exactly** (tier weight `(1-picker_stepdown)^i`, normalized, split within tier; `picker_top_chance` cancels, snooze excluded). Verified: chances sum to 1.0; rendered + hover confirmed in-browser. Added `.claude/launch.json` (preview config, `webapp` on 8077).
- **Phantom-add fix + repair** (B11/D10): adds only record on real YT success; review disables adds when disconnected; `verify_added_songs` + Setup "🔍 Re-check my added songs" button. Ran it once → 10 phantom adds reverted.
- **Transient-network self-heal** (B12/D11): Data API `_do` retry; `connection_health` classifies auth vs network; no more daily false "reconnect".
- **Duplicate-detection fix** (B10/D9): pass lock + idempotency guard; cleaned 160 duplicates.
- **Source management** (D17/D8): sources in `data/sources/`, Setup update/add, insertion-safe content hashing.
- **Docs system** (D18): this `docs/` folder + `CLAUDE.md`.

## The one big open thread (deferred by the user)

**Multi-song detection accuracy.** The pipeline + debug screen work and are trustworthy; extraction quality on hard cases (grids, fast cuts, garbled OCR) needs tuning. The Claude-API final-combine is wired; local 3B is the fallback and hits a ceiling. **The user drives this: they run it, inspect the debug screen, and tell you what to adjust.** Do NOT go tune it unprompted. Benchmarks: reel `DYV32HliacW` (5-song timeline) and `DSKkQ4-Acvm` (grid). Needs `anthropic_key.txt` for the API path.

## Priorities / candidate next steps (when the user asks)

1. Multi-song accuracy tuning (user-driven).
2. Auto-add high-confidence mode + revert UI (schema ready).
3. Rabbit-hole exploration mode.
4. Suggestion-learning refinement.
5. Maybe: publish the Google OAuth app to kill the ~7-day token expiry.

## Things to be careful about (live landmines)

- **Never fake a side-effect as done** before the external system confirms (adds → real YT success only). See D10.
- **Never run two resolution passes at once** and never create songs for a link that already has some. See D9.
- **`connection_health()` is truth**, not `is_configured()`/`is_ready()` (those only check a file exists).
- **`autoflush=False`** — flush before queries that must see pending rows; don't trust stale ORM relationships. See B14.
- **Commit per item** in any loop doing slow IO under the DB write lock.
- **Server runs from `.venv`** (system Python lacks fastapi). Restart it after Python changes when testing via uvicorn. To test the launcher, use `Start-Process` on the .bat, NOT `cmd /c "spaced name"`.
- The Data API token expires ~weekly — if playlist ops fail with `invalid_grant`, reconnect in Setup (in-app).
- **Don't generalize the single vs multi review UI.** See D16.

## Handy commands

- Start/open: double-click `Start Music Backlog Adder.bat`. Stop: Setup → 🛑 Stop the app.
- DB browser: `Open DB Studio.bat` (or `npx drizzle-kit studio`).
- Restart for testing (PowerShell): stop pythonw/python, then `Start-Process "<root>\.venv\Scripts\pythonw.exe" -ArgumentList 'run_server.py' -WorkingDirectory "<root>\"`. First request after start can be a slow cold hit — allow ~10-15s.
- Server logs: `data/server.log`.
