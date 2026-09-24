# DECISIONS

_Significant engineering decisions and their rationale. Append new ones at the bottom; never silently reverse one without a new entry explaining why._
_Last updated: 2026-07-17._

Format per entry: **Problem → Decision → Reasoning → Alternatives → Tradeoffs → Future.**

---

## D1. Plain server-rendered Python, no build step, no JS framework
- **Problem:** Personal single-user tool; needed fast iteration, full traceability, no toolchain overhead.
- **Decision:** FastAPI + Jinja2 templates + vanilla JS. Mutations are plain HTML form POSTs that 303-redirect back. JSON endpoints only for polling (progress) and live search.
- **Reasoning:** Zero build step; every action is a normal request you can read in `main.py`; no hydration/state-sync bugs.
- **Alternatives:** React/htmx/SPA — rejected as overkill and opaque.
- **Tradeoffs:** More full-page reloads; dynamic bits (progress bars, live search, multi-song manual add) need hand-written vanilla JS.
- **Future:** Fine as-is. Keep JS minimal and inline in the relevant template.

## D2. SQLite (single file) + SQLAlchemy 2.0, WAL mode
- **Problem:** Need durable local storage for thousands of items with a background writer + web reads.
- **Decision:** One SQLite file (`data/backlog.db`), WAL journal, `busy_timeout=30000`, `synchronous=NORMAL`, `sessionmaker(autoflush=False, expire_on_commit=False)`.
- **Reasoning:** Zero-ops, portable, inspectable (Drizzle Studio). WAL allows concurrent readers with one writer.
- **Alternatives:** Postgres — rejected (ops overhead for a local single-user app).
- **Tradeoffs:** Single writer → must commit frequently and serialize heavy writers (see D9). `autoflush=False` means you must `flush()` before queries that need to see pending rows.
- **Future:** Adequate at this scale (thousands of rows).

## D3. Pluggable YouTube Music backends; `hybrid` as the durable default
- **Problem:** Unofficial cookie auth dies in minutes–hours (Google rotates SIDTS cookies); the app needs durable playlist read/add.
- **Decision:** A `Backend` protocol with `cookie_manual`, `cookie_auto`, `oauth`, `hybrid`. Default `hybrid` = unauthenticated search + official Data API v3 for playlists.
- **Reasoning:** Auth is a swappable setting; the rest of the app is auth-agnostic. Data API's refresh token is durable.
- **Alternatives:** Cookie-only (too fragile); Data API for everything (search costs 100 quota units).
- **Tradeoffs:** Data API token still needs ~weekly re-auth (testing status); quota limits adds (~200/day, fine).
- **Future:** Publishing the OAuth app would remove the 7-day expiry.

## D4. Matching uses UNAUTHENTICATED `ytmusicapi` search for ALL backends
- **Problem:** Resolve a messy note/reel to the correct YT Music *song* (proper audio version), cheaply.
- **Decision:** All backends match via `ytmusic_search.search` (unauthenticated, `filter='songs'`). Backends differ only in playlist read/add.
- **Reasoning:** Free, no cookies, no quota, returns the real YT Music song (not yt-dlp's generic video or the Data API's 100u video search).
- **Tradeoffs:** Search quality is ytmusicapi's; occasional wrong match handled by manual re-search in review.
- **Future:** The manual live-search also offers regular-YouTube results for songs with no YT Music version.

## D5. Tiered resolution ladder (0 pure / 1 local+fingerprint / 2 API)
- **Problem:** Cheapest-first resolution with deliberate escalation.
- **Decision:** `TIER_PURE/LOCAL/API`; a link records `max_effort_tried`; re-running the manual bin attempts higher tiers; `resolution_exhausted` once the top tier failed.
- **Reasoning:** Keep API/LLM cost near zero; escalate only when pure code fails.
- **Future:** Tier 2's web-search/agent rungs are mostly unbuilt (the multi-song pipeline is the tool-using piece that exists).

