"""When each item first entered the backlog (D30).

LINE mentions carry their own send time. Note sources (iPhone, Obsidian) carry no dates, so a
note mention's date is when the import that introduced it stored it: re-imports never touch an
existing mention's row, so that "introduction" date sticks. An item's date is its earliest
mention, i.e. how long it has been waiting.

Both kinds come out as local-time 'YYYY-MM-DD HH:MM[:SS]' strings, which sort correctly, so
SQL can filter and order on them directly.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db.models import RawMention


def mention_time():
    """One mention's time as a sortable local-time string (SQL expression)."""
    ts = RawMention.msg_timestamp
    line_style = func.replace(func.substr(ts, 1, 10), ".", "-").op("||")(func.substr(ts, 11))
    return case((ts.like("____.__.__ %"), line_style),
                else_=func.datetime(RawMention.created_at, "localtime"))


def first_seen_query():
    """select(link_id, first_seen) over every linked mention; use `.subquery()` to join."""
    return (select(RawMention.link_id, func.min(mention_time()).label("first_seen"))
            .where(RawMention.link_id.is_not(None))
            .group_by(RawMention.link_id))


def parse(value: str | None) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime((value or "")[:19], fmt)
        except ValueError:
            continue
    return None


def first_seen_map(s: Session) -> dict[int, datetime]:
    """{link_id: first seen} for every item with a mention."""
    out = {}
    for lid, value in s.execute(first_seen_query()).all():
        when = parse(value)
        if when:
            out[lid] = when
    return out
