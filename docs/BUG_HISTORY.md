# BUG_HISTORY

_Every significant bug we've solved, so we never re-debug it. Newest-ish at the bottom of each cluster._
_Last updated: 2026-12-26 (B48)._

Format: **Symptoms → Root cause → Investigation → Fix → Verification → Lesson.**

---

## B1. "database is locked" 500s on web buttons
- **Symptoms:** Clicking buttons intermittently 500'd while the background worker ran.
- **Root cause:** The worker held the SQLite write lock for a whole batch during slow IO (Instagram download / Shazam), starving web writes.
- **Fix:** WAL mode + `busy_timeout=30000` + `synchronous=NORMAL` (`app/db/session.py`); **commit per item** in `resolve_pending` and `match_pending`.
- **Verification:** Web buttons responsive during long resolution runs.
- **Lesson:** SQLite has one writer — never hold a write transaction across slow IO; commit frequently. Keep new slow background ops out of long-held transactions.

## B2. YouTube Music cookie auth dies almost immediately
- **Symptoms:** Cookie auth worked once, then "logged out".
- **Root cause:** Google rotates the required `__Secure-1PSIDTS`/`__Secure-3PSIDTS` cookies; an earlier bug **stripped** them. Also ytmusicapi's own OAuth returns an unparseable TVHTML5 response.
- **Fix:** Keep ALL cookies (don't strip SIDTS); build the durable `hybrid` backend (unauth search + Data API); switch matching to unauthenticated ytmusicapi search.
- **Lesson:** Cookie auth is a fragile fallback; the Data API refresh token is the durable path. Never strip SIDTS cookies.

## B3. Playlist cache incomplete (e.g. "2/1310" cached)
- **Symptoms:** Refresh reported almost no tracks cached; dedup missed obvious duplicates.
- **Root cause:** TWO bugs — (1) duplicate videoIds within a playlist violated the unique constraint and rolled back the whole insert; (2) delete-old + insert-new in one transaction: SQLAlchemy flushed the inserts BEFORE the deletes → collision on the unique key.
- **Fix:** Dedupe videoIds during cache build (`seen` set) + `s.flush()` after the deletes before inserting.
- **Lesson:** With `autoflush`, deletes and inserts can reorder; flush explicitly when a unique key is reused. Real playlists contain duplicate videoIds.

## B4. `suggestion_stats` IntegrityError
- **Symptoms:** Bootstrap crashed on a UNIQUE (feature_type, feature_value, playlist_id).
- **Root cause:** Baseline (from existing playlists) and live add/reject shared one counter and collided on re-bootstrap.
- **Fix:** Separate `bootstrap_count` column (baseline) from `add_count`/`reject_count` (live); upsert by key; re-bootstrap resets only the baseline.
- **Lesson:** Keep idempotent-recomputable baselines separate from accumulated live data.

## B5. Starlette `TemplateResponse` signature change
- **Symptoms:** Template rendering errored after a dependency update.
- **Root cause:** New signature `TemplateResponse(request, name, context)` vs old `(name, context)`.
- **Fix:** Updated all calls to pass `request` first.
- **Lesson:** Trivia, but pin/verify template response calls on upgrades.

## B6. LLM produced garbage / hallucinations for reels
- **Symptoms:** Redetect produced nothing or invented songs ("300 memes" → invented "Grimes"); malformed JSON.
- **Root cause:** Feeding a text-only prompt with `title="Video by X"` + empty caption — the song is in the AUDIO. Small local models hallucinate on vague input.
- **Fix:** Pause LLM resolution (`pure_only`); build the evidence-based multi-song pipeline; strict-JSON prompts.
- **Lesson:** Don't ask an LLM to identify a song from text that doesn't contain it. Give it real evidence.

## B7. LLM activity log input/output combined & confusing
- **Symptoms:** The LLM monitor showed input and output mashed together.
- **Root cause:** `llm_cache` only stored the output + hash, never the input.
- **Fix:** Added `input_json`; the resolver stores the payload; the monitor shows separate input/output columns.
- **Lesson:** Log the prompt AND the output for any fuzzy step.

## B8. Multi-song v1: LLM hallucinated before evidence arrived; OCR issues
- **Symptoms:** Early per-tool LLM steps invented songs labeled `source=shazam` before Shazam ran; OCR stopped mid-video and missed late songs; garbled OCR passed through as titles.
- **Root cause:** Progressive per-tool LLM steps had no real evidence yet; frame extraction cap/sampling dropped late frames; the confusing global "distinct text" view.
- **Fix:** Feed video meta (title/caption/uploader) to the LLM; OCR spans the WHOLE video (cap raised, even sampling); OCR fed per-frame; overlapping Shazam windows; single final combine only; prompt forbids unsupported songs.
- **Lesson:** Only ask the model to conclude once it has evidence; make the debug view show exactly what was fed.

## B9. `content_hash` broke on moving files / mid-file inserts (duplicate re-imports)
- **Symptoms:** (Anticipated) moving sources or inserting new note lines would re-import everything as new.
- **Root cause:** Hash included the file PATH; note parsers keyed items by LINE NUMBER.
- **Investigation:** Traced `content_hash` = `sha256(path | key | text)` and the note parsers' `occurrence_key=f"L{i}"`; proved by simulating a mid-file insert.
- **Fix:** Key by SOURCE ID; note `occurrence_key = text#dupindex`. One-time migrations remapped existing hashes.
- **Verification:** Re-import all → 0 new; insert a line mid-file → +1 only, 0 duplicates.
- **Lesson:** Idempotency keys must be independent of position and file path.

## B10. Duplicate identical detected songs on the same link ("Detected: X" twice)
- **Symptoms:** ~every other review item showed the same song twice; ~186 links affected; both `shazam`, same videoId, created ~0.1s apart.
- **Root cause:** **Concurrent resolution passes.** `workers.kick()` (added for source imports) ran at the same time as the worker loop; both selected the same pending links before either committed `fetch_status='fetched'`, and each created a `Song`.
- **Investigation:** Confirmed the two songs were on ONE unique link (not duplicate links), created 0.1s apart; read `resolve_pending`/`resolve_link` — no guard against re-resolving, and two passes could overlap.
- **Fix:** `workers._pass_lock` (non-blocking) so only one pass runs; `run_exclusive()` wraps `/resolve-now` & `/manual/retry`; idempotency guard at the top of `resolve_link` (already-has-songs → skip). Cleaned up 160 existing duplicates (kept user-decided ones; `already_present`-only counted as deletable).
- **Verification:** 0 duplicate groups remaining; re-resolving a link with a song creates no duplicate.
- **Lesson:** Never create child rows for a parent without checking it has none; never run two resolution passes at once.

## B11. Phantom adds while YT Music disconnected (songs "added" but not really, then lost)
- **Symptoms:** Adding worked with no warning while the login was expired; songs marked added, vanished from review, but weren't in the playlist.
- **Root cause:** `add_song_to_playlists` recorded `SongPlaylist('added')` + history + cache row **regardless** of whether the live add succeeded.
- **Investigation:** Read the add path; saw `ok` computed but `status='added'` set unconditionally. Dry-ran a repair: 10 of 333 added rows were phantom.
- **Fix:** Record ONLY on real success; return `{ok, added, failed}`; routes redirect with `?err=addfail`; review page disables adds when `connection_health().ok` is false; `verify_added_songs` repairs historical phantoms (reverts added/auto_added/confirmed that aren't in the fresh cache).
- **Verification:** Failed add writes zero rows; ran the repair → 10 phantom adds reverted back into review.
- **Lesson:** Only persist a side-effect as done once the external system confirms it. Gate the UI on real connection health.

## B12. "Login expired, reconnect" ~every other day (actually a network/sleep issue)
- **Symptoms:** Setup showed "not connected — EOF occurred in violation of protocol (_ssl.c:2406)" and prompted reconnect far more often than the ~weekly token expiry.
- **Root cause:** The Data API's persistent HTTPS connection dies silently when the **laptop sleeps** (lid close) or on a net blip; the next request reused the dead socket → SSL EOF. The health check misclassified ANY error as "login expired".
- **Investigation:** Recognized the SSL EOF as network (not `invalid_grant`); confirmed the token was valid.
- **Fix:** `DataApiBackend._do` rebuilds the connection and retries once on a transient error (`is_transient_net_error` by isinstance + message); all ops route through it → self-heal. `connection_health` returns `{ok, detail, transient}`; `_classify_error` splits auth/network; only auth prompts reconnect; failures aren't cached. Setup has 3 states (connected / network-blip / reconnect).
- **Verification:** All transient error types classify as `network`; real `invalid_grant` stays `auth`; live check shows connected.
- **Lesson:** Distinguish transient network from auth expiry. Persistent HTTPS connections go stale after sleep — retry once with a fresh connection.

## B13. Health check falsely reported "connected"; silent "Done" on refresh
- **Symptoms:** Setup said "connected ✓" with a dead token; the cache refresh showed bars at 0 then "Done — learned" while nothing happened.
- **Root cause:** `is_ready()` only checks the token file exists; `refresh_selected_async` swallowed the per-playlist exception and marked everything done.
- **Fix:** Real `connection_health()` live check; refresh captures the error into `_cache_progress['error']`, marks failed bars red, and skips the dedup/learn passes (never claims success on stale data).
- **Lesson:** "File exists" ≠ "works". Never report success when the underlying operation failed.

## B14. `autoflush=False` → duplicate SongPlaylist insert crash (manual pick)
- **Symptoms:** Adding a freshly-matched manual song crashed with UNIQUE(song_id, playlist_id).
- **Root cause:** `match_song` created an `already_present` row for the picked playlist; `add_song_to_playlists` then couldn't see it (session is `autoflush=False`) and tried to insert `added` for the same pair.
- **Fix:** `add_song_to_playlists` now `s.flush()`es and computes already-in via QUERY (not the ORM relationship), so it never double-inserts or re-adds a song already in the playlist.
- **Lesson:** With `autoflush=False`, flush before any query whose correctness depends on pending writes; don't trust stale ORM relationships.

## B15. Over-generalized review UI; hid already-in songs
- **Symptoms:** Single-song review lost its nice flow; already-in songs disappeared from review.
- **Root cause:** A refactor generalized single+multi into one form and hid songs with any decided/already_present SongPlaylist.
- **Fix:** Split the UI by song count (single = original UI); `build_card` shows already-in songs marked and respects the `already_in_behavior` setting (only `skip` hides them).
- **Lesson:** Don't generalize UIs the user is happy with; respect existing settings instead of inventing hiding rules.

## B16. Windowless launcher failures (pythonw + bat quoting)
- **Symptoms:** Double-clicking the launcher didn't start the server; a "Windows cannot find 'Music'" dialog appeared during testing.
- **Root causes (several):** (a) `pythonw` has no stdout → uvicorn's logging crashed instantly. (b) `start "title with spaces"` was misparsed as a command. (c) `Start-Process -ArgumentList 'full path with spaces'` split the path. (d) Testing via `cmd /c "Start Music Backlog Adder.bat"` made cmd parse the spaced name as the `START` builtin.
- **Fix:** `run_server.py` redirects stdout/stderr to `data/server.log` before importing uvicorn. The bat uses PowerShell `Start-Process` with a RELATIVE arg (`run_server.py`) + `-WorkingDirectory`, computing paths inside PowerShell (`Resolve-Path`/`Get-Location`) so no spaced path crosses the cmd→PowerShell boundary.
- **Verification:** Double-click (via `Start-Process` on the .bat) starts the server in ~3s and opens the browser; stop button kills both pythonw processes and frees the port.
- **Lesson:** pythonw needs a real stdout for uvicorn. Windows path-with-spaces quoting is brutal — keep spaced paths out of nested command strings; TEST a .bat the way Explorer runs it, not via `cmd /c "spaced name"`.

## B17. `/llm` and `/setup` took ~4.5s to load every time (dead-Ollama probe on the render path)
- **Symptoms:** Those two pages took several seconds on EVERY load; all other pages were instant.
- **Root cause:** Both routes called `local_ollama.available()` inline — an `httpx.get("http://localhost:11434/api/tags", timeout=4)` liveness probe. With `llm_mode=pure_only` Ollama is never started, and **a dead loopback port on Windows does NOT fast-refuse** — the connect blocks until timeout. `localhost` made it worse by trying IPv6 `::1` first, so the probe ate the full ~4.5s on every render. (`/setup` also pays a ~1.3s YT Music `connection_health()` on a cold cache, but that's cached 60s.)
- **Investigation:** Timed each suspect call against the venv: `available()` = 4525 ms (dominant, on both pages), `connection_health()` = 1311 ms cold / 0 ms cached, everything else <50 ms. Probe variants proved there's no fast-fail: `127.0.0.1 timeout=0.5` still took 781 ms (`ConnectTimeout`), `trust_env=False` didn't help, no proxy env set → it's Windows SYN-retransmit on a closed loopback port. So the probe had to leave the render path entirely.
- **Fix:** `local_ollama` now serves the status **stale-while-revalidate**: `available_cached()` returns the last known value instantly and kicks a background refresh when stale (20s TTL); `warm_status()` primes it at startup so even the first view is instant; `ensure_running()` updates the cache when Ollama comes up. Raw `available()` switched to `127.0.0.1` (halves worst case) + 1.5s timeout, kept for the background/pipeline paths. Both routes call `available_cached()`. Startup also warms `connection_health()` in a background thread.
- **Verification:** After restart, repeat loads of `/llm` = 35 ms and `/setup` = 96 ms (was ~4.5s); Ollama status still renders correctly ("off"). The ~2.3s seen on the very first request is the pre-existing one-time server cold-start — it follows whichever page is hit first (`/setup` first → `/setup` 2293 ms, `/llm` 50 ms), not the probe.
- **Lesson:** Never put a network liveness probe on a synchronous render path — a dead port can block for seconds (Windows loopback doesn't fast-refuse, and `localhost` doubles it via IPv6). Cache it stale-while-revalidate + warm at startup. Prefer `127.0.0.1` over `localhost` for local probes.

## B18. Duplicate copies of a just-added song kept showing in review until a manual cache refresh
- **Symptoms:** After adding a song via review, other copies of the SAME song (saved multiple times in the backlog) still appeared as addable and weren't recognized as already-in-playlist. Pressing "Refresh playlist caches now" (which runs `recheck_duplicates`) made them go away — so it felt like the add wasn't saving to the cache.
- **Root cause:** The add path was fine — `add_song_to_playlists` DOES write a `PlaylistTrackCache` row on every real add (verified: 317/317 added songs had their cache row). The gap was elsewhere: `already_present` dedup flags are computed at MATCH time (`match_song`) and otherwise only recomputed globally by `recheck_duplicates` (which runs only on a manual cache refresh, `workers.refresh_selected_async`). So when you added song A, its already-matched TWIN B (a separate Link→Song with the same videoId) was never re-checked → B had no `already_present` row for that playlist → it kept showing. The backlog has **339 videoIds shared by ≥2 resolved songs**, so this recurred constantly.
- **Investigation:** Read-only diagnostic — confirmed cache-write integrity (0 added songs missing a cache row), timed `recheck_duplicates` at 54 ms (would-create 0 right now, i.e. no standing gap, because a refresh had been run), and found 339 real same-videoId twin groups. Reconciled the "gap" count difference: `recheck` skips any (song, playlist) that already has ANY SongPlaylist row, so the standing gap is only twins with NO row — which accumulate between refreshes.
- **Fix:** `review._flag_added_twins(s, song, added_playlist_ids)` — called at the end of `add_song_to_playlists` after a real add. It flags other `status='resolved'` songs that are the same track (same videoId always; also same normalized title|artist when `dedup_match_mode='videoid_name'`) as `already_present` in the just-added playlists. Idempotent, scoped to the added track (cheap), never overrides an existing decision/row (won't resurrect a reject).
- **Verification:** Unit-tested against real data in a rolled-back session: "add song 790 → twin 793 flagged `already_present` in playlist 4" (0→1); second call is a no-op (idempotent). Review page still 200 after restart.
- **Lesson:** A write can be correct while a DERIVED view is stale. Dedup flags are derived from the cache; when the cache changes (an add), re-derive for the affected track immediately instead of relying on a periodic full refresh. Cross-videoId (different upload, same song) dedup still needs `videoid_name` mode (D15) — videoId-only won't catch it, and neither will this.

## B19. Server process died during a big source update ("localhost refused to connect")
- **Symptoms:** User uploaded a fresh LINE export in Setup and pressed Update; the page "stopped" and then the whole app was unreachable ("localhost refused to connect"). The windowless server process was gone.
- **Root cause (best evidence):** The process **hard-crashed with NO Python traceback in the log** — a native fault (ffmpeg/shazamio/numpy on a bad reel's audio) or an OOM kill during the heavy Instagram-resolution work an Update kicks off. A Python exception would have been caught + logged; a native crash isn't. Exactly WHEN it died is uncertain: the LINE `last_imported` was still **2026-07-30** (an earlier successful import), so the crashed Update may have died *before* its own import committed (during parse, or during the immediate resolve) — NOT necessarily after import as first assumed. The 3,931-link / 5,606-mention DB counts are from the 07-30 import, not proof this Update finished.
- **Investigation:** `server.log` was flooded with yt-dlp `[download]` progress bars (quiet=True doesn't suppress the bar — needs `noprogress`), tail was IG downloads + "No video formats found" per-reel errors, then nothing. Re-uploading the export on 2026-08-14 worked cleanly, and a plain restart recovered — **no data lost**. The precise crash point couldn't be pinned from the polluted, app-action-less logs, which is *why* the app log below was added.
- **Fix / mitigation:** Can't try/except a native crash. Instead: (1) added a real **app action log** (`data/app.log`, D22) that records every request and, crucially, logs **each link right before it's resolved** (`resolve_pending`) — so next time the process dies mid-resolve, the LAST line names the exact reel/operation to investigate; (2) the previously-**silently-swallowed** worker-loop exception now logs a full traceback; (3) set `noprogress: True` on the IG/fetch yt-dlp opts so `server.log` stays readable.
- **Verification:** Restarted → back to 200, all data intact. app.log records startup + requests; per-link resolve logging is in place for the next occurrence.
- **Lesson:** A windowless process can vanish without a Python traceback (native crash / OOM). You can't catch that, but you CAN make the last action before it self-identifying — log each risky step (per-link resolve) so the tail of the log is the crash's fingerprint. Keep the app log separate from uvicorn/yt-dlp stdout.

## B20. Shazam "hung" after about 100 requests, with no timeout anywhere
- **Symptoms:** The fingerprint harvest stopped making progress with no error, and looked frozen.
- **Root cause:** Shazam rate-limits by IP. About 100 requests in 8 minutes made it stop answering, and `shazamio` retries silently, so a call just never returned. Neither the harvest nor the app had a timeout, so the resolve worker could have hung the same way while holding the pass lock (D9).
- **Fix:** `asyncio.wait_for` around every recognize (`ig_fetch._SHAZAM_TIMEOUT_S = 45` in the app, 20 s in the harvest). The harvest splits audio download from fingerprinting and backs off (`ShazamQuiet`, `--gap`).
- **Verification:** The harvest ran to completion at a 4 s gap over all the videos.
- **Lesson:** A library's silent retries look exactly like a hang. Every external call needs its own deadline, especially one made while holding a lock.

## B21. Every YouTube audio download failed with HTTP 403
- **Symptoms:** 37 `yt_video` items failed during the harvest with 403, so the first model had never heard a YouTube video. Reading a video's info still worked, which hid the problem.
- **Root cause:** yt-dlp needs a JavaScript runtime to solve YouTube's challenges, and auto-detects only Deno. Without one it can list formats, but the download URLs 403.
- **Fix:** yt-dlp `>=2026.10.26` + `yt-dlp-ejs`, and `config.YTDLP_YOUTUBE_OPTS = {"js_runtimes": {"node": {}}}` merged into every YouTube call (`fetch.ytdlp_info`, `media.download`, `tools.fetch_comments`, `detector.service.fetch_audio`). Instagram doesn't get it and doesn't need it.
- **Verification:** The same video failed before and downloaded after; Instagram's helper still downloads; all 38 retried videos fetched (37 ok, 1 private).
- **Lesson:** "Metadata works" does not mean "download works". Test the operation you actually need. See B25 for how this upgrade went wrong.

## B22. "Back to rejected" deleted the record of songs really on the user's playlists
- **Symptoms:** Found while reading the code, not reported. Undoing a multi-song run after adding one of its songs erased that add's record, so the song could later be re-added as a duplicate.
- **Root cause:** `revert_to_rejected` decided what to keep from `song.status`, but adding never changes `Song.status`. The decision lives on `SongPlaylist` (invariant 6), so every run's song looked undecided.
- **Fix:** Keep any song with an `added`/`auto_added`/`confirmed` `SongPlaylist` row. `reject_whole_item` also calls `s.expire_all()` after a revert and rejects whatever is still live, since it was working from stale relationships (B14).
- **Verification:** Stubbed pipeline test on a DB snapshot: the really-added song and its playlist row survive, the undecided one goes, and the kept-live original stays live.
- **Lesson:** Invariant 6 again. Grep for `song.status` whenever something asks "did the user decide this?".

## B23. Three smaller review bugs found on the way past
- **Whole app froze during a big "Confirm & next":** `review_resolve` was an `async` route doing slow YouTube calls directly, blocking the event loop, so nothing else could respond (including the progress poll this batch needed). Now `run_in_threadpool(_review_resolve_sync, form)`.
- **Titles with quotes were cut short:** JS-built hidden inputs interpolated titles without escaping `"`, so `Song "Live"` was saved as `Song `. Fixed with `escA` attribute escaping in `review.html`.
- **A partly failed add offered the same playlists again:** one commit at the end meant a failure lost track of what had already succeeded. `add_song_to_playlists` now commits after each real add, and `build_card` excludes playlists already done (`done_in`).
- **Verification:** On the stubbed server: a partial failure stayed on the item with 9→7 addable playlists; a quoted title round-tripped intact.

## B24. Automatic multi-song runs added unrelated songs to good one-song items
- **Symptoms:** The first 8 real automatic runs added junk next to correct detections, e.g. "Ligação Estranha (Ao Vivo)" on an orchestral Blend S arrangement, "Synth Makosa" on a Camellia track. 3 of the 8 were badly polluted, and one more gained an album title as a "song". Caught by checking the outcomes, before the user reviewed any of them.
- **Root cause:** Two things stacked. (1) All 5 YouTube runs were single-track videos flagged at p>=.93, by a model that had never heard a YouTube video (B21). (2) On long arrangements and covers Shazam produces chance matches: a few unrelated songs, one window each. The final LLM combine is told to treat Shazam hits as real, so it accepted them. Fewer than 2 songs correctly reverted; 3 chance matches did not.
- **Investigation:** Window support per song across all runs. Junk runs recognised 1/139, 3/198, 3/115, 3/107, 3/68 windows (at most 4.4%), each song hit once. Real ones 8/36, 6/6, 7/12, 21/25. Replay over the harvest's fingerprints: 0 of 47 real multi-song videos with >=2 songs fell below 30%. The lowest real smart-mode run was 22% (retries lower the rate), hence a floor of 10%.
- **Fix:** Automatic runs only (`pipeline.start(link_id, auto=True)`): `_held_back` leaves the item unchanged if the hit rate is under `ms_auto_min_hit_rate` (0.1) or Shazam heard fewer than 2 different songs. An `auto_guard` trace step records the numbers, candidates stay visible on the debug screen, and the review page keeps a "Find all songs anyway" button. **A run the user starts is never held back.** Automatic runs also no longer flip a user-rejected song to `superseded`. Retrained with the YouTube videos.
- **Repair:** Dry run first, then removed 12 songs from links 4829, 4122, 4120, 4913. The script refused any song with a playlist record, tag, history entry or another link (there were none). Runs were rewritten as held, so what was found is still inspectable.
- **Verification:** 38/38 stubbed pipeline checks, including each guard branch, the runtime setting, and a manual run on the same evidence still adding.
- **Lesson:** Anything that writes to real data without being asked needs a harder evidence bar than something the user requested, and checking real outcomes matters: every offline metric looked fine here. Each hit being "confidence 1.0" says nothing about the video as a whole.

## B25. Upgrading yt-dlp while the server ran damaged the venv
- **Symptoms:** After `uv pip install -U "yt-dlp[default]"` during B21, packages such as `idna` were missing and imports failed.
- **Root cause:** The running server held file locks, so the upgrade removed some packages and failed to put them back.
- **Fix:** Stopped the server and reinstalled `idna charset-normalizer certifi urllib3 requests brotli mutagen pycryptodomex websockets`. `uv pip check` clean, all app imports OK. Side effect: `urllib3` and `websockets` moved to newer versions.
- **Lesson:** Stop the server before touching `.venv`, and keep upgrades narrow (no `-U` with extras when one package will do).

## B26. Detector pipeline pitfalls (harvest + training)
- **Records split mid-line:** `str.splitlines()` also splits on U+2028, which appears in captions, corrupting the JSONL manifest. Iterate over the file instead.
- **ONNX parity "failed" by 2.58:** a false alarm. `torch.onnx.export` restored train mode recursively on the wrapper, so PyTorch's side was running with dropout. Explicit `.eval()` + `no_grad` after export; parity is now ~6e-8.
- **Stack feature mismatch:** training counted peaks at 0.5 while runtime used the model's threshold, so the meta-model saw different inputs live. `stack_peak_threshold` now travels in `meta.json`.
- **Version titles counted as different songs:** "Grievous Lady -nothing is…" relabelled singles as multi. `signals._song_name` normalizes at ` - `, ` – `, ` ~ `.
- **Lesson:** Anything shared between training and serving belongs in the shared module or the model's metadata, never as two matching constants.

## B27. The detector was served different text from what it trained on (YouTube false flags)
- **Symptoms:** All 5 single YouTube tracks stayed flagged at p .79–.89 after retraining with YouTube videos. Single YouTube videos flagged 57.5%, Instagram 4.8%, and the held-out metrics looked fine throughout.
- **Root cause:** Training read each video's full description (mean 1,102 chars) from yt-dlp. The app read `metadata_json`, where a YouTube link resolved via oEmbed has only a title (mean 41 chars). Long text had become a sign of a single song, so a missing description pushed the score up. Scoring with no text at all gave the highest p of the three variants.
- **Investigation:** Two scripts disagreed about the same model on the same videos (about 25% vs 57.5%). The only difference was the text they passed in. Same audio, manifest text: 22.5% flagged; app text: 57.5%. A length effect also exists (flag rate 1.6% under 30 s, 32% at 2–4 min) and is NOT fixed by this.
- **Fix:** `signals.video_text` is now the only way to build the text, used by both training and the app. `service.ensure_description` fetches a YouTube link's description once and stores it in `metadata_json` (the key `youtube.py` already uses); if YouTube won't say, the row is `failed` rather than scored on the wrong text. No retrain needed, since the model already trained on descriptions.
- **Also:** `next_to_screen` re-scored last, so old-model scores would have kept driving runs until ~2,400 videos were done. Older-model rows now go first, and `_auto_run_next` only acts on current-model flags.
- **Verification:** Through the fixed path, single YouTube videos flag 22.5% and unlabelled ones 36.4% (was 54.5%); Blend M .84→.30, drum remix .79→.26; real multi-song videos still flagged. 44/44 stubbed checks.
- **Lesson:** Held-out metrics can't see this: they're computed on the training text, so they looked fine while serving was wrong. Run the real serving path on real outcomes. Disagreement between two of your own scripts is a lead, not noise.

## B28. A terminal window flashed every 30 seconds (and one ffmpeg crash dialog)
- **Symptoms:** After the detector shipped, a terminal window flashed up and vanished over and over. Around the same time, one "ffmpeg.exe - Application Error (0xc0000142)" dialog appeared.
- **Root cause:** The app runs under `pythonw` with no console, so each console program it starts gets a new console window. Windows 11 hosts those in Windows Terminal, which ignores the `SW_HIDE` that yt-dlp asks for. The screener runs `features.decode` (ffmpeg, via the Chocolatey shim) for every video, once per 30 s, so this went from "during a run you started" to constant.
- **Investigation:** A watcher logging every new top-level window (class + owning process) caught `CASCADIA_HOSTING_WINDOW_CLASS | WindowsTerminal | C:\ProgramData\chocolatey\bin\ffmpeg.exe` exactly when the screener decoded a video.
- **Fix:** `run_server.py` wraps `subprocess.Popen` to add `CREATE_NO_WINDOW` unless the caller asked for its own console. That covers our ffmpeg calls and libraries we don't own (yt-dlp, pydub inside shazamio).
- **Verification:** 2.5 minutes covering 3 screened videos (feature files written) with 0 new terminal windows, against one per video before.
- **Not proven:** 0xc0000142 is a DLL-initialisation failure. It fits a console program failing to start up its window, but it happened once and wasn't reproduced. If it comes back with the fix in place, it's something else.
- **Lesson:** Anything spawned by a windowless app needs `CREATE_NO_WINDOW`, and `SW_HIDE` isn't enough on Windows Terminal.

## B29. Videos labelled on the page trained on blank text (another B27-kind mismatch)
- **Symptoms:** none visible. Found while building the caption text bench (2026-12-01): 91 of 441 labelled videos had an empty title and caption in training.
- **Root cause:** `detector_train.load_clips` takes text from the harvest manifest. Videos labelled on `/train/multisong` that were never harvested got a manifest-less row with no title or caption, while the app scores those same videos on their real stored text (`service.link_text`). So the verdict's 8 caption features read "no text" for them in training only (81 singles, 10 multis).
- **Fix:** `detector_train.link_texts()` fills those rows from `links.metadata_json` the same way `link_text` does (title + caption or description, through `signals.video_text`). 0 blank texts after. The live verdict was retrained with the fixed text on 2026-12-01 (D34; on the real serving path, single-song videos flagged 10.0% -> 8.3%, 2+ songs unchanged).
- **Also seen:** 55 other videos' training text differs from what the app has stored, mostly YouTube videos whose description the harvest kept but the app hasn't fetched yet; `ensure_description` fetches it before scoring, so serving matches.
- **Lesson:** every new way a row enters training (here: labels made on a page, not by the harvest) is a new chance for training and serving to disagree. Check the text a model trains on against the text the app would give it, per row.

## B30. Automatic multi-song runs silently stopped for two weeks (a run stuck as "running")
- **Symptoms:** none visible. Found 2026-12-04 while checking the new detector's flags: 60 flagged, undecided videos qualified for an automatic run, but the last one had started on 2026-11-20.
- **Root cause:** a pipeline run lives in a daemon thread (`pipeline.start` -> `_process`). Its `finally` marks errors as failed, but if the process itself stops mid-run (server stop/restart, a native crash), nothing ever does: run 149 (link 340) stayed `running` from 2026-11-20. The screener's `_auto_run_next` waits while any run is `running` (one at a time), so it waited forever.
- **Fix:** `pipeline.fail_interrupted()` runs at startup, before the screener: every `running` row not in this process's `_PROGRESS` is marked `failed` ("interrupted: the app stopped during this run"). Run 149 was marked by hand (targeted by id, so a run the live app might be starting couldn't be touched).
- **Verification:** on a copy of the DB, the sweep marked 1 row and a second pass 0; on the real DB the screener started automatic runs again within a minute.
- **Lesson:** a status that only a live thread can move forward needs a reset when that thread can no longer exist. Any "one at a time" gate must not trust a row from a previous process.

## B31. Finished items stayed in the Do-later bin forever
- **Symptoms:** (owner, 2026-12-10) open the Do-later bin, press Review on an item, add/reject it: it's still in the bin afterwards, and stays there.
- **Root cause:** nothing ever closed a bin row. `bins.status` has `open | done`, but no code set `done`; only the bin page's "Remove" (a delete) took an entry out. Binning was designed as "non-terminal" (it doesn't decide the item), and the other half, "deciding the item finishes the bin entry", was never written. 34 of the 165 open Do-later entries were already finished items.
- **Fix:** `review.close_do_later_if_done(s, link_id)` at the end of every decision route (add, like, reject, resolve, reject whole item, ignore). It flushes (B14), asks `review.still_in_review` (the picker's own rule, incl. `already_in_behavior`), and if the item has left review sets its open `do_later` rows to `done`. A half-decided multi-song item stays (it's still in review); Skip / Do later again don't touch it; rabbit-hole rows are never closed (exploring comes after). Deliberately not a sweep over all bins: the labelling page files items into Do-later too, maybe to add songs the detector missed, and a sweep would close those at once. The review page now says so next to the buttons when the item is in the bin, and the Do-later button reads "✓ In Do-later bin (snooze again)".
- **Verification:** through the real routes (FastAPI TestClient) on a copy of the DB: single reject -> `done`; multi with one of N discarded -> still `open`, rest discarded -> `done`; skip -> `open`, ignore -> `done`; reject whole item -> `done` while its rabbit-hole row stays `open`; bin page count 165 -> 161; notes render on both layouts. Real DB untouched.
- **Lesson:** when a "set aside" list is added, write down what takes things back out of it, and wire that into every path that finishes the item.

## B32. "Pick at least one playlist first" on a song that's already saved
- **Symptoms:** (owner, 2026-12-10) on a single-song item showing "Saved earlier in: NO LYRICS ALLOWED!!! · Liked Music", pressing "✓ Add to selected" with nothing ticked gave "⚠ Pick at least one playlist first". Other items said "✓ Already in (will be kept)" with a "✓ Confirm (keep where it is, + add any ticked)" button for what is the same situation to the user.
- **Root cause:** two playlist states, two messages, two behaviours. `already_present` (found by the playlist sync, not yet acknowledged) relaxed the pick check (`data-require-pick` off, server `_has_already_present`) and showed Confirm. `added`/`confirmed` (put there through this app earlier) was shown as a separate muted "Saved earlier in" line (added with B23 so a partly failed add wouldn't offer the same playlists again) but nobody tied it to the pick check, so the form still required a tick, client- and server-side. Such a song is already decided, so it's only on screen when the item is opened directly (Review from the Do-later bin, a stay-on-item after a failure, Rejected restore).
- **Fix:** one state for the page: `build_card` gives `saved_in` = already_present ∪ added/confirmed playlists; both review layouts show one "✓ Already saved in (will be kept / stays there)" line and treat it like the old already-in case (Confirm button, "Add to more (optional)", no required pick). Server: `review.is_saved_somewhere` (any of already_present/added/auto_added/confirmed) replaces `_has_already_present` in `/review/add` and in `resolve_item`'s confirm-on-submit. Done playlists stay out of the checkboxes as before (no duplicate adds).
- **Verification:** TestClient on a DB copy, YT health stubbed (no network): saved-through-app song -> one message, Confirm, no pick requirement, empty submit -> "confirmed as already saved", rows unchanged; sync-found song -> same, rows flipped to `confirmed`; unsaved song -> still requires a pick (`nopick`); multi layout shows the single message.
- **Lesson:** when a new UI state is added next to an old one that means the same thing to the user, route it through the same rules (and the same words), not a parallel branch.

## B33. Multi-song run page said "not found on YouTube Music" for songs that were on the item
- **Symptoms:** (owner, 2026-12-13) on a run's page, songs marked "not found on YouTube Music" were, on opening the item, right there in its song list. The owner couldn't find one true not-found case.
- **Root cause:** `runs.found_songs` compared the AI's answer only with the songs the run itself made (`resolution_method == "multisong"`). A run never re-adds a song the item already has (`_add_new_songs` skips the item's titles and drops a copy with the same YouTube Music track), so every song the first detection had already found fell through and got the one fallback label. The same label also went on runs that added nothing on purpose (only one song found). Real DB: 208 such rows over the runs; 125 were already on the item, the rest held back, kept as one song, or the same track under another title (群青 = Gunjou). Zero were really not on YouTube Music: no multi-song song lacks a match.
- **Fix:** the route passes the item's earlier songs; each AI song that isn't a row says why: "already on this item before the run" (with its real YouTube Music status), "held back, not added" (also read from `result.held`), "not added, the item kept its first song", "not added, same track as another song here". "not found on YouTube Music" is now only for a song row with no match. Related: Review's "Found in the video, not on YouTube Music" card looked for `status == "resolved"` with no match, but a failed match sets `status = "unmatched"`, so it could never show; it now includes `unmatched`.
- **Verification:** preview copy: runs 7/8 show the first-detection song as "already on this item" + on YouTube Music, run 5 "held back", run 33's 群青 "same track as another song here"; Review on link 4850 shows the card with its unmatched song.
- **Lesson:** a fallback label in a "why" column must be the reason in only one case; list every way a row can get there.

## B34. Labelling page player stuck at 0:00 until a hard reload
- **Symptoms:** (owner, 2026-12-13) on Train's labelling page, sometimes after the page finished "getting the song" the player showed 0:00 length and couldn't play or seek; Ctrl+F5 fixed it.
- **Root cause:** `train_label.html` gives `<audio-player src="/detfiles/ID.mp3">` from the start, and the player asks for the file as soon as the page opens. For a video whose audio wasn't downloaded yet, that answer was "not found" (the page then polls `/train/multisong/ID/data` until the download is done), and the player never asked again. The hard reload worked because the file existed by then.
- **Fix:** `<audio-player>` got `reload()` (a file player asks for the file again, past any cached answer). `label.js` calls it once the data says the audio is ready, if the page had to wait or the player has no length.
- **Verification:** preview copy, item 4940 (no audio yet): the page waited ~10 s, the first request had failed, the reload gave 0:44 and the player worked.
- **Lesson:** a page that waits for something to be made must not let a part of it ask for that thing before it exists, or must ask again after.

## B35. Every source said "last imported 12 Dec 2026, 08:05"
- **Symptoms:** (owner, 2026-12-13) Setup → Sources showed the same recent date and time for all three files, though no newer file had been given for any of them in weeks.
- **Root cause:** two things. (1) `import_source` sets `last_imported_at = now` on every read, also a re-read that finds nothing new; the Dashboard's "Import / re-import sources" button had been pressed on 2026-12-12 15:05 (app.log: `POST /ingest`, "No new items — sources already imported"), so all three got that time. (2) Setup printed the stored UTC time as is, so 15:05 local showed as 08:05.
- **Fix:** Setup now shows "new items last added <date>" = the newest mention's `created_at` for that file (LINE 1 Nov 2026, iPhone and Obsidian 13 Jun 2026), plus "last checked <date, time>" = `last_imported_at`, both through a new `|local` Jinja filter (`routes/shared.py`, UTC → this computer's zone). No data changed.
- **Verification:** preview copy: the three rows read "new items last added 1 Nov 2026 / 13 Jun 2026 / 13 Jun 2026 · last checked 12 Dec 2026, 15:05".
- **Lesson:** a "last done" date should be stamped by the thing the person means (new items came in), not by any run of the code; and stored UTC times must be shown in local time.

## B36. Buttons and button-looking links were different sizes everywhere
**Symptoms:** On Train, "Retrain now" was smaller than "Label videos" next to it (owner, 2026-12-17). **Root cause:** `base.css`
had `font: 600 0.8125rem/1.4 inherit` on `button, .btn`; `inherit` can't be a family inside the `font` shorthand, so browsers
dropped the whole line. `<button>`s fell back to the browser's own 13.3 px, `<a class="btn">` took the page's 14 px.
**Fix:** separate `font-family/weight/size/line-height` (the designed 13 px for all). **Verification:** both Train buttons 34 px
high, same font size. **Lesson:** an invalid shorthand fails silently; check computed styles, not the CSS text.

## B37. Dashboard didn't warn when the YouTube Music login had expired
**Symptoms:** found in the design-vs-build check (2026-12-16): with an expired token, Review said "not connected" but the
Dashboard didn't. **Root cause:** the Dashboard banner used `client.is_configured()` ("a login file exists"), against
invariant 3 / D11. **Fix:** `connection_health()` like Review, with the "network hiccup" wording when it's transient.
**Verification:** preview copy without a login shows the banner; the faked-connected copy shows none.

## B38. Dashboard odds chart: the smallest bars vanished until a bar-height button was pressed
**Symptoms:** on every load the lowest-chance bars showed as nothing; pressing "Compared to the tallest bar" / "Within each group" brought tiny bars back.
**Root cause:** `drawPool` read the box's height before setting the canvas width. The chart is wider than its box, so a horizontal scrollbar appears only after that, taking 15 px off the bottom (`.pool-chart` has a fixed height, `overflow-y: hidden`): the canvas was 208 px tall in a 193 px window, and every bar under 15 px sat behind the scrollbar. A redraw measured again with the scrollbar there, so it fit.
**Fix:** set the width first (height 1 px while measuring), then read `clientHeight` (`static/js/pages/dashboard.js`).
**Verification:** preview: canvas 193 px = visible 193 px on first load; the sent-once bars show at the 2 px minimum above the scrollbar.

## B39. Ticking a reject tag (or a playlist / choice chip) made the page jump
**Symptoms:** in Review's reject panel, ticking or unticking a tag sometimes pushed the whole column up or down.
**Root cause:** the hidden tick boxes inside chip labels (`.rchip`, `.pchip`, `.seg.pick`, `.theme-card`) were `position: absolute` with no positioned parent, so they were placed against the page, not their chip. When the column scrolled (`split-scroll`), the box stayed behind; clicking the chip focuses it, and the browser scrolled the column to show it (reproduced: 193 → 131 after one click). "Sometimes" = only after scrolling. Ticked chips also turned bold, so a chip could widen and push the last one onto a new line.
**Fix:** the label is `position: relative` and the input fills it (`inset: 0`); a ticked chip changes colour and border only, never weight (`components.css`).
**Verification:** preview, column scrolled to 171: a real mouse click ticks and unticks with the scroll staying at 171.
**Lesson:** a visually hidden input must live inside its own label's box, or focus will scroll to wherever it really is.
## B40. Instagram comments never worked: "Expecting value" in every multi-song run (166 runs)
**Symptoms:** every Instagram run's comments step failed; the last 40 with "Expecting value". The cookies were fresh (exported 2026-12-18, login valid to 2027-06).
**Root cause:** Instagram answers API calls that don't look like its own page's data calls with its whole web app (HTTP 200, ~640 KB HTML, no redirect). `_ig_comments` sent only a few headers, then read that page as JSON.
**Investigation:** comment-tree step 1 (its `docs/SPIKE.md`): one request reproducing the app's call (200, text/html, title "Instagram"), then the same call with the headers Instagram's page sends (`Accept: */*`, `Sec-Fetch-Dest/Mode/Site`, `Origin`, `X-ASBD-ID`, `X-IG-WWW-Claim`, `sec-ch-ua*`): JSON at once, 10/10 reels, no block. No new library needed.
**Fix:** D52: comments now come from the comment-tree tool, which sends those headers, pages comments and replies (replies via `next_min_child_cursor`), and turns non-data answers into plain errors (cookies expired / blocked / comments off).
**Verification:** through `tools.fetch_comments`, a real reel gave 77 comments with replies in 21 s; the run page showed them nested (preview copy).
**Lesson:** a 200 answer can still be the wrong thing: check the content type before parsing, and say what came back instead of the parser's error.

## B41. Someone else's LINE export imported nothing, with no error
**Symptoms:** (found by audit, 2026-12-21) any LINE file not sent by "Anakom" gave "0 new items".
**Root cause:** `line.MSG_RE` had the owner's name written into it; every other sender's line failed to match and was dropped (or glued onto the previous message). The import only reported counts, so 0 looked like "nothing new".
**Fix:** D53: any sender, chosen by setting or worked out from the file; imports name the sender read and warn when a file has messages but none from that name (`runner.line_note`).
**Verification:** owner's PC file identical before/after (8,951 mentions); phone group export 78 of 84 (6 media placeholders skipped), phone 1-to-1 chat 18 (the header's "with" person ruled out); on an empty install a wrong name gives the warning and another person's name reads their 20 messages.
**Lesson:** an import that can silently read nothing needs to say how much it saw.

## B42. A Shazam call that never answered was stored as "no song"
**Symptoms:** #4829's multi-song run on 2 Nov took 41 s per piece and "found" 3 of 63. Failed items had no reason anywhere.
**Root cause:** `ig_fetch.shazam` returned None both for "doesn't know it" and for every error, including its own 45 s timeout; resolvers' `detail` text was never saved.
**Investigation:** seconds per piece over 183 runs: median 1.4, this one 41.5, right at the timeout. Three other runs of that night, replayed slowly, really were unknown music (5 of 60 answered).
**Fix:** D55: `ig_fetch.hear` answers song / none / failed; failed ones wait and are tried again.
**Verification:** 36 checks on a database copy with faked answers, plus one real reel (same song as accepted) and one real photo post.
**Lesson:** a function that turns errors into "nothing found" makes an outage look like data.

## B43. A broken YouTube Music search counted as "not on YouTube Music"
**Symptoms:** a song whose search failed (no internet, an error) was parked as `unmatched` for good.
**Root cause:** `search_top` turned every exception into an empty list, the same mistake as B42.
**Fix:** D56: the search raises; the song waits 10 min and is tried again. Without internet that doesn't count; broken 5 times otherwise -> not found.
**Also found while testing:** YouTube refuses about one song download in four at random (HTTP 403) and gives the same song a moment later. `download_song` tries 4 times with a fresh address; before that, 4 of 45 songs were left uncompared.
**Verification:** 29 checks on a database copy (search broken, no internet, decided meanwhile, swap, settings), real searches and downloads for 40 judged songs.
**Lesson:** when testing a helper that hides errors, look for its siblings.

## B44. The whole app vanished while opening Review ("localhost refused to connect")
**Symptoms:** the page loaded, then the app was gone. Nothing in `app.log` or `server.log`; the Windows Application log had pythonw.exe, `libcrypto-3.dll`, 0xc0000005.
**Root cause (very likely):** `DataApiBackend` kept ONE Google API service, and with it one httplib2 connection, for all threads. httplib2 isn't thread-safe: two threads reading the same encrypted connection corrupt its memory and Windows kills the process. Review asks for "liked" in the background right after loading, so two calls can meet there.
**Investigation:** the crash itself left no Python stack. Reproduced outside the app: 4 threads on one connection to a local HTTPS server died in 4 of 7 runs, two checked for their code: 0xc0000005 and 0xc0000374, both in `ssl.py` `read`. One connection per thread: 0 of 3.
**Fix:** `_http()` gives each thread its own connection; a transient error drops only that one.
**Verification:** the app's own `_do` with 4 threads: 3 runs, ~15,000 calls each, no errors; the real login from two threads at once.
**Not this bug:** the 11-23 Dec crashes with 0xc0000006 = Windows couldn't read the app's files, which fits the USB drive (D:) dropping out.
**Lesson:** an app that disappears without a log line: look in the Windows Application log first.

## B45. The queue stood still on one item that crashed (2026-12-26)
**Symptoms:** 1,439 new items after a LINE update, 2 done, then nothing. The progress bar still said "Looking at reels…".
**Root cause:** the change that made "first 5 results" a setting passed `opt` to `listen._same`, but `_second_song` has no `opt` (NameError). That branch only runs when a proven song leaves a long part uncovered and Shazam hears something there, and the test after the change didn't reach it. The crash ended the pass, and the same item was first in line in the next one: 12 times in 4 minutes.
**Fix:** `ears.opt`. And in `resolve_pending` an item that crashes is written to the log, gets `stop_reason="crashed"` and waits an hour, the others go on (database errors still end the pass).
**Verification:** on the preview copy: 5 items with a crash on the second: the other 4 done, the crashed one not first in the next pass; the real Short is found, proven by sound.
**Lesson:** after changing a function's parameters, look for undefined names in the whole app (a small `symtable` script did it in a second); a loop over a queue needs its own guard per item.

## B46. "Searched for: my note by some artist" (2026-12-26)
**Symptoms:** a typed note showed "Searched for: <the note> by <artist>", though the note named no artist.
**Root cause:** `match.store` wrote the result's artist into `songs.artist` when the search had none. Harmless while that was the name shown, but since D62 `title/artist` mean "what was searched for". Worse than the wording: "right name, wrong result" (`again.search_again`) then searched with the wrong result's artist.
**Fix:** `artist` holds only what was searched for; the result's is `yt_artist`. What needs an artist to compare or learn by (duplicate check by name, playlist suggestions) uses `Song.singer` = artist, else yt_artist. `session._give_back_artists` moves the old ones at the start (notes, Spotify titles, old captions, originals). The search's artist now beats the channel's name ("SomebodyVEVO").
**Verified** on a copy: 899 songs moved, none lost, a second start changes nothing, the same suggestions and duplicate keys as before, a new note comes out right.
**Lesson:** when a field gets a stricter meaning, look for everything that writes it, not only what shows it.

## B47. History showed UTC times, 7 hours behind (2026-12-26)
**Symptoms:** adds made in the evening showed as morning; adds before 07:00 stood under the day before. The Logs were right.
**Root cause:** the database stores UTC and SQLite gives times back without a zone. The `|local` filter existed since the source list had the same mistake, but History, the multi-song runs list, AI activity and the bins' "since" formatted the raw value.
**Fix:** `app/web/times.local` is the one conversion, used by `|local`, `runs.when` and History (day headings too). It takes the time zone of the computer the app runs on.
**For other people:** no setting on purpose: the app runs on its user's own computer, whose clock is already right, also when travelling. It would only be needed for an app on a server elsewhere. Times inside LINE exports are the phone's own and stay as written.
**Verified** in four time zones (this computer, UTC, New York, Berlin), with a second way of working out each time.
**Lesson:** never call strftime on a stored time in a template or route; `|local` or `times.local` first.

## B48. Hundreds of Instagram posts "couldn't be opened" in a row (2026-12-26)
**Symptoms:** posts stood still at 310 found while "couldn't open" climbed past 600. The owner noticed; it looked like blocking.
**Root cause:** `instagram.com/share/<code>` is a short link with a code of its own that sends you on to the real reel or post. `urls.py` took that code for the post's (`/p/<code>`), so the finder asked for posts that don't exist (404, "gone"). In the code from the start; it showed when a phone export brought in about 600 of them at once. The per-hour record gave it away: every working code has 11 characters, the failing ones 9 or 10.
**Fix:** the item keeps the share link; `resolve/share.py` follows it (no login, at the label reads' pace), then the item gets its real kind, link and key, or goes into the item you already had with all its messages, bins, tags and notes. `share.give_back` repairs old ones at the start, from the text that was sent.
**Careful:** with only half of a browser's headers Instagram answers 200 and no address. The share page must be asked like a browser opening a page.
**Verified** on a copy: 627 given back, all real ones tried opened (reels and posts), a double merges, no internet and an objection wait, nothing sent gets lost.
**Lesson:** "gone" from one site for hundreds in a row is a question about our link, not an answer.