## D6. LLM resolution PAUSED (`llm_mode=pure_only`); multi-song pipeline instead
- **Problem:** Single-shot text-only LLM produced garbage for IG reels — the song is in the AUDIO, not the (empty) caption; small models hallucinate.
- **Decision:** Default `pure_only`. For "video with multiple songs", build a deliberate **tool-using pipeline** (comments/OCR/Shazam → one LLM combine) rather than a text prompt.
- **Reasoning:** Give the model real evidence (on-screen text, audio fingerprints) instead of nothing.
- **Alternatives:** Bigger model on text alone — still no signal for reels.
- **Tradeoffs:** The pipeline is heavier (download+OCR+Shazam) but only runs when the user asks.
- **Future:** A general tool-using resolution agent for the hard tail.

## D7. Multi-song pipeline in PLAIN PYTHON, not LangGraph
- **Problem:** Need a traceable, debuggable multi-step tool chain with a trustworthy debug screen.
- **Decision:** Hand-rolled sequential pipeline that records every step into `MultiSongRun.trace_json`.
- **Reasoning:** Full control over what's recorded is what makes the debug screen trustworthy; a fixed ladder doesn't need agent dynamism yet.
- **Future:** Could wrap in LangGraph later if the model needs to choose the path dynamically.

## D8. `content_hash` keyed by SOURCE ID, and note items keyed by CONTENT
- **Problem:** (a) Moving source files into `data/sources/` changed the path → path-based hashes changed → re-import would duplicate everything. (b) iphone/obsidian keyed items by LINE NUMBER → inserting new items mid-file shifted every line's identity → duplicates on re-import.
- **Decision:** `content_hash = sha256(source_id | occurrence_key | raw_text)`; `occurrence_key` for notes = `text#dupindex` (content-based). One-time migrations remapped existing hashes (`scripts/migrate_sources_dir.py`, `scripts/migrate_note_keys.py`).
- **Reasoning:** Files can move/rename/replace-with-a-superset and new items can be inserted ANYWHERE, and re-import stays idempotent. LINE already keyed by `timestamp#dupidx`.
- **Tradeoffs:** Duplicate-line counting is order-independent and always correct; the only obscure edge is identical lines with DIFFERENT side-notes inserted between them (a side-note might be missed) — negligible.
- **Future:** Re-import is add-only (deletions in a source don't propagate) — accepted.

## D9. Resolution must be serialized (pass lock) + idempotent (guard)
- **Problem:** Concurrent resolution passes (worker loop + a `kick()`) resolved the SAME pending link and each created a duplicate `Song` — showed as "the same detected song twice".
- **Decision:** `workers._pass_lock` (non-blocking) so only one pass runs at a time; `run_exclusive()` wraps manual triggers; plus an idempotency guard at the top of `resolve_link` (already-has-songs → skip).
- **Reasoning:** The lock removes the concurrency; the guard is defense-in-depth for any path.
- **Alternatives:** Row-level claiming (mark links "resolving") — more invasive; the lock+guard suffices for SQLite's single writer.
- **Future:** If more manual resolution entry points are added, route them through `run_exclusive` too.

## D10. Adds are only recorded on a REAL successful YouTube add
- **Problem:** Adding while YT Music was disconnected marked songs "added" locally (decided → vanished from review) though nothing reached the playlist.
- **Decision:** `add_song_to_playlists` writes the `SongPlaylist('added')` + cache row + history ONLY when `client.add_to_playlist` returns success. On failure it records nothing and returns `{ok, added, failed}`; the review page disables adds when `connection_health().ok` is false. `verify_added_songs` repairs historical phantoms.
- **Reasoning:** The DB must reflect the real playlist, or dedup and the review queue are both wrong.
- **Tradeoffs:** Requires a live add attempt (network) to confirm; confirming an already-present song is still allowed offline (DB-only).
- **Future:** If auto-add mode ships, it must obey the same rule.

## D11. Connection health is a REAL live check; transient errors self-heal
- **Problem:** `is_ready()` only checked the token file exists → false "connected". And a dropped HTTPS connection after laptop sleep threw SSL EOF, which was misclassified as "login expired → reconnect", nagging the user ~daily.
- **Decision:** `connection_health()` makes a tiny real API call (cached 60s on success). `DataApiBackend._do` rebuilds the connection and retries once on a transient error, so all ops self-heal. `_classify_error` splits auth vs network; only auth prompts reconnect.
- **Reasoning:** Distinguish "your login expired (weekly)" from "the socket died (sleep/blip)". The latter is recoverable, not an auth problem.
- **Future:** Same transient handling would apply to any new network-dependent op.

## D12. In-app OAuth device flow (no terminal)
- **Problem:** Re-auth required running a CLI script; the app now runs windowless with no terminal.
- **Decision:** `app/ytmusic/oauth_setup.py` + `/setup/oauth/{start,poll}` drive the device flow from the Setup page. CLI script kept as backup.
- **Future:** Publishing the OAuth app would make this rare.

## D13. Windowless launcher + in-app stop button
- **Problem:** User leaves the app running for days; no terminal to manage it.
- **Decision:** `Start Music Backlog Adder.bat` → `pythonw run_server.py` (windowless); Setup "Stop the app" → `os._exit(0)`.
- **Reasoning:** Double-click to start/open; a button to stop.
- **Tradeoffs/Gotchas:** pythonw has no stdout → `run_server.py` redirects to `data/server.log` first. The venv `pythonw` is a launcher stub → 2 processes; the stop button kills both. Bat quoting is fragile — see BUG_HISTORY §"launcher".

## D14. Drizzle Studio for DB inspection
- **Problem:** User wanted to inspect/debug the DB themselves, not rely on the assistant.
- **Decision:** `drizzle.config.ts` + introspected `drizzle/schema.ts` + `Open DB Studio.bat` → `npx drizzle-kit studio`.
- **Reasoning:** A polished web GUI over the SQLite file; reads/writes it directly (WAL allows concurrent reads).
- **Tradeoffs:** Adds a Node toolchain (`drizzle-kit`, `drizzle-orm`, `better-sqlite3`) alongside the Python app.

## D15. Dedup matching mode is a SETTING; default exact videoId
- **Problem:** The same song can resolve to different videoIds; but name-matching risks false positives in a 3,800-song playlist.
- **Decision:** `dedup_match_mode` = `videoid` (default, exact) | `videoid_name` (also normalized title|artist). `playlist_track_cache.norm_key` indexed.
- **Reasoning:** VideoId is exact and reliable (search usually returns the same id, even for cross-language titles); name-matching is opt-in for extra robustness.

## D16. Review UI is SPLIT by song count (single vs multi) — do NOT generalize
- **Problem:** A generalized "whole-item" form for single-song items degraded the flow the user liked.
- **Decision:** `card.songs|length == 1` (unless `force_multi`) → original per-song add/reject UI (auto-advance). `!= 1` → combined whole-item form. Manual live-search REPLACES the detection for single, ADDS for multi.
- **Reasoning:** The user was emphatic; single-song review was already great.
- **Future:** Keep this split. `force_multi=1` is used by the manual-bin "Review & add" (unknown song count).

## D17. Sources live in `data/sources/`, managed from Setup
- **Problem:** Source files were loose in the repo root; adding/updating required manual DB edits.
- **Decision:** Move all sources to `data/sources/`; Setup "Sources" panel to update (upload superset) or add (name+type+file). After import, `workers.kick()` resolves in the background.
- **Reasoning:** Tidy + user-manageable; enabled by D8's path-independent hashing.

## D18. Documentation-as-memory system (this docs/ folder + CLAUDE.md)
- **Problem:** Context compaction makes the assistant re-learn the project repeatedly; wasteful.
- **Decision:** Maintain `docs/{PROJECT_STATE,ARCHITECTURE,DECISIONS,BUG_HISTORY,NEXT_SESSION}.md` + `CLAUDE.md` as the durable project memory, updated as work happens.
- **Reasoning:** Persist implementation knowledge, rationale, and debugging discoveries that would otherwise be lost.
- **Future:** Update NEXT_SESSION every session; the others when the thing they describe changes (see CLAUDE.md "Documentation protocol").

## D19. Dashboard charts are dependency-free vanilla JS (no chart library); analytics in a service; pick-chance mirrors the picker
- **Problem:** The dashboard needed real data visualizations (send-count distribution, pick-probability, categorical breakdowns) without violating the no-build-step ethos, and the "chance of appearing in review" had to be TRUE to the picker, not an approximation.
- **Decision:** Compute all aggregates server-side in `app/analytics.py::dashboard_data(s)` (read-only; routes stay thin — D1); render with hand-written vanilla JS inline in `dashboard.html` — a `<canvas>` bar chart (side-scroll + hover hit-test) for the big pool distribution + histogram, an SVG donut for probability, CSS/flex horizontal bars for categoricals, one shared floating tooltip. No CDN/library.
- **Reasoning:** Zero new dependencies, works offline, every number is inspectable. Canvas handles ~2,400 bars smoothly where a library would be overkill.
- **Pick-chance fidelity:** `_pool_chances` reproduces `picker.pick_next` — the pool is the picker's real candidate set (undecided matched songs, honoring `already_in_behavior`); items are grouped into send-count tiers, tier _i_ (descending) weighted `(1-picker_stepdown)^i`, normalized, then split evenly within the tier. **`picker_top_chance` cancels under normalization** (so it does NOT shape the distribution — only `picker_stepdown` does); **snooze is excluded** (transient state, not a setting). Verified the per-item chances sum to 1.0.
- **Alternatives:** Chart.js/Plotly via CDN (rejected: external dep, needs network, opaque); recomputing chance in the picker (rejected: picker mutates `pick_counter`, must stay pure here).
- **Tradeoffs:** The full pool list is embedded as JSON in the page (~300 KB for ~2,400 items) — fine for a localhost single-user app; revisit only if it ever gets an order of magnitude bigger.
- **Future:** If more views are wanted, add fields to `dashboard_data` and a small render call; keep the JS minimal and inline (D1). `.claude/launch.json` (`webapp` on 8077) added for preview-based visual verification.
- **NOTE (updated by D20):** the pick-chance is no longer uniform-within-tier; `_pool_chances` now delegates to `picker.pool_pick_info` (song-affinity weighting). `picker_top_chance` has been removed.
- **NOTE (later refinement):** the pool bar chart's **height = pick chance** (not send count), items grouped into send-count tiers (divider lines + `N×` labels), sorted by chance within a tier. The donut "Others" fold is a setting: `others_mode=threshold` (share cutoff) or `coverage` (top items covering ~X of the chart, added whole tie-group at a time, with `others_buffer` overshoot tolerance and an always-show-at-least-one guard). Explore's send filter is a `min_sends`–`max_sends` range.

## D20. Picker: within-tier song-affinity weighting; `picker_top_chance` removed
- **Problem:** The old picker split each send-count tier's probability EVENLY among its items. That ignored two real signals: (a) a song saved across MANY separate items (you clearly want it more) should surface more; (b) a song already in a selected playlist should surface less (but not never — the detection might be wrong and you still need a chance to fix it). Also `picker_top_chance` was a dead knob — it cancels out under `random.choices` normalization and never affected anything.
- **Decision:** Keep the between-tier geometric curve (`picker_stepdown`), but split each tier's share by a per-item WEIGHT instead of evenly:
  `weight = (1 + (dup_count - 1) * pick_dup_bonus) * (pick_already_in_factor if already_in else 1)`,
  where `dup_count` = how many pool items resolve to the same song (by videoId, over the *undecided* pool only), and `already_in` = the item's representative song is `already_present` in a selected playlist. New settings: `pick_dup_bonus` (default 1.0 = each extra item doubles→triples→… the weight) and `pick_already_in_factor` (default 0.5 = half). Removed `picker_top_chance` (dead) from config/Setup/route.
- **Single source of truth:** `picker.pool_pick_info(s, links)` returns `{link_id: {prob, weight, dup, already_in}}` with all probs summing to 1. `pick_next` does one weighted `random.choices` over `prob` (equivalent to tier-then-within-tier); the dashboard's `_pool_chances` calls the SAME function — they can't drift. Per-tier totals are unchanged (weighting only redistributes *inside* a tier), so the rarity curve is preserved.
- **Reasoning:** Matches how the user actually values items; the weight formula is simple, tunable, and keeps the tier semantics intact. Computed over undecided items only (decided ones shouldn't influence what's left).
- **Alternatives:** Hard-hiding already-in songs (rejected — can't fix a wrong detection you never see); folding affinity into a per-item score outside tiers (rejected — loses the send-count rarity structure the user likes).
- **Verified:** probs sum to 1.0; a dup=2 item gets exactly 2× a singleton peer; already-in gets 0.5×; with `pick_dup_bonus=0, pick_already_in_factor=1` it collapses to the old uniform-within-tier picker (backward-compat); tier shares match the geometric curve exactly.
- **Future:** Tune defaults from real use. If multi-song links need smarter representative-song choice (currently the first pending song), revisit `pool_pick_info`.

## D21. "Like" via Data API `videos.rate`; a local "Liked Music" stand-in playlist; single-song search can replace OR add
- **Problem:** (a) The user often just wants to LIKE a song (→ YT Music's auto "Liked Music"), not file it into a specific playlist. (b) Single-song manual search only ever REPLACED the detection, so a "keep the original AND add the remix" case forced a reject+re-search instead of a quick add.
- **Decision (Like):** Add `rate_song(video_id)` to the backends (Data API `videos().rate(id, rating='like')` via `_do`; hybrid delegates; cookie uses ytmusicapi `rate_song`), exposed as `client.like_song`. `videos.rate` needs the same `auth/youtube` scope already granted for playlist inserts — no re-auth. `review.like_song` records the like like a normal add **to a local stand-in `Playlist(ytmusic_playlist_id='LM', name='Liked Music', is_selected=False)`** (get-or-created lazily) → creates `SongPlaylist('added')` + `AddHistory(mode='like')`, so the song becomes DECIDED and leaves review, and it shows in history. Records ONLY on a real successful like (B11/D10 honesty). The ♥ Like button lives in the add form as a second submit (`action=like`) so it can also add to any ticked playlists in one go; a standalone/per-song checkbox exists in multi-song review.
- **Why a stand-in playlist:** the picker/decision model keys "done" off `SongPlaylist` rows, which need a `playlist_id`. Reusing that machinery (vs a new schema/status) is simplest. It's `is_selected=False` so it's excluded from the Setup selection list, dashboard "selected playlists", and — importantly — **`verify_added_songs` now skips non-selected playlists** (LM has no cache, so it must not be treated as a phantom and reverted).
- **Decision (replace/add):** single-song search preview now offers **Replace detection** (existing `manual_replace`) AND **Add as another (keep both)** (`manual_add` — mirrors replace but doesn't discard the current song; the item becomes multi-song). Two hidden forms (`mrForm`/`maForm`) post to `/review/manual-replace` and `/review/manual-add`.
- **Add-form guard:** the "≥1 playlist" requirement now checks `event.submitter` — it blocks only the **Add** button, never **Like** (or Confirm on already-in items), which may submit with nothing ticked.
- **Verified (no real like):** backend `videos().rate` exists; `like_song` creates LM + `added` + `like` history (stubbed); `manual_add` takes a link 1→2 songs; UI shows all buttons; the guard blocks Add-with-no-playlist but allows Like (via synthetic submit events, so nothing was actually liked).
- **Future:** could cache/dedup Liked Music if the user wants "already liked" detection; could surface a live like-count. Quota: `videos.rate` ≈ 50 units, same order as an add.

## D22. App action log (`data/app.log`) separate from `server.log`
- **Problem:** When the process died during a big update (B19), there was no usable record of what it was doing — `server.log` is uvicorn's raw stdout/stderr, flooded with yt-dlp download-progress bars, and background work wasn't logged at all (the worker even swallowed its own exceptions silently).
- **Decision:** A dedicated logger (`app/logsetup.py`, `log()` → `logging.getLogger("mba")`) writing to **`data/app.log`** via a `RotatingFileHandler` (2 MB × 5 = ~12 MB cap, self-limiting), `propagate=False`. Fed by: a FastAPI **HTTP middleware** logging every request (`METHOD path -> status (ms)`; unhandled errors logged with full traceback), **per-link resolve lines** in `resolve_pending` (names the reel right before it's processed — the B19 crash fingerprint), worker pass counts + `kick`, and source-import results. High-frequency endpoints (`*progress*`, `/review/search`, `/msfiles`, `/logs`) are skipped to keep it about real actions. A **`/logs`** page (nav link) shows the tail. Separately, yt-dlp opts got `noprogress: True` so `server.log` stays readable.
- **Reasoning:** One place to see "what did the app just do", and a self-identifying last line if it crashes. Rotating so it never becomes the 461 KB mess `server.log` was.
- **Alternatives:** Structured/JSON logs or an external log service — overkill for a local single-user app. Logging every poll hit — rejected (noise).
- **Verified:** app.log records startup + `GET / -> 200 (205ms)` etc.; `/logs` renders; per-link resolve logging in place.
- **Future:** add more explicit action logs (add/like/reject with song ids) if request-path granularity isn't enough; consider a "download this log" button.
