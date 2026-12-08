"""A separate song-fingerprint model (owner's idea 4, last step; docs/DETECTOR_ROADMAP.md §14B).

Inside the detector network the fingerprint never got good (2026-12-03/04: telling the two halves
of one song from two different songs, AUC 0.61-0.74 in every wiring). Here it is its own model,
designed for its own job: "are these two stretches of audio the same song?", mainly either side
of a pause, where the song-change network can't see across.

    .venv-train/Scripts/python.exe scripts/fingerprint_lab.py [--db data/detector/labels-20261204.db]
        [--folds 5] [--steps 3000] [--baseline-only] [--out data/detector/fingerprint]

Identities: marked song sections (song numbers per video), single-song videos (one song each),
Shazam windows (10 s, with a track key that is the same song in any video). Where a keyed window
falls inside a marked section, or a single video's windows agree on one key, the identities are
joined (union-find), so one song can span videos: the most useful positives ("same song, another
video, another edit"). Folds are grouped so videos sharing a song stay together (no leaks).

Scored on held-out videos only, against a baseline with no learning (each stretch's mean and
spread per pitch row, cosine). Writes <out>/results.json and <out>/oof.npz (per-video fingerprint
tracks from the fold that didn't see the video, for the verdict / divider experiments).
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from scripts import detector_report as dr, detector_train as dt  # noqa: E402

FRAME_S = dt.FRAME_S
WIN_S, HOP_S = 6.0, 1.0
WIN = int(round(WIN_S / FRAME_S))           # 187 frames
MIN_SEG_S = WIN_S + 0.5                     # a training segment must hold a whole window
WIDTH = 1.0                                 # --width: channel multiplier (0.5 = a quarter of the numbers)
AUG = True                                  # --no-aug: train without the sound tweaks
TILE_P = 0.0                                # --tile-p: share of training windows made from a 2-5 s piece,
                                            # repeated to fill the window (as short stretches are scored)
SHAZAM_S = 10.0                             # Shazam probe length (app/multisong/media.py)
MIN_GAP_S = 3.0                             # as signals.sections_to_labels / identity_report
TRIM_S = 0.5


# ------------------------------------------------------------------ data
class UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def build(db: Path):
    """Clips, training segments [(vid, a_s, b_s, identity)], marked videos, keyed windows, and every
    segment of any length (for the held-out groups)."""
    dt.DB = db
    clips = dt.load_clips()
    marked = dr.marked_videos(db)
    uf = UF()
    raw = []  # (vid, a, b, ident)
    keyed = []  # (vid, start, key) of reliable windows
    videos_of_key = defaultdict(set)
    for c in clips:
        for w in c["windows"]:
            if w.get("key"):
                videos_of_key[w["key"]].add(c["id"])
    for c in clips:
        vid, dur = c["id"], c["duration"]
        wins = [w for w in c["windows"] if w.get("key")]
        count = defaultdict(int)
        for w in wins:
            count[w["key"]] += 1
        # one-off matches are often false: a key counts if seen twice in this video, or if another
        # video's audio matched the same song too (two independent matches agreeing)
        good = [w for w in wins if count[w["key"]] >= 2 or len(videos_of_key[w["key"]]) >= 2]
        keyed += [(vid, float(w["start"]), w["key"]) for w in good]
        lab = marked.get(vid)
        if lab:
            for s in lab["secs"]:
                ident = f"v{vid}s{s['song']}"
                raw.append((vid, float(s["start"]), float(s["end"]), ident))
                for w in good:
                    if w["start"] >= s["start"] - 1 and w["start"] + SHAZAM_S <= s["end"] + 1:
                        uf.union(ident, "k" + w["key"])
        elif c["label"] == "single":
            ident = f"v{vid}"
            raw.append((vid, 1.0, dur - 1.0, ident))
            if len(count) == 1 and good:
                uf.union(ident, "k" + good[0]["key"])
        else:  # multi without marks, or unlabelled: only the reliable Shazam windows
            if c["label"] == "unlabelled" and len(count) == 1 and good:
                ident = f"v{vid}"
                raw.append((vid, 1.0, dur - 1.0, ident))
                uf.union(ident, "k" + good[0]["key"])
            else:
                for w in good:
                    raw.append((vid, float(w["start"]), min(dur, float(w["start"]) + SHAZAM_S), "k" + w["key"]))
    every = [(v, a, b, uf.find(i)) for v, a, b, i in raw]
    segs = [s for s in every if s[2] - s[1] >= MIN_SEG_S]
    return clips, segs, marked, keyed, every


def fold_of_videos(segs, vids, folds: int, seed: int = 0) -> dict:
    """Videos that share an identity land in the same fold."""
    uf = UF()
    for v in vids:
        uf.find(("v", v))
    first = {}
    for v, _a, _b, ident in segs:
        if ident in first:
            uf.union(("v", first[ident]), ("v", v))
        else:
            first[ident] = v
    groups = defaultdict(list)
    for v in vids:
        groups[uf.find(("v", v))].append(v)
    order = sorted(groups.values(), key=lambda g: (-len(g), g[0]))
    rng = random.Random(seed)
    rng.shuffle(order)
    order.sort(key=lambda g: -len(g))  # big groups first, each into the emptiest fold
    size, out = [0] * folds, {}
    for g in order:
        f = int(np.argmin(size))
        size[f] += len(g)
        for v in g:
            out[v] = f
    return out


# ------------------------------------------------------------------ what gets scored
def eval_pairs(marked, keyed, vids: set, rng: random.Random, half_min_s: float = 16.0):
    """Pairs of stretches [(kind, same?, (vid, a, b), (vid, a, b))] among held-out videos.
    half_min_s: a section this long is split into two halves (same song); 16 s as the in-network test
    (8 s windows); 13 s = two 6.5 s halves, the least this model's 6 s slices need (owner, 2026-12-08)."""
    pairs = []
    for vid in vids:
        lab = marked.get(vid)
        if not lab:
            continue
        secs = sorted(lab["secs"], key=lambda s: s["start"])
        for s1, s2 in zip(secs, secs[1:]):
            gap = s2["start"] - s1["end"]
            kind = "across a pause" if gap >= MIN_GAP_S else "touching"
            pairs.append((kind, s1["song"] == s2["song"], (vid, s1["start"], s1["end"]), (vid, s2["start"], s2["end"])))
        for s in secs:
            if s["end"] - s["start"] >= half_min_s:
                mid = (s["start"] + s["end"]) / 2
                pairs.append(("halves", True, (vid, s["start"], mid), (vid, mid, s["end"])))
    kw = [(v, t, k) for v, t, k in keyed if v in vids]
    by_key = defaultdict(list)
    for v, t, k in kw:
        by_key[k].append((v, t))
    for k, lst in by_key.items():
        vs = defaultdict(list)
        for v, t in lst:
            vs[v].append(t)
        vv = sorted(vs)
        for i in range(len(vv)):
            for j in range(i + 1, len(vv)):
                pairs.append(("other video", True, (vv[i], vs[vv[i]][0], vs[vv[i]][0] + SHAZAM_S),
                              (vv[j], vs[vv[j]][0], vs[vv[j]][0] + SHAZAM_S)))
    n_same = sum(1 for p in pairs if p[0] == "other video")
    for _ in range(max(50, 5 * n_same)):
        if len(kw) < 2:
            break
        (v1, t1, k1), (v2, t2, k2) = rng.sample(kw, 2)
        if v1 != v2 and k1 != k2:
            pairs.append(("other video", False, (v1, t1, t1 + SHAZAM_S), (v2, t2, t2 + SHAZAM_S)))
    return pairs


