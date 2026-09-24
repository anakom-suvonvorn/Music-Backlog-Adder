# BUG_HISTORY

_Every significant bug we've solved, so we never re-debug it. Newest-ish at the bottom of each cluster._
_Last updated: 2026-08-14._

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
