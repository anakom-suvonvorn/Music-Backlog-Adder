"""Phase 2 of the detector roadmap (docs/DETECTOR_ROADMAP.md §5, §8): what should the verdict read
from the no-music head? Verdict experiments in minutes on phase 1's held-out network scores, no GPU:

    .venv-train/Scripts/python.exe scripts/phase2_lab.py [--runs v4d-divider,v4d-seed2,...]

For each run with a no-music head, the live verdict recipe (LR, 5 x 5 splits) on input sets:
  plain        the live 16 inputs (as phase1_compare)
  +nm          + no-music share, number of music stretches, longest music stretch's share
  +gap(head)   + the D31 inputs (signals.gap_features), with no-music from the network's own head
               instead of the separate gap model, read off the song-change curve
  +gap(raw)    the same, read off the boundary head's own curve (divider runs: it fires at music
               edges, so music starts/stops carry their strength)
  +nm+gap      both
Paired against the base run's plain verdict (the live recipe) and against the run's own plain.
D31 tried the gap-model version on the old network and it hurt; the base run shows that again
as the reference. Writes data/detector/phase2/lab.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from sklearn.metrics import average_precision_score, roc_auc_score  # noqa: E402

from scripts import detector_report as dr, detector_train as dt, verdict_lab as vl  # noqa: E402
from app.multisong.detector import gaps, signals  # noqa: E402

P1 = ROOT / "data" / "detector" / "phase1"
OUT = ROOT / "data" / "detector" / "phase2"


def nm_basic(no_music: np.ndarray) -> list[float]:
    """Per-second no-music chance -> [share of no-music seconds, music stretches (/6), longest stretch's share]."""
    n = no_music.size
    if not n:
        return [0.0, 0.0, 0.0]
    spans = signals.music_spans(float(n), gaps.ranges_from(no_music >= signals.GAP_P, signals.GAP_MIN_S))
    longest = max((b - a for a, b in spans), default=0.0)
    return [float((no_music >= signals.GAP_P).mean()), min(len(spans), 6) / 6.0, longest / n]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="v4d-divider,v4d-seed2,v4-nomusic,v4-seed2,v4-seed3")
    ap.add_argument("--repeats", type=int, default=5)
    args = ap.parse_args()
    dt.DB = P1 / "labels.db"
    clips = dt.load_clips()
    pos, neg, _ = dt.split_labelled(clips)
    real = pos + neg
    ids = [c["id"] for c in real]
    y = np.array([int(c["label"] == "multi") for c in real])
    nov = np.array([signals.novelty_features(c["mel"]) for c in real])
    cap = np.array([signals.caption_features(signals.video_text(c["title"], c["caption"])) for c in real])
    make = vl.models()["LR as live (C=1)"]

    def plain(cache) -> np.ndarray:
        probs = list(cache["probs"])
        return np.array([signals.stack_features(cache["clip"][i], cache["nor"][i], len(dt.peaks(probs[i], 0.5)),
                                                list(nov[i]), list(cap[i])) for i in range(len(real))])

    def score(X):
        outs = vl.repeated_oof(make, X, y, args.repeats)
        return outs, np.array([average_precision_score(y, o) for o in outs]), np.array([roc_auc_score(y, o) for o in outs])

    base = np.load(P1 / "base" / "oof.npz", allow_pickle=True)
    assert [int(i) for i in base["ids"]] == ids
    base_x = plain(base)
    _, ref_ap, _ = score(base_x)
    # Groups from the old gap model's held-out scores, as phase1_compare (the same videos for every run).
    gap_x, gap_info = dt.gap_feature_rows(real, list(base["probs"]), 0.5)
    has_gap = np.array([g["has_gap"] for g in gap_info])
    groups = {"singles with no-music parts": (y == 0) & has_gap, "singles without": (y == 0) & ~has_gap,
              "multis with no-music parts": (y == 1) & has_gap, "multis without": (y == 1) & ~has_gap}
    results: dict = {}

    def report(run, name, X, own=None):
        outs, apv, aucv = score(X)
        fl = vl.flagged_by_group(y, np.mean(outs, axis=0), groups)
        row = {"ap": round(float(apv.mean()), 3), "ap_sd": round(float(apv.std()), 3), "auc": round(float(aucv.mean()), 3),
               "vs_base": round(float((apv - ref_ap).mean()), 3), "wins_vs_base": int((apv > ref_ap).sum()),
               "vs_own_plain": None if own is None else round(float((apv - own).mean()), 3),
               "wins_vs_own": None if own is None else int((apv > own).sum()), "n_inputs": X.shape[1], "flagged": fl}
        results.setdefault(run, {})[name] = row
        print(f"  {name:12s} n={X.shape[1]:2d}  AP {row['ap']:.3f}±{row['ap_sd']:.3f}  AUC {row['auc']:.3f}  "
              f"vs base {row['vs_base']:+.3f} ({row['wins_vs_base']}/{args.repeats})  "
              + (f"vs own plain {row['vs_own_plain']:+.3f} ({row['wins_vs_own']}/{args.repeats})  " if own is not None else "")
              + f"| flagged: singles {fl['flag_rate_singles']:.1%}, singles with talk {fl['singles with no-music parts']:.1%}, "
              f"multis {fl['recall']:.1%}", flush=True)
        return apv

    print("\nbase (reference: the live recipe; + the old gap model's D31 inputs)", flush=True)
    report("base", "plain", base_x)
    report("base", "+gap(model)", np.hstack([base_x, gap_x]), ref_ap)

    for run in args.runs.split(","):
        cache = np.load(P1 / run / "oof.npz", allow_pickle=True)
        assert [int(i) for i in cache["ids"]] == ids and list(cache["y"]) == list(y)
        if "nm" not in cache.files or cache["nm"][0] is None:
            print(f"{run}: no no-music head, skipped")
            continue
        probs = list(cache["probs"])
        raw = list(cache["raw"]) if "raw" in cache.files and cache["raw"][0] is not None else probs
        nm_sec = [gaps.no_music_track(c["mel"], dr.per_second(np.asarray(cache["nm"][i], dtype=float), dt.STEP_S))
                  for i, c in enumerate(real)]
        X = plain(cache)
        f_nm = np.array([nm_basic(s) for s in nm_sec])
        f_gap = np.array([signals.gap_features(probs[i], dt.STEP_S, nm_sec[i], c["mel"], 0.5) for i, c in enumerate(real)])
        f_raw = np.array([signals.gap_features(raw[i], dt.STEP_S, nm_sec[i], c["mel"], 0.5) for i, c in enumerate(real)])
        print(f"\n{run} ({json.loads(str(cache['options'])).get('policy')})", flush=True)
        own = report(run, "plain", X)
        report(run, "+nm", np.hstack([X, f_nm]), own)
        report(run, "+gap(head)", np.hstack([X, f_gap]), own)
        if raw is not probs:
            report(run, "+gap(raw)", np.hstack([X, f_raw]), own)
        report(run, "+nm+gap", np.hstack([X, f_nm, f_gap]), own)
        if raw is not probs:
            report(run, "+nm+gap(raw)", np.hstack([X, f_nm, f_raw]), own)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "lab.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"\nwrote {OUT / 'lab.json'}")


if __name__ == "__main__":
    main()
