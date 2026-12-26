"""How far the song finder is, for every kind of item, and what it's doing right now (D63).

The counts come from the database. "Now" lives in memory: only the thread that runs the pass writes it,
because the same steps (searching, comparing sound) also run for buttons on the pages."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import Link, Song
from app.db.session import get_setting
from app.resolve import reasons

_now: dict = {"thread": None, "id": None, "kind": None, "doing": None,
              "finished": None,         # when an item last came to an end
              "moved": time.time()}     # that, or the last time there was nothing to do: "stuck" counts from here

# What each line on the page counts. Everything else (typed names, Spotify, ...) is the last one.
KINDS = {"ig_reel": "Reels", "ig_post": "Instagram posts", "yt_shorts": "YouTube Shorts", "yt_video": "YouTube videos"}
OTHER = "Typed names, other links"
STATES = {"fetched": "found", "needs_manual": "none", "failed": "shut", "pending": "waiting"}


def begin(link_id: int | None, kind: str | None) -> None:
    """The pass starts on this item. No kind: only its song is still being looked up."""
    _now.update(thread=threading.get_ident(), id=link_id, kind=kind, doing=None)


def doing(what: str) -> None:
    if _now["thread"] == threading.get_ident():
        _now["doing"] = what


def end(finished: bool = True) -> None:
    """Done with it. `finished` False: it only waits for its next try, but the queue does move."""
    _now.update(thread=None, id=None, kind=None, doing=None, moved=time.time())
    if finished:
        _now["finished"] = _now["moved"]


def crashed() -> None:
    """Not a sign of life: when every item crashes, that has to show up as standing still."""
    _now.update(thread=None, id=None, kind=None, doing=None)


def idle() -> None:
    _now["moved"] = time.time()


def overview(s: Session) -> dict:
    from app import workers
    from app.resolve.runner import due
    from app.ytmusic import client
    count = lambda *where: s.scalar(select(func.count()).select_from(Link).where(*where)) or 0  # noqa: E731
    rows = {name: dict.fromkeys(STATES.values(), 0) for name in (*KINDS.values(), OTHER)}
    for kind, status, n in s.execute(select(Link.kind, Link.fetch_status, func.count()).group_by(Link.kind, Link.fetch_status)):
        if status in STATES:  # ignored items and tips aren't looked at
            rows[KINDS.get(kind, OTHER)][STATES[status]] += n
    kinds = [{"name": name, "total": sum(r.values()), **r} for name, r in rows.items() if any(r.values())]
    total = {k: sum(r[k] for r in kinds) for k in ("total", *STATES.values())}

    waits = Song.status == "resolved", Song.ytmusic_video_id.is_(None)
    songs = {"waiting": s.scalar(select(func.count()).select_from(Song).where(*waits)) or 0,
             "failed": s.scalar(select(func.count()).select_from(Song).where(Song.status == "unmatched")) or 0}
    utc = datetime.now(timezone.utc).replace(tzinfo=None)
    songs_due = s.scalar(select(func.count()).select_from(Song).where(
        *waits, or_(Song.match_retry_at.is_(None), Song.match_retry_at <= utc))) if client.is_configured() else 0
    todo = count(due()) + (songs_due or 0)

    out = {**total, "kinds": kinds, "songs": songs, "again": count(Link.look_again.is_not(None), Link.look_again != "mix"),
           "mixes": count(Link.look_again == "mix"), "todo": todo,
           "running": bool(workers.status().get("running")), "stuck": None, "pause": None,
           "now": {k: _now[k] for k in ("id", "kind", "doing")} if _now["thread"] else None,
           "finished_s": round(time.time() - _now["finished"]) if _now["finished"] else None}
    if out["running"] and todo:
        limit, still = int(get_setting(s, "stuck_min", "10") or 0), int((time.time() - _now["moved"]) // 60)
        out["stuck"] = still if limit and still >= limit else None
    elif not todo and total["waiting"]:  # all of them wait for a set time: that's on purpose
        why, at, _ = s.execute(select(Link.stop_reason, func.min(Link.retry_at), func.count()).where(
            Link.fetch_status == "pending", Link.retry_at > utc).group_by(Link.stop_reason).order_by(func.count().desc()).limit(1)).first() or (None, None, 0)
        if at:
            out["pause"] = {"why": reasons.TEXT.get(why, reasons.TEXT[reasons.OTHER]), "at": at.isoformat() + "Z"}
    return out
