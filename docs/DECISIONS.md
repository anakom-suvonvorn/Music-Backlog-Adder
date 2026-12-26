# DECISIONS

_Significant engineering decisions and their rationale. Append new ones at the bottom; never silently reverse one without a new entry explaining why._
_Last updated: 2026-12-26 (D64)._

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

## D23. "Already liked" comes from `videos.getRating`, stored as `already_present` on the LM stand-in
- **Problem:** The Like button showed for songs already liked, and a like on an already-liked song recorded nothing useful.
- **Decision:** `client.get_ratings(ids)` wraps the Data API's `videos.getRating` (read-only, 1 unit) with a 600 s cache. It is **never called on render** (B17): the page loads first, then `POST /review/like-check` asks in the background. A liked song gets an `already_present` row on the `LM` playlist (D21), reusing the existing dedup meaning, so no new schema or status. A missing answer means *unknown*, not "not liked".
- **Limit:** The check is per videoId, so liking the Topic version doesn't mark the music video. YouTube treats them as different videos.

## D24. A run on an item with a live detection only ADDS; automatic runs must clear an evidence bar
- **Problem:** The pipeline was built for rejected items: it replaces the detection. Running it on undecided items would throw away correct detections. And the user asked that a run finding one song reverts to the one-song result.
- **Decision:** `start()` computes `keep_live` (a resolved non-multisong song exists). If so, the original is kept and the run only adds (`_add_new_songs`, deduped by title and videoId); finding <=1 song leaves the item exactly as it was. Automatic runs additionally need a Shazam hit rate >= `ms_auto_min_hit_rate` and at least 2 different songs heard, or nothing is applied (B24). User-started runs skip that bar: they asked, and they can see the result.
- **Why not change the pipeline's own output:** CLAUDE.md says not to tune multi-song accuracy unprompted, and the debug screen needs the unfiltered candidates. The guard decides whether to APPLY a result, not what the result is.
- **Reversal note:** `start()` no longer flips rejected songs to `superseded` when `auto`.

