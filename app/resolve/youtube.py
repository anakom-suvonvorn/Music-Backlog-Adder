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

from app.db.models import TIER_LOCAL, TIER_PURE
from app.resolve import labels, listen, parse, progress, reasons, sound
from app.resolve.base import NEEDS_MANUAL, RESOLVED, WAITING, SongCandidate, ResolveOutcome, lookup_failed
from app.resolve.fetch import oembed_youtube, youtube_sound, ytdlp_info


def resolve(canonical_url: str, max_tier: int, kind: str = "yt_video", link_id: int | None = None, read_label: bool = True,
            opt: dict | None = None, before: list[float] = (), max_s: float = 1800) -> ResolveOutcome:
    """With a `link_id` the video's sound is kept and listened to; without one (a YouTube Music link)
    only its title is read."""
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
    if (channel or "").endswith(" - Topic") or kind == "yt_music":  # the song itself: nothing to search
        cand = SongCandidate(title=title, artist=(channel or "").removesuffix(" - Topic") or None, confidence=0.95, method="oembed", evidence=title)
        if vid := labels.short_id(canonical_url):
            cand.pick = {"result": {"videoId": vid, "title": title, "artist": cand.artist}, "word": "proven",
                         "sound": "same_video", "found": {"title": title, "artist": cand.artist}, "others": []}
        return ResolveOutcome(status=RESOLVED, tier_used=TIER_PURE, songs=[cand], metadata=meta,
                              steps=[{"step": "title", "result": "song", "title": title, "why": "the video is the song"}])

    is_short = "/shorts/" in canonical_url or kind == "yt_shorts"
    label = _short_label(canonical_url, meta, steps) if is_short and read_label else None
    artist, song, conf = parse.parse_artist_title(title, channel)
    by_title = SongCandidate(title=song, artist=artist, confidence=conf, method="oembed", evidence=title) if song else None

    no = (opt or {}).get("blocked")
    if label and no and no(label.title, label.artist):
        label = None
    if by_title and no and no(by_title.title, by_title.artist):
        by_title = None
    path = None
    if link_id is not None:
        path, why = _sound(canonical_url, link_id, max_s, steps)
        if why == reasons.NO_INTERNET:
            return ResolveOutcome(status=WAITING, tier_used=TIER_PURE, metadata=meta, steps=steps, reason=why)
    if path:
        # A full video's title is usually its song (49 of 62), a Short's is usually a joke (8 of 32).
        guesses = [g for g in (label if is_short else by_title,) if g]
        try:
            found, also = listen.find(path, opt, steps, guesses, before)
        except listen.ShazamSilent as e:
            return ResolveOutcome(status=WAITING, tier_used=TIER_PURE, metadata=meta, steps=steps, reason=e.args[0], detail=e.args[1])
        if found:
            if also:
                meta["also_heard"] = also
            return ResolveOutcome(status=RESOLVED, tier_used=TIER_LOCAL, songs=[found], metadata=meta, steps=steps)
        if is_short and not label and by_title:
            listen.look_up(by_title, path, opt, steps)
            if not listen.proven(by_title) and opt["on"]:
                return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_LOCAL, metadata=meta, reason=reasons.NO_ANSWER,
                                      steps=steps + [{"step": "title", "result": "none", "title": song, "why": "doesn't line up"}])
    best = label or by_title
    if not best:
        return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE, metadata=meta, steps=steps, reason=reasons.NO_ANSWER)
    if best is by_title:
        steps.append({"step": "title", "result": "song", "title": song, "artist": artist})
    return ResolveOutcome(status=RESOLVED, tier_used=TIER_PURE, songs=[best], metadata=meta, steps=steps)


def _short_label(url: str, meta: dict, steps: list[dict]) -> SongCandidate | None:
    """The song YouTube shows on a Short: right 27 of 28 times. Couldn't be read: go on without."""
    progress.doing("reading the song label")
    got = labels.youtube_short(url)
    label = got.get("label")
    steps.append({"step": "label", "result": "failed" if got.get("reason") else "song" if label else "none",
                  "reason": got.get("reason"), "error": got.get("error"), **(label or {})})
    if not got.get("reason"):
        meta["label"] = label
    return SongCandidate(title=label["title"], artist=label["artist"], confidence=0.8, method="label") if label else None


def _sound(url: str, link_id: int, max_s: float, steps: list[dict]) -> tuple[str | None, str | None]:
    """The video's sound, kept for later tries: (path, None) or (None, reason)."""
    kept, vid = sound.path_for(link_id), labels.short_id(url)
    if kept.exists():
        return str(kept), None
    progress.doing("getting the sound")
    path, why = youtube_sound(vid, mp3=True, max_s=max_s) if vid else (None, reasons.OTHER)
    steps.append({"step": "sound", "result": "ok" if path else "failed", "reason": why})
    return (sound.keep(path, link_id), None) if path else (None, why)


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
