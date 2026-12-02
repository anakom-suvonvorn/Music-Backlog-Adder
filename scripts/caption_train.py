"""Train the caption sentence model (app/multisong/detector/caption.py) for the app.

    .venv-train/Scripts/python.exe scripts/caption_train.py [--repeats 5]

The recipe phase 0 picked (caption_lab "emb-e5+rules +weak", AP 0.625 alone): e5 embedding + the
8 caption rules -> logistic regression, trained on the labelled videos plus "weak" rows (links the
app resolved: 2+ songs = multi, 1 = single) at weight 0.3, C chosen by inner cross-validation.
Embeddings come from the app's own ONNX encoder (`caption.embed`), so this is exactly what serves.

Writes to data/detector/caption/:
- oof.json: each labelled video's held-out logit (5-fold, videos with near-identical text kept
  together), for training the verdict on a caption input it never saw fitted to its own label;
- caption_lr.json: the model fit on everything, what the app serves.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, roc_auc_score  # noqa: E402
from sklearn.model_selection import StratifiedGroupKFold  # noqa: E402

from app.multisong.detector import caption, signals  # noqa: E402
from scripts import caption_lab  # noqa: E402

CS = (0.1, 0.3, 1.0, 3.0, 10.0)


APP_PY = ROOT / ".venv" / "Scripts" / "python.exe"


def embed_in_app_venv(texts: list[str]) -> np.ndarray:
    """caption.embed run by the APP's interpreter, not this one: the int8 encoder gives slightly
    different numbers under different onnxruntime versions, and the app's is what serves."""
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory(dir=caption.CAPTION_DIR) as tmp:  # not the system temp: C: was full
        src, dst = Path(tmp) / "texts.json", Path(tmp) / "emb.npy"
        src.write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")
        subprocess.run([str(APP_PY), "-m", "app.multisong.detector.caption", str(src), str(dst)], cwd=ROOT, check=True)
        return np.load(dst)


def embeddings(texts: list[str]) -> np.ndarray:
    """Embeddings from the app's runtime, cached by text + encoder file + runtime (minutes per ~2k texts)."""
    cache = caption.CAPTION_DIR / "emb_cache.npz"
    tag = f"{caption.ENCODER.stat().st_mtime}:{caption.ENCODER.stat().st_size}:app-venv"
    keys = np.array([hashlib.md5(t.encode("utf-8")).hexdigest() for t in texts])
    have: dict[str, np.ndarray] = {}
    if cache.exists():
        c = np.load(cache)
        if str(c["tag"]) == tag:
            have = dict(zip(c["keys"], c["x"]))
    todo = [i for i, k in enumerate(keys) if k not in have]
    if todo:
        t0 = time.time()
        new = embed_in_app_venv([texts[i] for i in todo])
        have.update({keys[i]: v for i, v in zip(todo, new)})
        print(f"embedded {len(todo)} texts in {time.time() - t0:.0f}s", flush=True)
        np.savez(cache, tag=tag, keys=np.array(list(have)), x=np.array(list(have.values())))
    return np.array([have[k] for k in keys])


class Fit:
    """Scaler for the rules + LR, fit on some rows; `logit` scores any rows."""

    def __init__(self, emb, rules, y, w, idx, C):
        self.mean = rules[idx].mean(0)
        self.scale = rules[idx].std(0)
        self.scale[self.scale == 0] = 1.0
        self.clf = LogisticRegression(C=C, class_weight="balanced", max_iter=4000)
        self.clf.fit(self.x(emb, rules, idx), y[idx], sample_weight=w[idx])

    def x(self, emb, rules, idx):
        return np.hstack([emb[idx], (rules[idx] - self.mean) / self.scale])

    def logit(self, emb, rules, idx):
        return self.clf.decision_function(self.x(emb, rules, idx))


