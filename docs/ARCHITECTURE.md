# ARCHITECTURE

_How the system works, end to end. Read this to understand the machine._
_Last updated: 2026-12-26 (mix labels and labelling goals D64; finder record, waiting and retries D55; earlier: Review odds multiply D51, Quick add D50; earlier: UI rebuild D44, review pool D45, routes split D46)._

---

## 1. Big picture

```
  IMPORT                RESOLVE                 MATCH                    REVIEW
 (parsers)           (worker, tiers)        (YT Music dedup)          (human loop)
 source files  ->  raw_mentions  ->  links  ->  songs  ->  song_playlists  -> playlists
                                        \                    ^
                                         \-- multisong runs -/  (deliberate, per link)
```

Two "engines" run against one SQLite DB:

1. **The web app** (FastAPI/Uvicorn; `app/main.py` = startup, middleware, mounts; every route in `app/web/routes/*.py`, one module per area, D46) — synchronous request/response, server-rendered Jinja, form-POST mutations that redirect back. This is what the user drives.
2. **A single background daemon-thread worker** (`app/workers.py`) — resolves pending links and matches songs to YouTube Music, continuously, in batches. No external broker; it's just a thread with its own DB sessions.

Everything is deliberately **plain Python** — no build step, no task queue, no JS framework — so every step is traceable and the whole thing is one process.

