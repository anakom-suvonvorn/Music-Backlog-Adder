"""FastAPI app + routes (server-rendered, minimal JS).

Pages: dashboard, review loop, manual bin, add-history, setup (YT Music auth +
playlist selection). Mutations are plain form POSTs that redirect back, so the
UI works without a build step.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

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
    Song,
    SourceFile,
)
from app.db.session import get_session, init_db, set_setting, get_setting
from app.ingest.runner import import_all
from app.picker import pick_next
from app.resolve.runner import resolve_pending
from app.ytmusic import client

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "web" / "templates"))
from app.db.models import tier_label  # noqa: E402
from app.web.nav import kind_label, ui_frame  # noqa: E402
TEMPLATES.env.globals["tier_label"] = tier_label
TEMPLATES.env.globals["ui_frame"] = ui_frame  # base.html: sidebar, counts, theme (D44)
TEMPLATES.env.filters["kind"] = kind_label    # {{ link.kind|kind }} -> "Instagram reel"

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
# The system guide (docs/guide/): static pages that also open straight from disk.
_guide_dir = _config_static.ROOT / "docs" / "guide"
if _guide_dir.exists():
    app.mount("/guide", StaticFiles(directory=str(_guide_dir), html=True), name="guide")

# High-frequency endpoints we DON'T log per-hit (progress polls, static, live search)
# so app.log stays about real actions, not noise.
_LOG_SKIP = ("/msfiles", "/detfiles", "/logs", "/guide", "/static")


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
    # Warm the slow status caches in the background so the first /llm and /setup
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


@app.get("/logs", response_class=HTMLResponse)
def logs_page(request: Request, n: int = 400):
    """View the tail of the app action log (data/app.log) — for debugging what the
    app did, e.g. right before a crash."""
    from app.logsetup import LOG_PATH, tail_entries
    return TEMPLATES.TemplateResponse(request, "logs.html",
                                      {"entries": tail_entries(n), "n": n, "path": str(LOG_PATH)})


# --- Dashboard ------------------------------------------------------------

def _iso_day(value: str) -> str:
    """A real calendar day as YYYY-MM-DD, or "" (a blank or bad date filter is just unset)."""
    from datetime import date
    try:
        return date.fromisoformat(value.strip()).isoformat() if len(value.strip()) == 10 else ""
    except ValueError:
        return ""


@app.get("/dashboard/odds")
def dashboard_odds(age_bias: float = 0.0):
    """Live preview for the age slider: the odds charts at that tilt, nothing saved."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        return JSONResponse(analytics.odds_data(s, max(-1.0, min(1.0, age_bias))))


@app.post("/picker/age-bias")
def set_age_bias(age_bias: float = Form(...)):
    with get_session() as s:
        set_setting(s, "pick_age_bias", f"{max(-1.0, min(1.0, age_bias)):.2f}")
    return RedirectResponse("/?msg=" + quote("Pick odds updated.") + "#odds", status_code=303)


@app.get("/", response_class=HTMLResponse)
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
        ytm = client.is_configured()
        return TEMPLATES.TemplateResponse(
            request, "dashboard.html",
            {"data": data, "stats": data["stats"], "msg": msg,
             "sources": sources, "ytm_configured": ytm, "worker": workers.status()},
        )


@app.post("/ingest")
def ingest():
    with get_session() as s:
        res = import_all(s)
    nm = sum(c["new_mentions"] for c in res.values())
    nl = sum(c["new_links"] for c in res.values())
    msg = f"Imported {nm} new items ({nl} new unique)." if nm else "No new items — sources already imported."
    return RedirectResponse(f"/?msg={quote(msg)}", status_code=303)


@app.post("/resolve-now")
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


# --- Review loop ----------------------------------------------------------

@app.get("/review", response_class=HTMLResponse)
def review_page(request: Request, source_id: int | None = None, link_id: int | None = None,
                force: int = 0, err: str | None = None, msg: str | None = None,
                fail: str | None = None):
    with get_session() as s:
        link = None
        if link_id:  # stay on a specific item (e.g. after binning, or manual-bin review)
            link = s.get(Link, link_id)
            # `force` (manual-bin "review manually") shows the item even with no
            # addable songs, so you can search & add manually.
            if not force and link and not any(ls.song.status != "rejected" for ls in link.link_songs):
                link = None
        if link is None:
            link = pick_next(s, source_id)
        if link is None:
            return TEMPLATES.TemplateResponse(
                request, "review_empty.html", {"source_id": source_id}
            )
        card = review.build_card(s, link)
        from app.multisong.detector import service as det_service
        card["detector_hint"] = det_service.hint_for_link(s, link)
        playlists = s.scalars(select(Playlist).where(Playlist.is_selected.is_(True))).all()
        ytm = client.connection_health()  # cached; drives the "adding disabled" banner
        return TEMPLATES.TemplateResponse(
            request, "review.html",
            {"card": card, "source_id": source_id,
             "have_playlists": len(playlists) > 0,
             "playlists_js": [{"id": p.id, "name": p.name} for p in playlists],
             "reject_tags": review.list_tags(s),
             "force_multi": bool(force),
             "ytm_ok": ytm["ok"], "err": err, "msg": msg, "fail": fail},
        )


@app.get("/review/search")
def review_search(q: str, artist: str = ""):
    """Live search for the manual song picker — returns BOTH YouTube Music results and
    regular YouTube results (for songs with no YT Music version), each tagged with which
    selected playlists already contain it (so the UI can pre-check them)."""
    from fastapi.responses import JSONResponse
    qs = q.strip()
    ytm = client.search_top(qs, artist or None, 5) if qs else []
    yt = client.youtube_search_top(qs, artist or None, 5) if qs else []
    for r in ytm:
        r["source"] = "ytmusic"
    with get_session() as s:
        for r in ytm + yt:
            pls = client.playlists_containing(s, r["videoId"]) if r.get("videoId") else []
            r["already_in"] = [{"id": p.id, "name": p.name} for p in pls]
    return JSONResponse({"ytmusic": ytm, "youtube": yt})


@app.get("/review/op-progress")
def review_op_progress(op: str):
    """Polled while an add POST is in flight, so the page can show "Adding 2/5"."""
    from fastapi.responses import JSONResponse
    return JSONResponse(review.op_progress(op) or {})


@app.post("/review/like-check")
def review_like_check(link_id: int = Form(...)):
    """Called by the review page after it loads: which of this item's songs are already
    liked on YouTube? Network call, so it happens here and not during the render (B17)."""
    from fastapi.responses import JSONResponse
    try:
        with get_session() as s:
            res = review.sync_liked_for_link(s, link_id)
    except Exception:
        _log().exception("like-check failed for link %s", link_id)
        res = {}
    return JSONResponse({"liked": {str(k): v for k, v in res.items()}})


@app.get("/review/like-status")
def review_like_status(vids: str):
    """Ratings for search results that aren't songs in the DB yet (manual song slots)."""
    from fastapi.responses import JSONResponse
    ids = [v for v in vids.split(",") if v][:50]
    return JSONResponse({"ratings": client.get_ratings(ids)})


