# Bin pages: full feature survey (before the redesign)

Last updated: 2026-12-12. Templates: `manual.html`, `bins.html` (Do later + Rabbit hole tabs),
`rejected.html`, `ignored.html`, `_macros.html` (pager), `review_empty.html`. Routes in `app/main.py`:
`/manual`, `/manual/retry`, `/bins`, `/bins/remove`, `/rejected`, `/rejected/restore`,
`/rejected/redetect`, `/multisong/run`, `/ignored`, `/ignored/restore`. Every item below needs a place.

> **Built 2026-12-13 (D44).** This survey describes the page *before* the redesign, as a record of what it had to keep. The routes it names are now in `app/web/routes/` (D46), not `app/main.py`.

## Shared
- Pager (`m.pager`): first / prev / up to 5 page numbers / next / last, "page X / Y · N items";
  one page = just "N items". Same page size everywhere (`paging.PER_PAGE`).
- Rows show the item as its raw URL cut to 55-60 characters (link opens the original in a new tab),
  or the text for text notes; kind as the raw code (`ig_reel`, `yt_video`...); "×N" times sent.
  The item's real title/channel exists (`Link.metadata_json`) but is not shown.
- Today's nav has one "Bins" link (tabs inside); the new sidebar already lists Do later and Rabbit
  hole separately.

## Manual bin (`/manual`): items with no song found yet
- Text: re-run tries again; with an AI mode on (Setup) it goes up one effort level; "exhausted" items
  need you. Effort levels: 0 = code only (link info, title, chapters, search), 1 = local AI + Shazam,
  2 = online AI + web search.
- "Re-run bin at higher effort" (POST /manual/retry: up to 500, serialized with the finder; redirects
  back with NO message).
- Tabs: "Retryable (N)" (needs manual, not exhausted) / "Exhausted - manual only (N)".
- Columns: kind, item, sent, tried tier (number + label, label also on hover), "Review & add" (opens
  Review forced, to search and add the songs yourself). Order: most sent first.
- Empty: "Nothing here."

## Bins (`/bins`): Do later and Rabbit hole
- Text: Do later = handle in a focused pass, leaves by itself once finished in Review (nothing left
  to decide, or ignored). Rabbit hole = explore related music later, stays until removed.
- Tabs with counts: Do later (N) / Rabbit-hole (N) (emoji today).
- Columns: kind, item, sent, note (the bin's note), Review (opens the item), Remove (deletes the bin
  entry, back to the same tab). Order: priority, then newest.
- Empty: "This bin is empty."
- (Do later also snoozes the item in Review: `Link.snoozed_until_*`; not shown here.)

## Rejected (`/rejected`): songs whose detection you rejected
- Message after Re-detect ("Re-detected via <method>: N new candidates, they'll appear in Review
  after matching" / "Re-detect: <error>").
- Text: out of the review queue, not in the manual bin; Restore sends back to review.
- "Manage rejection tags" link to /tags.
- Tag filter: All + one button per tag (description on hover).
- Columns: song (title - artist), source (kind, links to the original; text notes show the text),
  tags (description on hover), note (the song's note), actions:
  - "Re-detect" (try again at higher effort, method chosen from the tags), OR "Find all songs"
    (runs the multi-song pipeline) when the song has the tag "multiple not just one";
  - "Restore & review" (put back and open in Review now); "Restore" (put back only).
- Order: newest rejection first. Empty: "No rejected songs (with this tag)".

## Ignored (`/ignored`): items you never want in Review
- Columns: kind, item, sent, Restore (back to the review pool). Order: most sent.
- Empty: "Nothing ignored."

## Nothing to review (`review_empty.html`, shown by /review when the pool is empty)
- "Nothing to review" (emoji), "No resolved items are waiting (for this source)".
- Buttons: Dashboard, "Review all sources" (only when filtered to one source), "Check the manual bin".

## Problems today
- Raw URLs instead of titles, raw kind codes, number-only effort tiers, emoji, five pages that each
  look different, Manual retry gives no feedback, no "review just this bin" (now panel F does it),
  every Remove/Restore reloads the page.

## Owner's notes on the mock (2026-12-12)
- Manual bin also gets "Review these N": random from the bin, each item opens in search-and-add mode. Done.
- Rabbit hole is only a list today (Review/Remove). The real explorer is a later feature with its own page; not designed now.
