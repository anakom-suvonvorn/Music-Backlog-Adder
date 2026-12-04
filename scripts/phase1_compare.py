"""Compare phase 1 network variants (docs/DETECTOR_ROADMAP.md §5) on the same held-out videos:

    .venv-train/Scripts/python.exe scripts/phase1_compare.py [--dir data/detector/phase1] [--runs base,noise,v1-short,...]

Every run's held-out network scores go through the SAME verdict recipe (the live one: logistic
regression on the 16 stack inputs) on the SAME 5 x 5 splits, so the AP difference to the baseline
is paired. The "noise" run (same recipe, other seeds) shows how much a retrain moves on its own:
a variant has to beat that, not zero. Also collects each run's boundary report (spacing 3 s and
1 s) and head reports from its metrics.json. Writes <dir>/compare.json.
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

ORDER = ["base", "noise", "v1-short", "v2-gaps", "v3-inside", "v4-nomusic", "v5-identity", "v6-divider",
         "v5-w64", "v5-w128"]


def identity_features(nm, emb, step_s: float, win_s: float = 8.0) -> list[float]:
    """A first try at what phase 2 would give the verdict from the two new heads: (1) the biggest
    fingerprint distance between music stretches either side of a no-music gap (song A - gap -
    song B, which --gap-policy inside stops the boundary head from flagging), (2) the biggest
    distance between 8 s windows of music one window apart (a song change seen by the identity head)."""
    if nm is None or emb is None or not len(emb):
        return [0.0, 0.0]
    emb = np.asarray(emb, dtype=np.float32)
    sec = dr.per_second(np.asarray(nm, dtype=float), step_s)
    spans = signals.music_spans(float(sec.size), gaps.ranges_from(sec > 0.5, 3))

    def mean(a, b):
        i, j = int((a + 1) / step_s), min(len(emb), int((b - 1) / step_s))
        if j - i < 4:
            return None
        m = emb[i:j].mean(axis=0)
        return m / (np.linalg.norm(m) + 1e-6)

    def dist(x, y):
        return None if x is None or y is None else float(1 - x @ y)

    across = [d for (a1, b1), (a2, b2) in zip(spans, spans[1:]) if (d := dist(mean(a1, b1), mean(a2, b2))) is not None]
    win = []
    for a, b in spans:
        ms = [mean(t, t + win_s) for t in np.arange(a, b - win_s + 1e-6, win_s / 2)]
        win += [d for x, z in zip(ms, ms[2:]) if (d := dist(x, z)) is not None]
    return [max(across, default=0.0), max(win, default=0.0)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "data" / "detector" / "phase1"))
    ap.add_argument("--runs", default=None)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--base", default="base", help="the run everything is paired against (phase 3: live-s0)")
    args = ap.parse_args()
    base_dir = Path(args.dir)
    dt.DB = base_dir / "labels.db"
    names = args.runs.split(",") if args.runs else [n for n in ORDER if (base_dir / n / "oof.npz").exists()]
    names += [p.parent.name for p in sorted(base_dir.glob("*/oof.npz")) if p.parent.name not in names and not args.runs]

    clips = dt.load_clips()
    pos, neg, _ = dt.split_labelled(clips)
    real = pos + neg
    ids = [c["id"] for c in real]
    y = np.array([int(c["label"] == "multi") for c in real])
    nov = np.array([signals.novelty_features(c["mel"]) for c in real])
    cap = np.array([signals.caption_features(signals.video_text(c["title"], c["caption"])) for c in real])

    runs = {}
    for n in names:
        cache = np.load(base_dir / n / "oof.npz", allow_pickle=True)
        if [int(i) for i in cache["ids"]] != ids or list(cache["y"]) != list(y):
            print(f"{n}: different videos or labels from the snapshot, skipped", flush=True)
            continue
        probs = list(cache["probs"])
        pk = [dt.peaks(p, 0.5) for p in probs]
        X = np.array([signals.stack_features(cache["clip"][i], cache["nor"][i], len(pk[i]), list(nov[i]), list(cap[i]))
                      for i in range(len(real))])
        ident = None
        if "emb" in cache.files and cache["emb"][0] is not None and "nm" in cache.files and cache["nm"][0] is not None:
            ident = np.array([identity_features(cache["nm"][i], cache["emb"][i], dt.STEP_S) for i in range(len(real))])
        runs[n] = {"X": X, "probs": probs, "ident": ident, "clip": cache["clip"], "nor": cache["nor"],
                   "metrics": json.loads((base_dir / n / "metrics.json").read_text(encoding="utf-8"))}
    if args.base not in runs:
        raise SystemExit(f"no {args.base} run to compare against")
    runs = {args.base: runs.pop(args.base), **runs}  # first, so every AP is paired against it
    _, gap_info = dt.gap_feature_rows(real, runs[args.base]["probs"], 0.5)
    has_gap = np.array([g["has_gap"] for g in gap_info])
    groups = {"singles with no-music parts": (y == 0) & has_gap, "singles without": (y == 0) & ~has_gap,
              "multis with no-music parts": (y == 1) & has_gap}

    make = vl.models()["LR as live (C=1)"]
    marked = dr.marked_videos(dt.DB)
    out = {}
    ref_ap = None
    print(f"\n{len(real)} videos ({int(y.sum())} multi), verdict = live recipe, {args.repeats} x 5-fold, paired vs base")
    print(f"{'run':12s} {'clip AUC':>8s} {'nOR AUC':>8s} {'verdict AUC':>12s} {'verdict AP':>12s} {'AP vs base':>14s} "
          f"{'talk singles':>12s} | {'found <3s':>9s} {'3-6s':>5s} {'>=6s':>5s} {'prec':>5s} {'in-music FP':>11s} "
          f"{'edge FP':>7s} | {'found <3s @1s':>13s}")
    for n, r in runs.items():
        outs = vl.repeated_oof(make, r["X"], y, args.repeats)
        apv = np.array([average_precision_score(y, o) for o in outs])
        aucv = np.array([roc_auc_score(y, o) for o in outs])
        if ref_ap is None:
            ref_ap = apv
        fl = vl.flagged_by_group(y, np.mean(outs, axis=0), groups)
        b = r["metrics"].get("boundary_report") or {}
        b1 = r["metrics"].get("boundary_report_1s") or {}
        sp = b.get("changes_found_by_spacing", {})
        row = {"clip_auc": round(float(roc_auc_score(y, r["clip"])), 3), "noisy_or_auc": round(float(roc_auc_score(y, r["nor"])), 3),
               "verdict_auc": round(float(aucv.mean()), 3), "verdict_auc_sd": round(float(aucv.std()), 3),
               "verdict_ap": round(float(apv.mean()), 3), "verdict_ap_sd": round(float(apv.std()), 3),
               "ap_vs_base": round(float((apv - ref_ap).mean()), 3), "ap_wins_vs_base": int((apv > ref_ap).sum()),
               "flagged": fl, "boundary": b, "boundary_1s": b1, "heads": r["metrics"].get("heads", {}),
               "options": r["metrics"].get("options"), "synthetic": r["metrics"].get("synthetic_cuts")}
        out[n] = row
        share = lambda d, k: f"{d.get(k, {}).get('share') or 0:.0%}" if d else "-"
        row["boundary_inside"] = dr.boundary_report(ids, r["probs"], dt.STEP_S, 0.5, marked=marked, inside_only=True)
        if r["ident"] is not None:
            outs2 = vl.repeated_oof(make, np.hstack([r["X"], r["ident"]]), y, args.repeats)
            ap2 = np.array([average_precision_score(y, o) for o in outs2])
            row["with_identity_inputs"] = {
                "verdict_auc": round(float(np.mean([roc_auc_score(y, o) for o in outs2])), 3),
                "verdict_ap": round(float(ap2.mean()), 3), "ap_vs_base": round(float((ap2 - ref_ap).mean()), 3),
                "ap_wins_vs_base": int((ap2 > ref_ap).sum()),
                "flagged": vl.flagged_by_group(y, np.mean(outs2, axis=0), groups)}
        fp = b.get("false_peaks_at", {})
        print(f"{n:12s} {row['clip_auc']:8.3f} {row['noisy_or_auc']:8.3f} {row['verdict_auc']:7.3f}±{row['verdict_auc_sd']:.3f} "
              f"{row['verdict_ap']:7.3f}±{row['verdict_ap_sd']:.3f} {row['ap_vs_base']:+8.3f} ({row['ap_wins_vs_base']}/{args.repeats}) "
              f"{fl['singles with no-music parts']:12.1%} | {share(sp, '<3s'):>9s} {share(sp, '3-6s'):>5s} {share(sp, '>=6s'):>5s} "
              f"{b.get('precision') or 0:5.2f} {fp.get('inside music', 0):11d} {fp.get('music edge', 0):7d} | "
              f"{share(b1.get('changes_found_by_spacing', {}), '<3s'):>13s}", flush=True)
    print("\nsong changes INSIDE music only (fair to every gap policy): found by time to the next change, "
          "peak precision, false peaks at music edges / inside music")
    for n, row in out.items():
        bi = row["boundary_inside"]
        sp = bi["changes_found_by_spacing"]
        print(f"  {n:12s} {bi['changes_found']}/{bi['changes']}  <3s {sp['<3s']['share']:.0%}  3-6s {sp['3-6s']['share']:.0%}  "
              f">=6s {sp['>=6s']['share']:.0%}  precision {bi['precision']}  edge FP {bi['false_peaks_at']['music edge']}  "
              f"in-music FP {bi['false_peaks_at']['inside music']}")
    for n, row in out.items():
        if "with_identity_inputs" in row:
            w = row["with_identity_inputs"]
            print(f"  {n:12s} verdict + identity inputs: AUC {w['verdict_auc']}  AP {w['verdict_ap']} "
                  f"({w['ap_vs_base']:+.3f} vs base, better in {w['ap_wins_vs_base']}/{args.repeats})  "
                  f"talk singles {w['flagged']['singles with no-music parts']:.1%}")
    print("\ncurve at music edges (median, share over 0.5): different song across the gap | talk or same song")
    for n, row in out.items():
        e = row["boundary"].get("curve_at_music_edges", {})
        d, s = e.get("song differs across gap", {}), e.get("talk, or same song resumes", {})
        print(f"  {n:12s} {d.get('median')} ({d.get('share_over_0.5')}) | {s.get('median')} ({s.get('share_over_0.5')})")
    print("\nheads (held out):")
    for n, row in out.items():
        h = row["heads"]
        if h.get("no_music"):
            nm = h["no_music"]
            print(f"  {n:12s} no-music: head {nm.get('head')}  gap model {nm.get('gap model')}")
        if h.get("identity"):
            i = h["identity"]
            print(f"  {n:12s} identity: different vs same-song halves AUC {i.get('auc_all_different_vs_halves')}, "
                  f"across a gap {i.get('different, across a gap', {}).get('auc_vs_halves')}; median distance "
                  f"same {i['same_song_halves']['median_distance']} vs different "
                  f"{i.get('different, touching', {}).get('median_distance')}; real same-song neighbours {i['same_song_real_neighbours']}")
    # Single runs of one recipe differ by up to ~0.04 AP (v4 vs v5c, 2026-12-02), so compare recipes
    # by the mean over their seeds: runs whose options match apart from seed_offset.
    recipes: dict[str, list[str]] = {}
    for n, row in out.items():
        # Older runs recorded fewer options (base: none); fill the defaults they ran with.
        o = {"pieces": "legacy", "clean": False, "real_gaps": False, "policy": "legacy", "nm_head": False,
             "id_dim": 0, "crop_labels": False, "width": 96, "id_weight": 0.3, "id_detach": False,
             "enc_extra": False, "proj2": 0,
             **(row.get("options") or {})}
        o.pop("seed_offset", None)
        if not o["id_dim"]:
            o.pop("id_weight"), o.pop("id_detach")
        recipes.setdefault(json.dumps(o, sort_keys=True), []).append(n)
    print("\nrecipes (mean over seeds ± spread across seeds; n = runs):")
    summary = {}
    for key, members in recipes.items():
        def stat(f):
            v = np.array([f(out[m]) for m in members], dtype=float)
            return float(v.mean()), float(v.std(ddof=1)) if len(v) > 1 else float("nan")
        ap_m, ap_s = stat(lambda r: r["verdict_ap"])
        auc_m, auc_s = stat(lambda r: r["verdict_auc"])
        clip_m, clip_s = stat(lambda r: r["clip_auc"])
        found_m, found_s = stat(lambda r: r["boundary_inside"]["changes_found"])
        prec_m, _ = stat(lambda r: r["boundary_inside"]["precision"] or 0.0)
        edge_m, _ = stat(lambda r: r["boundary_inside"]["false_peaks_at"]["music edge"])
        talk_m, talk_s = stat(lambda r: r["flagged"]["singles with no-music parts"])
        summary[" + ".join(members)] = {"n": len(members), "verdict_ap": [round(ap_m, 3), round(ap_s, 3)],
                                        "verdict_auc": [round(auc_m, 3), round(auc_s, 3)], "clip_auc": [round(clip_m, 3), round(clip_s, 3)],
                                        "changes_found_inside": [round(found_m, 1), round(found_s, 1)],
                                        "precision_inside": round(prec_m, 3), "edge_fp": round(edge_m, 1),
                                        "talk_singles_flagged": [round(talk_m, 3), round(talk_s, 3)]}
        print(f"  {' + '.join(members):34s} n={len(members)}  AP {ap_m:.3f}±{ap_s:.3f}  AUC {auc_m:.3f}±{auc_s:.3f}  "
              f"clip {clip_m:.3f}±{clip_s:.3f}  changes {found_m:.0f}±{found_s:.0f} @ {prec_m:.2f}  edge FP {edge_m:.0f}  "
              f"talk singles {talk_m:.1%}±{talk_s:.1%}")
    out["_recipes"] = summary
    (base_dir / "compare.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"\nwrote {base_dir / 'compare.json'}")


if __name__ == "__main__":
    main()
