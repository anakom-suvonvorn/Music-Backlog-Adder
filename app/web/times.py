"""Times on the pages. Everything is stored in UTC and shown in the time zone of the computer the app runs
on, which is the owner's own, so there's nothing to set up (item_dates.py does the same in SQL)."""
from __future__ import annotations

from datetime import datetime, timezone


def local(dt: datetime) -> datetime:
    """A stored time (UTC; SQLite gives it back without a zone) in this computer's time zone."""
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone()
