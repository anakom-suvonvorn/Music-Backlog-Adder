"""Real examples for the experiments page's fingerprint drawings (owner's notes, 2026-12-07: "show what
each part is actually like", attention, the checks, the 7 numbers). Writes docs/guide/data/fp_examples.js:

  pairs     every test pair's likeness, from the separate fingerprint model (first design, held-out
            models) and from the no-learning method, on the same pairs; the scores are checked against
            data/detector/fingerprint/v1b/results.json
  groups    how the held-out groups came out (videos sharing a song kept together)
  video     one hand-marked multi-song video: sections, pauses, a sound-picture overview, the network's
            song-change curve and no-music curve (held-out training runs), the likeness square, and the
            comparisons at predicted changes and pauses
  slices    two real 6 s slices of that video through the held-out fingerprint model, part by part
  clip      the live network's clip-head attention over that video's chunks (the live model learned
            from every labelled video, this one included)

    .venv-train/Scripts/python.exe scripts/guide_fp_examples.py [--video LINK_ID]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from scripts import detector_report as dr, detector_train as dt, fingerprint_lab as fl  # noqa: E402
from app.multisong.detector import features, gaps, signals  # noqa: E402

DB = ROOT / "data" / "detector" / "labels-20261204.db"
FPD = ROOT / "data" / "detector" / "fingerprint" / "v1b"
P3 = ROOT / "data" / "detector" / "phase3"
OUT = ROOT / "docs" / "guide" / "data" / "fp_examples.js"


def q(a, k=3):
    return [round(float(x), k) for x in np.asarray(a).ravel()]


def qi(a, lo=None, hi=None):
    """0-99 integers for a picture."""
    a = np.asarray(a, dtype=float)
    lo = a.min() if lo is None else lo
    hi = a.max() if hi is None else hi
    return np.clip(np.round((a - lo) / (hi - lo + 1e-9) * 99), 0, 99).astype(int).tolist()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", type=int, default=0)
    args = ap.parse_args()
    import torch
    clips, segs, marked, keyed, every = fl.build(DB)
    by = {c["id"]: c for c in clips}
    vids = [c["id"] for c in clips]
    long_segs = [s for s in every if s[2] - s[1] >= 6.5]
    fold = fl.fold_of_videos(long_segs, vids, 5)
    rng = random.Random(0)
    pairs_by_fold = {f: fl.eval_pairs(marked, keyed, {v for v in vids if fold[v] == f}, rng) for f in range(5)}

    # ---- held-out groups: which videos had to stay together
    uf = fl.UF()
    first = {}
    for v, _a, _b, ident in long_segs:
        if ident in first:
            uf.union(("v", first[ident]), ("v", v))
        else:
            first[ident] = v
    gsize = defaultdict(int)
    for v in vids:
        gsize[uf.find(("v", v))] += 1
    sizes = sorted(gsize.values(), reverse=True)
    groups = {"videos": len(vids), "groups": len(sizes), "alone": sum(1 for s in sizes if s == 1),
              "together": sum(s for s in sizes if s > 1), "biggest": sizes[:8],
              "per_fold": [sum(1 for v in vids if fold[v] == f) for f in range(5)]}

    # ---- every pair, model and no-learning
    z = np.load(FPD / "oof.npz", allow_pickle=True)
    tracks = {int(i): (np.asarray(e, dtype=np.float32), np.asarray(c, dtype=float)) for i, e, c in zip(z["ids"], z["emb"], z["centres"])}
    mels = {c["id"]: c["mel"] for c in clips}
    nets = {}
    short = {}
    for f in range(5):
        net = fl.make_model()
        net.load_state_dict(torch.load(FPD / f"fold{f}.pt", map_location="cpu"))
        net.eval()
        nets[f] = net
        short.update(fl.short_embeds(net, mels, pairs_by_fold[f], "cpu"))
    msim, bsim = fl.track_sim(tracks, short), fl.baseline_sim(by)
    raw = defaultdict(lambda: {"same": [], "diff": [], "bsame": [], "bdiff": []})
    for f in range(5):
        for kind, same, x, y in pairs_by_fold[f]:
            a, b = msim(x, y), bsim(x, y)
            if a is None or b is None:
                continue
            d = raw[kind]
            d["same" if same else "diff"].append(round(a, 3))
            d["bsame" if same else "bdiff"].append(round(b, 3))
    halves = {"same": raw["halves"]["same"], "diff": raw["across a pause"]["diff"] + raw["touching"]["diff"],
              "bsame": raw["halves"]["bsame"], "bdiff": raw["across a pause"]["bdiff"] + raw["touching"]["bdiff"]}
    pairs = {"halves": halves, "other video": raw["other video"], "across a pause": raw["across a pause"], "touching": raw["touching"]}
    res = json.loads((FPD / "results.json").read_text(encoding="utf-8"))["model"]
    print("check vs results.json:", {k: (fl.auc(v["same"], v["diff"])) for k, v in pairs.items()},
          {k: (v if isinstance(v, (int, float)) else v["auc"]) for k, v in res.items()})

    # ---- the example video
    live = np.load(P3 / "live-s0" / "oof.npz", allow_pickle=True)
    valve = np.load(P3 / "nm-head-valve-s0" / "oof.npz", allow_pickle=True)
    lidx = {int(i): k for k, i in enumerate(live["ids"])}
    cands = []
    for v, lab in marked.items():
        c = by.get(v)
        if c is None or v not in lidx or v not in tracks:
            continue
        dur = c["mel"].shape[0] * dt.FRAME_S
        secs = sorted(lab["secs"], key=lambda s: s["start"])
        pause = sum(1 for a, b in zip(secs, secs[1:]) if b["start"] - a["end"] >= 3)
        touch = sum(1 for a, b in zip(secs, secs[1:]) if b["start"] - a["end"] < 3)
        songs = len({s["song"] for s in secs})
        repeat = len(secs) > songs
        if 90 <= dur <= 240 and pause >= 1 and touch >= 1 and songs >= 3:
            cands.append((-(pause > 0) - (touch > 0) - repeat, abs(dur - 160), v, dur, len(secs), songs, pause, touch, repeat))
    cands.sort()
    for row in cands[:8]:
        print("candidate", row[2:])
    vid = args.video or cands[0][2]
    c, lab = by[vid], marked[vid]
    dur = c["mel"].shape[0] * dt.FRAME_S
    secs = sorted(lab["secs"], key=lambda s: s["start"])
    gaps_ = [(a, b) for a, b in lab["gaps"] if b - a >= 3]
    m = (c["mel"] - c["mel"].mean()) / (c["mel"].std() + 1e-6)
    per = int(round(0.5 / dt.FRAME_S))
    over = np.array([m[i:i + per].mean(0) for i in range(0, len(m) - per + 1, per)])  # (cols, 64)
    k = lidx[vid]
    probs = np.asarray(live["probs"][k], dtype=float)
    curve = dr.per_second(probs, dt.STEP_S) if hasattr(dr, "per_second") else probs
    vk = {int(i): j for j, i in enumerate(valve["ids"])}[vid]
    nm_sec = gaps.no_music_track(c["mel"], dr.per_second(np.asarray(valve["nm"][vk], dtype=float), dt.STEP_S))
    emb, cen = tracks[vid]
    half = 3.0
    music = [bool(nm_sec[int(max(0, t - half)):int(t + half) + 1].mean() < signals.GAP_P) for t in cen]
    sub = np.arange(0, len(cen), 2)
    sq = emb[sub] @ emb[sub].T
    peaks = dt.peaks(probs, 0.5)
    from scripts import combo_lab as cl
    cl.FP[vid] = (emb, cen)
    cl.FP["win_s"] = 6.0

    def comp(a1, b1, a2, b2, music_only, t, t2=None):
        """As combo_lab.fp_features with --fp-strict-sides: slices fully inside each side; if none fits,
        the nearest slice that stays on its own side of t (flagged 'near')."""
        keep = np.array(music) if music_only and sum(music) >= 2 else np.ones(len(cen), bool)
        e, cc = emb[keep], cen[keep]
        def st(a, b, lo, hi):
            inside = (cc - half >= a - 0.5) & (cc + half <= b + 0.5)
            near = False
            if not inside.any():
                if b - a < 2.0:
                    return None, [], False
                ok = (cc - half >= lo - 0.5) & (cc + half <= hi + 0.5)
                if not ok.any():
                    return None, [], False
                idx = np.flatnonzero(ok)
                inside = np.zeros(len(cc), bool)
                inside[idx[int(np.argmin(np.abs(cc[idx] - (a + b) / 2)))]] = True
                near = True
            mm = e[inside].mean(0)
            return mm / (np.linalg.norm(mm) + 1e-9), q(cc[inside], 1), near
        x, xs, xn = st(a1, b1, -np.inf, t)
        y, ys, yn = st(a2, b2, t if t2 is None else t2, np.inf)
        return {"sim": None if x is None or y is None else round(float(x @ y), 3), "left": xs, "right": ys, "near": xn or yn}
    cuts = [{"t": round(t, 2), "all": comp(t - 12, t - 1, t + 1, t + 12, False, t), "music": comp(t - 12, t - 1, t + 1, t + 12, True, t)} for t in peaks]
    spans = signals.ranges_from(~(nm_sec[:int(min(nm_sec.size, dur))] < signals.GAP_P), signals.GAP_MIN_S)
    pauses = [{"a": round(a, 1), "b": round(b, 1), "all": comp(max(0, a - 12), a, b, min(dur, b + 12), False, a, b),
               "music": comp(max(0, a - 12), a, b, min(dur, b + 12), True, a, b)} for a, b in spans if a >= 3 and b <= dur - 3]
    cl.FP_STRICT_SIDES = True
    cl.FP_MUSIC_ONLY = True
    seven = cl.fp_features(vid, probs, nm_sec, dur)
    cl.FP_MUSIC_ONLY = False
    seven_all = cl.fp_features(vid, probs, nm_sec, dur)
    video = {"id": vid, "dur": round(dur, 1), "secs": [{"a": round(s["start"], 1), "b": round(s["end"], 1), "song": s["song"]} for s in secs],
             "gaps": [[round(a, 1), round(b, 1)] for a, b in gaps_], "over": qi(over.T, -2.5, 2.5), "over_cols": len(over), "over_step": 0.5,
             "curve": q(curve, 2), "nm": q(nm_sec, 2), "centres": q(cen, 1), "music": music, "sub": sub.tolist(),
             "square": [[int(round(v * 100)) for v in row] for row in sq], "peaks": q(peaks, 2), "cuts": cuts, "pauses": pauses,
             "seven_music": q(seven, 3), "seven_all": q(seven_all, 3), "fold": fold[vid]}

    # ---- two slices through the held-out model, part by part
    net = nets[fold[vid]]
    caught = {}
    hooks = [net.enc[i].register_forward_hook(lambda _m, _i, o, i=i: caught.__setitem__(f"b{i}", o.detach())) for i in range(4)]
    hooks.append(net.tconv.register_forward_hook(lambda _m, _i, o: caught.__setitem__("t", o.detach())))

    def slice_at(centre):
        s0 = int(round((centre - half) / dt.FRAME_S))
        s0 = max(0, min(len(c["mel"]) - fl.WIN, s0))
        w = c["mel"][s0:s0 + fl.WIN].astype(np.float32)
        x = ((w - w.mean()) / (w.std() + 1e-6)).T
        with torch.no_grad():
            zz = net(torch.from_numpy(x[None]))
            hh = caught["t"]
            wt = torch.softmax(net.att(hh), dim=2)[0, 0]
            mu = (hh * wt).sum(2)[0]
            sd = ((hh - mu[None, :, None]) ** 2 * wt).sum(2).clamp(min=1e-6).sqrt()[0]
        blocks = []
        for i in range(4):
            b = caught[f"b{i}"][0].numpy()  # (ch, f, t)
            var = b.reshape(b.shape[0], -1).var(1)
            top = np.argsort(-var)[:3]
            blocks.append({"shape": list(b.shape), "maps": [qi(b[ch]) for ch in top]})
        tt = caught["t"][0].numpy()  # (256, 23)
        tv = np.argsort(-tt.var(1))[:24]
        seg = ((c["mel"] - c["mel"].mean()) / (c["mel"].std() + 1e-6))[s0:s0 + fl.WIN]
        base = np.concatenate([seg.mean(0), seg.std(0), np.abs(np.diff(seg, axis=0)).mean(0)])
        return {"start": round(s0 * dt.FRAME_S, 2), "mel": qi(x, -2.5, 2.5), "blocks": blocks, "time": qi(tt[tv]),
                "att": q(wt.numpy(), 4), "mu": q(mu.numpy()[:48], 3), "sd": q(sd.numpy()[:48], 3), "fp": q(zz[0].numpy(), 3),
                "baseline": q(base, 3)}
    edge = next((a for a, b in gaps_ if a > 8), None)
    mid = max(secs, key=lambda s: s["end"] - s["start"])
    slices = {"music": slice_at((mid["start"] + mid["end"]) / 2)}
    if edge is not None:
        slices["edge"] = slice_at(edge)
    for hk in hooks:
        hk.remove()

    # ---- the live network's clip-head attention (Softmax output exposed from the ONNX graph)
    import onnx
    import onnxruntime as ort
    mdir = ROOT / "data" / "detector" / "model"
    g = onnx.load(str(mdir / "detector.onnx"))
    sm = next(n for n in g.graph.node if n.op_type == "Softmax")
    g.graph.output.append(onnx.helper.make_tensor_value_info(sm.output[0], onnx.TensorProto.FLOAT, None))
    sess = ort.InferenceSession(g.SerializeToString(), providers=["CPUExecutionProvider"])
    meta = json.loads((mdir / "meta.json").read_text(encoding="utf-8"))
    sf, chunk, hop = meta["step_frames"], meta["chunk_frames"], meta["chunk_hop"]
    x = features.normalize(c["mel"])
    total = x.shape[0]
    starts = list(range(0, max(1, total - chunk + 1), hop))
    if starts[-1] + chunk < total:
        starts.append(total - chunk)
    chunks = []
    for st in starts:
        piece = x[st:st + chunk]
        piece = piece[: piece.shape[0] - piece.shape[0] % sf or None]
        if piece.shape[0] < sf * 4:
            continue
        _b, logit, w = sess.run(None, {"mel": piece.T[None, None].astype(np.float32)})
        chunks.append({"start": round(st * dt.FRAME_S, 2), "w": q(np.asarray(w).ravel(), 4), "logit": round(float(np.asarray(logit).ravel()[0]), 3)})
    clip = {"step_s": meta["step_s"], "chunk_s": round(chunk * dt.FRAME_S, 1), "hop_s": round(hop * dt.FRAME_S, 1), "chunks": chunks}

    data = {"pairs": pairs, "groups": groups, "video": video, "slices": slices, "clip": clip}
    OUT.write_text("// GENERATED by scripts/guide_fp_examples.py. Don't edit by hand.\nwindow.GUIDE = window.GUIDE || {};\n"
                   "GUIDE.fpExamples = " + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
    print(f"video {vid} ({dur:.0f} s, fold {fold[vid]}), {len(chunks)} chunks, {len(cuts)} predicted changes, "
          f"{len(pauses)} pauses; wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
