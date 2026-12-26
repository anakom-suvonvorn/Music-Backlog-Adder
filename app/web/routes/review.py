"""Review: the page, its pool (review_pool, D45) and every action on an item. (Split out of app/main.py, D46.)"""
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
from app.resolve import again, labels, reasons, record
from app.resolve.runner import resolve_pending
from app.ytmusic import client
from app.db.models import tier_label  # noqa: E402
from app.web.nav import kind_label, ui_frame  # noqa: E402
from app import filters, item_dates, review_pool  # noqa: E402
from fastapi import APIRouter
from app import config as _config_static
from app.web.routes.shared import TEMPLATES, _inline, _review_url, _with_params  # noqa: F401

router = APIRouter()



# --- Review loop ----------------------------------------------------------

@router.get("/review", response_class=HTMLResponse)
def review_page(request: Request, link_id: int | None = None, force: int = 0,
                err: str | None = None, msg: str | None = None, fail: str | None = None,
                choose: int = 0):
    # Everything else in the URL is the pool (review_pool): bins, filters, order.
    pool = review_pool.parse(request.query_params)
    pool_q = review_pool.query(pool)
    with get_session() as s:
        link = None
        if link_id:  # stay on a specific item (e.g. after binning, or manual-bin review)
            link = s.get(Link, link_id)
            # `force` (manual-bin "review manually") shows the item even with no
            # addable songs, so you can search & add manually.
            if not force and link and not any(ls.song.status != "rejected" for ls in link.link_songs):
                link = None
        if link is None:
            link = review_pool.pick(s, pool)
            # A Manual-bin item has no songs yet: show it to search and add by hand.
            if link is not None and link.fetch_status != "fetched":
                force = 1
        ctx = {"pool": pool, "pool_q": pool_q, "pool_label": review_pool.describe(s, pool),
               "everything": review_pool.is_everything(pool), "WHERE": filters.STATES, "choose": bool(choose),
               "chooser": _chooser_data(s, pool)}
        if link is None:
            return TEMPLATES.TemplateResponse(request, "review_empty.html", ctx)
        card = review.build_card(s, link)
        from app.multisong import pipeline
        from app.multisong.detector import service as det_service
        card["detector_hint"] = det_service.hint_for_link(s, link)
        card["tried"] = record.views(s, [link])[link.id]
        card["rejected"] = [ls.song for ls in link.link_songs if ls.song.status == "rejected"]
        card["looking"] = link.look_again
        card["run_id"] = pipeline.run_to_show(s, link.id)
        card["item_tags"] = review.tags_for_link(s, link.id)
        card["label"] = labels.view(link.id, link.kind, card["meta"])
        first = s.execute(item_dates.first_seen_query().where(RawMention.link_id == link.id)).first()
        when = item_dates.parse(first[1]) if first else None
        card["first_sent"] = f"{when.day} {when:%b %Y}" if when else ""
        # Songs the finder named but couldn't find on YouTube Music: offered as a one-click search.
        card["unmatched"] = [ls.song for ls in link.link_songs
                             if ls.song.status in ("resolved", "unmatched") and not ls.song.ytmusic_video_id]
        playlists = s.scalars(select(Playlist).where(Playlist.is_selected.is_(True))).all()
        ytm = client.connection_health()  # cached; drives the "adding disabled" banner
        return TEMPLATES.TemplateResponse(
            request, "review.html",
            {**ctx, "card": card,
             "have_playlists": len(playlists) > 0,
             "playlists_js": [{"id": p.id, "name": p.name} for p in playlists],
             "reject_tags": review.list_tags(s),
             "force_multi": bool(force),
             "ytm_ok": ytm["ok"], "err": err, "msg": msg, "fail": fail},
        )


def _chooser_data(s, pool: dict) -> dict:
    """What "Choose what to review" offers: every filter (filters.py), the age lean. The
    counts per choice come with the first /review/pool-count, when it's opened."""
    tags = review.list_tags(s, "item")
    uses = review.tag_use_counts(s, "item")
    return {"ticks": filters.view(s, pool, skip=("bin",)),
            "tags_js": [{"id": t.id, "name": t.name, "n": uses.get(t.id, 0), "d": t.description or ""} for t in tags],
            "age_bias": float(get_setting(s, "pick_age_bias", "0") or 0),
            "count": review_pool.count(s, pool)}


