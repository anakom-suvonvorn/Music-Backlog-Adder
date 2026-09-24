"""Multi-song detection pipeline.

Deliberate, user-triggered. Gathers evidence (comments → OCR → windowed-Shazam),
then ONE final LLM combine (Claude API preferred) reads ALL of it and produces the
song list. Every step (tool I/O, artifacts, LLM model/in/out, timings) is recorded
into MultiSongRun.trace_json for the debug screen. Found songs are created on the link
and matched to YouTube Music. Runs in a background thread with live progress so the
UI shows a progress bar instead of blocking.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.db.models import Link, LinkSong, MultiSongRun, Song, TIER_API
from app.db.session import get_session, get_setting
from app.multisong import llm_combine, media, tools
from app.ytmusic import match

# Live progress per run id: {phase, done, total, label}. In-memory (best-effort); the
# DB row's status is the source of truth for done/failed.
_PROGRESS: dict[int, dict] = {}


def progress(run_id: int) -> dict | None:
    return _PROGRESS.get(run_id)


def _shazam_pairs(s: Session) -> list[tuple[int, int]]:
    """The configured Shazam sweeps as [(window_s, stride_s), ...]. Reads the JSON
    `ms_shazam_windows` setting; falls back to the legacy single window/stride, then
    to one 10s/5s pass."""
    raw = get_setting(s, "ms_shazam_windows", "")
    if raw:
        try:
            pairs = [(int(w), int(st)) for w, st in json.loads(raw)
                     if int(w) > 0 and int(st) > 0]
            if pairs:
                return pairs
        except Exception:
            pass
    w = int(get_setting(s, "ms_shazam_window_s", "10") or 10)
    st = int(get_setting(s, "ms_shazam_stride_s", "5") or 5)
    return [(w, st)]


def _rel(path: str | None) -> str | None:
    if not path:
        return None
    try:
        return os.path.relpath(path, config.MULTISONG_DIR).replace("\\", "/")
    except ValueError:
        return None


def _delete_runs_for_link(s: Session, link_id: int) -> None:
    """Remove any existing run(s) + their artifact folders for a link, so there is
    only ever ONE run per item (a re-run replaces the previous one)."""
    for r in s.scalars(select(MultiSongRun).where(MultiSongRun.link_id == link_id)).all():
        _PROGRESS.pop(r.id, None)
        shutil.rmtree(config.MULTISONG_DIR / str(r.id), ignore_errors=True)
        s.delete(r)
    s.flush()


def start(link_id: int) -> int:
    """Create the run row and process it in a background thread. Returns the run id
    immediately so the UI can show a progress bar. Replaces any prior run for the link
    and takes the item out of the Rejected bin (its original detection is superseded)."""
    with get_session() as s:
        _delete_runs_for_link(s, link_id)
        # Take the item out of the Rejected bin while it's being (re)processed; the
        # original single-song detection is restorable via "back to rejected".
        link = s.get(Link, link_id)
        if link:
            for ls in link.link_songs:
                if ls.song.status == "rejected":
                    ls.song.status = "superseded"
        run = MultiSongRun(link_id=link_id, status="running")
        run.progress_json = json.dumps({"phase": "queued", "done": 0, "total": 1,
                                        "label": "Queued…"})
        s.add(run)
        s.flush()
        rid = run.id
    _PROGRESS[rid] = {"phase": "queued", "done": 0, "total": 1, "label": "Queued…"}
    threading.Thread(target=_process, args=(rid, link_id), daemon=True).start()
    return rid


def revert_to_rejected(link_id: int) -> None:
    """Undo a multi-song run for a link: delete the run + artifacts, drop the
    detected (multisong) songs (keeping any the user actually added), and restore the
    original single-song detection to the Rejected bin."""
    from app.db.models import LinkSong as _LS, SongPlaylist, SongRejectionTag
    with get_session() as s:
        _delete_runs_for_link(s, link_id)
        link = s.get(Link, link_id)
        if not link:
            return
        for ls in list(link.link_songs):
            song = ls.song
            if song.resolution_method == "multisong":
                if song.status in ("added", "auto_added"):
                    continue  # keep songs the user genuinely added
                for sp in s.scalars(select(SongPlaylist).where(SongPlaylist.song_id == song.id)).all():
                    s.delete(sp)
                for rt in s.scalars(select(SongRejectionTag).where(SongRejectionTag.song_id == song.id)).all():
                    s.delete(rt)
                s.delete(ls)
                s.delete(song)
            elif song.status == "superseded":
                song.status = "rejected"  # bring the original detection back


def _process(run_id: int, link_id: int) -> None:
    with get_session() as s:
        try:
            _run_core(s, run_id, link_id)
        except Exception as e:
            run = s.get(MultiSongRun, run_id)
            if run:
                run.status = "failed"
                run.summary = f"error: {str(e)[:160]}"
        finally:
            _PROGRESS.pop(run_id, None)


def run(s: Session, link_id: int) -> int:
    """Synchronous entry point (used by tests/offline runs)."""
    with get_session() as s2:
        run = MultiSongRun(link_id=link_id, status="running")
        s2.add(run)
        s2.flush()
        rid = run.id
    with get_session() as s3:
        _run_core(s3, rid, link_id)
    return rid


def _run_core(s: Session, run_id: int, link_id: int) -> None:
    run = s.get(MultiSongRun, run_id)
    link = s.get(Link, link_id)
    run_dir = str(config.MULTISONG_DIR / str(run_id))
    os.makedirs(run_dir, exist_ok=True)
    trace: list[dict] = []
    evidence = {"meta": {}, "comments": [], "ocr": {}, "shazam": []}

    fps = float(get_setting(s, "ms_ocr_fps", "1.0") or 1.0)
    max_frames = int(get_setting(s, "ms_ocr_max_frames", "80") or 80)
    shazam_pairs = _shazam_pairs(s)

    def set_prog(phase, done, total, label):
        p = {"phase": phase, "done": done, "total": total, "label": label}
        _PROGRESS[run_id] = p
        run.progress_json = json.dumps(p)
        s.commit()  # so the polling endpoint (separate session) sees it

    def step(name, **kw):
        kw["step"] = name
        trace.append(kw)

    url = link.canonical_url or ""

    # 1) Download
    set_prog("download", 0, 1, "Downloading video…")
    t0 = time.time()
    m = media.download(url, run_dir)
    evidence["meta"] = {"title": m.get("title"), "caption": m.get("caption"),
                        "uploader": m.get("uploader"), "duration": m.get("duration")}
    step("download", input={"url": url},
         output={k: v for k, v in m.items() if k not in ("video", "audio")},
         duration_ms=int((time.time() - t0) * 1000))
    if m.get("error"):
        run.status = "failed"
        run.summary = f"download failed: {m['error']}"
        run.trace_json = json.dumps(trace, ensure_ascii=False)
        s.commit()
        return

    # 2) Comments
    set_prog("comments", 0, 1, "Fetching comments…")
    t0 = time.time()
    c = tools.fetch_comments(url)
    evidence["comments"] = c.get("comments", [])
    step("comments", input={"url": url}, output=c, duration_ms=int((time.time() - t0) * 1000))

    # 3) OCR frames (raw per-frame text — no grouping/stripping; the LLM decides)
    set_prog("ocr", 0, 1, "Extracting frames…")
    t0 = time.time()
    frames = media.extract_frames(m.get("video"), run_dir, fps=fps, max_frames=max_frames)
    ocr_res = tools.ocr_frames(
        frames, progress_cb=lambda d, tot: set_prog("ocr", d, tot, f"OCR {d}/{tot} frames"))
    evidence["ocr"] = tools.ocr_by_frame(ocr_res)
    step("ocr", input={"frames": len(frames), "fps": fps, "max_frames": max_frames},
         output={"per_frame": evidence["ocr"]},
         artifacts={"frames": [{"t": f["t"], "img": _rel(f["path"]), "texts": f["texts"]}
                               for f in ocr_res if f["texts"]]},
         duration_ms=int((time.time() - t0) * 1000))

    # 4) Windowed Shazam — run every configured (window, stride) pass and combine.
    set_prog("shazam", 0, 1, "Cutting audio windows…")
    t0 = time.time()
    all_windows = []
    for (w_s, st_s) in shazam_pairs:
        wins = media.cut_audio_windows(m.get("audio"), run_dir, m.get("duration"),
                                       window_s=w_s, stride_s=st_s, prefix=f"{w_s}-{st_s}-")
        for x in wins:
            x["win_s"] = w_s
            x["stride_s"] = st_s
        all_windows.extend(wins)
    sh = tools.shazam_windows(
        all_windows, progress_cb=lambda d, tot: set_prog("shazam", d, tot, f"Shazam {d}/{tot} windows"))
    evidence["shazam"] = tools.distinct_shazam_songs(sh)
    step("shazam", input={"pairs": shazam_pairs, "windows": len(all_windows)},
         output={"distinct_songs": evidence["shazam"]},
         artifacts={"windows": [{"start": w["start"], "end": w["end"], "win_s": w.get("win_s"),
                                 "stride_s": w.get("stride_s"), "result": w["result"],
                                 "clip": _rel(w["path"])} for w in sh]},
         duration_ms=int((time.time() - t0) * 1000))

    # 5) Final combine — one LLM pass over ALL evidence
    set_prog("combine", 0, 1, "Combining evidence (LLM)…")
    t0 = time.time()
    final = llm_combine.combine(evidence)
    step("llm_combine_final", llm_model=final.get("llm_model"), llm_input=final.get("llm_input"),
         llm_output=final.get("llm_output"), songs=final.get("songs"),
         reasoning=final.get("reasoning"), duration_ms=int((time.time() - t0) * 1000))

    # Persist + match
    set_prog("matching", 0, 1, "Saving & matching to YT Music…")
    created = _persist_songs(s, link, final.get("songs", []))
    run.status = "done"
    run.summary = f"{len(final.get('songs', []))} song(s) found, {created} added as candidates"
    run.result_json = json.dumps(final, ensure_ascii=False)
    run.trace_json = json.dumps(trace, ensure_ascii=False)
    run.progress_json = json.dumps({"phase": "done", "done": 1, "total": 1, "label": "Done"})
    s.commit()


def _persist_songs(s: Session, link: Link, songs: list[dict]) -> int:
    # Supersede any earlier detections on this link (the original single-song detection
    # AND any prior multi-song run) so the review screen shows ONLY this run's songs and
    # we don't get the same title listed twice.
    for ls in link.link_songs:
        if ls.song.status not in ("rejected", "added", "auto_added"):
            ls.song.status = "superseded"
    s.flush()

    created = 0
    seen = set()
    for sd in songs:
        title = (sd.get("title") or "").strip()
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        song = Song(title=title, artist=(sd.get("artist") or None),
                    confidence=float(sd.get("confidence") or 0.5),
                    resolution_method="multisong", status="resolved", role="detected",
                    max_effort_tried=TIER_API, mention_count=link.times_mentioned)
        s.add(song)
        s.flush()
        s.add(LinkSong(link_id=link.id, song_id=song.id))
        try:
            match.match_song(s, song)  # synchronous YT Music match
        except Exception:
            pass
        created += 1
    if created:
        link.fetch_status = "fetched"
    return created
