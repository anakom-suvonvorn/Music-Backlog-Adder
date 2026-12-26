"""Reels whose label was read as "none" before the app knew mixes of songs (D64): have the running app
read those labels once more, at its own Instagram pace. Shows what it would do; --go really queues them."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.db.models import Link  # noqa: E402
from app.db.session import get_session  # noqa: E402
from app.resolve import again  # noqa: E402

with get_session() as s:
    rows = s.execute(select(Link.fetch_status, func.count()).where(again.unchecked_mixes()).group_by(Link.fetch_status)).all()
    print("reels to check:", sum(n for _, n in rows), dict(tuple(r) for r in rows))
    if "--go" in sys.argv:
        for link in s.scalars(select(Link).where(again.unchecked_mixes())).all():
            link.look_again, link.retry_at = "mix", None
        print("queued: the app checks them the next time its song finder runs")
    else:
        print("nothing changed (add --go)")
