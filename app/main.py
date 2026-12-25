"""FastAPI app + routes (server-rendered, minimal JS).

Pages: dashboard, review loop, manual bin, add-history, setup (YT Music auth +
playlist selection). Mutations are plain form POSTs that redirect back, so the
UI works without a build step.
"""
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

# Serve multi-song pipeline artifacts (OCR frames, audio clips) for the debug screen.
from fastapi.staticfiles import StaticFiles  # noqa: E402
from app import config as _config_static  # noqa: E402
app_static_dir = _config_static.MULTISONG_DIR
app_static_dir.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Music Backlog Adder")
app.mount("/msfiles", StaticFiles(directory=str(app_static_dir)), name="msfiles")
# The UI's own CSS/JS (D44): app/web/static/{css,js}.
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "web" / "static")), name="static")
_det_audio_dir = _config_static.DATA_DIR / "detector" / "audio"
_det_audio_dir.mkdir(parents=True, exist_ok=True)
app.mount("/detfiles", StaticFiles(directory=str(_det_audio_dir)), name="detfiles")
_label_dir = _config_static.DATA_DIR / "label_sound"
_label_dir.mkdir(parents=True, exist_ok=True)
app.mount("/labelfiles", StaticFiles(directory=str(_label_dir)), name="labelfiles")
# The system guide (docs/guide/): static pages that also open straight from disk.
_guide_dir = _config_static.ROOT / "docs" / "guide"
if _guide_dir.exists():
    app.mount("/guide", StaticFiles(directory=str(_guide_dir), html=True), name="guide")

# High-frequency endpoints we DON'T log per-hit (progress polls, static, live search)
# so app.log stays about real actions, not noise.
_LOG_SKIP = ("/msfiles", "/detfiles", "/labelfiles", "/logs", "/guide", "/static", "/ui/")


def _skip_log(path: str) -> bool:
    return (path.startswith(_LOG_SKIP) or "progress" in path
            or path in ("/review/search", "/review/like-status", "/review/like-check",
                        "/favicon.ico"))


@app.middleware("http")
async def _log_requests(request: Request, call_next):
    import time as _t
    start = _t.perf_counter()
    path = request.url.path
    try:
        resp = await call_next(request)
    except Exception:
        ms = (_t.perf_counter() - start) * 1000
        # Full traceback for any unhandled request error.
        _log().exception("%s %s -> UNHANDLED ERROR (%.0fms)", request.method, path, ms)
        raise
    if path.startswith(("/static/", "/guide")):
        # Always ask before reusing a cached copy (a cheap 304 when unchanged): without this a
        # browser kept an old guide.css after an update and the new logo drew its record black.
        resp.headers.setdefault("Cache-Control", "no-cache")
    if not _skip_log(path):
        ms = (_t.perf_counter() - start) * 1000
        q = f"?{request.url.query}" if request.url.query else ""
        _log().info("%s %s%s -> %s (%.0fms)", request.method, path, q, resp.status_code, ms)
    return resp


@app.on_event("startup")
def _startup() -> None:
    _log().info("=== server startup ===")
    init_db()
    from app import config as _cfg_start
    if _cfg_start.PREVIEW:
        # A second copy for working on the pages (config.PREVIEW): no worker, screener, Ollama or
        # "mark interrupted runs failed": that would act on the real app's runs and files.
        _log().info("preview mode: background work skipped")
        return
    import threading
    from app.llm import local_ollama
    # If the LLM is enabled, make sure the local Ollama server is running.
    with get_session() as s:
        if (get_setting(s, "llm_mode", "pure_only") or "pure_only") in ("local", "auto"):
            threading.Thread(target=local_ollama.ensure_running, daemon=True).start()
    # Warm the slow status caches in the background so the first /llm and /settings
    # loads are instant instead of blocking on a live probe (Ollama liveness ~4.5s
    # when off; YT Music health ~1.3s). Both are stale-served afterwards.
    local_ollama.warm_status()

    def _warm_ytm():
        try:
            client.connection_health()
        except Exception:
            pass
    threading.Thread(target=_warm_ytm, daemon=True).start()
    workers.start()
    from app.multisong import pipeline as _ms_pipeline
    from app.multisong.detector import screener
    _ms_pipeline.fail_interrupted()  # before the screener, whose auto-runs wait on "running" ones (B30)
    screener.start()
    _log().info("startup complete; worker running")


# --- Routes (one module per area, app/web/routes/, D46) ---------------------
from app.web.routes import system, dashboard, review, bins, multisong, train, tags, settings, quick_add  # noqa: E402
from app.web.routes.shared import TEMPLATES  # noqa: E402,F401  (scripts import it from here)

for _r in (system, dashboard, review, bins, multisong, train, tags, settings, quick_add):
    app.include_router(_r.router)
