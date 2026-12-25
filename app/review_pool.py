"""Choose what to review (D45; Figma 34:170 frame F, survey "How an item is chosen").

Review used to pick from everything, or from one source. Now it picks from a *pool*: any mix of
bins (Manual / Do later / Rabbit hole) and every other filter (filters.py, the same list the
Dashboard's Explore uses), in random / oldest / newest order. The pool travels as a query
string (`/review?bin=do_later&order=oldest`), in the URL and in each Review form's hidden `pool`
field, so every action (add, skip, reject...) comes back to the same pool.

Random order is the real picker (`picker.pool_pick_info`, the same odds the Dashboard shows, age
lean included). Bins hold items that are usually snoozed (Do later snoozes), so a bin pool ignores
snooze but serves items whose snooze has run out first, then the one waiting least long: Skip then
moves through the bin instead of showing the same item again.
"""
from __future__ import annotations

import random
from datetime import datetime, timezone
from urllib.parse import parse_qsl

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app import filters, item_dates
from app.db.models import Bin, Link, LinkSong, Song
from app.db.session import get_setting, set_setting

ORDERS = {"random": "random", "oldest": "oldest first", "newest": "newest first"}


def from_filters(f: dict, order: str | None = None) -> dict:
    """A pool out of filters (filters.parse). "Still to do" is what Review serves anyway."""
    pool = {k: v for k, v in f.items() if k in filters.BY_KEY or k in filters.SINGLE}
    if pool.get("state") == filters.DEFAULT_STATE:
        pool["state"] = None
    if order in ORDERS:
        pool["order"] = order
    return pool


def parse(pairs) -> dict:
    """A pool from query pairs (a query string, a list of pairs or a Starlette QueryParams)."""
    if isinstance(pairs, str):
        pairs = parse_qsl(pairs.lstrip("?"))
    elif hasattr(pairs, "multi_items"):
        pairs = pairs.multi_items()
    pairs = list(pairs)
    return from_filters(filters.parse(pairs), dict(pairs).get("order"))


def query(pool: dict) -> str:
    """The pool as a tidy query string ("" = everything, random)."""
    return filters.query(pool, extra=("order",))


def is_everything(pool: dict) -> bool:
    return not filters.is_set(pool)


def describe(s: Session, pool: dict) -> str:
    """The short label next to Review's title, e.g. "Do later · Instagram reel · oldest first"."""
    bits = filters.in_words(s, pool)
    if any(pool.get(k) for k in filters.SINGLE):
        bits.append("filtered")
    return " · ".join((bits or ["Everything"]) + [ORDERS[pool.get("order", "random")]])


def servable(s: Session, pool: dict):
    """What Review could show for these bins, before any other filter. Without bins that's the
    picker's own pool; with bins it's what's in them."""
    bins = pool.get("bin") or []
    if not bins:
        asked = pool.get("match") or pool.get("heard") or pool.get("q")
        if not asked and get_setting(s, "unsure_songs", "mixed") == "hidden":
            return _reviewable(s) & exists().where(LinkSong.link_id == Link.id, Song.id == LinkSong.song_id, Song.status == "resolved",
                                                   func.coalesce(Song.match_word, "") != "check")
        return _reviewable(s)
    parts = []
    if shelf := [b for b in bins if b != "manual"]:
        in_bin = select(Bin.link_id).where(Bin.kind.in_(shelf), Bin.status == "open", Bin.link_id.is_not(None))
        parts.append(_reviewable(s) & Link.id.in_(in_bin))
    if "manual" in bins:
        parts.append(Link.fetch_status.in_(("needs_manual", "failed")))
    return or_(*parts)


def counts(s: Session, pool: dict) -> dict:
    """How many items each choice would leave (the numbers in "Choose what to review")."""
    return filters.counts(s, pool, base=servable(s, pool), skip=("bin",))


def _reviewable(s: Session):
    from app.picker import _DECIDED, _DECIDED_SKIP
    behavior = get_setting(s, "already_in_behavior", "confirm") or "confirm"
    return filters.reviewable(_DECIDED_SKIP if behavior == "skip" else _DECIDED)


def _snoozed(s: Session, lk: Link, now: datetime, counter: int) -> bool:
    ts = lk.snoozed_until_ts
    if ts is not None and ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (ts is not None and ts > now) or (lk.snoozed_until_pick is not None and lk.snoozed_until_pick > counter)


def candidates(s: Session, pool: dict, *, include_snoozed: bool = False) -> list[Link]:
    """Every item the pool can serve. Without bins this is the picker's own pool (snooze
    respected); with bins it is what's in them (snoozed too, see the module note)."""
    from app.picker import pick_counter
    links = list(s.scalars(select(Link).where(servable(s, pool), *filters.conditions(pool, skip=("bin",)))))
    if include_snoozed or pool.get("bin"):
        return links
    now, counter = datetime.now(timezone.utc), pick_counter(s)
    return [lk for lk in links if not _snoozed(s, lk, now, counter)]


def count(s: Session, pool: dict) -> int:
    return len(candidates(s, pool))


def pick(s: Session, pool: dict) -> Link | None:
    """The next item from the pool, or None when nothing matches."""
    from app.picker import pick_counter, pool_pick_info
    links = candidates(s, pool)
    if not links:
        return None
    set_setting(s, "pick_counter", str(pick_counter(s) + 1))   # an item shown (snooze-by-items)
    if pool.get("bin"):
        now, counter = datetime.now(timezone.utc), pick_counter(s)
        ready = [lk for lk in links if not _snoozed(s, lk, now, counter)]
        if not ready:   # everything is snoozed: the one whose snooze ends first
            far = datetime.max.replace(tzinfo=timezone.utc)
            def ends(lk: Link):
                ts = lk.snoozed_until_ts
                return (ts.replace(tzinfo=timezone.utc) if ts and ts.tzinfo is None else ts) or far
            return min(links, key=lambda lk: (ends(lk), lk.snoozed_until_pick or 0, lk.id))
        links = ready
    order = pool.get("order", "random")
    if order in ("oldest", "newest"):
        fs = item_dates.first_seen_query().subquery()
        seen = dict(s.execute(select(fs.c.link_id, fs.c.first_seen).where(fs.c.link_id.in_([lk.id for lk in links]))).all())
        dated = sorted(links, key=lambda lk: (seen.get(lk.id) is None, seen.get(lk.id) or "", lk.id),
                       reverse=False)
        if order == "newest":
            dated = sorted(links, key=lambda lk: (seen.get(lk.id) is not None, seen.get(lk.id) or "", lk.id), reverse=True)
        return dated[0]
    # Random: the picker's own odds for items with songs; items without (Manual bin) get an
    # average share.
    songful = [lk for lk in links if lk.fetch_status == "fetched"]
    info = pool_pick_info(s, songful) if songful else {}
    weights = {lk.id: info[lk.id]["prob"] for lk in songful if lk.id in info}
    avg = (sum(weights.values()) / len(weights)) if weights else 1.0
    w = [weights.get(lk.id, avg) for lk in links]
    if sum(w) <= 0:
        return random.choice(links)
    return random.choices(links, weights=w, k=1)[0]
