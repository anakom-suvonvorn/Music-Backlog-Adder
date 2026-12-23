# Plan: how one item becomes one song

_Last updated: 2026-12-23. The whole current plan in one place. NOTHING BUILT; waiting for the owner's OK to build._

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
1. **Get the audio** and keep it while the item is unsolved, so a retry never downloads again.
2. **Several-songs prediction.** Yes -> multi-song pipeline, once per item at most; nothing from it -> continue at 3.
3. **Search:** 10 s pieces, one at a time.
   - With a label: the middle first. Same song -> **proven**, finished after one listen. Other song -> listen on; it only counts as "several songs" if that other song is heard twice.
   - Order: middle, start, end, then always the middle of the biggest unheard gap; equal gaps -> the earlier one. In effect this IS the owner's halving, with both ends heard first.
   - Stops at the first song, or when no gap of 15 s or more is left, or after 10 pieces. 29 s: 3. 60 s: 5. 100 s: 5. 3 min: 9.
4. **Confirm** (a setting): one more piece, at the unheard spot farthest from the hit; start and end equally far -> the start (it caught 55 of 60, the end 54). Nothing unheard left -> skipped.
   - same song, right time -> **proven** · same song, other time -> **heard twice** · nothing -> **heard once** · other song -> same song under another name? else multi-song pipeline