@app.post("/review/manual-replace")
def review_manual_replace(link_id: int = Form(...), video_id: str = Form(default=""),
                          title: str = Form(...), artist: str = Form(default=""),
                          note: str = Form(default=""),
                          source_id: int | None = Form(default=None)):
    with get_session() as s:
        review.manual_replace(s, link_id, video_id or None, title,
                              artist or None, note or None)
    # Stay on the same item so the replacement shows with the normal add controls.
    url = _review_url(source_id)
    sep = "&" if "?" in url else "?"
    return RedirectResponse(f"{url}{sep}link_id={link_id}", status_code=303)


@app.post("/review/manual-add")
def review_manual_add(link_id: int = Form(...), video_id: str = Form(default=""),
                      title: str = Form(...), artist: str = Form(default=""),
                      note: str = Form(default=""),
                      source_id: int | None = Form(default=None)):
    """Add the searched song as an ADDITIONAL detection (keep the existing one). The item
    becomes multi-song; stay on it so both can be added."""
    with get_session() as s:
        review.manual_add(s, link_id, video_id or None, title, artist or None, note or None)
    url = _review_url(source_id)
    sep = "&" if "?" in url else "?"
    return RedirectResponse(f"{url}{sep}link_id={link_id}", status_code=303)


@app.post("/review/reject-item")
def review_reject_item(link_id: int = Form(...), source_id: int | None = Form(default=None)):
    with get_session() as s:
        review.reject_whole_item(s, link_id)
        review.close_do_later_if_done(s, link_id)
    return RedirectResponse(_review_url(source_id), status_code=303)


@app.post("/review/resolve")
async def review_resolve(request: Request):
    """Process a whole item (per-song add/reject/confirm + notes + manual add) and
    advance. This is the single 'Confirm & next' action."""
    form = await request.form()
    # The adds are slow network calls. In this async route they'd run on the event loop
    # and freeze the whole server, including the progress poll, so use a worker thread.
    return await run_in_threadpool(_review_resolve_sync, form)


def _review_resolve_sync(form):
    link_id = int(form.get("link_id"))
    sid_raw = form.get("source_id")
    source_id = int(sid_raw) if sid_raw and str(sid_raw).isdigit() else None
    op = form.get("op_id") or None
    with get_session() as s:
        review.op_begin(op, review.count_resolve_steps(s, link_id, form))
        res = review.resolve_item(s, link_id, form, op=op)
        review.close_do_later_if_done(s, link_id)
    if not res.get("outcome"):
        return RedirectResponse(_review_url(source_id), status_code=303)
    return _after_add(source_id, link_id, res["outcome"])


@app.post("/review/add")
def review_add(song_id: int = Form(...), playlist_ids: list[int] = Form(default=[]),
               source_id: int | None = Form(default=None), action: str = Form(default="add"),
               op_id: str = Form(default="")):
    op = op_id or None
    with get_session() as s:
        link_id = s.scalar(select(LinkSong.link_id).where(LinkSong.song_id == song_id))
        song = s.get(Song, song_id)
        out = review.new_outcome()
        review.op_begin(op, len(playlist_ids) + (1 if action == "like" else 0))
        if action == "like":
            # ♥ Like → Liked Music (+ any ticked playlists). Liking alone is valid.
            if playlist_ids:
                review.collect_add(s, out, song, review.add_song_to_playlists(
                    s, song_id, playlist_ids, mode="manual", op=op))
            review._op_label(op, f"{song.title} → ♥ Liked Music")
            review.collect_like(out, song, review.like_song(s, song_id))
            review._op_done(op)
            review.close_do_later_if_done(s, link_id)
            return _after_add(source_id, link_id, out)

        already = review.is_saved_somewhere(s, song_id)
        if not playlist_ids and not already:
            # An accidental empty submit: don't decide/advance and lose the item, keep the
            # user here with a nudge (belt to the client-side check).
            return RedirectResponse(_with_params(_review_url(source_id), link_id=link_id,
                                                 err="nopick"), status_code=303)
        res = review.add_song_to_playlists(s, song_id, playlist_ids, mode="manual", op=op)
        review.collect_add(s, out, song, res)
        if already and not res.get("added") and not res.get("failed"):
            out["confirmed"].append(song.title)
        review.close_do_later_if_done(s, link_id)
    return _after_add(source_id, link_id, out)


@app.post("/review/reject")
def review_reject(song_id: int = Form(...), note: str = Form(default=""),
                  tag_ids: list[int] = Form(default=[]),
                  source_id: int | None = Form(default=None)):
    with get_session() as s:
        review.reject_song(s, song_id, note or None, tag_ids)
        review.close_do_later_if_done(
            s, s.scalar(select(LinkSong.link_id).where(LinkSong.song_id == song_id)))
    return RedirectResponse(_review_url(source_id), status_code=303)


@app.post("/review/bin")
def review_bin(kind: str = Form(...), link_id: int = Form(default=None),
               song_id: int = Form(default=None), priority: int = Form(default=0),
               note: str = Form(default=""), source_id: int | None = Form(default=None)):
    with get_session() as s:
        review.bin_item(s, link_id=link_id, song_id=song_id, kind=kind,
                        priority=priority, note=note or None)
    # Stay on the same item so it can still be added to playlists / skipped.
    url = _review_url(source_id)
    sep = "&" if "?" in url else "?"
    return RedirectResponse(f"{url}{sep}link_id={link_id}", status_code=303)


@app.post("/review/skip")
def review_skip(link_id: int = Form(...), source_id: int | None = Form(default=None)):
    with get_session() as s:
        review.snooze_link(s, link_id)  # snooze so it doesn't immediately reappear
    return RedirectResponse(_review_url(source_id), status_code=303)  # advance to next


@app.post("/review/do-later")
def review_do_later(link_id: int = Form(...), source_id: int | None = Form(default=None)):
    with get_session() as s:
        review.bin_item(s, link_id=link_id, kind="do_later", toggle=False)  # file it
        review.snooze_link(s, link_id)                                      # and snooze
    return RedirectResponse(_review_url(source_id), status_code=303)  # advance to next


@app.post("/review/ignore")
def review_ignore(link_id: int = Form(...), source_id: int | None = Form(default=None)):
    with get_session() as s:
        review.ignore_link(s, link_id)
        review.close_do_later_if_done(s, link_id)
    return RedirectResponse(_review_url(source_id), status_code=303)  # advance to next


@app.post("/review/note")
def review_note(link_id: int = Form(...), note: str = Form(default=""),
                source_id: int | None = Form(default=None)):
    with get_session() as s:
        review.set_note(s, link_id, note)
    return RedirectResponse(_review_url(source_id), status_code=303)


@app.post("/review/manual-resolve")
def review_manual(link_id: int = Form(...), title: str = Form(...),
                  artist: str = Form(default=""), note: str = Form(default=""),
                  source_id: int | None = Form(default=None)):
    with get_session() as s:
        review.manual_resolve(s, link_id, title, artist or None, note or None)
    return RedirectResponse(_review_url(source_id), status_code=303)


def _review_url(source_id: int | None) -> str:
    return f"/review?source_id={source_id}" if source_id else "/review"


