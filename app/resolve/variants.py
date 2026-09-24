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


def looks_like_remix(title: str | None) -> bool:
    return bool(title and _REMIX_RE.search(title))


def original_query(title: str) -> str:
    """Strip remix/cover tags to get the base song title to search for."""
    base = _PAREN_REMIX.sub("", title or "")
    base = _TRAILING_REMIX.sub("", base)
    base = _REMIX_RE.sub("", base)
    base = re.sub(r"[\(\[]\s*[\)\]]", "", base)       # empty leftover brackets
    base = re.sub(r"\s{2,}", " ", base).strip(" -–—|:·")
    return base


def expand_originals(s: Session, limit: int = 50) -> int:
    """Create an 'original' sibling for detected songs that look like remixes and
    don't have one yet. Returns how many were created."""
    # Detected songs that don't already have an 'original' sibling.
    sib = aliased(Song)
    detected = s.scalars(
        select(Song).where(
            Song.role == "detected",
            Song.status == "resolved",
            ~select(sib.id).where(sib.variant_of == Song.id).exists(),
        ).limit(limit * 4)
    ).all()

    created = 0
    for song in detected:
        if created >= limit:
            break
        if not looks_like_remix(song.title):
            continue
        # already has an original sibling?
        has_sibling = s.scalar(select(Song.id).where(Song.variant_of == song.id))
        if has_sibling:
            continue
        base = original_query(song.title)
        if not base or base.lower() == (song.title or "").lower():
            continue
        original = Song(
            title=base,
            artist=None,  # let search find the canonical/original recording
            context=song.context,
            status="resolved",
            confidence=max(song.confidence - 0.1, 0.3),
            resolution_method="variant_original",
            role="original",
            variant_of=song.id,
            mention_count=song.mention_count,
        )
        s.add(original)
        s.flush()
        # Link the original to the same link(s) as the detected song.
        for ls in s.scalars(select(LinkSong).where(LinkSong.song_id == song.id)).all():
            s.add(LinkSong(link_id=ls.link_id, song_id=original.id))
        created += 1
    return created
