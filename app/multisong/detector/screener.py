"""Background screener: scores undecided videos a slowly, one at a time, and runs the
multi-song pipeline on the ones it flags.

Deliberately gentle: fixed gap between videos (each one is an Instagram request on the
user's session), one pipeline run at a time, and a daily cap on automatic runs because each
can spend an LLM call. Everything here is off until a model exists, and both halves have
their own setting.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, func, or_, select

from app.db.models import DetectorScore, ItemStep, Link, MultiSongRun, TrainingLabel
from app.db.session import get_session, get_setting
from app.logsetup import log as _log
from app.multisong import pipeline
from app.multisong.detector import model, service
from app.resolve import record
from app.picker import _DECIDED, _pending_song_exists_for_link

_stop = threading.Event()
_thread: threading.Thread | None = None
_status: dict = {"running": False, "last": None}


def status() -> dict:
    return dict(_status)


def _setting_on(s, key: str, default: str) -> bool:
    return (get_setting(s, key, default) or default).lower() == "true"


def _gap_seconds(s) -> float:
    try:
        return max(5.0, float(get_setting(s, "ms_screen_gap_s", "30") or 30))
    except ValueError:
        return 30.0


def _reviewable():
    return (Link.fetch_status == "fetched", exists(_pending_song_exists_for_link(_DECIDED)),
            Link.kind.in_(service.VIDEO_KINDS))


def next_to_screen(s) -> Link | None:
    """Anything scored by an older model first: it needs no download, and until it's redone the
    old score keeps showing in review. Then unscored, most-sent first (those come up soonest)."""
    version = (model.meta() or {}).get("version")
    for row, lk in s.execute(
            select(DetectorScore, Link).join(Link, Link.id == DetectorScore.link_id)
            .where(DetectorScore.status == "scored", DetectorScore.model_version != version)
            .limit(50)).all():
        if (service.FEATURE_DIR / f"{lk.id}.npy").exists():
            return lk
    return s.scalar(
        select(Link).where(*_reviewable(),
                           ~exists().where(DetectorScore.link_id == Link.id))
        .order_by(Link.times_mentioned.desc(), Link.id).limit(1))


def _auto_run_next(s) -> bool:
    """Start the pipeline on the highest-scoring flagged video that's still undecided and
    hasn't been run, within today's cap. Returns True if it started one."""
    if not _setting_on(s, "ms_auto_run", "true"):
        return False
    if s.scalar(select(MultiSongRun.id).where(MultiSongRun.status == "running").limit(1)):
        return False  # one at a time
    try:
        cap = int(get_setting(s, "ms_auto_daily_limit", "10") or 10)
    except ValueError:
        cap = 10
    since = datetime.now(timezone.utc) - timedelta(days=1)
    used = s.scalar(select(func.count()).select_from(DetectorScore)
                    .where(DetectorScore.auto_at >= since)) or 0
    used += s.scalar(select(func.count()).select_from(ItemStep)
                     .where(ItemStep.step == "multi_auto", ItemStep.created_at >= since)) or 0
    if used >= cap:
        return False
    # Rejected with "there are more songs in it" (resolve/again.py): the owner said so, no guessing.
    said = s.scalar(select(Link).where(Link.look_again == "multi").order_by(Link.id.desc()).limit(1))
    if said:
        said.look_again = None
        record.add(s, said.id, "multi_auto", "ok")
        s.commit()
        pipeline.start(said.id)
        return True
    row = None
    if _setting_on(s, "ms_auto_run_marked", "true"):
        # Videos the owner marked as multiple songs on "Where is each song?" and never ran: their
        # marks say where every song is (pipeline._marks_shazam), so they go first.
        row = s.execute(
            select(DetectorScore, Link).join(Link, Link.id == DetectorScore.link_id)
            .join(TrainingLabel, (TrainingLabel.link_id == Link.id) & (TrainingLabel.task == "multisong"))
            .where(TrainingLabel.label == "multi", DetectorScore.auto_at.is_(None), *_reviewable(),
                   ~exists().where(MultiSongRun.link_id == Link.id))
            .order_by(DetectorScore.p_multi.desc()).limit(1)).first()
    row = row or s.execute(
        select(DetectorScore, Link).join(Link, Link.id == DetectorScore.link_id)
        .where(or_(DetectorScore.is_multi.is_(True),
                   exists().where(ItemStep.link_id == Link.id, ItemStep.step == "several")), DetectorScore.auto_at.is_(None), *_reviewable(),
               DetectorScore.model_version == (model.meta() or {}).get("version"),
               ~exists().where(MultiSongRun.link_id == Link.id))
        .order_by(DetectorScore.p_multi.desc()).limit(1)).first()
    if not row:
        return False
    score, link = row
    score.auto_at = datetime.now(timezone.utc)
    s.commit()
    _log().info("detector: auto-running pipeline on link %s (p=%.2f)", link.id, score.p_multi or 0.0)
    pipeline.start(link.id, auto=True)
    return True


def tick() -> float:
    """One screener step. Returns how long to wait before the next."""
    if not model.available():
        return 300.0
    with get_session() as s:
        if _setting_on(s, "ms_screen_enabled", "true"):
            link = next_to_screen(s)
            if link:
                # Logged BEFORE the risky part, so a native crash's last line names the video (B19).
                _log().info("detector: screening link %s [%s] %s", link.id, link.kind, link.canonical_url)
                row = service.score_link(s, link)
                _status["last"] = {"link_id": link.id, "status": row.status, "p": row.p_multi}
                _auto_run_next(s)
                return _gap_seconds(s)
        _auto_run_next(s)
    return 300.0


def _loop() -> None:
    _status["running"] = True
    _stop.wait(60)  # let startup settle before doing anything heavy
    while not _stop.is_set():
        try:
            wait = tick()
        except Exception:
            _log().exception("detector screener tick failed")
            wait = 300.0
        _stop.wait(wait)
    _status["running"] = False


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
