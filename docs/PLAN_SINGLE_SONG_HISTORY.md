# How the single-song plan came about (history)

**The current plan is `PLAN_SINGLE_SONG_REWORK.md`. This file is the road to it:** the owner's proposal, my review, the council, the test results (6d).

_Last updated: 2026-12-22. The owner's proposal, my review of it, and the open questions. NOTHING BUILT, nothing approved yet._

- How it works today (code + data): `docs/SINGLE_SONG_NOTES.md`. Read it first.
- The owner's proposal word for word: `data/notes/2026-12-22_single_song_proposal.txt` (local only, not in git).

**Where we are:** the owner asked to save everything, then compact, then continue.
**Next, in this order:**
1. Give the review below (section 2) and settle the choices (section 5).
2. The owner is open to running the **council** (`llm-council` skill) on it: question ready in section 6.
3. Ask for a go on the small test (section 4). It uses their Instagram account; they haven't said yes to it yet.
4. Only then build (section 7).

## 1. The owner's proposal

### Reels, YouTube, Shorts (posts too, once their music problem is solved)
1. Link -> get the audio at once -> run the **multi-song prediction** on it.
2. **Predicted several songs** -> multi-song pipeline. If that fails or finds too few, fall back to single; if it already found one song, use that one instead of running the single pipeline again.
3. **Predicted one song** -> single pipeline:
   - Reuse the no-music result the prediction already computed (don't run that model twice). Today that's the old gap model; the newer no-music one takes its place later.
   - Cut out the no-music stretches. What's left = the **parts** (one part if the silence is only at the ends).
   - Shazam the **middle 10 s of every part**. A part under 10 s is sent as it is, never past its edges (same rule as the multi-song pipeline).
4. What the answers mean:
   - **one part names a song** -> done.
   - **several parts, same song** -> done, and each extra match raises the certainty, approaching but never reaching 100%.
   - **several parts, different songs** -> multi-song pipeline.
   - **none** -> go deeper, below.
5. **Going deeper**, biggest part first, stopping when a song is found:
   - Listen in the middle of what's still **unheard** on each side of the first listen (not at 20%/80%; leave the multi-song pipeline's 20/80 alone for now). If the window would cross the part's edge, slide it inward, allowing some overlap with what was heard.
   - Skip parts too small to be worth it (e.g. 15 s; the limit, e.g. 20 s, decides how much overlap can happen).
   - Same four outcomes after each round. None -> next biggest part.
   - Then keep halving while the unheard stretches are at least some length (30 s / 45 s?), else stop. Example: 3 min, one part: middle, then both halves, leaves four unheard stretches of ~40 s.
6. **Still nothing -> the evidence step**, like the multi-song pipeline: video info, comments, on-screen text -> AI decides. No Shazam evidence, since there is none. This **replaces the "by" / dash / "mix" / "album" rules**, which are bad.
7. **Still nothing** -> Manual bin: everything was tried, only the owner can solve it.

### When the owner rejects a song (and it isn't marked multi-song)
Continue from where listening stopped, **ignoring the rejected song** (A rejected, then A + B heard = "found one: B"; B + D = several). When listening is used up -> the evidence step.

### The owner's own doubt
Shazam runs one call at a time anyway, so maybe just stop at the first song found, with no "four outcomes": less work, and the prediction already screened for several songs. Or is the four-outcome way better?

### Other kinds
- **Text:** keep as it is.
- **Spotify:** search with the artist too, not only the title.
- **YouTube Music links:** use the link's own video directly.

