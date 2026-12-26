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
from app.db.models import Link, LinkSong, MultiSongRun, Song, SongPlaylist, TIER_API
from app.db.session import get_session, get_setting
from app.logsetup import log as _log
from app.multisong import llm_combine, media, tools
from app.ytmusic import match

# Live progress per run id: {phase, done, total, label}. In-memory (best-effort); the
# DB row's status is the source of truth for done/failed.
_PROGRESS: dict[int, dict] = {}


def progress(run_id: int) -> dict | None:
    return _PROGRESS.get(run_id)


def fail_interrupted() -> int:
    """At startup: a run still marked "running" can't be (its thread died with the last process),
    so mark it failed. Left as is, it blocked every automatic run, which go one at a time, for two
    weeks (B30). Returns how many were marked."""
    with get_session() as s:
        rows = s.scalars(select(MultiSongRun).where(MultiSongRun.status == "running")).all()
        for r in rows:
            if r.id in _PROGRESS:
                continue
            r.status = "failed"
            r.summary = "interrupted: the app stopped during this run"
            _log().info("multisong: run %s (link %s) was interrupted by a restart; marked failed", r.id, r.link_id)
        return sum(1 for r in rows if r.id not in _PROGRESS)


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


def run_to_show(s, link_id: int) -> int | None:
    """The run that explains an item's songs: its latest finished one, else its latest."""
    return s.scalar(select(MultiSongRun.id).where(MultiSongRun.link_id == link_id)
                    .order_by((MultiSongRun.status == "done").desc(), MultiSongRun.id.desc()).limit(1))


def start(link_id: int, auto: bool = False) -> int:
    """Create the run row and process it in a background thread. Returns the run id
    immediately so the UI can show a progress bar. Replaces any prior run for the link
    and takes the item out of the Rejected bin (its original detection is superseded).

    An item whose detection is still live (not rejected) is treated more carefully: nothing
    says that detection is wrong, so it's kept, and the run only ADDS songs. If the run finds
    just one song there's nothing to add and the item stays exactly as it was.

    `auto` = nobody asked for this run (the screener did), so a song the user rejected stays
    rejected, and thin audio evidence changes nothing (see _held_back)."""
    with get_session() as s:
        _delete_runs_for_link(s, link_id)
        # Take the item out of the Rejected bin while it's being (re)processed; the
        # original single-song detection is restorable via "back to rejected".
        link = s.get(Link, link_id)
        keep_live = bool(link) and any(
            ls.song.status == "resolved" and ls.song.resolution_method != "multisong"
            for ls in link.link_songs)
        if link and not auto:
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
    threading.Thread(target=_process, args=(rid, link_id, keep_live, auto), daemon=True).start()
    return rid


def revert_to_rejected(link_id: int) -> None:
    """Undo a multi-song run for a link: delete the run + artifacts, drop the
    detected (multisong) songs (keeping any the user actually added), and restore the
    original single-song detection to the Rejected bin."""
    from app.db.models import SongRejectionTag
    with get_session() as s:
        _delete_runs_for_link(s, link_id)
        link = s.get(Link, link_id)
        if not link:
            return
        for ls in list(link.link_songs):
            song = ls.song
            if song.resolution_method == "multisong":
                # A decision lives on SongPlaylist, not Song.status (invariant 6). Deleting a
                # really-added song would erase the record of something on the user's playlist.
                if s.scalar(select(SongPlaylist.id).where(
                        SongPlaylist.song_id == song.id,
                        SongPlaylist.status.in_(("added", "auto_added", "confirmed"))).limit(1)):
                    continue
                for sp in s.scalars(select(SongPlaylist).where(SongPlaylist.song_id == song.id)).all():
                    s.delete(sp)
                for rt in s.scalars(select(SongRejectionTag).where(SongRejectionTag.song_id == song.id)).all():
                    s.delete(rt)
                s.delete(ls)
                s.delete(song)
            elif song.status == "superseded":
                song.status = "rejected"  # bring the original detection back


def _process(run_id: int, link_id: int, keep_live: bool = False, auto: bool = False) -> None:
    with get_session() as s:
        try:
            _run_core(s, run_id, link_id, keep_live, auto)
        except Exception as e:
            run = s.get(MultiSongRun, run_id)
            if run:
                run.status = "failed"
                run.summary = f"error: {str(e)[:160]}"
        finally:
            _PROGRESS.pop(run_id, None)
            _drop_run_video(run_id)


