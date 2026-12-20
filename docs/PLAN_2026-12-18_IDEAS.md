# Plan: the owner's six notes (2026-12-18)

_Last updated: 2026-12-18. Status: PLAN ONLY, nothing built. Each part waits for the owner's go._

Order suggested: the two small fixes (E, F) first, then A (smart Shazam from marks), B (odds), C (quick add),
and D (the comment tool, the biggest) as its own project.

---

## A. Use your marks for smart Shazam (instead of the model) — BUILT 2026-12-18 (D49), clip test running

**Today.** A video you marked on "Where is each song?" stores the exact song parts: `{start, end, song}` per part,
the song number telling which parts are the same song (`training_labels`, task `multisong`; 120 "multi",
200 "single", 28 "unsure"). Those marks are only used to TRAIN the detector and the gap model. Smart Shazam
(`pipeline._smart_shazam`) instead asks the model where songs change (`predict_mel` → cuts), drops no-music
stretches (gap model), splits long stretches, and Shazams one 10 s clip in the middle of each part, retrying at the
20% and 80% points where nothing was found. If smart finds nothing, it falls back to the full sweep.

**Facts checked 2026-12-18 (owner asked "why 10 s?").**
- The Shazam library (`shazamio` 0.8.1 → Rust `shazamio_core`, `Recognizer(segment_duration_seconds=10)`) turns a file
  into a fingerprint from its **centred 10 s** (converted to mono 16 kHz); a file **shorter** than that is used
  **whole**. So sending a 40 s range = its middle 10 s; sending a 4 s part = just those 4 s, no padding needed.
  The fingerprint goes to Shazam's servers (`ig_fetch.shazam`: 1 call/s, 45 s timeout) → title/artist or nothing.
- So the 10 s clips that reach into the neighbours are **our** choice (`signals.WINDOW_S = 10`, set in November,
  never measured), not a Shazam limit. Shazam does get less reliable on very short audio (roughly under 3–4 s).
- Stitching parts of one song together, or repeating a clip, doesn't help: Shazam matches by many fingerprint points
  agreeing on ONE position in the song; each piece agrees on a different position, so only the best piece counts and
  the joins add junk. Padding with silence = harmless but the same as sending the short part alone.
- Live model numbers (`data/detector/model/meta.json`): change-chance every 0.256 s; Shazam cuts = peaks ≥ 0.5 at
  least 3 s apart (`probe_threshold`); parts longer than 15 s split (`probe_max_gap`), chosen in training as the
  fewest clips still finding ≥ 90% of the songs (replayed, `detector_train.smart_shazam_eval`: past full-sweep runs
  had already Shazamed clips every few seconds; for each clip the plan would ask for, it takes the answer of the
  nearest recorded clip. "The songs" = the ones the full sweep found, NOT the owner's marks; no new Shazam calls). Full-sweep fallback (owner setting
  `ms_shazam_windows`): 10 s clips every 5 s plus 5 s clips every 2 s.
- **Proposed change (both marks and model):** the clip never leaves its part: part ≤ 10 s → the whole part
  (if ≥ ~3 s); longer → its middle 10 s, retries at 20% / 80%. Test first on the marked videos (ground truth):
  songs found / wrong songs / Shazam calls, old clips vs new. Maybe also try 12–15 s for long parts.