### Side notes
- **Instagram posts:** opened in a browser a post has no music, but in the app it shows one (screenshot: a photo post with "artist · song" under the account name). Need a way to get at it.
- **Multi-song hold-back:** a long video can really hold only 2 songs over 20+ clips, and then gets held back wrongly. Count per detected song section instead of per 10 s clip? Or simply: 2 or more songs = good?
- **AI activity page** doesn't include the multi-song pipeline's AI calls. Weird?
- **Remix / original:** not designed. Options: remove, let the evidence step handle it, look only at the found song's name, or postpone. Rare, and they can add songs by hand.
- A **failed Shazam call** must stop looking like "no match".
- Single finds 2 songs -> multi pipeline runs -> it's held back or finds just 1. What does the item become then?
- Record **which version** of the pipeline each item was run with (old, new, future).

## 2. My review

**Verdict: good, build it.** The order is right (cheap first, evidence last), the models are already trained, and it attacks the real weakness: Shazam is mostly right about what it hears but hears 10 s once. Changes I'd make:

### a) First look for the music label Instagram itself has (may be the biggest win)
The app's "artist · song" line has to come from Instagram's own data. From memory, its internal media-info address (same family as the comments address comment-tree already uses with the owner's cookies) carries `music_metadata` for posts and `clips_metadata.music_info` for reels, with title, artist and sometimes a preview clip. **NOT CHECKED YET.**
- If it holds: fixes the 386 posts (374 couldn't open, 12 no song) and gives many reels their song before any listening.
- Trust it as a strong clue, not as final: "Original audio" says nothing, and an edit can play another song on top. One Shazam listen that agrees = very sure.
- Same idea for YouTube: yt-dlp sometimes returns `track` / `artist`. Also to check.

### b) The "stop at the first song or four outcomes" question: do a bit of both
Stop at the first song, **then one confirming listen as far from it as possible** (another part if there is one).
- Same song -> done, high certainty. No answer -> done, normal certainty. Different song -> multi-song pipeline.
- Costs one call. Worth it: 66 of the 104 rejected Shazam songs were tagged "multiple not just one", so stopping at once would keep the most common mistake. Listening to every part each time buys little more.
- Skip it when the video is too short for a second separate 10 s.

### c) Listening depth: one simple rule instead of several limits
Always listen in the middle of the **longest unheard music stretch**; stop when none is at least ~15 s, or after ~10 listens. It gives the same order as the halving idea with no per-part bookkeeping, and "continue after a rejection" is just carrying on.
- Reels: median 29 s, 75% are under 50 s, 95% under 100 s, so most need 2-4 listens.
- 3 min: 7 listens leave ~14 s gaps. The 30/45 s limit would stop after 3, leaving ~38 s gaps: too early for a last chance.
- Shazam goes quiet after roughly 100 calls in 8 minutes (B20), hence the cap.
- Numbers above are starting guesses for the test to settle.

### d) Don't throw the no-music stretches away
The gap model can be wrong (talking over music). Listen to the music parts first, and to the removed stretches (if long enough) before giving up and going to the evidence step.

### e) The evidence step: yes, with a leash
- AI invented songs before when it had nothing to go on (B6). Every song it names must point to **where it saw it** (which comment, which frame, caption); no source -> thrown away.
- Then the name must be found on YouTube Music (f). Certainty stays low, and Review shows the quote.
- The single-song AI setting is off today (`llm_mode` = pure_only) while the multi-song pipeline uses the Claude key or the local model by itself. Needs its own on/off and a daily limit: 847 old no-song items could cause up to 847 AI calls.
- Dropping the "by"/dash/"mix" rules: agreed. Keep the YouTube title as evidence.

### f) Missing from the proposal: checking the YouTube Music result
Naming the song better doesn't fix step 2, which takes the first search result unchecked (#276: Shazam right, wrong video picked). Compare the top ~5 with the asked title + artist, prefer the best fit, and mark weak ones "check this". Careful: a Japanese title and its romanised form are the same song (most of the apparent misfits), so other script + same artist must not count as wrong.

### g) YouTube Music links are NOT used directly today
The owner assumed they were. The app reads the title and searches again: of 2 such links, one got a different video. Use the link's own video. For ordinary YouTube links keep the original video as an extra choice in Review.

### h) After a rejection
Agreed. Remember every listen (where, answer, Shazam's song id) and ignore the rejected **song**, including its other versions, not just that exact title. The reject tags steer it: "multiple" -> multi-song pipeline at once; "wrong song" -> keep listening.

### i) Single -> multi -> only one song
No bouncing: an item goes single -> multi **once**. If multi confirms 2+, it's a multi-song item. If it's held back or finds one, the item stays a one-song item with the best-supported song on top, the other shown as "also heard", and a note that it was checked for several.

### j) The multi-song hold-back rule
Today: held if under 10% of the listens got an answer, or only one song was heard. 53 of 171 automatic runs were held; 20 of those had 2+ songs in the AI's answer (partly songs only read off the screen).
- The owner is right that a share of all clips punishes long videos.
- But "2 or more = good" lets chance matches in: one 198-listen video got 3 answers, 3 unrelated songs, once each (B24).
- Better: judge **each song** on its own proof: heard at 2+ separate places, or heard once and also named in the text/comments/caption. 2+ proven songs = good, whatever the length. Shazam's position-in-song number can prove a match too (heard 10 s later -> 10 s further into the song).
- Can be tested on the 171 saved runs without any new requests.

### k) Remix / original: take the automatic part out, revisit later
It made 23 "original" songs in total, 3 of which were added. Replace with an optional button in Review later if missed.

### l) AI activity page: yes, include every AI call
It only lists the saved single-song answers (`llm_cache`). Show all AI calls in one place, with the item, which step asked, and the model.

### m) Version label: yes, plus a saved trace
A run record per item like the multi-song runs: pipeline version, model versions, every listen, what failed, why it stopped. Everything existing = version 1. Gives Review/Manual a "what was tried" view, and lets old and new be compared.

### n) Also needed
- Shazam failure = its own state: retry later, never counts as "heard nothing".
- Certainty from what happened (how many listens agree, label agrees), not a fixed number per method. Check it against the owner's decisions before calling it a percentage.
- Long YouTube videos: the prediction only analyses the first 10 min; set the same cap for listening.
- Works without the caption model, without an AI key, and without cookies (fresh installs).
- Items the owner already decided are never touched. Old undecided ones are re-run only when asked, no-song ones first.
- The multi/single Review screens stay separate (invariant 8); one pass at a time and never resolving twice stay (invariant 2): a re-run needs its own explicit path.

## 3. The flow with those changes
1. **Label:** Instagram's / YouTube's own music label, if there is one.
2. **Audio + prediction:** several songs -> multi-song pipeline (once).
3. **Listen:** label found -> one listen to confirm. Otherwise the middle of the longest unheard music stretch, until a song is heard; then one confirming listen.
4. **Removed no-music stretches**, if nothing was heard.
5. **Evidence + AI**, every song needing a source.
6. **YouTube Music:** compare the top results, flag weak fits.
7. **Manual bin**, with everything that was tried.
A rejection picks up at step 3.

## 4. The small test before building (NOT approved yet)
- ~40 no-song reels + ~10 photo posts, spaced out, nothing in the backlog changed. ~50 Instagram downloads plus ~50 media-info reads on the owner's account.
- Answers: does the music label exist, and for how many? How many no-song reels get a song by listening elsewhere, and after how many listens? Which limits (15 s, 10 listens) make sense?
- No requests needed: replay the 171 automatic runs with the new hold-back rule (j).
- Later: run old vs new on items the owner already decided (Shazam 373 added / 104 rejected, YouTube titles 57 / 38) as the score.

## 5. Choices for the owner
1. One confirming listen after the first hit (b), or stop at once, or listen to every part?
2. The simpler "longest unheard stretch" rule (c) instead of the part-by-part halving?
3. Evidence step: automatic with a daily limit, or only when pressed? Claude key or local model?
4. Hold-back by proof per song (j)?
5. Remix part: take it out now (k)?
6. Old items: re-run the 847 no-song ones after the build?
7. Go for the small test (section 4)?

## 6. Question for the council
"A personal app finds the song in saved reels/Shorts. Shazam hears 10 s per call, ~100 calls per 8 min, one at a time. Today: one listen in the middle; 70% named, 25% nothing. Of the rejected Shazam songs, 66 of 104 were because the video had several songs. We have a model that predicts several-songs and one that finds no-music stretches. Compare: (A) the owner's plan, middle of every part, four outcomes, halving, then AI on comments and on-screen text; (B) the changed plan: platform music label first, longest unheard stretch, one confirming listen, AI must name its source. What is over-built, what is missing, what would fail first, what should be built first?"

## 6b. Council, run 2026-12-22 (in progress: advisors, then anonymous reviews, then a verdict)
Question given to them: section 6, longer version, plans unnamed. Answers land in `data/notes/council_2026-12-22/` (local).
**Mistake found in section 2c:** a 29 s reel heard in the middle leaves ~9.5 s on each side, so the "stop under ~15 s" rule means ONE listen, as today; it only starts working at ~40 s. (The owner's 30-45 s limit only starts at ~70-100 s.) The limit has to be far lower for short clips: middle, start, end.

**Anonymous reviews, all 5 in (2026-12-22).** Four of five pick the Contrarian's answer as strongest (one the Executor's); all five see the Expansionist's as having the biggest blind spot (backs plan 2 without seeing it listens once on a 29 s reel; prices Shazam but not the 847 downloads). What they say everyone missed:
- **Try YouTube first:** 95 title picks already have the owner's verdict (57 right, 38 wrong), so a listening test there has ready answers and no Instagram risk.
- **The 50-item test can't judge the confirming listen**, it only has no-song reels. Add already-decided reels: accepted, "wrong song", "multiple songs".
- **A song found isn't a song that's right:** the owner should listen to the test reels and say what's really there (no song / original audio / remix / known song).
- **40 is a small sample:** 6 of 40 means somewhere around 6-30%, so no hard cut-off.
- 100 Shazam calls in 8 minutes is where it goes quiet, not a safe speed: go slower.
- Stored misses could be tried on a second song-recognition service.
**Verdict: in, see 6c.**

**Checked after the reviews (DB + files, no requests):**
- **Saved audio** (`data/detector/audio`) exists for 64 of the 66 "multiple not just one" reels, 265 of the 373 accepted ones, 4 of the 27 "wrong song" ones. So the confirming listen can be tested WITHOUT Instagram, only Shazam calls. (It does not cover the no-song reels.)
- **Review backlog:** 1,305 Shazam songs are matched and have no playlist decision yet (627 more were already in a playlist).

**Owner's reminder (2026-12-22):** the live prediction model is not the final one, and no newer one is finished yet (correction 2026-12-24: all files are on this drive, but training stopped 4 of 6 runs in and needs a graphics card) and nobody knows yet how good it is. So 73% / 70% describes today's model only. Don't settle "is the confirming listen worth it" for good on it: make the confirming listen a setting, log what it finds, and measure again once the new model is in.

**What all five advisors said independently (reviews and verdict still to come):**
- Choose no full plan until the 50-item test reports. Nobody knows why the 847 failed.
- **Keep the audio** of every download (missing from both plans): then any idea can be replayed without touching Instagram. Re-downloading the 847 is the real cost and account risk, not the Shazam calls.
- First: Shazam failure as its own state + a log of every listen + stored audio.
- Listening order for normal reels is just middle, start, end, then the gaps. Both plans' depth rules are over-built.
- **Listen to YouTube too**: the worst big source (38 of 95 picks rejected), no Instagram risk.
- The confirming listen is a cheap several-songs check, not a check that Shazam is right ("wrong song" is only 27 of 477).
- Wait with: AI step, resume after a rejection, hold-back rewrite.
- They differ on: confirming always, or only when the clip is long enough / the prediction is unsure; and on the kill line for the test (under 4 or under 6 of 40 rescued = don't build deep listening).

**Measured while waiting (DB, no requests):** does the several-songs prediction already catch the 66 "multiple not just one" items? Only 9 of the 66 have a score; 7 of those 9 were flagged, but all 9 were in its training files, so that proves nothing. Its honest held-out figure: catches 73% of several-song videos, 70% of its flags are right (`DETECTOR_EXPLAINED.md` 6). So about 1 in 4 several-song videos would still slip into the single path: the reason for a confirming listen.

## 6c. The council's verdict (2026-12-22) and my stand. Replaces 2b, 2c and the order in section 7 if the owner agrees
Full text: `data/notes/council_2026-12-22/verdict.md` (local). **A stripped-down plan 2:**
1. Several-songs prediction. Several -> multi-song pipeline, once at most; nothing from it -> continue here.
2. Send separate 10 s pieces: **middle, start, end, then the middle of the longest unheard gap**. Stop at the first song, when no gap of 15 s is left, or after 10 listens.
3. After a song: **one confirming listen** at the farthest unheard spot. Same song or nothing = accept. Different song = multi-song pipeline. Another version/spelling = same song. (A setting, see the owner's reminder.)
4. A failed call = its own state, retried later.
- 29 s reel: up to 3 listens. 3 min video: about 9 if nothing is found.

**Now:** keep the audio, log every listen, failed state, this rule for Instagram AND YouTube, remix part out. **Later, if tests justify it:** music labels, AI step (must quote its source), top-5 name check, continuing after a rejection, new hold-back proof, cutting no-music parts. **Never:** halving, four outcomes per round, certainty scores.

**Tests, in order:** (1) saved audio of the 64 "multiple" + 265 accepted reels, no Instagram: what the prediction catches alone, what the extra listen adds, how many good reels it wrongly flags. Many were used in training, so held-out scores are needed. (2) YouTube: the 95 decided title picks. (3) Instagram, ~50 spaced out: 10 posts for the label, 40 no-song reels, owner checks by ear. Under 6 right = leave the 847; 10+ = retry slowly; between = 40 more.

**My stand:** agree, with three notes. The YouTube Music links fix and the wrong-video check are small and can go in "now". Instead of a % show plain words ("heard twice", "heard once"). Cutting no-music parts can wait: half of the reels have none.

**Owner's go (2026-12-22): "let's just run the 3 tests first and adjust the plan accordingly".** All three are approved, test 3 (Instagram, ~50 spaced-out downloads) included. The design itself is NOT approved yet: decide after the results.
**Test files:** scripts and results in `data/single_song_test/` (local, never in git: fetched content). Never writes to the real DB. Results go in section 6d.

## 6d. Test results (all done, 2026-12-22: 1,180 listens 6.5 s apart, 0 failed)
Tools in `data/single_song_test/` (local): `listen.py` (the only one calling Shazam, 6.5 s apart), `fetch_yt.py`, `fetch_ig.py`, `heldout.py`, `labels.py`. All resumable: run again from that folder with the venv's python if they stopped.
- **Test 1, prediction alone** (live model `20261204-0456`, scores from versions that hadn't seen the reel): catches **46 of 60** "multiple not just one" reels (77%); wrongly flags 9 of 225 accepted single-song reels (4%). So the confirming listen can add at most 14 of 60. Redo with the newer model.

- **Test 1, the extra listen, on the 60 "multiple" reels with a fair score:** prediction alone 46; plus one listen at the start **55**, at the end 54, at both ends 57. Of the 14 the prediction missed, one listen at the start finds a different song in 9. False alarms on the accepted reels: still being heard (`analyse1.py` prints both halves; its "different" list for accepted reels must be read by eye, since another spelling or version counts as "different" there).
- **Test 3, Instagram posts: the music label exists and is readable** with the owner's cookies: `GET /api/v1/media/<id>/info/`, `music_metadata.music_info.music_asset_info` (title, display_artist). 8 of the 10 "couldn't open" posts still exist and ALL 8 gave a song (the other 2 answered 400/404, probably gone). For reels it's `clips_metadata.music_info`; no-song reels mostly say just "Original audio", which is no help.
- **Test 3, no-song reels:** 39 of 40 fetched (1 gone), Instagram never objected. 3 of the 39 have a real song label, 36 say "Original audio". Their median length is 48 s, against 29 s for reels where a song was found: the single middle listen misses more on longer reels. Listening results below.
- **Test 2, YouTube downloads:** 74 of 95 came first time, 17 refused with 403 (being retried), 3 private/removed, 1 too long. YouTube's own track field: filled for only 4, all already right. Not worth building on.

- **Test 1, false alarms:** 245 accepted reels are long enough for a second piece (20 aren't). The start piece names something "different" on 23 (9%); read by eye, a good part of those is the same song under another name, version or compilation, and a few really hold several songs. The cost is an unneeded multi-song run, not a wrong song.
- **Test 2, YouTube** (85 of 95 fetched). Of the 50 title picks the owner accepted, listening names the right song on about 35, **nothing on 13** (small original / vocaloid songs), a wrong one on 2 (#4707, #4864). Of the 35 rejected ones it hears a proven song on 11, nothing on 9. So listening adds a lot, but the title can't be dropped. 60 of 85 needed 2 listens or fewer.
- **Test 3, listening to 39 no-song reels:** something named on 16, but only **8 are believable** (~1 in 5; small sample, so roughly 10-35%): #1140 #831 #3482 #3633 #3678 proven, #4248 #3655 heard in two overlapping pieces, #4397 agrees with Instagram's label. Maybe: #540 #4417 #3576. Likely chance: #651 #80 (label says another song) #3793 #1595 #3736. 3 of the 8 answer in the very middle the app already tried. NOT yet checked by the owner's ear. #3678 is a 3 min mix.
- **Proof that costs nothing:** Shazam says where in the song it is. The same song in two pieces that moved on by the same time = real (`analyse3.py`). A song heard once is weak.

## 6e. The plan after the tests (my proposal, waiting for the owner's OK; replaces 6c where they differ)
**Build now**
1. Record per item: every listen, version, failed state; keep the audio of unsolved items.
2. **Instagram's music label, moved up from "later":** posts take their song from it (then re-run the 374); on reels it's a clue.
3. Listening rule of 6c for Instagram and YouTube, >= 6.5 s apart. One confirming listen stays, as a setting: 46 -> 55 of 60 caught.
4. **Proven / heard once / title only** instead of a %: proven = same song twice at the right time, or label and listen agree.
5. **YouTube keeps its title as the fallback** (changed: the owner's plan dropped it): proven song > title that agrees > title alone, marked as a guess. Try both orders of "A - B".
6. "Different song" check must accept other spellings and versions (compare what both lead to on YouTube Music) before starting a multi-song run.
7. YouTube Music links directly; check the YouTube Music pick; remix part out; the caption "by"/dash rule out.
**After that:** slow retry of the 847, if the owner's ear agrees with the 8. **Later:** AI step, continuing after a rejection, hold-back per song, no-music cutting. Redo test 1 with the newer model.

## 7. Build order (after the go)
1. Run records + version label + Shazam failure as its own state.
2. Listening (parts, longest unheard stretch, confirm), YouTube included.
3. Music label, if the test shows it exists; Instagram posts.
4. YouTube Music check, direct use of YouTube Music links, Spotify artist (its title-only source has none: find where to read it).
5. Continue after a rejection; Manual bin "try again" does something new.
6. Hold-back per song; single -> multi hand-over.
7. Evidence step with limits; AI activity page shows every call.
8. "What was tried" view, guide page rewritten (it leaves out the 10 s limit), old rules and the remix part removed, D#/B# entries.
Each step is compared with the old results before the next.