def _with_params(url: str, **params) -> str:
    q = "&".join(f"{k}={quote(str(v))}" for k, v in params.items() if v not in (None, ""))
    return f"{url}{'&' if '?' in url else '?'}{q}" if q else url


def _after_add(source_id: int | None, link_id: int | None, out: dict):
    """Where to go after an add, carrying what really happened. Anything failed: stay on
    the item so it can be retried. All good: next item, with a success banner."""
    ok, bad = review.feedback_text(out)
    url = _review_url(source_id)
    if bad:
        return RedirectResponse(_with_params(url, link_id=link_id, msg=ok, fail=bad), status_code=303)
    return RedirectResponse(_with_params(url, msg=ok), status_code=303)


# --- Manual bin -----------------------------------------------------------

@app.get("/manual", response_class=HTMLResponse)
def manual_bin(request: Request, tab: str = "retryable", page: int = 1, msg: str | None = None):
    with get_session() as s:
        retry_q = select(Link).where(Link.fetch_status == "needs_manual",
                                     Link.resolution_exhausted.is_(False))
        exh_q = select(Link).where(Link.resolution_exhausted.is_(True))
        retry_total = s.scalar(select(func.count()).select_from(retry_q.subquery()))
        exh_total = s.scalar(select(func.count()).select_from(exh_q.subquery()))

        active_q = exh_q if tab == "exhausted" else retry_q
        total = exh_total if tab == "exhausted" else retry_total
        pg = paging.paginate(total, page)
        items = s.scalars(
            active_q.order_by(Link.times_mentioned.desc(), Link.id)
            .offset(pg.offset).limit(pg.per_page)
        ).all()
        from app.web.items import item_views
        return TEMPLATES.TemplateResponse(
            request, "manual.html",
            {"items": items, "views": item_views(s, list(items)), "pg": pg, "tab": tab, "msg": msg,
             "retry_total": retry_total, "exh_total": exh_total},
        )


@app.post("/manual/retry")
def manual_retry():
    def waiting() -> int:
        with get_session() as s:
            return s.scalar(select(func.count()).select_from(Link).where(
                Link.fetch_status == "needs_manual", Link.resolution_exhausted.is_(False))) or 0

    def _job():
        with get_session() as s:
            return resolve_pending(s, limit=500, include_retryable=True)
    before = waiting()
    workers.run_exclusive(_job)  # serialized with the worker (no double-resolve)
    after = waiting()
    from app.web.nav import forget_counts
    forget_counts()
    msg = (f"Tried {before} again: {before - after} now have a song (they're in Review), {after} still need you."
           if before else "Nothing to try again.")
    return RedirectResponse(f"/manual?msg={quote(msg)}", status_code=303)


# --- History --------------------------------------------------------------

@app.get("/history", response_class=HTMLResponse)
def history(request: Request, page: int = 1):
    from datetime import date, timedelta
    from app.web.items import item_views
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
            day = g["ts"].date()
            if day != last:
                words = day.strftime("%a %d %b %Y").replace(" 0", " ")
                g["day"] = ("Today · " if day == today else
                            "Yesterday · " if day == today - timedelta(days=1) else "") + words
                last = day
        return TEMPLATES.TemplateResponse(request, "history.html",
                                          {"groups": page_groups, "pg": pg, "total": len(groups)})


# --- Rejected songs -------------------------------------------------------

@app.get("/rejected", response_class=HTMLResponse)
def rejected_page(request: Request, page: int = 1, msg: str | None = None,
                  tag: int | None = None):
    from app.db.models import SongRejectionTag
    with get_session() as s:
        rows_q = (
            select(Song, Link)
            .join(LinkSong, LinkSong.song_id == Song.id)
            .join(Link, Link.id == LinkSong.link_id)
            .where(Song.status == "rejected")
        )
        if tag:  # filter to one rejection tag
            rows_q = rows_q.join(SongRejectionTag, SongRejectionTag.song_id == Song.id) \
                           .where(SongRejectionTag.tag_id == tag)
        total = s.scalar(select(func.count()).select_from(rows_q.subquery()))
        pg = paging.paginate(total, page)
        rows = s.execute(
            rows_q.order_by(Song.id.desc()).offset(pg.offset).limit(pg.per_page)
        ).all()
        from app.web.items import item_views
        views = item_views(s, [lk for _, lk in rows])
        items = [{"song": sg, "link": lk, "v": views[lk.id], "tags": review.tags_for_song(s, sg.id)}
                 for sg, lk in rows]
        all_rejected = s.scalar(select(func.count()).select_from(Song).where(Song.status == "rejected")) or 0
        tag_counts = dict(s.execute(
            select(SongRejectionTag.tag_id, func.count()).join(Song, Song.id == SongRejectionTag.song_id)
            .where(Song.status == "rejected").group_by(SongRejectionTag.tag_id)).all())
        return TEMPLATES.TemplateResponse(request, "rejected.html",
                                          {"items": items, "pg": pg, "msg": msg, "all_rejected": all_rejected,
                                           "all_tags": review.list_tags(s), "tag_counts": tag_counts,
                                           "cur_tag": tag})