**Owner's answers 2026-12-18:** go ahead (test first). Marked-but-never-run videos: queue automatically when
auto-runs are on, behind a setting (on/off). Retry order per song (proposed): longest part (whole if ≤ 10 s, else its
middle 10 s) → the song's other parts, longest first → 20% / 80% of the longest part if it's over 10 s; max ~4 clips
per song. Test without a "right title" list: marks say WHERE each song is and which parts are the same song, not its
name, so measure: marked songs that got a title, parts of one song that got different titles (a wrong one), two
different marked songs that got the same title (a wrong one), and Shazam calls; old clips vs new clips.
**Later, when the song-identity (fingerprint) model is live (owner's idea):** before Shazam, compare neighbouring
predicted parts that are short (under ~10–12 s); if the model is confident they're the same song, join them, since
the change model sometimes cuts inside a song at a section change, and Shazam gets more audio.

**Plan.**
1. In `_smart_shazam`, before the model: if the video has marked parts, build the clips from them. Mode `"marks"`.
   - One clip per **song** (not per part): the song's longest part, clip in its middle. Retries: its other parts,
     then the 20% / 80% points of the longest one. Fewer clips than the model gives (it splits long stretches as
     a hedge; your marks don't need one).
   - Parts shorter than 10 s (some are 4 s): a 10 s clip would hear the neighbours, so the clip is cut to the part
     itself (at least ~4 s), falling back to a 10 s centred clip if that finds nothing.
   - No-music time is simply "not inside any part", so no gap model.
2. Marked "one song": the multi-song pipeline isn't needed at all; a run on it does one clip (or none).
3. Marked "multiple songs" without parts: model cuts as today, but the "is it multi-song?" verdict is yours.
4. Which items: only ones with a song still undecided (never re-runs something you finished). A
   **"Run again with my marks"** button on a run's page, and a one-off batch: "re-run every marked video whose last
   run didn't use the marks and still has undecided songs" (dry run first: list + count).
5. Bonus: marks need no detector model, so this works on the current laptop (no GPU needed; Shazam is online).
6. The run's page shows "Clips from your marks" and draws your parts on the timeline.

Open question for the owner: should a marked video that's never been run be **queued automatically** (when auto-runs
are back on), or only when you press the button?

---

## B. A new way to work out Review's odds ("age is the base, everything else multiplies it")

### How it works today (app/picker.py), step by step
1. **The pool:** every item with a matched song you haven't decided on.
2. **Times sent (tiers):** items are grouped by how many times you sent them. The groups are ranked (most sent first),
   and each group's total share is `0.7 ×` the one above it (setting `picker_stepdown` = 0.3). The group size doesn't
   matter, and neither does the gap between counts (15→16 is the same step as 1→2). With your data and age off:

   | sent | items | whole group now | each item now | each item if "proportional to sends" |
   |---|---|---|---|---|
   | 16 | 4 | 30.1% | **7.5%** | 0.23% |
   | 10 | 17 | 3.5% | 0.21% | 0.14% |
   | 5 | 91 | 0.6% | 0.0065% | 0.07% |
   | 2 | 604 | 0.2% | 0.0003% | 0.028% |
   | 1 | 2,251 | 0.1% | 0.0001% | 0.014% |

   So today an item sent once almost never comes up unless the age slider is on.
3. **Inside a group:** each item gets a weight. **Same song elsewhere:** `1 + (other items with the same song) × 1.0`
   (`pick_dup_bonus`). **Already in a playlist:** weight `× 0.5` (`pick_already_in_factor`; never 0, the guess may be
   wrong). The group's share is split by weight.
4. **Age ("Random leans to", `pick_age_bias`, yours is at 1.00):** a MIX, not a multiply:
   `chance = (1 − |slider|) × chance from steps 2–3 + |slider| × age chance`, where the age chance rises in a straight
   line with how long ago the item was first sent (oldest most, newest zero). At 1.00 age alone decides, which is
   why every chance is under 1% and sends don't matter right now.

### The proposal: everything multiplies one number
`weight = age base × sends factor × same-song factor × already-in factor`, then `chance = weight / sum of weights`.

- **Why not a straight line around 1 (0.8–1.2, 0.2–1.8):** at a wide range it hits 0 and goes negative, as you
  suspected. Use a **ratio** scale instead: the base runs from `1/R` (newest) to `R` (oldest), in a straight line of
  time but on a multiplying scale (`R ^ x`, x from −1 newest to +1 oldest). Never negative, the middle item is exactly
  1, and "how much age matters" is one number: R = 1 off, R = 3 → oldest is 9× the newest, R = 30 → 900×, R = 1000
  → age all but takes over. The slider keeps its look: left = newer, right = older, distance from the middle = R
  (e.g. R = 1000^|slider|).
- **Sends:** `sends ^ k`. k = 1 is your "1 send = ×1 more" (sent 3 times = 3× its base). k = 0 ignores sends, k = 2
  leans harder. One slider.
- **Same song elsewhere** and **already in a playlist**: the same factors as today, now multiplying the base.
- **"Age as base or sends as base?"** With multiplying, it makes no difference: `age × sends` = `sends × age`. What
  matters is each factor's strength slider. So your instinct is right, and you don't have to choose.
- **What changes in feel:** today the few most-sent items take a big share (7.5% each); here every item's chance is
  proportional, so a sent-once item still comes up now and then. If you want more weight on most-sent, raise k.
- **Keep both:** a Preferences choice "How Review picks: send groups (old) / multiply (new)", default old until you
  try it. The Dashboard's "What Review picks next" chart and Review use the same function (`pool_pick_info`), so
  the chart always shows whichever is on.
- Settings: `pick_model` (`tiers` | `multiply`), `pick_age_strength` (R, via the existing slider), `pick_send_power`
  (k). The current settings stay for the old one.

**Built 2026-12-18 (D51).** Owner's answers: by **time** (default; order as a preference), the new model on by default, sends power 1. Was the open question: should the age position be by **time** (as today: a month with lots of imports counts as one month)
or by **order** (each item one step)? Time keeps today's meaning; order spreads busy months out.

---

## C. "Throw it into the void" (quick add)

A page under Tools, **Quick add**: a big text box. Paste or type anything (links, "song – artist", a mix) and press
**Add**. Each line goes through the same path as an import: a built-in source "Quick add" (no file), each line a
mention with the time you added it (so the same line added twice on different days counts as sent twice, like
LINE), then normalising and de-duplication into items, then the song finder (when it runs; there's a
"Find songs now" button while auto-runs are off). The page shows what happened per line: new item, or "already had
it (now sent N×)", with a link to open it. An optional note per paste goes to the item's note.
Code: `runner.import_text(s, text, note)` reusing the LINE/text parsing and the content-hash rules (invariant 7).

**Owner's answer (2026-12-18):** it behaves exactly like sending it in LINE/Obsidian, so a re-added link **counts as
sent again**. Plus a **"Want" slider** (an "artificial send count"): one paste can count as N sends.
- Facts checked: the send count is `Link.times_mentioned`, a plain counter (`runner.py` +1 per new mention); the
  picker's tiers use it directly, and nothing ever recounts it from the entry rows. So adding N is safe.
- Plan: slider 1–10, default 1, labelled "Counts as N sends". Stored honestly: ONE entry row per line with a new
  `raw_mentions.weight` column (default 1, migration), and the counter goes up by the weight. Explore/history can
  then still tell real sends from a weighted paste ("pasted, want ×3").
- Caution shown on the page: with today's odds a high Want is a strong push (each send tier above the rest takes most
  of the share; one item alone at 16 sends gets 7.5%). Idea B would soften this.