## D25. Multi-song detector: synthetic training data, 2 heads + stacking, ONNX at runtime, separate training venv
- **Problem:** Predict multi-song vs not, plus transition points, from 66 tagged positives and no timing labels.
- **Decision:** Full reasoning and results in `docs/MULTISONG_DETECTOR.md`. In short: train on spliced real clips (labels exact to the frame), validate only on real held-out videos, conv + dilated TCN with a boundary head and a clip head, then a logistic regression stack over out-of-fold outputs + novelty + caption features. Exported to ONNX and run on CPU with `onnxruntime` in the app; torch lives only in `.venv-train` and training runs as a subprocess, so an OOM can't kill the server (B19). Features live in one module shared by both sides.
- **Alternatives rejected:** Separate models (correlated tasks, too little data); raw-audio deep model (too little data); a pretrained audio embedding (more runtime weight, and a baseline-beating result didn't need it); time-mask augmentation (a blanked stretch looks like a cut).
- **Process:** The user asked for a clean-slate plan before looking at the camp's approach. `MULTISONG_DETECTOR.md` §1 was written first and §2 records what the camp changed.

## D26. Smart Shazam is the default; the exhaustive sweep stays as setting and fallback
- **Decision:** `ms_shazam_mode` = `smart` (default) | `exhaustive`. Smart probes each predicted segment once, retries up to 3 positions where nothing hit, and if nothing at all is recognised it runs the full sweep (`smart+fallback`). The probe threshold is separate from the classification threshold and chosen by a sweep on real videos, because a false probe costs one Shazam call while a missed cut costs a song.
- **Trade-off, stated honestly:** it finds about 90% of the songs a 10/5 sweep finds. Saving Shazam calls matters (IP rate limit, B20), but a user who wants every song on a hard video can pick exhaustive.

## D27. Long POSTs report progress through `_OPS` + an overlay, not a new async pattern
- **Problem:** "Confirm & next" with many playlists sat silently for a while.
- **Decision:** Keep the form POST → 303 (CLAUDE.md). The page generates an `op_id` and posts it with the form, the route runs in a threadpool (B23) and updates module-level `review._OPS`, and the page polls `GET /review/op-progress` to show "Adding 2 of 5". Same shape as the existing progress pattern, just for a request in flight.
- **Companion change:** In multi-song review, the "confirm it's already saved" tick is gone; songs already in a playlist are confirmed automatically when shown (`shown_<id>`) unless discarded, and ticking Discard hides that song's other controls.

## D28. No-music gaps: silence by rule, the rest from hand labels, and only smart Shazam skips
- **Problem:** Smart Shazam spends calls on parts of a video with no music (the user's idea). Calls are rate-limited (B20), and 86% of real smart-mode windows found nothing.
- **What the data said first:** Literal silence is almost absent: 0.2% of seconds, in 8 of 721 videos. So a loudness rule alone saves next to nothing, and real gaps are talk and sound effects. Shazam misses can't stand in for "no music": hit and miss windows look alike on every feature (best single-feature AUC .59), since most misses are music Shazam doesn't know. So the only trustworthy source of "no music" is a person marking it.
- **Decision:** `detector/gaps.py` finds gaps as silence (a rule, always on) plus a small model trained on hand marks (where those come from changed the same day, see D29). Hand-picked per-second music/speech features + logistic regression, numpy at runtime, shared by training and the app. Separate from `DetectorNet`, so labelling gaps doesn't need the 27-minute retrain. Seconds inside recognised Shazam windows add weak "music" examples.
- **Safety bar:** Skipping music can lose a song, so `scripts/gap_train.py` picks its threshold on held-out videos and refuses to go live unless it flags at most 2% of labelled music, skips at most 1% of recognised windows and loses at most 1% of songs, while catching at least 20% of gaps. Among near-equal thresholds it takes the strictest.
- **Scope:** Only smart mode skips (`ms_gap_skip`, default on). The exhaustive sweep and the fallback stay untouched as the safety net: if everything looks like no music, nothing is probed and the fallback runs. A gap also splits the plan, so the music on each side gets its own probe.
- **Alternatives rejected:** Adding a third head to `DetectorNet` (too few labels, slow retrain, risks a model that works). Training on Shazam misses (see above). A pretrained audio tagger such as YAMNet remains a real option: it would need no labelling, but it adds a downloaded model and a runtime dependency, and it hasn't been tried.
- **Trade-offs:** It saves almost nothing until the user labels. Much of the waste may not be gaps at all: 281 of the 322 missed smart windows came from 3 false-flag YouTube videos, which are likely music Shazam doesn't know. Skipping also raises the hit rate the automatic-run guard reads (D24, B24), since the windows it counts exclude the skipped ones. Re-check the guard on real runs once a gap model is live.

## D29. Label where each song plays; gaps, cuts and the verdict are worked out from that
- **Problem:** D28 first shipped a separate `/train/gaps` page that marked gaps on any video. The user pointed out that gaps matter most in multi-song videos (talk between songs, an intro before the first one), which they were already labelling on `/train/multisong`, and suggested marking where each song is instead of marking gaps and cuts.
- **Decision:** `/train/multisong` labels song sections: drag across each song, number it, and give a song that comes back after an interruption the same number. `signals.sections_to_labels` derives everything from that one mark: **gaps** = time no section covers; **cuts** = where a song gives way to a DIFFERENT one (one cut if they touch or overlap within 3 s, else one at each edge of the gap between them); the same song either side of a gap is an interruption, so it gives a gap and no cut; **verdict** = multi if 2+ different songs. The derived cuts are stored as `cuts` in `data_json`, so `detector_train.py` reads them unchanged. The quick verdict buttons stay for videos you don't want to mark in detail. `/train/gaps` is gone. The user had already labelled 9 videos there (2 with gaps, 7 all music); those rows stay as `task = 'gaps'`, and `gap_train.py` and the `/train` counts still read them, with a video's song marks winning where it has both.
- **Why it's better:** One consistent kind of mark answers four questions, and it's the natural thing to hear ("song A from here to here"). It also captures "same song, interrupted", which separate cut and gap marks can't express. The queue now starts with known multi-song videos (harvest positives with audio on disk), then the most likely ones; "least sure first" is still there.
- **Trade-off:** Anything not covered counts as no music, so a lazy partial marking teaches the gap model wrong labels. The page hatches the uncovered parts and lists them before saving, and marks snap to the video's ends and to neighbouring songs within 1 s, so a stray half-second doesn't become a gap.

## D30. Item dates, and an age slider that mixes in an age-weighted draw
- **Problem:** The user wanted a dashboard slider that tilts the random pick toward older (or newer) items, linear in time rather than list order, with live odds; plus a date filter and sort in Explore.
- **Item date** (`app/item_dates.py`): an item's earliest mention. LINE mentions carry their send time (`msg_timestamp`, "YYYY.MM.DD HH:MM"). Notes have none, so a note mention's date is its `created_at`, the import that introduced it; re-imports never touch an existing mention, so that date sticks (the user's "introduction to the system" idea). Both become local-time sortable strings in SQL, so Explore filters and orders without a schema change. Today all 760 notes share 2026-06-13, their one import.
- **Decision:** `picker.apply_age_bias`, inside `pool_pick_info` (so the real picker and the dashboard can't disagree): `final = (1 - |b|) * usual chance + |b| * age chance`, where the age chance rises in a straight line with time since first seen (oldest most, newest none; reversed for newer). The slider (`pick_age_bias`, -1..1) is the share of picks that follow age. The dashboard previews it live (`/dashboard/odds`, nothing saved) and **Apply** saves it (form POST).
- **Rejected: the user's sketch of a fixed per-item bonus.** "Bonus sized so the oldest item reaches the top" works on a 4-item list (their 5 2 6 10 example), but with ~1,500 items in the pool every old item gets a bonus near the top chance. At full, the 13x item fell from 30% to 0.07%, and even 1% on the slider flattened every odd. A mixture keeps the same straight-line-by-time shape and makes every slider position mean something.
- **Honest limitation:** Today's odds already concentrate on the most recent, most-sent items, so "newer" makes the average pick OLDER (Oct 9 at 0, Jun 25 at full newer): the age draw spreads across a pool that is mostly mid-year. "Older" behaves as expected (Mar 23 at full). The dashboard shows the average first-sent date of a pick so this is visible.


## D31. No-music features for the verdict: tried, didn't help, kept off (2026-11-20)
- **Idea (the user's):** the labelling page already shows which parts are music and which are talk or silence, but the verdict never saw that. It only counted the network's peaks, so "talk, song, talk" read as 2 changes. Give the verdict the context: changes sorted by kind (inside music / music starting / music stopping, count + strength of each), gaps with music on both sides, whether the music either side of a gap sounds like the same song, and the no-music share (`signals.gap_features`, 9 numbers). Counting kinds alone can't tell "talk, song, talk" from "song A, talk, song B" (both one start + one stop), hence the last two.
- **Done honestly:** no-music scores for the training rows come from gap models that never saw the video (`gap_train.held_out`), otherwise the verdict would learn to trust in-sample gap scores. The same function computes the features in training and in `model.predict_mel` (B26/B27). 5-fold network run, then every variant scored on the same held-out network outputs, averaged over 5 different splits.
- **Result:** worse, consistently. AUC 0.845 → 0.835, AP 0.733 → 0.713 (split-to-split spread ~0.005). Singles with no-music parts: flagged 14% both ways. Also tried: replacing the peak inputs with the inner-only ones (0.827), only 3 of the features (0.838), stronger regularisation (0.841), interaction terms "heads × no-music share" (0.831–0.840), small boosted trees (0.828–0.831). None beat the plain verdict.
- **Why:** (1) "every peak is at a gap edge" happens to 4% of singles and 7% of multis: A–talk–B compilations look the same, so it isn't a single-song signal. (2) The worst-scored singles are mostly-talk videos (69–81% no-music) where the network's clip head and noisy-OR both go near 1; the problem is the network itself firing on talk, not the verdict's reading of it. (3) 89 positives can't support 9 more inputs.
- **Decision:** `detector_train.py --stack plain` is the default and the live verdict is unchanged. Both verdicts are still scored on every run (`no_music_groups` in metrics), so more labels can overturn this; `--stack gap` switches. The fix belongs in the network's training data (DETECTOR_EXPLAINED §8 option A, + B3).
- **Kept from this work:** `--from-oof DIR` (reuse a run's held-out network outputs, `oof.npz`, to try verdict changes in minutes; refuses if labels changed), `--reuse-net` (new verdict on the live network), and the per-group report.

## D32. A visual system guide in `docs/guide/`, partly generated from the code (2026-11-21)
- **Problem:** The owner drives the project feature by feature and asked for "the most intensive, super detailed, whole system guide, with visuals", because they didn't understand how anything underneath works (the stack, the code, the model). The `docs/*.md` files are terse working memory for Claude sessions; static text "doesn't get into the head".
- **Decision:** 20 static HTML pages in `docs/guide/` (one shared CSS, one shared JS, a widgets file, a glossary), served at `/guide/` by a `StaticFiles` mount and also readable straight from disk. Hand-written explanations with inline-SVG diagrams and step-through figures; generated parts (routes, tables + row counts, settings, file map with docstrings, D#/B# history, detector metrics/runs/real example curves, review-pool odds, a search index) come from `scripts/build_guide_data.py` as `.js` data files. No libraries, no build step (D1).
- **Process:** per the owner's global rule, a clean-slate plan was written first (`docs/guide/DESIGN.md` §1), then three reference projects were read (§2 records what was taken and what was done differently: many small pages instead of one huge file, no Mermaid toolchain, no web fonts).
- **Rules it keeps:** no personal content in generated data (it's committed); copies of app formulas in JS are either verified on the page against the app's numbers (picker simulator: max diff ~1e-8) or labelled as teaching copies; every page has "checked against the code" dates.
- **Cost:** it must be maintained. CLAUDE.md's documentation protocol now includes regenerating the data and updating the affected page; `DESIGN.md` §4 has the checklist and a link checker.
- **Small code changes that came with it:** `detector_train.py` writes `oof_scores.json` (held-out verdict scores + labels) and `gap_train.py` adds every tried threshold to its `metrics.json`, both for the guide's interactive demos. `base.html` has a 📖 Guide link.

## D33. Phase 0 of the detector roadmap: the verdict stays logistic regression; no text model yet (2026-12-01)
- **Context:** the owner's 2026-12-01 ideas (MLP verdict, caption text model, use every chunk's score), tested before any network retrain. Plan and numbers: `docs/DETECTOR_ROADMAP.md`. Benches: `scripts/verdict_lab.py`, `scripts/caption_lab.py`, `scripts/detector_report.py`; baseline held-out scores in `data/detector/staging-p0/` (441 videos).
- **Result (5 × 5-fold, same held-out network scores):** honest baseline AUC 0.836 / AP 0.723 / singles with talk flagged 6.5%. MLP 0.830 / 0.710, boosted trees 0.806 / 0.665, + all chunks 0.832 / 0.718, + D31 inputs 0.837 / 0.708, + e5 caption model 0.840 / 0.730 (better in 4/5 repeats). The e5 + rules + weak-label caption model alone: AUC 0.755 / AP 0.625 vs the rules' 0.677 / 0.517; character n-grams add nothing to the verdict.
- **Decision:** keep logistic regression; don't ship a text model or chunk features now. A bigger verdict can't fix inputs that look the same (as D31 found); the text gain (+0.007 AP) doesn't justify a 470 MB encoder and a tokenizer in the app's `.venv`. Re-test all three in phase 2, on the retrained network's richer inputs.
- **Also found:** B29 (91 page-labelled videos trained on blank text) had inflated the reported AP (0.750 vs 0.723 honest) and doubled singles-with-talk flagged (13% vs 6.5%). Retraining the verdict with real text is a cheap fix (`detector_train.py --from-oof data/detector/staging-p0 --reuse-net`), waiting on the owner.


## D34. The live verdict retrained with real caption text (B29 fix), same network (2026-12-01)
- **Context:** D33/B29: the live verdict had learned "blank caption = single" from 91 page-labelled videos trained on blank text. The owner said yes to a verdict-only retrain.
- **What:** `detector_train.py --reuse-net --db data/detector/phase1/labels.db --out data/detector/phase1/base` (labels frozen; it doubles as the phase 1 baseline). Same network (`detector.onnx` byte-identical), new verdict weights and threshold (0.672 → 0.666); version `20261105-1749+20261201-2105`. Held out: AUC 0.847 / AP 0.739 (single 5-fold; D33's 5 × 5 figure for this recipe is 0.836 / 0.723).
- **Checked on the real serving path** (`scripts/verdict_replay.py`: `model.predict_mel` with the app's own text, 2,535 stored videos): flagged 15.2% → 13.1%; resolved videos with 1 song 10.0% → 8.3%, with 2+ songs 78.8% → 78.8%; AUC for "2+ songs" 0.874 → 0.870 (same); YouTube not hit (videos 16.3 → 15.2%, shorts 15.0 → 15.9%). Fewer wasted runs, no real multis lost.
- **Live** since 2026-12-01 21:10 (files copied into `data/detector/model/`; the previous folder is kept as `data/detector/model-backup-20261105-1749/`). The screener re-scores older-version scores first, so stored flags update as it runs.

## D35. Phase 1 of the detector roadmap: no network goes live; no-music head + divider policy recommended for phase 2 (2026-12-02)
- **Context:** the owner approved phase 1 (network variants as flags, ablation, nothing live without them). 15 runs on frozen labels (`data/detector/phase1/labels.db`, 441 videos, 90 multi), compared by `scripts/phase1_compare.py` (live verdict recipe, 5 × 5 CV, paired vs base, recipe means over seeds). Full results: `docs/DETECTOR_ROADMAP.md` §7–§8.
- **Finding:** single runs differ by up to ~0.04 verdict AP from seed alone, so only recipe means count. Over seeds, no recipe beats base on the verdict (base 0.719 ± 0.005; v4 inside + no-music head 0.713 ± 0.021; v4d divider + no-music head 0.710 ± 0.002). Robust in every seed: the no-music head beats the live gap model (AUC ~0.95 vs 0.911, ~68% vs 41% caught at 2% music flagged); inside/divider policies cut music-edge false peaks 34 → ~6 and raise change precision 0.53 → 0.63–0.66.
- **Dropped:** synthetic short/rapid-fire pieces (worse, no help with fast changes), the identity head in both forms tried (joint training hurts the other heads; detached it's weak), crop labels.
- **Decision:** nothing goes live from phase 1. Recommended (owner's call): the v4d recipe as phase 2's network, with the verdict given no-music share and inside-music changes from the new head. Divider over inside: same verdict, better precision, steadier across seeds, singles with talk no worse than base. Going live later needs `model.py` to read ONNX outputs by name, a serving replay (`verdict_replay.py`), its own D#.

## D36. Phase 2 of the detector roadmap: no verdict change goes live; the verdict is data-limited (2026-12-02)
- **Context:** the owner said go ahead with phase 2 as recommended (D35: divider + no-music network, verdict reads the no-music head), "do what you think is best", document everything.
- **Measured** (`scripts/phase2_lab.py`, roadmap §9): on phase 1's held-out scores, no-music inputs (share, stretches, the D31 set from the head), length-aware peak inputs, a tuned LR, and averaging 2-3 networks all land at verdict AP 0.70-0.727 against the live 0.723, within seed noise. With phase 0 (MLP, trees, chunk scores, caption model) that's every reasonable verdict change, so the verdict is limited by the 441 labelled videos, not its design.
- **Why the no-music inputs had nothing to fix:** after B29/D34 singles with talk are flagged 7.5% vs ~6% without; 16 of the 23 flagged singles have under 10% no-music. The real error is length: 2-4 min singles flagged 26%, multis over 4 min all missed, because noisy-OR saturates on long videos and there are 41 such videos to learn from.
- **Decision:** the live model stays (`20261105-1749+20261201-2105`). The divider + no-music network isn't better at what the app uses it for (verdict, probe cuts: same smart-Shazam window share), and swapping it costs app changes. Its no-music head (68% vs 41% caught) is the one real win; ship it together with a use for it (smart-Shazam gap skipping in place of the gap model), as its own step. The lever is labels: long videos of both kinds, long multis, section marks.
- **Then:** the owner's capacity ideas tested as recipe means (roadmap §10): `--width`, new `--enc-extra`, `--proj2`.

## D37. Labelling queue: combinable filters + one sort order, label now and mark songs later (2026-12-02)

**Context.** The owner felt obliged to mark song sections on every multi-song video, because a quick "multi"/"single" label could never be revisited for marks, so they labelled less. Phase 2 (D36) also showed what labels would help most: 2–4 minute videos, long multis, section marks. The page had two fixed orders (known/likely multi first, least sure first).

**Decision.** The labelling page gets filters that all combine (label state, length range, talk share, the model's guess, known multi-song only) and one sort order, saved in the `label_filters` setting via a POST form (303). The state "labelled by you, songs not marked yet" brings quick labels back for marking later; a second quick label on the same video sets `data_json.checked` so it doesn't come back forever. Length and talk come from a new `audio_facts` table (filled at scoring, on the labelling page, and by `scripts/backfill_audio_facts.py`), because reading them from 2,500 feature files takes ~50 s. The two old `?order=` links still work for one visit.

**Alternatives.** Columns on `detector_scores`: rejected, 334 harvested and 55 labelled videos have no score row. Remember filters in the browser: rejected, settings are where the app keeps preferences.


## D38. Verdict = MLP + caption sentence model + length inputs; live (2026-12-02)
- **Context:** the owner pointed out that phase 0/2 tested ideas one at a time, mostly with the LR, and asked for combinations (always ask "would A and B together do better?") and to ship the e5 caption model anyway (~100 MB OK).
- **Grid** (`scripts/combo_lab.py`, roadmap §11): {LR, MLP, boosted trees} × every subset of {chunk scores, caption model, no-music share, D31 gap inputs, length inputs}, 3 network seeds × 3–5 repeats. Best: MLP + caption + length, 0.738–0.745 AP vs 0.720 for the live LR (exact shipping inputs: 0.745, AUC 0.854 vs 0.832). Neither caption nor length helps the MLP alone (B+L 0.718); together they do. Trees last; adding everything (+chunks, no-music, gaps) is worse (0.721).
- **Caption model for the app** (`detector/caption.py`): e5-small as int8 ONNX (118 MB; cosine vs the original 0.987 mean) + LR on embedding + 8 rules, weak rows at 0.3; held-out AP 0.645 alone (phase 0 full precision: 0.625). `tokenizers` added to `.venv` with `--no-deps`. **onnxruntime versions disagree on int8** (app 1.27 vs train 1.31: logits up to 0.26 apart), so `caption_train.py` embeds through the app's `.venv` (subprocess): training = serving (diff 0). One text per run, because int8 picks its scale per run.
- **Real serving path** (`verdict_replay.py` in `.venv`, 2,535 videos): resolved 1-song videos flagged 7.9% → 5.6% (~54 fewer wasted runs), 2+ songs caught 77.6% → 75.7% (lost 607, 3248, 3599; gained 2173), AUC 0.865 → 0.880. At matched catch rates: about even at 76–78%, much better above (80%: 16.8% → 9.3%).
- **Decision:** the owner chose option A (ship at the trainer's threshold; B = same catch rate as today, C = catch more, D = wait). Live 2026-12-02 21:00: `20261105-1749+20261202-2053` (same network; MLP verdict, threshold 0.350, caption model `caption-20261202-2052`). Previous model in `data/detector/model-backup-20261201-2105/`. Hot-swapped (the app reloads on the ONNX file time); installing `tokenizers` needed one stop/start. Checked: the screener's new scores carry the new version, no errors.
- **Retraining keeps it:** `detector_train.py` with no `--verdict/--caption/--length` copies the live verdict's kind from `meta.json` (so the /train Retrain button keeps MLP + caption + length). If the caption model's held-out scores don't match today's labels, it retrains the caption model into `<out>/caption_staged/` first and installs it only together with the verdict that was trained on it. Both paths tested 2026-12-02.

## D39. Keep the live final formula's shape and caption model; drop trees; divider not on the best network (2026-12-04)
- **Context:** the owner asked why the final formula (verdict) has only one hidden layer, whether random forest etc. should be tried, what the caption model's formula is, why the length inputs skip the 1st peak, and for the divider rule on the best network and the skipped fingerprint step (roadmap §13).
- **Measured:** at penalty 10 one to four hidden layers score the same, and only one layer is safe at other penalties; a fair nested pick of "any shape" is worse (0.710 vs 0.746). Every other formula kind is lower (LR 0.743, kNN 0.723, extra trees 0.715, boosted 0.714, forest 0.708, SVM 0.683, vs MLP 0.750). Caption formula variants change the final score by < 0.005. The 1st peak adds nothing. Divider + no-music on the best network: 9 vs 29 edge false peaks but 0.728 vs 0.764.
- **Decision:** keep MLP 1x16 alpha 10 over B+T+L and the live caption model; no 1st-peak input; boosted trees and other kinds dropped from future grids; the divider rule stays "kept for later" (cut quality), not part of the next model. Nothing live changed.
- **Revisit if:** labels grow a lot (deeper formulas need more data), or song-change mark quality becomes the goal (divider rule).

## D40. The best network's recipe goes live, trained on all labels; retrains repeat the live recipe (2026-12-04)
- **Context:** the owner said yes ("you can start on the model n stuff ... just do whatever you think is best") to the next real model proposed in roadmap §12/§13, then went to sleep, so Claude made the go-live call.
- **Built:** `detector_train.py --db data/detector/labels-20261204.db --out data/detector/staging-next --clean-sources --real-gaps --tcn-layers 6 --section-pieces 0.3 --verdict mlp --caption --length` (log `data/detector/staging-next.log`, 42 min): 525 labelled videos (130 multi; tests had 441/90), 725 section pieces, 145 real no-music stretches. The caption model was stale for the new labels and was retrained with it (`caption-20261204-0447`, held-out AP 0.686 alone). Final formula as D39 (MLP 1x16 alpha 10, B+T+L), held-out AP 0.774 / AUC 0.872 on the 525, trainer threshold 0.326. ONNX drift 0.
- **Serving-path check** (`verdict_replay.py`, fixed first so a staged verdict is scored with its own `caption_staged` model, as the app will after the swap): on 2,299 resolved-but-unlabelled videos (83 with 2+ songs) AUC 0.855 -> 0.857 (same), AP 0.529 -> 0.611 (bootstrap: better in 99%); 2+ songs caught 72.3% -> 72.3%, 1-song flagged 4.6% -> 6.4% at the trainer threshold; at matched single-flag rates the catch is within one video. That set is biased toward the old model (its 2+ song videos were mostly found by pipeline runs the old model triggered). Network: synthetic-cut F1 0.682 -> 0.726, negative-clip false alarms 0.87 -> 0.63, curve over 0.5 at "talk or same song resumes" 0.50 -> 0.31.
- **Decision:** go live at the trainer's threshold (same rule as D38). Better top-of-list precision matters because automatic runs take the highest p first. Live 2026-12-04 05:08: `20261204-0456` + caption `caption-20261204-0447`, hot-swapped (caption files first, ONNX last); the app's first scores matched the replay to 4 decimals. Backup `data/detector/model-backup-20261204-0508/` (with `caption/`); to undo, copy its files back (caption files into `data/detector/caption/`). The screener re-scores everything scored by the old model (no downloads).
- **Retrain fix (found while going live):** `detector_train.py` without network-recipe flags used the flag defaults (the November recipe), so the /train Retrain button would have silently retrained the old recipe. Now it copies the live recipe (`meta.json` `train_options`, written at export; fallback the live `metrics.json` `options`), like it already copied the verdict kind; any recipe flag or `--fresh-recipe` uses the defaults. Tested all three cases.


## D41. Logo direction: the record-player b+ (2026-12-11)
- **Context:** the owner wants the whole web UI redone from scratch because the current one looks "AI-coded" (colours, style, structure, heavy emoji, messy). Order agreed: logo first, then the site's style and colours built from or around it, then the pages. Board: Figma file `mtZNsnFoRuCnoHMGYUnEz1` (https://www.figma.com/design/mtZNsnFoRuCnoHMGYUnEz1), owner's drafts.
- **How it was chosen:** 16 directions in different styles (abstract, editorial, monogram, line, utilitarian, reworked music icon, playful, minimal, collage, handwritten, stamp, pixel, brutalist, symbol, Bauhaus, retro), each with lockup, dark version, small sizes and palette. The owner commented in Figma over three rounds; the b+ monogram (lowercase b with a plus in the bowl: backlog + add) survived, and its ring version gave the owner the idea: **the stem of the b is a record player's tonearm, the bowl is the record, the plus stays in the middle, and the whole still reads as a b.**
- **Decision:** the logo is a record-player b+. Colours lean **Ink & Tomato** (#F4F1EC / #1A1A1A / #E4572E) or **Black & Lime** (#EDEDE6 / #121212 / #C6E84F, olive #9DBB1E on light). Exact variant still open between R1 Pivot, R2 Label ring, R3 Grooves, R4 S-arm, R7 Detailed, R8 Shine (main board); set aside by the owner: R5 Parked, R6 Line, R9 Chunky, R10 Quartered.
- **Rejected (owner's words where given):** Ledger, Funnel, Chatter ("not related to chat"), Collage, Stamp ("text stamp too weird"), Counter, Bauhaus ("Google-coded, too abstract"), Seventies, Label, Bookmark; Pile, Groove, Pick, Margin note, Pixel archived once the record-player idea won. All kept on the Figma page "Set aside (11 Dec)", nothing deleted.
- **Narrowed further (same day):** the owner's rule is an **angled arm and a hollow (ring) record middle**; straight arms or a solid middle look weird. Kept R2 Label ring and R7 Detailed, plus R2b/R2c (R2 with a hollow / ring pivot); R1, R3, R4, R8 set aside.
- **Future:** pick the exact variant (and a simplified small-icon form if it is a detailed one: R7 blurs at 16 px), settle the name question (full "Music Backlog Adder" vs shorter), then derive the site palette and type from it before any template work.

## D42. Final logo R2e; colours are the user's choice (light/dark, presets, custom) (2026-12-12)
- **Context:** after seven comment rounds on the record-player b+ (D41) the owner stopped iterating: "let's go with the simplified one". They are undecided between the two colour schemes, so instead of picking one they want the app to let the user choose.
- **Decision (logo):** **R2e** = ring record (outer r28, hole r14) with the plus in the hole, a **solid** pivot (holes in the pivot add detail and pull the eye up: R2b/R2c/R2d rejected), an angled arm resting on the record, the whole arm nudged **3 units right** of R2 (reads more as a b; 6 was too far). Source: `docs/design/logo.svg` (colours via CSS variables `--logo-ink`, `--logo-accent`, `--logo-bg`). The detailed R7c/R7e (no finger lift) are kept on the Figma board for a possible future "detailed" style option; not built now.
- **Decision (colours):** a Preferences place in the app (Setup or its own page) with (1) **light / dark** mode, (2) a **colour preset** picker, starting with Tomato (Ink & Tomato) and Lime (Black & Lime), and (3) a **Custom** section that edits the underlying colours directly (background, surface, text, muted text, accent/primary, lines...). A preset only fills in those same values, so Custom shows and edits exactly what the picker sets. The whole site reads its colours from these variables (no hardcoded colours in templates).
- **Later, maybe:** a "style" option (e.g. simple / detailed logo and matching look). Explicitly a far-future idea.
- **Open:** the name question (keep "Music Backlog Adder" in the header, or shorter).

## D43. Two kinds of tags: reject tags (on the song) and item tags (on the item) (2026-12-12)
- **Context:** while redesigning Review, the owner asked whether tags belong on the rejected song (today: `rejection_tags` + `song_rejection_tags`, set only through Reject) or on the item. Answer: both, as two separate kinds.
- **Decision:** keep **reject tags** exactly as today (why a detection was wrong; stored per rejected song; picked in the Reject panel). Add **item tags**: general labels on the item (link) itself, usable whether or not anything was rejected, shown and edited in the item's column on Review. The Tags page manages both kinds in two sections. Item tags also become a filter in Review's "Choose what to review" pool.
- **Needs (not built yet):** a new item-tag table + link table (DB migration per CLAUDE.md), routes to add/remove, Tags page section, picker filter. Part of the UI rebuild, after the look is agreed.

## D44. The UI rebuild stays server-rendered Jinja, reorganised into files and components (2026-12-12)
- **Problem:** the whole UI is being rebuilt to the new design (Figma page "Step 2: site look", sections 3-11). The owner found the current front end hard to read and organise, and asked whether to switch to React or Svelte + TypeScript while everything is being redone anyway. Measured: all CSS in `base.html`, ~350 inline `style=""`, ~1,000 lines of JS pasted into 4 templates, all 73 routes in one 1,294-line `main.py`. A 5-advisor council (plus peer review) was run on the question.
- **Decision:** keep D1 (FastAPI + Jinja, no build step, no JS framework, the server is the only source of truth) and fix the organisation:
  - **CSS in static files** under `app/web/static/css/`: `themes.css` (the D42 colour variables, nothing else may hold a colour), `base.css` (page shell, type, buttons, forms), and one file per component.
  - **Components as light-DOM custom elements**, one JS file each under `app/web/static/js/`, named like the tag: `<audio-player>` = `audio-player.js`. A page writes the tag; the file holds the class. `// @ts-check` + JSDoc types at the top so editors type-check without a compile step. Light DOM (no shadow DOM) so the shared CSS and theme variables apply.
  - **Markup reuse** through Jinja macros/includes in `templates/_ui/`.
  - **No-reload actions** (bins, tags, undo, keep) are small `fetch` POSTs to the same kind of readable route, which return JSON or an HTML fragment for just that row; nothing else on the page is touched, so the user's marks survive. Adds still only show "added" after the server says YouTube confirmed (D10/B11). No htmx/Alpine for now.
  - **Each page is done when** it has no inline `style=""` and no inline `<script>` beyond a one-line data hand-off.
  - **Routes split by page** into `app/web/routes/*.py` (FastAPI routers), so a button can be traced to its handler by file name.
- **Reasoning:** the mess is where code lives, not the rendering technology; an SPA would add a second state store a Python owner must keep in sync, a Node build behind the pythonw launcher (stale `dist/`, blank pages), and a rewrite of all 73 POST/303 routes into an API, for features nobody asked for. Islands mixed into Jinja pages are the worst of both (a build step, and swaps around an island destroy its state).
- **Alternatives:** Svelte + TS static SPA over a JSON API (typed contracts, phone/PWA later): rejected for now, see above. React: same, heavier. Jinja + Svelte islands: rejected. htmx: maybe later if one pattern repeats enough to pay for itself.
- **Tradeoffs / gate:** custom elements are hand-written classes; the waveform timeline (draggable regions, shortcuts, playhead sync) is the hardest one. It is built first as the test. If it can't be kept readable, only that one widget may become a Vite-built island, recorded as a new D#.
- **Acceptance test:** someone new can trace any button to its Python handler in under two minutes using file names and search.
- **Preview mode** for building it: `MBA_PREVIEW=1` (`scripts/run_preview.py`, port 8079) runs a second copy on a database copy (`scripts/preview_db.py`) with no logins and no background work, next to the real app on 8077.

## D45. Review picks from a chosen pool, carried as a query string (2026-12-13)
**Context:** the owner wanted to review only a bin, or a filtered set like the Dashboard's Explore, in a chosen order
(survey: REVIEW_SURVEY.md "How an item is chosen"). Review only knew "everything" or one `source_id`.
**Decision:** `app/review_pool.py` turns query params into a pool (bins, the Explore filters reusing
`analytics._filter_conditions`, kind families, sources, item tags, order) and picks from it. Random order uses the
real picker odds (`picker.pool_pick_info`), so the Dashboard's odds still match. The pool travels as a tidy query
string in the URL and in a hidden `pool` field on every Review form, replacing the hidden `source_id`
(`/review?source_id=N` still works: it is just a pool). Unknown keys are dropped, so a redirect can only go to `/review?...`.
**Bins and snooze:** Do later snoozes items, so a bin pool ignores snooze but serves un-snoozed items first, then the one
whose snooze ends soonest; Skip then walks through the bin instead of repeating one item. Manual-bin items have no
songs, so they open in the multi-song form to search and add by hand.
**Also:** Rabbit hole on Review saves without a reload (`/review/bin` answers JSON when sent by fetch), fixing "Rabbit
hole wipes my ticks".

## D46. Routes split out of main.py into one module per area (2026-12-13)
**Context:** `app/main.py` had grown to ~1,500 lines holding every route (D44 planned the split after the UI rebuild).
**Decision:** `app/web/routes/{system,dashboard,review,bins,multisong,train,tags,settings}.py`, each with an
`APIRouter`; `shared.py` holds `TEMPLATES` (and its Jinja filters/globals) and the helpers several use (`_inline`,
`_review_url`, `_with_params`). `main.py` keeps only the app, file mounts, request logging, startup and
`include_router`. The code of each route was moved unchanged (a script cut main.py by route); checked: the same 90 routes
before and after, no undefined names (symtable), every page 200 in preview. Paths that used `__file__` now use
`config.ROOT` or the templates folder explicitly. `from app.main import TEMPLATES` still works.
**Where new routes go:** the module for that area; a new area gets a new module added to the list in main.py.

## D47. The guide follows the app's theme (2026-12-13)
**Context:** the guide (`/guide/`, D32) had its own blue look and its own light/dark switch, so opening it from the app's
menu felt like another product; the owner asked for it to follow the app's theme, and for the guide's logo to be the app's.
**Decision:** every guide page loads the app's `/static/css/themes.css` and a tiny `GET /ui/theme.js` (routes/system.py)
that sets `data-theme` / `data-mode` / `data-mode-pref` on `<html>` from Preferences and adds your own colours, before
the page draws. `guide.css` makes its own names from the app's (`--fg`=`--text`, `--panel-2`=`--raised`, `--ok`=`--good`;
links and highlights use `--link` = the app's `--button`, since `--accent` (the logo's record) is too light for text in
Lime light). Fonts are the app's (Manrope, JetBrains Mono) and shadows are gone, as in the app. **Kept:** the nine
part colours (`--c-*`), because every diagram uses them to mean a part of the app; the guide's layout, search and
sidebar. Opened from disk (no app), a `:where(:root)` Tomato fallback applies and the guide's own light/dark/auto
button stays; served by the app that button becomes a link to Preferences.
**Also:** responses under `/static/` and `/guide` now carry `Cache-Control: no-cache` (a cheap 304 when unchanged):
a browser had kept the old `guide.css` after an update, so the new logo drew its record black.

## D48. Do later means "I want music from this item", separate from Reject (2026-12-17)
**Context:** B31 closed a Do-later entry as soon as Review had nothing left on the item, including when every guess was rejected. The owner uses Do later (in Review and on the labelling page) to mean "this sounds good, I want it in a playlist"; Reject means "the detection was wrong". Both can be true at once, and Review's Do later skips, so reject + do-later wasn't possible. The labelling page also shows every scored video, finished ones too, so finished items got filed.
**Decision:** `review.do_later_state()` says where a Do-later item stands (in_review / saved / ignored / matching / rejected / find). `close_do_later_if_done` closes only on **saved** (nothing left to decide and a non-rejected song from it in a playlist: added, auto-added, confirmed or already there) or **ignored**; rejecting never closes it. The Do later page shows the state per row; "Detection was wrong" rows get **Restore & review** (`/bins/restore-review`: un-reject its songs like the Rejected page's Restore, tags kept, then open it in Review to keep the right ones and Replace / Add another for the rest). Review's Reject panel, Reject whole item and the multi Confirm box get "I still want this song: put it in Do later" (`want_later`). The labelling page's Do later is greyed out ("Already saved · in …") when the state is saved; its route refuses too (409).
**Why not just grey it out when nothing is left to review:** a fully rejected item is exactly the "wrong detection but I want it" case. And a rejected guess that happens to be in a playlist must not count as saved (11 of the 33 old entries were that).
**Partly reverses B31's rule** (the auto-close stays, only its condition narrowed).

## D49. Smart Shazam uses the owner's marked parts; clips can stay inside their part (2026-12-18)
**Context:** Marked parts ("Where is each song?") only trained the models, though they are exact. Smart Shazam centred a 10 s clip on every predicted part, so short parts (708 of 1,076 marked parts are under 10 s) also heard their neighbours. The Shazam library fingerprints a file's centred 10 s and uses a shorter file whole (`shazamio_core` SearchParams), so 10 s clips were our choice, not a limit.
**Decision:** `pipeline._marks_shazam` runs first whenever the video has marked parts (setting `ms_use_marks`, whatever `ms_shazam_mode` is): `signals.marks_plan`, one song at a time, longest part → other parts → 20/80% of the longest, max 4, clips from `signals.part_clip` (part ≤ 10 s whole, < 3 s widened to 3 s); the full-sweep safety net stays. For the model's parts the in-part clip is a setting (`ms_clip_in_part`, default from `scripts/clip_test.py`). Auto-runs take marked never-run multi videos first (`ms_auto_run_marked`). Stitching / repeating parts rejected: Shazam needs its fingerprint points to agree on one position in the song.
**Result (clip test finished 2026-12-19, 113 videos, 902 marked songs, every clip answered after a `--fill` rerun of 91 timed-out clips):** songs named: 10 s clips on the model's parts 63.2% (1,225 calls, 674 clips hearing two songs); clips inside the model's parts 67.8% (1,129, 169); marks with 10 s clips 64.4% (981, 502); **marks with in-part clips 82.2% (982, 5)**. So `ms_clip_in_part` now defaults to true (an existing install keeps its saved value: switch it on in Setup → Multi-song). Video 580 (16 one-second songs) fails every way: too short for Shazam.

## D50. Quick add: type things into the backlog; a paste counts as sends, "Want" as several (2026-12-18)
**Context:** Things only entered through exported files (LINE, Obsidian, iPhone notes). The owner wanted a place in the app to "throw text into the void", behaving exactly like sending it in LINE, plus a way to say how much they want it, since sending something several times is how they already say "I want this more".
**Decision:** Tools → Quick add (`app/quick_add.py`, `routes/quick_add.py`). Each non-empty line is one entry of a built-in source (kind `quick`, no file; made on first use, skipped by `import_all`) and goes through `runner.record_mention`, the same step every imported line takes: normalise, dedup into an item, count the send, merge the note. So adding something the app already has counts as sent again. Entries are keyed by the moment they're added (`occurrence_key = <UTC time>#<line>`), so the same thing added twice counts twice, as in LINE. "Want" (1–10) makes one line count as N sends: stored once as `raw_mentions.weight` (new column, default 1), and `links.times_mentioned` goes up by the weight. Facts checked first: `times_mentioned` is a plain counter that the picker's tiers read directly and that nothing ever recounts from the rows. A weighted paste therefore needs no new picker logic, and history can still tell real sends from a weighted one. After an add `workers.kick()` starts finding songs; the page's rows poll `/quick-add/states` and swap in the same Jinja macro (`_ui/quick_state.html`) the page renders, so the state wording lives in one place (`quick_add.STATES`, read through `review.do_later_state` once the item is opened).
**Rejected:** one entry row per extra send (would fake LINE-like history); a separate "want" field the picker reads (a second send-like signal next to the count; the count already means exactly this).
**Caution (shown on the page):** a high Want is a big push with today's odds (one item alone in the top send group gets a large share); idea B (odds rework, `docs/PLAN_2026-12-18_IDEAS.md`) would soften it.

## D51. Review's odds multiply: age × sends × the rest (the old send groups kept as a choice) (2026-12-18)
**Context:** The old picker (D20, D30) was all-or-nothing. Send-count groups each got a fixed share of the group above, whatever their size, so with age off the 4 most-sent items took most picks (a 16× item 7.5%, a sent-once item 0.0001%). The age slider then MIXED in an age draw: at the owner's 1.00 age alone decided and sends stopped mattering (sent-once items 80% of picks, sent 5+ 2%). The owner asked for one model where age is the base and everything else multiplies it (plan B in `docs/PLAN_2026-12-18_IDEAS.md`).
**Decision:** `pick_model` = `multiply` (default) | `tiers` (old, unchanged). Multiply (`picker.multiply_odds`): `weight = same-song part × already-in part (both as before) × R ^ position × sends ^ pick_send_power`, chance = weight / sum. Age part: position from −1 newest to +1 oldest, by **time** (owner's choice: "old or newly added" means time, not order; `pick_age_by` = `order` is the option, ties share a step), flipped when leaning newer; R = 30 ^ |slider| (`picker.MAX_AGE_RATIO`), so at full the oldest is 900× the newest, at a third about 10×. A ratio scale, not a straight line around 1, because a wide straight line goes to 0 and negative. Sends part default power 1 (sent 5× = 5× as likely; Quick add's Want rides on it). Same `pool_pick_info`, so Review, the Dashboard chart and the guide's simulator all follow whichever model is on. Preferences shows only the rows for the chosen model (`data-show-when`, settings.js); the Dashboard slider's sentence says "the oldest item is about N× as likely as the newest" in this model.
**Measured on the owner's pool (2,833 items, 2026-12-18):** slider at a third: sent-once items 58% of picks, sent 5+ 10%, oldest 10% of items 15%, top item 0.66%; at full (the owner's current 1.00): 85% / 1% / 44% / 0.8%. "Age base or sends base" doesn't matter when everything multiplies (age × sends = sends × age); the strength of each part is the real choice.

## D52. Comments come as a tree from the owner's separate comment-tree tool (2026-12-21)
**Context:** The multi-song finder read 25 flat YouTube comments (who answered whom thrown away) and no Instagram comments at all (B40). The owner wanted a reusable tool, in its own repo, returning comments as a tree with a width per level (idea D, `docs/PLAN_COMMENT_TOOL.md`).
**Decision:** `../comment-tree` (own local git repo, own docs: `docs/SPIKE.md`, `docs/DECISIONS.md` D1-D9 there) is installed editable into this venv (`pip install --no-deps -e ../comment-tree`, so the app keeps its own yt-dlp). `tools.fetch_comments` calls `comment_tree.fetch` with Setup's `ms_comment_levels` (default 50,10,3: widths **per comment**), `ms_comment_sort` (top | new) and gives the AI `to_text` within `ms_comment_chars` (6000). The step output keeps the whole tree (D7: the run records everything); the run page shows it nested, folded after 10 comments, with likes, "pinned", "by the uploader" and "+N more not read". The tool keeps a one-day cache of its own (the owner's choice); the run's record is separate and permanent.
**Fallbacks:** package missing or a bug in it → the old code runs and `tool_error` says why; a clear platform answer (Blocked, CookiesExpired, CommentsOff, NotFound) is recorded as `error` in plain words, without asking the platform again the old way (politeness).
**Measured (2026-12-21):** through the app, a YouTube video 9 s (129 comments, 3 levels), an Instagram reel 21 s (77 comments, 2 levels). Tool side: YouTube 4-30 s per video, Instagram 18-72 s per reel (10-38 requests, 1.5 s apart).

## D53. A fresh clone works for anyone: LINE reads any sender and both export layouts, no owner sources (2026-12-21)
**Context:** The owner asked whether others can clone and use the app. Audit (`docs/PLAN_WORKS_FOR_ANYONE.md`): the LINE reader only accepted sender "Anakom" (anyone else imported 0, silently), understood only the PC export layout, first start seeded three sources named after the owner's files, the comments fallback's Instagram call lacked the headers that fixed it in comment-tree, a dead `POST /ingest` route remained, and nobody had ever started the app on an empty data folder.
**Decision:** `ingest/line.py` reads every message (`_messages`), in the PC layout (`2025.11.12 Wednesday`, `00:54 Name text`) and the phone layout (checked on the owner's two samples: `Mon, 26/01/2569 BE` day-first with Thai Buddhist years converted, tab-separated `00:54\tName\ttext`, quoted multi-line bodies that may hold blank lines, `[LINE] Chat history…` headers), and keeps one sender: setting `line_sender_name` (Setup → Sources → "Your name in LINE"), or when empty `guess_sender`: the most messages, never the person a phone export's header says the chat is "with". Media placeholders (`[Photo]`, `[File]`…) are skipped. Timestamps are always written `YYYY.MM.DD HH:MM`, so the owner's PC file gives byte-identical keys (checked: 8,951 mentions, identical; re-import adds 0). Imports say whose messages were read, and when a file has messages but none from that name they say so (B41). `DEFAULT_SOURCES` is empty. `MBA_DATA_DIR` (relative to the project) points the app at another data folder; `scripts/run_fresh.py` (launch config "fresh", port 8081) starts a wiped `data/_fresh` in preview mode to check the first run. Windows stays the only tested platform (owner's choice), stated in the README with a "First run" section.

## D54. The trained models ship with the app; the caption encoder is a release download (2026-12-21)
**Context:** A clone had no models (they live in git-ignored `data/detector/`), so newcomers got the slow full sweep until they labelled ~500 videos and trained on an NVIDIA GPU, which most can't or won't. Using a model only needs the CPU.
**Decision:** `models/` in git holds the live versions' weights and thresholds only: `detector/{detector.onnx, meta.json}` (20261204-0456), `gap_model.json`, `caption_lr.json`, plus `MODELS.md`. Each loader uses your own model in `data/detector/…` when it exists, else the shipped one (`model._files`/`source`, `gaps._model_file`, `caption._weights`/`source`); retraining writes to `data/` as before, so yours wins and the shipped copy is never overwritten. Train shows "the one that came with the app". `scripts/ship_models.py` (dry run by default) copies a newer model into `models/`, refusing any JSON key not on its allow-list so per-video results (metrics, out-of-fold scores, embedding caches) can't leak. The caption encoder + tokenizer (public `intfloat/multilingual-e5-small` int8 ONNX, MIT, 135 MB) is a GitHub release asset, tag `models-v1` (`config.MODELS_RELEASE_URL`), fetched by Setup → Multi-song finder → Download or `scripts/get_models.py` into a `.part` file, checked against `config.CAPTION_ENCODER_FILES` SHA-256 and only then renamed (`app/models_download.py`). Owner's release steps: `docs/HOW_TO_RELEASE_MODELS.md`. `.gitattributes` marks `*.onnx` binary.
**Checked:** owner's install still reports "own" for all three; on an empty data folder all three report shipped and a detector prediction runs; a local-server download installs both files, a wrong fingerprint installs nothing; before the release existed Setup showed "isn't there yet (HTTP 404)"; after the owner published `models-v1`, an empty install's Download fetched both files from GitHub, fingerprints matched, and the caption model ran.

## D55. The finder writes down every step, and "it broke" is never "no song" (2026-12-24)
**Context:** ~1,390 stuck items had no stored reason, a Shazam call that never answered was stored as "no song" (B42), and every retry downloaded the reel again. Step 1 of `PLAN_SINGLE_SONG_REWORK.md`; which songs get found hasn't changed yet.
**Decision:**
- Table `item_steps` (`resolve/record.py`): append-only, one row per thing done (download, sound, shazam, caption, title...), with result, reason and details. `links.finder_version` (2 = since this; empty = before), `stop_reason`, `retry_at`, `fail_tries`.
- One short reason code for every failure (`resolve/reasons.py`).
- **Waiting** (no internet, Shazam silent): stays `pending` with a `retry_at`, uses up no try. **Failed** (this item): shown in Manual like before AND tried again after 1 h, 6 h, 1 day; gone/private once more next day; a post without a video never. Items from before have no `retry_at`, so nothing old is retried without the owner's go.
- Sound is kept in `data/detector/audio/<id>.mp3`, the folder training already used. Setting `keep_sound`: all (default) or 30 days after the item is finished; never deletes sound of a labelled video, or sound the finder didn't save.
- Shazam pace is the setting `shazam_gap_s` (4, was a fixed 1). Slow answers double the wait (up to 8x); 3 missing in a row pause it for 10 min. A multi-song run waits twice, then stops with a message instead of storing an empty result; unanswered pieces don't count in the auto guard.
- `long_video_min` (30) is the one limit for downloading sound and predicting song changes (was 30 and 10 min).
**Why 4 s:** the normal finder's real pace was 3-4 s for hours, and the 284-video harvest ran at 4 s.

## D56. The YouTube Music pick is proven by comparing sound (2026-12-24)
**Context:** the first search result was simply taken, with nothing to say how sure that was. Step 2 of `PLAN_SINGLE_SONG_REWORK.md`; the guide's `plan-sound.html` explains the idea.
**Decision:**
- Search finds, names sort (`ytmusic/names.py`, all scripts), sound decides (`ytmusic/soundcheck.py`): up to 3 results are downloaded and compared with the item's kept sound. 30+ points lining up = same recording. Name and sound agree -> stop; otherwise the most points win.
- `songs.match_word`: proven / name_fits / check / picked; `match_json`: points, which parts of the item it covers (step 4 needs that), the other results. Empty = matched before this; nothing old is redone on its own.
- Not lining up is never "wrong". Review shows the word; only an unproven pick lists the other results, "Use this one" swaps the video and keeps the song (`POST /review/swap`).
- Not compared: several-song videos (multi-song finder, chapters), typed names, and "original" siblings (the sound would pick the remix).
- A regular YouTube upload is only taken when its name or sound fits.
- Matching goes newest first, 10 songs a pass. The backends' own `search_song` is gone: everything searches through `ytmusic_search`.
- Settings: `sound_check`, `sound_try_songs` (3), `sound_points` (30), `sound_points_jump` (15).
- The by-name playlist key keeps every script (`names.clean`); all keys are made again once (`norm_key_version`).
**Tested on judged songs:** accepted ones, 28 of 32 proven, 4 not lined up, never a worse pick; ones rejected as wrong, 1 of 8 proven, and that was another version than the rejected one. The labelled videos give exactly the tested numbers (55 of 55).
**Tradeoff:** 10-20 s per song on the weak laptop, about 2 MB per compared result.

## D57. Instagram's and YouTube's own song labels are read (2026-12-24)
**Context:** 374 photo posts "couldn't open" because yt-dlp has nothing to download from a picture, while Instagram shows their song. Step 3 of `PLAN_SINGLE_SONG_REWORK.md`.
**Decision:** `resolve/labels.py`.
- **Photo post:** the label is the answer (method `label`). Only the part of the song the post plays is kept as its sound, so matching (D56) can prove it; Instagram's link to the whole song runs out and is never stored.
- **Reel:** the label is remembered in `metadata_json.label`. Shazam still goes first; the label is used when Shazam finds nothing, before the caption. Trying the label first and skipping Shazam is step 4.
- **Short:** the label comes before the title (right 27 of 28 against 8 of 32); then the Short's sound is kept so it can be proven.
- "Original audio" = no label. "Contains music from: X" = X.
- **Gentle:** one read per item, `ig_label_gap_s` (8) up to 1.8x at random; an objection stops all label reads for `ig_label_quiet_min` (60): posts wait, reels go on without. `read_labels` turns it off for reels and Shorts.
- One place each for asking Instagram like its website (`ig_fetch.web_request`) and for downloading YouTube sound (`fetch.youtube_sound`).
**Tested:** 20 checks on a database copy; all 214 saved Instagram answers read right; 5 real items: 2 posts, a reel and a Short proven by sound, 1 Short by name only.
**Old posts:** all 386 read on 2026-12-24: 285 with a song, 85 gone, 16 without.
**On the item's page (2026-12-24):** the owner can't see labels on the PC, so Review shows the label on the item's side with a player for the part the item plays (`labels.view`, `_ui/song_label.html`). A photo post's kept sound is that part; for reels it's saved apart in `data/label_sound/`, since their kept sound is the reel itself. YouTube doesn't say which part, so a Short shows only the name. ~3,500 older reels and Shorts were never read: a button does it per item (`POST /review/label`) and changes nothing else, instead of 10+ hours of requests for all of them.

## D58. Listening in more places, and proving a guess before asking Shazam (2026-12-25)
**Context:** one 10 s piece from the middle decided a reel, and YouTube videos were never listened to. Step 4 of `PLAN_SINGLE_SONG_REWORK.md`.
**Decision:** `resolve/listen.py`, for new reels, Shorts and full videos.
- **A guess first:** the site's label, or a full video's title, is looked up and compared by sound. Lines up -> proven, no Shazam.
- **Else up to `listen_max` (10) pieces:** middle, start, end, then the middle of the biggest gap of `listen_gap_s` (15) or more; stops at the first song. 60 s = 5 pieces, 3 min = 9.
- **Second song:** a proven song that leaves `listen_rest_s` (10) uncovered gets one more listen there. A song that doesn't line up gets one far away: heard twice or once.
- **Several songs is only marked** (`metadata.also_heard`, the hint box in Review). The multi-song finder starts by itself only when automatic runs are on.
- **The prediction runs after the item is settled**, not in front as planned: the finder only adds to a song that's there, so an item is never left empty while runs are off or over their daily limit. `predict_several` turns it off.
- **Shorts:** the title only counts when its sound lines up, else Manual. **"- Topic" uploads** are the song itself.
- Shazam silent = the item waits, and places already heard are skipped next time.
- **A pass stops after 60 s** (the rest comes in the next one), and Manual's "try again" only queues: listening inside the click would have blocked the page for hours.
**Tested:** 24 checks with faked answers on a database copy. 24 judged reels with real Shazam (`data/step4/judged.jsonl`): 10 accepted -> the accepted song found in all 10, 2 of them as the second song (#912, #1755: both songs are in the video); 10 rejected as "multiple" -> 7 marked as several (before: 0), 1 without a song; 4 rejected as wrong -> never the wrong song alone again (1 none, 3 another song). 1-3 Shazam calls, 15-26 s on average, at most 39. A reel, a Short and a video from start to end: all proven, the last two without Shazam.
- When both songs are proven, the one that covers more of the video is the item's song.
**Tradeoff:** an item without a proven guess takes up to about a minute.

## D59. Every filter is defined once, for Explore and for Review (2026-12-25)
**Context:** the Dashboard's Explore and Review's "Choose what to review" each had their own filters; Review missed "found by", status and search, Explore missed bins and tags, and new facts (match word, song label) had no filter.
**Decision:** `app/filters.py`. A tick filter is one query (item, value); condition, choices and counts all come from it. Both pages draw the list with `_ui/filters.html` `ticks`. Several ticks in one filter = any of them, different filters = all. New: YouTube Music match, how sure, several songs, song label, why it stopped.
**Adding one:** a query plus a `Filter` in FILTERS. The number beside a choice = what ticking it gives with the other filters as they are (checked for every choice in three filter mixes).

## D60. One Settings page, drawn from one list (2026-12-25)
**Context:** Setup and Preferences were split by history, and single-song options sat in the multi-song part.
**Decision:** `/settings`, nine sections by what a setting changes. `app/settings_page.py` holds every setting's place, name, hint and search words; `settings_spec.SPEC` what it may hold. A setting without exactly one place stops the app at start. Rarely changed numbers are under "Fine-tuning". The search filters rows over all sections and the found ones can be changed there. `/setup` and `/preferences` forward, old #tabs still work.
**Several songs:** the prediction stays after the song is found (D58), with three switches: `predict_several` (new items), `ms_auto_run` (the full run by itself), `ms_screen_enabled` (older items). No front/back and no "no model" setting: in front it saves about one Shazam call and can leave an item without a song.

## D61. Looking again never repeats itself, and rejecting leads somewhere (2026-12-25)
**Context:** "Try again, harder" did the same steps once more by effort level, Re-detect asked an AI that was off, a rejected song could come back, and "85% sure" was made up.
**Decision:** `resolve/again.py`. The record (`item_steps`) says what was tried; `links.look_again` marks an item for the worker and is the one way past the "never resolve an item that has songs" guard. Rejected songs are ruled out for that item only, read from the rejected songs themselves, so Restore undoes it. What a rejection leads to comes from the tag's fixed meaning (`rejection_tags.means`, `resolve/why.py`, chosen on Tags), not from its name.
**How sure:** `app/sure.py`: one word per song, % = (right + start x 10) / (decided + 10) from the owner's decisions. Songs from before have no number.
**Gone:** effort levels in the Manual bin (`resolution_exhausted` is no longer set), Re-detect, believing a caption without the sound, made-up "original" songs next to a remix (the 23 existing ones stay).
**Not chosen:** retrying all ~1,000 old items at once: a reel takes about a minute and is a request to Instagram, so the button takes `retry_batch` (25) at a time.

## D62. Show the song that was found, not the text that was searched (2026-12-26)
**Context:** Review's big "Detected song" was the search text (a Shazam answer, a label, a video title), while the video under it could be another song.
**Decision:** `songs.yt_title/yt_artist` keep what YouTube calls the chosen video; `Song.name/by` (SQL: `SONG_NAME/SONG_BY`) is what people see everywhere, `title/artist` stay the search text, shown as "Searched for". Older songs get their name from the match, a playlist, then YouTube oEmbed: in Review at once, the rest `names_per_min` in the worker. "different name" is a hint only: a third of right songs are written differently.
**Only the search was wrong:** tag meaning `bad_match`: the name is kept, only that video is ruled out, `look_again="search"` looks further (`search_wide`), compares up to `redo_try_songs` by sound, and never listens again. The first search also looks further when none of its 5 results fits by name (the right one was number 11 for the example).
**Later the same day:** the first 5 became the setting `search_first`; `match.look_up` is the one normal search (reels and Shorts had missed the wider look); the wider look asks in both word orders, because YouTube Music's list changes from call to call. Measured on 60 songs: for the first 5 the order makes no difference (50 of 60 each), so that stays artist first.

## D63. One progress for the song finder, for every kind of item (2026-12-26)
**Context:** Settings had "Reels so far" (Instagram only, in the old finder's words) and "Songs so far" (YouTube Music matching, since step 3 part of the same go). With 1,436 items waiting it showed 963, and a queue that stood still (B40) looked like work.
**Decision:** `resolve/progress.py`: counts of every kind from the database (found / no song / couldn't open / waiting), polled at `/settings/finder-progress`, plus an in-memory "now" (item + step) that only the pass's own thread writes, since the same steps also run for buttons. `runner.due()` is the one definition of what the next pass can take.
**Standing still** = items are due but nothing came to an end for `stuck_min` minutes (setting, 10, 0 = never), shown there and on the Dashboard. Items waiting for a set time (no internet, a site that objects) aren't due: that shows as "Waiting on purpose". A crashed item is no sign of life. The multi-song finder keeps its own progress.

## D64. Mix labels, one "How sure" filter, finished runs, labelling goals (2026-12-26)
**Mix labels:** a reel's sound can be put together from several songs. Instagram then leaves `music_info` empty and lists them in `original_sound_info.audio_parts` (title, artist, where in the reel), which was read as "no label". `labels._mix` takes the `licensed_music` parts (a song that comes back counts once; one part = a normal label). Two or more: all of them become the item's songs (method `mix`), with no download and no Shazam, matched on YouTube Music by name, "Song label only" in How sure. Looking again does listen, since a creator can use music Instagram doesn't list. 1 of 153 saved answers was one.
**Read before that:** `look_again="mix"` only reads the label once more (`runner._check_mix`): a mix adds the songs the item doesn't have and wasn't rejected for, anything else leaves the item as it was. `metadata_json.mix` = [] means checked. Queued by `scripts/check_mixes.py`, no button: it's needed once.
**One filter:** "YouTube Music match" (is the video that song) and "How sure" (is it the item's song, and the video) shared their words but not their numbers. Only "How sure" is left, plus "You picked it", "From the multi-song finder" and "Not on YouTube Music". Old links and saved pools with `match=` are translated in `filters.parse`.
**Finished runs:** `review.decided` counts an item's songs; a run's page says "Already done: 1 added, ..." instead of "Review this item", or "Review the N left".
**Labelling goals:** `detector/goals.py`: a goal is only a name for a set of picks (`LabelFilter`). The picks stay the one thing stored, so a changed pick shows as "Own picks" and never hides behind a goal. Own goals: setting `label_goals`.
  - "Titles and captions" sorts by the text model's own doubt, which wasn't kept: new column `detector_scores.p_text`. A "has a caption" filter was dropped: the model reads the title too, and every scored video has one or the other.
  - "No music" takes 10 to 90% talk, not "most talk first": a video that is all talk has no song to mark, so it can't be saved.
