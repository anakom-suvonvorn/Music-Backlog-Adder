"""YouTube / Shorts / Music resolver.

Tier 0 (pure code):
  - oEmbed gives title + channel -> parse "Artist - Title".
  - If it looks like a multi-song video (compilation/mix/recommendations/etc.),
    fetch chapters via yt-dlp and split into one song per chapter (still pure code).
Escalation (handled by runner): a multi-song video with no chapters, or an
unparseable title, becomes needs_manual and can be retried at a higher tier
later (LLM parsing of the description/comments).
"""
from __future__ import annotations

from app.db.models import TIER_PURE
from app.resolve import parse
from app.resolve.base import NEEDS_MANUAL, RESOLVED, SongCandidate, ResolveOutcome, lookup_failed
from app.resolve.fetch import oembed_youtube, ytdlp_info


def resolve(canonical_url: str, max_tier: int) -> ResolveOutcome:
    info, reason = oembed_youtube(canonical_url)
    if info is None:
        return lookup_failed(reason, TIER_PURE)

    title = info.get("title", "")
    channel = info.get("author_name")
    meta = {"title": title, "channel": channel, "source": "oembed"}

    if parse.looks_like_multi_song(title):
        songs = _split_compilation(canonical_url, meta)
        if songs:
            return ResolveOutcome(status=RESOLVED, tier_used=TIER_PURE, songs=songs, metadata=meta,
                                  detail="multi-song video split by chapters",
                                  steps=[{"step": "chapters", "result": "song", "count": len(songs)}])
        # No chapters to split — flag for LLM multi-song extraction (runner escalates).
        meta["is_multi_song"] = True
        return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE, metadata=meta,
                              detail="multi-song video, no chapters",
                              steps=[{"step": "chapters", "result": "none"}])

    artist, song, conf = parse.parse_artist_title(title, channel)
    if not song:
        return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE, metadata=meta)
    cand = SongCandidate(title=song, artist=artist, confidence=conf, method="oembed", evidence=title)
    return ResolveOutcome(status=RESOLVED, tier_used=TIER_PURE, songs=[cand], metadata=meta,
                          steps=[{"step": "title", "result": "song", "title": song, "artist": artist}])


def _split_compilation(url: str, meta: dict) -> list[SongCandidate]:
    info = ytdlp_info(url)
    if not info:
        return []
    chapters = info.get("chapters") or []
    meta["chapter_count"] = len(chapters)
    # Keep the description around for LLM multi-song parsing if there are no chapters.
    meta["description"] = (info.get("description") or "")[:4000]
    songs: list[SongCandidate] = []
    for ch in chapters:
        chtitle = (ch.get("title") or "").strip()
        if not chtitle:
            continue
        artist, song, conf = parse.parse_artist_title(chtitle, None)
        if song:
            songs.append(
                SongCandidate(title=song, artist=artist, confidence=max(conf - 0.1, 0.3),
                              method="chapters", evidence=chtitle)
            )
    return songs