5. **Nothing heard:** the label alone, if there is one -> **label only**.
6. **AI evidence step** (when built): gets everything, the title included.
7. **Title only**, the very last guess: when the AI step isn't there, is off, hit its limit or found nothing. Then the Manual bin with what was tried.
8. **YouTube Music pick, checked in ANY language** (owner, 2026-12-23: their music is very broad: French, Spanish, Thai incl. "karaoke" spelling, Romanian, Chinese...; no Japanese-only rule, and no translating). Why check at all: the search always returns something, even when it doesn't have the song, and the app takes the first (#276). It's usually right: 928 of 959 Shazam picks looked fine, 73 of 97 title picks. So it's a safety net, in two layers:
   - **Text, only to say "clearly fine":** top 5 results; title and artist compared after removing accents, brackets, feat.; version words (remix, cover, live) must match. Good match -> done.
   - **Can't tell from the text** (other script, translated or romanised name) -> NOT counted as wrong; **compare by sound**: let Shazam hear 10 s of the candidate and see if it returns the same Shazam song number as the reel did. Works the same in every language. Costs one small YouTube download + 1-2 Shazam calls, only for the doubtful ones.
   - Neither helps (Shazam doesn't know the song) -> keep the first result, marked "check this".
   - **Idea, NOT tested yet:** test on saved picks, with wrong ones and many scripts in the mix, before building.
**After a rejection:** the next step that hasn't run yet, never offering the rejected song again (built later).

**The % stays, for the system.** `songs.confidence` is meant for "Add songs automatically when sure" (Setup says "Not working yet": nothing reads `auto_add_threshold`). Review shows words; the number behind each word comes from the owner's own decisions per word (proven > heard twice > heard once > title only), refreshed as they decide. Until a word has enough decisions it has no number, and nothing may be added automatically on it.

**Right time** = Shazam says where in the song the piece is. Listen 8 s later -> must be 8 s further on, within 0.1-0.3 s. Measured: 176 of 205 same-song pairs are within 0.3 s; #831, which the owner thinks is wrong, was 0.7 s off. Outside it is not proof of a wrong song.

**If the multi-song pipeline finds 0 or 1 song** after step 4 sent it there: the item stays a one-song item, best-supported song on top, the other as "also heard". No going back and forth.

**A failed Shazam call** = its own state, retried later, never "no song". Pieces go out >= 6.5 s apart (1,180 in a row without one failure).

**Record per item:** version of this process, model version, every piece (where, answer, song id, time in the song), what failed, why it stopped. Everything from before = version 1.

## Song labels, what we know
- **Shorts** (all 187 read, public page, no login; `pill_yt.py`): 30 carry a real song name (15 with artist), 131 "Original Sound", 26 nothing. All 30 heard by Shazam: 28 answered, **27 agree with the label** (read by eye: other spellings and a mash-up count as agreeing), 1 unclear (#3456: label "Super Mario 64 Remastered - File Select", Shazam "Station Static" by Fatú three times; owner's ear needed). 2 where only the label knows a song (#2066 #2332). #804: the first piece gave a chance hit ("Just Breathe"), the label and two other pieces say "God Is": the label also protects against a needless multi-song run.
- **Reels:** 3 of 39 no-song reels had one. Not measured on normal reels. `audio_type` is `licensed_music` (picked from Instagram's library) or `original_sounds` (no name).
- Not known: how often a label is wrong or hides a second song. **Test approved 2026-12-23 and started** (`labels_ig.py`, log `labels_ig.log`, resumable): read the labels of ~170 reels they already judged AND whose listens are saved (64 multiple, 4 wrong, ~100 accepted): info reads only, no downloads, 8-15 s apart, ~35 min.
- **Instagram's audio link works** (tried on #3356): the whole song (3:02) and a 30 s preview, no login, runs out after ~5 days, so fetch a fresh one when needed. Use: a play button in Review for photo posts, starting at the part the post uses. Don't store the songs.

## Instagram posts
- 390 in the DB: 374 couldn't open, 12 no song, 4 with a song (2 caption guesses #2006 #2052, 2 with video #4913 #4894).
- The web page has no music, but Instagram's internal address does: `GET /api/v1/media/<id>/info/` with the owner's cookies -> `music_metadata.music_info.music_asset_info` (title, artist), `music_consumption_info.audio_asset_start_time_in_ms` (which part plays), plus a link to the audio itself (link not tried yet; such links usually expire).
- Tested on 10 random "couldn't open" posts: 2 gone, 8 of 8 others gave a song: #2360 #3344 #3352 #3356 #3443 #3839 #4415 #4679. **Owner still to compare a few with the phone app.**
- Then read the other ~376 slowly (8-15 s apart, stop at the first objection). Dry run first.

## Owner's ear on the no-song reels (2026-12-23)
#1140 right (its name means "Blooming in the Mud"), #3482 #3633 #4248 #4397 right, #3678 right (7-8 songs), #3655 right song but another singer's cover (the reel is an ad version; wanted: a YouTube video the owner found by hand, which they'd add next to it), #831 probably wrong. So 7 of 39 no-song reels (~18%) -> roughly 150 of the 847, wide margin. Retry is worth it.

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
1. Record + version + failed state + keeping the audio.
2. Posts from Instagram's label.
3. Steps 1-4 for reels and YouTube.
4. Steps 5-7: text clues, YouTube Music check, YouTube Music links, words instead of %. Remove the remix part, the caption "by"/dash rule, the "tiers".
5. Manual bin: "what was tried", and a retry that does something new.
6. Compare old and new on items already decided; then, on the owner's go, re-run posts and the 847.
7. Guide page, D#/B# entries.

## Later
- Evidence step with AI (comments, on-screen text, title; must quote its source), with an on/off and a daily limit.
- **Speech and lyrics as evidence** (owner's idea, both pipelines): a speech-to-text model (e.g. Whisper) on the audio. Good for "this song is called..." and sung lines to search for. Risk: such models invent words over music. Try on the real PC first.
- After a rejection: carry on listening, ignoring the rejected song. Until then: "multiple" -> multi-song pipeline.
- Multi-song hold-back: proof per song instead of a share of all pieces.
- Cutting out no-music parts (half the reels have none).
- AI activity page also shows the multi-song calls.
- Redo test 1 with the newer model; maybe switch the confirming listen off.

## Dropped, and why
Listening to every part / four outcomes (one confirming listen does the job) · a fixed % per method (replaced by one measured from decisions).
