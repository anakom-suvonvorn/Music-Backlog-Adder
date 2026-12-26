"""Every filter for items, defined once (D59). The Dashboard's Explore and Review's "Choose what to
review" both draw this list, so a new filter shows up in both.

A tick filter is one query: which item has which value. The condition, the choices and the counts all
come from that query, so they can't disagree. To add one: write its query, add a `Filter` to FILTERS.
Several ticks in one filter mean "any of these"; different filters all have to fit.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import parse_qsl, urlencode

from sqlalchemy import String, and_, case, cast, exists, func, literal, not_, or_, select, union_all
from sqlalchemy.orm import Session

from app import item_dates
from app.db.models import (
    Bin,
    DetectorScore,
    ItemStep,
    ItemTag,
    Link,
    LinkItemTag,
    LinkSong,
    MultiSongRun,
    RawMention,
    Song,
    SongPlaylist,
    SourceFile,
)
from app import sure
from app.picker import _DECIDED, _pending_song_exists_for_link
from app.resolve import reasons

# --- Where an item is at (one choice). Explore opens on `todo`, so it isn't mostly dealt-with items.
DEFAULT_STATE = "todo"
STATES = {"todo": "Still to do", "reviewable": "In review", "manual": "Needs manual", "added": "Added",
          "done": "Decided", "rejected": "Has a rejected song", "all": "Everything"}
BINS = {"manual": "Manual bin", "do_later": "Do later", "rabbit_hole": "Rabbit hole"}
FAMILIES = {"youtube": ("yt_video", "yt_shorts", "yt_music"), "instagram": ("ig_reel", "ig_post")}
_MANUAL = ("needs_manual", "failed")


def reviewable(decided: tuple[str, ...] = _DECIDED):
    """The picker's own pool query (minus snooze), so it can't disagree with what Review serves."""
    return and_(Link.fetch_status == "fetched", exists(_pending_song_exists_for_link(decided)))


def state_condition(state: str, decided: tuple[str, ...] = _DECIDED):
    if state == "reviewable":
        return reviewable(decided)
    if state == "manual":
        return Link.fetch_status.in_(_MANUAL)
    if state == "todo":
        return or_(reviewable(decided), Link.fetch_status.in_(_MANUAL))
    if state == "added":
        return Link.id.in_(select(LinkSong.link_id).join(SongPlaylist, SongPlaylist.song_id == LinkSong.song_id)
                           .where(SongPlaylist.status.in_(("added", "auto_added"))))
    if state == "done":
        return and_(Link.fetch_status == "fetched", not_(reviewable(decided)))
    if state == "rejected":
        return Link.id.in_(select(LinkSong.link_id).join(Song, Song.id == LinkSong.song_id).where(Song.status == "rejected"))
    return None  # "all"


# --- Tick filters: queries giving (link_id, value) -----------------------------------------------

def _q(link_id, value):
    return select(link_id.label("link_id"), cast(value, String).label("value"))


def _songs(value):
    return _q(LinkSong.link_id, value).join(Song, Song.id == LinkSong.song_id)


def _kind():
    family = case(*[(Link.kind.in_(kinds), literal(name)) for name, kinds in FAMILIES.items()])
    return union_all(_q(Link.id, Link.kind), _q(Link.id, family))


def _bin():
    return union_all(_q(Bin.link_id, Bin.kind).where(Bin.status == "open", Bin.link_id.is_not(None)),
                     _q(Link.id, literal("manual")).where(Link.fetch_status.in_(_MANUAL)))


def _heard():
    """How sure a song is (sure.WORD), plus what has no such word: your own pick, a song that isn't on
    YouTube Music, and the multi-song finder's. Songs the owner rejected don't count."""
    word = case((Song.match_word == "picked", literal("picked")), (Song.status == "unmatched", literal("unmatched")),
                (Song.resolution_method == "multisong", literal("finder")), else_=sure.WORD)
    return _songs(word).where(Song.status != "rejected", word.is_not(None))


def _several():
    ran = exists().where(MultiSongRun.link_id == Link.id, MultiSongRun.status == "done")
    also = exists().where(ItemStep.link_id == Link.id, ItemStep.step == "several")
    marked = or_(also, exists().where(DetectorScore.link_id == Link.id, DetectorScore.is_multi.is_(True)))
    return union_all(_q(Link.id, literal("todo")).where(marked, not_(ran)), _q(Link.id, literal("also")).where(also),
                     _q(Link.id, literal("ran")).where(ran),
                     _q(LinkSong.link_id, literal("songs")).group_by(LinkSong.link_id).having(func.count() > 1))


def _label():
    kind = func.json_type(Link.metadata_json, "$.label")
    return _q(Link.id, case((func.json_array_length(Link.metadata_json, "$.mix") > 0, literal("mix")), (kind == "object", literal("yes")), (kind == "null", literal("no")), else_=literal("unread"))
              ).where(Link.kind.in_(("ig_reel", "ig_post", "yt_shorts")))


# What Explore's list says under "Found by". As a filter it's part of "How sure" (D64).
MATCH = {"proven": "Same sound, proven", "name_fits": "Name fits", "check": "Check this one", "picked": "You picked it",
         "unchecked": "Not compared yet", "unmatched": "Not on YouTube Music"}


def _method_options(s: Session) -> list[tuple[str, str]]:
    from app.web.nav import method_label
    rows = s.execute(select(Song.resolution_method, func.count()).group_by(Song.resolution_method).order_by(func.count().desc()))
    return [(m, method_label(m)[0].upper() + method_label(m)[1:]) for m, _ in rows if m]


def _kind_options(s: Session) -> list[tuple[str, str]]:
    from app.web.nav import KIND_LABELS
    return [("instagram", "All Instagram"), ("ig_reel", KIND_LABELS["ig_reel"]), ("ig_post", KIND_LABELS["ig_post"]),
            ("youtube", "All YouTube"), ("yt_video", KIND_LABELS["yt_video"]), ("yt_shorts", KIND_LABELS["yt_shorts"]),
            ("yt_music", KIND_LABELS["yt_music"]), ("spotify", KIND_LABELS["spotify"]), ("text", KIND_LABELS["text"]),
            ("other", KIND_LABELS["other"])]


@dataclass(frozen=True)
class Filter:
    key: str
    label: str
    pairs: Callable
    options: dict | Callable     # {value: label}, or a function of the session
    hint: str = ""

    def choices(self, s: Session) -> list[tuple[str, str]]:
        return self.options(s) if callable(self.options) else list(self.options.items())


FILTERS = (
    Filter("bin", "Bin", _bin, BINS),
    Filter("kind", "Kind", _kind, _kind_options),
    Filter("source_id", "Source", lambda: _q(RawMention.link_id, RawMention.source_file_id),
           lambda s: [(str(i), n) for i, n in s.execute(select(SourceFile.id, SourceFile.name).order_by(SourceFile.id))]),
    Filter("tag", "Item tags", lambda: _q(LinkItemTag.link_id, LinkItemTag.tag_id),
           lambda s: [(str(i), n) for i, n in s.execute(select(ItemTag.id, ItemTag.name).order_by(ItemTag.name))]),
    Filter("resolution_method", "Found by", lambda: _songs(Song.resolution_method), _method_options),
    Filter("heard", "How sure", _heard, {**{w: text for w, (text, _) in sure.WORDS.items()}, "picked": "You picked it",
                                         "finder": "From the multi-song finder", "unmatched": "Not on YouTube Music",
                                         sure.OLD: "Old finder, no number"},
           "The word Review shows next to a song: is it the song in your item, and the right video?"),
    Filter("several", "Several songs", _several,
           {"todo": "Marked, finder hasn't run", "also": "A second song was heard", "ran": "Finder has run", "songs": "Has 2 or more songs"}),
    Filter("label", "Song label", _label, {"yes": "Has one", "mix": "Has several (a mix)", "no": "Has none", "unread": "Not read yet"},
           "The song Instagram and YouTube show on reels, posts and Shorts."),
    Filter("status", "Finder", lambda: _q(Link.id, Link.fetch_status),
           {"fetched": "Found a song", "needs_manual": "Found nothing", "failed": "Couldn't open it", "pending": "Waiting its turn",
            "ignored": "Ignored", "not_music": "Not music"}),
    Filter("stop", "Why it stopped", lambda: _q(Link.id, Link.stop_reason), reasons.TEXT,
           "Known for items tried since 24 December 2026."),
)
BY_KEY = {f.key: f for f in FILTERS}
SINGLE = ("q", "state", "min_sends", "max_sends", "date_from", "date_to")


# --- From and to a query string ------------------------------------------------------------------

def _day(v: str) -> str | None:
    try:
        return date.fromisoformat(v).isoformat() if len(v) == 10 else None
    except ValueError:
        return None


def parse(pairs) -> dict:
    """Filters from query pairs (a query string, a list of pairs or Starlette's QueryParams): a list per
    tick filter, plain values for the rest. Unknown keys and bad values are dropped."""
    if isinstance(pairs, str):
        pairs = parse_qsl(pairs.lstrip("?"))
    elif hasattr(pairs, "multi_items"):
        pairs = pairs.multi_items()
    f = {**{x.key: [] for x in FILTERS}, **dict.fromkeys(SINGLE)}
    for k, v in pairs:
        v = str(v).strip()
        if k == "match":  # its own filter until 2026-12-26: saved pools and old links still have it
            k, v = "heard", {"name_fits": "fits", "unchecked": sure.OLD}.get(v, v)
        if not v:
            continue
        if k in f and k in BY_KEY:
            if v not in f[k] and re.fullmatch(r"[\w-]{1,40}", v) and (k != "bin" or v in BINS):
                f[k].append(v)
        elif k in ("min_sends", "max_sends") and v.isdigit():
            f[k] = int(v)
        elif k in ("date_from", "date_to") and _day(v):
            f[k] = v
        elif k == "q" or (k == "state" and v in STATES):
            f[k] = v
    return f


def query(f: dict, extra: tuple[str, ...] = ()) -> str:
    """The filters as a tidy query string ("" = none set)."""
    out = [(x.key, v) for x in FILTERS for v in f.get(x.key) or []]
    return urlencode(out + [(k, str(f[k])) for k in SINGLE + extra if f.get(k) not in (None, "")])


def is_set(f: dict, skip: tuple[str, ...] = ()) -> bool:
    return any(f.get(k) not in (None, "", []) for k in (*BY_KEY, *SINGLE) if k not in skip)


# --- As conditions, and the counts ---------------------------------------------------------------

_ITEM_NO = re.compile(r"#(\d+)")


def item_numbers(q: str | None) -> list[int]:
    """The item numbers in a search made only of them ("#580", "#580 #612"; the number every item
    shows, _ui/item.html item_no), else []. Plain words and numbers stay a text search."""
    q = (q or "").strip()
    if not q or _ITEM_NO.sub("", q).replace(",", "").strip():
        return []
    return [int(n) for n in _ITEM_NO.findall(q)]


def conditions(f: dict, decided: tuple[str, ...] = _DECIDED, skip: tuple[str, ...] = ()) -> list:
    """The filters as SQL conditions on Link. `skip`: filters to leave out. Without a "state" every
    item counts. Search looks at every text an item has: note, link, saved title/caption/uploader,
    your own note and its songs."""
    ids = item_numbers(f.get("q"))
    if ids:  # "#580": exactly those items, whatever the other filters say
        return [Link.id.in_(ids)]
    conds: list = []
    if (state := state_condition(f.get("state") or "all", decided)) is not None:
        conds.append(state)
    for x in FILTERS:
        if f.get(x.key) and x.key not in skip:
            have = x.pairs().subquery()
            conds.append(Link.id.in_(select(have.c.link_id).where(have.c.value.in_(f[x.key]))))
    if f.get("min_sends") is not None:
        conds.append(Link.times_mentioned >= f["min_sends"])
    if f.get("max_sends") is not None:
        conds.append(Link.times_mentioned <= f["max_sends"])
    if f.get("date_from") or f.get("date_to"):
        # Whole days, both ends included, on the day it was first sent (local time, sortable text).
        fs = item_dates.first_seen_query().subquery()
        dated = select(fs.c.link_id)
        if f.get("date_from"):
            dated = dated.where(fs.c.first_seen >= f["date_from"])
        if f.get("date_to"):
            dated = dated.where(fs.c.first_seen < (date.fromisoformat(f["date_to"]) + timedelta(days=1)).isoformat())
        conds.append(Link.id.in_(dated))
    if q := (f.get("q") or "").strip():
        like = f"%{q}%"
        song = select(LinkSong.link_id).join(Song, Song.id == LinkSong.song_id).where(
            or_(Song.title.ilike(like), Song.yt_title.ilike(like), Song.yt_artist.ilike(like), Song.artist.ilike(like), Song.album.ilike(like), Song.context.ilike(like)))
        conds.append(or_(Link.text_key.ilike(like), Link.canonical_url.ilike(like), Link.metadata_json.ilike(like),
                         Link.user_note.ilike(like), Link.id.in_(song)))
    return conds


def counts(s: Session, f: dict, decided: tuple[str, ...] = _DECIDED, base=None, skip: tuple[str, ...] = ()) -> dict:
    """{filter: {value: how many items}}: what ticking it would leave, given all the other filters.
    `base`: a condition every item has to meet anyway (what Review can serve)."""
    def matching(leave_out: tuple[str, ...]) -> set[int]:
        return set(s.scalars(select(Link.id).where(*conditions(f, decided, leave_out), *([base] if base is not None else []))))
    everything = matching(skip)
    out: dict = {}
    for x in FILTERS:
        if x.key in skip:
            continue
        ids = matching((*skip, x.key)) if f.get(x.key) else everything
        found: dict[str, set[int]] = {}
        for link_id, value in s.execute(x.pairs()):
            if value is not None and link_id in ids:
                found.setdefault(value, set()).add(link_id)
        out[x.key] = {v: len(n) for v, n in found.items()}
    return out


def view(s: Session, f: dict, n: dict | None = None, skip: tuple[str, ...] = ()) -> list[dict]:
    """The tick filters as the pages draw them (_ui/filters.html `ticks`)."""
    return [{"key": x.key, "label": x.label, "hint": x.hint, "on": f.get(x.key) or [], "options": x.choices(s),
             "n": None if n is None else n.get(x.key, {})} for x in FILTERS if x.key not in skip]


def in_words(s: Session, f: dict, skip: tuple[str, ...] = ()) -> list[str]:
    """Short descriptions of what's ticked, one per filter: "Instagram reel, Text note"."""
    out = []
    for x in FILTERS:
        if f.get(x.key) and x.key not in skip:
            names = dict(x.choices(s))
            text = ", ".join(names.get(v, v.replace("_", " ")) for v in f[x.key])
            out.append(text if x.key in ("bin", "kind", "source_id", "tag") else f"{x.label}: {text}")
    return out
