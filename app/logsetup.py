"""Central application log → data/app.log (rotating).

This is the app's own action/debug log, SEPARATE from data/server.log (which is
just uvicorn's raw stdout/stderr + yt-dlp noise). It records every HTTP request
(via the middleware in main.py), background worker + per-link resolution activity,
and any unhandled request error — so if the process dies mid-operation (e.g. a
native crash during a heavy Instagram-resolution batch), the LAST lines name the
exact action/link it was on. Rotating so it self-limits (~12 MB total).

Use `from app.logsetup import log` and call `log().info(...)` / `log().exception(...)`.
Any thread may log to it safely.
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from app import config

LOG_PATH = (config.PREVIEW_DIR if config.PREVIEW else config.DATA_DIR) / "app.log"
_logger: logging.Logger | None = None


def log() -> logging.Logger:
    global _logger
    if _logger is not None:
        return _logger
    lg = logging.getLogger("mba")
    lg.setLevel(logging.INFO)
    lg.propagate = False  # don't double-write to the root/uvicorn handlers
    if not lg.handlers:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(LOG_PATH, maxBytes=2_000_000, backupCount=5,
                                encoding="utf-8", delay=True)
        h.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-5s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        lg.addHandler(h)
    _logger = lg
    return lg


def tail(n: int = 300) -> str:
    """Return the last ~n lines of the app log (for the in-app /logs viewer)."""
    try:
        with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except FileNotFoundError:
        return "(no log yet)"


def tail_entries(n: int = 400) -> list[dict]:
    """The last ~n log lines for the Logs page, grouped by day (D44 design): each entry is
    {day (a heading when the date changes, else None), time, level, text, stamp}. Lines without a
    timestamp (tracebacks) join the entry above them."""
    import re
    from datetime import date, timedelta
    head = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) (\w+)\s+(.*)$")
    today = date.today()
    out: list[dict] = []
    last_day = None
    for raw in tail(n).splitlines():
        m = head.match(raw)
        if not m:
            if out:
                out[-1]["text"] += "\n" + raw
            else:
                out.append({"day": None, "time": "", "level": "INFO", "text": raw, "stamp": ""})
            continue
        d, t, level, text = m.groups()
        heading = None
        if d != last_day:
            day = date.fromisoformat(d)
            words = day.strftime("%a %d %b %Y").replace(" 0", " ")
            heading = ("Today · " if day == today else "Yesterday · " if day == today - timedelta(days=1) else "") + words
            last_day = d
        out.append({"day": heading, "time": t, "level": level, "text": text, "stamp": f"{d} {t}"})
    return out
