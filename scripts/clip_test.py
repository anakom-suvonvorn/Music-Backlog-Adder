"""Which Shazam clips find the songs? Real Shazam calls on the owner's marked multi-song videos.

Four ways of choosing clips, each judged against the owner's marked parts (2026-12-18):
  today        the model's song changes + no-music ranges, 10 s clips centred in each part (live app)
  model_in     the same parts, but the clip stays inside its part (a short part is sent whole)
  marks_10     the owner's marks, one song at a time, 10 s clips centred on each part (old clip shape)
  marks_in     the owner's marks with signals.marks_plan (clip stays inside the part)
Marks say WHERE each song is and which parts are the same song, not its name, so a song counts as
found when a clip mostly inside it got a title. Also counted: songs whose clips got different titles
(at least one wrong), two different marked songs with the same title (a wrong one, OR the owner
marked a repeat as a new song), clips that heard two songs, Shazam calls.
Caveat: the live model was trained on these same videos, so `today`/`model_in` look better than they
would on new ones. Each clip is Shazamed once (cache), whatever arm asks for it.

    .venv/Scripts/python.exe scripts/clip_test.py [--limit N]
Writes data/detector/clip_test/{cache.json, results.json, summary.txt}; resumable: every Shazam answer is
saved as it comes (temp file + one atomic swap), so after a crash or unplugged drive just run it
again and it carries on, re-asking nothing it already has.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import TrainingLabel  # noqa: E402
from app.db.session import get_session  # noqa: E402
from app.multisong.detector import features, gaps, model, signals  # noqa: E402
from app.multisong.detector.service import AUDIO_DIR, TASK  # noqa: E402
from sqlalchemy import select  # noqa: E402

OUT = Path("data/detector/clip_test")
CACHE = OUT / "cache.json"


def write_json(path: Path, data) -> None:
    """Write a temp file to disk, then swap it in with one atomic replace: at any moment the file is
    either the old whole copy or the new whole copy, never missing or half-written, even if the
    drive drops mid-write (owner's loose external drive, 2026-12-18)."""
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path: Path, default):
    """The file (or a .bak left by an older version of this script), else the default."""
    for p in (path, path.with_suffix(".bak")):
        try:
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
    return default


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


class Oracle:
    """Shazam a stretch of a video's audio, once. Retries on errors (not on "no match")."""

    def __init__(self) -> None:
        self.cache = read_json(CACHE, {})
        self.calls = 0
        self.last = 0.0

    def save(self) -> None:
        write_json(CACHE, self.cache)

    def __call__(self, link_id: int, start: float, length: float) -> str | None:
        key = f"{link_id}:{start:.2f}:{length:.2f}"
        if key in self.cache:
            return self.cache[key]
        from shazamio import Shazam
        audio = AUDIO_DIR / f"{link_id}.mp3"
        with tempfile.TemporaryDirectory() as td:
            clip = os.path.join(td, "c.mp3")
            subprocess.run(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", str(audio),
                            "-acodec", "libmp3lame", clip], capture_output=True)
            title = None
            for attempt in range(4):
                wait = 1.1 - (time.time() - self.last)
                if wait > 0:
                    time.sleep(wait)
                self.last = time.time()
                try:
                    out = asyncio.run(asyncio.wait_for(Shazam().recognize(clip), timeout=45))
                    track = (out or {}).get("track")
                    title = f"{track.get('title')} — {track.get('subtitle')}" if track else None
                    break
                except Exception as e:  # rate limit / network: back off and retry
                    log(f"  shazam error ({e.__class__.__name__}), retry {attempt + 1}")
                    time.sleep(5 * (attempt + 1))
            else:
                log("  giving up on this clip (not cached, so a later run tries it again)")
                return None
        self.cache[key] = title
        self.calls += 1
        self.save()  # every call: a disconnect loses at most the one in flight
        return title


def model_parts(audio: str, duration: float) -> list[tuple[float, float]]:
    """The parts the live app would probe (pipeline._smart_shazam, without Shazam)."""
    mel = features.from_file(audio)
    pred = model.predict_mel(mel)
    ranges = gaps.find_gaps(mel)["ranges"]
    return signals.plan_segments(pred["probe_cuts"], duration, pred["probe_max_gap"], ranges)


def run_model_arm(oracle, lid, parts, duration, in_part: bool) -> list[dict]:
    """The live retry loop: every open part gets a clip; parts whose clip found nothing try again."""
    clips: list[dict] = []
    open_parts, tried = list(parts), set()
    for attempt in range(3):
        if not open_parts:
            break
        still = []
        for seg in open_parts:
            if in_part:
                c = signals.part_clip(seg, duration, attempt)
            else:
                st = signals.probe_starts(seg, duration, attempt)
                c = (float(st), float(min(signals.WINDOW_S, duration - st)))
            if not c or c in tried:
                continue
            tried.add(c)
            t = oracle(lid, *c)
            clips.append({"start": c[0], "len": c[1], "title": t})
            if not t:
                still.append(seg)
        open_parts = still
    return clips


