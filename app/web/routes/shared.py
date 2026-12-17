"""Helpers shared by the route modules. (Split out of app/main.py, D46.)"""
from __future__ import annotations

import json
from pathlib import Path
from datetime import date, timedelta
from urllib.parse import quote, urlencode
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from app import analytics, paging, review, workers
from app.logsetup import log as _log
from app.db.models import (
    AddHistory,
    Bin,
    Link,
    LinkSong,
    Playlist,
    RawMention,
    Song,
    SourceFile,
)
from app.db.session import get_session, init_db, set_setting, get_setting
from app.ingest.runner import import_all
from app.picker import pick_next
from app.resolve.runner import resolve_pending
from app.ytmusic import client
from app.db.models import tier_label  # noqa: E402
from app.web.nav import kind_label, ui_frame  # noqa: E402
from app import item_dates, review_pool  # noqa: E402
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))
from app.db.models import tier_label  # noqa: E402
from app.web.nav import kind_label, method_label, ui_frame  # noqa: E402
from app import item_dates, review_pool  # noqa: E402
TEMPLATES.env.globals["tier_label"] = tier_label
TEMPLATES.env.globals["ui_frame"] = ui_frame  # base.html: sidebar, counts, theme (D44)
TEMPLATES.env.filters["kind"] = kind_label    # {{ link.kind|kind }} -> "Instagram reel"
TEMPLATES.env.filters["method"] = method_label  # {{ song.resolution_method|method }} -> "video title"


def _local(dt, fmt: str = "%d %b %Y, %H:%M") -> str:
    """{{ when|local }}: a stored time (UTC; SQLite gives it back without a zone) in this computer's
    time zone. Without this the Setup sources showed 08:05 for an import at 15:05."""
    from datetime import datetime as _dt, timezone as _tz
    if dt is None:
        return ""
    if isinstance(dt, str):
        dt = _dt.fromisoformat(dt)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_tz.utc)
    return dt.astimezone().strftime(fmt).lstrip("0")


TEMPLATES.env.filters["local"] = _local
from app import config as _config_static



def _review_url(pool: str = "") -> str:
    """Back to Review in the same pool (review_pool: bins, filters, order)."""
    q = review_pool.query(review_pool.parse(pool or ""))
    return f"/review?{q}" if q else "/review"


def _with_params(url: str, **params) -> str:
    q = "&".join(f"{k}={quote(str(v))}" for k, v in params.items() if v not in (None, ""))
    return f"{url}{'&' if '?' in url else '?'}{q}" if q else url


def _inline(request: Request) -> bool:
    """True when a page sent the form in the background (ui.js data-inline, D44): answer with
    JSON for that one row instead of a 303 back to the page."""
    return request.headers.get("x-requested-with") == "fetch"
