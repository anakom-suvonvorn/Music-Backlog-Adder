# Plan: filters, "several songs" switches, one Settings page
_Last updated: 2026-12-25. APPROVED 2026-12-25 ("sure" to: build in this order, starting with the filters). Their words: `data/notes/2026-12-25_settings_filters_notes.txt` (local)._

## Facts (checked 2026-12-25)
- **No GPU is used anywhere in the app** (onnxruntime on the CPU); only training needs one. The background check and automatic runs were switched off 2026-12-10 at the owner's ask, because of the weak borrowed laptop.
- **Prediction** ("several songs?"): 1-5 s per item, only marks. Since step 4 every new item gets it directly, whatever the two switches say (`predict_several`).
- **"Check new videos in the background"** now only matters for older items (139 undecided ones without a score) and for scoring again after a new model.
- **"Run the finder by itself"** is the full run. 175 automatic runs on the old laptop: median 6 min, about 5 of it reading on-screen text. A 59 s reel on this laptop: 2 min, 74 s of it text. 39 of the 175 runs ended with 0-1 songs. 81 flagged items wait for a run; the limit is 10 a day.
- **Match words exist on 288 songs only** (270 proven, 6 name fits, 12 check); the other 4,447 were matched before the sound check.

## A. Filters: one list, used by Explore and by Review's chooser
Today: Explore has state, kind, status, found by, source, times, dates, search, order (one choice each). Review has bins, kind, source, tags, times, dates, order (several ticks); it only carries Explore's other filters along, hidden.
- Define every filter once (key, label, choices, condition, where it applies); both pages draw it. Several ticks everywhere, with counts.
- New: **match** (proven / name fits / check this / picked by you / not checked yet), **heard** (proven, twice, once), **several songs** (predicted, also heard, finder ran), **why it stopped** (gone, no answer...), **has a song label**.
- Review leaves out only what can't be waiting for review (decided items).

## B. Several songs: keep the order, clearer switches
- Prediction stays last. In front it would save about one Shazam call, and an item would be left empty when the prediction is wrong or the day's limit is reached. No front/back setting, no "no model" switch.
- Three switches: "Notice several songs" (new items), "Find all of them by itself" (+ how many a day), "Also check older items".
- Recommend all on, on this laptop too.

## C. One Settings page (Setup + Preferences together)
- Name: Settings. `/setup` and `/preferences` forward. Update the guide, notes and the restart text.
- Sections: Connections, Your files, Finding the song, Several songs, YouTube Music match, Playlists, Review, Look, App. Settings used by both finders (Shazam gap, longest video, kept sound) go in "Finding the song" under "Shared", and Several songs links there.
- Each section: the everyday options first, the fine-tuning numbers folded under it.
- Search at the top filters while typing, over names, descriptions and extra words; the found rows keep their section heading and can be changed right there.
- Each setting is described once in `settings_spec.py` (section, name, description, extra words, everyday/fine-tuning): page, search and guide come from it, so a new one can't be added without a place.
- "Your files" loses its box: rows with dividing lines like everywhere else.
- Survey both pages (every button, state and variant) before building.

## Order
A, then B with C, then step 5 of `PLAN_SINGLE_SONG_REWORK.md`.

## How C is built (decided while surveying, 2026-12-25)
- `app/settings_page.py`: SECTIONS > groups > rows (key, name, hint, extra search words, control labels, `fine`). Number limits and on/off come from `settings_spec.SPEC`. Every SPEC key must be placed exactly once or be in `ELSEWHERE`, or the app refuses to start.
- `templates/settings.html` draws it; hand-made parts are blocks in `templates/_settings/*.html` (ytm, instagram, ai, files, playlists, copies, tries, matching, caption, passes, look, app).
- `/settings` is the page; every `/setup/...` and `/preferences/...` address becomes `/settings/...`; GET `/setup` and `/preferences` forward. Old #tabs keep working (ytm -> connections, sources -> files, multisong -> several).
- `pages/settings.js` = old setup.js + preferences.js + search (filters rows over all sections; "/" focuses, Esc clears).
- After building: replace "Setup"/"Preferences" in texts, guide, README, CLAUDE.md, memory `feedback-restart-button`; delete setup.html, preferences.html, their js; `scripts/build_guide_data.py:220` reads setup.html.
- C code written 2026-12-25 (settings_page.py, settings.html, _settings/, pages/settings.js); next: test in the preview, then guide/README/CLAUDE texts.
- Committed; still to check in the preview: search, saving, 683/1366/2560 px, Review/Explore at 683. Then D59 (filters) + D60 (Settings) in DECISIONS, guide, README, CLAUDE.md, build_guide_data.py:220, memory feedback-restart-button (now 'Settings → App → Restart the app'), rerun guide data.
