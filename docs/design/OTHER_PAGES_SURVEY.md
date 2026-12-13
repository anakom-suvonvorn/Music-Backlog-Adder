# Multi-song runs, run detail, History, Logs, LLM: full feature survey

Last updated: 2026-12-12. Templates `multisong_list.html`, `multisong_debug.html`, `history.html`,
`logs.html`, `llm.html`. Every item below needs a place.

> **Built 2026-12-13 (D44).** This survey describes the page *before* the redesign, as a record of what it had to keep. The routes it names are now in `app/web/routes/` (D46), not `app/main.py`.

## Multi-song runs (`/multisong`)
- Explanation (comments -> on-screen text -> windowed Shazam -> AI combine; start a run from Rejected
  "Find all songs").
- Table: when, item (kind, links to the original; text notes show text), status pill, result
  (summary) or, while running, a live label + progress bar (polls `/multisong/progress` every 1 s;
  reloads when a run finishes), actions: inspect, Re-run (replaces this run), Back to rejected
  (confirm: detected songs discarded, songs already added kept). Running rows: "processing".
- Empty: "No runs yet". Pager.

## Run detail (`/multisong/{id}`)
- Title "Multi-song run #N", status pill, summary; YouTube embed, or "open reel" link for Instagram.
- Result: songs found (title - artist, confidence %, matched / no YT Music match), "review" link per
  song (opens the item); "No songs produced"; AI reasoning.
- Step-by-step trace, one card per step with number, name, time in ms, AI model if any:
  - download: raw output text.
  - comments: source, error, count, scrolling list.
  - ocr: frames extracted (fps, cap), how many had text, how many fed to the AI; the exact JSON fed;
    a scrolling grid of frame images with time and the text read from each.
  - shazam: passes (window / stride), clip count, mode, parts skipped as no music (gap model or
    silence); table: window, pass, result (title - artist / no match), a small audio player per clip.
  - auto_guard: recognised N of M windows vs the floor, songs heard; held back or applied.
  - AI steps: songs concluded (title, artist, source, confidence), reasoning; fold-out with the prompt
    and raw output.

## History (`/history`)
- "Every add (manual + auto)". The text says auto-adds "can be reviewed and reverted here", but there
  is **no revert button** today. One row per song per review action (several playlists collapsed).
- Columns: when, song - artist, playlist chips (+ "N playlists"), mode, confidence %, action.
- Empty: "No adds yet". Pager.

## Logs (`/logs`)
- Last 200 / 400 / 1500 lines, refresh; where the file is, and that server/yt-dlp noise is in
  `data/server.log`. One big monospace box, newest at the bottom.

## LLM activity (`/llm`)
- Title "LLM activity (except multi-song llm use)"; mode, local (Ollama) on/off + model, API key set.
- Tasks explained: clean_query (messy note -> song), multi_song, classify_music.
- Table: when, task + mode used, input (first 400 chars), output (first 400 chars, green). Empty: "No
  LLM calls yet (only when mode is not pure_only and a code step fails)". Pager.

## Problems today
- Emoji; raw codes (status, task names, step names like ocr / auto_guard); the History revert promise;
  the run detail is one very long page with every step open.

## Owner's notes on the mock (2026-12-12) and the answers
- **History undo (owner: yes, but you must be able to check first):** each automatic row gets "Check": it opens the source item (title, kind, open original, the same player), how the song was found (method + how sure, link to the multi-song run if any), the song itself with the player, then "Keep it" (marks it checked) or "Undo this add" (takes it out of the playlist, back to Review). Filter chip "Automatic, not checked yet (N)". Needs: a checked flag on add history rows.
- History dates: rows grouped under day headings (Today, Yesterday, 11 Dec 2026), only the time on each row.
- Liked: today a separate row (mode like, playlist Liked Music). New: same row, a heart "Liked" chip next to the playlist chips.
- Runs list: every item gets the ↗ open-original link like the bins.
- Run details: show every step opened up; Shazam clip rows use the full player (seek, volume, speed) for the clip being played; "12 s every 6 s" reworded (clips 12 s long, a new one every 6 s, so they overlap).
- **Songs the AI concluded but not found on YouTube Music** (e.g. "Last Summer Whisper · Anri"): today they never reach Review. New: Review's multi-song page lists them as "Found in the video, not on YouTube Music" with "Search for it" (fills the search box with title + artist) and Copy.

## Round 3 (2026-12-12): what the owner actually meant, and the real run data
- **Corrections to round 2:** the "date" comment was about **Logs**, not History (History's day headings stay; the owner likes them). Logs now get a date line whenever the day changes ("── Today · Fri 12 Dec 2026 ──"), so a line shows only its time; hovering a line shows its full date. The "confused?" comment was about a note under the clip list, not "12 s every 6 s"; the long reworded sentence is gone.
- **What a run's trace really holds** (checked in `app/multisong/pipeline.py` and real run #176 in the DB, not guessed):
  - download: metadata only (title, uploader, length, caption). No log. Shown as a small label/value list.
  - comments: source, the comments, or an error (Instagram often fails: "Expecting value…").
  - ocr: frames extracted (1 per second, cap 120), frames with text, each frame's image + text, and the exact per-frame text sent to the AI (`per_frame`).
  - shazam: mode (`smart`, `smart+fallback`, `exhaustive`). Smart = the detector cuts the audio into parts, skips no-music gaps (gap model), and listens to one 10 s clip per part (up to 3 tries for parts with no hit); the window/stride pairs (10 s / 5 s, 5 s / 2 s) only apply to the full sweep. Shown short, like today: "Smart · 4 parts · 10 s clips · skipped as no music: 0:51–1:04", or "Every clip · 10 s / 5 s · 5 s / 2 s · 120 clips".
  - AI combine: "AI concluded N songs: "reasoning"", each song with its source + %, and fold-outs for the prompt and the raw answer.
  - auto check: recognised x of y clips, songs heard, floor; held back or applied.
- **Clip players sit in the clip's own row** (time | result | compact player: play/pause, time, seek, volume, speed), like today's one-line `<audio>`, not on a row underneath.
- **Two undos on History's Check panel:** "Undo this add…" (out of the playlists, item back into the random pool) and "Undo and review it now" (the same, then opens that item's Review page to listen and add the right song by hand).
- **Our own link icon replaces the ↗ arrow everywhere** (it rendered as an emoji, off-theme): a line icon of a box with an arrow leaving it, theme muted colour, accent on a soft tile on hover. One inline SVG in the app. Component "Open original (link icon)" on the board; all 22 arrows swapped.
- **Whole-video timeline for smart Shazam (owner's idea, 2026-12-12):** in a smart run's Shazam step, between the "Smart · 4 parts…" line and the clip list: one player for the whole video (runs keep `data/multisong/<run>/media.mp3`), then a Train-style waveform timeline showing the detector's parts (coloured bands), the no-music gaps (grey), the detector's cut lines, and the clips above it in their part's colour (filled = Shazam heard a song, dashed = no match; retries go in a second lane). The clip under the playhead is outlined on the timeline and highlighted in the list. List rows lose their own players and get "Play from 0:16" instead. Full-sweep runs have no parts, so they keep the plain clip list.
  - Saved per run today (shazam step `input`): `segments`, `gaps`, `cuts` (= the detector's probe cuts), `p_multi`, model + gap-model versions. **Not saved: the detector's curves** (`pred["probs"]`, the gap model's no-music probs). So old runs show the "Detector's curves" switch greyed out; we never re-run today's detector on an old run. **To build:** save both curves (and `step_s`) in the shazam step from now on (a few hundred numbers per run), so new runs can show them.
