"""Tags: reject tags and item tags (D43). (Split out of app/main.py, D46.)"""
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
from app.db.models import RejectionTag  # noqa: E402
from app.resolve import why  # noqa: E402
from app.web.routes.shared import TEMPLATES, _inline, _review_url, _with_params  # noqa: F401

router = APIRouter()



@router.get("/tags", response_class=HTMLResponse)
def tags_page(request: Request, msg: str | None = None, err: str | None = None):
    """Two kinds of tags (D43): reject tags (why a detection was wrong, on the song) and item
    tags (a general label on the item)."""
    with get_session() as s:
        kinds = [{"kind": k, "tags": review.list_tags(s, k), "used": review.tag_use_counts(s, k)}
                 for k in ("reject", "item")]
        return TEMPLATES.TemplateResponse(request, "tags.html", {"kinds": kinds, "MEANS": {k: v[0] for k, v in why.MEANS.items()}, "msg": msg, "err": err})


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


@router.post("/tags/create")
def tags_create(request: Request, name: str = Form(...), description: str = Form(default=""),
                kind: str = Form(default="reject")):
    with get_session() as s:
        res = review.create_tag(s, name, description, kind)
    return _tag_answer(request, res, f"Added the tag \"{name.strip()}\".")


@router.post("/tags/create-json")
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


@router.post("/tags/edit")
def tags_edit(request: Request, tag_id: int = Form(...), name: str = Form(...),
              description: str = Form(default=""), kind: str = Form(default="reject")):
    with get_session() as s:
        res = review.update_tag(s, tag_id, name, description, kind)
    return _tag_answer(request, res, "Saved.")


@router.post("/tags/means")
def tags_means(tag_id: int = Form(...), means: str = Form(default="")):
    """What rejecting with this tag leads to (resolve/why.py). Saved the moment it's chosen."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        tag = s.get(RejectionTag, tag_id)
        if tag is None or (means and means not in why.MEANS):
            return JSONResponse({"error": "That didn't work. Reload the page."}, status_code=400)
        tag.means = means
    return JSONResponse({"ok": True})


@router.post("/tags/delete")
def tags_delete(request: Request, tag_id: int = Form(...), kind: str = Form(default="reject")):
    with get_session() as s:
        res = review.delete_tag(s, tag_id, kind)
    return _tag_answer(request, res, "Deleted the tag.")


@router.post("/items/tag")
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