@app.post("/rejected/restore")
def rejected_restore(request: Request, song_id: int = Form(...), link_id: int | None = Form(default=None),
                     open_it: int = Form(default=0)):
    """`open_it` (Restore & review) jumps straight to the item instead of waiting for the
    picker to draw it. Plain Restore can be sent in the background (ui.js data-inline)."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        res = review.restore_song(s, song_id)
    if _inline(request) and not open_it:
        return JSONResponse({**res, "undo": {"url": "/rejected/undo-restore", "fields": {"song_id": song_id}}})
    if open_it and link_id:
        return RedirectResponse(f"/review?link_id={link_id}", status_code=303)
    return RedirectResponse("/rejected", status_code=303)


@app.post("/rejected/undo-restore")
def rejected_undo_restore(request: Request, song_id: int = Form(...)):
    from fastapi.responses import JSONResponse
    with get_session() as s:
        res = review.unrestore_song(s, song_id)
    return JSONResponse(res) if _inline(request) else RedirectResponse("/rejected", status_code=303)


@app.post("/rejected/redetect")
def rejected_redetect(song_id: int = Form(...)):
    from app.resolve import redetect
    with get_session() as s:
        res = redetect.redetect(s, song_id)
    if res.get("ok"):
        msg = f"Re-detected via {res['method']}: {res['created']} new candidate(s) — they'll appear in Review after matching."
    else:
        msg = f"Re-detect: {res.get('error', 'failed')}."
    return RedirectResponse(f"/rejected?msg={quote(msg)}", status_code=303)


@app.get("/bins", response_class=HTMLResponse)
def bins_page(request: Request, tab: str = "do_later", page: int = 1):
    kind = "rabbit_hole" if tab == "rabbit_hole" else "do_later"
    with get_session() as s:
        def count(k):
            return s.scalar(select(func.count()).select_from(Bin).where(
                Bin.kind == k, Bin.status == "open")) or 0
        do_later_total, rabbit_total = count("do_later"), count("rabbit_hole")
        total = rabbit_total if kind == "rabbit_hole" else do_later_total
        pg = paging.paginate(total, page)
        rows = s.execute(
            select(Bin, Link).join(Link, Link.id == Bin.link_id)
            .where(Bin.kind == kind, Bin.status == "open")
            .order_by(Bin.priority.desc(), Bin.id.desc()).offset(pg.offset).limit(pg.per_page)
        ).all()
        from app.web.items import item_views
        views = item_views(s, [lk for _, lk in rows])
        items = [{"bin": b, "link": lk, "v": views[lk.id]} for b, lk in rows]
        return TEMPLATES.TemplateResponse(request, "bins.html", {
            "items": items, "pg": pg, "tab": kind,
            "do_later_total": do_later_total, "rabbit_total": rabbit_total})


def _inline(request: Request) -> bool:
    """True when a page sent the form in the background (ui.js data-inline, D44): answer with
    JSON for that one row instead of a 303 back to the page."""
    return request.headers.get("x-requested-with") == "fetch"


@app.post("/bins/remove")
def bins_remove(request: Request, bin_id: int = Form(...), tab: str = Form(default="do_later")):
    from fastapi.responses import JSONResponse
    from app.web.nav import forget_counts
    with get_session() as s:
        res = review.remove_from_bin(s, bin_id)
    forget_counts()
    if _inline(request):
        return JSONResponse({**res, "undo": {"url": "/bins/undo-remove", "fields": {"bin_id": bin_id}}})
    return RedirectResponse(f"/bins?tab={tab}", status_code=303)


@app.post("/bins/undo-remove")
def bins_undo_remove(request: Request, bin_id: int = Form(...)):
    from fastapi.responses import JSONResponse
    from app.web.nav import forget_counts
    with get_session() as s:
        res = review.undo_bin_remove(s, bin_id)
    forget_counts()
    return JSONResponse(res) if _inline(request) else RedirectResponse("/bins", status_code=303)


@app.get("/multisong", response_class=HTMLResponse)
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


@app.get("/multisong/progress")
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


@app.get("/multisong/{run_id}", response_class=HTMLResponse)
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
        embed = review.embed_for_link(link)
        from app.web import runs as runview
        from app.web.items import item_views
        media = _config_static.MULTISONG_DIR / str(run.id) / "media.mp3"
        return TEMPLATES.TemplateResponse(request, "multisong_debug.html", {
            "run": run, "link": link, "embed": embed, "v": item_views(s, [link])[link.id],
            "status": runview.status_of(run.status, run.summary), "summary": runview.short_summary(run.summary),
            "found": runview.found_songs(songs, result, held=runview.status_of(run.status, run.summary)[0] == "Held back"), "reasoning": result.get("reasoning"),
            "steps": runview.steps(trace), "media": media.exists()})


@app.get("/multisong/{run_id}/timeline")
def multisong_timeline(run_id: int):
    """The whole-video waveform of a run's kept audio, for the timeline in its Shazam step
    (computed once, then cached next to the audio)."""
    from fastapi.responses import JSONResponse
    from app.multisong.detector import service as det_service
    wave = det_service.file_waveform(_config_static.MULTISONG_DIR / str(run_id) / "media.mp3")
    return JSONResponse(wave or {"error": "This run's audio wasn't kept."}, status_code=200 if wave else 404)


@app.post("/multisong/run")
def multisong_run(link_id: int = Form(...)):
    from app.multisong import pipeline
    pipeline.start(link_id)  # background thread; returns immediately
    return RedirectResponse("/multisong", status_code=303)


@app.post("/review/find-all")
def review_find_all(link_id: int = Form(...), source_id: int | None = Form(default=None)):
    """Run the pipeline on the item in front of you. It keeps the current detection and only
    adds songs, so moving on and coming back later loses nothing."""
    from app.multisong import pipeline
    pipeline.start(link_id)
    msg = "Looking for all the songs in that video. See Multi-song for progress; the item comes back with whatever it finds."
    return RedirectResponse(_with_params(_review_url(source_id), msg=msg), status_code=303)


@app.post("/multisong/revert")
def multisong_revert(link_id: int = Form(...)):
    from app.multisong import pipeline
    pipeline.revert_to_rejected(link_id)
    return RedirectResponse("/rejected", status_code=303)


# --- Training -------------------------------------------------------------

_train_job: dict = {"proc": None, "name": None, "log": None}


def _train_job_state() -> dict:
    proc, path = _train_job["proc"], _train_job["log"]
    tail = ""
    if path and path.exists():
        tail = "".join(path.read_text(encoding="utf-8", errors="replace").splitlines(True)[-14:])
    active = proc is not None and proc.poll() is None
    return {"active": active, "name": _train_job["name"], "tail": tail, "started": _train_job.get("started"),
            "ok": proc is not None and proc.poll() == 0}


@app.get("/train", response_class=HTMLResponse)
def train_page(request: Request, msg: str | None = None, done: str | None = None):
    """`done` = ok / fail: how the training that just ended went (pages/train.js comes back here)."""
    from app.db.models import DetectorScore
    from app.multisong.detector import gaps as det_gaps, model as det_model, screener, service as det_service
    metrics = None
    path = det_model.MODEL_DIR / "metrics.json"
    if det_model.available() and path.exists():
        metrics = json.loads(path.read_text(encoding="utf-8"))
    gap_metrics = None
    if det_gaps.METRICS.exists():
        gap_metrics = json.loads(det_gaps.METRICS.read_text(encoding="utf-8"))
    with get_session() as s:
        scored = s.scalar(select(func.count()).select_from(DetectorScore)
                          .where(DetectorScore.status == "scored")) or 0
        flagged = s.scalar(select(func.count()).select_from(DetectorScore)
                           .where(DetectorScore.is_multi.is_(True))) or 0
        from sqlalchemy import exists as _exists
        waiting = s.scalar(select(func.count()).select_from(Link).where(
            *screener._reviewable(), ~_exists().where(DetectorScore.link_id == Link.id))) or 0
        labels = det_service.label_counts(s)
    can_train = (Path(__file__).parent.parent / ".venv-train" / "Scripts" / "python.exe").exists()
    return TEMPLATES.TemplateResponse(request, "train.html", {
        "metrics": metrics, "scored": scored, "flagged": flagged, "waiting": waiting,
        "labels": labels, "msg": msg, "done": done, "can_train": can_train, "job": _train_job_state(),
        "gap_metrics": gap_metrics,
        "gap_min": {"videos": det_gaps.GAP_MIN_VIDEOS, "seconds": det_gaps.GAP_MIN_SECONDS}})


def _start_training(name: str, script: str) -> None:
    """Training runs as its own process (GPU, separate venv), so even a hard crash in it can't
    take the app down (B19), and the current model stays live until the new one is ready."""
    import subprocess
    root = Path(__file__).parent.parent
    py = root / ".venv-train" / "Scripts" / "python.exe"
    if not py.exists() or _train_job_state()["active"]:
        return
    log_path = _config_static.DATA_DIR / "detector" / "train.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    out = open(log_path, "w", encoding="utf-8")
    env = {**__import__("os").environ, "PYTHONIOENCODING": "utf-8"}
    from datetime import datetime as _dt
    _train_job.update(name=name, log=log_path, started=_dt.now().strftime("%H:%M"), proc=subprocess.Popen(
        [str(py), script], cwd=str(root), stdout=out,
        stderr=subprocess.STDOUT, env=env, creationflags=subprocess.CREATE_NO_WINDOW))
    _log().info("%s started", name)


@app.post("/train/retrain")
def train_retrain():
    _start_training("Retraining the detector", "scripts/detector_train.py")
    return RedirectResponse("/train", status_code=303)


@app.post("/train/retrain-gaps")
def train_retrain_gaps():
    _start_training("Training the gap model", "scripts/gap_train.py")
    return RedirectResponse("/train", status_code=303)


@app.get("/train/job-progress")
def train_job_progress():
    from fastapi.responses import JSONResponse
    return JSONResponse(_train_job_state())


@app.get("/train/multisong", response_class=HTMLResponse)
def train_label_page(request: Request, link_id: int | None = None, order: str | None = None,
                     prev: int | None = None):
    from app.multisong.detector import service as det_service
    with get_session() as s:
        f = det_service.LabelFilter.from_json(get_setting(s, "label_filters", ""))
        if order in ("multi", "unsure"):  # old links: the two original orders
            f.sort = "known" if order == "multi" else "unsure"
        queue = det_service.label_queue(s, f)
        link = s.get(Link, link_id) if link_id else next((x for x in (s.get(Link, i) for i in queue) if x), None)
        meta = json.loads(link.metadata_json) if link and link.metadata_json else {}
        in_do_later = bool(link and s.scalar(select(Bin.id).where(
            Bin.link_id == link.id, Bin.kind == "do_later", Bin.status == "open")))
        return TEMPLATES.TemplateResponse(request, "train_label.html", {
            "link": link, "labels": det_service.label_counts(s), "prev": prev,
            "f": f, "matching": len(queue), "filter_words": f.describe(),
            "sorts": det_service.SORTS, "states": det_service.STATES, "talks": det_service.TALK,
            "guesses": det_service.GUESS, "saved": det_service.saved_label(s, link.id) if link else None,
            "meta_title": (meta.get("title") or "") if meta else "", "in_do_later": in_do_later,
            "skip_after": get_setting(s, "label_skip_after", "10")})


@app.post("/train/multisong/filters")
async def train_label_filters(request: Request):
    """Save the labelling queue's filters and order (a setting, so the page keeps them)."""
    from app.multisong.detector import service as det_service
    form = await request.form()
    f = det_service.LabelFilter() if form.get("reset") else det_service.LabelFilter.from_params(form)
    with get_session() as s:
        set_setting(s, "label_filters", f.to_json())
    return RedirectResponse("/train/multisong", status_code=303)