@router.get("/review/pool-count")
def review_pool_count(request: Request):
    """How many items a pool matches (the chooser's "N items match", live as you tick)."""
    from fastapi.responses import JSONResponse
    pool = review_pool.parse(request.query_params)
    with get_session() as s:
        return JSONResponse({"count": review_pool.count(s, pool), "query": review_pool.query(pool), "counts": review_pool.counts(s, pool),
                             "label": review_pool.describe(s, pool)})


@router.get("/review/search")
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


@router.get("/review/op-progress")
def review_op_progress(op: str):
    """Polled while an add POST is in flight, so the page can show "Adding 2/5"."""
    from fastapi.responses import JSONResponse
    return JSONResponse(review.op_progress(op) or {})


@router.post("/review/like-check")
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


@router.get("/review/like-status")
def review_like_status(vids: str):
    """Ratings for search results that aren't songs in the DB yet (manual song slots)."""
    from fastapi.responses import JSONResponse
    ids = [v for v in vids.split(",") if v][:50]
    return JSONResponse({"ratings": client.get_ratings(ids)})


@router.post("/review/label")
def review_label(link_id: int = Form(...)):
    """"Look up the song label" on one item. Answers with the new block, so nothing ticked is lost (D44)."""
    from fastapi.responses import JSONResponse
    got = labels.look_up(link_id)
    if why := got.get("reason"):
        wait = f" No labels are read for {round(got['wait_s'] / 60) or 1} more min." if got.get("wait_s") else ""
        return JSONResponse({"error": f"{reasons.TEXT[why]}.{wait}"}, status_code=502)
    with get_session() as s:
        link = s.get(Link, link_id)
        view = labels.view(link.id, link.kind, json.loads(link.metadata_json or "{}"))
    return JSONResponse({"html": TEMPLATES.get_template("_ui/song_label.html").render(label=view)})


@router.post("/review/swap")
def review_swap(song_id: int = Form(...), video_id: str = Form(...), compact: int = Form(default=0)):
    """Take another of the YouTube Music results found for the same song. Only used in the background
    (ui.js post), so ticks and notes on the page stay."""
    from fastapi.responses import JSONResponse
    from app.ytmusic import match
    with get_session() as s:
        song = s.get(Song, song_id)
        if not song or not match.swap(s, song, video_id):
            return JSONResponse({"error": "This song was changed meanwhile. Reload the page."}, status_code=409)
        s.flush()
        in_pl = [p.name for p in client.playlists_containing_song(s, song)]
        return JSONResponse({"video": song.ytmusic_video_id, "already_in": in_pl, "names": _names_html(song, bool(compact))})


def _names_html(song: Song, compact: bool = False) -> str:
    return TEMPLATES.get_template("_ui/song_name.html").render(song=song, compact=compact)


@router.post("/review/name")
def review_name(song_id: int = Form(...), compact: int = Form(default=0)):
    """What YouTube calls the found video, for a song from before that was kept. Asked after the page
    loads (a network call, B17)."""
    from fastapi.responses import JSONResponse
    from app.ytmusic import match
    with get_session() as s:
        song = s.get(Song, song_id)
        if not song or match.ask_name(s, song):
            return JSONResponse({"error": "YouTube didn't answer, so this is the text that was searched for."}, status_code=502)
        s.flush()
        return JSONResponse({"names": _names_html(song, bool(compact))})


@router.post("/review/manual-replace")
def review_manual_replace(link_id: int = Form(...), video_id: str = Form(default=""),
                          title: str = Form(...), artist: str = Form(default=""),
                          note: str = Form(default=""),
                          pool: str = Form(default="")):
    with get_session() as s:
        review.manual_replace(s, link_id, video_id or None, title,
                              artist or None, note or None)
    # Stay on the same item so the replacement shows with the normal add controls.
    url = _review_url(pool)
    sep = "&" if "?" in url else "?"
    return RedirectResponse(f"{url}{sep}link_id={link_id}", status_code=303)


