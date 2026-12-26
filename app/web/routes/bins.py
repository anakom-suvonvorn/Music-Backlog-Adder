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
from app import analytics, paging, review, suggest, workers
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
from app.resolve import again, reasons, record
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
def manual_bin(request: Request, tab: str = "", page: int = 1, msg: str | None = None):
    """Three lists, by the help an item needs: something new to try (one button), nothing found (search
    by hand), couldn't open (look at it yourself, or ignore it)."""
    shut = (Link.fetch_status == "failed") | (func.coalesce(Link.stop_reason, "") == reasons.GONE)
    lists = {"new": again.has_new(), "nothing": again.nothing_new() & ~shut, "failed": again.nothing_new() & shut}
    with get_session() as s:
        totals = {k: s.scalar(select(func.count()).select_from(Link).where(c)) or 0 for k, c in lists.items()}
        if tab not in lists:
            tab = next((k for k, n in totals.items() if n), "nothing")
        pg = paging.paginate(totals[tab], page)
        items = s.scalars(select(Link).where(lists[tab]).order_by(Link.times_mentioned.desc(), Link.id)
                          .offset(pg.offset).limit(pg.per_page)).all()
        from app.web.items import item_views
        return TEMPLATES.TemplateResponse(
            request, "manual.html",
            {"review_n": review_pool.count(s, review_pool.parse("bin=manual")), "items": items, "totals": totals, "pg": pg,
             "views": item_views(s, list(items)), "tried": record.views(s, list(items)), "tab": tab, "msg": msg,
             "batch": int(get_setting(s, "retry_batch", "25") or 25)})


@router.post("/manual/retry")
def manual_retry():
    """The next few with something new to try, most-sent first. Not all at once: a reel takes about a
    minute and is a request to Instagram."""
    from app.web.nav import forget_counts
    with get_session() as s:
        n = int(get_setting(s, "retry_batch", "25") or 25)
        links = s.scalars(select(Link).where(again.has_new()).order_by(Link.times_mentioned.desc(), Link.id).limit(n)).all()
        for link in links:
            again.queue(s, link)
        n = len(links)
    workers.kick()
    forget_counts()
    msg = (f"Trying {n} again in the background, about a minute each. Found ones show up in Review, the others come back here."
           if n else "Nothing here has something new to try.")
    return RedirectResponse(f"/manual?msg={quote(msg)}", status_code=303)


@router.post("/manual/again")
def manual_again(request: Request, link_id: int = Form(...), everything: int = Form(default=0), tab: str = Form(default="")):
    """One item. `everything`: also what was already tried (the owner asked for it)."""
    from fastapi.responses import JSONResponse
    from app.web.nav import forget_counts
    with get_session() as s:
        link = s.get(Link, link_id)
        ok = link is not None and link.fetch_status in again.MANUAL
        if ok:
            again.queue(s, link, everything=bool(everything))
    workers.kick()
    forget_counts()
    if _inline(request):
        return JSONResponse({"ok": ok, **({} if ok else {"error": "This item isn't in the Manual bin any more."})})
    return RedirectResponse(f"/manual?tab={tab}", status_code=303)


# --- Rejected songs -------------------------------------------------------