@app.post("/train/multisong/{link_id}/do-later")
def train_label_do_later(link_id: int):
    """File the item being labelled into the Do-later bin. JSON (not a 303) because a page
    reload would throw away the sections marked so far; no snooze, it isn't a review skip."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        return JSONResponse(review.bin_item(s, link_id=link_id, kind="do_later", toggle=False))


@app.get("/train/multisong/{link_id}/data")
def train_label_data(link_id: int):
    from fastapi.responses import JSONResponse
    from app.multisong.detector import service as det_service
    with get_session() as s:
        return JSONResponse(det_service.label_page_data(s, link_id))


@app.post("/train/multisong/label")
def train_label_save(link_id: int = Form(...), label: str = Form(...), sections: str = Form(default=""),
                     duration: float = Form(default=0.0)):
    from app.multisong.detector import service as det_service
    if label == "skip":
        with get_session() as s:
            det_service.skip_for_now(s, link_id)
    if label in ("multi", "single", "unsure", "sections"):
        marked = det_service.parse_sections(sections) if label == "sections" else []
        # "Save the songs" with nothing marked says nothing, so it isn't saved.
        if label != "sections" or marked:
            with get_session() as s:
                det_service.save_label(s, link_id, label, marked, duration)
    return RedirectResponse(f"/train/multisong?prev={link_id}", status_code=303)


@app.get("/llm", response_class=HTMLResponse)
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


@app.get("/tags", response_class=HTMLResponse)
def tags_page(request: Request, msg: str | None = None, err: str | None = None):
    """Two kinds of tags (D43): reject tags (why a detection was wrong, on the song) and item
    tags (a general label on the item)."""
    with get_session() as s:
        kinds = [{"kind": k, "tags": review.list_tags(s, k), "used": review.tag_use_counts(s, k)}
                 for k in ("reject", "item")]
        return TEMPLATES.TemplateResponse(request, "tags.html", {"kinds": kinds, "msg": msg, "err": err})


def _tag_answer(request: Request, res: dict, ok_msg: str):
    """Fetch callers get the result as JSON; a plain form goes back to /tags with a message."""
    from fastapi.responses import JSONResponse
    if _inline(request):
        return JSONResponse(res, status_code=200 if res.get("ok") or res.get("id") else 400)
    if res.get("ok"):
        return RedirectResponse(f"/tags?msg={quote(ok_msg)}", status_code=303)
    err = {"exists": "A tag with that name already exists.", "empty name": "Give the tag a name."}.get(
        res.get("error", ""), res.get("error", "That didn't work."))
    return RedirectResponse(f"/tags?err={quote(err)}", status_code=303)


@app.post("/tags/create")
def tags_create(request: Request, name: str = Form(...), description: str = Form(default=""),
                kind: str = Form(default="reject")):
    with get_session() as s:
        res = review.create_tag(s, name, description, kind)
    return _tag_answer(request, res, f"Added the tag \"{name.strip()}\".")


@app.post("/tags/create-json")
def tags_create_json(name: str = Form(...), description: str = Form(default=""),
                     kind: str = Form(default="reject")):
    """Create a tag and return it as JSON — lets review mode add a tag inline (via
    fetch) without navigating away and losing the drawn item."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        res = review.create_tag(s, name, description, kind)
    # 'exists' still returns the tag's id/name, so the UI can just select it.
    ok = res.get("id") is not None
    return JSONResponse({"ok": ok, "id": res.get("id"), "name": res.get("name"),
                         "existed": res.get("error") == "exists"},
                        status_code=200 if ok else 400)


@app.post("/tags/edit")
def tags_edit(request: Request, tag_id: int = Form(...), name: str = Form(...),
              description: str = Form(default=""), kind: str = Form(default="reject")):
    with get_session() as s:
        res = review.update_tag(s, tag_id, name, description, kind)
    return _tag_answer(request, res, "Saved.")


@app.post("/tags/delete")
def tags_delete(request: Request, tag_id: int = Form(...), kind: str = Form(default="reject")):
    with get_session() as s:
        res = review.delete_tag(s, tag_id, kind)
    return _tag_answer(request, res, "Deleted the tag.")


