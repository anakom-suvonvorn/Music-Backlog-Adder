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
FAILED = "failed"               # transient (network) — retry same tier later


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


@dataclass
class ResolveOutcome:
    status: str
    tier_used: int
    songs: list[SongCandidate] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)  # cached onto the link (title, channel, chapters…)
    detail: str | None = None
