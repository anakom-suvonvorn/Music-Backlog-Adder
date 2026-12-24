"""Plain-text resolver (tier 0, pure code).

A text item is usually already a song name / "Title Artist" / lyric fragment.
We treat it directly as a YT Music search query. The actual search + match
happens in the ytmusic match stage; here we just package the candidate and a
rough confidence based on how "clean" the text looks.

Garbled lyric fragments that don't match anything will fail the match stage and
escalate to the LLM (clean-into-query) at a higher tier, then manual.
"""
from __future__ import annotations

import re

from app.db.models import TIER_PURE
from app.resolve.base import RESOLVED, SongCandidate, ResolveOutcome

# A line that's mostly a long sentence/lyric (many words, no obvious title shape)
# is lower-confidence than a short "Title Artist".
_WORD = re.compile(r"\S+")


def resolve(text_key: str, max_tier: int) -> ResolveOutcome:
    text = (text_key or "").strip()
    words = _WORD.findall(text)
    # Short, title-like -> higher confidence; long lyric-ish -> lower.
    if len(words) <= 6:
        conf = 0.6
    elif len(words) <= 12:
        conf = 0.4
    else:
        conf = 0.25
    cand = SongCandidate(title=text, confidence=conf, method="text", evidence=text)
    return ResolveOutcome(status=RESOLVED, tier_used=TIER_PURE, songs=[cand],
                          metadata={"query": text}, steps=[{"step": "text", "result": "song", "title": text}])
