"""Where the boundary curve goes right and wrong, on the videos with hand-marked song sections
(DETECTOR_ROADMAP phase 0a). Used by detector_train.py after every run and by verdict_lab.py;
plain numpy, so either venv can run it.

- Changes found, split by how close the next change is (< 3 s / 3-6 s / >= 6 s): fast cuts are
  where the network was weakest (15% found on 2026-12-01).
- False peaks, split by where they sit: at a music/no-music edge, inside no music, inside music.
- How high the curve goes at music edges, split by whether the song differs across the gap (the
  current labels call that a change) or not (talk, or the same song resuming).
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np

from app.multisong.detector import signals

ROOT = Path(__file__).resolve().parent.parent
TOL_S = 1.0       # a peak this close to a marked change found it
EDGE_S = 3.0      # a peak this close to a music edge "belongs" to the edge
MIN_GAP_S = 3.0   # shorter unmarked stretches are pauses, as in sections_to_labels


def marked_videos(db_path: Path | None = None) -> dict[int, dict]:
    """{link_id: sections_to_labels(...) + {"secs": sorted sections}} for every video with marked sections."""
    db = sqlite3.connect(f"file:{db_path or ROOT / 'data' / 'backlog.db'}?mode=ro", uri=True)
    try:
        rows = db.execute("select link_id, data_json from training_labels "
                          "where task = 'multisong' and label in ('multi', 'single')").fetchall()
    finally:
        db.close()
    out = {}
    for lid, data in rows:
        d = json.loads(data or "{}")
        secs = d.get("sections")
        if not secs:
            continue
        dur = d.get("duration") or max(float(x["end"]) for x in secs)
        lab = signals.sections_to_labels(secs, dur)
        lab["secs"] = lab["sections"]
        out[lid] = lab
    return out


def _bucket(spacing: float) -> str:
    return "<3s" if spacing < 3 else ("3-6s" if spacing < 6 else ">=6s")


def boundary_report(ids: list[int], probs: list[np.ndarray], step_s: float, thr: float = 0.5,
                    min_gap_s: float = 3.0, marked: dict[int, dict] | None = None) -> dict:
    marked = marked if marked is not None else marked_videos()
    found: dict[str, list[int]] = {"<3s": [0, 0], "3-6s": [0, 0], ">=6s": [0, 0]}
    false_at = {"music edge": 0, "inside no music": 0, "inside music": 0}
    edge_p = {"song differs across gap": [], "talk, or same song resumes": []}
    tp = n_pred = 0
    n_videos = 0
    for lid, p in zip(ids, probs):
        lab = marked.get(lid)
        if lab is None or p.size == 0:
            continue
        n_videos += 1
        cuts = sorted(lab["cuts"])
        pred = signals.peaks(p, thr, step_s, min_gap_s)
        n_pred += len(pred)
        used = set()
        for k, t in enumerate(cuts):
            near = min([abs(t - u) for j, u in enumerate(cuts) if j != k] or [99.0])
            b = _bucket(near)
            found[b][1] += 1
            m = [j for j, q in enumerate(pred) if abs(q - t) <= TOL_S and j not in used]
            if m:
                used.add(m[0])
                found[b][0] += 1
                tp += 1
        gaps = [(a, b) for a, b in lab["gaps"] if b - a >= MIN_GAP_S]
        dur = max([b for _, b in lab["gaps"]] + [x["end"] for x in lab["sections"]] + [0.0])
        edges = [e for a, b in gaps for e in (a, b) if 0 < e < dur - 0.01]  # not the video's own start/end
        for j, q in enumerate(pred):
            if j in used:
                continue
            if any(abs(q - e) <= EDGE_S for e in edges):
                false_at["music edge"] += 1
            elif any(a <= q <= b for a, b in gaps):
                false_at["inside no music"] += 1
            else:
                false_at["inside music"] += 1
        # The curve at each music edge, by what's on the other side of the gap.
        secs = lab["secs"]
        for a, b in gaps:
            before = [s for s in secs if s["end"] <= a + 0.01]
            after = [s for s in secs if s["start"] >= b - 0.01]
            differs = bool(before and after and before[-1]["song"] != after[0]["song"])
            key = "song differs across gap" if differs else "talk, or same song resumes"
            for e in (a, b):
                lo, hi = int(max(0.0, e - 1.5) / step_s), int((e + 1.5) / step_s) + 1
                if 0 < e < dur - 0.01 and p[lo:hi].size:
                    edge_p[key].append(float(p[lo:hi].max()))
    return {
        "videos": n_videos, "threshold": thr, "min_gap_s": min_gap_s,
        "changes_found_by_spacing": {k: {"found": f, "of": n, "share": round(f / n, 3) if n else None}
                                     for k, (f, n) in found.items()},
        "changes_found": tp, "changes": sum(n for _, n in found.values()),
        "peaks": n_pred, "precision": round(tp / n_pred, 3) if n_pred else None,
        "false_peaks_at": false_at,
        "curve_at_music_edges": {k: {"n": len(v), "median": round(float(np.median(v)), 3) if v else None,
                                     "share_over_0.5": round(float(np.mean(np.array(v) > 0.5)), 3) if v else None}
                                 for k, v in edge_p.items()},
    }


def print_report(r: dict) -> None:
    s = r["changes_found_by_spacing"]
    print(f"  hand-marked videos {r['videos']}: changes found {r['changes_found']}/{r['changes']}, "
          f"peak precision {r['precision']} (threshold {r['threshold']}, spacing {r['min_gap_s']} s)", flush=True)
    print("    found, by time to the next change: " + ", ".join(
        f"{k} {v['found']}/{v['of']} ({v['share']:.0%})" for k, v in s.items() if v["of"]), flush=True)
    print(f"    false peaks at: {r['false_peaks_at']}", flush=True)
    print(f"    curve at music edges: {r['curve_at_music_edges']}", flush=True)
