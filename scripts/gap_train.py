"""Train the no-music gap model from the songs marked on /train/multisong (whatever no song
covers is no music, D29):

    .venv-train/Scripts/python.exe scripts/gap_train.py [--out DIR]

Logistic regression on `gaps.second_features`, seconds long, so training takes seconds. Shazam
matches add weak "this is music" examples, but misses can't serve as "no music": most of them
are music Shazam doesn't know, and they look no different from hits (see D28).

A wrongly skipped part can lose a song, so the threshold is picked for safety on videos held out
from training, and the model only goes live if a threshold like that exists. Anything else leaves
the previous model in place.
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
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

from app import config  # noqa: E402
from app.multisong.detector import gaps, signals  # noqa: E402
from app.multisong.detector.gaps import GAP_MIN_SECONDS, GAP_MIN_VIDEOS  # noqa: E402

FEATS = config.DATA_DIR / "detector" / "features"
WINDOWS = config.DATA_DIR / "detector" / "windows"
MANIFEST = config.DATA_DIR / "detector" / "manifest.jsonl"
EDGE_S = 1          # seconds beside a marked edge are ambiguous, since the mark is by hand
WEAK_WEIGHT = 0.3   # a Shazam match is good evidence of music, but it isn't a person's label
MAX_MUSIC_FLAGGED = 0.02   # share of labelled music seconds a threshold may call a gap
MAX_HITS_SKIPPED = 0.01    # share of Shazam-recognised windows it may skip entirely
MIN_RECALL = 0.2           # below this it isn't worth having
K = 5


def load_labels(db_path: Path) -> dict[int, list[list[float]]]:
    """No-music ranges per video, from songs marked on /train/multisong: what no song covers.
    Also reads ranges from the short-lived /train/gaps page (task 'gaps'), which the user did
    label with; where a video has both, its song marks win."""
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = db.execute("select link_id, data_json from training_labels where task = 'multisong'").fetchall()
        old = db.execute("select link_id, label, data_json from training_labels "
                         "where task = 'gaps' and label in ('gaps', 'clean')").fetchall()
    finally:
        db.close()
    out = {lid: json.loads(data or "{}").get("gaps", []) if label == "gaps" else [] for lid, label, data in old}
    for lid, data in rows:
        d = json.loads(data or "{}")
        if d.get("sections") and d.get("duration"):
            out[lid] = [list(g) for g in signals.sections_to_labels(d["sections"], d["duration"])["gaps"]]
    return out


def load_hit_windows() -> dict[int, list[dict]]:
    """Fingerprinted videos' recognised windows, from the manifest and the side files."""
    out: dict[int, list[dict]] = {}
    if MANIFEST.exists():
        with MANIFEST.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    if r.get("windows"):
                        out[r["link_id"]] = r["windows"]
    if WINDOWS.exists():
        for p in WINDOWS.glob("*.json"):
            if p.stem.isdigit():
                out[int(p.stem)] = json.loads(p.read_text(encoding="utf-8"))
    return {k: [w for w in v if w.get("key")] for k, v in out.items()}


def labelled_seconds(x: np.ndarray, marks: list[list[float]]) -> tuple[np.ndarray, np.ndarray]:
    """(y, usable) per second: y is True inside a gap; seconds next to an edge aren't used."""
    y = np.zeros(x.shape[0], dtype=bool)
    usable = np.ones(x.shape[0], dtype=bool)
    for a, b in marks:
        y[int(np.ceil(a)):int(np.floor(b))] = True
        for edge in (a, b):
            usable[max(0, int(edge) - EDGE_S):int(edge) + EDGE_S + 1] = False
    return y, usable


def weak_music_seconds(n: int, hits: list[dict]) -> np.ndarray:
    """The middle 4 s of each recognised window. A 10 s window can match with talk in it, so
    only the part most likely to be what matched counts."""
    mask = np.zeros(n, dtype=bool)
    for w in hits:
        mask[int(w["start"]) + 3:int(w["start"]) + 7] = True
    return mask


