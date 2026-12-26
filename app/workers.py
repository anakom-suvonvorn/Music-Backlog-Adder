"""Background resolution worker.

Runs while the user sorts: resolves pending links in batches and (if YT Music is
configured) matches resolved songs to videoIds + dedups. Single daemon thread,
its own DB session per pass. Intentionally simple — no external broker.
"""
from __future__ import annotations

import threading
import time

from app.db.session import get_session, get_setting
from app.logsetup import log as _log
from app.resolve import progress
from app.resolve.runner import resolve_pending
from app.ytmusic import client, match

_stop = threading.Event()
_thread: threading.Thread | None = None
_status = {"running": False, "last_pass": None, "last_counts": {}}
# Only ONE resolution pass may run at a time. Without this, the always-on loop and a
# kick() (e.g. after a source import) can process the SAME pending links concurrently
# and each create a duplicate Song for the link.
_pass_lock = threading.Lock()


def run_one_pass(batch: int = 50) -> dict:
    if not _pass_lock.acquire(blocking=False):
        return {"skipped": "a resolution pass is already running"}
    try:
        with get_session() as s:
            counts = resolve_pending(s, limit=batch)
        match_counts = {}
        if client.is_configured():
            try:
                with get_session() as s:
                    match_counts = match.match_pending(s)
            except Exception as e:  # auth/library not ready — skip quietly
                match_counts = {"error": str(e)}
        result = {"resolve": counts, "match": match_counts}
        _status["last_pass"] = time.time()
        _status["last_counts"] = result
        worked = (sum(counts.values()) if counts else 0) + (match_counts.get("matched", 0) or 0)
        if not counts and not any(match_counts.values()):
            progress.idle()
        if worked:  # only log passes that did something (loop ticks every ~2s otherwise)
            _log().info("resolve pass: resolve=%s match=%s", counts, match_counts)
        return result
    finally:
        _pass_lock.release()


def _prune_sound() -> None:
    from app.resolve import sound
    with get_session() as s:
        n = sound.prune(s)
    if n:
        _log().info("kept sound: deleted %d file(s) of items finished 30 days ago", n)


_names = {"next": 0.0}


def _fill_names() -> None:
    """A few real song names at a time (match.fill_names). YouTube busy or no internet: pause 10 minutes."""
    if time.time() < _names["next"]:
        return
    with get_session() as s:
        per_min = int(get_setting(s, "names_per_min", "30") or 0)
        why = match.fill_names(s, -(-per_min // 6)) if per_min > 0 else None
    _names["next"] = time.time() + (600 if why else 10)


_texts = {"next": 0.0, "loaded": False}


def _fill_text_scores() -> None:
    """The text model's opinion of older videos, a few at a time (detector/service.fill_text_scores)."""
    from app.multisong.detector import caption, service
    if time.time() < _texts["next"]:
        return
    with get_session() as s:
        per_min = int(get_setting(s, "text_scores_per_min", "60") or 0)
        more = per_min > 0 and service.fill_text_scores(s, -(-per_min // 6))
    if _texts["loaded"] and not more:
        caption.unload()  # done: about 100 MB back
    _texts.update(next=time.time() + (10 if more else 600), loaded=more)


def _loop(interval: float, batch: int) -> None:
    _status["running"] = True
    pruned = 0.0
    while not _stop.is_set():
        try:
            if time.time() - pruned > 86400:  # once a day is plenty
                pruned = time.time()
                _prune_sound()
            res = run_one_pass(batch)
            _fill_names()
            _fill_text_scores()
            # If nothing was resolved this pass, idle longer.
            matched = res.get("match") or {}
            did_work = (sum(res["resolve"].values()) if res.get("resolve") else 0) \
                or matched.get("matched", 0) or matched.get("unmatched", 0)
            _stop.wait(interval if did_work else interval * 4)
        except Exception:
            _log().exception("worker loop pass failed")  # was silently swallowed before
            _stop.wait(interval * 4)
    _status["running"] = False


def start(interval: float = 2.0, batch: int = 50) -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(interval, batch), daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()


def kick(batch: int = 300) -> None:
    """Run one resolve+match pass immediately in the background (e.g. right after a
    source import), so new items start resolving without waiting for the next tick."""
    _log().info("kick: running an immediate resolve pass (batch=%d)", batch)
    threading.Thread(target=run_one_pass, kwargs={"batch": batch}, daemon=True).start()


def run_exclusive(fn):
    """Run `fn` only if no resolution pass is active (shares the pass lock), so manual
    triggers can't run concurrently with the worker and double-resolve links. Returns
    the fn result, or None if a pass was already running."""
    if not _pass_lock.acquire(blocking=False):
        return None
    try:
        return fn()
    finally:
        _pass_lock.release()


def status() -> dict:
    return dict(_status)


# Live progress of the playlist-cache refresh, surfaced on the Settings page.
_cache_progress: dict = {"active": False, "items": [], "error": None}


def cache_progress() -> dict:
    return _cache_progress


def _friendly_cache_error(e: Exception) -> str:
    """Turn a refresh exception into an actionable message for the Settings page."""
    msg = str(e)
    if "invalid_grant" in msg or "expired or revoked" in msg or "RefreshError" in type(e).__name__:
        return ("YouTube Data API login expired (token revoked/expired). Re-authenticate: "
                "run  python scripts/setup_dataapi.py  in the project folder, approve the "
                "code, then click refresh again.")
    return f"Refresh failed: {msg[:200]}"


def refresh_selected_async(verify: bool = False) -> None:
    """Refresh track caches for selected playlists, re-flag duplicates, and rebuild
    the suggestion bootstrap — in a background thread with live progress. When
    `verify` is set, also re-check every 'added' song is REALLY in its playlist and
    revert phantom adds (e.g. adds made while YT Music was disconnected)."""
    def _job() -> None:
        from sqlalchemy import select

        from app.db.models import Playlist
        _status["refreshing"] = True
        with get_session() as s:
            selected = s.scalars(select(Playlist).where(Playlist.is_selected.is_(True))).all()
            items = [{"name": pl.name, "total": pl.total_tracks, "cached": 0, "done": False}
                     for pl in selected]
            pl_ids = [pl.id for pl in selected]
        _cache_progress["items"] = items
        _cache_progress["active"] = True
        _cache_progress["error"] = None
        _cache_progress["verify"] = None
        try:
            failed = 0
            for idx, pid in enumerate(pl_ids):
                def on_progress(n, _idx=idx):
                    _cache_progress["items"][_idx]["cached"] = n
                try:
                    with get_session() as s:
                        pl = s.get(Playlist, pid)
                        client.refresh_playlist_cache(s, pl, on_progress)
                except Exception as e:
                    failed += 1
                    _cache_progress["items"][idx]["error"] = True
                    _cache_progress["error"] = _friendly_cache_error(e)
                _cache_progress["items"][idx]["done"] = True
            # Skip the dedup/learn passes if nothing actually refreshed (e.g. auth dead)
            # so we don't claim success on stale data.
            if failed < len(pl_ids):
                from app.ytmusic import match
                with get_session() as s:
                    match.recheck_duplicates(s)
                with get_session() as s:
                    client.bootstrap_suggestions(s)
                if verify:
                    from app import review
                    with get_session() as s:
                        _cache_progress["verify"] = review.verify_added_songs(s)
        finally:
            _cache_progress["active"] = False
            _status["refreshing"] = False

    threading.Thread(target=_job, daemon=True).start()