@app.post("/items/tag")
def item_tag(request: Request, link_id: int = Form(...), tag_id: int | None = Form(default=None),
             name: str = Form(default=""), remove: int = Form(default=0)):
    """Put an item tag on an item (by id, or by name: a new name creates the tag), or take
    one off (remove=1). Used from Review without a reload; answers the item's tags."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        if tag_id is None and name.strip():
            made = review.create_tag(s, name, None, "item")
            tag_id = made.get("id")
        if tag_id is None:
            res = {"ok": False, "error": "Give the tag a name."}
        else:
            res = (review.untag_link if remove else review.tag_link)(s, link_id, tag_id)
        s.flush()
        res["tags"] = [{"id": t.id, "name": t.name} for t in review.tags_for_link(s, link_id)]
    if _inline(request):
        return JSONResponse(res, status_code=200 if res.get("ok") else 400)
    return RedirectResponse(f"/review?link_id={link_id}", status_code=303)


@app.get("/preferences", response_class=HTMLResponse)
def preferences_page(request: Request):
    """How the app looks (light/dark, theme, your own colours) and behaves for you (review
    picking, snoozing, labelling, the Dashboard chart). Everything saves as it changes."""
    from app.web.nav import CUSTOM_KEYS
    keys = ["already_in_behavior", "picker_stepdown", "pick_dup_bonus", "pick_already_in_factor",
            "skip_delay_mode", "skip_delay_value", "label_skip_after", "others_mode",
            "others_threshold", "others_coverage", "others_buffer"]
    with get_session() as s:
        vals = {k: get_setting(s, k, _config_static.DEFAULT_SETTINGS.get(k, "")) for k in keys}
    return TEMPLATES.TemplateResponse(request, "preferences.html", {"v": vals, "colour_keys": CUSTOM_KEYS})


@app.post("/settings/set")
def settings_set(request: Request, key: str = Form(...), value: str = Form(default="")):
    """Save one setting (Preferences and Setup save each as it changes). Picking a colour theme
    also drops your own colours, so the theme shows as it is (Preferences says so)."""
    from fastapi.responses import JSONResponse
    from app import settings_spec
    with get_session() as s:
        res = settings_spec.save(s, key, value)
        if res.get("ok") and key == "ui_theme":
            set_setting(s, "ui_custom_colours", "{}")
    if _inline(request):
        return JSONResponse(res, status_code=200 if res["ok"] else 400)
    back = request.headers.get("referer") or "/preferences"
    return RedirectResponse(back if back.startswith(str(request.base_url)) else "/preferences", status_code=303)


@app.post("/preferences/colour")
def preferences_colour(request: Request, key: str = Form(...), mode: str = Form(...), value: str = Form(default="")):
    """Your own colour for one theme variable in one mode; an empty value puts the theme's back."""
    from fastapi.responses import JSONResponse
    from app.web.nav import CUSTOM_KEYS, _is_colour, custom_colours
    if key not in CUSTOM_KEYS or mode not in ("light", "dark") or (value and not _is_colour(value)):
        return JSONResponse({"ok": False, "error": "That isn't a colour this page can set."}, status_code=400)
    with get_session() as s:
        cols = custom_colours(get_setting(s, "ui_custom_colours", "{}"))
        if value:
            cols[mode][key] = value
        else:
            cols[mode].pop(key, None)
        set_setting(s, "ui_custom_colours", json.dumps(cols))
    return JSONResponse({"ok": True, "custom": cols})


@app.get("/ignored", response_class=HTMLResponse)
def ignored_page(request: Request, page: int = 1):
    with get_session() as s:
        total = s.scalar(select(func.count()).select_from(Link).where(Link.fetch_status == "ignored"))
        pg = paging.paginate(total, page)
        items = s.scalars(
            select(Link).where(Link.fetch_status == "ignored")
            .order_by(Link.times_mentioned.desc(), Link.id).offset(pg.offset).limit(pg.per_page)
        ).all()
        from app.web.items import item_views
        return TEMPLATES.TemplateResponse(request, "ignored.html", {
            "items": items, "views": item_views(s, list(items)), "pg": pg})


@app.post("/ignored/restore")
def ignored_restore(request: Request, link_id: int = Form(...)):
    from fastapi.responses import JSONResponse
    with get_session() as s:
        res = review.restore_link(s, link_id)
    if _inline(request):
        return JSONResponse({**res, "undo": {"url": "/ignored/undo-restore", "fields": {"link_id": link_id}}})
    return RedirectResponse("/ignored", status_code=303)


@app.post("/ignored/undo-restore")
def ignored_undo_restore(request: Request, link_id: int = Form(...)):
    from fastapi.responses import JSONResponse
    with get_session() as s:
        res = review.ignore_link(s, link_id)
    return JSONResponse(res) if _inline(request) else RedirectResponse("/ignored", status_code=303)


# --- Setup ----------------------------------------------------------------

@app.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request, msg: str | None = None):
    with get_session() as s:
        # Exclude the "Liked Music" stand-in — it's an internal target for the ♥ Like
        # action, not a syncable/selectable playlist.
        playlists = s.scalars(select(Playlist).where(
            Playlist.ytmusic_playlist_id != review._LIKED_MUSIC_PID)).all()
        selected_count = sum(1 for p in playlists if p.is_selected)
        settings_keys = ["ig_strategy", "auto_add_enabled", "auto_add_threshold",
                         "llm_mode", "llm_difficulty_threshold",
                         "picker_stepdown", "pick_dup_bonus", "pick_already_in_factor",
                         "others_mode", "others_threshold", "others_coverage", "others_buffer",
                         "already_in_behavior",
                         "dedup_match_mode",
                         "skip_delay_mode", "skip_delay_value", "label_skip_after", "llm_local_model",
                         "ms_ocr_fps", "ms_ocr_max_frames", "ms_shazam_windows",
                         "ms_shazam_mode", "ms_gap_skip", "ms_screen_enabled", "ms_screen_gap_s",
                         "ms_auto_run", "ms_auto_daily_limit", "ms_auto_min_hit_rate"]
        ms_defaults = {"ms_ocr_fps": "1.0", "ms_ocr_max_frames": "80",
                       "ms_shazam_windows": "[[10, 5]]", "picker_stepdown": "0.5",
                       "pick_dup_bonus": "1.0", "pick_already_in_factor": "0.5",
                       "others_mode": "threshold", "others_threshold": "0.01",
                       "others_coverage": "0.5", "others_buffer": "0.1",
                       "ms_shazam_mode": "smart", "ms_gap_skip": "true", "ms_screen_enabled": "true",
                       "ms_screen_gap_s": "30", "ms_auto_run": "true", "ms_auto_daily_limit": "10",
                       "ms_auto_min_hit_rate": "0.1"}
        settings = {k: (get_setting(s, k) or ms_defaults.get(k)) for k in settings_keys}
        from app.multisong import pipeline as _msp
        ms_windows = _msp._shazam_pairs(s)  # [(window, stride), ...] for the UI
        from app.db.models import RawMention as _RM
        sources_info = [
            {"src": sf,
             "mentions": s.scalar(select(func.count()).select_from(_RM)
                                  .where(_RM.source_file_id == sf.id)) or 0}
            for sf in s.scalars(select(SourceFile).order_by(SourceFile.id)).all()
        ]
        from app import config as _cfg
        ig_ready = _cfg.IG_COOKIES_PATH.exists()
        ig_pending = s.scalar(select(func.count()).select_from(Link).where(
            Link.kind.in_(["ig_reel", "ig_post"]), Link.fetch_status == "pending"))
        from app.llm import api_anthropic, local_ollama
        # Non-blocking (see /llm note): keep the Setup page from waiting on a dead Ollama.
        llm_status = {"ollama": local_ollama.available_cached(), "api": api_anthropic.available()}
        return TEMPLATES.TemplateResponse(
            request, "setup.html",
            {"playlists": playlists, "msg": msg, "selected_count": selected_count,
             "refreshing": workers.status().get("refreshing", False),
             "ytm_configured": client.is_configured(),
             "ig_ready": ig_ready, "ig_pending": ig_pending, "llm_status": llm_status,
             "auth": client.backend_status(), "settings": settings,
             "ms_windows": ms_windows, "sources_info": sources_info,
             "ytm_health": client.connection_health()},
        )


