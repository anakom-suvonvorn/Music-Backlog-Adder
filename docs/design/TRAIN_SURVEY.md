# Train + labelling pages: full feature survey (before the redesign)

Last updated: 2026-12-12. Templates `train.html` (108 lines), `train_label.html` (390 lines). Routes in
`app/main.py`: `/train`, `/train/retrain`, `/train/retrain-gaps`, `/train/job-progress`,
`/train/multisong`, `/train/multisong/filters`, `/train/multisong/{id}/do-later`,
`/train/multisong/{id}/data`, `/train/multisong/label`. Options: `app/multisong/detector/service.py`
(SORTS, STATES, TALK, GUESS). Every item below needs a place.

> **Built 2026-12-13 (D44).** This survey describes the page *before* the redesign, as a record of what it had to keep. The routes it names are now in `app/web/routes/` (D46), not `app/main.py`.

## Train (`/train`)
- Title "Training": models the app learns from your decisions, one section each.
- **Multi-song detector** section: message (`?msg=`, e.g. after training); 4 numbers: videos
  screened, flagged multi-song, waiting to be screened, labelled by you here.
  - "Label videos" (to the labelling page, with your last filters and order).
  - "Retrain now" (rebuilds from all labels; uses the GPU, takes a while). Disabled when there is no
    training environment (`.venv-train`, with a note pointing at `requirements-train.txt`) or a job runs.
  - While a job runs: "<job> running…" + a live log box (polls `/train/job-progress` every 2 s); at the
    end the page reloads with "Training finished; the new model is live." or "Training ended without a
    new model; the previous one is still in use."
- **Current model**: none yet -> "No model trained yet. The app keeps using the full Shazam sweep and
  doesn't screen anything." Else: trained date, counts (multi, tagged by you, single, clip pool), a
  table per approach (AUC, avg. precision, recall at 80% precision), the operating point (flags at X%,
  catches Y% of multi-song videos, Z% of flags are right), smart Shazam (finds X% of the songs the
  full sweep finds using Y% of the windows).
- **No-music gaps** section: explanation; 3 numbers (videos marked, of them with no-music parts,
  seconds of no music); "Train gap model" (seconds; only goes live if it passes its safety check),
  disabled without the training environment, while a job runs, or below the minimum (N videos with
  gaps and N seconds, with a note); result: in use model <version> / "Last training didn't go live:
  <why>"; held-out results (no-music caught, music wrongly called a gap, Shazam hits that would have
  been skipped, songs lost).

## Labelling: "Where is each song?" (`/train/multisong`)
- Header + "back to Training". Status line: what is shown (order + filter words), N videos match, so
  far N multi / N single / N with songs marked, "Change the last one" (after saving).
- **Filter and order** (fold-out, open when nothing matches), saved as a setting:
  - Order (8): known multi first then most likely; most likely first; model least sure first; least
    likely first; longest; shortest; most talk / no music first; shuffled (same order each time).
  - Which videos (5): not labelled by you yet; labelled by you, songs not marked yet; only
    auto-labelled; songs already marked (to check or fix); everything.
  - Length in minutes from/to + quick picks: under 1, 1-2, 2-4, 4+, any.
  - Talk / no music (4): any; almost none (<5%); some (10%+); lots (30%+).
  - Model's guess (3): anything; likely multi-song; likely one song.
  - "Only known multi-song" tick. Apply, Reset. Explanation text (filters combine; the "not marked
    yet" list; length/talk only for analysed videos).
- Nothing matches: "No video matches these filters. Change them or press Reset" / "Nothing to label
  yet. Items appear once the screener has scored them."
- **The video**: kind, "open original", the model's guess ("model says 78% multi-song"), "Do later"
  (no reload; becomes "In Do-later bin"; "failed, try again"), the video title, "You labelled this
  multiple songs / one song, with N sections marked / songs not marked yet".
- Loading "Getting the audio…" (polls every 2 s); failed: "Couldn't download this video's audio
  (deleted or private). You can skip it."
- **Player** (audio controls) + **timeline** (140 px): loudness bars, Shazam matches as bars on top,
  marked songs as coloured blocks numbered, no-music as hatching, song changes as dark lines, the
  model's guessed changes as dashed orange lines (only before marking), playhead.
  - Drag across = mark a song; drag an edge = resize (where two songs meet both move); click = play
    from there; right-click = play from there; double-click inside = split; double-click a line =
    join; S = song starts/ends here; C = split at playhead. Marks snap within 1 s to ends/edges.
  - Legend + "show what the detector sees" (chance-of-song-change line, chance-of-no-music fill;
    remembered).
- **Parts list**: per part: colour, "Song N" picker (or new), time range (click plays), "same song as
  before" (joins), remove. Summary: "N songs · N song changes · no music: a-b, ...".
- Tools: Song starts here (S) / Song ends here, Split at playhead (C), Start from the orange lines
  (hidden if the model has none), Start from Shazam's matches (hidden if none), Clear.
- **Sticky bottom bar**: nothing marked -> "Multiple songs (without marking them)", "Just one song";
  marking -> "Save the songs (N songs)"; always "Skip for now" (comes back after N more) and "Can't
  tell (don't show again)". Saving with a song still open closes it at the playhead.

## Problems today
- Emoji everywhere; the instructions are one long paragraph; the model table is jargon (AUC...);
  the filter form is a wide row of selects; buttons all look alike; song colours hard-coded.
- This laptop has no GPU / training environment: Retrain and Train gap model are disabled here.

## Owner's notes on the mock (2026-12-12) and what was done
- Play/pause must be icons everywhere (were text in some mocks). Done across the board.
- **Own audio player** (replaces the browser's): play/pause icon, time, seek bar, volume that slides out on hover (click = mute), **playback speed** button (0.5x-2x, remembered; the owner uses it). Same player on Review and labelling. The old menu's Download is dropped unless wanted.
- No "no music" text on the timeline (grey only; short gaps can't fit text).
- Detector view: no-music chance is a per-second curve (filled), song-change chance a line.
- Labelling filter boxes shown (Order 8, Which videos 5, Length quick picks + from/to, Talk 4, Model's guess 3).
- Explained: Model's guess = filter by the model's line (live threshold 0.326 in data/detector/model/meta.json, so ~33%), unscored videos drop out; Order = sort of what is left. Only known multi-song = `_known_multi()`: tagged "multiple not just one" or found by a multi-song run (harvest manifest).