**Front end (D44, rebuilt 2026-12-12/13):** Jinja templates with no inline CSS/JS. Styling = `app/web/static/css/{themes,base,components}.css` (themes = Tomato/Lime × light/dark colour variables plus the owner's custom colours from Settings; all sizes in rem; root font `clamp(14px, 0.88vw + 4px, 23px)` so big screens scale; under 980px wide the side menu becomes a top bar). JS = `app/web/static/js/*.js` (one file per shared part: `ui.js` popovers / copy / background posts, `settings.js`, `yt-player.js`, `audio-player.js`, `wave-timeline.js`) + `static/js/pages/<page>.js`, each `// @ts-check`; data handed over in a `<script type="application/json">`. Shared markup = macros in `templates/_ui/`. `app/web/nav.py` builds the side menu + counts and the theme for `base.html` (`ui_frame`).

---

## 2. Process & runtime model

- One OS process runs Uvicorn serving `app.main:app` on port 8077 (launched windowless via `run_server.py` under `pythonw.exe`).
- On startup (`@app.on_event("startup")`): `init_db()` (create tables + run `_MIGRATIONS` + seed settings/sources + backfill), conditionally start Ollama (only if `llm_mode` is local/auto), and `workers.start()` (spawns the daemon thread).
- The **worker loop** (`workers._loop`) calls `run_one_pass()` every ~2s (idles ~4× longer if a pass did no work). Each pass: resolve a batch → expand remix "original" siblings → match a batch → record status.
- `run_server.py` redirects `sys.stdout/stderr` to `data/server.log` BEFORE importing uvicorn, because `pythonw` has no console and uvicorn's logging crashes on `None` streams.

---

## 3. Request flow (typical mutation)

1. Browser POSTs a plain HTML form (e.g. `/review/add`, `/review/resolve`).
2. The route opens a DB session via `with get_session() as s:` (a `sessionmaker` with **`autoflush=False, expire_on_commit=False`**).
3. It calls into a **service module** (`app/review.py`, `app/ytmusic/*`, `app/resolve/*`, `app/ingest/*`) — routes stay thin, state transitions live in services.
4. It commits, then returns a **303 redirect** back to a page (often with `?msg=` / `?err=`). The other JSON endpoints are for polling (progress bars, live search, Review's pool count).
   - **No-reload variant (D44):** when the page sends the same form by `fetch` with `X-Requested-With: fetch` (`ui.js` `post()` / `<form data-inline>`), the route answers JSON instead (`shared._inline(request)`: `{ok, error?, undo?}`). Used for bin Remove/Restore (with Undo), Review's Rabbit hole, item tags and note — so nothing the user ticked on the page is lost.
   - **Settings save one at a time:** a field with `data-setting` → `settings.js` → `POST /settings/set` (key, value) → `settings_spec.save` checks it against `SPEC` (choice / number range / whole / text length) before `set_setting`. Settings have no Save button.
5. Long/slow work (playlist cache refresh, multi-song run, source import resolution) is kicked to a **background thread**; the page shows a **progress bar that polls a JSON endpoint**.

Static mounts: `/msfiles` (multi-song artifacts), `/detfiles` (labelling audio), `/guide` (the system guide in `docs/guide/`, D32).

---

## 4. Data flow: ingest → link

`app/ingest/runner.py::import_source`:
1. Pick the parser by `source.kind` (`line`/`iphone`/`obsidian`).
2. For each `ParsedMention` the parser yields: compute `content_hash = sha256(f"{source.id}|{occurrence_key}|{raw_text}")`.
   - **Keyed by source ID, not path** → moving/renaming a source file never breaks dedup.
   - `occurrence_key`: LINE uses `timestamp#dupidx`; iphone/obsidian use **`text#dupidx`** (content-based) so inserting new lines mid-file doesn't shift existing items' identities.
3. Skip if the hash already exists (idempotent). Else `record_mention`: `normalize_item(raw_text)` → get-or-create `Link` by `dedup_key`, `times_mentioned += weight` (1 for a file line), merge the note, create a `RawMention`.
4. New links start `fetch_status = "pending"`.

**Quick add** (D50, `app/quick_add.py`): typed lines go through the same `record_mention` under a built-in source (kind `quick`, no file, skipped by `import_all`), keyed `<UTC time>#<line>` so every add counts as a send; "Want" sets the entry's `weight` (1–10).

After import, `workers.kick()` runs one resolve+match pass immediately (and the always-on loop also picks up pending links). **No playlist re-cache or re-match is needed for new source items** — those concern the user's playlists, not sources.

---

## 5. Data flow: resolve (link → songs)

`app/resolve/runner.py`:
- `resolve_pending(s, limit, include_retryable=False)` selects links `fetch_status='pending'` (or also `needs_manual`/`failed` when retrying), and for each calls `resolve_link`, committing **per link** (so a slow IG resolve doesn't hold the write lock).
- `resolve_link(s, link)`:
  1. **Idempotency guard (top):** if the link already has any `LinkSong` (queried fresh), return `"fetched"` WITHOUT resolving again. Prevents duplicate detections from concurrent passes.
  2. Classify (music vs tip). Tips → `not_music`.
  3. `_dispatch` to the per-kind resolver at max tier: `youtube`/`spotify`/`text` (pure-code first), `instagram` (Shazam fingerprint on downloaded audio). Returns a `ResolveOutcome{status, tier_used, songs, metadata}`.
  4. `RESOLVED` + songs → `fetch_status='fetched'`, create `Song`(status='resolved') + `LinkSong` per candidate.
  5. `is_multi_song` metadata (compilation, no chapters) → optional LLM multi-song extraction.
  6. Else `needs_manual` (retryable at higher effort) or, once top tier tried, `resolution_exhausted=True`.

**Record, waiting, retries (D55):** `runner._settle` writes `outcome.steps` to `item_steps`, stores the reason and sets `retry_at`. WAITING stays `pending` until then; FAILED shows in Manual and is picked up again by `resolve_pending` when due. A kept sound plus known metadata means no second download.

**Effort tiers** (`app/db/models.py`): `TIER_PURE=0` (oEmbed/title/chapters/search), `TIER_LOCAL=1` (local LLM + Shazam), `TIER_API=2` (API LLM + web search).

---

**Labels with a mix of songs (D64):** `labels._mix` → `got["mix"]` → `instagram.resolve` returns them all (method `mix`), kept in `metadata_json.mix`, listed by `labels.view`.
**Song labels (D57, `app/resolve/labels.py`):** `instagram(url)` reads Instagram's internal media info (paced, quiet for an hour after an objection), `youtube_short(id)` the public Shorts page. Photo post: label = answer + `post_clip` kept as its sound. Reel: label remembered, used after Shazam. Short: label before the title, sound kept. Shown on Review through `labels.view`; `look_up` reads one item's label on request.

**Listening (D58, `app/resolve/listen.py`):** `find()` proves a guess (label, full video's title) by sound, else asks Shazam in up to 10 places, then checks the uncovered part for a second song. The finished YouTube Music pick travels in `SongCandidate.pick` and is written by `match.store`. After each item `runner._several` writes down the detector's prediction.

## 6. Data flow: match to YouTube Music (`app/ytmusic/match.py`)

- `match_pending(s, limit=10)` picks resolved songs with no `ytmusic_video_id` (newest first, not before `match_retry_at`), runs `match_song`, commits per song; not found -> `status='unmatched'`.
- `match_song(s, song)` -> matched / unmatched / waiting / gone (D56):
  1. If no videoId: **search** (`ytmusic_search.search_top`, no login, songs first; then without brackets/feat.; then regular YouTube). A search that breaks -> waiting (B43). LLM query cleanup only if enabled and nothing was found. Then `pick()`: results whose name fits go first (`names.fits`), up to 3 are downloaded and compared with the item's kept sound (`soundcheck`). All slow work happens before anything is written; the song's status is read again after it. Stores `match_word` + `match_json` and an `item_steps` row.
  2. **Dedup:** `client.playlists_containing_song(s, song)` → selected playlists that already contain it (by exact videoId always; by normalized `title|artist` key when `dedup_match_mode='videoid_name'`). Create `already_present` `SongPlaylist` rows.
- `recheck_duplicates(s)` re-flags all matched songs against the current cache (videoId + optional name). Runs after a cache refresh.

---

## 7. YouTube Music backends & auth

`app/ytmusic/client.py` picks a backend from the `ytm_auth_mode` setting and caches it (`get_backend()`, rebuilt when mode changes; `reset_client()` drops it + clears the health cache).

- **hybrid** (default, working): unauthenticated search + **Data API v3** for playlist read/add.
- **oauth**: Data API for everything.
- **cookie_manual / cookie_auto**: `ytmusicapi` with browser cookies (fragile; SIDTS cookies rotate — do NOT strip them).

**Data API details** (`app/ytmusic/backends/dataapi.py`):
- Auth = a refresh token in `dataapi_token.json` (device-flow, from `oauth_client.json`'s `youtube` scope). Access token auto-renews; the **refresh token itself expires ~7 days** (Google "testing" status).
- `_do(build_request)` executes any API call and, on a **transient network/SSL error** (`is_transient_net_error`: ssl.SSLError/ConnectionError/TimeoutError/RemoteDisconnected/gaierror + message needles), drops the stale connection (`self._yt=None`) and **retries once**. Used by `health_check`, list playlists, list tracks, add. This makes the app **self-heal after the laptop sleeps** (the persistent HTTPS connection dies silently → EOF on reuse).
- Quota: search=0 (unauth), playlist list=1u/page, add=50u. ~200u/day for adds; fine.

**Connection health** (`client.connection_health()`): does a tiny real call, cached 60s on success (failures not cached). Returns `{ok, detail, transient}`. `_classify_error`: `auth` (invalid_grant → reconnect), `unconfigured`, `network` (transient → soft note, NO reconnect), `other`. **`is_configured()`/`is_ready()` only check the token FILE EXISTS — they do NOT prove the connection works; use `connection_health()` for truth.**

**In-app re-auth** (`app/ytmusic/oauth_setup.py`): `start()` → device code (URL + user code), `poll()` → writes `dataapi_token.json` on approval + `reset_client()`. Routes `POST /settings/oauth/start`, `GET /settings/oauth/poll`. `scripts/setup_dataapi.py` is the CLI equivalent (run with `PYTHONPATH=<projectroot>`).

---

## 8. Worker system, concurrency & synchronization

- **One** worker thread (`workers.start()` guards against double-start).
- **`_pass_lock` (threading.Lock, non-blocking):** only ONE resolution pass may run at a time. `run_one_pass()` acquires it (skips if held). `workers.run_exclusive(fn)` wraps manual triggers (`/resolve-now`, `/manual/retry`) with the same lock. `workers.kick()` runs a one-off pass in a thread (used after source imports).
  - **Why:** without it, `kick()` and the loop could resolve the SAME pending links simultaneously and each create a duplicate `Song` (see BUG_HISTORY §"duplicate songs").
- **Belt-and-suspenders:** the `resolve_link` idempotency guard (already-has-songs → skip) catches any residual race.
- **SQLite write serialization:** WAL mode + `busy_timeout=30000` + `synchronous=NORMAL`; the resolve/match loops **commit per item** so slow IO (IG download/Shazam) never holds the write lock for a whole batch (that caused "database is locked" 500s).
- **`autoflush=False`:** queries do NOT auto-flush pending writes. So when correctness depends on seeing a just-added row (e.g. `already_present` created moments ago), the code **explicitly `s.flush()` and queries** rather than reading the ORM relationship (see BUG_HISTORY §"duplicate SongPlaylist crash").

---

## 9. Background tasks & progress bars (the pattern)

Long work runs in a daemon thread and reports progress into a module-level dict; the page polls a JSON endpoint and renders bars. Instances:

- **Playlist cache refresh** (`workers.refresh_selected_async(verify=False)`): refresh each selected playlist's `playlist_track_cache` (with per-playlist progress), then `recheck_duplicates` + `bootstrap_suggestions`; optional `verify_added_songs`. State in `workers._cache_progress` (`{active, items[], error, verify}`), polled at `/settings/cache-progress`. Skips the dedup/learn passes and surfaces a friendly error if refresh failed (e.g. auth dead) — never claims success on stale data.
- **Multi-song run** (`multisong.pipeline.start`): `_PROGRESS[run_id]` + `MultiSongRun.progress_json`, polled at `/multisong/progress`. The list page shows a per-run bar and swaps to "inspect" when done.
- **Song finder** (D63): counts from the database + `resolve/progress._now` (item and step, written only by the pass's thread), polled at `/settings/finder-progress`; `overview()` also feeds the Dashboard's "standing still" warning.
- **Add in flight** (`review._OPS`, D27): the form posts an `op_id`, the route runs in a threadpool, the page polls `/review/op-progress?op=` while the POST is still open. The one case where progress belongs to a request rather than a background thread.
- **Detector retrain**: a subprocess in `.venv-train` (so a crash can't take the server, B19), its log polled at `/train/job-progress`. With no flags it repeats the live model: the network recipe from `meta.json` `train_options` (fallback: the live `metrics.json` `options`; `--fresh-recipe` = the flag defaults) and the verdict kind from `meta.json` `stack` (D38, D40).
- **Detector screener** (`detector/screener.py`): its own daemon thread, one video every `ms_screen_gap_s`, started at app startup. No model = does nothing.

---

## 10. The review loop (picker → card → decision)

**Picker** (`app/picker.py`): `candidate_links` = links `fetch_status='fetched'`, not snoozed, that still have a **pending song** (`_pending_song_exists_for_link`: a `status='resolved'` song with a `ytmusic_video_id` and NO `SongPlaylist` in `_DECIDED = (added, auto_added, rejected, confirmed)`; in `already_in_behavior='skip'` mode, `already_present` also counts as decided). The odds come from **`pool_pick_info`** (the single source of truth, also used by the dashboard and the guide's simulator). **Default model since D51 (`pick_model = multiply`, `multiply_odds`):** each item's weight = `(1 + (dup-1)*pick_dup_bonus) * (pick_already_in_factor if already_in else 1) * R^position * sends^pick_send_power`, chance = weight / sum; position −1 newest .. +1 oldest by first-sent time (`pick_age_by`: time | order, `age_position`), R = 30^|pick_age_bias| (`age_ratio`). **Old model (`tiers`):** items are grouped into `times_mentioned` **tiers** weighted geometrically by `(1-picker_stepdown)` (descending), and each tier's share is split by a per-item **weight** = `(1 + (dup-1)*pick_dup_bonus) * (pick_already_in_factor if already_in else 1)` — where `dup` = how many pool items resolve to the same song (by videoId, undecided only) and `already_in` = its song is already in a selected playlist. Finally `apply_age_bias` mixes in an age-weighted draw (`pick_age_bias`; item dates from `app/item_dates.py`, D30). `pick_next` does one weighted `random.choices` over the resulting per-item probability. (D20; the removed `picker_top_chance` was a no-op.)

**Card** (`review.build_card`): shows songs that are `status='resolved'` + matched; respects `already_in_behavior` (confirm=show marked; skip=hide `already_present`). Sorts detected before original (remix).

**Pool (D45, `app/review_pool.py`):** `/review?…` query params become a pool — bins (`manual`, `do_later`, `rabbit_hole`), the Explore filters (`analytics._filter_conditions`: first-sent dates, times sent), kind families, sources, item tags (match ANY), `order` (`random` = the picker odds above incl. `pick_age_bias`; `oldest`/`newest`). No params = everything (the classic picker). The pool rides on every Review form as a hidden `pool` field (replacing `source_id`; `?source_id=N` still works), and `_review_url` keeps only known keys so redirects stay on `/review`. Bin pools ignore snooze but serve un-snoozed items first, then the soonest-ending snooze, so Skip walks the bin. Manual-bin items (no songs) open in the multi form (`force`). `/review/pool-count` feeds the chooser's live count.

**Decision routes** (in `app/web/routes/review.py`, service in `app/review.py`):
- **Single-song item** (`card.songs` length == 1, unless `force_multi`): the **original UI** — per-song `/review/add` (checkboxes, auto-advance) + `/review/reject` (tags+note, auto-advance) + a live-search "replace this detection" (`/review/manual-replace`).
- **Multi-song item** (length != 1): one big form → `/review/resolve` → `review.resolve_item`. Per-song `add_<sid>` (playlists), `reject_<sid>` (DISCARD that one detection → `status='discarded'`, item stays), `confirm_<sid>`, `note_<sid>`; plus `item_note` and manual live-searched songs (`m_indices`, `m_vid/title/artist/add_<i>`). One "Confirm & next"; a separate "Reject whole item" (`/review/reject-item` → for multisong-derived items, `pipeline.revert_to_rejected`, else reject all shown).
- **"Already saved" is one state on the page (B32):** `build_card`'s `saved_in` = playlists with `already_present` (sync found it) or `added`/`auto_added`/`confirmed` (done through the app). Both layouts show one "✓ Already saved in" line; a song with any `saved_in` may be submitted with nothing ticked (= confirm; server check `review.is_saved_somewhere`). Done playlists are still left out of the checkboxes.
- Shared: bin (rabbit_hole/do_later, non-terminal toggle), skip (snooze), do-later (snooze+bin), ignore (permanent, restorable).
- **Do-later closes itself (B31):** every decision route (`/review/add` incl. like, `/review/reject`, `/review/resolve`, `/review/reject-item`, `/review/ignore`) ends with `review.close_do_later_if_done(s, link_id)`: after a flush, if `review.still_in_review` (the picker's own rule: fetched + a pending song under `already_in_behavior`) is false, the link's open `do_later` bins get `status='done'` — since D48 only when `review.do_later_state` is `saved` (a non-rejected song from it in a playlist, nothing left to decide) or `ignored`; rejecting every guess keeps it open (Do later page: Restore & review). Done after a decision only, never as a sweep (the labelling page files items too, possibly to add songs the detector missed). Rabbit-hole bins are never closed automatically.

**Likes:** the page loads without asking YouTube (B17), then `POST /review/like-check` calls `videos.getRating` for its videoIds. A liked song gets an `already_present` row on the `LM` stand-in playlist (D23), and the page swaps the button for "already liked". An add to `LM` that fails is reported like any other (D10).

**KEY invariant:** adding does **not** change `Song.status` (stays `resolved`); the decision lives on `SongPlaylist.status`. The picker's `_DECIDED` set is what removes an item from the queue.

**Adds only count if real:** `review.add_song_to_playlists` only writes the `SongPlaylist('added')` + cache row + history **when the live YT add returns success**. On failure it records nothing (song stays in review) and returns `{ok, added, failed}`; routes redirect with `?err=addfail`. The review page disables add controls when `connection_health().ok` is false.

---

## 11. Dedup ("already have") logic

- `playlist_track_cache` mirrors real playlist contents (refreshed from YT). Each row has `norm_key = names.clean(title)|names.clean(first artist)` (indexed; every script kept, remade once when `norm_key_version` changes).
- `client.playlists_containing_song(s, song)`: exact videoId always; norm_key only when `dedup_match_mode='videoid_name'`.
- **Cross-language caveat:** a track cached under its Japanese title won't name-match an English detection — those dedup by **videoId** (search reliably returns the same videoId).
- `add_song_to_playlists` writes a cache row on a successful add so a later duplicate is caught without a full re-cache. It also immediately flags the just-added track's still-pending **twins** (other resolved songs, same videoId — plus norm_key in `videoid_name` mode) as `already_present` in the added playlists (`review._flag_added_twins`), so a song saved multiple times in the backlog doesn't linger in review until a manual refresh (B18).
- **Repair:** `review.verify_added_songs(s)` (after a fresh refresh) checks every `added/auto_added/confirmed` `SongPlaylist` is REALLY in the fresh cache; deletes phantom rows so the song returns to review. Leaves `already_present` alone (a name-match could otherwise cause a duplicate re-add).

---

## 12. Multi-song detection pipeline (`app/multisong/`)

Started three ways: by the user from the Rejected page on items tagged "multiple not just one", by the user from review ("🔍 Find all songs", when the detector flags an item), or by the screener (`auto=True`). Plain Python (NOT LangGraph) so every step is recorded.

`pipeline.start(link_id)`:
1. Delete any prior run for the link (+ its `data/multisong/<id>/` artifacts) — **one run per link**.
2. Unless `auto`, supersede the link's currently-`rejected` original detection (`status='superseded'`) so it leaves the Rejected page. Compute `keep_live`: does a resolved, non-multisong song exist?
3. Create `MultiSongRun(status='running')`, spawn a thread → `_run_core`.

`_run_core` (records everything into `trace_json`, updates `progress_json`):
- **download** (yt-dlp, IG cookies; keeps video + extracts mp3) → also captures title/caption/uploader as evidence meta.
- **comments** — `tools.fetch_comments` calls the owner's **comment-tree** package ([CommentTree-Fetcher](https://github.com/anakom-suvonvorn/CommentTree-Fetcher), installed by `requirements.txt` pinned to a commit; the owner's venv has it editable from their local copy; D52): a tree with per-parent widths from settings `ms_comment_levels` / `ms_comment_sort` (YT via yt-dlp, 3 levels; IG via its web API + `instagram_cookies.txt`, 2 levels; one-day cache). The step's output keeps `tree` (the whole Thread JSON) and `text` (indented lines within `ms_comment_chars`) next to the flat `comments` list old runs had. Package missing or a bug in it → the old code (`_fetch_comments_old`) runs and `tool_error` says why; a clear platform answer (blocked, cookies, comments off) is recorded as `error` without retrying.
- **OCR** — `media.extract_frames` (ffmpeg `fps=N`, cap `ms_ocr_max_frames`; if more frames than cap, evenly sample down across the WHOLE video) → `tools.ocr_frames` (RapidOCR) → `tools.ocr_by_frame` = raw per-frame `{frame_i: text}` fed to the LLM (no grouping/stripping — the LLM decides).
- **Shazam** — first, if the video has marked parts and `ms_use_marks` is on (any mode): `_marks_shazam` (D49: `signals.marks_plan`, one song at a time, clips inside the part via `signals.part_clip` + `media.cut_audio_clips`; trace mode `marks`). Otherwise `ms_shazam_mode=smart` (default): `_smart_shazam` (clips inside the part when `ms_clip_in_part`) asks the detector for cuts and `gaps.find_gaps` for no-music ranges (silence, plus the gap model once trained; off with `ms_gap_skip`), makes segments that leave those ranges out (`signals.plan_segments`), probes one window per segment and retries up to 3 positions where nothing hit. If that recognises nothing, or there's no model, or mode is `exhaustive`: for EACH configured `(window, stride)` pass (`ms_shazam_windows` JSON), cut overlapping clips (`media.cut_audio_windows`, unique `prefix` per pass) → `tools.shazam_windows` → distinct songs. The trace's `mode` says which happened (`marks`, `smart`, `<mode>+fallback`, `exhaustive`).
- **final combine** — `llm_combine.combine(evidence)` — ONE LLM pass over {meta, comments (the indented tree text, else 25 flat texts), ocr(per-frame), shazam}. Prefers Claude API, falls back to local Ollama, then raw Shazam hits. Prompt: treat OCR titles as first-class evidence, only report evidence-backed songs, ignore UI/date/view-count noise.
- **auto guard** (automatic runs only) — `_held_back`: Shazam hit rate under `ms_auto_min_hit_rate`, or fewer than 2 different songs heard, means nothing is applied; `result_json.held = true`, recorded as an `auto_guard` step. Review keeps offering "Find all songs anyway". (B24/D24)
- **persist** — `keep_live`: found <=1 changes nothing; otherwise `_add_new_songs` adds next to the original (deduped by title + videoId, replaces only an earlier run's songs). Not `keep_live`: `_persist_songs` supersedes prior songs on the link, creates `Song(resolution_method='multisong')` per result, matches synchronously.

When the thread ends (success or failure), `_drop_run_video` deletes the run's `media.mp4` (only OCR read it; a re-run downloads afresh); `media.mp3`, `frames/` and `windows/` stay.

Debug screen `/multisong/<id>` renders the full trace: per-frame OCR + images (served from `/msfiles` StaticFiles), per-window Shazam result + playable clip, the exact LLM prompt/output/model. "Back to rejected" (`/multisong/revert`) discards the run and restores the original rejected entry (keeps songs the user actually added).

### The detector (`app/multisong/detector/`)

Design and results: `docs/MULTISONG_DETECTOR.md`. Flow: `features` (ffmpeg → 16 kHz log-mel, shared with training) → `model.predict_mel` (ONNX on CPU, reloaded when `detector.onnx`'s file time changes; the verdict `model.verdict` is an LR or MLP from `meta.json`'s `stack`, over `signals.stack_features` + optionally the caption model's logit (`caption.logit(text)`, e5 int8 ONNX + LR; its training mean if not installed) + `signals.length_features`; returns `p_multi`, `cuts`, `probe_cuts`, `caption_logit`) → `service.score_link` (fetch or reuse audio, write `detector_scores`). The screener loop calls that for the next unscored video (most-sent first), then `_auto_run_next` starts the highest-scoring flagged video that hasn't been run, within the daily cap. The labelling queue is `service.label_queue(s, LabelFilter)`: candidates = scored ∪ harvested (manifest) ∪ labelled, minus "can't tell"; filters on label state, `audio_facts` (length, talk), `p_multi` vs the live threshold and known-multi; one sort key; skipped-for-now ones last (D37). `service.hint_for_link` feeds the review banner: shown if flagged and no run has handled it (a held run hasn't).

---

## 13. LLM layer (`app/llm/`)

- `resolver.llm_resolve(s, task, payload, difficulty)` routes pure/local/api/auto, caches in `llm_cache` (with `input_json`).
- `prompts.py` — tasks: `clean_query`, `multi_song`, `classify_music`, `songs_from_evidence`. Strict-JSON prompts so a small local model parses reliably.
- `local_ollama.py` — POST `/api/chat`, `format=json`; auto-starts `ollama serve`. `api_anthropic.py` — Claude via the `anthropic` SDK.
- **Global `llm_mode='pure_only'`** (paused). The multi-song `llm_combine` runs the LLM **directly** regardless of the global mode, because it's a deliberate, user-triggered action.

---

## 14. Lifecycle of important objects

- **Link:** created pending → resolved (fetched, has songs) | needs_manual (retryable) | failed (transient) | not_music | ignored. Snooze temporarily hides it from the picker.
- **Song:** created `resolved` (or `unmatched` if no YT match). Decisions are on `SongPlaylist`, not here. Can become `rejected` (user), `discarded` (multi per-song discard), `superseded` (replaced by a newer detection / multi-song run).
- **SongPlaylist:** `suggested` → `added`/`auto_added` (real add) | `already_present` → `confirmed` | `rejected`. `_DECIDED` states remove the song from review.
- **MultiSongRun:** exactly one per link; running → done/failed; replaced on re-run.

---

## 15. Database relationships (ER summary)

```
source_files 1─┬─* raw_mentions *─┬─1 links 1─┬─* link_songs *─┬─1 songs 1─* song_playlists *─┬─1 playlists
               │                  │           │                │                              │
               │                  └───────────┘                │        playlist_track_cache *─┘ (by video_id/norm_key)
               │                                               └─* song_rejection_tags *─1 rejection_tags
links 1─* bins ; links 1─* multisong_runs ; songs 1─* add_history *─1 playlists
suggestion_stats *─1 playlists ; settings (standalone k/v) ; llm_cache (standalone)
```

Full column detail: `app/db/models.py`. Browse live data with `Open DB Studio.bat`.