@router.post("/review/manual-add")
def review_manual_add(link_id: int = Form(...), video_id: str = Form(default=""),
                      title: str = Form(...), artist: str = Form(default=""),
                      note: str = Form(default=""),
                      pool: str = Form(default="")):
    """Add the searched song as an ADDITIONAL detection (keep the existing one). The item
    becomes multi-song; stay on it so both can be added."""
    with get_session() as s:
        review.manual_add(s, link_id, video_id or None, title, artist or None, note or None)
    url = _review_url(pool)
    sep = "&" if "?" in url else "?"
    return RedirectResponse(f"{url}{sep}link_id={link_id}", status_code=303)


@router.post("/review/reject-item")
def review_reject_item(link_id: int = Form(...), pool: str = Form(default=""),
                       want_later: str = Form(default="")):
    with get_session() as s:
        review.reject_whole_item(s, link_id)
        if want_later:  # "the detection was wrong, but I still want this song"
            review.bin_item(s, link_id=link_id, kind="do_later", toggle=False)
        review.close_do_later_if_done(s, link_id)
    return RedirectResponse(_review_url(pool), status_code=303)


@router.post("/review/resolve")
async def review_resolve(request: Request):
    """Process a whole item (per-song add/reject/confirm + notes + manual add) and
    advance. This is the single 'Confirm & next' action."""
    form = await request.form()
    # The adds are slow network calls. In this async route they'd run on the event loop
    # and freeze the whole server, including the progress poll, so use a worker thread.
    return await run_in_threadpool(_review_resolve_sync, form)


def _review_resolve_sync(form):
    link_id = int(form.get("link_id"))
    pool = str(form.get("pool") or "")
    op = form.get("op_id") or None
    with get_session() as s:
        review.op_begin(op, review.count_resolve_steps(s, link_id, form))
        res = review.resolve_item(s, link_id, form, op=op)
        if form.get("want_later"):  # discarded guesses, but the owner still wants a song from it
            review.bin_item(s, link_id=link_id, kind="do_later", toggle=False)
        review.close_do_later_if_done(s, link_id)
    if not res.get("outcome"):
        return RedirectResponse(_review_url(pool), status_code=303)
    return _after_add(pool, link_id, res["outcome"])


@router.post("/review/add")
def review_add(song_id: int = Form(...), playlist_ids: list[int] = Form(default=[]),
               pool: str = Form(default=""), action: str = Form(default="add"),
               op_id: str = Form(default="")):
    op = op_id or None
    with get_session() as s:
        link_id = s.scalar(select(LinkSong.link_id).where(LinkSong.song_id == song_id))
        song = s.get(Song, song_id)
        if action == "like":
            # ♥ Like → Liked Music (+ any ticked playlists). Liking alone is valid.
            out = review.save_song(s, song_id, playlist_ids, like=True, op=op)
            review.close_do_later_if_done(s, link_id)
            return _after_add(pool, link_id, out)

        already = review.is_saved_somewhere(s, song_id)
        if not playlist_ids and not already:
            # An accidental empty submit: don't decide/advance and lose the item, keep the
            # user here with a nudge (belt to the client-side check).
            return RedirectResponse(_with_params(_review_url(pool), link_id=link_id,
                                                 err="nopick"), status_code=303)
        out = review.new_outcome()
        review.op_begin(op, len(playlist_ids))
        res = review.add_song_to_playlists(s, song_id, playlist_ids, mode="manual", op=op)
        review.collect_add(s, out, song, res)
        if already and not res.get("added") and not res.get("failed"):
            out["confirmed"].append(song.name)
        review.close_do_later_if_done(s, link_id)
    return _after_add(pool, link_id, out)


@router.post("/review/reject")
def review_reject(song_id: int = Form(...), note: str = Form(default=""),
                  tag_ids: list[int] = Form(default=[]),
                  pool: str = Form(default=""), want_later: str = Form(default=""),
                  playlist_ids: list[int] = Form(default=[]), like: str = Form(default=""),
                  op_id: str = Form(default="")):
    with get_session() as s:
        link_id = s.scalar(select(LinkSong.link_id).where(LinkSong.song_id == song_id))
        added = ""
        if (playlist_ids or like) and "want_anyway" in review.tag_means(s, tag_ids):  # wrong here, but a good song
            out = review.save_song(s, song_id, playlist_ids, like=bool(like), op=op_id or None)
            added, bad = review.feedback_text(out)
            if bad:  # it didn't get there: nothing is rejected, so it can be tried again
                return _after_add(pool, link_id, out)
        review.reject_song(s, song_id, note or None, tag_ids)
        next_up = again.after_reject(s, s.get(Song, song_id))
        if want_later and link_id:  # "the detection was wrong, but I still want this song"
            review.bin_item(s, link_id=link_id, kind="do_later", toggle=False)
        review.close_do_later_if_done(s, link_id)
    msg = (f"{added} · rejected here. {next_up or ''}" if added else f"Rejected. {next_up}" if next_up else "").strip()
    return RedirectResponse(_with_params(_review_url(pool), msg=msg) if msg else _review_url(pool), status_code=303)