@router.get("/rejected", response_class=HTMLResponse)
def rejected_page(request: Request, page: int = 1, msg: str | None = None,
                  tag: int | None = None, unsaved: int = 0):
    from app.db.models import SongPlaylist, SongRejectionTag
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
        elif unsaved:
            rows_q = rows_q.where(review.wanted_unsaved())
        total = s.scalar(select(func.count()).select_from(rows_q.subquery()))
        pg = paging.paginate(total, page)
        rows = s.execute(
            rows_q.order_by(Song.id.desc()).offset(pg.offset).limit(pg.per_page)
        ).all()
        from app.web.items import item_views
        views = item_views(s, [lk for _, lk in rows])
        ids = [sg.id for sg, _ in rows]
        to_save = set(s.scalars(select(Song.id).where(Song.id.in_(ids), review.wanted_unsaved())))
        saved_in: dict[int, list[str]] = {}
        for sid, name in s.execute(select(SongPlaylist.song_id, Playlist.name)
                                   .join(Playlist, Playlist.id == SongPlaylist.playlist_id)
                                   .where(SongPlaylist.song_id.in_(ids), SongPlaylist.status.in_(review._SAVED))):
            saved_in.setdefault(sid, []).append(name)
        items = [{"song": sg, "link": lk, "v": views[lk.id], "tags": review.tags_for_song(s, sg.id),
                  "saved_in": saved_in.get(sg.id), "can_save": sg.id in to_save,
                  "playlists": suggest.rank_playlists(s, sg) if sg.id in to_save else [],
                  "looking": lk.look_again, "can_look": lk.fetch_status != "ignored" and not again.live(s, lk.id)}
                 for sg, lk in rows]
        all_rejected = s.scalar(select(func.count()).select_from(Song).where(Song.status == "rejected")) or 0
        tag_counts = dict(s.execute(
            select(SongRejectionTag.tag_id, func.count()).join(Song, Song.id == SongRejectionTag.song_id)
            .where(Song.status == "rejected").group_by(SongRejectionTag.tag_id)).all())
        return TEMPLATES.TemplateResponse(request, "rejected.html",
                                          {"items": items, "pg": pg, "msg": msg, "all_rejected": all_rejected,
                                           "all_tags": review.list_tags(s), "tag_counts": tag_counts,
                                           "cur_tag": tag, "only_unsaved": bool(unsaved) and not tag,
                                           "n_unsaved": s.scalar(select(func.count()).select_from(Song).where(review.wanted_unsaved())),
                                           "ytm_ok": bool(to_save) and client.connection_health()["ok"]})


@router.post("/rejected/liked")
def rejected_liked(song_id: int = Form(...)):
    """Is it liked on YouTube already? Asked when "Save it" opens (a network call, B17)."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        song = s.get(Song, song_id)
        liked = bool(song and song.ytmusic_video_id and review.sync_liked(s, [song]).get(song_id))
    return JSONResponse({"liked": liked})


@router.post("/rejected/save")
def rejected_save(song_id: int = Form(...), playlist_ids: list[int] = Form(default=[]),
                  like: str = Form(default=""), op_id: str = Form(default="")):
    """"Save it": the song was wrong for its item, but wanted. It stays rejected."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        song = s.get(Song, song_id)
        if song is None or song.status != "rejected":
            return JSONResponse({"error": "This song isn't rejected any more. Reload the page."}, status_code=400)
        if not playlist_ids and not like:
            return JSONResponse({"error": "Tick a playlist or Like first."}, status_code=400)
        out = review.save_song(s, song_id, playlist_ids, like=bool(like), op=op_id or None)
        names = [n for _, n in out["added"]]
        failed = "; ".join(f"{n}: {why}" for _, n, why in out["failed"])
        added = s.scalars(select(Playlist.id).where(Playlist.id.in_(playlist_ids), Playlist.name.in_(names))).all()
    return JSONResponse({"ok": not failed, "saved": ", ".join(names), "failed": failed, "added": list(added),
                         "liked": any(n.startswith("♥") for n in names)})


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


@router.post("/rejected/look")
def rejected_look(request: Request, link_id: int = Form(...)):
    """"Keep looking": go on where the finder stopped, without the rejected song."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        link = s.get(Link, link_id)
        ok = link is not None and link.fetch_status != "ignored" and not again.live(s, link_id)
        if ok:
            again.queue(s, link, again.how_to_go_on(s, link_id))
    workers.kick()
    if _inline(request):
        return JSONResponse({"ok": ok, **({} if ok else {"error": "This item already has another song in Review."})})
    return RedirectResponse("/rejected", status_code=303)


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
