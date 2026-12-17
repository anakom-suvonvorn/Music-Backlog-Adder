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
from app.resolve.runner import resolve_pending
from app.ytmusic import client
from app.web.nav import method_label
from app.db.models import tier_label  # noqa: E402
from app.web.nav import kind_label, ui_frame  # noqa: E402
from app import item_dates, review_pool  # noqa: E402
from fastapi import APIRouter
from app import config as _config_static
from app.web.routes.shared import TEMPLATES, _inline, _review_url, _with_params  # noqa: F401

router = APIRouter()



# --- Dashboard ------------------------------------------------------------

def _iso_day(value: str) -> str:
    """A real calendar day as YYYY-MM-DD, or "" (a blank or bad date filter is just unset)."""
    from datetime import date
    try:
        return date.fromisoformat(value.strip()).isoformat() if len(value.strip()) == 10 else ""
    except ValueError:
        return ""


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
def dashboard(request: Request, msg: str | None = None, q: str = "", kind: str = "",
              source_id: str = "", resolution_method: str = "", status: str = "",
              min_sends: str = "", max_sends: str = "", state: str | None = None,
              date_from: str = "", date_to: str = "", sort: str = ""):
    # Filters are strings (empty = unset) so a blank <select>/<input> never fails to
    # parse; the Explore panel consumes them, the overview charts ignore them.
    filters = {
        "q": q.strip(),
        "kind": kind.strip(),
        "resolution_method": resolution_method.strip(),
        "status": status.strip(),
        # Not in the URL = opening the page fresh: show what still needs doing.
        "state": (state or "").strip() or analytics.DEFAULT_STATE,
        "source_id": int(source_id) if source_id.strip().isdigit() else None,
        "min_sends": int(min_sends) if min_sends.strip().isdigit() else None,
        "max_sends": int(max_sends) if max_sends.strip().isdigit() else None,
        "date_from": _iso_day(date_from),
        "date_to": _iso_day(date_to),
        "sort": sort if sort in dict(analytics.EXPLORE_SORTS) else "sends",
    }
    with get_session() as s:
        data = analytics.dashboard_data(s, filters)
        sources = s.scalars(select(SourceFile)).all()
        data["res_method"] = [[method_label(k), c] for k, c in data.get("res_method", [])]
        ytm = client.connection_health()  # the live check, like Review (CLAUDE.md invariant 3), not "a login file exists"
        # The current filters as a query string, for "Review the N still waiting" (Review
        # takes the same filters) and the date presets.
        fq = urlencode({k: v for k, v in request.query_params.items() if k != "msg" and v})
        today = date.today()
        date_presets = [("Last 30 days", (today - timedelta(days=30)).isoformat(), ""),
                        ("Last 90 days", (today - timedelta(days=90)).isoformat(), ""),
                        ("This year", f"{today.year}-01-01", ""),
                        ("Last year", f"{today.year - 1}-01-01", f"{today.year - 1}-12-31"),
                        ("Older", "", f"{today.year - 2}-12-31")]
        return TEMPLATES.TemplateResponse(
            request, "dashboard.html",
            {"data": data, "stats": data["stats"], "msg": msg, "fq": fq, "date_presets": date_presets,
             "sources": sources, "ytm": ytm, "worker": workers.status()},
        )


@router.post("/ingest")
def ingest():
    with get_session() as s:
        res = import_all(s)
    nm = sum(c["new_mentions"] for c in res.values())
    nl = sum(c["new_links"] for c in res.values())
    msg = f"Imported {nm} new items ({nl} new unique)." if nm else "No new items — sources already imported."
    return RedirectResponse(f"/?msg={quote(msg)}", status_code=303)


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
