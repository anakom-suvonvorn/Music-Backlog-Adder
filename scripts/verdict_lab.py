"""Verdict experiments on saved held-out network scores (DETECTOR_ROADMAP phase 0b). Minutes, no GPU:

    .venv-train/Scripts/python.exe scripts/verdict_lab.py --oof data/detector/staging-p0 [--text "char+rules +weak"]

Input sets: the live verdict's 16 numbers ("base"), + D31's no-music features ("gap"), + every
chunk's clip score summarised ("chunks": decay-weighted mean as in the owner's Scam_Detect, mean,
count), + a caption text model's held-out score ("text", from scripts/caption_lab.py).
Models: logistic regression as live (C=1), tuned LR, a small MLP, shallow boosted trees.
Every number is from repeated 5-fold cross-validation (5 repeats), and each model is compared
with the live recipe on the SAME splits, so a difference smaller than the repeat-to-repeat
spread isn't mistaken for progress (D31's 0.01 was). Also prints the boundary report (phase 0a).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.exceptions import ConvergenceWarning  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, roc_auc_score  # noqa: E402
from sklearn.model_selection import GridSearchCV, StratifiedKFold  # noqa: E402
from sklearn.neural_network import MLPClassifier  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

from scripts import detector_report, detector_train as dt  # noqa: E402
from app.multisong.detector import signals  # noqa: E402

warnings.filterwarnings("ignore", category=ConvergenceWarning)
DECAY = 0.6


def chunk_features(logits: np.ndarray) -> list[float]:
    """All of a video's 60 s chunk scores, not just the top one: the owner's idea, and how
    Scam_Detect combines its windows (sorted, weights 1, 0.6, 0.36, ...)."""
    if logits is None or len(logits) == 0:
        return [0.0, 0.0, 0.0]
    s = np.sort(np.asarray(logits, dtype=float))[::-1]
    w = DECAY ** np.arange(s.size)
    return [float((s * w).sum() / w.sum()), float(s.mean()), float(np.log(s.size))]


def models() -> dict:
    inner = StratifiedKFold(n_splits=3, shuffle=True, random_state=11)
    return {
        "LR as live (C=1)": lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced")),
        "LR tuned": lambda: GridSearchCV(make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced")),
                                         {"logisticregression__C": [0.03, 0.1, 0.3, 1, 3]}, scoring="average_precision", cv=inner),
        "MLP (1 hidden layer)": lambda: GridSearchCV(make_pipeline(StandardScaler(), MLPClassifier(max_iter=3000, random_state=0)),
                                                     {"mlpclassifier__hidden_layer_sizes": [(8,), (16,)],
                                                      "mlpclassifier__alpha": [0.3, 1.0, 3.0, 10.0]},
                                                     scoring="average_precision", cv=inner),
        "boosted trees": lambda: GridSearchCV(HistGradientBoostingClassifier(learning_rate=0.05, max_iter=150, min_samples_leaf=10,
                                                                             l2_regularization=1.0, class_weight="balanced", random_state=0),
                                              {"max_depth": [2, 3]}, scoring="average_precision", cv=inner),
    }


def repeated_oof(make, X, y, repeats: int) -> list[np.ndarray]:
    outs = []
    for rep in range(repeats):
        oof = np.zeros(len(y))
        for tr, te in StratifiedKFold(n_splits=5, shuffle=True, random_state=100 + rep).split(X, y):
            m = make().fit(X[tr], y[tr])
            oof[te] = m.predict_proba(X[te])[:, 1]
        outs.append(oof)
    return outs


def flagged_by_group(y, scores, groups) -> dict:
    """At the live rule's operating point (70%+ of flagged are real multis), the share flagged per group."""
    order = np.argsort(-scores)
    prec = np.cumsum(y[order]) / np.arange(1, len(y) + 1)
    ok = np.where(prec >= 0.7)[0]
    thr = float(scores[order[ok[-1]]]) if ok.size else 0.5
    f = scores >= thr
    out = {"recall": round(float(f[y == 1].mean()), 3), "flag_rate_singles": round(float(f[y == 0].mean()), 3)}
    for g, m in groups.items():
        out[g] = round(float(f[m].mean()), 3) if m.any() else None
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--oof", required=True, help="a training run's folder holding oof.npz")
    ap.add_argument("--text", default=None, help="caption model name from text_lab/oof_text.json (default: best AP)")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--sets", default=None, help="comma-separated input sets to run (default: all)")
    ap.add_argument("--models", default=None, help="comma-separated model names to run (default: all)")
    args = ap.parse_args()
    t0 = time.time()

    clips = dt.load_clips()
    pos, neg, _pool = dt.split_labelled(clips)
    by_id = {c["id"]: c for c in pos + neg}
    cache = np.load(Path(args.oof) / "oof.npz", allow_pickle=True)
    # The run's own videos and labels: labelling goes on while experiments run, and newer labels
    # have no held-out network scores yet.
    keep = [k for k, i in enumerate(cache["ids"]) if int(i) in by_id]
    ids = [int(cache["ids"][k]) for k in keep]
    real = [by_id[i] for i in ids]
    y = np.array([int(cache["y"][k]) for k in keep])
    changed = sum(int(c["label"] == "multi") != v for c, v in zip(real, y))
    print(f"run had {len(cache['ids'])} videos; {len(ids)} still labelled; {changed} relabelled since "
          f"(kept as the run saw them); {len(by_id) - len(ids)} labelled since, left out", flush=True)
    cache = {k: (cache[k][keep] if k in ("clip", "nor", "probs", "chunks") else cache[k]) for k in cache.files}
    probs = list(cache["probs"])
    chunks = list(cache["chunks"]) if "chunks" in cache else [None] * len(real)
    print(f"{len(real)} videos ({int(y.sum())} multi); held-out network scores from {args.oof}", flush=True)

    print("\n=== Boundary curve on hand-marked videos (phase 0a) ===", flush=True)
    for gap_s in (3.0, 1.0):
        detector_report.print_report(detector_report.boundary_report(ids, probs, dt.STEP_S, 0.5, gap_s))

    peaks = [dt.peaks(p, 0.5) for p in probs]
    nov = np.array([signals.novelty_features(c["mel"]) for c in real])
    cap = np.array([signals.caption_features(signals.video_text(c["title"], c["caption"])) for c in real])
    base = np.array([signals.stack_features(cache["clip"][i], cache["nor"][i], len(peaks[i]), list(nov[i]), list(cap[i]))
                     for i in range(len(real))])
    gap_x, gap_info = dt.gap_feature_rows(real, probs, 0.5)
    sets = {"base": base, "base+gap": np.hstack([base, gap_x])}
    if chunks[0] is not None:
        ch = np.array([chunk_features(c) for c in chunks])
        sets["base+chunks"] = np.hstack([base, ch])
    text_path = ROOT / "data" / "detector" / "text_lab" / "oof_text.json"
    if text_path.exists():
        tx = json.loads(text_path.read_text(encoding="utf-8"))
        tmap = None
        if set(ids) <= set(tx["ids"]):
            pos_of = {i: k for k, i in enumerate(tx["ids"])}
            tmap = [pos_of[i] for i in ids]
        if tmap is not None:
            res = json.loads((text_path.parent / "results.json").read_text(encoding="utf-8"))["results"]
            name = args.text or max(res, key=lambda k: res[k]["ap"])
            t = np.array([[signals.logit(tx["scores"][name][k])] for k in tmap])
            sets["base+text"] = np.hstack([base, t])
            if "base+chunks" in sets:
                sets["base+chunks+text"] = np.hstack([sets["base+chunks"], t])
                sets["all"] = np.hstack([sets["base+chunks+text"], gap_x])
            print(f"text input: caption model '{name}' (held-out AP {res[name]['ap']})", flush=True)
        else:
            print("text_lab scores are for a different set of videos; rerun caption_lab.py", flush=True)

    has_gap = np.array([g["has_gap"] for g in gap_info])
    groups = {"singles with no-music parts": (y == 0) & has_gap, "singles without": (y == 0) & ~has_gap,
              "multis with no-music parts": (y == 1) & has_gap}

    print(f"\n=== Verdict: {args.repeats} x 5-fold, mean ± spread over repeats ===", flush=True)
    ref = repeated_oof(models()["LR as live (C=1)"], base, y, args.repeats)
    ref_ap = np.array([average_precision_score(y, o) for o in ref])
    ref_auc = np.array([roc_auc_score(y, o) for o in ref])
    results = {}
    want_sets = set(args.sets.split(",")) if args.sets else None
    want_models = set(args.models.split(",")) if args.models else None
    for set_name, X in sets.items():
        if want_sets and set_name not in want_sets and set_name != "base":
            continue
        for m_name, make in models().items():
            if want_models and m_name not in want_models:
                continue
            outs = ref if (set_name == "base" and m_name == "LR as live (C=1)") else repeated_oof(make, X, y, args.repeats)
            auc = np.array([roc_auc_score(y, o) for o in outs])
            apv = np.array([average_precision_score(y, o) for o in outs])
            row = {"auc": round(float(auc.mean()), 3), "auc_sd": round(float(auc.std()), 3),
                   "ap": round(float(apv.mean()), 3), "ap_sd": round(float(apv.std()), 3),
                   "ap_vs_live": round(float((apv - ref_ap).mean()), 3), "ap_wins": int((apv > ref_ap).sum()),
                   "auc_vs_live": round(float((auc - ref_auc).mean()), 3),
                   "groups": flagged_by_group(y, outs[0], groups)}
            results[f"{set_name} | {m_name}"] = row
            print(f"  {set_name:18s} {m_name:20s} AUC {row['auc']:.3f}±{row['auc_sd']:.3f}  AP {row['ap']:.3f}±{row['ap_sd']:.3f}"
                  f"  vs live AP {row['ap_vs_live']:+.3f} (better in {row['ap_wins']}/{args.repeats})"
                  f"  singles w/ talk flagged {row['groups']['singles with no-music parts']}  ({time.time() - t0:.0f}s)", flush=True)
    out = Path(args.oof) / ("verdict_lab.json" if not (args.sets or args.models or args.text) else
                            f"verdict_lab_{(args.text or 'default').replace(' ', '_').replace('+', 'p')}.json")
    out.write_text(json.dumps({"run_at": time.strftime("%Y-%m-%d %H:%M"), "repeats": args.repeats,
                               "group_sizes": {g: int(m.sum()) for g, m in groups.items()},
                               "results": results}, indent=1), encoding="utf-8")
    print(f"wrote {out}", flush=True)


if __name__ == "__main__":
    main()