def auc(pos, neg) -> float | None:
    """P(a same-song pair is more similar than a different-song pair)."""
    if not pos or not neg:
        return None
    p, n = np.asarray(pos), np.asarray(neg)
    return round(float(((p[:, None] > n[None, :]).mean() + 0.5 * (p[:, None] == n[None, :]).mean())), 3)


def score(pairs, sim_of, judged_by=()) -> dict:
    """AUC per kind: same-song pairs vs different-song pairs of that kind; plus halves vs every
    different neighbour (the in-network fingerprint's number). judged_by: other similarity
    functions; only pairs every one of them can judge count, so methods meet the same pairs."""
    sims = defaultdict(lambda: {True: [], False: []})
    for kind, same, x, y in pairs:
        s = sim_of(x, y)
        if s is not None and all(f(x, y) is not None for f in judged_by):
            sims[kind][same].append(s)
    diff_nb = sims["across a pause"][False] + sims["touching"][False]
    out = {"halves vs different neighbours": auc(sims["halves"][True], diff_nb)}
    for kind in ("across a pause", "touching", "other video"):
        d = sims[kind]
        out[kind] = {"same": len(d[True]), "different": len(d[False]), "auc": auc(d[True], d[False])}
    out["same song across a pause vs different across a pause"] = out.pop("across a pause")
    return out


