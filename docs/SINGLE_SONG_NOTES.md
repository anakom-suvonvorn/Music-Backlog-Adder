# Single-song pipeline: working notes from the 2026-12-22 read

_Last updated: 2026-12-22. Facts read from the code/data, for the explanation to the owner. No code changed._

## Finding the song (`app/resolve/`)
- YouTube / Shorts / YT Music links (`youtube.py`): ONLY the title + channel from YouTube's oEmbed. Never listens to the audio, never reads description/comments. "A - B" in the title = artist A, song B (certainty 0.8); no dash = whole title is the song, channel is the artist (0.5). Title words like mix / playlist / album / "songs from" = multi-song: yt-dlp chapters, else AI on title+description, else Manual bin.
- Instagram (`instagram.py`): yt-dlp downloads the audio with cookies; ONE Shazam call on the whole file (`ig_fetch.shazam`, 45 s limit); hit = 0.85. Else first caption line shaped "X - Y" or containing "by" = 0.4. Else Manual bin. A Shazam error/timeout returns None, the same as "no match" (nothing records which).
- Spotify (`spotify.py`): oEmbed title only, no artist (0.7). Text (`text.py`): the text itself is the query (0.6 / 0.4 / 0.25 by word count); tip-like words = "not music".
- Tiers: `runner.resolve_link` always passes TIER_MAX and every resolver ignores `max_tier`, so the "try harder each time" escalation in the docstring doesn't exist in the finding step.

## Shazam (shazamio 0.8.1, core 1.1.2)
- `Shazam().recognize(path)` with a longer file fingerprints ONLY the centred 10 s (library's own docs: 60 s file -> 25-35 s). So an Instagram reel gets exactly one listen, at its middle, one try. To verify offline by comparing signatures.
- The library retries 429/5xx itself (up to 20 attempts, 60 s), our wrapper cuts at 45 s and turns any error into None.

## YouTube Music match (`app/ytmusic/match.py`, `ytmusic_search.py`)
- Search "artist title", songs filter, no login; takes the FIRST result as is: nothing compares it with what was asked. `song.title` stays the resolver's, only the video id/link (and a missing artist) are filled.
- The link's own YouTube video id is never used, even for YT Music links: title -> search again.
- No result -> AI cleans the text into a query (if AI is on) and searches once more -> else status "unmatched" (parked until a button). A network error in the search also looks like "no result".
- Remix/cover words in the title (`resolve/variants.py`) -> a second "original" song on the item with the stripped title.
- VERIFIED offline 2026-12-22: 60 s file's fingerprint == its middle 10 s alone == another file with the same middle but different start/end. One listen, middle 10 s, the rest is never heard.

## Data (real DB, read-only, 2026-12-22)
- Items: ig_reel 2,500 found / 835 no song / 146 couldn't open; ig_post 4 / 12 / 374 couldn't open; YouTube 330 found / 18 not; text 711 found. The AI helper is off (`llm_mode` pure_only), so no AI step ever ran here; nothing is ever "exhausted".
- Decided songs, rejected vs added+confirmed: Shazam 104 vs 373 (66 of the rejections tagged "multiple not just one", 27 "wrong song"); YouTube title 38 vs 57 (22 wrong song, 11 multiple); caption 11 vs 14 (10 wrong song); text 4 vs 101. YouTube title without a dash (0.5): 34 rejected, with a dash (0.8): 4.
- Matched video == the link's own video: Shorts 0/173, videos 13/147, YT Music 1/2.
- Manual bin's "try again" re-listens to the same middle 10 s (limit 500 items), label says "Shazam + local AI" though no AI runs.
- Instagram opened 3,355: Shazam named 2,347 (70%), caption guess 161 (5%), nothing 847 (25%). Hit rate steady 65-80% across item order and logged sessions: no sign of blocks lost to Shazam rate limits.
- Pick check (only songs whose picked video is in a cached playlist, so a kind sample): title or artist fits: Shazam 928/959 (the misfits sampled are nearly all the same song in another script), text 228/231, YouTube title 73/97, caption 24/32. "Fits" is a rough name comparison, some "only artist fits" are wrong picks.
- Examples: #271 Pokemon-jingle Short -> "Iris"; #1342 "This Vocaloid Song Goes HARD" -> Mesmerizer; #1710 "Shelter - Porter Robinson and Madeon (piano)" split the wrong way round; #528 same; #276 Shazam right (Triple Baka), YouTube Music pick wrong (Mesmerizer); #669/#939/#1079/#1591 caption "If you enjoyed, please support by subscribing..." -> "I Wanna Be Yours" (the word "by").
- NOT known: how many of the 847 have a findable song elsewhere in the clip. Saved full sweeps cover only 13 reels, all found already, so they can't answer it. Needs a test: re-download ~40, listen at several spots.
- Guide `resolve.html` gaps: says "Shazam the mp3" without the middle-10-s fact; certainty numbers are fixed per method, not measured; doesn't stress YouTube is never listened to.

## Redesign ideas to discuss (not decided)
1. Listen at several spots (e.g. start/middle/end, more if they disagree); agreement = real certainty, disagreement = hint of several songs.
2. YouTube: listen too, and/or use the link's own video when it is a song; try both title orders.
3. Check the YouTube Music pick against the asked title+artist (compare top 5, allow other scripts); flag weak ones instead of taking the first.
4. Tell "Shazam knows nothing" apart from "the call failed"; stricter caption rule; honest retry that tries something new; keep a trace per item like the multi-song run page.
