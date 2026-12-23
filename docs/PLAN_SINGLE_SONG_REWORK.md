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
1. **Get the audio** and keep it while the item is unsolved, so a retry never downloads again.
2. **Several-songs prediction.** Yes -> multi-song pipeline. An item goes there once at most; if it comes back with nothing, continue at 3.
3. **Search:** Shazam 10 s pieces, one at a time: middle, start, end, then the middle of the longest unheard gap. Stop at the first song, when no gap of 15 s is left, or after 10 pieces. (29 s = up to 3, 3 min = up to 9.)
4. **Confirm:** one more piece at the end of the clip farthest from the hit (a setting):
   - same song, right time -> **proven**
   - same song, other time -> **heard twice** (normal for edits that jump inside a song; also what a chance match looks like)
   - nothing -> **heard once**
   - other song -> first check it isn't the same song under another name or version (compare what both lead to on YouTube Music); else multi-song pipeline
5. **Text clues**, only if nothing was heard or it was heard once. YouTube: the title, both orders of "A - B". Reel: Instagram's label (read only now, to save requests). Clue agrees with what was heard -> **proven**. Only a clue -> **title only** / **label only**.
6. **YouTube Music:** compare the top results with the wanted title + artist instead of taking the first; a weak fit gets a "check this" mark. The original YouTube video stays available as a choice.
7. **Review** shows how it was found in words, no %. Nothing at all -> **Manual bin**, with the list of what was tried.

**Right time** = Shazam says where in the song the piece is. Listen 8 s later -> must be 8 s further on, within 0.1-0.3 s. Measured: 175 of 204 same-song pairs are within 0.3 s; #831, which the owner thinks is wrong, was 0.7 s off. Outside it is not proof of a wrong song.

**If the multi-song pipeline finds 0 or 1 song** after step 4 sent it there: the item stays a one-song item, best-supported song on top, the other as "also heard". No going back and forth.

**A failed Shazam call** = its own state, retried later, never "no song". Pieces go out >= 6.5 s apart (1,180 in a row without one failure).

**Record per item:** version of this process, model version, every piece (where, answer, song id, time in the song), what failed, why it stopped. Everything from before = version 1.

## Instagram posts
- 390 in the DB: 374 couldn't open, 12 no song, 4 with a song (2 caption guesses #2006 #2052, 2 with video #4913 #4894).
- The web page has no music, but Instagram's internal address does: `GET /api/v1/media/<id>/info/` with the owner's cookies -> `music_metadata.music_info.music_asset_info` (title, artist), `music_consumption_info.audio_asset_start_time_in_ms` (which part plays), plus a link to the audio itself (link not tried yet; such links usually expire).
- Tested on 10 random "couldn't open" posts: 2 gone, 8 of 8 others gave a song: #2360 #3344 #3352 #3356 #3443 #3839 #4415 #4679. **Owner still to compare a few with the phone app.**
- Then read the other ~376 slowly (8-15 s apart, stop at the first objection). Dry run first.

## Owner's ear on the no-song reels (2026-12-23)
#1140 right (its name means "Blooming in the Mud"), #3482 #3633 #4248 #4397 right, #3678 right (7-8 songs), #3655 right song but another singer's cover (the reel is an ad version; wanted: a YouTube video the owner found by hand, which they'd add next to it), #831 probably wrong. So 7 of 39 no-song reels (~18%) -> roughly 150 of the 847, wide margin. Retry is worth it.

## Build order
1. Record + version + failed state + keeping the audio.
2. Posts from Instagram's label.
3. Steps 1-4 for reels and YouTube.
4. Steps 5-7: text clues, YouTube Music check, YouTube Music links, words instead of %. Remove the remix part, the caption "by"/dash rule, the "tiers".
5. Manual bin: "what was tried", and a retry that does something new.
6. Compare old and new on items already decided; then, on the owner's go, re-run posts and the 847.
7. Guide page, D#/B# entries.

## Later
- Evidence step with AI (comments, on-screen text; must quote its source), with an on/off and a daily limit.
- After a rejection: carry on listening, ignoring the rejected song. Until then: "multiple" -> multi-song pipeline.
- Multi-song hold-back: proof per song instead of a share of all pieces.
- Cutting out no-music parts (half the reels have none).
- AI activity page also shows the multi-song calls.
- Redo test 1 with the newer model; maybe switch the confirming listen off.

## Dropped, and why
Halving (barely starts on short clips) · listening to every part / four outcomes (one confirming listen does the job) · a % that climbs (nothing measured behind it).
