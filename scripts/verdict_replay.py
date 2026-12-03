"""Before a new detector model goes live: run the app's REAL scoring path (model.predict_mel with
the text the app would give it) on stored videos, once with the live model folder and once with
a staged one, and compare. Held-out training metrics can't see a training/serving mismatch (B27,
B29); this can. Runs in the app's venv (onnxruntime + numpy, no torch):

    .venv/Scripts/python.exe scripts/verdict_replay.py --staged data/detector/phase1/base [--limit N]

Reports, live vs staged: share flagged (all, by link kind); on links the app already resolved
(not hand-labelled), how well p_multi separates "2+ songs found" from "1 song" (weak outcomes:
a multi-song video where one song was kept looks single); on hand-labelled videos, flagged shares
(the network has seen these, so only the verdict's part is honest there); the biggest changes.
Writes the per-link rows to <staged>/replay.json.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from app import config  # noqa: E402
from app.multisong.detector import caption, model, signals  # noqa: E402

FEATS = config.DATA_DIR / "detector" / "features"
VIDEO_KINDS = ("ig_reel", "ig_post", "yt_video", "yt_shorts", "yt_music")


LIVE_CAPTION = caption.WEIGHTS


def use(folder: Path) -> None:
    """Point the app's scoring path at a model folder. A staged verdict may have been trained on a
    retrained caption model (detector_train puts it in <folder>/caption_staged and installs it only
    together with that verdict), so score it with that one too, as the app will after the swap."""
    model._ONNX, model._META = folder / "detector.onnx", folder / "meta.json"
    model._loaded.update(mtime=None, session=None, meta=None)
    staged_cap = folder / "caption_staged" / "caption_lr.json"
    caption.WEIGHTS = staged_cap if staged_cap.exists() else LIVE_CAPTION
    caption._loaded.update(key=None)
    print(f"  caption weights: {caption.WEIGHTS}", flush=True)


def auc(y, s) -> float | None:
    y, s = np.asarray(y), np.asarray(s, dtype=float)
    if y.min() == y.max():
        return None
    order = np.argsort(s)
    ranks = np.empty(len(s))
    ranks[order] = np.arange(1, len(s) + 1)
    n1 = y.sum()
    return round(float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * (len(y) - n1))), 3)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", required=True)
    ap.add_argument("--live", default=str(model.MODEL_DIR))
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    staged, live = Path(args.staged), Path(args.live)
    t0 = time.time()

    db = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    try:
        links = db.execute(f"select id, kind, metadata_json from links where kind in ({','.join('?' * len(VIDEO_KINDS))})",
                           VIDEO_KINDS).fetchall()
        n_songs = dict(db.execute("select link_id, count(*) from link_songs group by link_id").fetchall())
        labels = dict(db.execute("select link_id, label from training_labels where task = 'multisong' "
                                 "and label in ('multi', 'single')").fetchall())
    finally:
        db.close()
    rows, no_desc = [], 0
    for lid, kind, meta in links:
        if not (FEATS / f"{lid}.npy").exists():
            continue
        m = json.loads(meta) if meta else {}
        if kind.startswith("yt_") and "description" not in m:
            no_desc += 1  # the screener fetches it first (ensure_description); skip rather than score wrong text
            continue
        rows.append({"id": lid, "kind": kind, "text": signals.video_text(m.get("title"), m.get("caption") or m.get("description")),
                     "songs": n_songs.get(lid, 0), "label": labels.get(lid)})
    if args.limit:
        rows = rows[:args.limit]
    print(f"{len(rows)} videos with features ({no_desc} YouTube ones skipped: description not fetched yet)", flush=True)

    for name, folder in (("live", live), ("staged", staged)):
        use(folder)
        thr = json.loads((folder / "meta.json").read_text(encoding="utf-8"))["threshold"]
        version = json.loads((folder / "meta.json").read_text(encoding="utf-8"))["version"]
        for k, r in enumerate(rows):
            mel = np.load(FEATS / f"{r['id']}.npy").astype(np.float32)
            res = model.predict_mel(mel, r["text"])
            r[name] = round(res["p_multi"], 4)
            r[name + "_flag"] = bool(res["multi"])
            if (k + 1) % 500 == 0:
                print(f"  {name}: {k + 1}/{len(rows)} ({time.time() - t0:.0f}s)", flush=True)
        print(f"{name}: {version}, threshold {thr:.4f}", flush=True)

    def flagged(sub, name):
        return f"{np.mean([r[name + '_flag'] for r in sub]):.1%}" if sub else "-"

    print("\nshare flagged multi (live -> staged):")
    groups = {"all": rows, **{k: [r for r in rows if r["kind"] == k] for k in VIDEO_KINDS}}
    for g, sub in groups.items():
        if sub:
            print(f"  {g:10s} n={len(sub):5d}  {flagged(sub, 'live')} -> {flagged(sub, 'staged')}")
    weak = [r for r in rows if r["label"] is None and r["songs"] >= 1]
    y = [int(r["songs"] >= 2) for r in weak]
    print(f"\nresolved, not hand-labelled (n={len(weak)}, {sum(y)} with 2+ songs): AUC of p_multi for 2+ songs "
          f"{auc(y, [r['live'] for r in weak])} -> {auc(y, [r['staged'] for r in weak])}")
    for g, cond in (("1 song", lambda r: r["songs"] == 1), ("2+ songs", lambda r: r["songs"] >= 2)):
        sub = [r for r in weak if cond(r)]
        print(f"  {g:9s} n={len(sub):5d} flagged {flagged(sub, 'live')} -> {flagged(sub, 'staged')}")
    print("hand-labelled (the network has seen these; in-sample):")
    for lab in ("multi", "single"):
        sub = [r for r in rows if r["label"] == lab]
        print(f"  {lab:9s} n={len(sub):5d} flagged {flagged(sub, 'live')} -> {flagged(sub, 'staged')}")
    unscored = [r for r in rows if r["label"] is None and r["songs"] == 0]
    print(f"not resolved yet (n={len(unscored)}): flagged {flagged(unscored, 'live')} -> {flagged(unscored, 'staged')}")
    changed = sorted(rows, key=lambda r: -abs(r["staged"] - r["live"]))[:15]
    print("\nbiggest changes (id, kind, songs, label, live -> staged):")
    for r in changed:
        print(f"  {r['id']:6d} {r['kind']:9s} songs={r['songs']} label={r['label']}  {r['live']:.3f} -> {r['staged']:.3f}")
    (staged / "replay.json").write_text(json.dumps([{k: v for k, v in r.items() if k != "text"} for r in rows]),
                                        encoding="utf-8")
    print(f"\nwrote {staged / 'replay.json'} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
