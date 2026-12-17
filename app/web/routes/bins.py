"""The bins: Manual bin, Rejected, Do later / Rabbit hole, Ignored. (Split out of app/main.py, D46.)"""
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



# --- Manual bin -----------------------------------------------------------

@router.get("/manual", response_class=HTMLResponse)
def manual_bin(request: Request, tab: str = "retryable", page: int = 1, msg: str | None = None):
    with get_session() as s:
        retry_q = select(Link).where(Link.fetch_status == "needs_manual",
                                     Link.resolution_exhausted.is_(False))
        exh_q = select(Link).where(Link.resolution_exhausted.is_(True))
        # Links the app couldn't open at all. Review's "Manual bin" includes them, so they get a tab
        # here too; otherwise "Review these N" counted items this page never showed.
        failed_q = select(Link).where(Link.fetch_status == "failed", Link.resolution_exhausted.is_(False))
        retry_total = s.scalar(select(func.count()).select_from(retry_q.subquery()))
        exh_total = s.scalar(select(func.count()).select_from(exh_q.subquery()))
        failed_total = s.scalar(select(func.count()).select_from(failed_q.subquery()))

        active_q, total = {"exhausted": (exh_q, exh_total), "failed": (failed_q, failed_total)}.get(tab, (retry_q, retry_total))
        pg = paging.paginate(total, page)
        items = s.scalars(
            active_q.order_by(Link.times_mentioned.desc(), Link.id)
            .offset(pg.offset).limit(pg.per_page)
        ).all()
        from app.web.items import item_views
        return TEMPLATES.TemplateResponse(
            request, "manual.html",
            {"review_n": review_pool.count(s, review_pool.parse("bin=" + ("manual"))), "items": items, "views": item_views(s, list(items)), "pg": pg, "tab": tab, "msg": msg,
             "retry_total": retry_total, "exh_total": exh_total, "failed_total": failed_total},
        )


@router.post("/manual/retry")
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


# --- Rejected songs -------------------------------------------------------

@router.get("/rejected", response_class=HTMLResponse)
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


@router.post("/rejected/restore")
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


@router.post("/rejected/undo-restore")
def rejected_undo_restore(request: Request, song_id: int = Form(...)):
    from fastapi.responses import JSONResponse
    with get_session() as s:
        res = review.unrestore_song(s, song_id)
    return JSONResponse(res) if _inline(request) else RedirectResponse("/rejected", status_code=303)


@router.post("/rejected/redetect")
def rejected_redetect(song_id: int = Form(...)):
    from app.resolve import redetect
    with get_session() as s:
        res = redetect.redetect(s, song_id)
    if res.get("ok"):
        msg = f"Re-detected via {res['method']}: {res['created']} new candidate(s) — they'll appear in Review after matching."
    else:
        msg = f"Re-detect: {res.get('error', 'failed')}."
    return RedirectResponse(f"/rejected?msg={quote(msg)}", status_code=303)


@router.post("/bins/restore-review")
def bins_restore_review(link_id: int = Form(...)):
    """Do later's "Restore & review": every guess on the item was rejected, but the owner still
    wants a song from it. Put the rejected guesses back (as the Rejected page's Restore does,
    tags and notes kept) and open the item in Review, to keep the right ones and Replace or
    Add another for the wrong ones."""
    with get_session() as s:
        ids = s.scalars(select(Song.id).join(LinkSong, LinkSong.song_id == Song.id)
                        .where(LinkSong.link_id == link_id, Song.status == "rejected")).all()
        for sid in ids:
            review.restore_song(s, sid)
    return RedirectResponse(f"/review?link_id={link_id}&force=1", status_code=303)


@router.get("/bins", response_class=HTMLResponse)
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
        # Do later only: where each item stands (review.do_later_state), so a row whose guesses
        # were all rejected offers Restore & review instead of a Review button that opens nothing.
        state = {lk.id: review.do_later_state(s, lk.id) for _, lk in rows} if kind == "do_later" else {}
        saved_in = {lid: review.saved_playlists(s, lid) for lid, st in state.items() if st == "saved"}
        items = [{"bin": b, "link": lk, "v": views[lk.id], "state": state.get(lk.id, "in_review"),
                  "saved_in": saved_in.get(lk.id, [])} for b, lk in rows]
        return TEMPLATES.TemplateResponse(request, "bins.html", {"review_n": review_pool.count(s, review_pool.parse("bin=" + ("rabbit_hole" if tab == "rabbit_hole" else "do_later"))), 
            "items": items, "pg": pg, "tab": kind,
            "do_later_total": do_later_total, "rabbit_total": rabbit_total})


@router.post("/bins/remove")
def bins_remove(request: Request, bin_id: int = Form(...), tab: str = Form(default="do_later")):
    from fastapi.responses import JSONResponse
    from app.web.nav import forget_counts
    with get_session() as s:
        res = review.remove_from_bin(s, bin_id)
    forget_counts()
    if _inline(request):
        return JSONResponse({**res, "undo": {"url": "/bins/undo-remove", "fields": {"bin_id": bin_id}}})
    return RedirectResponse(f"/bins?tab={tab}", status_code=303)


@router.post("/bins/undo-remove")
def bins_undo_remove(request: Request, bin_id: int = Form(...)):
    from fastapi.responses import JSONResponse
    from app.web.nav import forget_counts
    with get_session() as s:
        res = review.undo_bin_remove(s, bin_id)
    forget_counts()
    return JSONResponse(res) if _inline(request) else RedirectResponse("/bins", status_code=303)


@router.get("/ignored", response_class=HTMLResponse)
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


@router.post("/ignored/restore")
def ignored_restore(request: Request, link_id: int = Form(...)):
    from fastapi.responses import JSONResponse
    with get_session() as s:
        res = review.restore_link(s, link_id)
    if _inline(request):
        return JSONResponse({**res, "undo": {"url": "/ignored/undo-restore", "fields": {"link_id": link_id}}})
    return RedirectResponse("/ignored", status_code=303)


@router.post("/ignored/undo-restore")
def ignored_undo_restore(request: Request, link_id: int = Form(...)):
    from fastapi.responses import JSONResponse
    with get_session() as s:
        res = review.ignore_link(s, link_id)
    return JSONResponse(res) if _inline(request) else RedirectResponse("/ignored", status_code=303)
