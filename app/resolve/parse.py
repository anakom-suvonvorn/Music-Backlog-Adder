"""Pure-code heuristics for turning a video/track title into artist + song,
and for spotting videos that contain multiple songs. No network, no LLM.
"""
from __future__ import annotations

import re

# Junk commonly appended to YouTube music titles.
_NOISE = re.compile(
    r"""\s*[\(\[]?\s*
        (official\s*(music\s*)?(video|audio|lyric\s*video|mv|m/v)|
         lyric[s]?(\s*video)?|audio|mv|m/v|visualizer|
         hd|4k|full\s*version|color\s*coded)
        \s*[\)\]]?\s*""",
    re.IGNORECASE | re.VERBOSE,
)

# Channel-name suffixes oEmbed adds.
_CHANNEL_NOISE = re.compile(r"\s*-\s*topic$", re.IGNORECASE)

# Titles that suggest a video holds MANY songs (compilation, mix, ranking,
# recommendations, album rundown, "songs in X", etc.) — not an exhaustive list.
_MULTI_SONG_HINTS = re.compile(
    r"\b(playlist|mix|best\s*of|top\s*\d+|tier\s*list|tierlist|ranking|recommend\w*|"
    r"compilation|megamix|mashup|\d+\s*songs|my\s*favorite\s*songs|songs?\s+(in|from|of)|"
    r"album|tracklist|every\s+song)\b",
    re.IGNORECASE,
)

_SEP = re.compile(r"\s+[-–—:|]\s+")


def clean_title(title: str) -> str:
    title = _NOISE.sub(" ", title)
    return re.sub(r"\s{2,}", " ", title).strip(" -–—|:")


def looks_like_multi_song(title: str, *, chapter_count: int = 0) -> bool:
    """True if the video likely contains multiple songs."""
    if chapter_count >= 4:
        return True
    return bool(_MULTI_SONG_HINTS.search(title or ""))


def parse_artist_title(title: str, channel: str | None) -> tuple[str | None, str | None, float]:
    """Return (artist, song_title, confidence).

    Strong signal: "Artist - Title" in the video title. Otherwise fall back to
    the cleaned title as the song and the channel (minus "- Topic") as artist.
    """
    raw = title or ""
    cleaned = clean_title(raw)

    parts = _SEP.split(cleaned, maxsplit=1)
    if len(parts) == 2 and parts[0] and parts[1]:
        artist, song = parts[0].strip(), parts[1].strip()
        return artist, song, 0.8

    # No separator: cleaned title is the song; channel may be the artist.
    artist = None
    if channel:
        ch = _CHANNEL_NOISE.sub("", channel).strip()
        if ch and not re.search(r"vevo$", ch, re.IGNORECASE):
            artist = ch
    confidence = 0.5 if cleaned else 0.0
    return artist, (cleaned or None), confidence
