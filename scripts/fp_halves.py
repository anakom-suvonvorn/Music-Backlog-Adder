"""Owner 2026-12-08: the fingerprint's halves test with 13 s sections (two 6.5 s halves, the least the
separate model's 6 s slices need) next to the 16 s one (kept from the in-network test's 8 s windows).
No training: the saved held-out fingerprints (<version>/oof.npz) and fold models (short stretches).
Same held-out groups and pairs as fingerprint_lab. Writes data/detector/fingerprint/halves13.json."""
import argparse
import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fingerprint_lab as fl  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--versions", default="v1b,tile")
    ap.add_argument("--db", default=str(fl.ROOT / "data" / "detector" / "labels-20261204.db"))
    args = ap.parse_args()
    import torch
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    clips, _segs, marked, keyed, every = fl.build(Path(args.db))
    by = {c["id"]: c for c in clips}
    mels = {c["id"]: c["mel"] for c in clips}
    vids = [c["id"] for c in clips]
    fold = fl.fold_of_videos([s for s in every if s[2] - s[1] >= 6.5], vids, 5)
    out = {}
    for ver in args.versions.split(","):
        d = fl.ROOT / "data" / "detector" / "fingerprint" / ver
        z = np.load(d / "oof.npz", allow_pickle=True)
        tracks = {int(v): (e.astype(np.float32), c) for v, e, c in zip(z["ids"], z["emb"], z["centres"])}
        res = {}
        for hm in (16.0, 13.0):
            rng = random.Random(0)
            pbf = {f: fl.eval_pairs(marked, keyed, {v for v in vids if fold[v] == f}, rng, half_min_s=hm) for f in range(5)}
            short = {}
            for f in range(5):
                net = fl.make_model().to(device)
                net.load_state_dict(torch.load(d / f"fold{f}.pt", map_location=device))
                net.eval()
                short.update(fl.short_embeds(net, mels, pbf[f], device))
            pairs = [p for f in range(5) for p in pbf[f]]
            msim, bsim = fl.track_sim(tracks, short), fl.baseline_sim(by)
            m, b = fl.score(pairs, msim, (bsim,)), fl.score(pairs, bsim, (msim,))
            halves = [p for p in pairs if p[0] == "halves"]
            res[f"{int(hm)} s"] = {"halves pairs": len(halves), "model": m["halves vs different neighbours"],
                                  "no-learning method": b["halves vs different neighbours"]}
            if hm == 13.0:  # only the sections the 13 s rule adds (13-16 s long)
                new = [p for p in halves if p[2][2] - p[2][1] < 8.0]
                diff_nb = [p for p in pairs if p[0] in ("across a pause", "touching") and not p[1]]
                for name, sim in (("model", msim), ("no-learning method", bsim)):
                    pos = [s for s in (sim(p[2], p[3]) for p in new if bsim(p[2], p[3]) is not None and msim(p[2], p[3]) is not None) if s is not None]
                    neg = [s for s in (sim(p[2], p[3]) for p in diff_nb if bsim(p[2], p[3]) is not None and msim(p[2], p[3]) is not None) if s is not None]
                    res["13-16 s sections only"] = res.get("13-16 s sections only", {"pairs": len(pos)})
                    res["13-16 s sections only"][name] = fl.auc(pos, neg)
        out[ver] = res
        print(ver, json.dumps(res), flush=True)
    (fl.ROOT / "data" / "detector" / "fingerprint" / "halves13.json").write_text(json.dumps(out, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
