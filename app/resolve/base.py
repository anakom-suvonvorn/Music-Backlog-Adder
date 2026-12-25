"""Shared types for resolvers.

A resolver takes a Link (+ any cached metadata) and an effort ceiling, and
returns an outcome containing zero or more song candidates plus the effort tier
it actually used. The runner persists the result and drives escalating retry.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Outcome statuses
RESOLVED = "resolved"
NEEDS_MANUAL = "needs_manual"   # below-top tier failed; still retryable at higher effort
NOT_MUSIC = "not_music"
FAILED = "failed"               # this item broke — tried again by itself, a few times
WAITING = "waiting"             # nothing wrong with the item (no internet, Shazam quiet): stays pending


@dataclass
class SongCandidate:
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    context: str | None = None
    confidence: float = 0.0
    method: str | None = None
    # The substring of the source (title/caption/text) that produced this
    # detection, so the UI can highlight it.
    evidence: str | None = None
    # The YouTube Music pick (match.pick), when finding the song already had to look it up (listen.py).
    pick: dict | None = None


@dataclass
class ResolveOutcome:
    status: str
    tier_used: int
    songs: list[SongCandidate] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)  # cached onto the link (title, channel, chapters…)
    detail: str | None = None
    reason: str | None = None  # reasons.* code: why it stopped without a song
    wait_s: float | None = None  # WAITING: try again after this long
    # What was done, in order: {step, result, reason?, ...}. The runner writes it to `item_steps`.
    steps: list[dict] = field(default_factory=list)


def lookup_failed(reason: str | None, tier: int) -> ResolveOutcome:
    """A page lookup (YouTube, Spotify) that gave nothing: no internet waits, a busy site is tried
    again by itself, and anything else goes to Manual."""
    from app.resolve import reasons
    status = {reasons.NO_INTERNET: WAITING, reasons.BUSY: FAILED}.get(reason, NEEDS_MANUAL)
    return ResolveOutcome(status=status, tier_used=tier, reason=reason, detail="oembed failed",
                          steps=[{"step": "title", "result": "failed", "reason": reason}])
