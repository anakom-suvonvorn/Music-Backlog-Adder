"""The Dashboard (/) and its odds preview, import and resolve buttons. (Split out of app/main.py, D46.)"""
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
from app.resolve import progress
from app.resolve.runner import resolve_pending
from app.ytmusic import client
from app.web.nav import method_label
from app.db.models import tier_label  # noqa: E402
from app.web.nav import kind_label, ui_frame  # noqa: E402
from app import filters  # noqa: E402
from fastapi import APIRouter
from app import config as _config_static
from app.web.routes.shared import TEMPLATES, _inline, _review_url, _with_params  # noqa: F401

router = APIRouter()



# --- Dashboard ------------------------------------------------------------

@router.get("/dashboard/odds")
def dashboard_odds(age_bias: float = 0.0):
    """Live preview for the age slider: the odds charts at that tilt, nothing saved."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        return JSONResponse(analytics.odds_data(s, max(-1.0, min(1.0, age_bias))))


@router.post("/picker/age-bias")
def set_age_bias(age_bias: float = Form(...)):
    with get_session() as s:
        set_setting(s, "pick_age_bias", f"{max(-1.0, min(1.0, age_bias)):.2f}")
    return RedirectResponse("/?msg=" + quote("Pick odds updated.") + "#odds", status_code=303)


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, msg: str | None = None, sort: str = ""):
    f = filters.parse(request.query_params)
    f["state"] = f["state"] or filters.DEFAULT_STATE  # opening the page fresh: what still needs doing
    f["sort"] = sort if sort in dict(analytics.EXPLORE_SORTS) else "sends"
    with get_session() as s:
        data = analytics.dashboard_data(s, f)
        sources = s.scalars(select(SourceFile)).all()
        data["res_method"] = [[method_label(k), c] for k, c in data.get("res_method", [])]
        ytm = client.connection_health()  # the live check, like Review (CLAUDE.md invariant 3), not "a login file exists"
        # The current filters as a query string, for "Review the N still waiting" (Review
        # takes the same filters) and the date presets.
        fq = filters.query(f)
        today = date.today()
        date_presets = [("Last 30 days", (today - timedelta(days=30)).isoformat(), ""),
                        ("Last 90 days", (today - timedelta(days=90)).isoformat(), ""),
                        ("This year", f"{today.year}-01-01", ""),
                        ("Last year", f"{today.year - 1}-01-01", f"{today.year - 1}-12-31"),
                        ("Older", "", f"{today.year - 2}-12-31")]
        return TEMPLATES.TemplateResponse(
            request, "dashboard.html",
            {"data": data, "stats": data["stats"], "msg": msg, "fq": fq, "date_presets": date_presets, "WHERE": filters.STATES,
             "sources": sources, "ytm": ytm, "finder": progress.overview(s)},
        )


@router.post("/resolve-now")
def resolve_now():
    def _job():
        with get_session() as s:
            return resolve_pending(s, limit=300)
    counts = workers.run_exclusive(_job)  # serialized with the worker (no double-resolve)
    if counts is None:
        msg = "The background worker is already resolving — it's being handled."
    else:
        done = sum(counts.values())
        msg = f"Resolved a batch: {counts}." if done else "Nothing pending to resolve."
    return RedirectResponse(f"/?msg={quote(msg)}", status_code=303)
