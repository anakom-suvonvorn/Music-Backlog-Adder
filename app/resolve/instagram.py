"""Instagram resolver — pluggable strategy (Phase 2).

Default `FingerprintCaptionStrategy`:
  1. yt-dlp (with cookies) downloads the reel's audio + metadata.
  2. Shazam the audio (primary signal — high confidence).
  3. else parse the caption for an explicit "Song - Artist" mention (low confidence).
  4. else -> needs_manual (caption kept for the review screen).

Uses tier 1 (fingerprint). Failures stay retryable at tier 2 (LLM on the caption,
Phase 3). A future `MaxScrapeStrategy` (logged-in scraping of comments/attribution)
can be selected via the `ig_strategy` setting.
"""
from __future__ import annotations

import re
from typing import Protocol

from app.db.models import TIER_LOCAL, TIER_PURE
from app.resolve import ig_fetch
from app.resolve.base import (
    FAILED,
    NEEDS_MANUAL,
    RESOLVED,
    ResolveOutcome,
    SongCandidate,
)

_HASHTAG_LINE = re.compile(r"^\s*(#\S+\s*)+$")
_SONG_HINT = re.compile(r"\s[-–—]\s|\bby\b", re.IGNORECASE)


def parse_caption_song(caption: str) -> str | None:
    """Very light heuristic: a short non-hashtag line shaped like 'Song - Artist'."""
    for line in (caption or "").splitlines():
        line = line.strip()
        if not line or _HASHTAG_LINE.match(line) or line.startswith("#"):
            continue
        if _SONG_HINT.search(line) and 3 <= len(line) <= 80 and "http" not in line:
            return re.sub(r"\s{2,}", " ", line)
    return None


class IgStrategy(Protocol):
    def resolve(self, canonical_url: str, max_tier: int) -> ResolveOutcome: ...


class FingerprintCaptionStrategy:
    def resolve(self, canonical_url: str, max_tier: int) -> ResolveOutcome:
        if not ig_fetch.cookies_available():
            return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE,
                                  detail="no instagram_cookies.txt")

        info, audio = ig_fetch.download_with_info(canonical_url)
        if info is None:
            # deleted/private reel or expired cookies — transient, retry later.
            ig_fetch.cleanup(audio)
            return ResolveOutcome(status=FAILED, tier_used=TIER_PURE,
                                  detail="instagram fetch failed (deleted/private/cookies)")

        caption = info.get("description") or ""
        meta = {
            "title": info.get("title"),
            "uploader": info.get("uploader"),
            "caption": caption,
            "source": "instagram",
        }

        shazam_res = ig_fetch.shazam(audio) if audio else None
        ig_fetch.cleanup(audio)

        if shazam_res and shazam_res.get("title"):
            cand = SongCandidate(
                title=shazam_res["title"], artist=shazam_res.get("artist"),
                confidence=0.85, method="shazam",
                evidence=(caption[:80] or info.get("uploader")),
            )
            return ResolveOutcome(status=RESOLVED, tier_used=TIER_LOCAL, songs=[cand],
                                  metadata=meta, detail="identified by audio fingerprint")

        cap_song = parse_caption_song(caption)
        if cap_song:
            cand = SongCandidate(title=cap_song, confidence=0.4, method="ig_caption",
                                 evidence=cap_song)
            return ResolveOutcome(status=RESOLVED, tier_used=TIER_LOCAL, songs=[cand],
                                  metadata=meta, detail="guessed from caption")

        # Nothing automatic — manual review with the reel + caption.
        return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_LOCAL, metadata=meta,
                              detail="no fingerprint/caption match")


class ManualStrategy:
    """Fallback when fingerprinting isn't desired/available."""

    def resolve(self, canonical_url: str, max_tier: int) -> ResolveOutcome:
        return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE,
                              detail="instagram: manual review")


def get_strategy(name: str) -> IgStrategy:
    if name == "fingerprint_caption":
        return FingerprintCaptionStrategy()
    # max_scrape lands in Phase 4; fall back to fingerprint for now.
    return FingerprintCaptionStrategy()


def resolve(canonical_url: str, max_tier: int, strategy_name: str = "fingerprint_caption") -> ResolveOutcome:
    return get_strategy(strategy_name).resolve(canonical_url, max_tier)