def fit(X: np.ndarray, y: np.ndarray, w: np.ndarray) -> dict:
    scaler = StandardScaler().fit(X)
    lr = LogisticRegression(max_iter=2000, class_weight="balanced", C=1.0)
    lr.fit(scaler.transform(X), y, sample_weight=w)
    return {"mean": scaler.mean_.tolist(), "scale": scaler.scale_.tolist(),
            "coef": lr.coef_[0].tolist(), "intercept": float(lr.intercept_[0])}


def load_data(db: Path, features: Path, quiet: bool = False):
    """(labels, clips, with_gaps, marked_seconds, hits, weak); clips/weak map link -> second_features."""
    labels = load_labels(db)
    clips: dict[int, np.ndarray] = {}
    for lid in labels:
        p = features / f"{lid}.npy"
        if p.exists():
            clips[lid] = gaps.second_features(np.load(p).astype(np.float32))
    with_gaps = [lid for lid in clips if labels[lid]]
    marked = sum(b - a for lid in with_gaps for a, b in labels[lid])
    hits = load_hit_windows()
    weak: dict[int, np.ndarray] = {}
    for lid, wins in hits.items():
        p = features / f"{lid}.npy"
        if wins and lid not in labels and p.exists():
            weak[lid] = gaps.second_features(np.load(p).astype(np.float32))
    return labels, clips, with_gaps, marked, hits, weak


def held_out(labels, clips, with_gaps, hits, weak) -> dict[int, np.ndarray]:
    """No-music chance per second for every video the gap model learns from, each scored by a
    model that never saw it. Also used by detector_train.py, so the verdict learns how much to
    trust gap scores from scores like the ones it'll get on new videos (not in-sample ones)."""
    # Every video is held out exactly once. Gap videos are dealt out evenly, or a fold could have none.
    k = min(K, len(with_gaps))
    fold = {lid: i % k for i, lid in enumerate(sorted(with_gaps))}
    for i, lid in enumerate(sorted(set(clips) - set(with_gaps)) + sorted(weak)):
        fold[lid] = i % k
    # Held-out probabilities per video, made with the same code the app runs.
    held: dict[int, np.ndarray] = {}
    for f in range(k):
        X, y, w = training_rows(labels, clips, hits, weak, fold, f)
        m = fit(X, y, w)
        for lid, x in list(clips.items()) + list(weak.items()):
            if fold[lid] == f:
                held[lid] = gaps.smoothed_probs(x, m)
    return held