def choose_C(emb, rules, y, w, groups, tr, real_mask) -> float:
    """Inner 3-fold CV on the training part, judged on real labels only (as caption_lab)."""
    best, best_c = -1.0, 1.0
    inner = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=7)
    for C in CS:
        scores = []
        for a, b in inner.split(tr, y[tr], groups[tr]):
            b = np.array([j for j in tr[b] if real_mask[j]])
            if len(b) == 0 or len(set(y[b])) < 2:
                continue
            scores.append(average_precision_score(y[b], Fit(emb, rules, y, w, tr[a], C).logit(emb, rules, b)))
        if scores and np.mean(scores) > best:
            best, best_c = float(np.mean(scores)), C
    return best_c


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=5, help="CV repeats for the reported score (oof.json uses the first)")
    ap.add_argument("--weak-weight", type=float, default=0.3)
    ap.add_argument("--out", default=None, help="write oof.json + caption_lr.json here instead of the live "
                                                 "data/detector/caption/ (detector_train stages them this way)")
    ap.add_argument("--db", default=None, help="labels from this copy of backlog.db (as detector_train --db)")
    args = ap.parse_args()
    if args.db:
        from scripts import detector_train as dt
        dt.DB = Path(args.db)
    t0 = time.time()
    if not caption.encoder_available():
        sys.exit("no encoder: run scripts/caption_export.py first")

    real = caption_lab.real_rows()
    weak = caption_lab.weak_rows({r["id"] for r in real})
    rows = real + weak
    n_real = len(real)
    texts = [r["text"] for r in rows]
    y = np.array([r["y"] for r in rows])
    groups = np.array([caption_lab.group_of(t) for t in texts])
    real_mask = np.arange(len(rows)) < n_real
    w = np.where(real_mask, 1.0, args.weak_weight)
    emb = embeddings(texts)
    rules = np.array([signals.caption_features(t) for t in texts], dtype=np.float64)
    print(f"labelled {n_real} ({int(y[:n_real].sum())} multi), weak {len(weak)} ({int(y[n_real:].sum())} with 2+ songs)",
          flush=True)

    aps, aucs, first = [], [], None
    for rep in range(args.repeats):
        outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=rep)
        oof = np.zeros(n_real)
        for tr, te in outer.split(np.zeros(n_real), y[:n_real], groups[:n_real]):
            held = set(groups[te])  # weak rows sharing a test video's text would leak it
            tr = np.concatenate([tr, [j for j in range(n_real, len(rows)) if groups[j] not in held]]).astype(int)
            C = choose_C(emb, rules, y, w, groups, tr, real_mask)
            oof[te] = Fit(emb, rules, y, w, tr, C).logit(emb, rules, te)
        aps.append(average_precision_score(y[:n_real], oof))
        aucs.append(roc_auc_score(y[:n_real], oof))
        first = oof if first is None else first
        print(f"  repeat {rep}: AP {aps[-1]:.3f} AUC {aucs[-1]:.3f} ({time.time() - t0:.0f}s)", flush=True)

    every = np.arange(len(rows))
    C = choose_C(emb, rules, y, w, groups, every, real_mask)
    final = Fit(emb, rules, y, w, every, C)
    version = "caption-" + time.strftime("%Y%m%d-%H%M")
    out = Path(args.out) if args.out else caption.CAPTION_DIR
    out.mkdir(parents=True, exist_ok=True)
    weights = out / caption.WEIGHTS.name
    (out / "oof.json").write_text(json.dumps({
        "version": version, "ids": [r["id"] for r in real], "y": [int(v) for v in y[:n_real]],
        "logit": [round(float(v), 4) for v in first]}), encoding="utf-8")
    weights.write_text(json.dumps({
        "version": version, "trained_at": time.strftime("%Y-%m-%d %H:%M"), "encoder": "multilingual-e5-small int8",
        "counts": {"labelled": n_real, "labelled_multi": int(y[:n_real].sum()), "weak": len(weak)},
        "weak_weight": args.weak_weight, "C": C,
        "oof_ap": round(float(np.mean(aps)), 3), "oof_ap_sd": round(float(np.std(aps)), 3),
        "oof_auc": round(float(np.mean(aucs)), 3),
        "rules_mean": final.mean.tolist(), "rules_scale": final.scale.tolist(),
        "coef": final.clf.coef_[0].tolist(), "intercept": float(final.clf.intercept_[0])}), encoding="utf-8")
    # The app's own scoring path must agree with what was just fit.
    k = min(40, n_real)  # fresh embeddings from the app's runtime + the saved JSON weights, as the app computes it
    lr = json.loads(weights.read_text(encoding="utf-8"))
    check = caption.features_for(texts[:k], embed_in_app_venv(texts[:k]), lr) @ np.array(lr["coef"]) + lr["intercept"]
    diff = float(np.abs(check - final.logit(emb, rules, np.arange(k))).max())
    print(f"caption model {version}: held-out AP {np.mean(aps):.3f} ± {np.std(aps):.3f}, AUC {np.mean(aucs):.3f}; "
          f"final C={C}; app path vs fit max diff {diff:.2e} ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
