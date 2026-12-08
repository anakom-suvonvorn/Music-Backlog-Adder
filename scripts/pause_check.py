"""Owner 2026-12-08: short pauses (no music under 3 s between two marked sections). How many there are,
by length; whether the separate no-music model sees them (its held-out curve, nm-only-sN); and where the
networks put their mark for a song change across one. No training. Writes <dir>/pause_check.json."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import detector_train as dt  # noqa: E402
from app.multisong.detector import signals  # noqa: E402

BUCKETS = [(0, 1), (1, 2), (2, 3), (3, 5), (5, 10), (10, 1e9)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "data" / "detector" / "phase3"))
    ap.add_argument("--nets", default="live,div-sepnm")
    ap.add_argument("--nm", default="nm-only", help="the separate no-music model's runs (<nm>-sN)")
    ap.add_argument("--out", default="pause_check.json")
    args = ap.parse_args()
    base = Path(args.dir)
    db = sqlite3.connect(f"file:{base / 'labels.db'}?mode=ro", uri=True)
    labs = {lid: json.loads(d) for lid, d in db.execute(
        "select link_id, data_json from training_labels where task = 'multisong'") if d}
    pauses = []  # (video, start, end, same song?, shorter neighbour, median section of the video)
    for lid, d in labs.items():
        if not d.get("sections") or not d.get("duration"):
            continue
        s = sorted((float(x["start"]), float(x["end"]), int(x["song"])) for x in d["sections"])
        med = float(np.median([b - a for a, b, _ in s]))
        for (a0, a1, sa), (b0, b1, sb) in zip(s, s[1:]):
            if b0 - a1 > 0.05:
                pauses.append((lid, a1, b0, sa == sb, min(a1 - a0, b1 - b0), med))
    step = dt.STEP_S
    out = {"pauses": len(pauses), "videos": len({p[0] for p in pauses}), "buckets": []}
    curves = {}
    for net in [args.nm] + args.nets.split(","):
        for s in (0, 10, 20):
            z = np.load(base / f"{net}-s{s}" / "oof.npz", allow_pickle=True)
            curves[(net, s)] = ({int(i): k for k, i in enumerate(z["ids"])}, z)
    for lo, hi in BUCKETS:
        m = [p for p in pauses if lo <= p[2] - p[1] < hi]
        row = {"from_s": lo, "to_s": None if hi > 1e8 else hi, "n": len(m), "different_song_after": sum(not p[3] for p in m),
               "videos": len({p[0] for p in m}), "in_fast_videos": sum(p[5] < 20 for p in m)}
        det, share = [], []
        for s in (0, 10, 20):
            idx, z = curves[(args.nm, s)]
            v = []
            for lid, a, b, *_ in m:
                if lid in idx:
                    nm = np.asarray(z["nm"][idx[lid]], dtype=float)
                    seg = nm[int(a / step):max(int(a / step) + 1, int(b / step))]
                    v.append((seg.max() > 0.5, (seg > 0.5).mean()))
            if v:
                det.append(np.mean([x[0] for x in v]))
                share.append(np.mean([x[1] for x in v]))
        row["no_music_model_sees"] = round(float(np.mean(det)), 3) if det else None
        row["share_of_pause_seconds"] = round(float(np.mean(share)), 3) if share else None
        out["buckets"].append(row)
    short = [p for p in pauses if p[2] - p[1] < 3 and not p[3]]
    out["changes_across_short_pauses"] = len(short)
    out["nets"] = {}
    for net in args.nets.split(","):
        found, inside, off, raw_found = [], [], [], []
        for s in (0, 10, 20):
            idx, z = curves[(net, s)]
            f = 0
            if "raw" in z.files and z["raw"][0] is not None:  # divider: marks before the "music both sides" check
                raw_found.append(sum(any(abs(t - (a + b) / 2) <= 3 for t in signals.peaks(np.asarray(z["raw"][idx[lid]], dtype=float), 0.5, step))
                                     for lid, a, b, *_ in short if lid in idx))
            for lid, a, b, *_ in short:
                if lid not in idx:
                    continue
                pk = signals.peaks(np.asarray(z["probs"][idx[lid]], dtype=float), 0.5, step)
                near = [t - (a + b) / 2 for t in pk if abs(t - (a + b) / 2) <= 3]
                if near:
                    f += 1
                    d = min(near, key=abs)
                    off.append(abs(d))
                    inside.append(a - 0.5 <= (a + b) / 2 + d <= b + 0.5)
            found.append(f)
        out["nets"][net] = {"found_within_3s": round(float(np.mean(found)), 1), "median_offset_s": round(float(np.median(off)), 2),
                            "mark_inside_pause": round(float(np.mean(inside)), 3),
                            "found_before_reading": round(float(np.mean(raw_found)), 1) if raw_found else None}
    (base / args.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
