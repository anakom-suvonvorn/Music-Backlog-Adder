"""Build the multi-song detector's dataset, in two separate passes:

    python scripts/detector_harvest.py audio [--pool 400] [--limit N]
    python scripts/detector_harvest.py fingerprint [--gap 4]

`audio` downloads labelled videos and stores their features. `fingerprint` Shazams windows
of what's been downloaded (match offsets show where real transitions are). They're separate
because Shazam rate-limits by IP: a burst of a few hundred requests makes it stop answering
for a while, and that must not hold up downloads. The fingerprint pass paces itself and
backs off when Shazam goes quiet.

Read-only on the app DB; everything goes under data/detector/ (gitignored). Resumable:
re-running skips what's done. Sequential on purpose: it shares the app's Instagram session.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from app import config  # noqa: E402
from app.multisong.detector import features  # noqa: E402

BASE = config.DATA_DIR / "detector"
AUDIO = BASE / "audio"
FEATS = BASE / "features"
MANIFEST = BASE / "manifest.jsonl"
WINDOWS = BASE / "windows"       # <link_id>.json per fingerprinted video
MAX_VIDEO_S = 1800
VIDEO_KINDS = ("ig_reel", "ig_post", "yt_video", "yt_shorts", "yt_music")


def targets(pool: int) -> list[dict]:
    db = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    marks = ",".join("?" * len(VIDEO_KINDS))

    # Positives: the user said so (tag), or a pipeline run found several real songs.
    tagged = {r[0] for r in db.execute(
        """select distinct ls.link_id from song_rejection_tags sr
           join rejection_tags t on t.id = sr.tag_id
           join link_songs ls on ls.song_id = sr.song_id
           where t.name = 'multiple not just one'""")}
    runs = {r[0] for r in db.execute(
        """select ls.link_id from link_songs ls join songs s on s.id = ls.song_id
           where s.resolution_method = 'multisong' group by ls.link_id having count(*) >= 2""")}
    positives = tagged | runs

    # Implicit negatives: one live detection, which the user really kept. Noisy on purpose:
    # they may have accepted one song out of several, which the fingerprints help reveal.
    negatives = {r[0] for r in db.execute(
        f"""select l.id from links l
            join link_songs ls on ls.link_id = l.id
            join songs s on s.id = ls.song_id
            join song_playlists sp on sp.song_id = s.id
            where sp.status in ('added', 'auto_added', 'confirmed')
              and l.kind in ({marks})
            group by l.id
            having (select count(*) from link_songs x join songs y on y.id = x.song_id
                    where x.link_id = l.id
                      and y.status not in ('superseded', 'discarded')) = 1""",
        VIDEO_KINDS)} - positives

    # Unlabelled single-detection reels: raw material for synthetic splicing.
    rest = [r[0] for r in db.execute(
        f"""select l.id from links l
            join link_songs ls on ls.link_id = l.id
            join songs s on s.id = ls.song_id
            where l.kind in ({marks}) and l.fetch_status = 'fetched'
              and s.status = 'resolved' and s.resolution_method = 'shazam'
            group by l.id having count(*) = 1""", VIDEO_KINDS)
            if r[0] not in positives and r[0] not in negatives]
    random.Random(0).shuffle(rest)

    info = {r[0]: r for r in db.execute(
        f"select id, kind, canonical_url, metadata_json from links where kind in ({marks})",
        VIDEO_KINDS)}
    out: list[dict] = []
    for label, ids in (("multi", sorted(positives)), ("single", sorted(negatives)),
                       ("unlabelled", rest[:pool])):
        for lid in ids:
            row = info.get(lid)
            if row and row[2]:
                out.append({"link_id": lid, "kind": row[1], "url": row[2],
                            "label": label, "meta": json.loads(row[3] or "{}")})
    db.close()
    return out


def download(t: dict) -> tuple[str | None, dict]:
    from app.multisong.detector.service import fetch_audio
    return fetch_audio(t["kind"], t["url"], str(t["link_id"]))


def read_manifest() -> list[dict]:
    # Iterate the file, not str.splitlines(): captions can hold U+2028 and friends, which
    # splitlines() treats as line ends, cutting a JSON record in half.
    with MANIFEST.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class ShazamQuiet(Exception):
    """Shazam stopped answering (rate limit): stop this video and wait, don't record it."""


