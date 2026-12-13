# Dashboard: full feature survey (before the redesign)

Last updated: 2026-12-12. Source: `app/web/templates/dashboard.html` (544 lines), routes `/`, `/ingest`,
`/resolve-now`, `/picker/age-bias`, `/dashboard/odds` in `app/main.py`, data from `app/analytics.py`.
The Dashboard is the home page (`/`). Rule: every item below must have a place in the new design.

> **Built 2026-12-13 (D44).** This survey describes the page *before* the redesign, as a record of what it had to keep. The routes it names are now in `app/web/routes/` (D46), not `app/main.py`.

## 1. Messages and warnings
- Green message after an action (`?msg=`): import result ("Imported N new items (M new unique)" /
  "No new items"), resolve result ("Resolved a batch: {...}" / "Nothing pending" / "worker already
  resolving"), "Pick odds updated." (after Apply on the age slider, jumps to `#odds`).
- Warning if YouTube Music is not connected (`client.is_configured()`): search, dedup and adding are
  disabled, link "Set it up" to /setup.

## 2. The 10 numbers
unique items, raw mentions, resolved, pending, needs manual, songs, in review pool, items added
(hover: items with at least one song added), songs added (hover: different songs added),
playlist adds (hover: one song to 2 playlists counts 2).

## 3. Actions
- "Import / re-import sources" (POST /ingest).
- "Resolve a batch now" (POST /resolve-now, up to 300, serialized with the worker).
- Worker: "running" / "idle" (text only).

## 4. Start sorting
"Review all" + one button per source file (`/review?source_id=`).

## 5. Explore items (GET form on `/`, filters in the URL)
- Search box: song, title, caption, uploader, artist, text.
- "Where it's at" (default "Still to do" when the page opens fresh): Still to do (review + manual),
  In the review queue, Needs manual, Added to a playlist / liked, Decided, Has a rejected detection,
  All items.
- Kind (from data), Status (fetch status, from data), Resolved via (from data), Source.
- Sends min to max; First sent from to (date pickers); Sort: most sent, least sent, newest, oldest.
- Filter button; Clear (only when a filter is active).
- Result line: exact match count; "showing the first 300, <sort>" when capped; per-kind count pills
  when filtered.
- Table (scrolls, sticky header): song / item (cut with ellipsis, full on hover), kind, sends,
  first sent (date; full time on hover), source(s), resolved via, state pill (hover: fetch status),
  action: "Review" (in the pool), "Review & add" (needs manual / failed: search and add yourself),
  "Open" (anything else, forced open).
- Empty: "No matching items. Try loosening the filters (the first dropdown limits this to ...)".

## 6. Review pool odds (anchor `#odds`)
- Age slider "Favour older or newer items" (-1..1, step 0.05). Moving it previews every odds chart
  live (fetch `/dashboard/odds`, nothing saved), text explains the share and "on average a pick was
  first sent around <date>", "Updating...", "Preview only until you apply it", "(preview failed)".
  "Apply to the picker" + "Back to the saved setting" appear only when moved.
  **Same setting as "Random leans to older/newer" in Review's "Choose what to review" panel (F).**
- Explanation text (bar height = chance of being shown next, tiers by send count, click to review).
- Height scale: Global max / Per-tier max (remembered in the browser) + hint text.
- Bar chart (canvas, scrolls sideways): one bar per pool item, grouped by send-count tier with "N x"
  labels and divider lines, coloured by kind. Hover tooltip: title, "+N more songs", kind, first sent,
  sent N x, chance, "this song is in N pending items" (boost), "already in a playlist" (damped),
  "about 1 in N picks", "click to review". Click a bar = open that item in Review.
- Kind colour legend (only kinds present). Empty: "Review pool is empty".

## 7. Nine chart cards
1. Odds of being shown next (donut + legend; small ones fold into "Others" by threshold or coverage,
   set on Setup; mentions the send-count curve value and song affinity; click slice/name = review).
2. How many items at each send count (bars: count + that tier's share of picks).
3. Items by kind. 4. Items by resolution status. 5. Songs by status. 6. How songs were resolved.
7. Playlist decisions. 8. Where items come from (mentions + unique items per source).
9. Selected playlists (cached tracks + how many we added).
All bars/donut have hover tooltips; every chart has an empty state ("No data").

## Problems today (for the redesign)
- One long column of panels; the 10 numbers have no grouping; emoji in headings.
- Explore's 9 controls are one wrapping row of plain dropdowns; "status" and "where it's at" look
  alike but are different things.
- Purple accent and a rainbow palette hard-coded in JS (must come from theme variables).
- The age slider lives here but decides Review's order; Review's new panel F has the same control.
- Explore's filters are nearly the same as panel F, but nothing links them.

## Owner's notes on the first mock (2026-12-12) and what was done
- Import and "Resolve a batch now": the owner never used them (always uses Setup). Checked: Import re-reads files already in `data/sources/`; Setup's "update with newer file" saves + imports in one step and kicks the worker; the worker starts with the app and runs every few seconds, so Resolve only runs a pass early. **Both removed from the Dashboard**; the finder status stays as a read-only pill (to-look-up count / all caught up / not running). If ever needed: a small "Re-read source files" link on Setup.
- "Review these N" -> "Review the N still waiting": count and send only the matches Review can still show; greyed "Nothing here left to review" if none.
- Filter boxes shown: Kind / Where it's at / Order = single-choice lists; Times sent = quick picks + from/to numbers; First sent = quick picks + from/to dates + calendar; picking applies straight away.
- Bar height switch moved under the odds title (less empty space). "Choose what to review…" = opens Review with panel F open.
