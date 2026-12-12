"""Choose what to review (D45; Figma 34:170 frame F, survey "How an item is chosen").

Review used to pick from everything, or from one source. Now it picks from a *pool*: any mix of
bins (Manual / Do later / Rabbit hole), the Dashboard Explore filters (first sent, times sent, kind,
source, search...) and item tags, in random / oldest / newest order. The pool travels as a query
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
from urllib.parse import parse_qsl, urlencode

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app import analytics, item_dates
from app.db.models import Bin, Link, LinkItemTag, RawMention
from app.db.session import get_setting, set_setting

BINS = {"manual": "Manual bin", "do_later": "Do later", "rabbit_hole": "Rabbit hole"}
ORDERS = {"random": "random", "oldest": "oldest first", "newest": "newest first"}
# Kind chips in "Choose what to review" are families; Explore sends exact kinds. Both work.
FAMILIES = {"youtube": ("yt_video", "yt_shorts", "yt_music"), "instagram": ("ig_reel", "ig_post"),
            "spotify": ("spotify",), "text": ("text",), "other": ("other",)}
_MULTI = ("bin", "kind", "source_id", "tag")
_SINGLE = ("q", "state", "status", "resolution_method", "min_sends", "max_sends", "date_from",
           "date_to", "order")


def parse(pairs) -> dict:
    """A pool from query pairs (a query string, a list of pairs or a Starlette QueryParams).
    Unknown keys and bad values are dropped, so a pool can't be anything but filters."""
    if isinstance(pairs, str):
        pairs = parse_qsl(pairs.lstrip("?"))
    elif hasattr(pairs, "multi_items"):
        pairs = pairs.multi_items()
    pool: dict = {k: [] for k in _MULTI}
    for k, v in pairs:
        v = str(v).strip()
        if not v:
            continue
        if k in ("bin",) and v in BINS and v not in pool["bin"]:
            pool["bin"].append(v)
        elif k == "kind" and v not in pool["kind"]:
            pool["kind"].append(v)
        elif k in ("source_id", "tag") and v.isdigit() and int(v) not in pool[k]:
            pool[k].append(int(v))
        elif k in ("min_sends", "max_sends") and v.isdigit():
            pool[k] = int(v)
        elif k in ("date_from", "date_to") and len(v) == 10:
            pool[k] = v
        elif k == "order" and v in ORDERS:
            pool[k] = v
        elif k in ("q", "state", "status", "resolution_method"):
            pool[k] = v
    if pool.get("state") == analytics.DEFAULT_STATE:   # "still to do" is what Review serves anyway
        pool.pop("state")
    return pool


def query(pool: dict) -> str:
    """The pool as a tidy query string ("" = everything, random)."""
    out = []
    for k in _MULTI:
        out += [(k, str(v)) for v in pool.get(k, [])]
    out += [(k, str(pool[k])) for k in _SINGLE if pool.get(k) not in (None, "")]
    return urlencode(out)


def is_everything(pool: dict) -> bool:
    return not any(pool.get(k) for k in _MULTI + _SINGLE if k != "order")


def describe(s: Session, pool: dict) -> str:
    """The short label next to Review's title, e.g. "Do later bin · Instagram · oldest first"."""
    bits = []
    if pool.get("bin"):
        bits.append(" + ".join(BINS[b] for b in pool["bin"]) + (" bin" if len(pool["bin"]) == 1 else " bins"))
    if pool.get("source_id"):
        from app.db.models import SourceFile
        bits.append(", ".join(sf.name for sf in s.scalars(select(SourceFile).where(SourceFile.id.in_(pool["source_id"])))))
    if pool.get("kind"):
        from app.web.nav import kind_label
        bits.append(", ".join(k.capitalize() if k in FAMILIES else kind_label(k) for k in pool["kind"]))
    if pool.get("tag"):
        bits.append(f"{len(pool['tag'])} tag" + ("s" if len(pool["tag"]) > 1 else ""))
    if any(pool.get(k) for k in ("q", "state", "status", "resolution_method", "min_sends", "max_sends", "date_from", "date_to")):
        bits.append("filtered")
    return " · ".join((bits or ["Everything"]) + [ORDERS[pool.get("order", "random")]])


def _conditions(s: Session, pool: dict) -> list:
    """The Explore-style filters as SQL conditions (state, search, dates, sends...)."""
    f = {k: pool.get(k) for k in _SINGLE}
    f["state"] = pool.get("state") or "all"
    conds = analytics._filter_conditions(f)
    if pool.get("kind"):
        kinds = [x for k in pool["kind"] for x in FAMILIES.get(k, (k,))]
        conds.append(Link.kind.in_(kinds))
    if pool.get("source_id"):
        conds.append(Link.id.in_(select(RawMention.link_id).where(RawMention.source_file_id.in_(pool["source_id"]))))
    if pool.get("tag"):
        conds.append(Link.id.in_(select(LinkItemTag.link_id).where(LinkItemTag.tag_id.in_(pool["tag"]))))
    return conds


def _reviewable(s: Session):
    from app.picker import _DECIDED, _DECIDED_SKIP, _pending_song_exists_for_link
    behavior = get_setting(s, "already_in_behavior", "confirm") or "confirm"
    decided = _DECIDED_SKIP if behavior == "skip" else _DECIDED
    return (Link.fetch_status == "fetched") & exists(_pending_song_exists_for_link(decided))


def _snoozed(s: Session, lk: Link, now: datetime, counter: int) -> bool:
    ts = lk.snoozed_until_ts
    if ts is not None and ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (ts is not None and ts > now) or (lk.snoozed_until_pick is not None and lk.snoozed_until_pick > counter)


def candidates(s: Session, pool: dict, *, include_snoozed: bool = False) -> list[Link]:
    """Every item the pool can serve. Without bins this is the picker's own pool (snooze
    respected); with bins it is what's in them (snoozed too, see the module note)."""
    from app.picker import pick_counter
    conds = _conditions(s, pool)
    bins = pool.get("bin") or []
    if not bins:
        links = s.scalars(select(Link).where(_reviewable(s), *conds)).all()
        if include_snoozed:
            return list(links)
        now, counter = datetime.now(timezone.utc), pick_counter(s)
        return [lk for lk in links if not _snoozed(s, lk, now, counter)]
    parts = []
    shelf = [b for b in bins if b != "manual"]
    if shelf:
        in_bin = select(Bin.link_id).where(Bin.kind.in_(shelf), Bin.status == "open", Bin.link_id.is_not(None))
        parts.append(_reviewable(s) & Link.id.in_(in_bin))
    if "manual" in bins:
        parts.append(Link.fetch_status.in_(("needs_manual", "failed")))
    return list(s.scalars(select(Link).where(or_(*parts), *conds)).all())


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