@app.post("/setup/llm-test")
def setup_llm_test():
    from app.llm.resolver import llm_resolve
    with get_session() as s:
        mode = get_setting(s, "llm_mode", "pure_only")
        if mode == "pure_only":
            msg = "LLM mode is 'pure_only' — set it to local/api/auto in Settings to use the LLM."
        else:
            if mode in ("local", "auto"):
                from app.llm import local_ollama
                local_ollama.ensure_running()
            res = llm_resolve(s, "clean_query",
                              {"text": "300 memes in one song"}, difficulty=0.6)
            msg = f"LLM test ({mode}): {res}" if res else f"LLM test ({mode}) returned nothing — check Ollama/API."
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@app.get("/setup/ig-progress")
def ig_progress():
    from fastapi.responses import JSONResponse
    kinds = ["ig_reel", "ig_post"]
    with get_session() as s:
        def c(st):
            return s.scalar(select(func.count()).select_from(Link).where(
                Link.kind.in_(kinds), Link.fetch_status == st)) or 0
        pending, fetched = c("pending"), c("fetched")
        manual, failed = c("needs_manual"), c("failed")
        shazam = s.scalar(select(func.count()).select_from(Song).where(Song.resolution_method == "shazam")) or 0
        caption = s.scalar(select(func.count()).select_from(Song).where(Song.resolution_method == "ig_caption")) or 0
    total = pending + fetched + manual + failed
    return JSONResponse({"total": total, "pending": pending, "fetched": fetched,
                         "manual": manual, "failed": failed,
                         "by_shazam": shazam, "by_caption": caption,
                         "processed": total - pending})


@app.get("/setup/match-progress")
def match_progress():
    from fastapi.responses import JSONResponse
    with get_session() as s:
        matched = s.scalar(select(func.count()).select_from(Song).where(
            Song.status == "resolved", Song.ytmusic_video_id.is_not(None))) or 0
        pending = s.scalar(select(func.count()).select_from(Song).where(
            Song.status == "resolved", Song.ytmusic_video_id.is_(None))) or 0
        failed = s.scalar(select(func.count()).select_from(Song).where(
            Song.status == "unmatched")) or 0
    return JSONResponse({"total": matched + pending + failed, "matched": matched,
                         "pending": pending, "failed": failed})


@app.post("/setup/rematch")
def setup_rematch():
    """Re-match ALL undecided songs to proper YouTube Music versions (clears their
    videoId so the worker re-resolves them via YT Music search)."""
    with get_session() as s:
        from app.ytmusic import match
        n = match.rematch_undecided(s)
    return RedirectResponse(f"/setup?msg={quote(f'{n} songs queued for re-matching to YT Music versions.')}", status_code=303)


@app.post("/setup/retry-unmatched")
def setup_retry_unmatched():
    """Retry only the songs that failed to match (status 'unmatched')."""
    with get_session() as s:
        from app.ytmusic import match
        n = match.retry_unmatched(s)
    return RedirectResponse(f"/setup?msg={quote(f'{n} failed songs queued to retry matching.')}", status_code=303)


@app.post("/setup/reprocess-instagram")
def reprocess_instagram():
    """Reset Instagram reels/posts that couldn't be auto-resolved back to pending so
    the worker re-runs them with the fingerprint+caption strategy."""
    with get_session() as s:
        from sqlalchemy import update
        s.execute(
            update(Link)
            .where(Link.kind.in_(["ig_reel", "ig_post"]),
                   Link.fetch_status.in_(["needs_manual", "failed"]),
                   Link.resolution_exhausted.is_(False))
            .values(fetch_status="pending", max_effort_tried=-1)
        )
    return RedirectResponse(f"/setup?msg={quote('Instagram reels queued for processing.')}", status_code=303)


@app.get("/setup/cache-progress")
def setup_cache_progress():
    from fastapi.responses import JSONResponse
    return JSONResponse(workers.cache_progress())


@app.post("/setup/auth-mode")
def setup_auth_mode(ytm_auth_mode: str = Form(...)):
    with get_session() as s:
        set_setting(s, "ytm_auth_mode", ytm_auth_mode)
    client.reset_client()
    return RedirectResponse(f"/setup?msg={quote('Auth mode set to ' + ytm_auth_mode)}", status_code=303)


@app.post("/setup/sync-playlists")
def setup_sync():
    with get_session() as s:
        try:
            n = client.sync_library_playlists(s)
            msg = (f"Synced {n} playlists. Note: this only updates the playlist list — "
                   "use “Refresh playlist caches” below to pull their tracks for duplicate detection.")
        except Exception:
            msg = "Sync failed — check the YouTube Music connection in Auth method."
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@app.post("/setup/refresh-caches")
def setup_refresh_caches():
    """Re-pull selected playlists' tracks into the cache + re-flag duplicates,
    in the background (shows the cache-progress bar). Use after adding songs to a
    playlist outside the app, or if a duplicate isn't being detected."""
    if client.is_configured():
        workers.refresh_selected_async()
        msg = "Refreshing playlist track caches + re-checking duplicates in the background…"
    else:
        msg = "Connect YouTube Music first (Auth method)."
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@app.post("/setup/stop-server")
def setup_stop_server():
    """Shut the app down (since it now runs windowless via the launcher, there's no
    terminal to Ctrl+C). Exits the process shortly after this response is sent."""
    import os
    import threading

    def _shutdown():
        import time
        time.sleep(0.6)  # let the HTTP response flush first
        os._exit(0)

    threading.Thread(target=_shutdown, daemon=True).start()
    return HTMLResponse(
        "<html><body style='font-family:system-ui;background:#14151a;color:#e8e8ee;"
        "padding:40px'><h2>🛑 Music Backlog Adder is shutting down…</h2>"
        "<p>You can close this tab. To start it again, run "
        "<b>Start Music Backlog Adder</b>.</p></body></html>"
    )


@app.post("/setup/oauth/start")
def setup_oauth_start():
    """Begin in-app Google re-authentication (device flow). Returns the URL + code."""
    from fastapi.responses import JSONResponse
    from app.ytmusic import oauth_setup
    try:
        return JSONResponse(oauth_setup.start())
    except Exception as e:
        return JSONResponse({"error": str(e)[:200]}, status_code=400)


