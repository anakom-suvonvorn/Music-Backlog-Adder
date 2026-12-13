# Review page: everything it has (survey for the redesign)

_Last updated: 2026-12-12. Source: `app/web/templates/review.html` (679 lines), routes in `app/main.py`, `app/review.py`, `app/picker.py`. Rule (owner, 2026-12-12): survey every feature before designing a page, and check the new design against this list so nothing is lost._

> **Built 2026-12-13 (D44).** This survey describes the page *before* the redesign, as a record of what it had to keep. The routes it names are now in `app/web/routes/` (D46), not `app/main.py`.

## How an item is chosen
- `/review` picks the next item at random, weighted by age (`pick_next`; the **age bias** slider "older ↔ newer" lives on the Dashboard, setting `pick_age_bias`). `/review?source_id=N` reviews one source; `/review?link_id=N` opens one item.
- **Owner's request (2026-12-12): choose the pool.** Pick only from a bin (Manual / Do later / Rabbit hole) or from a filtered set like the Dashboard's Explore (first-sent date range, times sent range, kind, source), with an order (older / newer / random), similar to the labelling page's "filter and order" (D37). Needs back-end work (picker filters), not just a template.

## Messages (top of page, one at a time)
- Done (`msg`): what was added. Failed (`fail`): nothing recorded, item still here. `err=likefail` (Like failed: YT Music), `err=addfail` (add failed: not connected), `err=nopick` (Add pressed with no playlist ticked). Offline banner when YouTube Music is not connected (adding disabled; reject/skip/note/bin still work). Messages are removed from the URL after showing.
- "Saving…" overlay with a progress bar while adds run ("Adding 2 of 5", D27).

## The item (both modes)
- Kind (youtube / instagram / spotify / text), sources ("from LINE, iPhone notes"), "sent ×N".
- Source: YouTube embed (plays in page), Instagram embed + "open reel", Spotify link, or the raw text.
- Video title · channel. The item's own note (shown; editable in multi mode as "Note for the whole item").
- "Want this video itself?" (when the source is a YouTube video and YT Music is on), with "already in: …" if it is saved: single mode = **Add it too (keep detection)** or **Use it instead of the detection**; multi mode = **Add this video as a song** (new slot).
- Detector hint: "This looks like more than one song (N% sure, changes near 0:58, 1:31…)" + **Find all songs** (or "Find all songs anyway" + "Already checked automatically… See what it found").
- Remix/cover note: shows the version in the video AND the original; each is its own song (role label "In the video" / "Original").

## Single-song mode (exactly 1 song)
- Song: role label, title, artist, confidence %, found by (Shazam / YouTube / …), **YouTube Music player embedded in the page** (owner: must keep playing in-page).
- "Already saved in: …" (kept) → button becomes **Confirm** (keep where it is, + add any ticked), list becomes "Add to more (optional)". Do-later note when the item is in that bin.
- Playlist list ranked by past sorting with a score; tick any.
- **Add to selected** (needs a tick unless already saved) · **Like → Liked Music** (or "Already liked" badge). Offline: only "Confirm it's already saved" works.
- No playlists chosen in Setup → "Select playlists in Setup".
- **Reject detection** with optional **tags** (tick existing, create a new one inline, link to manage Tags) and a **note**. Tags are stored per rejected *song* (`song_rejection_tags`), only set through this reject.
- **Search for another song** (YT Music + YouTube results): **Replace detection** or **Add as another**.

## Multi-song mode (0 or 2+ songs, or forced)
- Header: "N detected + M you added", instructions; "No songs detected" variant.
- Per song: role label, title, artist, confidence, found by, player, already saved, playlist ticks, **Like** tick (or Already liked), **Discard this detection** tick (hides its other controls), **note for this song**.
- **Add missing songs**: as many search slots as wanted, each with its own playlist ticks.
- **Note for the whole item**.
- **Confirm & next item** (sticky): applies every choice above, marks already-saved songs done.
- **Reject whole item** (back to Rejected, confirm dialog; added songs are kept).

## Moving on (both modes)
- **Rabbit hole** (toggle: add / "in rabbit-hole bin, click to remove"; stays on the item).
- **Do later** (snooze + bin; "in Do-later bin, snooze again").
- **Skip** (not now).
- **Ignore** (never show again; confirm dialog; restore from the Ignored page; also leaves Do later).
- None of these apply the choices above.

## Owner's notes on the first mock (2026-12-12)
1. Choose the review pool (see top).
2. Song title and artist on one line (unless long), to save height, especially in multi mode.
3. Show what Reject and Search open, and where tags live (today: on the rejected song).
4. Per-song notes in multi mode; show the full multi-song page.
5. Show the Confirm / Already liked / other states of the add area.
6. Show "already saved" on a detection, and several detections.
7. Skip / Do later / Rabbit hole looked like plain text: make them buttons. **Ignore was missing.**
8. Songs must play in the page; a compact play row that expands to the full video is welcome.

## Where each item went (second mock, 2026-12-12)
Figma page "Step 2: site look", section 3b (frames A-H). The checklist frame H maps every line above to A-G. Open question to the owner: keep tags on the rejected song (today) or move them to the item.

## Owner's notes on the second mock (2026-12-12) and what was done
- Single song: list every playlist directly (no "show all"). Done in A.
- Pool: several bins at once (tick-any chips). Done in F. Item tags (D43) should also be a pool filter.
- A song you added yourself: "Remove" (gone from the list) instead of "Discard" (greyed). Proposed in E; **check in code when building** what discarding a manually added song does today (`reject_<id>` works on any song).
- "Want this video itself?" only for YouTube sources (an Instagram reel's audio can't go to YT Music). Fixed in E.
- Panels (Reject, Search) open in place of the "Not the right song?" row; Cancel brings it back (frame I). "Show video" opens the same player under the play row; "+ N more" shows every playlist chip (frame J).
- **Must fix in the rebuild:** Rabbit hole (and any bin button that keeps you on the item) currently reloads the page and wipes ticks/likes/notes. Do it without a reload (JSON endpoint, like the labelling page's Do-later button) so the page state stays.

## Built (2026-12-13, D45)
Everything above has a place in `review.html` / `_review_chooser.html` / `pages/review.js`. Checked: "Remove" on a song you
added uses the same `reject_<id>` field as Discard (the song is marked rejected, so it leaves the item); the card greys
out with Undo until you press Confirm. Tags still live on the rejected song (the open question in frame C wasn't answered;
item tags D43 now cover "a label for the item").
