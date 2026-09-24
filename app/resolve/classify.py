"""Stage 3: is this item about a song, or just a tip/note? Pure code first.

URL items pointing at media are music. Text gets a light tip-detector; anything
ambiguous stays `unknown` and is treated as music (better to surface than to
hide). The LLM classifier (Phase 3) only gets the genuinely ambiguous ones.
"""
from __future__ import annotations

import re

_MEDIA_KINDS = {"yt_video", "yt_shorts", "yt_music", "spotify", "ig_reel", "ig_post"}

_TIP_HINTS = re.compile(
    r"\b(tip|tips|how\s+to|tutorial|reminder|note\s+to\s+self|todo|to\s+do|"
    r"remember\s+to|app\s+for|website|use\s+this\s+to)\b",
    re.IGNORECASE,
)


def classify(kind: str, text: str | None) -> str:
    """Return 'music' | 'tip' | 'unknown'."""
    if kind in _MEDIA_KINDS:
        return "music"
    if kind == "text" and text:
        if _TIP_HINTS.search(text):
            return "tip"
        return "music"
    return "unknown"