def _drop_run_video(run_id: int) -> None:
    """The video is only read to extract OCR frames; the debug screen shows the frames and
    Shazam clips, and a re-run downloads afresh. Keeping it cost ~10 MB per run (1.3 GB over
    149 runs by 2026-12). The mp3 stays: it's small and saves a download if audio is wanted."""
    run_dir = config.MULTISONG_DIR / str(run_id)
    for ext in ("mp4", "mkv", "webm", "mp4.part", "webm.part", "part"):
        try:
            (run_dir / f"media.{ext}").unlink(missing_ok=True)
        except OSError:
            pass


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


def _marks_shazam(s: Session, link_id: int, m: dict, run_dir: str, set_prog) -> tuple[list, list, dict] | None:
    """Smart Shazam from the owner's own marked song parts ("Where is each song?") instead of the
    model's guesses: one clip per marked song (its longest part, then its other parts, then the
    20% / 80% points of the longest), stopping at the first answer. The clip stays inside the part
    (signals.part_clip). None when the video has no marked parts or the setting is off."""
    from app.multisong.detector import service as det_service, signals as det_signals
    if (get_setting(s, "ms_use_marks", "true") or "true") != "true":
        return None
    label = det_service.saved_label(s, link_id)
    audio, duration = m.get("audio"), m.get("duration")
    if not label or not label.get("sections") or not audio or not duration:
        return None
    plan = det_signals.marks_plan(label["sections"], float(duration))
    results: list[dict] = []
    all_windows: list[dict] = []
    total = sum(len(p) for p in plan)
    for n, song_clips in enumerate(plan, 1):
        for clip in song_clips:
            wins = media.cut_audio_clips(audio, run_dir, [clip], prefix="marks-")
            for w in wins:
                w["win_s"] = clip[1]
                w["stride_s"] = None
            sh = tools.shazam_windows(wins)
            results.extend(sh)
            all_windows.extend(wins)
            set_prog("shazam", len(all_windows), total, f"Shazam from your marks: song {n}/{len(plan)}")
            if any((r.get("result") or {}).get("title") for r in sh):
                break
    songs: dict[int, list] = {}
    for x in label["sections"]:
        songs.setdefault(int(x["song"]), []).append([round(float(x["start"]), 1), round(float(x["end"]), 1)])
    info = {"mode": "marks", "songs_marked": len(plan), "windows_used": len(all_windows),
            "segments": [p for k in sorted(songs) for p in songs[k]], "cuts": [], "gaps": [],
            "marked_songs": {str(k): v for k, v in sorted(songs.items())}}
    return results, all_windows, info