Status: **built 2026-12-18 (D50)**. Slider labelled "How much you want it" / "Counts as N sends"; the hint counts how many items were sent N+ times.

---

## D. The comment tool (its own project)

**Full plan: `docs/PLAN_COMMENT_TOOL.md` (2026-12-20)**, which supersedes the notes below. Found while planning: the Instagram cookies are fresh (exported 2026-12-18, login valid to 2027-06), so today's failure is not expired cookies; yt-dlp 2026.10.26 already supports order, top-level count, replies per thread and depth.

### Where comments come from today
- **YouTube:** yt-dlp (`tools.fetch_comments`, `getcomments` with `max_comments = 25`). That limit counts
  everything, replies included, in YouTube's default order; only the text is kept, so who replied to whom is lost,
  and the AI step gets the first 25 lines. Your runs: 17 YouTube runs, 13 hit the 25 cap.
- **Instagram:** one call to Instagram's own web API (`/api/v1/media/<id>/comments/`) with your saved cookies.
  It has failed in **all 166 runs** ("Expecting value": Instagram answered with a web page, not data, i.e. it treated
  the call as logged out or a bot). So the AI has never seen an Instagram comment.
- **How deep they go:** YouTube nests replies up to **3 levels** since late 2025 (comment → reply → reply to a reply;
  deeper ones are flattened). Instagram has **2** (comment → replies; replying to a reply adds an @mention at the
  same level). Counting: level 1 = the top comments, level 2 = their replies, level 3 = replies to those.

