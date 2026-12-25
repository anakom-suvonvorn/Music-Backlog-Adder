"""Remix/cover handling.

When a video is a remix/cover/edit of a song, the user often actually wants the
*original* (or both). So for any detected song whose title looks like a remix, we
create an "original" sibling song on the same link(s). The review card then shows
both versions side by side and the user adds either / both / neither.

Pure-code heuristics (no LLM): keyword detection + stripping the remix tags to get
a base title to search for. The LLM path could refine this later.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.db.models import LinkSong, Song

_REMIX_WORDS = (
    r"remix|cover|bootleg|mashup|flip|vip|rework|reimagined|nightcore|lo-?fi|"
    r"8d|sped\s*up|slowed|acoustic|orchestral|piano\s*version|rendition|remake|"
    r"reprise|instrumental"
)
_REMIX_RE = re.compile(rf"\b(?:{_REMIX_WORDS})\b", re.IGNORECASE)
# Parenthetical / bracketed remix tags, e.g. "(Tiësto Remix)", "[Acoustic]".
_PAREN_REMIX = re.compile(
    rf"[\(\[][^\)\]]*\b(?:{_REMIX_WORDS}|version|edit)\b[^\)\]]*[\)\]]",
    re.IGNORECASE,
)
# Trailing "- Someone Remix/Cover".
_TRAILING_REMIX = re.compile(
    rf"\s*[-–—]\s*[^-–—]*\b(?:{_REMIX_WORDS}|version|edit)\b.*$", re.IGNORECASE
)


def original_query(title: str) -> str:
    """Strip remix/cover tags to get the base song title to search for."""
    base = _PAREN_REMIX.sub("", title or "")
    base = _TRAILING_REMIX.sub("", base)
    base = _REMIX_RE.sub("", base)
    base = re.sub(r"[\(\[]\s*[\)\]]", "", base)       # empty leftover brackets
    base = re.sub(r"\s{2,}", " ", base).strip(" -–—|:·")
    return base