def _smart_shazam(s: Session, m: dict, run_dir: str, set_prog) -> tuple[list, list, dict] | None:
    """Probe only where the detector says songs are: one window per predicted segment, up to
    two more where that found nothing. Returns (results, windows, trace info), or None when
    there's no usable model, in which case the caller runs the full sweep. With the setting
    `ms_clip_in_part` the clip stays inside its part (a short part is sent whole, signals.part_clip)."""
    from app.multisong.detector import features as det_features, gaps as det_gaps, model as det_model, signals as det_signals
    from app.resolve import sound
    audio, duration = m.get("audio"), m.get("duration")
    if not audio or not duration or not det_model.available():
        return None
    in_part = (get_setting(s, "ms_clip_in_part", "false") or "false") == "true"
    try:
        mel = det_features.from_file(audio, sound.long_video_s(s))
        pred = det_model.predict_mel(mel)
    except Exception as e:
        _log().warning("smart shazam: detector failed, using full sweep: %s", str(e)[:160])
        return None
    gap_info = {"ranges": [], "model": None}
    if (get_setting(s, "ms_gap_skip", "true") or "true") == "true":
        try:
            gap_info = det_gaps.find_gaps(mel)
        except Exception as e:  # skipping is only a saving, so losing it must not stop the run
            _log().warning("smart shazam: gap finding failed, probing everything: %s", str(e)[:160])
    # If it all looks like no music, nothing gets probed, and the caller's full sweep takes over.
    segments = det_signals.plan_segments(pred["probe_cuts"], float(duration), pred["probe_max_gap"],
                                         gap_info["ranges"])
    results: list[dict] = []
    all_windows: list[dict] = []
    open_segments = list(segments)
    tried: set = set()
    for attempt in range(3):
        if not open_segments:
            break
        if in_part:
            starts = {seg: det_signals.part_clip(seg, float(duration), attempt) for seg in open_segments}
            starts = {seg: c for seg, c in starts.items() if c}
            new = sorted({c for c in starts.values() if c not in tried})
            tried.update(new)
            wins = media.cut_audio_clips(audio, run_dir, new)
            for w in wins:
                w["win_s"] = round(w["end"] - w["start"], 2)
                w["stride_s"] = None
            starts = {seg: c[0] for seg, c in starts.items()}
        else:
            starts = {seg: det_signals.probe_starts(seg, float(duration), attempt) for seg in open_segments}
            new = sorted({st for st in starts.values() if st not in tried})
            tried.update(new)
            wins = media.cut_audio_at(audio, run_dir, new, duration)
            for w in wins:
                w["win_s"] = det_signals.WINDOW_S
                w["stride_s"] = None
        done = len(results)
        total = len(tried)
        sh = tools.shazam_windows(
            wins, progress_cb=lambda d, _t, _base=done: set_prog(
                "shazam", _base + d, total, f"Smart Shazam {_base + d}/{total} windows"))
        results.extend(sh)
        all_windows.extend(wins)
        hit_starts = {r["start"] for r in sh if (r.get("result") or {}).get("title")}
        open_segments = [seg for seg in open_segments if seg in starts and starts[seg] not in hit_starts]
    info = {"mode": "smart", "clip_in_part": in_part, "cuts": pred["probe_cuts"], "p_multi": round(pred["p_multi"], 3),
            "segments": [[round(a, 1), round(b, 1)] for a, b in segments],
            "gaps": [[round(a, 1), round(b, 1)] for a, b in gap_info["ranges"]],
            "gap_model": gap_info["model"],
            "windows_used": len(all_windows), "model": pred["version"],
            # The detector's curves, so the run's page can draw them on its timeline (a few
            # hundred numbers): chance of a song change every probs_step s, chance of no music
            # every second. Runs before 2026-12-12 don't have them.
            "curves": {"probs": [round(float(v), 3) for v in pred["probs"]], "probs_step": pred["step_s"],
                       "gap_probs": [] if gap_info.get("probs") is None
                       else [round(float(v), 3) for v in gap_info["probs"]]}}
    return results, all_windows, info


def _held_back(s: Session, sh: list[dict]) -> tuple[str | None, dict]:
    """Should an automatic run leave the item alone? Returns (why, or None to apply it; numbers).

    Shazam recognising a few scattered windows of a long video means chance matches, typically
    on an arrangement or cover it doesn't know: each "song" hits once and they're unrelated.
    Real compilations hit far more often (see B24 for the numbers). And if Shazam only ever hears
    one song, any "other songs" are text read off the screen, like an album title."""
    try:
        floor = float(get_setting(s, "ms_auto_min_hit_rate", "0.1") or 0.1)
    except ValueError:
        floor = 0.1
    sh = [r for r in sh if not r.get("failed")]  # Shazam never answered those: they say nothing
    hits = sum(1 for r in sh if (r.get("result") or {}).get("title"))
    songs = len(tools.distinct_shazam_songs(sh))
    info = {"windows": len(sh), "recognised": hits, "songs_heard": songs, "floor": floor}
    if not sh or hits / len(sh) < floor:
        return f"Shazam recognised only {hits} of {len(sh)} windows, too few to trust, so nothing was added", info
    if songs < 2:
        return f"Shazam only heard one song ({hits} of {len(sh)} windows), so nothing was added", info
    return None, info


