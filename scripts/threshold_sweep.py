"""Song-change marks at every threshold (owner's idea, 2026-12-07): the page's "changes found" and
"edge false marks" were counted at one setting (a mark where the network's curve peaks above 0.5).
This re-counts the saved held-out curves of every run at many settings, no training, so each network
gets a whole curve of changes found against false marks, and a lower setting for the divider network
(few edge false marks) can be compared fairly with the others.

    .venv-train/Scripts/python.exe scripts/threshold_sweep.py [--dir data/detector/phase3] [--runs a,b]

Writes <dir>/threshold_sweep.json: {run: [{thr, found, of, peaks, precision, edge, inside_music, inside_no_music}]}.
Counts are the inside-music ones the page uses (detector_report.boundary_report, inside_only=True).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from scripts import detector_report as dr, detector_train as dt  # noqa: E402

THRESHOLDS = [round(x, 2) for x in np.arange(0.15, 0.851, 0.05)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "data" / "detector" / "phase3"))
    ap.add_argument("--runs", default=None)
    args = ap.parse_args()
    base = Path(args.dir)
    dt.DB = base / "labels.db"
    marked = dr.marked_videos(dt.DB)
    names = args.runs.split(",") if args.runs else sorted(p.parent.name for p in base.glob("*/oof.npz"))
    out_path = base / "threshold_sweep.json"
    out = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    for n in names:
        if n.startswith("nm-only"):
            continue  # its song-change outputs are untrained (it learns only no-music)
        c = np.load(base / n / "oof.npz", allow_pickle=True)
        ids, probs = [int(i) for i in c["ids"]], list(c["probs"])
        rows = []
        for t in THRESHOLDS:
            r = dr.boundary_report(ids, probs, dt.STEP_S, t, marked=marked, inside_only=True)
            fa = r["false_peaks_at"]
            rows.append({"thr": t, "found": r["changes_found"], "of": r["changes"], "peaks": r["peaks"],
                         "precision": r["precision"], "edge": fa["music edge"], "inside_music": fa["inside music"],
                         "inside_no_music": fa["inside no music"]})
        out[n] = rows
        at = {r["thr"]: r for r in rows}
        print(f"{n:20s} " + "  ".join(f"{t}:{at[t]['found']}/{at[t]['edge']}" for t in (0.3, 0.4, 0.5, 0.6)), flush=True)
    out_path.write_text(json.dumps(out), encoding="utf-8")
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
