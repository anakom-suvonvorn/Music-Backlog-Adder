"""What a reject reason means. Tags are the owner's own words and can be renamed on the Tags page, so
each carries a fixed meaning (`rejection_tags.means`): it decides what happens next (`again.py`) and
whether the song counts as right or wrong for the % (`sure.py`). Several tags are all true at once."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import RejectionTag, SongRejectionTag

# meaning: (what the Tags page calls it, was the found song right? None = says nothing about it)
MEANS = {
    "wrong": ("Wrong song: keep looking", False),
    "same_artist": ("Wrong song, right artist: look at that artist first", False),
    "same_name": ("Wrong song, right name: look at the same name first", False),
    "bad_match": ("Right name, wrong YouTube Music result: only search again", False),
    "several": ("There are more songs in it", True),
    "want_original": ("I wanted the original", False),
    "want_version": ("I wanted the remix or cover", False),
    "add_version": ("I wanted the remix or cover too", False),
    "add_original": ("I wanted the original too", True),
    "broken": ("Something broke: do it all again", None),
    "want_anyway": ("Wrong song, but add it anyway", False),
    "not_song": ("It's an artist, a film, a game…: nothing to look for", False),
}
WRONG_SONG = {"wrong", "same_artist", "same_name"}

# The tags people already had before tags carried a meaning (and what a new install starts with).
KNOWN = {
    "wrong song": "wrong", "wrong song, same creator": "same_artist", "wrong song, same name": "same_name",
    "multiple not just one": "several", "missed some": "several", "remix not original": "want_original",
    "instrumental not original": "want_original", "original not remix": "want_version", "original not both": "add_version",
    "remix not both": "add_original", "is artist": "not_song", "is media/type": "not_song", "error": "broken",
    "is wrong, but wanna add": "want_anyway", "just yt music search wrong": "bad_match",
}


def codes(s: Session, song_id: int) -> set[str]:
    return set(s.scalars(select(RejectionTag.means).join(SongRejectionTag, SongRejectionTag.tag_id == RejectionTag.id)
                         .where(SongRejectionTag.song_id == song_id, RejectionTag.means.is_not(None))))


def was_right(means: set[str]) -> bool | None:
    """Was the rejected song the one that plays? One "wrong" outweighs everything else."""
    said = {MEANS[m][1] for m in means if m in MEANS} - {None}
    return None if not said else False not in said