def recognize_window(path: Path, start: int) -> dict:
    """One 10 s window. Keeps the match offset: same track + the offset advancing with time =
    one continuous segment; a jump = a real cut."""
    from shazamio import Shazam
    tmp = BASE / "_window.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-nostdin", "-ss", str(start), "-t", "10",
                    "-i", str(path), "-acodec", "libmp3lame", str(tmp)], capture_output=True)
    if not tmp.exists() or tmp.stat().st_size < 2000:
        return {"start": start, "error": "empty window"}

    async def _go():
        return await asyncio.wait_for(Shazam().recognize(str(tmp)), timeout=20)

    try:
        res = asyncio.run(_go())
    except asyncio.TimeoutError:
        raise ShazamQuiet()
    except Exception as e:
        return {"start": start, "error": str(e)[:80]}
    track = res.get("track") or {}
    match = (res.get("matches") or [{}])[0]
    return {"start": start, "key": track.get("key"), "title": track.get("title"),
            "artist": track.get("subtitle"), "offset": match.get("offset")}


def run_fingerprints(gap: float) -> None:
    """Fingerprint everything downloaded and labelled, positives first. Positives get dense
    windows (they're where split points get recovered), negatives sparse ones (just enough
    to catch a mislabelled video). Backs off with growing pauses when Shazam goes quiet."""
    WINDOWS.mkdir(parents=True, exist_ok=True)
    recs = read_manifest()
    recs = [r for r in recs if r.get("status") == "ok" and r["label"] in ("multi", "single")
            and not r.get("windows") and not (WINDOWS / f"{r['link_id']}.json").exists()]
    recs.sort(key=lambda r: 0 if r["label"] == "multi" else 1)
    print(f"{len(recs)} videos to fingerprint, {gap}s between requests", flush=True)
    pause = 300
    for i, r in enumerate(recs):
        path = AUDIO / f"{r['link_id']}.mp3"
        if not path.exists():
            continue
        stride = 5 if r["label"] == "multi" else 20
        windows: list[dict] = []
        for start in range(0, int(min(r["duration"], features.MAX_SECONDS)), stride):
            while True:
                try:
                    windows.append(recognize_window(path, start))
                    pause = 300
                    break
                except ShazamQuiet:
                    print(f"  Shazam isn't answering; pausing {pause // 60} min", flush=True)
                    time.sleep(pause)
                    pause = min(pause * 2, 3600)
            time.sleep(gap)
        tmp = WINDOWS / f"{r['link_id']}.tmp"
        tmp.write_text(json.dumps(windows, ensure_ascii=False), encoding="utf-8")
        tmp.replace(WINDOWS / f"{r['link_id']}.json")
        hits = sum(1 for w in windows if w.get("key"))
        print(f"[{i + 1}/{len(recs)}] {r['link_id']} {r['label']}: {hits}/{len(windows)} identified", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["audio", "fingerprint"])
    ap.add_argument("--pool", type=int, default=400)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--gap", type=float, default=4.0)
    args = ap.parse_args()
    if args.what == "fingerprint":
        run_fingerprints(args.gap)
        return
    for d in (AUDIO, FEATS):
        d.mkdir(parents=True, exist_ok=True)
    done = set()
    if MANIFEST.exists():
        done = {r["link_id"] for r in read_manifest()}
    todo = [t for t in targets(args.pool) if t["link_id"] not in done]
    if args.limit:
        todo = todo[:args.limit]
    print(f"{len(done)} done, {len(todo)} to do", flush=True)
    fails = 0
    for i, t in enumerate(todo):
        lid = t["link_id"]
        rec = {"link_id": lid, "kind": t["kind"], "label": t["label"], "url": t["url"],
               "ts": time.time()}
        try:
            path, info = download(t)
            if not path:
                rec.update(status="no_audio", why=str(info.get("error") or info.get("skip") or "download failed"))
            else:
                dest = AUDIO / f"{lid}.mp3"
                shutil.move(path, dest)
                mel = features.from_file(str(dest))
                np.save(FEATS / f"{lid}.npy", mel.astype(np.float16))
                duration = float(info.get("duration") or mel.shape[0] * features.FRAME_S)
                rec.update(status="ok", duration=duration, frames=int(mel.shape[0]),
                           title=info.get("title"), caption=(info.get("description") or "")[:2000],
                           uploader=info.get("uploader"), windows=[])
        except Exception as e:
            rec.update(status="error", why=str(e)[:200])
        with MANIFEST.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        ok = rec.get("status") == "ok"
        fails = 0 if ok else fails + 1
        print(f"[{i + 1}/{len(todo)}] {lid} {t['label']} {rec.get('status')} "
              f"{rec.get('why', '')[:80]}", flush=True)
        if fails >= 15:  # cookies dead or we're being blocked: stop rather than hammer
            print("15 failures in a row, stopping so the account isn't hammered.", flush=True)
            return
        time.sleep(1.0)


if __name__ == "__main__":
    main()
