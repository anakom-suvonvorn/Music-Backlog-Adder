# Multi-song runs, run detail, History, Logs, LLM: full feature survey

Last updated: 2026-12-12. Templates `multisong_list.html`, `multisong_debug.html`, `history.html`,
`logs.html`, `llm.html`. Every item below needs a place.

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