### What the tool is
A standalone Python package in its **own folder and git repo** (e.g. `personal projects and stuff/comment-tree`),
installed into this app's venv in editable mode, with a command line too. Usable by any future project.

```
comment-tree <url> --levels 50,10,3 --sort top        # breadth per level
comment-tree <url> --top 50 --depth 3 --last 2         # or: start, depth, end: auto-shrinks evenly (50 → 10 → 2)
comment-tree <url> --top 50 --depth 3 --keep 0.2       # or: start, depth, keep 20% each level (min 1)
```
Python: `fetch(url, levels=[50, 10, 3], sort="top") -> Thread`. Output JSON:
`{platform, url, fetched_at, sort, reported_total, comments: [{id, author, text, likes, time, pinned, by_creator,
reply_count, replies: [...]}], cut_short: {level: how many skipped}}`. Depth is capped at what the platform has.

### Finding the way that works (the "any way it takes" part)
A spike first: try each method on ~10 real links per platform (yours), measuring success, speed, requests, memory.
Then keep the simplest one that works, with the next as automatic fallback.
- **YouTube:** (1) yt-dlp's comment extractor with `comment_sort=top` and generous limits, rebuilding the tree from
  each comment's `parent`, then trimming to the levels asked for. Already installed and maintained. Check it handles
  the 3-level nesting. (2) If it can't control per level or misses nesting: our own client for the same internal
  YouTube endpoint yt-dlp uses (`youtubei/v1/next` with continuation tokens), fetching exactly the comments asked for.
  (Google's official API: key + daily quota + only 5 replies per thread inline. Kept as a last resort.)
- **Instagram:** (1) first find out WHY today's call fails (expired session cookie? missing headers? the endpoint
  moved?) and fix it. Then the same web API with replies: `/api/v1/media/<id>/comments/?can_support_threading=true`
  (paged with `min_id`) and `/api/v1/media/<id>/comments/<comment_id>/child_comments/`. Lightest and fastest.
  (2) The GraphQL queries Instagram's own page uses. (3) A hidden headless browser (Playwright + Chromium) logged in
  with your cookies: it opens the reel like a person, scrolls and opens replies, and we read the data the page itself
  receives (not the HTML), so it keeps working when Instagram renames things. Heavier (~10 s and ~300 MB a run) but
  near-certain. (4) The `instaloader` library, if its comment support still works. Paid scraping services: not
  used (cost, and your links would go to a third party).
- **Ground rules:** your own Instagram login only, slow and polite (a second or two between calls, back off when
  told to), a clear "your Instagram cookies expired, export them again" error, never stored outside your machine.
  (Instagram's terms forbid automated collection; at personal scale with your own account the realistic risk is a
  temporary block, which the pacing is for.)

### Using it in this app
`tools.fetch_comments` calls the tool. Setup → Multi-song gets the levels (default top 50, depth 3, ending at 3).
The run trace keeps the tree; the run page shows it nested; the AI step gets it indented, because replies are often
where people answer "what's the song at 1:20?".

Open questions: the default levels; and should the tool also do TikTok later?

---

## E. Item tags: show the description on hover (small fix) — DONE 2026-12-18
Reject tag chips have `title=description`; item tag chips on Review (`review.html` `<item-tags>`, and the ones
`review.js` adds after you pick a tag) don't. Add it to both, from `card.item_tags` / `#item-tag-data`.

## F. Labelling page header: line up, drop the playlist list (small fix) — DONE 2026-12-18
Your screenshot: the model pill, "Already saved" and the playlist text sit at three heights, and the playlist text
runs off. Agreed the list adds nothing (the point is only "this is done"), so: remove the `saved-in` span (and its
CSS), keep "Already saved" with a short tooltip, and make `.label-head` items centre on one line with the pill and
button the same height. Check at 1366 / 683 / 2560.
