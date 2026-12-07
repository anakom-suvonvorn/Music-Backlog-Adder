"""Owner 2026-12-08, no training: read the existing divider networks' marks with the separate no-music
model's curve instead of their own shared no-music output. For each seed, takes <dir>/div-sN/oof.npz's
curve before the reading rule ('raw'), applies song_change_probs with <dir>/nm-only-sN's held-out
no-music curve, and writes <dir>/div-readnm-sN/ (oof.npz + metrics.json) for phase1_compare,
threshold_sweep and combo_lab. The network itself is unchanged (still trained with the shared lesson)."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import detector_train as dt  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="data/detector/phase3")
    ap.add_argument("--seeds", default="0,10,20")
    args = ap.parse_args()
    base = Path(args.dir)
    for s in args.seeds.split(","):
        div = np.load(base / f"div-s{s}" / "oof.npz", allow_pickle=True)
        nmo = np.load(base / f"nm-only-s{s}" / "oof.npz", allow_pickle=True)
        assert list(div["ids"]) == list(nmo["ids"]), "different videos"
        nm = [np.asarray(v, dtype=np.float32) for v in nmo["nm"]]
        probs = [dt.song_change_probs(np.asarray(r, dtype=np.float32), n) for r, n in zip(div["raw"], nm)]
        nor = np.array([dt.noisy_or(p) for p in probs])
        out = base / f"div-readnm-s{s}"
        out.mkdir(exist_ok=True)
        opts = json.loads(str(div["options"]))
        opts["nm_from"] = str(base / f"nm-only-s{s}") + " (re-read, no training)"
        keep = {k: div[k] for k in div.files if k not in ("probs", "nor", "nm", "options")}
        np.savez(out / "oof.npz", probs=np.array(probs + [None], dtype=object)[:-1], nor=nor,
                 nm=np.array(nm + [None], dtype=object)[:-1], options=json.dumps(opts), **keep)
        m = json.loads((base / f"div-s{s}" / "metrics.json").read_text(encoding="utf-8"))
        m_nm = json.loads((base / f"nm-only-s{s}" / "metrics.json").read_text(encoding="utf-8"))
        for k in ("boundary_report", "boundary_report_1s"):  # training-time reports: of the old reading, drop
            m.pop(k, None)
        m["heads"] = m_nm.get("heads", {})
        m["options"] = opts
        (out / "metrics.json").write_text(json.dumps(m), encoding="utf-8")
        print(f"div-readnm-s{s}: written ({len(probs)} videos)", flush=True)


if __name__ == "__main__":
    main()
