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
import re

from app.resolve import labels, parse, sound
from app.resolve.base import NEEDS_MANUAL, RESOLVED, SongCandidate, ResolveOutcome, lookup_failed
from app.resolve.fetch import oembed_youtube, youtube_sound, ytdlp_info


def resolve(canonical_url: str, max_tier: int, short_id: int | None = None) -> ResolveOutcome:
    """`short_id`: the item's number if it's a Short whose song label may be read."""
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

    steps: list[dict] = []
    if short_id is not None and (found := _short_label(canonical_url, short_id, meta, steps)):
        return ResolveOutcome(status=RESOLVED, tier_used=TIER_PURE, songs=[found], metadata=meta, steps=steps)

    artist, song, conf = parse.parse_artist_title(title, channel)
    if not song:
        return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE, metadata=meta, steps=steps)
    cand = SongCandidate(title=song, artist=artist, confidence=conf, method="oembed", evidence=title)
    return ResolveOutcome(status=RESOLVED, tier_used=TIER_PURE, songs=[cand], metadata=meta,
                          steps=steps + [{"step": "title", "result": "song", "title": song, "artist": artist}])


def _short_label(url: str, link_id: int, meta: dict, steps: list[dict]) -> SongCandidate | None:
    """The song YouTube shows on a Short: right 27 of 28 times, a Short's title 8 of 32. Its sound is
    kept too, so the match can be proven. Couldn't be read: the title is used, as always."""
    m = re.search(r"(?:shorts/|v=|youtu\.be/)([\w-]{11})", url)
    if not m:
        return None
    got = labels.youtube_short(m[1])
    label = got.get("label")
    steps.append({"step": "label", "result": "failed" if got.get("reason") else "song" if label else "none",
                  "reason": got.get("reason"), "error": got.get("error"), **(label or {})})
    if not label:
        return None
    meta["label"] = label
    if not sound.path_for(link_id).exists():
        path, why = youtube_sound(m[1], mp3=True)
        if path:
            sound.keep(path, link_id)
        steps.append({"step": "sound", "result": "ok" if path else "failed", "reason": why})
    return SongCandidate(title=label["title"], artist=label["artist"], confidence=0.8, method="label")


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