# ------------------------------------------------------------------ baseline: no learning
def baseline_sim(clips_by):
    norm = {v: (c["mel"] - c["mel"].mean()) / (c["mel"].std() + 1e-6) for v, c in clips_by.items()}
    cache = {}

    def desc(x):
        v, a, b = x
        if x in cache:
            return cache[x]
        m = norm.get(v)
        fa, fb = int((a + TRIM_S) / FRAME_S), int((b - TRIM_S) / FRAME_S)
        if m is None or fb - fa < int(2 / FRAME_S):
            cache[x] = None
            return None
        seg = m[fa:min(fb, len(m))]
        d = np.concatenate([seg.mean(0), seg.std(0), np.abs(np.diff(seg, axis=0)).mean(0)])
        cache[x] = d
        return d

    allx = None

    def sim(x, y):
        nonlocal allx
        a, b = desc(x), desc(y)
        if a is None or b is None:
            return None
        if allx is None:
            allx = np.mean([d for d in cache.values() if d is not None], axis=0)
        a, b = a - allx, b - allx
        return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
    return sim


# ------------------------------------------------------------------ the model
def make_model(dim: int = 128):
    import torch
    import torch.nn as nn
    import torch.nn.functional as F

    def blk(a, b, pool):
        return nn.Sequential(nn.Conv2d(a, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(),
                             nn.Conv2d(b, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(), nn.MaxPool2d(pool))

    class FPNet(nn.Module):
        """6 s of log-mel -> a 128-number unit vector, the same for the same song. Pitch rows are
        kept to 4 (the song's key and timbre live there), time is summarised by attention-weighted
        mean and spread, so where in the window the hook falls doesn't matter."""

        def __init__(self):
            super().__init__()
            c1, c2, c3, t = (int(round(k * WIDTH)) for k in (32, 64, 128, 256))
            self.enc = nn.Sequential(blk(1, c1, (2, 2)), blk(c1, c2, (2, 2)), blk(c2, c3, (2, 2)), blk(c3, c3, (2, 1)))
            self.tconv = nn.Sequential(nn.Conv1d(c3 * 4, t, 3, padding=1), nn.BatchNorm1d(t), nn.ReLU(),
                                       nn.Conv1d(t, t, 3, padding=2, dilation=2), nn.BatchNorm1d(t), nn.ReLU())
            self.att = nn.Conv1d(t, 1, 1)
            self.out = nn.Linear(2 * t, dim)

        def forward(self, x):  # x: (B, n_mels, T), standardised per window
            h = self.enc(x.unsqueeze(1))
            b, c, f, t = h.shape
            h = self.tconv(h.reshape(b, c * f, t))
            w = torch.softmax(self.att(h), dim=2)
            mu = (h * w).sum(2)
            sd = ((h - mu[:, :, None]) ** 2 * w).sum(2).clamp(min=1e-6).sqrt()
            return F.normalize(self.out(torch.cat([mu, sd], 1)), dim=1)
    return FPNet()


def supcon(z, lab, temp: float = 0.1):
    import torch
    sim = z @ z.T / temp
    eye = torch.eye(len(z), dtype=torch.bool, device=z.device)
    pos = (lab[:, None] == lab[None, :]) & ~eye
    logp = sim.masked_fill(eye, -1e9)
    logp = logp - torch.logsumexp(logp, 1, keepdim=True)
    n = pos.sum(1).clamp(min=1)
    return (-(logp * pos).sum(1) / n).mean()


class Sampler:
    """Batches of P identities x K windows. Half the identities come in pairs from one multi-song
    video (the hard case: two songs of the same video, same room, same mic, same uploader)."""

    def __init__(self, segs, mels, gapbank, rng: random.Random):
        self.mels, self.gap, self.rng = mels, gapbank, rng
        self.by_id = defaultdict(list)
        for v, a, b, i in segs:
            if v in mels:
                self.by_id[i].append((v, a, b))
        self.ids = list(self.by_id)
        self.w = np.array([np.sqrt(sum(b - a for _, a, b in self.by_id[i])) for i in self.ids])
        self.w /= self.w.sum()
        ids_of_video = defaultdict(set)
        for i, lst in self.by_id.items():
            for v, _a, _b in lst:
                ids_of_video[v].add(i)
        self.multi = [sorted(s) for s in ids_of_video.values() if len(s) >= 2]

    def window(self, ident):
        v, a, b = self.rng.choice(self.by_id[ident])
        m = self.mels[v]
        if TILE_P and self.rng.random() < TILE_P:
            L = int(self.rng.uniform(2.0, 5.0) / FRAME_S)
            lo, hi = int(a / FRAME_S), int(b / FRAME_S) - L
            s = self.rng.randint(lo, hi) if hi > lo else max(0, lo)
            return np.resize(m[s:s + L], (WIN, m.shape[1])), (v, a, b)
        r = self.rng.uniform(0.92, 1.08) if AUG else 1.0  # time stretch
        L = int(WIN * r)
        lo, hi = int(a / FRAME_S), int(b / FRAME_S) - L
        if hi <= lo:
            s = max(0, min(lo, len(m) - L))
        else:
            s = self.rng.randint(lo, hi)
        return m[s:s + L], (v, a, b)

    def batch(self, P: int = 32, K: int = 4):
        chosen = []
        while len(chosen) < P // 2 and self.multi:
            pair = self.rng.sample(self.rng.choice(self.multi), 2)
            chosen += [i for i in pair if i not in chosen]
        while len(chosen) < P:
            i = self.ids[int(np.random.choice(len(self.ids), p=self.w))]
            if i not in chosen:
                chosen.append(i)
        xs, labs = [], []
        for k, ident in enumerate(chosen[:P]):
            for _ in range(K):
                xs.append(self.window(ident)[0])
                labs.append(k)
        return xs, labs


def augment(xs, gapbank, rng: random.Random):
    """Log-mel windows (dB) -> augmented, resized to WIN, standardised. Talk/silence mixed in
    (power sum in dB), EQ tilt, small pitch-row shift, a masked band."""
    import torch
    import torch.nn.functional as F
    out = []
    tilt_axis = np.linspace(-1, 1, dt.N_MELS, dtype=np.float32)[None, :]
    for x in xs:
        x = np.asarray(x, dtype=np.float32)
        if len(x) != WIN:
            t = torch.from_numpy(x.T.copy())[None]
            x = F.interpolate(t, size=WIN, mode="linear", align_corners=False)[0].numpy().T
        x = x.copy()
        if not AUG:
            out.append(((x - x.mean()) / (x.std() + 1e-6)).T)
            continue
        if gapbank and rng.random() < 0.5:
            g = rng.choice(gapbank)["mel"]
            reps = int(np.ceil(WIN / len(g)))
            g = np.tile(g, (reps, 1))[:WIN]
            off = rng.uniform(-15, 0)
            g = g - g.mean() + x.mean() + off
            x = 10 * np.log10(10 ** (x / 10) + 10 ** (g / 10))
        x = x + rng.uniform(-6, 6) * tilt_axis
        if rng.random() < 0.3:
            x = np.roll(x, rng.choice([-1, 1]), axis=1)
        if rng.random() < 0.3:
            f0 = rng.randint(0, dt.N_MELS - 8)
            x[:, f0:f0 + rng.randint(3, 8)] = x.mean()
        x = (x - x.mean()) / (x.std() + 1e-6)
        out.append(x.T)
    return np.stack(out)


def train_fold(segs_tr, mels, gapbank, steps: int, seed: int, device):
    import torch
    torch.manual_seed(seed)
    rng = random.Random(seed)
    np.random.seed(seed)
    net = make_model().to(device)
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=1e-3, total_steps=steps, pct_start=0.1)
    samp = Sampler(segs_tr, mels, gapbank, rng)
    t0 = time.time()
    net.train()
    for step in range(1, steps + 1):
        xs, labs = samp.batch()
        x = torch.from_numpy(augment(xs, gapbank, rng)).to(device)
        lab = torch.tensor(labs, device=device)
        with torch.autocast(device_type="cuda", enabled=device.type == "cuda"):
            z = net(x)
        loss = supcon(z.float(), lab)
        opt.zero_grad()
        loss.backward()
        opt.step()
        sched.step()
        if step % 250 == 0:
            print(f"    step {step}/{steps} loss {loss.item():.3f} ({time.time() - t0:.0f}s)", flush=True)
    return net.eval()


def embed_video(net, mel, device):
    """One fingerprint per window, windows every HOP_S; centre times in seconds."""
    import torch
    n = len(mel)
    starts = list(range(0, max(1, n - WIN + 1), int(HOP_S / FRAME_S))) or [0]
    xs = []
    for s in starts:
        w = mel[s:s + WIN].astype(np.float32)
        if len(w) < WIN:
            w = np.pad(w, ((0, WIN - len(w)), (0, 0)), mode="edge")
        xs.append(((w - w.mean()) / (w.std() + 1e-6)).T)
    out = []
    with torch.no_grad():
        for k in range(0, len(xs), 256):
            out.append(net(torch.from_numpy(np.stack(xs[k:k + 256])).to(device)).float().cpu().numpy())
    centres = np.array([(s + WIN / 2) * FRAME_S for s in starts])
    return np.concatenate(out), centres


def short_embeds(net, mels, pairs, device) -> dict:
    """Fingerprints of stretches too short to hold a whole window, made from the stretch's own
    audio only (repeated to fill the window). The window centred on a short stretch would reach
    into its neighbour, and two different touching songs would then share audio and look alike."""
    import torch
    out, xs, keys = {}, [], []
    for _k, _same, x, y in pairs:
        for st in (x, y):
            v, a, b = st
            if st in out or st in keys or b - a >= WIN_S or v not in mels:
                continue
            fa, fb = int((a + TRIM_S) / FRAME_S), min(len(mels[v]), int((b - TRIM_S) / FRAME_S))
            if (fb - fa) * FRAME_S < 1.5:
                continue
            w = np.resize(mels[v][fa:fb].astype(np.float32), (WIN, mels[v].shape[1]))  # repeats the rows
            xs.append(((w - w.mean()) / (w.std() + 1e-6)).T)
            keys.append(st)
    with torch.no_grad():
        for k in range(0, len(xs), 256):
            z = net(torch.from_numpy(np.stack(xs[k:k + 256])).to(device)).float().cpu().numpy()
            out.update(zip(keys[k:k + 256], z))
    return out


def track_sim(tracks, short=None):
    """Similarity of two stretches = cosine of the mean fingerprint of the windows inside each
    (with 0.5 s slack); a stretch shorter than a window uses its own audio (short_embeds)."""
    short = short or {}

    def stretch(x):
        v, a, b = x
        t = tracks.get(v)
        if t is None:
            return None
        emb, cen = t
        inside = (cen - WIN_S / 2 >= a - TRIM_S) & (cen + WIN_S / 2 <= b + TRIM_S)
        if not inside.any():
            m = short.get(x)
            return None if m is None else m / (np.linalg.norm(m) + 1e-9)
        m = emb[inside].mean(0)
        return m / (np.linalg.norm(m) + 1e-9)

    def sim(x, y):
        p, q = stretch(x), stretch(y)
        return None if p is None or q is None else float(p @ q)
    return sim


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "detector" / "labels-20261204.db"))
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--steps", type=int, default=3000)
    ap.add_argument("--win-s", type=float, default=6.0, help="seconds of audio per fingerprint")
    ap.add_argument("--width", type=float, default=1.0, help="channel multiplier of the network")
    ap.add_argument("--no-aug", action="store_true", help="train without the sound tweaks")
    ap.add_argument("--tile-p", type=float, default=0.0, help="share of short repeated pieces in training")
    ap.add_argument("--only-folds", default="", help="e.g. 0 for a quick look")
    ap.add_argument("--baseline-only", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "data" / "detector" / "fingerprint"))
    args = ap.parse_args()
    global WIN_S, WIN, MIN_SEG_S, WIDTH, AUG, TILE_P
    WIN_S, WIDTH, AUG, TILE_P = args.win_s, args.width, not args.no_aug, args.tile_p
    WIN, MIN_SEG_S = int(round(WIN_S / FRAME_S)), WIN_S + 0.5
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    clips, segs, marked, keyed, every = build(Path(args.db))
    by = {c["id"]: c for c in clips}
    ids = {s[3] for s in segs}
    cross = defaultdict(set)
    for v, _a, _b, i in segs:
        cross[i].add(v)
    print(f"{len(clips)} videos, {len(segs)} training segments, {len(ids)} songs "
          f"({sum(1 for s in cross.values() if len(s) >= 2)} in 2+ videos), {len(marked)} marked videos, "
          f"{len(keyed)} reliable Shazam windows ({time.time() - t0:.0f}s)", flush=True)
    vids = [c["id"] for c in clips]
    # Held-out groups from a fixed rule (stretches of 6.5 s+, as the 6 s design), so every variant
    # (window length included) is tested on the same videos and the same pairs.
    fold = fold_of_videos([s for s in every if s[2] - s[1] >= 6.5], vids, args.folds)
    rng = random.Random(0)
    pairs_by_fold = {f: eval_pairs(marked, keyed, {v for v in vids if fold[v] == f}, rng) for f in range(args.folds)}
    all_pairs = [p for f in range(args.folds) for p in pairs_by_fold[f]]
    res = {"run_at": time.strftime("%Y-%m-%d %H:%M"), "db": str(args.db), "videos": len(clips), "segments": len(segs),
           "songs": len(ids), "window_s": WIN_S, "folds": args.folds,
           "baseline (no learning)": score(all_pairs, baseline_sim(by))}
    print("baseline (no learning):", json.dumps(res["baseline (no learning)"]), flush=True)
    if args.baseline_only:
        (out / "results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        return

    import torch
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    mels = {c["id"]: c["mel"] for c in clips}
    gapbank = dt.gap_bank(clips)
    tracks, short, done = {}, {}, []
    only = {int(x) for x in args.only_folds.split(",") if x != ""}
    for f in range(args.folds):
        if only and f not in only:
            continue
        held = {v for v in vids if fold[v] == f}
        tr = [s for s in segs if s[0] not in held]
        print(f"fold {f}: train {len(tr)} segments, held out {len(held)} videos", flush=True)
        net = train_fold(tr, {v: m for v, m in mels.items() if v not in held}, gapbank, args.steps, f, device)
        for v in held:
            tracks[v] = embed_video(net, mels[v], device)
        short.update(short_embeds(net, mels, pairs_by_fold[f], device))
        torch.save(net.state_dict(), out / f"fold{f}.pt")
        part = score(pairs_by_fold[f], track_sim(tracks, short))
        print(f"  fold {f}: {json.dumps(part)} ({time.time() - t0:.0f}s)", flush=True)
        done.append(f)
    pairs = [p for f in done for p in pairs_by_fold[f]]
    msim, bsim = track_sim(tracks, short), baseline_sim(by)
    res["model"] = score(pairs, msim, (bsim,))
    res["baseline on the same pairs"] = score(pairs, bsim, (msim,))
    res["folds_done"] = done
    res["width"], res["augment"], res["tile_p"] = WIDTH, AUG, TILE_P
    res["steps"] = args.steps
    print("model:   ", json.dumps(res["model"]), flush=True)
    print("baseline:", json.dumps(res["baseline on the same pairs"]), flush=True)
    (out / "results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    np.savez_compressed(out / "oof.npz", ids=np.array(list(tracks)),
                        emb=np.array([tracks[v][0].astype(np.float16) for v in tracks], dtype=object),
                        centres=np.array([tracks[v][1] for v in tracks], dtype=object))
    print(f"wrote {out} ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
