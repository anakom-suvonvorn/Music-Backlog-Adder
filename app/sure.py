"""How sure a found song is: one WORD per song, and a % per word that comes from the owner's decisions.

Before this every Shazam song said "85% sure", whatever had happened. Now
    % = (right + start x 10) / (decided + 10)
over all decided songs with the same word: a starting guess that weighs as much as ten decisions. The
song stores only facts (how it was heard, how YouTube Music's result compared), so old songs move
along when the number changes."""
from __future__ import annotations

from sqlalchemy import case, func, literal, select
from sqlalchemy.orm import Session

from app.db.models import RejectionTag, Song, SongPlaylist, SongRejectionTag
from app.resolve import why

# word: (what a person reads, starting guess). Only "proven" is backed by tests (91 of 91).
WORDS = {
    "proven": ("Proven by sound", 0.95),
    "fits": ("Name fits", 0.90),
    "label": ("Song label only", 0.80),
    "twice": ("Heard twice", 0.75),
    "once": ("Heard once", 0.50),
    "check": ("Check this one", 0.25),
}
OLD = "old"   # found before any of this was written down
_WEIGHT = 10

# The one definition of a song's word. None for songs the owner chose, and for the multi-song finder,
# which has a number of its own.
WORD = case(
    (Song.resolution_method.in_(("manual", "multisong")), None),
    (Song.match_word == "picked", None),
    (Song.match_word.in_(("proven", "check")), Song.match_word),
    (Song.heard.is_not(None), Song.heard),
    (Song.resolution_method.in_(("label", "mix")) & Song.match_word.is_not(None), literal("label")),
    (Song.match_word == "name_fits", literal("fits")),
    else_=literal(OLD),
)


def percents(s: Session) -> dict[str, dict]:
    """{word: {pct, right, wrong}} from every decision so far."""
    n = {w: [0, 0] for w in WORDS}
    tags: dict[int, set] = {}
    for song_id, means in s.execute(select(SongRejectionTag.song_id, RejectionTag.means)
                                    .join(RejectionTag, RejectionTag.id == SongRejectionTag.tag_id)
                                    .where(RejectionTag.means.is_not(None))):
        tags.setdefault(song_id, set()).add(means)
    added = set(s.scalars(select(SongPlaylist.song_id).where(SongPlaylist.status.in_(("added", "auto_added", "confirmed")))))
    for song_id, word in s.execute(select(Song.id, WORD).where(Song.id.in_(added | set(tags)), WORD.in_(list(WORDS)))):
        right = why.was_right(tags.get(song_id, set()))
        if right is None and song_id in added:
            right = True
        if right is not None:
            n[word][0 if right else 1] += 1
    return {w: {"pct": (r + start * _WEIGHT) / (r + x + _WEIGHT), "right": r, "wrong": x}
            for w, (r, x) in n.items() for start in (WORDS[w][1],)}


def view(s: Session, song_ids: list[int]) -> dict[int, dict]:
    """{song id: {word, text, pct, hint}} for Review; pct is None when there's no honest number."""
    pct = percents(s) if song_ids else {}
    out = {}
    for song_id, word in s.execute(select(Song.id, WORD).where(Song.id.in_(song_ids))):
        if word in WORDS:
            p = pct[word]
            n = p["right"] + p["wrong"]
            out[song_id] = {"word": word, "text": WORDS[word][0], "pct": p["pct"], "hint": (
                f"{p['right']} of the {n} songs like this that you decided on were right." if n else
                "A starting guess: you haven't decided on a song like this yet.")}
        elif word == OLD:
            out[song_id] = {"word": OLD, "text": "Old finder", "pct": None,
                            "hint": "Found before the app wrote down how sure it was, so there's no number."}
    return out


def number(s: Session, song: Song) -> float:
    """The % of this moment, written into the history when a song is added."""
    s.flush()
    got = view(s, [song.id]).get(song.id)
    return got["pct"] if got and got["pct"] is not None else (song.confidence or 0.0)