@app.get("/setup/oauth/poll")
def setup_oauth_poll():
    """Poll whether the user approved the device flow; writes the token when done."""
    from fastapi.responses import JSONResponse
    from app.ytmusic import oauth_setup
    return JSONResponse(oauth_setup.poll())


@app.post("/setup/source/update")
async def source_update(source_id: int = Form(...), file: UploadFile = File(...)):
    """Replace an existing source with a newer version (a superset) and re-import.
    Re-import is idempotent (id-based content hash), so only genuinely new lines add
    new items; the background worker then resolves them."""
    import os
    from app.ingest.runner import _resolve_path, import_source
    content = await file.read()
    with get_session() as s:
        src = s.get(SourceFile, source_id)
        if not src:
            return RedirectResponse(f"/setup?msg={quote('Source not found.')}", status_code=303)
        dest = _resolve_path(src.path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(content)
        res = import_source(s, src)
        s.commit()
        name = src.name
    _log().info("source update '%s': +%d mentions, +%d links (file %d bytes)",
                name, res["new_mentions"], res["new_links"], len(content))
    workers.kick()
    msg = (f"Updated “{name}”: +{res['new_mentions']} new items "
           f"({res['new_links']} new unique). Resolving in the background.")
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@app.post("/setup/source/add")
async def source_add(name: str = Form(...), kind: str = Form(...), file: UploadFile = File(...)):
    """Add a NEW source file: save it into data/sources/, register it, and import."""
    import os
    from app import config as _cfg
    from app.ingest.runner import PARSERS, import_source
    if kind not in PARSERS:
        return RedirectResponse(f"/setup?msg={quote('Unknown source type.')}", status_code=303)
    content = await file.read()
    fname = os.path.basename(file.filename or "") or f"{name}.txt"
    _cfg.SOURCES_DIR.mkdir(parents=True, exist_ok=True)
    dest = _cfg.SOURCES_DIR / fname
    i = 1
    while dest.exists():
        stem, ext = os.path.splitext(fname)
        dest = _cfg.SOURCES_DIR / f"{stem} ({i}){ext}"
        i += 1
    dest.write_bytes(content)
    rel = os.path.relpath(str(dest), _cfg.ROOT).replace("\\", "/")
    with get_session() as s:
        src = SourceFile(name=name.strip() or fname, kind=kind, path=rel)
        s.add(src)
        s.flush()
        res = import_source(s, src)
        s.commit()
    workers.kick()
    msg = (f"Added “{name}”: {res['new_mentions']} items "
           f"({res['new_links']} new unique). Resolving in the background.")
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@app.post("/setup/verify-added")
def setup_verify_added():
    """Re-pull the playlists, then check every 'added' song is REALLY in its playlist;
    revert phantom adds (e.g. made while disconnected) so they return to review."""
    if client.is_configured():
        workers.refresh_selected_async(verify=True)
        msg = ("Re-pulling playlists and verifying your added songs in the background — "
               "phantom adds (marked added but not actually in the playlist) will be sent "
               "back to review.")
    else:
        msg = "Connect YouTube Music first (Auth method)."
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@app.post("/setup/select-playlists")
def setup_select(selected: list[int] = Form(default=[])):
    with get_session() as s:
        chosen = set(selected)
        for pl in s.scalars(select(Playlist)).all():
            pl.is_selected = pl.id in chosen
    # Heavy work (caching thousands of tracks + bootstrap) runs in the background
    # so this request returns immediately.
    if client.is_configured():
        workers.refresh_selected_async()
    msg = "Saved. Refreshing playlist caches + learning in the background…"
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@app.post("/setup/settings")
def setup_settings(request: Request,
                   ig_strategy: str = Form(...), auto_add_enabled: str = Form(...),
                   auto_add_threshold: str = Form(...), llm_mode: str = Form(...),
                   llm_difficulty_threshold: str = Form(...),
                   picker_stepdown: str = Form(...),
                   pick_dup_bonus: str = Form(default="1.0"),
                   pick_already_in_factor: str = Form(default="0.5"),
                   others_mode: str = Form(default="threshold"),
                   others_threshold: str = Form(default="0.01"),
                   others_coverage: str = Form(default="0.5"),
                   others_buffer: str = Form(default="0.1"),
                   already_in_behavior: str = Form(...),
                   skip_delay_mode: str = Form(...), skip_delay_value: str = Form(...),
                   label_skip_after: str = Form(default="10"),
                   llm_local_model: str = Form(default="qwen2.5:3b"),
                   dedup_match_mode: str = Form(default="videoid"),
                   ms_ocr_fps: str = Form(default="1.0"),
                   ms_ocr_max_frames: str = Form(default="80"),
                   ms_shazam_mode: str = Form(default="smart"),
                   ms_gap_skip: str = Form(default="true"),
                   ms_screen_enabled: str = Form(default="true"),
                   ms_screen_gap_s: str = Form(default="30"),
                   ms_auto_run: str = Form(default="true"),
                   ms_auto_daily_limit: str = Form(default="10"),
                   ms_auto_min_hit_rate: str = Form(default="0.1"),
                   ms_win: list[str] = Form(default=[]),
                   ms_stride: list[str] = Form(default=[])):
    # Build the Shazam window/stride passes from the repeatable rows.
    pairs = []
    for w, st in zip(ms_win, ms_stride):
        try:
            wi, si = int(float(w)), int(float(st))
        except (TypeError, ValueError):
            continue
        if wi > 0 and si > 0:
            pairs.append([wi, si])
    ms_shazam_windows = json.dumps(pairs or [[10, 5]])
    with get_session() as s:
        for k, v in {
            "ig_strategy": ig_strategy, "auto_add_enabled": auto_add_enabled,
            "auto_add_threshold": auto_add_threshold, "llm_mode": llm_mode,
            "llm_difficulty_threshold": llm_difficulty_threshold,
            "picker_stepdown": picker_stepdown,
            "pick_dup_bonus": pick_dup_bonus,
            "pick_already_in_factor": pick_already_in_factor,
            "others_mode": others_mode,
            "others_threshold": others_threshold,
            "others_coverage": others_coverage,
            "others_buffer": others_buffer,
            "already_in_behavior": already_in_behavior,
            "skip_delay_mode": skip_delay_mode, "skip_delay_value": skip_delay_value,
            "label_skip_after": label_skip_after,
            "llm_local_model": llm_local_model, "dedup_match_mode": dedup_match_mode,
            "ms_ocr_fps": ms_ocr_fps, "ms_ocr_max_frames": ms_ocr_max_frames,
            "ms_shazam_windows": ms_shazam_windows,
            "ms_shazam_mode": ms_shazam_mode, "ms_gap_skip": ms_gap_skip, "ms_screen_enabled": ms_screen_enabled,
            "ms_screen_gap_s": ms_screen_gap_s, "ms_auto_run": ms_auto_run,
            "ms_auto_daily_limit": ms_auto_daily_limit, "ms_auto_min_hit_rate": ms_auto_min_hit_rate,
        }.items():
            set_setting(s, k, v)
    return RedirectResponse("/setup", status_code=303)
