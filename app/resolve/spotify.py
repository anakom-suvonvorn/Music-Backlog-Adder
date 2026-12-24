"""Spotify resolver (tier 0, pure code).

oEmbed gives a clean title for tracks/albums. For an album we keep the album
name + artist as one candidate (the review step lets the user pick what to add);
the title field from oEmbed is usually "Track" or the album name.
"""
from __future__ import annotations

from app.db.models import TIER_PURE
from app.resolve.base import NEEDS_MANUAL, RESOLVED, SongCandidate, ResolveOutcome, lookup_failed
from app.resolve.fetch import oembed_spotify


def resolve(canonical_url: str, max_tier: int) -> ResolveOutcome:
    info, reason = oembed_spotify(canonical_url)
    if info is None:
        return lookup_failed(reason, TIER_PURE)

    title = (info.get("title") or "").strip()
    # oEmbed title is often "Track Name" or "Album Name"; provider gives no
    # separate artist field. We pass the title as a search query into YT Music
    # match downstream, which handles artist resolution.
    is_album = "/album/" in canonical_url
    meta = {"title": title, "source": "spotify_oembed", "spotify_kind": "album" if is_album else "track"}
    if not title:
        return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE, metadata=meta)
    cand = SongCandidate(title=title, confidence=0.7, method="spotify", evidence=title)
    return ResolveOutcome(status=RESOLVED, tier_used=TIER_PURE, songs=[cand], metadata=meta,
                          steps=[{"step": "title", "result": "song", "title": title}])
