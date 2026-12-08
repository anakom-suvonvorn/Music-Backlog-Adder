"""Owner 2026-12-08, no training: read the existing divider networks' marks with the separate no-music
model's curve instead of their own shared no-music output. For each seed, takes <dir>/div-sN/oof.npz's
curve before the reading rule ('raw'), applies song_change_probs with <dir>/nm-only-sN's held-out
no-music curve, and writes <dir>/div-readnm-sN/ (oof.npz + metrics.json) for phase1_compare,
threshold_sweep and combo_lab. The network itself is unchanged (still trained with the shared lesson).
--src div-sepnm --name div-sepnm3 --min-pause 3 (owner's short-pause question, 2026-12-08): the fair divider
read again, but no-music stretches shorter than 3 s don't count (as the training rule: under 3 s is a
pause inside music), so a brief "no music" from the no-music model can't erase a change across a short pause."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import detector_train as dt  # noqa: E402


def short_pauses_as_music(nm: np.ndarray, min_s: float) -> np.ndarray:
    """The no-music curve with every no-music stretch (over 0.5) shorter than min_s set to 0."""
    out = nm.copy()
    on = np.r_[False, nm > 0.5, False]
    starts, ends = np.flatnonzero(on[1:] & ~on[:-1]), np.flatnonzero(~on[1:] & on[:-1])
    for a, b in zip(starts, ends):
        if (b - a) * dt.STEP_S < min_s:
            out[a:b] = 0.0
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="data/detector/phase3")
    ap.add_argument("--seeds", default="0,10,20")
    ap.add_argument("--src", default="div", help="the divider runs to re-read (<src>-sN)")
    ap.add_argument("--name", default="div-readnm", help="output runs <name>-sN")
    ap.add_argument("--nm", default="nm-only", help="the separate no-music model's runs (<nm>-sN)")
    ap.add_argument("--min-pause", type=float, default=0.0, help="no-music stretches shorter than this (s) count as music")
    args = ap.parse_args()
    base = Path(args.dir)
    for s in args.seeds.split(","):
        div = np.load(base / f"{args.src}-s{s}" / "oof.npz", allow_pickle=True)
        nmo = np.load(base / f"{args.nm}-s{s}" / "oof.npz", allow_pickle=True)
        assert list(div["ids"]) == list(nmo["ids"]), "different videos"
        nm = [np.asarray(v, dtype=np.float32) for v in nmo["nm"]]
        read = [short_pauses_as_music(n, args.min_pause) for n in nm] if args.min_pause else nm
        probs = [dt.song_change_probs(np.asarray(r, dtype=np.float32), n) for r, n in zip(div["raw"], read)]
        nor = np.array([dt.noisy_or(p) for p in probs])
        out = base / f"{args.name}-s{s}"
        out.mkdir(exist_ok=True)
        opts = json.loads(str(div["options"]))
        opts["nm_from"] = str(base / f"{args.nm}-s{s}") + " (re-read, no training)"
        opts["read_min_pause_s"] = args.min_pause
        keep = {k: div[k] for k in div.files if k not in ("probs", "nor", "nm", "options")}
        np.savez(out / "oof.npz", probs=np.array(probs + [None], dtype=object)[:-1], nor=nor,
                 nm=np.array(nm + [None], dtype=object)[:-1], options=json.dumps(opts), **keep)
        m = json.loads((base / f"{args.src}-s{s}" / "metrics.json").read_text(encoding="utf-8"))
        m_nm = json.loads((base / f"{args.nm}-s{s}" / "metrics.json").read_text(encoding="utf-8"))
        for k in ("boundary_report", "boundary_report_1s"):  # training-time reports: of the old reading, drop
            m.pop(k, None)
        m["heads"] = m_nm.get("heads", {})
        m["options"] = opts
        (out / "metrics.json").write_text(json.dumps(m), encoding="utf-8")
        print(f"{args.name}-s{s}: written ({len(probs)} videos)", flush=True)


if __name__ == "__main__":
    main()
