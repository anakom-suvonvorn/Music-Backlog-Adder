"""Count the detector network's learned numbers part by part, for every network shape a phase 1 run used
(owner's ask, 2026-12-03 night: a diagram detailed enough to understand the whole detector from it).
Builds each DetectorNet from the run's saved options (no training) and writes
data/detector/phase2/net_parts.json, which scripts/build_guide_data.py ships to the guide.

    .venv-train/Scripts/python.exe scripts/net_parts.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import detector_train as dt  # noqa: E402

P1 = ROOT / "data" / "detector" / "phase1"
OUT = ROOT / "data" / "detector" / "phase2" / "net_parts.json"
LIVE = {"width": 96, "nm_head": False, "id_dim": 0, "id_detach": False, "enc_extra": False, "proj2": 0,
        "tcn_layers": 5, "id_branch": "head", "nm_branch": "head", "nm_detach": False}


def count(m) -> int:
    return sum(p.numel() for p in m.parameters()) if m is not None else 0


def parts(o: dict) -> dict:
    net = dt.DetectorNet(o["width"], nomusic=o["nm_head"], id_dim=o["id_dim"], id_detach=o["id_detach"],
                         enc_extra=o["enc_extra"], proj2=o["proj2"], tcn_layers=o["tcn_layers"], id_branch=o["id_branch"],
                         nm_branch=o["nm_branch"], nm_detach=o["nm_detach"])
    p = {"encoder": count(net.enc), "projection": count(net.proj), "time layers": count(net.tcn),
         "song-change head": count(net.boundary), "multi-song head": count(net.attn) + count(net.clip),
         "no-music head": count(net.nomusic), "fingerprint head": count(net.ident),
         "fingerprint's own time layers": count(getattr(net, "id_tcn", None)),
         "fingerprint's own projection": count(getattr(net, "id_proj", None)),
         "no-music output's own time layers": count(getattr(net, "nm_tcn", None)),
         "no-music output's own projection": count(getattr(net, "nm_proj", None))}
    p = {k: v for k, v in p.items() if v}
    assert sum(p.values()) == count(net), "a part is missing from the count"
    return {"parts": p, "total": count(net),
            "encoder_blocks": [[1, 16], [16, 32], [32, 64], [64, 64]], "pools": [[2, 2], [2, 2], [2, 2], [2, 1]],
            "enc_extra": o["enc_extra"], "flat": 64 * (dt.N_MELS // 16), "proj2": o["proj2"], "width": o["width"],
            "dilations": [2 ** i for i in range(o["tcn_layers"])], "tcn_kernel": 5,
            "reach_s": round(sum(2 * 2 ** i for i in range(o["tcn_layers"])) * dt.STEP_S, 1),
            "id_dim": o["id_dim"], "id_branch": o["id_branch"] if o["id_dim"] else None,
            "id_detach": bool(o["id_dim"] and o["id_detach"])}


def main() -> None:
    comp = json.loads((P1 / "compare.json").read_text(encoding="utf-8"))
    shapes, of_run = {}, {}
    for run, r in comp.items():
        if run.startswith("_"):
            continue
        o = dict(LIVE, **{k: v for k, v in (r.get("options") or {}).items() if k in LIVE})
        key = json.dumps(o, sort_keys=True)
        if key not in shapes:
            shapes[key] = parts(o)
        of_run[run] = key
    keys = list(shapes)
    out = {"step_s": dt.STEP_S, "frame_s": dt.FRAME_S, "n_mels": dt.N_MELS, "chunk_s": dt.CHUNK_FRAMES * dt.FRAME_S,
           "shapes": [shapes[k] | {"options": json.loads(k)} for k in keys],
           "shape_of_run": {run: keys.index(k) for run, k in of_run.items()},
           "live": keys.index(json.dumps(LIVE, sort_keys=True)) if json.dumps(LIVE, sort_keys=True) in keys else None}
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    for s in out["shapes"]:
        print(s["total"], s["parts"])
    print(f"wrote {OUT}: {len(keys)} shapes for {len(of_run)} runs")


if __name__ == "__main__":
    main()
