"""Shapes of the caption model's formula (owner's notes, 2026-12-03 night). Live: logistic regression
over the e5 sentence model's 384 numbers + the 8 caption rules (scaled), trained on the labelled videos
plus "weak" rows (links the app resolved: 2+ songs = multi, 1 = single) at weight 0.3, penalty picked
by an inner check. Here: the same inputs into the simple formula at fixed penalties and into MLPs of
1-4 layers, with and without the weak rows; scored alone (AP on the labelled videos, 5-fold x 3
re-splits, near-identical captions kept in one fold), then the best few are fed to the final
decision formula on the app's network and the best network, to see if a better caption score
moves the thing that matters.

    .venv-train/Scripts/python.exe scripts/caption_shapes_lab.py [--jobs 16]

Labelled videos = the frozen phase 1 copy (so the final-decision step lines up); embeddings come from
the app's int8 encoder via caption_train's cache. Writes data/detector/phase2/shapes_caption.json and
one held-out score file per caption formula in data/detector/phase2/caption_oof/.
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
from sklearn.exceptions import ConvergenceWarning  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, roc_auc_score  # noqa: E402
from sklearn.model_selection import StratifiedGroupKFold  # noqa: E402
from sklearn.neural_network import MLPClassifier  # noqa: E402

from app.multisong.detector import signals  # noqa: E402
from scripts import caption_lab, caption_train, combo_lab as cl, detector_train as dt, verdict_lab as vl  # noqa: E402

warnings.filterwarnings("ignore", category=ConvergenceWarning)
OUTDIR = cl.OUT / "caption_oof"
LR_CS = (0.001, 0.003, 0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0)
SHAPES = [(16,), (64,), (256,), (64, 32), (128, 64), (256, 128), (128, 64, 32), (256, 128, 64), (128, 64, 32, 16)]
ALPHAS = (0.01, 0.1, 1.0, 10.0)
WEAK = (0.0, 0.3)


def configs() -> list[tuple]:
    out = [("lr", c, w) for c in LR_CS for w in WEAK]
    out += [("mlp", s, a, w) for s in SHAPES for a in ALPHAS for w in WEAK]
    return out


def name(cfg) -> str:
    weak = f"{'with' if cfg[-1] else 'without'} weak labels"
    if cfg[0] == "lr":
        return f"simple formula, penalty {1 / cfg[1]:g}, {weak}"
    return f"MLP {len(cfg[1])} layer{'s' if len(cfg[1]) > 1 else ''} {'-'.join(map(str, cfg[1]))}, penalty {cfg[2]:g}, {weak}"


def fit_score(cfg, X, y, w, tr, te) -> np.ndarray:
    mu, sd = X[tr].mean(0), X[tr].std(0)
    sd[sd == 0] = 1.0
    Z = (X - mu) / sd
    if cfg[0] == "lr":
        m = LogisticRegression(C=cfg[1], class_weight="balanced", max_iter=4000)
    else:
        m = MLPClassifier(hidden_layer_sizes=cfg[1], alpha=cfg[2], max_iter=1000, random_state=0)
    m.fit(Z[tr], y[tr], sample_weight=w[tr])
    p = m.predict_proba(Z[te])[:, 1].clip(1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))  # a logit, like the live caption model's output


def run_cfg(cfg, X, y, groups, n_real, repeats: int):
    """Held-out caption scores for the labelled videos, `repeats` re-splits."""
    w = np.where(np.arange(len(y)) < n_real, 1.0, cfg[-1])
    keep_weak = cfg[-1] > 0
    oofs = []
    for rep in range(repeats):
        oof = np.zeros(n_real)
        for tr, te in StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=rep).split(
                np.zeros(n_real), y[:n_real], groups[:n_real]):
            held = set(groups[te])
            weak = [j for j in range(n_real, len(y)) if groups[j] not in held] if keep_weak else []
            tr = np.concatenate([tr, weak]).astype(int)
            oof[te] = fit_score(cfg, X, y, w, tr, te)
        oofs.append(oof)
    return oofs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--jobs", type=int, default=16)
    ap.add_argument("--top", type=int, default=4, help="best N caption formulas (+ the live recipe) go into the final decision")
    ap.add_argument("--every", type=int, default=1, help="smoke test: keep every Nth formula only")
    args = ap.parse_args()
    t0 = time.time()
    dt.DB = cl.P1 / "labels.db"
    real = caption_lab.real_rows()
    weak = caption_lab.weak_rows({r["id"] for r in real})
    rows = real + weak
    n_real = len(real)
    texts = [r["text"] for r in rows]
    y = np.array([r["y"] for r in rows])
    groups = np.array([caption_lab.group_of(t) for t in texts])
    X = np.hstack([caption_train.embeddings(texts), np.array([signals.caption_features(t) for t in texts])])
    print(f"labelled {n_real} ({int(y[:n_real].sum())} multi), weak {len(weak)}; {X.shape[1]} inputs", flush=True)

    cfgs = configs()[::args.every]
    done = Parallel(n_jobs=args.jobs, verbose=2)(delayed(run_cfg)(c, X, y, groups, n_real, args.repeats) for c in cfgs)
    yr = y[:n_real]
    res = []
    for cfg, oofs in zip(cfgs, done):
        aps = [float(average_precision_score(yr, o)) for o in oofs]
        res.append({"name": name(cfg), "family": cfg[0], "weak": cfg[-1], "shape": list(cfg[1]) if cfg[0] == "mlp" else None,
                    "penalty": (1 / cfg[1]) if cfg[0] == "lr" else cfg[2], "ap": round(float(np.mean(aps)), 4),
                    "ap_per_resplit": [round(a, 3) for a in aps],
                    "auc": round(float(np.mean([roc_auc_score(yr, o) for o in oofs])), 4), "_oof": oofs[0]})
    res.sort(key=lambda r: -r["ap"])
    print(f"caption formulas done ({time.time() - t0:.0f}s); top 12:", flush=True)
    for r in res[:12]:
        print(f"  {r['ap']:.3f} {r['ap_per_resplit']}  {r['name']}", flush=True)

    # The live recipe (penalty picked inside, weak 0.3) as the reference, then the best few formulas
    # (best simple, best MLP, then the next best overall), each into the final decision.
    live = json.loads((ROOT / "data/detector/caption/oof.json").read_text(encoding="utf-8"))
    OUTDIR.mkdir(parents=True, exist_ok=True)
    feeds = {"live caption model (simple formula, penalty picked, weak 0.3; int8 encoder)": None}
    lpos = {i: k for k, i in enumerate(live["ids"])}
    if all(r["id"] in lpos for r in real):
        f = OUTDIR / "live.json"
        f.write_text(json.dumps({"ids": [r["id"] for r in real], "logit": [live["logit"][lpos[r["id"]]] for r in real]}))
        feeds = {"live caption model (simple formula, penalty picked, weak 0.3; int8 encoder)": f}
    else:
        feeds = {}
        print("  live caption oof.json covers other videos: skipping it as a reference", flush=True)
    feeds["phase 0 caption score (what every earlier table used)"] = None
    pick = [next(r for r in res if r["family"] == "lr"), next(r for r in res if r["family"] == "mlp")]
    pick += [r for r in res if r not in pick][:max(0, args.top - 2)]
    for k, r in enumerate(pick):
        f = OUTDIR / f"pick{k}.json"
        f.write_text(json.dumps({"ids": [x["id"] for x in real], "logit": [round(float(v), 4) for v in r["_oof"]]}))
        feeds[r["name"]] = f
    verdict = []
    for label, f in feeds.items():
        real_v, yv, nov, cap, text, _, gm, kinds, _groups = cl.load_all(f)
        for rname in ("base", "v2+ctx6+sections"):
            for run in cl.RECIPES[rname]:
                b = cl.blocks_for(run, real_v, yv, nov, cap, text, gm, kinds)
                for inp, model in (("BTL", cl.MODELS[1]), ("BT", cl.MODELS[0])):
                    Xv = np.hstack([b[k] for k in inp])
                    verdict.append((label, rname, run, inp, model, Xv, yv))
    print(f"final-decision fits: {len(verdict)}", flush=True)
    vres = Parallel(n_jobs=args.jobs)(delayed(vl.repeated_oof)(vl.models()[m], Xv, yv, 3) for *_, m, Xv, yv in verdict)
    table: dict = {}
    for (label, rname, run, inp, model, _, yv), outs in zip(verdict, vres):
        table.setdefault((label, rname, inp, model), []).append(float(np.mean([average_precision_score(yv, o) for o in outs])))
    vrows = [{"caption": k[0], "recipe": k[1], "inputs": k[2], "model": k[3], "ap": round(float(np.mean(v)), 4),
              "ap_per_run": [round(a, 3) for a in v]} for k, v in table.items()]
    for r in vrows:
        print(f"  {r['ap']:.3f} {r['ap_per_run']}  {r['recipe']:18s} {r['inputs']:4s} {r['model'][:4]}  caption: {r['caption']}", flush=True)
    for r in res:
        r.pop("_oof")
    (cl.OUT / "shapes_caption.json").write_text(json.dumps({
        "run_at": time.strftime("%Y-%m-%d %H:%M"), "n_real": n_real, "n_weak": len(weak), "repeats": args.repeats,
        "caption_formulas": res, "final_decision": vrows}, indent=1), encoding="utf-8")
    print(f"wrote {cl.OUT / 'shapes_caption.json'} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