def run_marks_arm(oracle, lid, sections, duration, in_part: bool) -> list[dict]:
    plan = signals.marks_plan(sections, duration)
    if not in_part:  # the same order of parts, but each clip a 10 s one centred on the part
        old = []
        for song_clips in plan:
            tries = []
            for st, ln in song_clips:
                mid = st + ln / 2
                s0 = max(0.0, min(mid - signals.WINDOW_S / 2, duration - signals.WINDOW_S))
                c = (round(s0, 2), float(min(signals.WINDOW_S, duration)))
                if c not in tries:
                    tries.append(c)
            old.append(tries)
        plan = old
    clips = []
    for song_clips in plan:
        for c in song_clips:
            t = oracle(lid, *c)
            clips.append({"start": c[0], "len": c[1], "title": t})
            if t:
                break
    return clips


def score(clips: list[dict], sections: list[dict]) -> dict:
    songs: dict[int, list[tuple[float, float]]] = {}
    for x in sections:
        songs.setdefault(int(x["song"]), []).append((float(x["start"]), float(x["end"])))
    titles: dict[int, set] = {k: set() for k in songs}
    mixed = 0
    for c in clips:
        a, b = c["start"], c["start"] + c["len"]
        over = {k: sum(max(0.0, min(b, e) - max(a, s)) for s, e in ps) for k, ps in songs.items()}
        if sum(1 for v in over.values() if v >= 1.0) >= 2:
            mixed += 1
        best = max(over, key=over.get)
        if c["title"] and over[best] >= c["len"] / 2:
            titles[best].add(c["title"].lower())
    found = sum(1 for t in titles.values() if t)
    conflict = sum(1 for t in titles.values() if len(t) > 1)
    first = {k: sorted(t)[0] for k, t in titles.items() if len(t) == 1}
    same = len(first) - len(set(first.values()))
    return {"songs": len(songs), "found": found, "conflict": conflict, "same_title": same,
            "calls": len(clips), "mixed_clips": mixed}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--fill", action="store_true",
                    help="redo only the finished videos that have a clip Shazam never answered (timeouts); "
                         "every answered clip comes from the cache, so only the gaps are asked again")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with get_session() as s:
        rows = [(r.link_id, json.loads(r.data_json or "{}")) for r in s.scalars(
            select(TrainingLabel).where(TrainingLabel.task == TASK, TrainingLabel.label == "multi")).all()]
    rows = [(lid, d) for lid, d in rows if d.get("sections") and (AUDIO_DIR / f"{lid}.mp3").exists()]
    rows.sort()
    if args.limit:
        rows = rows[:args.limit]
    log(f"{len(rows)} marked multi-song videos")
    oracle = Oracle()
    results_path = OUT / "results.json"
    results = read_json(results_path, {})
    if args.fill:
        gaps = [lid for lid, per in results.items()
                if any(f"{lid}:{c['start']:.2f}:{c['len']:.2f}" not in oracle.cache
                       for p in per.values() for c in p["clips"])]
        for lid in gaps:
            del results[lid]
        log(f"--fill: redoing {len(gaps)} video(s) with unanswered clips")
    for i, (lid, d) in enumerate(rows, 1):
        if str(lid) in results:
            continue
        audio = str(AUDIO_DIR / f"{lid}.mp3")
        duration = float(d.get("duration") or 0)
        secs = d["sections"]
        try:
            parts = model_parts(audio, duration)
        except Exception as e:
            log(f"[{i}/{len(rows)}] {lid}: model failed ({e}); skipped")
            continue
        per = {}
        for arm, fn in (("today", lambda: run_model_arm(oracle, lid, parts, duration, False)),
                        ("model_in", lambda: run_model_arm(oracle, lid, parts, duration, True)),
                        ("marks_10", lambda: run_marks_arm(oracle, lid, secs, duration, False)),
                        ("marks_in", lambda: run_marks_arm(oracle, lid, secs, duration, True))):
            clips = fn()
            per[arm] = {"clips": clips, **score(clips, secs)}
        results[str(lid)] = per
        write_json(results_path, results)
        oracle.save()
        log(f"[{i}/{len(rows)}] {lid}: " + "  ".join(f"{a} {p['found']}/{p['songs']} ({p['calls']})" for a, p in per.items()))
    oracle.save()
    tot: dict[str, dict] = {}
    for per in results.values():
        for arm, p in per.items():
            t = tot.setdefault(arm, {k: 0 for k in ("songs", "found", "conflict", "same_title", "calls", "mixed_clips")})
            for k in t:
                t[k] += p[k]
    lines = [f"{len(results)} videos, Shazam calls made this run: {oracle.calls}",
             f"{'way':<10} {'songs':>6} {'found':>6} {'%':>6} {'2 titles':>9} {'same title':>11} {'calls':>6} {'mixed':>6}"]
    for arm, t in tot.items():
        lines.append(f"{arm:<10} {t['songs']:>6} {t['found']:>6} {100 * t['found'] / max(1, t['songs']):>5.1f}% "
                     f"{t['conflict']:>9} {t['same_title']:>11} {t['calls']:>6} {t['mixed_clips']:>6}")
    (OUT / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    log("clip test done")


if __name__ == "__main__":
    main()
