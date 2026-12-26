"""Train: retraining the detector / gap model and the labelling page. (Split out of app/main.py, D46.)"""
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


@router.get("/train", response_class=HTMLResponse)
def train_page(request: Request, msg: str | None = None, done: str | None = None):
    """`done` = ok / fail: how the training that just ended went (pages/train.js comes back here)."""
    from app.db.models import DetectorScore
    from app.multisong.detector import gaps as det_gaps, model as det_model, screener, service as det_service
    metrics = None
    path = det_model.MODEL_DIR / "metrics.json"
    if det_model.source() == "own" and path.exists():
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
    can_train = (_config_static.ROOT / ".venv-train" / "Scripts" / "python.exe").exists()
    # The detector trainer quietly falls back to the CPU without an NVIDIA card (hours instead of ~1 h,
    # e.g. the borrowed laptop of 2026-12), so Retrain needs one; the gap model trains fine without.
    import shutil
    has_gpu = shutil.which("nvidia-smi") is not None
    return TEMPLATES.TemplateResponse(request, "train.html", {
        "metrics": metrics, "scored": scored, "flagged": flagged, "waiting": waiting,
        "labels": labels, "msg": msg, "done": done, "can_train": can_train, "has_gpu": has_gpu, "job": _train_job_state(),
        "gap_metrics": gap_metrics if det_gaps._MODEL.exists() else None,
        # No model of your own yet: the one that came with the app is in use (D54).
        "det_shipped": (det_model.meta() or {}).get("version") if det_model.source() == "shipped" else None,
        "gap_shipped": not det_gaps._MODEL.exists() and det_gaps.SHIPPED.exists(),
        "gap_min": {"videos": det_gaps.GAP_MIN_VIDEOS, "seconds": det_gaps.GAP_MIN_SECONDS}})


def _start_training(name: str, script: str) -> None:
    """Training runs as its own process (GPU, separate venv), so even a hard crash in it can't
    take the app down (B19), and the current model stays live until the new one is ready."""
    import subprocess
    root = _config_static.ROOT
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


@router.post("/train/retrain")
def train_retrain():
    _start_training("Retraining the detector", "scripts/detector_train.py")
    return RedirectResponse("/train", status_code=303)


@router.post("/train/retrain-gaps")
def train_retrain_gaps():
    _start_training("Training the gap model", "scripts/gap_train.py")
    return RedirectResponse("/train", status_code=303)


@router.get("/train/job-progress")
def train_job_progress():
    from fastapi.responses import JSONResponse
    return JSONResponse(_train_job_state())


@router.get("/train/multisong", response_class=HTMLResponse)
def train_label_page(request: Request, link_id: int | None = None, order: str | None = None,
                     prev: int | None = None, msg: str | None = None, err: str | None = None):
    from app.multisong.detector import goals, service as det_service
    with get_session() as s:
        f = det_service.LabelFilter.from_json(get_setting(s, "label_filters", ""))
        if order in ("multi", "unsure"):  # old links: the two original orders
            f.sort = "known" if order == "multi" else "unsure"
        data = det_service.queue_data(s)
        queue = det_service.label_queue(s, f, data)
        every = goals.every(s)
        goal = goals.current(s, f)
        link = s.get(Link, link_id) if link_id else next((x for x in (s.get(Link, i) for i in queue) if x), None)
        meta = json.loads(link.metadata_json) if link and link.metadata_json else {}
        in_do_later = bool(link and s.scalar(select(Bin.id).where(
            Bin.link_id == link.id, Bin.kind == "do_later", Bin.status == "open")))
        # Labelling shows every scored video, finished ones too; Do later on one whose song is
        # already saved used to file a finished item (owner, 2026-12-17). Grey it out instead.
        saved_in = (review.saved_playlists(s, link.id)
                    if link and not in_do_later and review.do_later_state(s, link.id) == "saved" else [])
        return TEMPLATES.TemplateResponse(request, "train_label.html", {
            "link": link, "labels": det_service.label_counts(s), "prev": prev, "msg": msg, "err": err,
            "f": f, "matching": len(queue), "filter_words": f.describe(),
            "sorts": det_service.SORTS, "states": det_service.STATES, "talks": det_service.TALK,
            "guesses": det_service.GUESS, "saved": det_service.saved_label(s, link.id) if link else None,
            "meta_title": (meta.get("title") or "") if meta else "", "in_do_later": in_do_later,
            "saved_in": saved_in, "goal": goal, "goal_now": every.get(goal), "goal_mine": goal not in goals.GOALS and goal in every,
            "goals": {**{k: f"{g.name} · {len(det_service.label_queue(s, g.picks, data)):,}" for k, g in every.items()},
                      **({goal: "Own picks"} if goal == goals.OWN_PICKS else {})},
            "skip_after": get_setting(s, "label_skip_after", "10")})


@router.post("/train/multisong/filters")
async def train_label_filters(request: Request):
    """Save the labelling queue's filters and order (a setting, so the page keeps them). Another goal
    than the page showed sets all of them."""
    from app.multisong.detector import goals, service as det_service
    form = await request.form()
    f = det_service.LabelFilter() if form.get("reset") else det_service.LabelFilter.from_params(form)
    with get_session() as s:
        if not form.get("reset") and form.get("goal") != form.get("goal_was"):
            if picked := goals.every(s).get(str(form.get("goal"))):
                f = picked.picks
        set_setting(s, "label_filters", f.to_json())
    return RedirectResponse("/train/multisong", status_code=303)


@router.post("/train/multisong/goals")
def train_label_goal(name: str = Form(default=""), delete: str = Form(default="")):
    """Keep the picks of now as a goal of your own, or remove one."""
    from app.multisong.detector import goals, service as det_service
    with get_session() as s:
        if delete:
            goals.delete(s, delete)
            return RedirectResponse(_with_params("/train/multisong", msg="Goal removed. Your picks stay."), status_code=303)
        wrong = goals.save(s, name, det_service.LabelFilter.from_json(get_setting(s, "label_filters", "")))
    return RedirectResponse(_with_params("/train/multisong", **({"err": wrong} if wrong else {"msg": "Goal saved."})), status_code=303)


@router.post("/train/multisong/{link_id}/do-later")
def train_label_do_later(link_id: int):
    """File the item being labelled into the Do-later bin. JSON (not a 303) because a page
    reload would throw away the sections marked so far; no snooze, it isn't a review skip."""
    from fastapi.responses import JSONResponse
    with get_session() as s:
        if review.do_later_state(s, link_id) == "saved":  # belt to the greyed-out button
            return JSONResponse({"ok": False, "error": "Already done: every song on this item is decided "
                                 "and its song is in your playlists"}, status_code=409)
        return JSONResponse(review.bin_item(s, link_id=link_id, kind="do_later", toggle=False))


@router.get("/train/multisong/{link_id}/data")
def train_label_data(link_id: int):
    from fastapi.responses import JSONResponse
    from app.multisong.detector import service as det_service
    with get_session() as s:
        return JSONResponse(det_service.label_page_data(s, link_id))


@router.post("/train/multisong/label")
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
