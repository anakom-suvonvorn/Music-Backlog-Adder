# PROJECT_STATE

_Current state of the Music Backlog Adder. Update when features land or the roadmap shifts._
_Last updated: 2026-12-26 (mix labels and labelling goals D64; finder record + kept sound D55; earlier: item numbers + #search; Quick add D50, Review odds multiply D51)._

---

## 1. Purpose

A **local, single-user web app** that helps the owner clear a massive personal music backlog.
Over years they saved songs in three messy places, in many formats:

- **LINE self-chat** — mostly Instagram reels (the audio is the song; the caption is usually empty), some YouTube/Spotify links and plain text. Re-sending the same thing = "I want this more".
- **iPhone notes** — plain text, one item per line (song names / "Title Artist" / lyric fragments, mixed Thai + English).
- **Obsidian note** — markdown: `[title](url)` links, bare URLs (sometimes with a trailing comment), and plain-text song names.

The app: **ingest all sources → dedupe → resolve each item to an actual song (pure-code first, LLM only when needed) → match against the user's existing YouTube Music playlists to avoid re-adding duplicates → a fast review-and-add loop → persist everything in a database.** Design priorities, in order: **stay cheap (minimal LLM/API), stay durable, stay flexible/modular, keep every decision inspectable.**

The generic skeleton (`source → mention → link → resolved item → action`) is intentionally reusable for other "backlog → do something" projects.

---

## 2. Tech stack

- **Python 3.12**, **FastAPI + Uvicorn**, **SQLAlchemy 2.0** ORM over **SQLite** (WAL mode).
- **Jinja2** server-rendered templates, **plain HTML + vanilla JS** (NO build step, NO React/htmx). Mutations are plain form POSTs that redirect back; a few also answer JSON when sent in the background (no-reload buttons). Since the D44 rebuild: CSS in 3 static files (4 themes + custom colours, rem sizes), one JS file per shared part / page (`// @ts-check`), no inline style/script.
- **Background daemon thread** worker (no external broker/queue).
- External libs: `ytmusicapi` (unofficial YT Music, used unauthenticated for search), `yt-dlp` (universal fetch: audio, comments, frames, YouTube search), `shazamio` (audio fingerprint), `google-api-python-client` + `google-auth-oauthlib` (official YouTube Data API v3), `rapidocr-onnxruntime` (on-screen text), `ffmpeg` (frame/audio extraction), `Ollama` (local LLM), `anthropic` (Claude API).
- **DB browser:** Drizzle Studio (Node: `drizzle-kit` + `drizzle-orm` + `better-sqlite3`) — read/write GUI over the SQLite file.

---

## 3. How to run

- **`Start Music Backlog Adder.bat`** (double-click) — starts the server **windowless** via `run_server.py` (`.venv\Scripts\pythonw.exe`) if not already up, then opens `http://localhost:8077`. If already running, just opens the browser.
- **Stop:** Settings page → **🛑 Stop the app** (`POST /settings/stop-server` → `os._exit(0)`). There is no terminal to Ctrl-C.
- **`Stop Music Backlog Adder.bat`** — for when that page can't be reached: `scripts/stop_app.ps1` ends whatever Python listens on 8077 and this folder's `run_server.py`, even if stuck without its port. Leaves the preview (8079) and other programs alone.
- **`Open DB Studio.bat`** — launches Drizzle Studio (`npx drizzle-kit studio`, port 4983) and opens `local.drizzle.studio`.
- Dev/manual: `.venv\Scripts\python.exe -m uvicorn app.main:app --port 8077`, or `python manage.py {init|import|resolve N|stats|ytmusic-test}`.
- **The server MUST run from `.venv`** (system Python lacks fastapi). No `--reload` in production launch, so restart after `app/` or template changes when testing via uvicorn directly (Jinja templates re-read per request, but Python code does not).

---

## 4. Completed features

**UI rebuild (D44–D46, 2026-12-12/13)** — every page rebuilt to the approved Figma design (file `mtZNsnFoRuCnoHMGYUnEz1`, page "Step 2: site look"): grouped side menu with counts (top bar under 980px), Tomato/Lime themes light/dark + own colours (**Settings** page, which also holds the behaviour settings moved out of Setup), Setup in tabs, every setting saves as it changes (`settings_spec.py` + `/settings/set`). **Review**: two columns, choose what to review (bins / filters / item tags / order, D45), songs play in the page (`<yt-player>`), Rabbit hole / item tags / note without reload, Reject and Search panels open in place, "found in the video, not on YouTube Music" card. **Dashboard**: grouped numbers, Explore with filter boxes + a "still waiting" count linking into Review, pick-odds chart. Bins: "Review these N", Undo instead of reload. Routes split into `app/web/routes/` (D46).

**Ingest & dedup**
- Parsers for LINE / iPhone / Obsidian (`app/ingest/`). Idempotent re-import (content-hash keyed by **source id**, so files can move/rename and be replaced with a superset without duplicating; note items keyed by **content** so mid-file insertions don't duplicate).
- Normalization → `links` deduped by `dedup_key`, with `times_mentioned` send-count aggregation.
- **Source management UI** (Settings → Your files): update a source with a newer file, or add a new source (name + type + file). Files live in `data/sources/`.

**Resolution (item → song)**
- Tiered ladder: **0** pure code (oEmbed / title parse / chapters / YT Music search), **1** local LLM + audio fingerprint (Shazam), **2** API LLM + web search.
- Per-kind resolvers: `youtube`, `spotify`, `text`, `instagram` (IG reels resolved by **Shazam fingerprint** on the downloaded audio; needs IG cookies).
- Background worker resolves pending links; escalating retry via the manual bin.
- Multi-song compilations (no chapters) → optional LLM extraction of the song list.

**YouTube Music matching & dedup**
- Pluggable backends (`app/ytmusic/backends/`): `hybrid` (default, working), `oauth`, `cookie_manual`, `cookie_auto`.
- Matching uses **unauthenticated `ytmusicapi` search** for ALL backends (free, no quota, returns the proper YT Music *song* version); backends differ only in playlist read/add.
- `playlist_track_cache` snapshot of existing playlist contents for fast "already have" dedup, by exact videoId and (optionally) normalized `title|artist` key.
- In-app OAuth re-auth (device flow), self-healing transient network errors.

**Review-and-add loop**
- Weighted random picker: send-count tiers (rarer/higher-send-count favored, `picker_stepdown`) **plus within-tier song-affinity weighting** — a song saved across many pending items surfaces more (`pick_dup_bonus`), a song already in a playlist surfaces less but not never (`pick_already_in_factor`). `picker.pool_pick_info` is the single source of truth (picker + dashboard). Snooze on Skip/Do-later. (D20)
- **♥ Like → Liked Music**: a Like button (single-song add form, `action=like`; multi-song per-song checkbox) rates the song `like` via the Data API (`videos.rate`, same scope as adds) — YT Music's auto "Liked Music". Recorded like an add to a local `is_selected=False` "Liked Music" stand-in playlist so it's decided + logged; only on a real success. (D21)
- **Already liked** is checked in the background after the page loads (`videos.getRating`, per videoId), and replaces the Like button with "already liked". (D23)
- **Single-song search: replace OR add**: the manual-search preview offers **Replace detection** *and* **Add as another (keep both)** (e.g. original + remix → item becomes multi-song). (D21)
- **Source video as a song**: on a YouTube / YT Music link, "add the video itself" is offered as replace, add alongside, or into a manual slot.
- **Feedback + progress**: "Adding 2 of 5" overlay during Confirm & next (D27); a success/fail banner afterwards (`?msg=`/`?fail=`) with real reasons from `client.describe_add_error`. A partly failed add stays on the item and offers only what's left (B23).
- **Search keeps its results**: "← back to results" is instant in both single and multi review (no new search), and a new search stops whatever's playing. Multi-song "add missing songs" has a Like option.
- **Inline tag creation in review**: add a new rejection tag without leaving the drawn item (`POST /tags/create-json` + fetch; the new tag appears pre-checked).
- **"Add to selected" guard**: submitting with no playlists ticked (and nothing to confirm) warns instead of silently advancing — client-side check + server `?err=nopick` redirect that keeps you on the item.
- **Single-song items** use the original per-song add/reject UI; **multi-song items** (or forced) use a combined whole-item form (per-song add / discard / confirm / note + whole-item note + live manual search to add missing songs + one "Confirm & next" + "Reject whole item").
- **Live manual search** returns top-5 YT Music **and** top-5 regular YouTube results (for songs with no YT Music version), each with a playable embed and already-in-playlist markers.
- Adds are only recorded if the **live YouTube add actually succeeds**; when disconnected, adding is disabled + warned; reject/skip/discard/notes/confirm are DB-only and always work.
- Bins (do-later, rabbit-hole; a Do-later item leaves the bin once a song from it is saved or it's ignored, not when its guesses are rejected: B31/D48; Do later rows show their state with Restore & review), rejection tags (create/edit/filter), ignored items, add history. Rejected rows have "Restore & review" (un-reject and open the item now). Dashboard counts items added, songs added and playlist adds separately.

**Multi-song detection pipeline** (`app/multisong/`)
- For a video: comments → OCR frames → windowed-Shazam → a single final LLM combine over all evidence. Comments come as a tree from the separate [CommentTree-Fetcher](https://github.com/anakom-suvonvorn/CommentTree-Fetcher) tool (own public repo; `requirements.txt` installs it pinned to a tested commit; D52).
- Runs in a background thread with a **live progress bar**; exactly **one run per link** (re-run replaces).
- Full **debug screen** shows every step: tool I/O, OCR frame images, per-Shazam-window playable clips, the exact LLM prompt/output/model.
- Configurable in Settings: OCR fps / max-frames, and **multiple Shazam window/stride passes**.
- **Keeps a live detection**: on an item that's still undecided the run only adds songs, and finding one song or none leaves the item as it was. (D24)

**Multi-song detector** (`app/multisong/detector/`; how it works: `docs/DETECTOR_EXPLAINED.md`; November history: `docs/MULTISONG_DETECTOR.md`)
- A small audio model (ONNX, CPU) predicts "is this multi-song" and where the cuts are. Trained on real clips spliced together and judged on real held-out videos. (D25) Live network since 2026-12-04 (`20261204-0456`, D40): clean pieces + real pauses + the owner's marked sections as pieces, 6 time layers (±32 s), 449,523 weights, trained on 525 labelled videos; a plain retrain (the /train button) repeats the live model's recipe (`train_options` in `meta.json`).
- **Verdict** (the final multi/single call): since 2026-12-02 a small MLP over the network's outputs, cheap audio and caption signals, the **caption sentence model**'s score and 4 length inputs (D38); before that a logistic regression (D34). The **caption sentence model** (`detector/caption.py`): multilingual-e5-small as int8 ONNX (118 MB, `data/detector/caption/`) + an LR, read with onnxruntime + `tokenizers`; trained by `scripts/caption_train.py`, exported by `scripts/caption_export.py`.
- **Screener** daemon scores undecided videos gently (one every `ms_screen_gap_s`), shows "This looks like more than one song" in review, and runs the pipeline by itself on flagged ones (`ms_auto_run`, `ms_auto_daily_limit`). Automatic runs must clear an evidence bar or they change nothing. (D24, B24)
- **Smart Shazam** probes predicted segments instead of sweeping; `ms_shazam_mode` can go back to `exhaustive`, which also runs automatically if smart finds nothing. (D26)
- **No-music gaps:** smart Shazam skips parts with no music (`ms_gap_skip`). Silence works now; talk and sound effects use a small gap model trained from the songs marked on `/train/multisong` (live since 2026-11-05, `gaps-20261105-1753`). (D28, D29)
- **Labelling goals** (D64, `detector/goals.py`): on `/train/multisong`, one choice sets all the picks for what you want to teach (several songs or not, titles and captions, song changes, no music, same song, finish the quick ones), with a line on what to do; your own picks can be saved as one.
- **Training page** (`/train`): metrics, retrain buttons with a live log, and `/train/multisong` to label videos by marking where each song plays on a timeline; cuts, gaps and the multi/single verdict are worked out from those marks (D29). A 🕒 Do later button files the item into the Do-later bin without leaving the page (a JSON call, so unsaved marks survive; no snooze). Built to hold other models later (`training_labels.task`). **Filters and order (D37, 2026-12-02):** ⚙ panel on the page, saved in the `label_filters` setting: order (known multi first / most likely / least sure / least likely / longest / shortest / most talk / shuffled), which videos (not labelled yet / labelled without song marks / only auto-labelled / already marked / all), length range in minutes with presets, talk share, the model's guess, known multi-song only; all combine. A quick label given twice without marks sets `checked` so it leaves the "no song marks" list. **"Show what the detector sees" (2026-12-03):** a checkbox under the timeline draws the live model's song-change curve (orange) and the gap model's no-music chance (blue fill) from the data the page already loads; remembered per browser.

**Dashboard visualizations** (`app/analytics.py` → `dashboard.html`)
- One read-only `dashboard_data(s)` aggregate feeding dependency-free vanilla-JS charts (canvas / SVG / CSS bars, shared hover tooltip — no chart library, consistent with D1).
- **Review-pool distribution**: side-scrolling bar per reviewable item, **height = its real next-pick chance**; grouped into send-count tiers (higher-send on the left, drawn with divider lines + `N×` labels), sorted by chance within each tier; colour = kind. A **Height-scale toggle** (on the chart, remembered in `localStorage`) switches bar scaling between one **global max** and a **per-tier max** (each tier's tallest bar fills the height — reveals within-tier shape despite the heavy skew).
- **Next-pick probability donut** with a configurable "Others" fold — `others_mode`: `threshold` (fold items below `others_threshold` share, default 1%) or `coverage` (show the top items covering ~`others_coverage` of the chart, whole tie-groups at a time, `others_buffer` overshoot tolerance). Plus a **send-count histogram** (tier share) and horizontal-bar breakdowns by kind / link status / song status / resolution method / playlist decision / source / playlist.
- **Age slider** (the pick-odds card; Review's chooser has the same "leans newer / older" setting): favour older or newer items by when they were first sent; previews the odds live, **Apply** saves `pick_age_bias` for the real picker, and it shows the average first-sent date of a pick. (D30)
- The pick-chance replicates the picker exactly (tier weights `(1-picker_stepdown)^i`, normalized, split within tier; `picker_top_chance` cancels; snooze excluded as transient).
- **Click-to-review**: clicking a pool bar / donut slice / legend name jumps to that item at `/review?link_id=<id>` (the "Others" bucket isn't clickable). Analytics carries the link `id` on pool items and individual slices.
- **Explore panel** (filter boxes; "Review the N still waiting" opens Review on the same filters, D45): a server-rendered filter bar + results table (`analytics.explore_items`, GET params on `/`). Filters: full-text search (`q` — spans song title/artist/album/context, link `text_key`, `canonical_url`, the raw `metadata_json` = video title/caption/uploader/description, and `user_note`), kind, resolution method, source, status, a send-count **range** (`min_sends`–`max_sends`, either end open), and a **first-sent date range** (`date_from`–`date_to`, inclusive, either end open; `app/item_dates.py`, D30) — combinable (AND). **Sort**: most sent (default), newest first, oldest first; each row shows its first-sent date. Shows exact match count, top 300 by send count, per-match by-kind breakdown, each row's source(s)/resolution/status and a Review→ link when it's in the pool. The overview charts stay **global/unfiltered** (pick-chance is a global property). A **state** filter defaults to "to review" (`analytics.DEFAULT_STATE`), so finished items stay out of the way unless asked for, and every row with a song to review or a `needs_manual` item links into review.

**Add history**
- A single review action that added one song to several playlists shows as **one row** with playlist pills + "· N playlists" (adjacent `AddHistory` rows sharing song+action+mode within 120s are grouped). **Pagination is by group, not raw row** (group the whole history, then slice), so one action's adds are never split across a page boundary.

**Item numbers (2026-12-20):** every item shows its number (`Link.id`) as a quiet "#580" (`_ui/item.html` `item_no`): at the start of the grey facts line in lists (bins, Manual bin, Rejected, Ignored, History, Quick add, Explore), next to the title on Review's card, the run page, the runs list and the labelling page, and in the Dashboard bar tooltip. Typing `#580` (or `#580 #612`) in Explore's search finds exactly those items whatever the other filters (`analytics.item_numbers`; also works in a Review pool).

**Review odds (D51):** Settings → "How Review picks the next item": **Multiply** (default; each item's chance ∝ age part × sends^power × same-song × already-in; "How much sends count" 0–3, default 1; age measured by time or order) or **Send groups** (the old tiers + age mix). The age slider (Review chooser + Dashboard) drives the age part in both; the Dashboard sentence explains it per model.

**Quick add** (Tools → Quick add, D50)
- A big box: paste or type links / song names, one per line. Each line counts as a send exactly like LINE (re-adding an item the app has raises its count). A **Want** slider (1–10) makes the paste count as N sends (`raw_mentions.weight`), with a hint saying how few items were sent that often. Optional note per paste (text after a link on its line is that line's note). Below: what was added here, each row with its state (Finding the song… / In Review / Needs you / No song found / …) and the matching button, refreshing itself while songs are being found. Shows in Settings → Your files as "Quick add · Typed in the app".

**Ops & tooling**
- Settings page (tabs: YouTube Music, Sources, Playlists, Finding songs, Multi-song finder, App): auth mode, playlist selection, cache refresh, **verify-added-songs repair**, settings (dedup mode, LLM, multi-song, auto-add), source management, stop button, in-app reconnect. **Settings**: look (theme, light/dark, own colours) and behaviour (picker curve, age lean, snooze, already-in behavior, labelling skip, dashboard "Others" fold).
- **App action log** (`data/app.log`, rotating): every HTTP request (method→status+ms), each link right before resolving, worker passes, import results, and unhandled errors with tracebacks. Viewable at **`/logs`** (nav link). Separate from `data/server.log` (uvicorn/yt-dlp output; yt-dlp progress now silenced). See D22 / B19. (`app/logsetup.py`)
- Windowless launcher + Drizzle Studio launcher. Logs to `data/server.log`.
- **System guide** (`docs/guide/`, served at `/guide/`, "Guide" in the side menu): 21 interactive pages explaining every part of the app and the detector, with generated data from `scripts/build_guide_data.py` (D32).

---

## 5. In progress / partially done

- **Detector labels** — the model's timing labels are weak (from Shazam offsets) and YouTube examples are few. Labelling on `/train/multisong` is what improves it most.
- **Multi-song detection accuracy** — the pipeline works end-to-end and its debug screen is trustworthy, but extraction quality on hard cases (grids, fast cuts, garbled OCR) is being tuned. The Claude-API final-combine path exists and is wired; local 3B is the fallback and hits a ceiling on messy inputs. **Deliberately deferred** — the user tests and directs adjustments.
- **LLM resolution layer (Phase 3)** — built but **paused** (`llm_mode=pure_only`). Text-only single-shot LLM produces garbage for IG reels (song is in the audio, not the text). Needs a tool-using agent redesign before re-enabling for general resolution. The multi-song pipeline is the tool-using replacement for its niche.

---

## 6. Roadmap / wanted (not yet built)

- Auto-add high-confidence mode + a revert UI (schema supports it: `auto_add_*` settings, `AddHistory` with `reverted`).
- Rabbit-hole exploration mode (enterable from the rabbit-hole bin AND from add-history; pull the playlists an item is in).
- Suggestion-learning refinement.
- A tool-using "song-finding agent" for hard resolutions (web_search, fetch_comments, ytmusic_search as tools; bigger model for reasoning).
- Possibly: publish the Google OAuth app to escape the ~7-day token expiry; a one-click reconnect improvement.
- Possibly: saved SQL views for common DB inspections.

---

## 7. Major components (where things live)

| Area | Files |
|---|---|
| Web app / routes | `app/main.py` (startup, middleware, mounts; plugs in the routers), `app/web/routes/*.py` (every route, one module per area; `shared.py` = TEMPLATES + helpers), `app/web/{nav,items,runs}.py` (page helpers), `app/web/templates/*.html` + `_ui/` macros, `app/web/static/{css,js}/` |
| Review pool / settings rules | `app/review_pool.py` (D45), `app/settings_spec.py` (what each setting may hold) |
| App action log | `app/logsetup.py` (rotating `data/app.log`; request middleware in `main.py`, `/logs` in `routes/system.py`) |
| Dashboard analytics | `app/analytics.py` (read-only aggregates for the dashboard charts) |
| Config & paths | `app/config.py` (dirs, DEFAULT_SETTINGS, source list) |
| DB | `app/db/models.py` (all tables), `app/db/session.py` (engine, WAL pragmas, migrations, settings helpers) |
| Ingest | `app/ingest/{runner,base,line,iphone,obsidian}.py` |
| Normalize | `app/normalize/urls.py` |
| Resolution | `app/resolve/{runner,base,classify,youtube,spotify,text,instagram,ig_fetch,labels,fetch,variants,again,why,record,listen,parse}.py` |
| Review service | `app/review.py` (build_card, add/reject/confirm/manual/verify, bins, tags) |
| Picker | `app/picker.py` |
| Suggestions (learning) | `app/suggest.py` |
| Worker | `app/workers.py` (loop, pass lock, kick, cache refresh, verify) |
| YT Music | `app/ytmusic/client.py` (orchestration, health), `app/ytmusic/backends/*`, `app/ytmusic/match.py` (the pick), `app/ytmusic/soundcheck.py` (same recording?), `app/ytmusic/names.py`, `app/ytmusic/{ytmusic_search,ytdlp_search}.py`, `app/ytmusic/oauth_setup.py` |
| LLM | `app/llm/{resolver,prompts,local_ollama,api_anthropic}.py` |
| Multi-song | `app/multisong/{pipeline,tools,media,llm_combine}.py` |
| Multi-song detector | `app/multisong/detector/{features,signals,model,caption,gaps,service,screener}.py`, `scripts/gap_train.py`, `data/detector/model/`, `data/detector/caption/`, `data/detector/gap_model/` (gitignored) |
| Detector training | `scripts/detector_harvest.py`, `scripts/detector_train.py`, `scripts/caption_export.py`, `scripts/caption_train.py`, `requirements-train.txt` (runs in `.venv-train`, never the app's venv) |
| Launchers | `Start Music Backlog Adder.bat`, `Stop Music Backlog Adder.bat` (`scripts/stop_app.ps1`), `Open DB Studio.bat`, `run_server.py` |
| DB browser | `drizzle.config.ts`, `drizzle/` (introspected schema), `package.json` |
| CLI | `manage.py` |
| System guide | `docs/guide/` (pages, `assets/`, generated `data/`), `scripts/build_guide_data.py` |
| One-time migration scripts | `scripts/migrate_sources_dir.py`, `scripts/migrate_note_keys.py` |
| Auth setup scripts | `scripts/setup_dataapi.py`, `scripts/setup_ytmusic.py`, `scripts/setup_auto_cookie.py` |

---

## 8. Database overview (21 tables)

Spine: **`source_files` → `raw_mentions` → `links` → (`link_songs`) → `songs` → (`song_playlists`) → `playlists`.**

- **`source_files`** — the import files (name, kind, path, last_imported_at).
- **`raw_mentions`** — one row per occurrence; `content_hash` (unique) = dedup fingerprint; `link_id`.
- **`links`** — deduped unique items; `dedup_key` (unique), `kind`, `times_mentioned`, `fetch_status` (pending/fetched/needs_manual/failed/not_music/ignored), `metadata_json`, `max_effort_tried`, `resolution_exhausted`, snooze fields, `user_note`.
- **`songs`** — resolved tracks; `title/artist/album/context`, `ytmusic_video_id/url`, `confidence`, `resolution_method`, `status` (resolved/rejected/unmatched/discarded/superseded/needs_manual…), `role` (detected/original), `variant_of`, `match_word` (proven/name_fits/check/picked) + `match_json` (points, covered parts, other results), `match_retry_at`.
- **`link_songs`** — M:N link↔song.
- **`playlists`** — YT playlists; `ytmusic_playlist_id`, `name`, `is_selected`, `total_tracks`, `track_cache_updated_at`.
- **`playlist_track_cache`** — snapshot of real playlist contents for dedup; `video_id`, `title`, `artist`, indexed `norm_key`. Unique (playlist_id, video_id).
- **`song_playlists`** — the decisions; `status` (suggested/added/auto_added/already_present/confirmed/rejected), `added_at`, `reverted_at`. Unique (song_id, playlist_id). **This — not `songs.status` — is what marks a song decided.**
- **`add_history`** — append-only add/revert log.
- **`bins`** — do_later / rabbit_hole memberships.
- **`suggestion_stats`** — learned (feature_type, feature_value, playlist_id) → counts; `bootstrap_count` (baseline from existing playlists) kept separate from `add_count`/`reject_count` (live).
- **`llm_cache`** — memoized LLM results; `input_hash` (unique), `input_json`, `result_json`, `mode_used`.
- **`rejection_tags`** + **`song_rejection_tags`** — reusable reject reasons, on a song (M:N).
- **`item_tags`** + **`link_item_tags`** — your own labels on an item (e.g. "anime"), set on Review, managed on Tags, usable to choose what to review (D43, D45).
- **`multisong_runs`** — one row per detection run; `trace_json`, `result_json`, `progress_json`, `status`.
- **`detector_scores`** — the detector's latest opinion per link; `p_multi`, `is_multi`, `cuts_json`, `model_version`, `auto_at` (when it auto-ran).
- **`detector_scores.p_text`** — the title + caption model's own chance; the worker fills older rows (`service.fill_text_scores`).
- **`audio_facts`** — per video with a spectrogram: `duration_s`, `nomusic_share` (gap model or silence at 0.5). Written by `score_link`, the labelling page and `scripts/backfill_audio_facts.py`; read by the labelling filters (D37).
- **`training_labels`** — labels from `/train`; `task` keeps the table open to other models. Unique (task, link_id). For `multisong`, `data_json` = `{cuts, sections: [{start, end, song}], duration}`; `cuts` is derived from `sections` when they exist (D29); `checked: true` = labelled again without marks on purpose (D37).
- **`item_steps`** — what the finder did for an item, step by step, with reasons (D55). `links` also has `finder_version`, `stop_reason`, `retry_at`, `fail_tries`.
- **`settings`** — key→value app config (see `DEFAULT_SETTINGS`).

See ARCHITECTURE.md §"Database relationships" for the full ER picture and lifecycle.

---

## 9. External services & auth

- **YouTube Music / YouTube Data API v3** — active mode `hybrid`. Playlist read/add via OAuth Data API (`dataapi_token.json`, client in `oauth_client.json`). Search via unauthenticated `ytmusicapi`. **Data API token expires ~every 7 days** (Google "testing" publishing status) — reconnect in-app (Setup). Transient SSL/network errors self-heal (see BUG_HISTORY).
- **Instagram** — `yt-dlp` with `instagram_cookies.txt` (Netscape) to download reels. Comment scraping is best-effort/fragile.
- **YouTube media** — `yt-dlp` needs Node on PATH + `yt-dlp-ejs`, or downloads 403 (B21).
- **Shazam** — rate-limits by IP at roughly 100 requests in a few minutes; every call has a timeout (B20).
- **Ollama** (local) — `llama3.2:3b` (better) / `qwen2.5:3b`. Auto-started when the multi-song pipeline needs it.
- **Anthropic API** — `claude-haiku-4-5` for the multi-song final combine (needs `anthropic_key.txt` or `ANTHROPIC_API_KEY`). Optional.

Local secret files (gitignored, NOT in the repo): `oauth_client.json`, `dataapi_token.json`, `browser_auth.json`, `instagram_cookies.txt`, `anthropic_key.txt`.

---

## 10. Current limitations / known constraints

- Data API token needs re-auth ~weekly (testing-mode limit).
- Multi-song accuracy is imperfect on messy inputs (see §5).
- General LLM resolution is paused (text-only produces garbage).
- IG comment scraping is unreliable.
- The detector has seen few YouTube videos, and its cut timing is approximate (see `docs/DETECTOR_EXPLAINED.md`).
- Re-import is **add-only** — deleting a line from a source file does NOT remove its mention/link (only additions propagate).
- The venv's `pythonw.exe` is a launcher stub → the running app shows as **2 pythonw processes** (launcher + real server). Normal; the stop button kills both.

---

## 11. Real data scale (as of last check, 2026-12-13)

- **Sources:** 3 files (LINE, iPhone notes, Obsidian) → 9,711 mentions → **4,940 items** (3,485 Instagram reels, 390 IG posts, 710 text notes, 187 YouTube shorts, 158 YouTube videos, 3 YT Music, 1 Spotify, 6 other).
- **Item state:** 3,543 found (have songs), 871 in the Manual bin, 520 failed to fetch, 5 ignored, 1 not music. Review pool ~2,870 waiting.
- **Songs:** 4,266 resolved, 150 rejected, 13 not found on YouTube Music, 12 discarded. Decisions: 1,095 added through the app, 1,952 already in a playlist (sync), 226 confirmed; 1,116 add-history rows.
- **Playlists:** 36 on the account, 9 selected; 9,197 cached playlist tracks. Auth mode `hybrid`.
- **Bins:** 142 Do later open (24 finished), 16 Rabbit hole.
- **Multi-song:** 200 runs (183 done, 17 failed); detector `20261204-0456` has scored 2,248 videos; 392 labels from the labelling page (training set 525 videos incl. tagged ones, 130 multi-song).
- Song `resolution_method` is Shazam-dominated (IG reels). Backlog has ~339 same-videoId twin groups (snapshot 2026-08-14).
