# Setup page: full feature survey (before the redesign)

Last updated: 2026-12-12. Template `setup.html` (468 lines); routes `/setup*` in `app/main.py`
(llm-test, ig-progress, match-progress, rematch, retry-unmatched, reprocess-instagram, cache-progress,
auth-mode, sync-playlists, refresh-caches, stop-server, oauth/start, oauth/poll, source/update,
source/add, verify-added, select-playlists, settings). Every item below needs a place.

> **Built 2026-12-13 (D44).** This survey describes the page *before* the redesign, as a record of what it had to keep. The routes it names are now in `app/web/routes/` (D46), not `app/main.py`.

## Top
- Message after any action (`?msg=`): LLM test result, N songs queued for re-matching, N failed queued,
  reels queued, auth mode set, playlists synced, caches refreshing, source updated (+N new items,
  resolving in the background) / added / not found / unknown type, re-check results, saved.
- **Playlist caching progress** (shown while a cache refresh runs; polls every 1 s): one bar per
  playlist (cached / total, done tick, failed), then "Done: duplicates flagged & preferences learned",
  "Re-checked N added songs, reverted N phantom adds back to review", or the error.

## YouTube Music
- Status, checked live: connected / network blip (warning) / not connected + reason; "active mode".
- Network blip box: not a login problem, the app retries, reload link.
- Not connected box: "Reconnect YouTube" (device-code flow: open URL, enter code, approve; the page
  polls every 4 s: Connected (reload), code expired, error). When connected the same button sits in a
  fold-out "Reconnect / switch Google account".
- "Sync my playlists".

## App
- Runs in the background; open with the Start shortcut; "Stop the app (shut down server)" (confirm).
- Tip: "Open DB Studio.bat" to browse the database.

## Sources
- Table: name, type, items, last imported, "update with newer file" (file picker + Update).
- Empty: "No sources yet." Add a new source: name, format (LINE chat export .txt / iPhone notes or
  plain text .txt / Obsidian markdown .md), file, "Add source".

## Instagram (reels)
- Cookies found / missing (export to `instagram_cookies.txt`).
- Explanation of stage 1 (what song: Shazam + caption) and the bar's words.
- Live progress (polls every 3 s): processed / total %, auto-resolved (Shazam N, caption N), manual,
  failed, queued; "No Instagram reels yet".
- "Re-try only the failed + manual reels" (disabled without cookies) + note.

## LLM (AI helper)
- Mode (pure_only = off / local / api / auto). Local (Ollama) reachable + models, or how to start it.
  API (Anthropic) key set, or where to put it. "Test LLM".

## Stage 2: Match (find songs on YouTube Music)
- Explanation; live bar (matched / total, waiting, couldn't match).
- "Retry only the failed (unmatched) songs"; "Re-match ALL songs" (confirm) + note.

## Auth method
- Radio table: hybrid (recommended), oauth, cookie_manual, cookie_auto, each ready / not set up +
  description; "Use selected mode"; fold-out "How to set each up" (scripts to run).

## Playlists to sort into
- Tick list of all playlists (scrolls); "No playlists yet, sync first"; "Save selection (+ refresh
  cache & learn from them)".
- "Refresh playlist caches now"; "Re-check my added songs (fix phantom adds)" + notes.

## Settings (one form, one "Save settings")
- Instagram strategy (fingerprint + caption / max scrape); LLM mode; LLM difficulty threshold; local
  model name; auto-add on/off; auto-add threshold; already-in-playlist songs (show marked, confirm /
  skip); dedup match (videoId only / videoId + name); picker stepdown; song popularity bonus;
  already-in factor; Dashboard "Others" folding (threshold / coverage) + threshold, coverage, buffer;
  Skip/Do-later snooze (by items / minutes / off) + amount; labelling "Skip for now" count.
- Multi-song detection: OCR frames per second; OCR max frames.
- Automatic detection: Shazam mode (smart / exhaustive); skip parts with no music; screen videos in
  the background; seconds between screened videos; run the pipeline automatically on flagged videos;
  max automatic runs per day; minimum Shazam hit rate.
- Shazam window passes: rows of window + stride (seconds), remove, "Add a window pass".

## Problems today
- One very long page mixing connection, data, maintenance and ~30 settings in one form; jargon
  (stepdown, dedup, OCR, stride, pure_only, cookie_manual); emoji; "Stage 1 / Stage 2" split across
  the page; Auth method far from the YouTube Music status; Preferences (theme, D42) needs a home.

## Owner's notes on the mock (2026-12-12)
- Reconnect code step gets a Copy button. Done.
- "Instagram strategy" / max_scrape: checked, never built (`app/resolve/instagram.py` falls back to fingerprint + caption), so the choice is dropped from the UI.
