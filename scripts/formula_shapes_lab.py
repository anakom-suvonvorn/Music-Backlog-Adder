"""Shapes of the final decision formula (owner's notes, 2026-12-03 night): the MLP was only ever one
hidden layer of 8 or 16; try 1-4 layers with different widths per layer and penalty strengths, plus
other model families (random forest, extra-random trees, SVM, nearest neighbours). No GPU, uses each
phase 1 run's held-out network scores, same inputs as combo_lab.py:

    .venv-train/Scripts/python.exe scripts/formula_shapes_lab.py [--recipes base,v2+ctx6+sections] [--jobs 16]

Two kinds of number per cell (network recipe x input set):
- landscape: every fixed shape scored on 5-fold x 3 re-splits x each training run of the recipe. The
  best of ~180 fixed shapes is flattered by luck (it's the max of many noisy numbers);
- fair pick: the shape is chosen INSIDE each training split by a 3-fold inner check, then scored on
  the held-out fifth; once with the old choice (1 layer, 8/16 units, penalty 0.3-10) and once with
  every MLP shape. This is the honest "would deeper help" number.
Writes data/detector/phase2/<out>.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import warnings
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from joblib import Parallel, delayed  # noqa: E402
from sklearn.ensemble import ExtraTreesClassifier, HistGradientBoostingClassifier, RandomForestClassifier  # noqa: E402
from sklearn.exceptions import ConvergenceWarning  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, roc_auc_score  # noqa: E402
from sklearn.model_selection import StratifiedKFold  # noqa: E402
from sklearn.neighbors import KNeighborsClassifier  # noqa: E402
from sklearn.neural_network import MLPClassifier  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402
from sklearn.svm import SVC  # noqa: E402

from scripts import combo_lab as cl  # noqa: E402

warnings.filterwarnings("ignore", category=ConvergenceWarning)

SHAPES = [(4,), (8,), (16,), (32,), (64,),
          (8, 8), (16, 8), (16, 16), (32, 16), (32, 32), (64, 32),
          (8, 16, 12), (16, 12, 8), (16, 16, 16), (32, 16, 8), (32, 32, 32), (64, 32, 16),
          (16, 16, 16, 16), (32, 16, 8, 4), (32, 32, 32, 32), (64, 32, 16, 8)]
ALPHAS = [0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
OLD_MLP = [("mlp", (w,), a) for w in (8, 16) for a in (0.3, 1.0, 3.0, 10.0)]  # what the "MLP" column always was


def configs() -> list[tuple]:
    out = [("lr", c) for c in (0.001, 0.003, 0.01, 0.03, 0.1, 0.3, 1.0, 3.0)]
    out += [("mlp", s, a) for s in SHAPES for a in ALPHAS]
    out += [(fam, d, leaf) for fam in ("forest", "extra") for d in (3, 6, None) for leaf in (1, 5, 15)]
    out += [("boost", d) for d in (2, 3)]
    out += [("svm", c) for c in (0.3, 1.0, 3.0, 10.0)]
    out += [("knn", k) for k in (5, 15, 31)]
    return out


def make(cfg: tuple):
    fam = cfg[0]
    if fam == "lr":
        return make_pipeline(StandardScaler(), LogisticRegression(C=cfg[1], max_iter=3000, class_weight="balanced"))
    if fam == "mlp":
        return make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=cfg[1], alpha=cfg[2],
                                                             max_iter=3000, random_state=0))
    if fam in ("forest", "extra"):
        cls = RandomForestClassifier if fam == "forest" else ExtraTreesClassifier
        return cls(n_estimators=300, max_depth=cfg[1], min_samples_leaf=cfg[2], max_features="sqrt",
                   class_weight="balanced_subsample", random_state=0, n_jobs=1)
    if fam == "boost":
        return HistGradientBoostingClassifier(learning_rate=0.05, max_iter=150, min_samples_leaf=10, max_depth=cfg[1],
                                              l2_regularization=1.0, class_weight="balanced", random_state=0)
    if fam == "svm":
        return make_pipeline(StandardScaler(), SVC(C=cfg[1], kernel="rbf", class_weight="balanced"))
    if fam == "knn":
        return make_pipeline(StandardScaler(), KNeighborsClassifier(n_neighbors=cfg[1], weights="distance"))
    raise ValueError(cfg)


def score(m, X) -> np.ndarray:
    last = m.steps[-1][1] if hasattr(m, "steps") else m
    return m.decision_function(X) if isinstance(last, SVC) else m.predict_proba(X)[:, 1]


def name(cfg: tuple) -> str:
    fam = cfg[0]
    if fam == "lr":
        return f"simple formula, penalty {1 / cfg[1]:g}"  # 1/C: on the same scale as the MLP's alpha
    if fam == "mlp":
        return f"MLP {len(cfg[1])} layer{'s' if len(cfg[1]) > 1 else ''} {'-'.join(map(str, cfg[1]))}, penalty {cfg[2]:g}"
    if fam in ("forest", "extra"):
        return f"{'random forest' if fam == 'forest' else 'extra-random trees'} depth {cfg[1] or 'any'} leaf {cfg[2]}"
    if fam == "boost":
        return f"boosted trees depth {cfg[1]}"
    if fam == "svm":
        return f"SVM (curved boundary) C {cfg[1]:g}"
    return f"nearest neighbours k {cfg[1]}"


def landscape(cfg, X, y, repeats: int):
    aps, aucs = [], []
    for rep in range(repeats):
        oof = np.zeros(len(y))
        for tr, te in StratifiedKFold(n_splits=5, shuffle=True, random_state=100 + rep).split(X, y):
            oof[te] = score(make(cfg).fit(X[tr], y[tr]), X[te])
        aps.append(average_precision_score(y, oof))
        aucs.append(roc_auc_score(y, oof))
    return float(np.mean(aps)), float(np.mean(aucs))


def fair_fold(cands, X, y, tr, te):
    """Pick the shape on the training part only (3-fold inner AP), refit it, score the held-out part."""
    inner = StratifiedKFold(n_splits=3, shuffle=True, random_state=11)
    best, best_ap = None, -1.0
    for cfg in cands:
        oof = np.zeros(len(tr))
        for a, b in inner.split(X[tr], y[tr]):
            oof[b] = score(make(cfg).fit(X[tr][a], y[tr][a]), X[tr][b])
        ap = average_precision_score(y[tr], oof)
        if ap > best_ap:
            best, best_ap = cfg, ap
    return te, score(make(best).fit(X[tr], y[tr]), X[te]), best


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--recipes", default="base,v2+ctx6+sections")
    ap.add_argument("--inputs", default="BTL,BTN")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--fair-inputs", default="BTL", help="input sets that also get the fair (nested) pick")
    ap.add_argument("--jobs", type=int, default=16)
    ap.add_argument("--out", default="shapes_verdict.json")
    ap.add_argument("--every", type=int, default=1, help="smoke test: keep every Nth shape only")
    args = ap.parse_args()
    t0 = time.time()
    real, y, nov, cap, text, tname, gm, kinds, groups = cl.load_all()
    cfgs = configs()[::args.every]
    cells, tasks = {}, []
    for rname in args.recipes.split(","):
        runs = [r for r in cl.RECIPES[rname] if (cl.P1 / r / "oof.npz").exists()]
        for run in runs:
            b = cl.blocks_for(run, real, y, nov, cap, text, gm, kinds)
            for inp in args.inputs.split(","):
                X = np.hstack([b[k] for k in inp])
                cells[(rname, run, inp)] = X
                tasks += [(rname, run, inp, i) for i in range(len(cfgs))]
    print(f"{len(cfgs)} shapes x {len(cells)} (run, inputs) = {len(tasks)} tasks of 5 x {args.repeats} fits", flush=True)
    done = Parallel(n_jobs=args.jobs, verbose=2)(
        delayed(landscape)(cfgs[i], cells[(r, run, inp)], y, args.repeats) for r, run, inp, i in tasks)
    land: dict = {}
    for (r, run, inp, i), (a, u) in zip(tasks, done):
        land.setdefault((r, inp, i), []).append((run, a, u))
    rows = []
    for (r, inp, i), got in land.items():
        cfg = cfgs[i]
        rows.append({"recipe": r, "inputs": inp, "family": cfg[0], "name": name(cfg),
                     "shape": list(cfg[1]) if cfg[0] == "mlp" else None, "penalty": cfg[2] if cfg[0] == "mlp" else None,
                     "ap": round(float(np.mean([a for _, a, _ in got])), 4),
                     "ap_per_run": [round(a, 3) for _, a, _ in got], "auc": round(float(np.mean([u for *_, u in got])), 4)})
    rows.sort(key=lambda x: -x["ap"])
    print(f"landscape done ({time.time() - t0:.0f}s)", flush=True)

    # Fair pick: 1 re-split (the inner search is ~100x the work), every training run of the recipe.
    all_mlp = [c for c in cfgs if c[0] == "mlp"]
    choices = (("1 layer of 8 or 16 (as before)", OLD_MLP), ("any MLP shape (1-4 layers)", all_mlp),
               ("simple formula, penalty picked", [c for c in cfgs if c[0] == "lr"]))
    jobs = []
    for (rname, run, inp), X in cells.items():
        if inp not in args.fair_inputs.split(","):
            continue
        folds = list(StratifiedKFold(n_splits=5, shuffle=True, random_state=100).split(X, y))
        for label, cands in choices:
            if cands:
                jobs += [((rname, run, inp, label), cands, X, tr, te) for tr, te in folds]
    print(f"fair picks: {len(jobs)} outer folds", flush=True)
    res = Parallel(n_jobs=args.jobs, verbose=2)(delayed(fair_fold)(c, X, y, tr, te) for _, c, X, tr, te in jobs)
    by: dict = {}
    for (key, *_), (te, s, best) in zip(jobs, res):
        by.setdefault(key, []).append((te, s, best))
    fair = []
    for (rname, run, inp, label), parts in by.items():
        oof = np.zeros(len(y))
        for te, s, _ in parts:
            oof[te] = s
        fair.append({"recipe": rname, "run": run, "inputs": inp, "choice": label,
                     "ap": round(float(average_precision_score(y, oof)), 4), "picked": [name(b) for *_, b in parts]})
        print(f"  fair {rname} {run} {inp} {label}: AP {fair[-1]['ap']:.3f}  picked {fair[-1]['picked']}", flush=True)
    summary = {}
    for f in fair:
        summary.setdefault(f"{f['recipe']} | {f['inputs']} | {f['choice']}", []).append(f["ap"])
    out = {"run_at": time.strftime("%Y-%m-%d %H:%M"), "caption_model": tname, "repeats": args.repeats,
           "rows": rows, "fair": fair,
           "fair_summary": {k: {"ap": round(float(np.mean(v)), 4), "per_run": v} for k, v in summary.items()}}
    (cl.OUT / args.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    for r in args.recipes.split(","):
        for inp in args.inputs.split(","):
            rr = [x for x in rows if x["recipe"] == r and x["inputs"] == inp]
            print(f"\n=== {r} {inp}: top 15 fixed shapes, then best per family ===")
            for x in rr[:15]:
                print(f"  {x['ap']:.3f} {x['ap_per_run']}  {x['name']}")
            for fam in ("lr", "mlp", "forest", "extra", "boost", "svm", "knn"):
                b = max((x for x in rr if x["family"] == fam), key=lambda x: x["ap"], default=None)
                if b:
                    print(f"  best {fam:6s} {b['ap']:.3f}  {b['name']}")
    print("\nfair picks:")
    for k, v in out["fair_summary"].items():
        print(f"  {k}: {v['ap']:.3f} {v['per_run']}")
    print(f"wrote {cl.OUT / args.out} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
