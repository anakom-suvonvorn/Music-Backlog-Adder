# Design vs build: where the rebuilt pages differ from the Figma board

_Last updated: 2026-12-17 (fixes applied; see "Status" below)._ Originally checked 2026-12-16. Checked page by page: each Figma frame (file `mtZNsnFoRuCnoHMGYUnEz1`, page "Step 2: site look")
next to the built page in the preview copy (`scripts/run_preview.py` on 8079, and `scripts/run_preview_connected.py` on 8080,
which pretends YouTube Music is connected so the full Review layout shows). 1366 px wide, Lime dark (the preview copy's theme)._

**Verdicts:** **Fix** = the build is worse; make it match the design (or fix the bug). **Keep** = the build differs but is as good or
better. **Your call** = either is reasonable; my lean is given.

Overall: most pages match their design closely (Review single-song, Dashboard layout and filters, bin pages, Train, labelling,
Setup tabs, Preferences, Multi-song runs, run details, History, Logs, AI activity). The real gaps are the multi-song "search and add",
the Tags page, a few counts that disagree, and internal names showing where plain words should be.

## Status (2026-12-17, owner's answers)

- **Done:** 1 (searched songs are real cards, with a note), 2 (one shared list of found-by names; only `oembed` -> "video title"
  and `text` -> "your note" really change, plus Dashboard now says the same words as Review), 3 + 4 (Tags: readable rows with
  the full description, click a name/description to edit, saves on click-away, aligned columns, "See songs" / "Review these";
  stacks the description under the name whenever the list is narrow), 9 (gap model "trained 5 Nov 2026, 17:53"),
  10 (Retrain greyed out without an NVIDIA card; the button size difference was a site-wide CSS bug, B36), 11 (add-source on
  one line, equal heights, two tidy rows when narrow), the Dashboard banner (B37).
- **Done 2026-12-17 (later):** 5 Manual bin "Couldn't open · 520" tab (header 1,391 = Review these 1391); 7 Explore: readable
  item names (as the bin pages, `items.item_title`; never-opened links shortened to `instagram.com/p/…`) + a link icon on every row;
  Do later rows show where they stand (D48: Detection was wrong → Restore & review, etc.). Tags lists scroll on their own again on wide
  screens (class clash with Review's `.tag-list`; the Tags page list is now `.tag-rows`).
- **Open (owner decides):** the 33 Do-later entries with nothing left to review: 32 of them have labelling data, so they were most
  likely filed by the labelling page's own Do later button ("mark the songs later"), not for review. Not closed. Better fix: give
  the labelling page its own "label later" list instead of sharing the review bin.
- **Dropped:** 8 the odds donut (all "Others" is expected while every chance is under 1%).

## The ones worth fixing

| # | Page | What's different | Why it's different | Verdict |
|---|---|---|---|---|
| 1 | Review (multi-song item) | **A song you search for stays inside the "A song is missing?" box**, under its own search bar, with "Back to results" and Remove on the search row. In the design (frame E, card 4 "Gira Gira") it **joins the song list as its own numbered card**, like the detected songs: number, title + artist, "you searched · You added", play row, "Add to" chips, Like, Remove, and a note. A searched song also **can't take a note** (the server doesn't accept one for it). On a single-song item, "Add as another song" already works the way the design wants. *(You spotted this one.)* | The build reused the old page's "search slots" for this part instead of the new card layout. | **Fix**: the search box stays in "A song is missing?", but picking a result adds a normal song card to the list (with a note field, saved with Confirm). |
| 2 | Review, Dashboard | **"Found by" shows internal names**: `oembed`, `ig caption`, `text`, `variant original`, `multisong`. Review shows them under the song title ("oembed · 58% sure"); Dashboard shows them in Explore's "Found by" column and in the "How songs were found" card. The design uses plain words (Shazam, caption, title, search). | Review's label list only covers some methods (5 of the 9 in your data are missing), and the Dashboard shows the raw names. | **Fix** (bug): one shared list of plain names, e.g. video title, reel caption, your note's text, original of a remix, Spotify link, multi-song finder, video chapters, you searched. |
| 3 | Tags | **Every tag is still an always-open form** (two text boxes + Save on every row). The design (section 6) called exactly this the problem and replaced it with plain rows: name, description, count, and Edit opening just that one row. | The build kept the old page's form layout and only restyled it. | **Fix**: plain rows plus Edit, as designed. |
| 4 | Tags | **Item tags have no "Review these" link.** The count ("1 item") is plain text. In the design, "Review these" opens Review with that tag ticked in "Choose what to review". Reject tags' counts do link to the Rejected page, as designed. | Not built. Review can already filter by item tag, so only the link is missing. | **Fix**. |
| 5 | Manual bin | **The header says "871 items" but the button says "Review these 1391".** The button also counts the 528 "failed" items (links that couldn't be opened). This page doesn't list those. | Review's Manual-bin choice covers "needs manual" + "failed"; this page lists only "needs manual". | **Fix**: make the two counts agree, either by listing failed items here (e.g. a tab) or by leaving them out of the button. |
| 6 | Do later | **"148 items" but "Review these 115".** The 33 extra are items you'd already finished before the bin fix (B31), so Review has nothing left to show for them. | Old entries from before B31. | **Fix**: close those finished entries, or show "33 already done" next to the count. |
| 7 | Dashboard, Explore table | Items with no song or title show a **raw web address** ("https://www.instagram.com/p/…"). The design shows a readable name ("Reel by @user (no song found)"). | The bin pages got readable titles in the rebuild; Explore didn't. | **Fix**: use the same title the bin pages use. |
| 8 | Dashboard, "Odds of being shown next" | **The donut is one grey ring: "Others (2887 items) 100%".** The design shows the top items as named slices. | The fold rule puts every slice below the threshold into "Others". With ~2,900 waiting items, each one is tiny, so all of them fold. | **Fix**: always name the top ~8 items and fold only the rest. |
| 9 | Train, No-music gaps card | Shows the internal model name **"GAPS-20261105-1753"**. The design says "version 7", and the detector card above shows "trained 4 Dec 2026". | Not converted to plain words. | **Fix**: "trained 5 Nov 2026", like the detector card. |
| 10 | Train | **"Retrain now" is pressable on this laptop**, which has no GPU (training would crawl on the CPU). The design has a "can't train on this laptop" state. | The page only checks that the training setup folder exists, and it does (copied from the SSD). | **Fix**: also check for a usable GPU and show the designed "can't train here" state. |
| 11 | Setup, Sources, "Add a new source" | The browser's own grey **"Choose File / No file chosen"** control, and a full-width format menu. The design has one tidy row with a themed "Choose file…" button. | The native file picker wasn't restyled. | **Fix** (small). |

## Smaller differences: your call

| # | Page | What's different | Why | Lean |
|---|---|---|---|---|
| 12 | Review, "Search another song" | The search box starts **empty**. The design shows it filled in with the detected song ("ado show"). | Not built. | **Prefill and select it**: typing replaces it, Enter searches it. Costs nothing. |
| 13 | Tags, Delete | Asks with the **browser's popup** ("Delete the tag …? It comes off N songs."). The design has an in-row confirm with the count. | The build uses one shared popup confirm everywhere. | **Match the design** on Tags for a consistent look. Other "are you sure" questions (Ignore, Reject whole item, Back to Rejected) were never drawn in-page, so they can stay popups. |
| 14 | Tags | **Reject tags first, item tags second.** The design has item tags first. | Order not changed. | Either; reject tags are the long, often-used list, so keeping them first is fine. |
| 15 | Setup, Playlists | The 35 playlists are **alphabetical, with ticked ones scattered**. The design shows the ticked ones together at the top. | Kept the old order. | **Ticked first**: easier to see what you sort into. |
| 16 | Review, "Choose what to review" | Dates use the **browser's date picker** (shows mm/dd/yyyy). The design shows "1 Jan 2024". | Native picker = a calendar for free. | **Keep** the picker. Its format follows the browser's language. |
| 17 | History | Rows don't show **who added it and how sure** ("You · 92%"). Playlists sit on the right instead of under the title. | Simplified. | Either. "You / Automatic" matters once auto-add exists; add it then. |
| 18 | Dashboard, detail cards | **Every bar is the accent colour**. The design used several colours. "Items by kind" lists 8 exact kinds instead of 5 groups. | Calmer, more detail. | **Keep**. |

## Built differently, and the build is fine or better (keep)

| # | Page | Difference | Why it's fine |
|---|---|---|---|
| 19 | Review, offline | The warning is a **banner at the top of the page** plus a note under the greyed Add button. The design put the warning inside the add area. | It's visible wherever you are on the page. |
| 20 | Review, "Choose what to review" | A **full-width, two-column panel** instead of a narrow card. It adds an "Other" kind. | Uses wide screens better; same choices. |
| 21 | Review chooser vs Dashboard | The "Random leans to" slider is **newer ↔ older in both places**. The two design frames disagreed (Review's had older ↔ newer). | Consistent now. |
| 22 | Preferences | **No third "Custom" theme card**: your own colours are a section under the two themes (changing one makes it yours). The Style row is greyed text, not greyed buttons. | Same result, one fewer step. Style is a later feature. |
| 23 | Multi-song runs, bins | "Run again" / "Remove" are **accent-coloured links**. The design had them grey. | Readable, still clearly secondary to the main button. |
| 24 | Setup, "How the app connects" | Shows the internal mode name next to each mode (`hybrid`, `oauth`, …). | The design did too (marked "was 'Auth method'"). Remove it if you'd rather see no code words at all. |

## Left out on purpose (already decided)

- **History "Check" panel and Undo**: nothing adds automatically yet, and there's no "remove from playlist" yet (NEXT_SESSION "Not built, on purpose").
- **Setup "Adding without asking" toggle**: says "Not working yet".
- **Run pages' whole-video timeline**: only for runs made after runs started saving the detector curves.

## Found along the way (not a design difference)

- **The Dashboard's "YouTube Music isn't connected" banner** checks only that a login file exists (`app/web/routes/dashboard.py:91`, `client.is_configured()`). It doesn't use the live check that Review and Setup use. So with an expired login (your weekly `invalid_grant`), Review warns and the Dashboard doesn't. CLAUDE.md invariant 3 says the live check is the truth. **Fix** (one line).

## Not covered by this check

The Setup "App" tab, the Rabbit-hole and Ignored pages (same layout as Do later), narrow widths, the Tomato and light themes, and real
YouTube actions (add / like / search need your login). The Figma connector was still blocked (its free-plan allowance didn't reset
after a day; it looks monthly), so the board was read through the browser instead.
