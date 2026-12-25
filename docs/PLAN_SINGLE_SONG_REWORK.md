# Plan: how one item becomes one song

_Last updated: 2026-12-24. The whole current plan in one place. NOTHING BUILT; waiting for the owner's OK to build._

How we got here (proposal, council, test numbers): `PLAN_SINGLE_SONG_HISTORY.md`. How it works today: `SINGLE_SONG_NOTES.md`. Owner's own words: `data/notes/2026-12-22_single_song_proposal.txt` (local).

## The idea in one line
Listen in more places, only trust what holds up, use text as a backup, and write down everything that was tried.

## What happens per kind
| Kind | What it does |
|---|---|
| Instagram post (photos) | read Instagram's own music label. No listening |
| Post that holds a video (#4913) | same as a reel |
| Reel, Short, YouTube video | the steps below |
| YouTube Music link | use that exact video, no search |
| Spotify | as today, plus the artist (find out where to read it) |
| Text | as today |

## Steps for reels, Shorts and videos
_Changed 2026-12-23 after the owner's comments: labels moved to the front, exact rules for the spots, a % for the system stays._
0. **Song label** (new, first because it's nearly free): YouTube's pill from the public Shorts page, Instagram's from its internal address. Only remembered here, it doesn't finish a reel or Short by itself: a label names ONE song even if the video has several (#2152). A photo post is finished by it.
1. **Get the audio** (sound only, up to 30 min) and keep it, so a retry never downloads again. **A full YouTube video (not a Short) tries its TITLE next, before listening** (2026-12-24: 49 of 62 judged right, Shorts 8 of 32); lines up -> proven. A "- Topic" channel = the video itself is the song, no search. Over 10 min = counts as several songs.
2. **Several-songs prediction.** Yes -> multi-song pipeline, once per item at most; nothing from it -> continue at 3.
3. **Search:** 10 s pieces, one at a time.
   - With a label: first the sound check against the label's song (YouTube Music part below); lines up -> **proven**, no listening. Else the middle first. Same song -> **proven**, finished after one listen. Other song -> listen on; it only counts as "several songs" if that other song is heard twice.
   - Order: middle, start, end, then always the middle of the biggest unheard gap; equal gaps -> the earlier one. In effect this IS the owner's halving, with both ends heard first.
   - Stops at the first song, or when no gap of 15 s or more is left, or after 10 pieces. 29 s: 3. 60 s: 5. 100 s: 5. 3 min: 9.
4. **Is it really the song, and the only one?** (changed 2026-12-24) Search YouTube Music, then the sound check (section below), which also shows WHICH PARTS of the video the song covers:
   - lines up, no uncovered stretch of 10 s or more -> **proven**, finished. No second Shazam listen.
   - **Jumps:** look for the SAME song again at another position in the uncovered seconds (15+ points) before measuring. Owner's labels: single-song false alarms 23 -> 11 of 86, several-song videos still 74 of 74 noticed, extra listen lands in another marked song 65 of 70.
   - lines up, but 10 s or more is uncovered -> listen in the middle of the longest uncovered stretch. Other song -> multi-song pipeline. Same song or nothing -> **proven**, noted "covers part of the video".
   - doesn't line up -> the old confirming listen: farthest unheard spot (start if equal). Same song, right time or not -> **heard twice** (one hit plus an agreeing label counts as twice); nothing -> **heard once**; other song -> same song under another name? else multi-song pipeline.
   - Test (`cover.py`, judged reels, saved audio): accepted 33 of 34 line up and 32 are covered; "multiple" 35 of 37 are either not lined up (12) or have 10+ s uncovered (23). Better than prediction + listen at the start (55 of 60), with ~2 of 34 false alarms, one of which (#912) seems to hold two songs. Small, and accepted reels are a kind sample.
5. **Nothing heard:** a Short's title or a reel's caption, ONLY if written like a song name (section "Reading titles and captions"), and only if it lines up by sound -> **proven**. Else the label alone, if there is one -> **label only**.
6. **AI evidence step** (when built): gets everything, the title included.
7. **A song-shaped title, not lined up**, the very last guess (a Short's joke title is never a guess, straight to Manual): when the AI step isn't there, is off, hit its limit or found nothing. Then the Manual bin with what was tried.
8. **YouTube Music pick:** see "The YouTube Music part, step by step" below.
**After a rejection:** the next step that hasn't run yet, never offering the rejected song again (built later).

**The % (settled 2026-12-24, details and a calculator: `docs/guide/plan-overview.html#percent`).** Song stores the WORD; % = right / decided for that word, plus a starting guess weighing 10 decisions (proven 95, name fits 90, label only 80, heard twice 75, heard once 50, check this 25; only proven is backed by tests: 91 of 91). Right = add/like/confirm, or rejected as "multiple" ONLY. Wrong = any "wrong song" tag (also together with "multiple" or "wanna add"), wrong version, artist, media. Not counted: no tag, error, skip, ignore, do later. Adding automatically (off) would use the careful lower end (90% range: 25/25 -> 90%, 5/5 -> 65%). _Older text:_ **The % stays, for the system.** `songs.confidence` is meant for "Add songs automatically when sure" (Setup says "Not working yet": nothing reads `auto_add_threshold`). Review shows words; the number behind each word comes from the owner's own decisions per word (proven > heard twice > heard once > title only), refreshed as they decide. Until a word has enough decisions it has no number, and nothing may be added automatically on it.

**Right time** = Shazam says where in the song the piece is. Listen 8 s later -> must be 8 s further on, within 0.1-0.3 s. Measured: 176 of 205 same-song pairs are within 0.3 s; #831, which the owner thinks is wrong, was 0.7 s off. Outside it is not proof of a wrong song.

**If the multi-song pipeline finds 0 or 1 song** after step 4 sent it there: the item stays a one-song item, best-supported song on top, the other as "also heard". No going back and forth.

**A failed Shazam call** = its own state, retried later, never "no song". Pieces go out 4 s apart (see "Why things fail" for why).

**Record per item:** version of this process, model version, every piece (where, answer, song id, time in the song), what failed, why it stopped. Everything from before = version 1.

## Song labels, what we know
- **Shorts** (all 187 read, public page, no login; `pill_yt.py`): 30 carry a real song name (15 with artist), 131 "Original Sound", 26 nothing. All 30 heard by Shazam: 28 answered, **27 agree with the label** (read by eye: other spellings and a mash-up count as agreeing), 1 unclear (#3456: label "Super Mario 64 Remastered - File Select", Shazam "Station Static" by Fatú three times; owner's ear needed). 2 where only the label knows a song (#2066 #2332). #804: the first piece gave a chance hit ("Just Breathe"), the label and two other pieces say "God Is": the label also protects against a needless multi-song run.
- **Reels:** 3 of 39 no-song reels had one. Not measured on normal reels. `audio_type` is `licensed_music` (picked from Instagram's library) or `original_sounds` (no name).
- **Judged reels** (`labels_ig.py`, `labels_read.py`; all read, 167 answered, Instagram never objected): of 99 accepted ones 44 have a label (44%), **43 of 44 are the accepted song** (two only by reading: "Hida Tanhou" = Visit to Hida, 青空のラプソディ = Rhapsody of Blue Sky); #2021 differs (label "Samba Sambo", Shazam "Hot Wings" twice, accepted). Of 62 "multiple" reels only 3 have one (#4453 #4629 #672), each naming ONE of the songs. So a label is nearly always right and also hints at a single song, but can hide a second one. #135 (rejected as wrong song): label "Feels (Sped up)".
- **Instagram's audio link works** (tried on #3356): the whole song (3:02) and a 30 s preview, no login, runs out after ~5 days, so fetch a fresh one when needed. Use: a play button in Review for photo posts, starting at the part the post uses. Don't store the songs.

## The YouTube Music part, step by step (tested 2026-12-23, BUILT 2026-12-24, D56)
Any language: no translating, no per-language rules. Three helpers: search finds, text sorts, **sound decides**.
**Sound check** = compare the item's OWN sound with the YouTube Music song directly, no Shazam (`data/single_song_test/direct.py`): loud points in both, paired up, count how many line up at one shift. Searches the whole song. 30 or more = same recording. ~2 MB download + 2-3 s of work per song.
1. **In:** title, artist, where the name came from, the item's kept audio (photo post: Instagram's song link).
2. **Search** "artist title", songs only, top 5. Search broke -> waits, tried again later, NOT "not found" (today both become `unmatched`). Nothing -> title without brackets/feat. -> normal YouTube -> "not found" (Manual).
3. **Text check, only sorts:** lower case, no accents, no brackets/feat., letters of every script kept. "Name fits" = title AND one artist AND same version words (remix, cover, live, sped up). Results where the name fits go first, the rest keep YouTube Music's order. Never says "wrong".
4. **Sound check** down that list, 3 at most. Name fits and lines up -> picked, stop. Otherwise look at all 3, most points wins if 30+.
5. **Nothing lines up:** a result whose name fits -> pick it, "name fits, sound not matched". None -> first result, "check this". Not lining up is NOT "wrong": sped up, pitched, live, other performer, quiet piano, loud talking.
6. **No audio** (typed text, Spotify, audio gone): name fits -> normal; else "check this". Download of a result fails -> once more, then next result; all failed -> step 5, sound "not checked", never "didn't match".
7. **Store:** video, points, where in the song and in the item, which of the three words, the other results.
8. Already in a playlist? (as now; the by-name option must keep all scripts: today's `_norm` leaves 240 of 4,265 songs with no name key.) Then Review can draw it. Not proven -> small note + the other results to swap to.
- Hand-picked songs and YouTube Music links skip 2-6. Multi-song pipeline: steps 2, 3, 5 only at first (its pieces need their own test).
- **Shazam's song number is NOT used here:** it works, but on all 47 comparable songs it never changed the pick: 36 line up directly; of the 11 that don't, 5 get the same Shazam number (piano, quiet, other versions), 4 of those already fit by name and the 5th is the first result anyway. It could only turn 5 "not matched" notes into "matched" (possible later add-on), and it only proves the result is what Shazam NAMED. The direct one checks against the item itself, so it also catches Shazam being wrong.
**Numbers:** 504 deliberately wrong pairs: at most 10 points; a second random 504 on 2026-12-24 (the one in the guide's chart): at most 14, so 30 is about twice the highest. First results of 36 Shazam-named songs: 28 lined up (87-4,456; second draw 29), 8 didn't (2-8; some truly wrong, some piano/other versions). Title picks the owner judged (52 of 80 downloaded): **accepted 32 of 33 line up, rejected 1 of 19**, and that one (#246) was rejected as "multiple", so the song is in it. One near miss: a very similar track by the same artist, 176 vs 608 for the right one -> why "most points wins". Text alone fits a result in 42 of 54 names, half of them non-English.
**What this changes elsewhere:** every guess can now be proven. Label -> found -> lines up = **proven, no Shazam needed**. Title, after listening found nothing -> only counts if it lines up; if not -> AI step; only without that shown as "check this". The confirm listen stays, to notice a second song. To test at build: whether the lined-up part's length can do that job too.

## Instagram posts
- 390 in the DB: 374 couldn't open, 12 no song, 4 with a song (2 caption guesses #2006 #2052, 2 with video #4913 #4894).
- The web page has no music, but Instagram's internal address does: `GET /api/v1/media/<id>/info/` with the owner's cookies -> `music_metadata.music_info.music_asset_info` (title, artist), `music_consumption_info.audio_asset_start_time_in_ms` (which part plays), plus a link to the audio itself (link not tried yet; such links usually expire).
- Tested on 10 random "couldn't open" posts: 2 gone, 8 of 8 others gave a song: #2360 #3344 #3352 #3356 #3443 #3839 #4415 #4679. **Owner still to compare a few with the phone app.**
- Then read the other ~376 slowly (8-15 s apart, stop at the first objection). Dry run first.

## Owner's ear on the no-song reels (2026-12-23)
#1140 right (its name means "Blooming in the Mud"), #3482 #3633 #4248 #4397 right, #3678 right (7-8 songs), #3655 right song but another singer's cover (the reel is an ad version; wanted: a YouTube video the owner found by hand, which they'd add next to it), #831 probably wrong. So 7 of 39 no-song reels (~18%) -> roughly 150 of the 847, wide margin. Retry is worth it.

## The rest of an item's life (settled 2026-12-24; full version with diagrams: `docs/guide/plan-life.html`)
- **Trouble is never "no song":** no internet / Shazam silent / YouTube Music down -> wait 10 min, no try used up. Instagram login expired or objecting -> all Instagram items stop, notice shown. One item won't open -> again after 1 h, 6 h, 1 day, then Manual "Couldn't open". Deleted/private -> once more next day.
- **Batches of 5**, a button press waits its turn. Order: Quick add, most-sent, newest.
- **Rejected:** song blocked for THIS item (video, Shazam number, title + artist). By reason: wrong song -> keep looking; same creator / same name -> first those results; multiple -> multi-song pipeline, song not blocked; wanted remix or original -> search the other version, no sound check when a different recording is wanted; "error" -> everything once more; wanted anyway / artist / media / no reason -> nothing by itself, a "Keep looking" button.
- **Keep looking** = first thing in the record not done yet; 10 pieces for the item's whole life.
- **Try again** (Manual) only does what's new or broke; says so if nothing is. Nothing re-runs by itself because of a new version.
- **Kept sound:** everything, by default (owner, 2026-12-24); setting: delete 30 days after the item is finished.
- **Several reject tags at once are all true** (owner): "multiple" + "wrong song" = several songs AND the found one is wrong -> block it, then multi-song pipeline. "Wrong" + "wanna add" (10x) -> add it, keep looking for the real one.
- **Always store why** something failed; today nothing is stored for any of ~1,390 stuck items. See "Why things fail".
- **The owner's six choices are in (2026-12-24):** all my picks, except kept sound = keep everything. Four are settings in Preferences: after "wrong song", after "multiple", kept sound, unsure songs in Review.

## What else this touches (traced 2026-12-23)
- **The one-pass lock:** a batch is 50 items; with ~4 listens each that's ~20+ min, and `run_exclusive` buttons ("Try again", Dashboard) just do nothing while a pass runs. -> small batches, newest/Quick add first, and buttons that queue.
- **Multi-song pipeline** shares `ig_fetch.shazam` (failed = "no match" there too, fix both) and decides "add next to it or replace" by `resolution_method != "multisong"`.
- **Screener + training** download the same audio again (`load_or_build_mel`); the kept audio should serve them all. The caption model reads `metadata_json` title/caption: keep those names. The prediction must run inside this path even with the screener off (3 s to load on the weak laptop, then instant).
- **Where methods are named:** Dashboard filter + chart, Review, Setup's reprocess counts, `nav.py` words. New ones needed: label, title only.
- **%:** Review "sure", History's automatic tag, the run page, `song_playlists` / `add_history` copies.
- **Statuses** `fetched / needs_manual / failed` are read by Quick add, Do later, Manual, Dashboard, search: keep them, add detail in the record.
- **Tiers** (`max_effort_tried`, `resolution_exhausted`): Manual bin counts and retry use them; replace there first.
- **Remix:** the 23 existing "original" songs stay visible; `redetect.py` uses the same helpers.
- **resolve_link never touches an item that has songs** (invariant 2): retry and after-a-rejection need their own explicit path.

## Build order
1. **BUILT 2026-12-24 (D55):** record + version + failed state + keeping the audio + settings (`shazam_gap_s`, `long_video_min`, `keep_sound`).
2. **BUILT 2026-12-24 (D56):** the YouTube Music part with the sound check, its word and other results in Review.
   **BUILT 2026-12-24 (D57):** song labels: photo posts, reels when Shazam finds nothing, Shorts before the title. (The guide's `plan-overview.html#order` is the order the owner approved.)
3. **BUILT 2026-12-25 (D58):** steps 1-4 for reels and YouTube; the prediction runs after, not in front.
4. Steps 5-7: text clues, YouTube Music check, YouTube Music links, words instead of %. Remove the remix part, the caption "by"/dash rule, the "tiers".
5. Manual bin: "what was tried", and a retry that does something new.
6. Compare old and new on items already decided; then, on the owner's go, re-run posts and the 847.
7. Guide page, D#/B# entries.

## Why things fail (measured 2026-12-24; the app stores no reason today, the rework always must)
- Reels that won't open: 22 of 25 asked again are gone or private, 3 open now. Photo posts: 11 of 15 are pictures, all 11 with a song label; 4 gone.
- "No song" reels: no streaks beyond chance, so no Shazam limit. The suspicious 2 Nov night (627 calls) replayed slowly: 5 of 60 answered, 0 errors, so mostly unknown music. Its slow answers stay unexplained.
- YouTube's "prove you're not a bot" (31x) is a real limiter: pause YouTube downloads an hour. **Shazam pace: 4 s between calls (corrected 2026-12-24, was 6.5), in the multi-song pipeline too; slow down when an answer takes > 20 s; a 45 s timeout is a FAILURE, never "no song".** Evidence: the app's gap is 1 s, but the normal finder really runs at 3-4 s per call (571 songs in its busiest hour, fine); the harvest ran 284 videos at 4 s; it had gone quiet once at ~100 calls in 8 min (B20); multi runs of ~8 pieces at 1.4 s are fine; run #4829 on 2 Nov took 41 s per piece = Shazam not answering, stored as "no song".
- Long videos: the detector looks at 10 min (`features.MAX_SECONDS`, a round safety number, no measured reason). After that the multi-song pipeline listens every 15 s over the full length. Measured on this laptop: 10 min = 5 s and 509 MB, 30 min = 10 s and 528 MB, so raise it to 30 min (same as `service.MAX_VIDEO_S`). Untested on real long videos: there are none, and the model learned from short ones. Over 30 min: straight to the multi-song pipeline.

## Reading titles and captions (from reading 170 titles + 130 captions, then counting all; 2026-12-24)
- Full videos name their song, Shorts don't (~1 in 9). Captions ~1 in 5, on no-song reels ~1 in 10. 134 reels share a caption with another reel (one text on 28): copied, says nothing.
- "A - B": both orders; the channel name tells the artist side (27 artist first, 7 song first, 28 unclear -> try both). "Song | extra": song BEFORE the line (today: after). "Song / singer", ／, //: song first. 「」『』: song inside. 【】: artist or a label. "- Topic": official. "X by Y" only with a name before "by"; most common before it: produced, support, inspired, animation. Hashtags: for the AI step.
- At most 3 readings, each must line up by sound. Measure on judged items at build.

## Later
- Evidence step with AI (comments, on-screen text, title; must quote its source), with an on/off and a daily limit.
- **Speech and lyrics as evidence** (owner's idea, both pipelines): a speech-to-text model (e.g. Whisper) on the audio. Good for "this song is called..." and sung lines to search for. Risk: such models invent words over music. Try on the real PC first.
- After a rejection: carry on listening, ignoring the rejected song. Until then: "multiple" -> multi-song pipeline.
- Multi-song hold-back: proof per song instead of a share of all pieces.
- Cutting out no-music parts (half the reels have none).
- AI activity page also shows the multi-song calls.
- Redo test 1 when a better model is trained (nothing is stuck: all files are on this drive; training stopped 4 of 6 runs in and needs a graphics card this laptop lacks); maybe switch the confirming listen off.

## Dropped, and why
Listening to every part / four outcomes (one confirming listen does the job) · a fixed % per method (replaced by one measured from decisions).

## Step 5, how it's being built (started 2026-12-25; tick off as done)
**Landmine:** the owner's running app (8077) reads templates from disk with OLD Python. Every template change must also render without the new variables (`{% if x %}`, no attributes of undefined). After each template change check `/`, `/review`, `/manual`, `/rejected`, `/tags`, `/settings` on 8077 (GET only).
- [x] `resolve/why.py` (tag meanings, `rejection_tags.means`; right/wrong), `app/sure.py` (WORD case, `percents`, `view`, `number`), `resolve/again.py` (`has_new`, `nothing_new`, `blocked`, `heard_before`, `queue`, `stop`, `after_reject`, `other_results`, `other_version`, `bring_back_if_both`); columns `links.look_again` (look|original|version|multi), `songs.heard`, `rejection_tags.means` + migrations
- [x] `session.py`: at start fill `means` where NULL from `why.KNOWN` by lower-case name ("" = the owner chose "nothing"); brand-new empty install: create the KNOWN tags
- [x] (untested) `runner.py`: pending also picks `look_again in (look, original, version)`; guard lets those through; `opt["blocked"]`, `opt["blocked_videos"]`, `before` from `again.heard_before`; `other_results` first; never-tried items first; results already on the item are skipped (not for kind text); nothing found -> `needs_manual`; WAITING keeps fetch_status; given up -> look_again None; re-read look_again before storing; `heard` stored from the "sure" word; no tiers/`resolution_exhausted`
- [x] `listen.py` `_Ears.at`: a blocked song becomes `{"status": "none"}`, step result `blocked`; `match.pick` drops `blocked_videos`; `match_song` too
- [x] captions (`parse_caption_song`) only count when the sound lines up; YouTube Music link = that exact video; `expand_originals` no longer called (the 23 existing originals stay)
- [x] `record.view(s, links)` + `_ui/tried.html` ("What was tried") on Review's item side and per row in the Manual bin
- [x] Manual bin tabs: new | nothing | failed; "Try the next N" (setting `retry_batch` 25), per item "Try again" / "Do it all again anyway"; Settings' reel retry button -> link to the Manual bin
- [x] Rejected: "Keep looking" replaces Re-detect (`redetect.py` deleted); restore/ignore/manual add+replace call `again.stop`; tag "want_anyway" also adds to the ticked playlists
- [x] (untested) `screener._auto_run_next`: `look_again == "multi"` first, inside the daily cap (step `multi_auto`); pipeline never offers a blocked song; a run that finds nothing for an item without songs -> `needs_manual`
- [x] (Tags page meaning still to do) Review: word + % (`sure.view`) instead of the made-up %, "Second guess, you rejected X"; history stores `sure.number`; filter "How sure" uses `sure.WORD`; Tags page: choose what a tag means
- [x] settings rows written, `unsure_songs` still to use in review_pool: `after_wrong` (look|ask), `after_multiple` (run|ask, shown when ms_auto_run on), `retry_batch`, `unsure_songs` (mixed|hidden, review_pool)
- [ ] test on a DB copy (fake Shazam + a few real items), pages at 683/1366/2560; D61, guide, NEXT_SESSION, CLAUDE.md
- **State 2026-12-25, later:** the logic is built and passes its test on a DB copy (`data/_s5/t.py`, gitignored, delete at the end; fakes Shazam and YouTube Music). NOT wired to any page yet: `/review/reject` must call `again.after_reject(s, song)` and show its text as `msg`. `redetect.py` still exists until the Rejected page changes. The owner turned automatic runs ON today (`ms_auto_run`), so the "leave it off" notes are outdated; a restart cuts off a run that's going (check `multisong_runs.status='running'` first).
- **State, later still:** pages wired and committed (Review, Manual bin, Rejected, Settings). LEFT: (1) Tags page: a select per reject tag for `means` (`why.MEANS` texts, "" = nothing by itself; `/tags/edit` + `review.update_tag/create_tag` need `means`; `static/js/pages/tags.js` saves per field); (2) nothing on the new pages was looked at yet: restart the preview (port 8079, `scripts/preview_db.py` first), check Review single/multi, reject panel with "add it anyway", Manual bin's 3 tabs, Rejected, at 683/1366/2560; a REAL retry of 2-3 items on a DB copy; (3) rerun `data/_s5/t.py`, then delete `data/_s5`; (4) D61 in DECISIONS, PROJECT_STATE, ARCHITECTURE, guide (`plan-life`, `plan-overview#order` step 5 "Built", resolving + review pages), `build_guide_data.py`, NEXT_SESSION, CLAUDE.md (invariant 2: `look_again` is the one way past the guard); (5) tell the owner: Settings -> App -> Restart the app, and that automatic multi-song runs are on (10 used today).
- **State after that:** Tags page done (`/tags/means`, a select per reject tag). Seen in the preview at 1366 px: Review with one song (word + %, "What was tried", reject panel with "add it anyway") and the Manual bin: good. STILL TO CHECK: Tags and Rejected pages, a rejection in the preview DB, multi-song Review, all at 683 and 2560 px, Settings rows (`after_wrong`, `retry_batch`, `unsure_songs`, `after_multiple`); then points (2, the real retry) to (5) above.
- **DONE 2026-12-25 (D61).** Checked: 20 faked cases on a DB copy, 2 real retries, pages at 683/1366/2560. Not checked: a retry that has to download from Instagram again (path unchanged since step 4). Steps 6-7 need the owner's go.
