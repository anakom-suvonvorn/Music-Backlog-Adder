"""Logs, History (what was added) and AI activity. (Split out of app/main.py, D46.)"""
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
from fastapi import APIRouter
from app import config as _config_static
from app.web.routes.shared import TEMPLATES, _inline, _review_url, _with_params  # noqa: F401

router = APIRouter()



@router.get("/logs", response_class=HTMLResponse)
def logs_page(request: Request, n: int = 400):
    """View the tail of the app action log (data/app.log) — for debugging what the
    app did, e.g. right before a crash."""
    from app.logsetup import LOG_PATH, tail_entries
    return TEMPLATES.TemplateResponse(request, "logs.html",
                                      {"entries": tail_entries(n), "n": n, "path": str(LOG_PATH)})


# --- History --------------------------------------------------------------

@router.get("/history", response_class=HTMLResponse)
def history(request: Request, page: int = 1):
    from datetime import date, timedelta
    from app.web.items import item_views
    from app.web.times import local
    with get_session() as s:
        # One review action can add the same song to several playlists (a loop of
        # commit-per-item adds, seconds apart), and "Like" is written as its own row (mode
        # "like", playlist Liked Music). We collapse those rows into one entry (a like becomes
        # a Liked chip on it), and we GROUP THE WHOLE HISTORY BEFORE PAGINATING: a single
        # action's rows are adjacent in time, so paginating groups (not raw rows) guarantees
        # they never get split across a page boundary. History is small (single-user), so
        # loading every row and grouping in Python is cheap.
        rows = s.execute(
            select(AddHistory, Song, Playlist)
            .join(Song, Song.id == AddHistory.song_id)
            .join(Playlist, Playlist.id == AddHistory.playlist_id)
            .order_by(AddHistory.timestamp.desc())
        ).all()
        groups: list[dict] = []
        for h, song, pl in rows:
            g = groups[-1] if groups else None
            if not (g and g["song_id"] == h.song_id and g["action"] == h.action
                    and abs((g["ts"] - h.timestamp).total_seconds()) <= 120):
                g = {"ts": h.timestamp, "song": song, "action": h.action, "mode": None,
                     "confidence": h.confidence, "song_id": h.song_id, "playlists": [],
                     "liked": False}
                groups.append(g)
            if h.mode == "like":
                g["liked"] = True
            else:
                g["playlists"].append(pl.name)
                g["mode"] = g["mode"] or h.mode
        pg = paging.paginate(len(groups), page)  # paginate GROUPS, not raw rows
        page_groups = groups[pg.offset:pg.offset + pg.per_page]

        # Where each song came from (the item it was found in), for the line under its title.
        song_ids = {g["song_id"] for g in page_groups}
        link_of = {}
        for sid, lk in s.execute(select(LinkSong.song_id, Link).join(Link, Link.id == LinkSong.link_id)
                                 .where(LinkSong.song_id.in_(song_ids))).all():
            link_of.setdefault(sid, lk)
        views = item_views(s, list(link_of.values()))

        today, last = date.today(), None
        for g in page_groups:
            g["source"] = views.get(link_of[g["song_id"]].id) if g["song_id"] in link_of else None
            g["link_id"] = link_of[g["song_id"]].id if g["song_id"] in link_of else None
            g["ts"] = local(g["ts"])
            day = g["ts"].date()
            if day != last:
                words = day.strftime("%a %d %b %Y").replace(" 0", " ")
                g["day"] = ("Today · " if day == today else
                            "Yesterday · " if day == today - timedelta(days=1) else "") + words
                last = day
        return TEMPLATES.TemplateResponse(request, "history.html",
                                          {"groups": page_groups, "pg": pg, "total": len(groups)})


@router.get("/llm", response_class=HTMLResponse)
def llm_page(request: Request, page: int = 1):
    from app.db.models import LlmCache
    with get_session() as s:
        total = s.scalar(select(func.count()).select_from(LlmCache)) or 0
        pg = paging.paginate(total, page)
        rows = s.scalars(
            select(LlmCache).order_by(LlmCache.created_at.desc())
            .offset(pg.offset).limit(pg.per_page)
        ).all()
        mode = get_setting(s, "llm_mode", "pure_only")
        from app.llm import api_anthropic, local_ollama
        # available_cached(): non-blocking. A raw Ollama probe blocks ~4.5s when it's
        # off (Windows loopback doesn't fast-refuse), which used to make this page slow.
        status = {"mode": mode, "ollama": local_ollama.available_cached(), "api": api_anthropic.available()}
        import json as _json

        def pretty(raw: str | None) -> str:
            """Indented JSON when it is JSON, cut at 1200 characters (the page shows it in a box)."""
            if not raw:
                return ""
            try:
                raw = _json.dumps(_json.loads(raw), indent=2, ensure_ascii=False)
            except ValueError:
                pass
            return raw if len(raw) <= 1200 else raw[:1200] + " …"
        calls = [{"r": r, "asked": pretty(r.input_json), "answered": pretty(r.result_json)} for r in rows]
        return TEMPLATES.TemplateResponse(request, "llm.html",
                                          {"calls": calls, "pg": pg, "status": status})


@router.get("/ui/theme.js")
def ui_theme_js():
    """The app's colours for pages outside the app's frame: the guide (/guide/) loads this in its
    <head> after themes.css, so it follows Settings (theme, light/dark/system, your own
    colours) like every app page does, without a flash of the wrong colours."""
    from fastapi.responses import Response
    from app.web.nav import theme
    t = theme()
    css = " ".join(':root[data-mode="%s"] { %s }' % (m, " ".join(f"--{k}:{v};" for k, v in cols.items()))
                   for m, cols in t["custom"].items() if cols)   # names and colours checked by nav.custom_colours
    js = """(function () {
  var r = document.documentElement, mode = %s;
  r.setAttribute("data-theme", %s);
  r.setAttribute("data-mode-pref", mode);
  var dark = window.matchMedia("(prefers-color-scheme: dark)");
  var apply = function () { r.setAttribute("data-mode", mode === "system" ? (dark.matches ? "dark" : "light") : mode); };
  apply();
  if (mode === "system") dark.addEventListener("change", apply);
  var css = %s;
  if (css) { var s = document.createElement("style"); s.textContent = css; document.head.appendChild(s); }
})();
""" % (json.dumps(t["mode"]), json.dumps(t["theme"]), json.dumps(css))
    return Response(js, media_type="text/javascript", headers={"Cache-Control": "no-store"})
