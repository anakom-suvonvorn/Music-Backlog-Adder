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
                    min_gap_s: float = 3.0, marked: dict[int, dict] | None = None,
                    inside_only: bool = False) -> dict:
    """inside_only: count only song changes inside continuous music (not the two cuts the
    current labels put at the edges of song A - gap - song B), so a network trained not to fire
    at music edges (--gap-policy inside/divider) isn't scored as missing them. Peaks there then
    count as music-edge false peaks for every network alike."""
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
        if inside_only:
            big = [(a, b) for a, b in lab["gaps"] if b - a >= MIN_GAP_S]
            cuts = [t for t in cuts if not any(abs(t - a) < 0.05 or abs(t - b) < 0.05 for a, b in big)]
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


# ------------------------------------------------- phase 1 heads (DETECTOR_ROADMAP 1d, 1e)

def _auc(pos: list[float], neg: list[float]) -> float | None:
    """Chance a random positive scores above a random negative (ties count half). Numpy only."""
    if not pos or not neg:
        return None
    a, b = np.asarray(pos, dtype=float), np.asarray(neg, dtype=float)
    gt = (a[:, None] > b[None, :]).mean()
    eq = (a[:, None] == b[None, :]).mean()
    return round(float(gt + 0.5 * eq), 3)


def per_second(steps: np.ndarray, step_s: float) -> np.ndarray:
    n = int(steps.size * step_s)
    idx = (np.arange(steps.size) * step_s).astype(int)
    keep = idx < n
    s = np.bincount(idx[keep], weights=steps[keep].astype(float), minlength=n)
    c = np.bincount(idx[keep], minlength=n)
    return s / np.maximum(c, 1)


def nomusic_report(ids, nm_list, step_s: float, marked: dict, other: dict | None = None,
                   max_music_flagged: float = 0.02, edge_s: int = 1) -> dict:
    """The no-music head on hand-marked videos it never saw, per second, scored the way
    gap_train scores the gap model (seconds next to a marked edge left out): AUC, and the share
    of no-music seconds caught at the threshold that flags at most 2% of music. `other` (link ->
    per-second probs, e.g. the gap model's held-out ones) is scored on the same seconds."""
    rows = {"head": ([], [])}
    if other:
        rows["gap model"] = ([], [])
    n_vid = 0
    for lid, nm in zip(ids, nm_list):
        lab = marked.get(lid)
        if lab is None or nm is None or not len(nm):
            continue
        sec = per_second(np.asarray(nm, dtype=float), step_s)
        o = other.get(lid) if other else None
        if other and o is None:
            continue
        n = sec.size if o is None else min(sec.size, len(o))
        y = np.zeros(n, dtype=bool)
        usable = np.ones(n, dtype=bool)
        for a, b in lab["gaps"]:
            y[int(np.ceil(a)):int(np.floor(b))] = True
            for e in (a, b):
                usable[max(0, int(e) - edge_s):int(e) + edge_s + 1] = False
        n_vid += 1
        for name, src in (("head", sec), ("gap model", o)):
            if name in rows:
                v = np.asarray(src[:n], dtype=float)
                rows[name][0].extend(v[usable & y].tolist())
                rows[name][1].extend(v[usable & ~y].tolist())
    out = {"videos": n_vid}
    for name, (pos, neg) in rows.items():
        if not pos or not neg:
            out[name] = None
            continue
        thr = float(np.quantile(neg, 1 - max_music_flagged))
        out[name] = {"auc": _auc(pos, neg), "no_music_seconds": len(pos), "music_seconds": len(neg),
                     f"caught_at_{max_music_flagged:.0%}_music_flagged": round(float(np.mean(np.array(pos) > thr)), 3)}
    return out


def identity_report(ids, emb_list, step_s: float, marked: dict, trim_s: float = 1.0, min_s: float = 2.5,
                    half_min_s: float = 16.0) -> dict:
    """The song-identity head on hand-marked videos it never saw: the distance (1 - cosine)
    between mean fingerprints of two stretches, and how well it tells "a different song" from
    "the same song" (AUC). Different: neighbouring sections of different songs, split by whether
    a gap of 3 s+ lies between (where the boundary head can't see both sides). Same: the first and
    second half of every section of 16 s+ (the same song, different parts: what a jump-cut or
    verse -> chorus looks like), since neighbouring same-song sections are rare (3 on 2026-12-01);
    those few real ones are listed too."""
    diff = {"across a gap": [], "touching": []}
    same_halves: list[float] = []
    same_real: list[float] = []
    for lid, emb in zip(ids, emb_list):
        lab = marked.get(lid)
        if lab is None or emb is None or not len(emb):
            continue
        emb = np.asarray(emb, dtype=np.float32)

        def mean_of(a_s, b_s):
            a, b = int((a_s + trim_s) / step_s), int((b_s - trim_s) / step_s)
            if b_s - a_s < min_s or b <= a or a >= len(emb):
                return None
            m = emb[a:min(b, len(emb))].mean(axis=0)
            return m / (np.linalg.norm(m) + 1e-6)

        def dist(x, y):
            return None if x is None or y is None else float(1 - x @ y)

        secs = sorted(lab["secs"], key=lambda s: s["start"])
        for s1, s2 in zip(secs, secs[1:]):
            d = dist(mean_of(s1["start"], s1["end"]), mean_of(s2["start"], s2["end"]))
            if d is None:
                continue
            if s1["song"] == s2["song"]:
                same_real.append(d)
            else:
                diff["across a gap" if s2["start"] - s1["end"] >= MIN_GAP_S else "touching"].append(d)
        for s in secs:
            if s["end"] - s["start"] >= half_min_s:
                mid = (s["start"] + s["end"]) / 2
                d = dist(mean_of(s["start"], mid), mean_of(mid, s["end"]))
                if d is not None:
                    same_halves.append(d)
    med = lambda v: round(float(np.median(v)), 3) if v else None
    out = {"same_song_halves": {"n": len(same_halves), "median_distance": med(same_halves)},
           "same_song_real_neighbours": [round(d, 3) for d in same_real]}
    for g, v in diff.items():
        out[f"different, {g}"] = {"n": len(v), "median_distance": med(v), "auc_vs_halves": _auc(v, same_halves)}
    out["auc_all_different_vs_halves"] = _auc(diff["across a gap"] + diff["touching"], same_halves)
    return out