def _run_core(s: Session, run_id: int, link_id: int, keep_live: bool = False, auto: bool = False) -> None:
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
    c_levels = get_setting(s, "ms_comment_levels", "50,10,3") or "50,10,3"
    c_sort = get_setting(s, "ms_comment_sort", "top") or "top"
    c_chars = int(get_setting(s, "ms_comment_chars", "6000") or 6000)
    c = tools.fetch_comments(url, levels=c_levels, sort=c_sort, max_chars=c_chars)
    evidence["comments"] = c.get("comments", [])
    evidence["comments_text"] = c.get("text")  # the tree as indented lines (D52); None on the old path
    step("comments", input={"url": url, "levels": c_levels, "sort": c_sort, "max_chars": c_chars},
         output=c, duration_ms=int((time.time() - t0) * 1000))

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
    sh = []
    shazam_info = {"mode": "exhaustive"}
    # The owner's marks are known, not guessed, so they're used whichever way of listening is set.
    smart = _marks_shazam(s, link_id, m, run_dir, set_prog)
    if not smart and (get_setting(s, "ms_shazam_mode", "smart") or "smart") == "smart":
        smart = _smart_shazam(s, m, run_dir, set_prog)
    if smart:
        sh, all_windows, shazam_info = smart
        if not tools.distinct_shazam_songs(sh):
            # Safety net: smart found nothing, so don't trust it. Do the full sweep.
            shazam_info = {**shazam_info, "mode": shazam_info["mode"] + "+fallback"}
            sh, all_windows = [], []
    if not sh:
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
    step("shazam", input={"pairs": shazam_pairs, "windows": len(all_windows), **shazam_info},
         output={"distinct_songs": evidence["shazam"], "not_answered": sum(1 for w in sh if w.get("failed"))},
         artifacts={"windows": [{"start": w["start"], "end": w["end"], "win_s": w.get("win_s"),
                                 "stride_s": w.get("stride_s"), "result": w["result"], "failed": w.get("failed"),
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
    found = len(final.get("songs", []))
    held = None
    if auto:
        held, numbers = _held_back(s, sh)
        step("auto_guard", input=numbers, output={"held": bool(held), "candidates": found}, duration_ms=0)
    if held:
        created = 0
        final["held"] = True
        run.summary = held
    elif keep_live and found <= 1:
        created = 0  # one song = the detection stands; the item is left exactly as it was
        run.summary = ("No other songs found" if found == 0 else "Only 1 song found") + \
            ", so it stays a one-song item (detection kept)"
    elif keep_live:
        created = _add_new_songs(s, link, final.get("songs", []))
        run.summary = f"{found} song(s) found, {created} new added alongside the existing detection"
    else:
        created = _persist_songs(s, link, final.get("songs", []))
        run.summary = f"{found} song(s) found, {created} added as candidates"
    run.status = "done"
    run.result_json = json.dumps(final, ensure_ascii=False)
    run.trace_json = json.dumps(trace, ensure_ascii=False)
    run.progress_json = json.dumps({"phase": "done", "done": 1, "total": 1, "label": "Done"})
    s.commit()


def _add_new_songs(s: Session, link: Link, songs: list[dict]) -> int:
    """Add a run's songs next to the live detection instead of replacing it, skipping any
    that turn out to be the same track. Only an earlier RUN's songs get superseded."""
    for ls in link.link_songs:
        if ls.song.status == "resolved" and ls.song.resolution_method == "multisong":
            ls.song.status = "superseded"
    s.flush()
    have_vids = {ls.song.ytmusic_video_id for ls in link.link_songs
                 if ls.song.status == "resolved" and ls.song.ytmusic_video_id}
    have_titles = {(ls.song.title or "").strip().lower() for ls in link.link_songs
                   if ls.song.status == "resolved"}
    created = 0
    from app.resolve import again
    no = again.blocked(s, link.id)
    for sd in songs:
        title = (sd.get("title") or "").strip()
        if not title or title.lower() in have_titles or no(title, sd.get("artist")):
            continue
        have_titles.add(title.lower())
        song = Song(title=title, artist=(sd.get("artist") or None),
                    confidence=float(sd.get("confidence") or 0.5),
                    resolution_method="multisong", status="resolved", role="detected",
                    max_effort_tried=TIER_API, mention_count=link.times_mentioned)
        s.add(song)
        s.flush()
        ls = LinkSong(link_id=link.id, song_id=song.id)
        s.add(ls)
        try:
            match.match_song(s, song)
        except Exception:
            pass
        s.flush()
        if song.ytmusic_video_id and song.ytmusic_video_id in have_vids:
            # Same recording under a slightly different title: drop this copy.
            for sp in s.scalars(select(SongPlaylist).where(SongPlaylist.song_id == song.id)).all():
                s.delete(sp)
            s.delete(ls)
            s.flush()
            s.delete(song)
            continue
        if song.ytmusic_video_id:
            have_vids.add(song.ytmusic_video_id)
        created += 1
    return created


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
    from app.resolve import again
    no = again.blocked(s, link.id)  # songs the owner said are wrong here
    for sd in songs:
        title = (sd.get("title") or "").strip()
        if not title or title.lower() in seen or no(title, sd.get("artist")):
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
    elif not again.live(s, link.id):
        link.fetch_status = "needs_manual"  # else it would be nowhere: no song in Review, none rejected
    return created
