"""Multi-song finder runs: list, details, timeline, start/revert. (Split out of app/main.py, D46.)"""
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



@router.get("/multisong", response_class=HTMLResponse)
def multisong_list(request: Request, page: int = 1):
    from app.db.models import MultiSongRun
    with get_session() as s:
        total = s.scalar(select(func.count()).select_from(MultiSongRun)) or 0
        pg = paging.paginate(total, page)
        rows = s.execute(
            select(MultiSongRun, Link).join(Link, Link.id == MultiSongRun.link_id)
            .order_by(MultiSongRun.created_at.desc()).offset(pg.offset).limit(pg.per_page)
        ).all()
        from app.web import runs as runview
        from app.web.items import item_views
        views = item_views(s, [lk for _, lk in rows])
        items = [{"run": r, "link": lk, "v": views[lk.id], "when": runview.when(r.created_at),
                  "status": runview.status_of(r.status, r.summary), "summary": runview.short_summary(r.summary)}
                 for r, lk in rows]
        return TEMPLATES.TemplateResponse(request, "multisong_list.html", {"items": items, "pg": pg})


@router.get("/multisong/progress")
def multisong_progress():
    # Declared BEFORE /multisong/{run_id} so the int path-param doesn't shadow it.
    import json as _json
    from fastapi.responses import JSONResponse
    from app.db.models import MultiSongRun
    from app.multisong import pipeline
    with get_session() as s:
        rows = s.scalars(select(MultiSongRun).where(MultiSongRun.status == "running")).all()
        out = {}
        for r in rows:
            p = pipeline.progress(r.id)
            if not p and r.progress_json:
                try:
                    p = _json.loads(r.progress_json)
                except Exception:
                    p = None
            out[str(r.id)] = {"status": r.status, **(p or {})}
    return JSONResponse({"runs": out})


@router.get("/multisong/{run_id}", response_class=HTMLResponse)
def multisong_debug(request: Request, run_id: int):
    import json as _json
    from app.db.models import MultiSongRun
    with get_session() as s:
        run = s.get(MultiSongRun, run_id)
        if not run:
            return RedirectResponse("/multisong", status_code=303)
        link = s.get(Link, run.link_id)
        trace = _json.loads(run.trace_json) if run.trace_json else []
        result = _json.loads(run.result_json) if run.result_json else {}
        # the matched candidate songs for this link (resolution_method multisong)
        songs = s.scalars(
            select(Song).join(LinkSong, LinkSong.song_id == Song.id)
            .where(LinkSong.link_id == run.link_id, Song.resolution_method == "multisong",
                   Song.status != "superseded")
        ).all()
        # the item's songs from before the run: a song the AI names that's already here isn't re-added
        earlier = s.scalars(
            select(Song).join(LinkSong, LinkSong.song_id == Song.id)
            .where(LinkSong.link_id == run.link_id, Song.resolution_method != "multisong",
                   Song.status != "superseded")
        ).all()
        embed = review.embed_for_link(link)
        from app.web import runs as runview
        from app.web.items import item_views
        media = _config_static.MULTISONG_DIR / str(run.id) / "media.mp3"
        # "Run again with my marks": the video has marked song parts, this run didn't use them,
        # and something on it is still undecided (never re-runs a finished item).
        from app.multisong.detector import service as det_service
        label = det_service.saved_label(s, link.id)
        used_marks = any(st.get("step") == "shazam" and (st.get("input") or {}).get("mode") == "marks"
                         for st in (trace if isinstance(trace, list) else []))
        can_marks = bool(label and label.get("sections") and not used_marks and review.still_in_review(s, link.id))
        return TEMPLATES.TemplateResponse(request, "multisong_debug.html", {
            "run": run, "link": link, "embed": embed, "v": item_views(s, [link])[link.id],
            "status": runview.status_of(run.status, run.summary), "summary": runview.short_summary(run.summary),
            "found": runview.found_songs(songs, result, held=runview.status_of(run.status, run.summary)[0] == "Held back",
                                         earlier=earlier), "reasoning": result.get("reasoning"),
            "steps": runview.steps(trace), "media": media.exists(), "can_marks": can_marks,
            "decided": review.decided(s, link.id)})


@router.get("/multisong/{run_id}/timeline")
def multisong_timeline(run_id: int):
    """The whole-video waveform of a run's kept audio, for the timeline in its Shazam step
    (computed once, then cached next to the audio)."""
    from fastapi.responses import JSONResponse
    from app.multisong.detector import service as det_service
    wave = det_service.file_waveform(_config_static.MULTISONG_DIR / str(run_id) / "media.mp3")
    return JSONResponse(wave or {"error": "This run's audio wasn't kept."}, status_code=200 if wave else 404)


@router.post("/multisong/run")
def multisong_run(link_id: int = Form(...)):
    from app.multisong import pipeline
    pipeline.start(link_id)  # background thread; returns immediately
    return RedirectResponse("/multisong", status_code=303)


@router.post("/multisong/revert")
def multisong_revert(link_id: int = Form(...)):
    from app.multisong import pipeline
    pipeline.revert_to_rejected(link_id)
    return RedirectResponse("/rejected", status_code=303)
