"""Owner's question (2026-12-03 night): the length inputs use the 2nd and 3rd strongest song-change peaks,
why not the 1st? The 1st was left out because the "at least one change" input (noisy-OR over every
peak >= 0.15) already leans on it, but on the 441 videos the two only agree in rank at 0.60 (Spearman),
so it's tested here: the live kind of final formula with the 4 length inputs vs the same + the 1st
peak's height, on the app's network and the best one, every training run, 5-fold x 3 re-splits.

    .venv-train/Scripts/python.exe scripts/peak_test.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from joblib import Parallel, delayed  # noqa: E402
from sklearn.metrics import average_precision_score  # noqa: E402

from app.multisong.detector import signals  # noqa: E402
from scripts import combo_lab as cl, detector_train as dt, verdict_lab as vl  # noqa: E402


def first_peak(probs) -> float:
    p = np.asarray(probs, dtype=float)
    hs = [p[min(p.size - 1, int(round(t / dt.STEP_S)))] for t in signals.peaks(p, 0.2, dt.STEP_S)]
    return float(max(hs)) if hs else float(p.max() if p.size else 0.0)


def main() -> None:
    t0 = time.time()
    real, y, nov, cap, text, tname, gm, kinds, groups = cl.load_all()
    tasks = []
    for rname in ("base", "v2+ctx6+sections"):
        for run in cl.RECIPES[rname]:
            b = cl.blocks_for(run, real, y, nov, cap, text, gm, kinds)
            probs = np.load(cl.P1 / run / "oof.npz", allow_pickle=True)["probs"]
            p1 = np.array([[first_peak(p)] for p in probs])
            for label, X in (("caption + length (4 inputs, as live)", np.hstack([b["B"], b["T"], b["L"]])),
                             ("caption + length + the 1st peak", np.hstack([b["B"], b["T"], b["L"], p1]))):
                for model in (cl.MODELS[1], cl.MODELS[0]):
                    tasks.append((rname, run, label, model, X))
    outs = Parallel(n_jobs=12)(delayed(vl.repeated_oof)(vl.models()[m], X, y, 3) for *_, m, X in tasks)
    res: dict = {}
    for (rname, run, label, model, _), o in zip(tasks, outs):
        res.setdefault((rname, label, model), []).append(float(np.mean([average_precision_score(y, s) for s in o])))
    rows = [{"recipe": k[0], "inputs": k[1], "model": "mlp" if k[2].startswith("MLP") else "simple",
             "ap": round(float(np.mean(v)), 4), "per_run": [round(a, 3) for a in v]} for k, v in res.items()]
    for r in rows:
        print(f"  {r['ap']:.3f} {r['per_run']}  {r['recipe']:18s} {r['model']:6s} {r['inputs']}")
    (cl.OUT / "peak_test.json").write_text(json.dumps({"run_at": time.strftime("%Y-%m-%d %H:%M"), "rows": rows}, indent=1),
                                           encoding="utf-8")
    print(f"wrote peak_test.json ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
