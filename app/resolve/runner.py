"""Resolution runner.

For each pending link: classify -> dispatch to the right resolver -> persist
songs + link_songs, update effort/exhaustion state. Drives escalating retry:
re-running a needs_manual link attempts tiers above what was already tried, and
only marks `manual_only` once the top tier (TIER_API) itself has failed.
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    TIER_MAX,
    TIER_PURE,
    Link,
    LinkSong,
    Song,
)
from app.db.session import get_setting
from app.resolve import classify, instagram, spotify, text, youtube
from app.resolve.base import FAILED, NEEDS_MANUAL, NOT_MUSIC, RESOLVED, ResolveOutcome


def _dispatch(s: Session, link: Link, max_tier: int) -> ResolveOutcome:
    kind = link.kind
    if kind in ("yt_video", "yt_shorts"):
        return youtube.resolve(link.canonical_url, max_tier)
    if kind == "yt_music":
        # Could be a single track or a whole playlist (dedup_key ytplaylist:*).
        if (link.dedup_key or "").startswith("ytplaylist:"):
            return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE,
                                  detail="youtube music playlist — expand later")
        return youtube.resolve(link.canonical_url, max_tier)
    if kind == "spotify":
        return spotify.resolve(link.canonical_url, max_tier)
    if kind in ("ig_reel", "ig_post"):
        strat = get_setting(s, "ig_strategy", "fingerprint_caption") or "fingerprint_caption"
        return instagram.resolve(link.canonical_url, max_tier, strat)
    if kind == "text":
        return text.resolve(link.text_key, max_tier)
    return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE, detail=f"no resolver for {kind}")


def resolve_link(s: Session, link: Link) -> str:
    """Resolve one link; persist results; return the resulting fetch_status."""
    # Idempotency guard: if this link already produced songs (a concurrent or earlier
    # pass got here first), do NOT resolve again — re-resolving is what creates the
    # duplicate detections. Queried fresh so it sees another pass's committed rows.
    if s.scalar(select(LinkSong.id).where(LinkSong.link_id == link.id).limit(1)):
        if link.fetch_status == "pending":
            link.fetch_status = "fetched"
        return "fetched"

    link.classification = classify.classify(link.kind, link.text_key or link.canonical_url)
    if link.classification == "tip":
        link.fetch_status = "not_music"
        return "not_music"

    # Escalating retry: attempt tiers above what's already been tried.
    max_tier = TIER_MAX
    outcome = _dispatch(s, link, max_tier)

    link.max_effort_tried = max(link.max_effort_tried, outcome.tier_used)
    if outcome.metadata:
        link.metadata_json = json.dumps(outcome.metadata, ensure_ascii=False)

    if outcome.status == RESOLVED and outcome.songs:
        link.fetch_status = "fetched"
        for cand in outcome.songs:
            song = Song(
                title=cand.title,
                artist=cand.artist,
                album=cand.album,
                context=cand.context,
                confidence=cand.confidence,
                resolution_method=cand.method,
                status="resolved",
                max_effort_tried=outcome.tier_used,
                mention_count=link.times_mentioned,
            )
            s.add(song)
            s.flush()
            s.add(LinkSong(link_id=link.id, song_id=song.id))
        return "fetched"

    if outcome.status == NOT_MUSIC:
        link.fetch_status = "not_music"
        return "not_music"

    if outcome.status == FAILED:
        link.fetch_status = "failed"  # transient; retried later at same tier
        return "failed"

    # Multi-song video (compilation/mix/recommendations/etc.) with no chapters
    # → LLM multi-song extraction (if enabled).
    meta = outcome.metadata or {}
    if meta.get("is_multi_song"):
        from app.db.models import TIER_API
        from app.llm.resolver import llm_resolve
        res = llm_resolve(s, "multi_song",
                          {"title": meta.get("title", ""), "description": meta.get("description", "")},
                          difficulty=0.7)
        created = 0
        for sd in (res or {}).get("songs", []):
            title = (sd.get("title") or "").strip()
            if not title:
                continue
            song = Song(title=title, artist=(sd.get("artist") or None), confidence=0.5,
                        resolution_method="llm_multisong", status="resolved",
                        max_effort_tried=TIER_API, mention_count=link.times_mentioned)
            s.add(song)
            s.flush()
            s.add(LinkSong(link_id=link.id, song_id=song.id))
            created += 1
        if created:
            link.fetch_status = "fetched"
            link.max_effort_tried = max(link.max_effort_tried, TIER_API)
            return "fetched"

    # NEEDS_MANUAL: retryable unless the top tier itself was attempted.
    link.fetch_status = "needs_manual"
    if link.max_effort_tried >= TIER_MAX:
        link.resolution_exhausted = True
    return "needs_manual"


def resolve_pending(s: Session, limit: int = 200, *, include_retryable: bool = False) -> dict[str, int]:
    """Resolve up to `limit` links. By default only fresh (pending) links;
    set include_retryable to also re-attempt non-exhausted needs_manual links
    (the 'run bin at higher effort' action)."""
    q = select(Link).where(Link.fetch_status == "pending")
    if include_retryable:
        q = select(Link).where(
            Link.fetch_status.in_(["pending", "needs_manual", "failed"]),
            Link.resolution_exhausted.is_(False),
        )
    links = s.scalars(q.limit(limit)).all()
    if links:
        from app.logsetup import log
        log().info("resolve_pending: %d link(s) to resolve", len(links))

    counts: dict[str, int] = {}
    for link in links:
        # Log the CURRENT link before resolving. If the process hard-crashes mid-resolve
        # (e.g. a native ffmpeg/Shazam fault on a bad Instagram reel), this line names the
        # exact culprit — the last thing in app.log. See BUG_HISTORY B19.
        from app.logsetup import log
        log().info("resolving link %d [%s] %s", link.id, link.kind,
                   (link.dedup_key or link.canonical_url or "")[:90])
        status = resolve_link(s, link)
        counts[status] = counts.get(status, 0) + 1
        # Commit per link so a slow (e.g. Instagram) resolve doesn't hold the
        # write lock for the whole batch and 500 the web requests.
        s.commit()
    return counts
