# Plan: make a fresh clone work for anyone

_Written 2026-12-21 after the owner asked "can other people clone it and use it?". Plan only, nothing changed yet.
Checked against the code on 2026-12-21; each finding names the file._

## 1. What a newcomer hits today (in the order they'd meet it)

| # | Where | What happens to someone who isn't the owner | How bad |
|---|---|---|---|
| 1 | `app/db/session.py` `_seed_sources` + `config.DEFAULT_SOURCES` | On first start the app creates **three sources named after the owner's files** ("LINE - Music stuff", "From iPhone notes.txt", "music to add to da playlist.md") pointing at files they don't have. Setup → Sources lists them as "nothing imported yet"; pressing "Update with a newer file" on one works (it writes the file first), so it's confusing rather than broken. | confusing |
| 2 | `app/ingest/line.py:24` `MSG_RE` | The LINE reader only accepts messages whose sender is exactly **"Anakom"**. Anyone else's export imports **0 items, with no error**. | **broken, silently** |
| 3 | `app/ingest/line.py` (format) | Only one LINE export layout is understood: date lines `2025.11.12 Wednesday`, message lines `00:54 Name text`, and the English "Message unsent.". LINE's export looks different between the PC app and the phone apps, and by language (e.g. `2025/11/12(Wed)`, tab-separated `00:54\tName\ttext`, Thai text). Unknown how many of those exist; we only have the owner's file. | may break for some |
| 4 | `app/multisong/detector/` (`data/detector/model`, `data/detector/caption`) | The trained detector and caption model live in `data/` (not in git), so a clone has none. `model.available()` guards it: the multi-song finder falls back to the full sweep (works, slower) and Train shows "no model yet". Not broken, but the README doesn't say so. | fine, undocumented |
| 5 | `comment-tree` (D52) | Installed from the sibling folder `../comment-tree`; a clone doesn't have it. `tools.fetch_comments` falls back to the old code: YouTube 25 flat comments, and Instagram **fails again** there (the old request still lacks the browser-like headers that fixed it in the tool, B40). README doesn't mention it. Fix: give the fallback the same headers (small). | fine, undocumented |
| 6 | `app/web/routes/dashboard.py:110` `POST /ingest` | A leftover route: nothing on any page calls it any more (the Dashboard's import button is gone). Harmless, but dead code. | tidy-up |
| 7 | `Start Music Backlog Adder.bat`, `pythonw`, PowerShell | Starting/stopping is **Windows-only**. The app itself is plain Python and should run elsewhere with `python run_server.py`, but nobody has tried. | scope choice |
| 8 | README "Install" / "Secret files" / "Connect YouTube Music" | Already good: requirements, ffmpeg, Node, the `*.example.*` secret files, the auth modes. Missing: "first run: add your sources", the detector note (4), comment-tree (5), the LINE name (2). | docs |

Not a problem (checked): no absolute paths to the owner's folders in `app/`; secrets and `data/` are git-ignored with
example files committed; settings defaults are generic (the one owner-ish default, `llm_local_model = qwen2.5:3b`, is
just a model choice).

## 2. The fixes

**A. LINE sender name (fixes 2).** New setting `line_sender_name` on Setup → Sources ("Your name in LINE").
- Empty (a newcomer): the reader **works it out from the file**, taking the sender with the most messages, and
  Setup shows who it picked ("Reading messages from: X, 1,234 messages; others in this chat: …") with a box to change it.
- The owner's DB gets "Anakom" saved once (migration-style seed), so nothing changes for them.
- `line.parse(path, sender=None)`; the runner passes the setting. Content hashes don't include the sender, so
  re-importing the owner's file adds nothing (invariant 7; verify "re-import → 0 new").
- If a file has lines but 0 are read, the import says so ("found 3,201 messages but none from X: is that your
  name in LINE?") instead of a silent 0.

**B. LINE formats (fixes 3).** Make the date line accept the common variants (`2025.11.12 Wed…`, `2025/11/12(Wed)`,
`2025-11-12`), message lines with spaces or tabs, and "unsent" in any language (skip the message rather than match
English). Needs real samples: the owner can export a tiny test chat from the PC app and the phone app to confirm;
without samples, build only what's certain and say which formats are covered.

**C. No owner sources on first start (fixes 1).** `DEFAULT_SOURCES` becomes empty; Setup → Sources' empty state
already says "Add your first file below". The owner's existing sources are rows in their DB and stay as they are.

**D. Remove the dead `/ingest` route (fixes 6),** after checking nothing (pages, scripts, guide) refers to it; the
guide's route table is rebuilt.

**A2. Comments fallback (5):** give `tools._ig_comments` the browser-like headers too, so Instagram comments work even without comment-tree.

**E. README "First run" section (fixes 4, 5, 8):** install → start → Setup: connect YouTube Music, pick playlists, add
your sources (with your LINE name) → Review. Plus: "the multi-song detector starts untrained (full sweep until you
label and train)", "comments use the optional comment-tree tool if installed next to this folder", "Windows is the
tested platform".

**F. A fresh-start check (proves it).** Run the app against an **empty data folder** (a new `MBA_DATA_DIR` switch in
`config.py`, which today always uses `<project>/data`; small, like the preview copy's switch) and walk the first-run path in the preview browser:
every page opens with no data, Setup's empty states make sense, adding a LINE file with a different sender name
imports it, Review says "nothing yet" cleanly. Fix whatever breaks. This is the real answer to "does it work for
anyone".

**G. (Choice) other platforms (7).** Leave Windows-only and say so (suggested), or add a `start.sh` too (untested: there's no Mac or Linux here).

## 3. Order
A (+ its check on the owner's file) → C → D → F (fresh-start check, fixes as found) → B if samples come → E (README
last, describing what's true) → docs (D53, BUG_HISTORY for the silent-0 import, guide `sources.html`, guide data,
NEXT_SESSION).

## 4. Owner's choices
1. LINE name: auto-detect the most frequent sender when empty (suggested), or always ask?
2. LINE formats: send two tiny test exports (PC + phone) so B can be built for real, or skip B for now?
3. Platforms: Windows-only, stated in the README (suggested)?