def training_rows(labels, clips, hits, weak, fold: dict | None = None, skip_fold: int | None = None):
    xs, ys, ws = [], [], []
    for lid, x in clips.items():
        if fold is None or fold[lid] != skip_fold:
            y, usable = labelled_seconds(x, labels[lid])
            xs.append(x[usable]); ys.append(y[usable]); ws.append(np.ones(int(usable.sum())))
    for lid, x in weak.items():
        if fold is None or fold[lid] != skip_fold:
            mask = weak_music_seconds(x.shape[0], hits[lid])
            xs.append(x[mask]); ys.append(np.zeros(int(mask.sum()), dtype=bool))
            ws.append(np.full(int(mask.sum()), WEAK_WEIGHT))
    return np.concatenate(xs), np.concatenate(ys), np.concatenate(ws)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=gaps.MODEL_DIR)
    ap.add_argument("--db", type=Path, default=config.DB_PATH)
    ap.add_argument("--features", type=Path, default=FEATS)
    args = ap.parse_args()

    labels, clips, with_gaps, marked, hits, weak = load_data(args.db, args.features)
    print(f"{len(clips)} videos marked, {len(with_gaps)} with no-music parts, {marked:.0f} s of them", flush=True)
    if len(with_gaps) < GAP_MIN_VIDEOS or marked < GAP_MIN_SECONDS:
        print(f"Not enough yet: needs {GAP_MIN_VIDEOS} videos with no-music parts and {GAP_MIN_SECONDS} s of them. "
              "Nothing changed.", flush=True)
        return 1
    print(f"{len(weak)} fingerprinted videos as weak music examples", flush=True)
    held = held_out(labels, clips, with_gaps, hits, weak)

    def evaluate(thr: float) -> dict:
        gap_total = gap_caught = music_total = music_flagged = 0
        hit_total = hit_skipped = 0
        songs: dict[tuple[int, str], bool] = {}
        for lid, p in held.items():
            mask = np.zeros(p.size, dtype=bool)
            for a, b in gaps.ranges_from(p >= thr):
                mask[int(a):int(b)] = True
            if lid in clips:
                y, usable = labelled_seconds(clips[lid], labels[lid])
                gap_total += int((y & usable).sum())
                gap_caught += int((y & usable & mask).sum())
                music_total += int((~y & usable).sum())
                music_flagged += int((~y & usable & mask).sum())
            for w in hits.get(lid, []):
                a, b = int(w["start"]), int(w["start"]) + signals.WINDOW_S
                skipped = bool(mask[a:b].all()) and b <= mask.size
                hit_total += 1
                hit_skipped += skipped
                # A song is only lost if every window that heard it would have been skipped.
                key = (lid, w["key"])
                songs[key] = songs.get(key, True) and skipped
        return {"threshold": round(thr, 3), "gap_recall": gap_caught / max(gap_total, 1),
                "music_flagged": music_flagged / max(music_total, 1), "hit_windows": hit_total,
                "hit_windows_skipped": hit_skipped, "songs": len(songs),
                "songs_lost": sum(songs.values())}

    candidates = [evaluate(t) for t in np.arange(0.30, 0.96, 0.05)]
    for c in candidates:
        print(f"  thr {c['threshold']:.2f}: gaps caught {c['gap_recall']:.0%}, music flagged "
              f"{c['music_flagged']:.1%}, hit windows skipped {c['hit_windows_skipped']}/{c['hit_windows']}, "
              f"songs lost {c['songs_lost']}/{c['songs']}", flush=True)
    safe = [c for c in candidates if c["music_flagged"] <= MAX_MUSIC_FLAGGED
            and c["hit_windows_skipped"] <= MAX_HITS_SKIPPED * max(c["hit_windows"], 1)
            and c["songs_lost"] <= MAX_HITS_SKIPPED * max(c["songs"], 1)]
    if safe:
        # Near-equal catch rates: take the strictest threshold, since skipping music can lose a song.
        best = max(c["gap_recall"] for c in safe)
        chosen = max((c for c in safe if c["gap_recall"] >= best - 0.02), key=lambda c: c["threshold"])
    else:
        chosen = min(candidates, key=lambda c: c["music_flagged"])
    why = None
    if not safe:
        why = "no threshold was safe enough, so it could skip real music"
    elif chosen["gap_recall"] < MIN_RECALL:
        why = f"at a safe threshold it only catches {chosen['gap_recall']:.0%} of gaps"

    args.out.mkdir(parents=True, exist_ok=True)
    version = time.strftime("gaps-%Y%m%d-%H%M")
    metrics = {**chosen, "live": why is None, "why": why, "version": version,
               "gap_videos": len(with_gaps), "videos": len(clips), "weak_videos": len(weak),
               "gap_seconds": round(marked),
               # Every threshold tried, for the system guide's trade-off slider (docs/guide).
               "candidates": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in c.items()}
                              for c in candidates]}
    if why is None:
        X, y, w = training_rows(labels, clips, hits, weak)
        model = {**fit(X, y, w), "threshold": chosen["threshold"], "version": version,
                 "features": gaps.FEATURE_NAMES}
        tmp = args.out / "gap_model.tmp"
        tmp.write_text(json.dumps(model), encoding="utf-8")
        tmp.replace(args.out / "gap_model.json")
        print(f"Live: {version} at threshold {chosen['threshold']:.2f}", flush=True)
    else:
        print(f"Not going live, since {why}. The previous model stays.", flush=True)
    (args.out / "metrics.json").write_text(json.dumps(metrics, indent=1), encoding="utf-8")
    return 0 if why is None else 1  # the /train page says "live" on 0, so that has to be true


if __name__ == "__main__":
    sys.exit(main())