@router.post("/review/bin")
def review_bin(request: Request, kind: str = Form(...), link_id: int = Form(default=None),
               song_id: int = Form(default=None), priority: int = Form(default=0),
               note: str = Form(default=""), pool: str = Form(default="")):
    with get_session() as s:
        res = review.bin_item(s, link_id=link_id, song_id=song_id, kind=kind,
                              priority=priority, note=note or None)
    if _inline(request):   # the page's Rabbit hole button: no reload, so ticks and notes stay
        from fastapi.responses import JSONResponse
        return JSONResponse({"ok": True, "in_bin": res.get("action") != "removed"})
    # Stay on the same item so it can still be added to playlists / skipped.
    url = _review_url(pool)
    sep = "&" if "?" in url else "?"
    return RedirectResponse(f"{url}{sep}link_id={link_id}", status_code=303)


@router.post("/review/skip")
def review_skip(link_id: int = Form(...), pool: str = Form(default="")):
    with get_session() as s:
        review.snooze_link(s, link_id)  # snooze so it doesn't immediately reappear
    return RedirectResponse(_review_url(pool), status_code=303)  # advance to next


@router.post("/review/do-later")
def review_do_later(link_id: int = Form(...), pool: str = Form(default="")):
    with get_session() as s:
        review.bin_item(s, link_id=link_id, kind="do_later", toggle=False)  # file it
        review.snooze_link(s, link_id)                                      # and snooze
    return RedirectResponse(_review_url(pool), status_code=303)  # advance to next


@router.post("/review/ignore")
def review_ignore(link_id: int = Form(...), pool: str = Form(default="")):
    with get_session() as s:
        review.ignore_link(s, link_id)
        review.close_do_later_if_done(s, link_id)
    return RedirectResponse(_review_url(pool), status_code=303)  # advance to next


@router.post("/review/note")
def review_note(request: Request, link_id: int = Form(...), note: str = Form(default=""),
                pool: str = Form(default="")):
    with get_session() as s:
        review.set_note(s, link_id, note)
    if _inline(request):   # the note box on a single-song item saves as you leave it
        from fastapi.responses import JSONResponse
        return JSONResponse({"ok": True})
    return RedirectResponse(_review_url(pool), status_code=303)


@router.post("/review/manual-resolve")
def review_manual(link_id: int = Form(...), title: str = Form(...),
                  artist: str = Form(default=""), note: str = Form(default=""),
                  pool: str = Form(default="")):
    with get_session() as s:
        review.manual_resolve(s, link_id, title, artist or None, note or None)
    return RedirectResponse(_review_url(pool), status_code=303)


def _after_add(pool: str, link_id: int | None, out: dict):
    """Where to go after an add, carrying what really happened. Anything failed: stay on
    the item so it can be retried. All good: next item, with a success banner."""
    ok, bad = review.feedback_text(out)
    url = _review_url(pool)
    if bad:
        return RedirectResponse(_with_params(url, link_id=link_id, msg=ok, fail=bad), status_code=303)
    return RedirectResponse(_with_params(url, msg=ok), status_code=303)


@router.post("/review/find-all")
def review_find_all(link_id: int = Form(...), pool: str = Form(default="")):
    """Run the pipeline on the item in front of you. It keeps the current detection and only
    adds songs, so moving on and coming back later loses nothing."""
    from app.multisong import pipeline
    pipeline.start(link_id)
    msg = "Looking for all the songs in that video. See Multi-song for progress; the item comes back with whatever it finds."
    return RedirectResponse(_with_params(_review_url(pool), msg=msg), status_code=303)
