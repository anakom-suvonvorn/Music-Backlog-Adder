"""Train and evaluate the multi-song detector. Run with the .venv-train interpreter:

    .venv-train/Scripts/python.exe scripts/detector_train.py

It trains on synthetic splices of real clips (every cut known to the frame) plus the real
labelled videos with weak timing from Shazam offsets, and is judged ONLY on real videos it
never saw, via k-fold cross-validation. Synthetic data built from a fold's held-out videos
is never used to train that fold. Baselines run alongside, so the result says whether the
neural model earned its place. Writes to data/detector/model/: detector.onnx (only when a
final model is trained), meta.json, metrics.json.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn as nn  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, roc_auc_score  # noqa: E402
from sklearn.model_selection import StratifiedKFold, cross_val_predict  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

from app.multisong.detector.features import FRAME_S, N_MELS, normalize  # noqa: E402
from app import config  # noqa: E402
from app.multisong.detector import gaps, signals  # noqa: E402
from scripts import gap_train  # noqa: E402

BASE = ROOT / "data" / "detector"
MODEL_DIR = BASE / "model"
STEP_FRAMES = 8                  # model output resolution: 8 frames = 0.256 s
STEP_S = STEP_FRAMES * FRAME_S
CHUNK_FRAMES = 1875              # 60 s: training crop + inference chunk
CHUNK_HOP = 1406
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


# ------------------------------------------------------------------------------ data

def explicit_labels() -> dict[int, dict]:
    """Labels given on the /train page: {link_id: {label, cuts}}. They beat inferred ones."""
    db = sqlite3.connect(f"file:{ROOT / 'data' / 'backlog.db'}?mode=ro", uri=True)
    try:
        rows = db.execute("select link_id, label, data_json from training_labels "
                          "where task = 'multisong' and label in ('multi', 'single')").fetchall()
    except sqlite3.OperationalError:
        return {}  # table not created yet
    finally:
        db.close()
    return {lid: {"label": label, "cuts": (json.loads(data or "{}")).get("cuts") or []}
            for lid, label, data in rows}


def link_texts() -> dict[int, tuple[str, str]]:
    """{link_id: (title, caption)} as the app stores them, for videos labelled on the page
    without a harvest row. Without this they trained on blank text while the app reads their
    real caption (91 of 441 labelled videos on 2026-12-01; the B27 kind of mismatch)."""
    db = sqlite3.connect(f"file:{ROOT / 'data' / 'backlog.db'}?mode=ro", uri=True)
    try:
        rows = db.execute("select id, metadata_json from links").fetchall()
    finally:
        db.close()
    out = {}
    for lid, meta in rows:
        m = json.loads(meta) if meta else {}
        out[lid] = (m.get("title") or "", m.get("caption") or m.get("description") or "")
    return out


def load_clips() -> list[dict]:
    clips = []
    explicit = explicit_labels()
    texts = link_texts()
    # Iterate the file, not str.splitlines(): captions can hold U+2028, which it splits on.
    with (BASE / "manifest.jsonl").open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    seen = {r["link_id"] for r in rows}
    # Items labelled on the page may have been screened rather than harvested.
    rows += [{"link_id": lid, "status": "ok", "label": e["label"], "windows": [],
              "title": texts.get(lid, ("", ""))[0], "caption": texts.get(lid, ("", ""))[1]}
             for lid, e in explicit.items() if lid not in seen]
    for r in rows:
        path = BASE / "features" / f"{r['link_id']}.npy"
        if r.get("status") != "ok" or not path.exists():
            continue
        side = BASE / "windows" / f"{r['link_id']}.json"
        if side.exists():
            r["windows"] = json.loads(side.read_text(encoding="utf-8"))
        mel = np.load(path).astype(np.float32)
        if mel.shape[0] < 4 / FRAME_S:
            continue
        g = signals.segments_from_windows(r.get("windows") or [])
        e = explicit.get(r["link_id"])
        if e:
            r["label"] = e["label"]
        clips.append({"id": r["link_id"], "label": r["label"], "mel": mel, "fp": g, "explicit": bool(e),
                      "cuts": [int(t / FRAME_S) for t in e["cuts"]] if e else [],
                      "windows": r.get("windows") or [], "caption": r.get("caption") or "",
                      "title": r.get("title") or "", "duration": mel.shape[0] * FRAME_S,
                      "keys": {w["key"] for w in (r.get("windows") or []) if w.get("key")}})
    return clips


def gap_feature_rows(real: list[dict], oof_probs: list[np.ndarray], peak_thr: float):
    """(gap features per real video, [{has_gap, hand_gaps}]). The no-music scores behind them
    come from a gap model that never saw the video: its fold models for the videos it learns
    from, the live gap model for the rest. In-sample scores would be too good, and the verdict
    would learn to trust them more than it should (D31)."""
    labels, clips, with_gaps, marked, hits, weak = gap_train.load_data(config.DB_PATH, BASE / "features")
    enough = len(with_gaps) >= gaps.GAP_MIN_VIDEOS and marked >= gaps.GAP_MIN_SECONDS
    held = gap_train.held_out(labels, clips, with_gaps, hits, weak) if enough else {}
    live = gaps.model_info()
    rows, info, n_held = [], [], 0
    for c, probs in zip(real, oof_probs):
        if c["id"] in held:
            q = held[c["id"]]
            n_held += 1
        else:
            q = gaps.smoothed_probs(gaps.second_features(c["mel"]), live) if live else None
        f = signals.gap_features(probs, STEP_S, gaps.no_music_track(c["mel"], q), c["mel"], peak_thr)
        rows.append(f)
        info.append({"has_gap": f[2] > 0 or f[4] > 0, "hand_gaps": bool(labels.get(c["id"]))})
    print(f"no-music scores: {n_held} videos held out from the gap model, {len(real) - n_held} from the live one "
          f"({(live or {}).get('version', 'none: silence only')}); "
          f"{sum(g['has_gap'] for g in info)} of {len(real)} have no-music parts", flush=True)
    return np.array(rows), info


def sparse_fingerprint_says_multi(clip: dict) -> bool:
    """What a cheap 'one Shazam every 20 s' screen would conclude. Positives have denser
    windows, so subset to multiples of 20 to compare fairly with the negatives' cost."""
    hits = [w for w in clip["windows"] if w.get("key") and w["start"] % 20 == 0]
    return len({w["key"] for w in hits}) >= 2


def split_labelled(clips: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """(positives, negatives, single-song source pool for splicing). A "single" whose own
    sparse fingerprints found 2+ songs is really a mislabelled multi (the user kept one
    song from several), so it moves to positives instead of poisoning the negatives."""
    pos, neg = [], []
    for c in clips:
        if c["label"] == "multi":
            c["origin"] = "tag"
            pos.append(c)
        elif c["label"] == "single":
            if c["fp"]["n_distinct"] >= 2 and not c["explicit"]:
                c["origin"] = "fingerprint"
                c["label"] = "multi"
                pos.append(c)
            else:
                neg.append(c)
    pool = neg + [c for c in clips if c["label"] == "unlabelled"]
    return pos, neg, pool


def equalize(mel: np.ndarray, target_db: float) -> np.ndarray:
    return mel - mel.mean() + target_db


def crossfade(a: np.ndarray, b: np.ndarray, n: int) -> np.ndarray:
    """Join two dB spectrograms with an n-frame fade, mixing in the power domain."""
    if n <= 0 or a.shape[0] < n or b.shape[0] < n:
        return np.concatenate([a, b])
    fade = np.linspace(0.0, 1.0, n, dtype=np.float32)[:, None]
    mix = 10.0 ** (a[-n:] / 10.0) * (1.0 - fade) + 10.0 ** (b[:n] / 10.0) * fade
    return np.concatenate([a[:-n], 10.0 * np.log10(mix + 1e-10), b[n:]])


def splice(rng: np.random.Generator, pool: list[dict], want_multi: bool) -> tuple[np.ndarray, list[int]]:
    """One synthetic training clip: (mel, cut frames). Level jumps are removed so the model
    can't just learn "volume changed". Negatives include same-song jump-cuts, the hard case
    that must NOT count as a transition."""
    level = float(rng.uniform(-25, -10))

    def take(clip, seconds):
        n = min(int(seconds / FRAME_S), clip["mel"].shape[0])
        start = int(rng.integers(0, clip["mel"].shape[0] - n + 1))
        seg = clip["mel"][start:start + n]
        return equalize(seg, level + float(rng.uniform(-3, 3)))

    if not want_multi:
        clip = pool[int(rng.integers(len(pool)))]
        if rng.random() < 0.3 and clip["duration"] > 20:  # jump-cut inside ONE song
            parts = [take(clip, rng.uniform(4, 15)) for _ in range(int(rng.integers(2, 5)))]
            mel = parts[0]
            for p in parts[1:]:
                mel = np.concatenate([mel, p])
        else:
            mel = take(clip, rng.uniform(10, 60))
        return mel, []

    n_seg = int(rng.integers(2, 8))
    picks: list[dict] = []
    tries = 0
    while len(picks) < n_seg and tries < 50:
        tries += 1
        c = pool[int(rng.integers(len(pool)))]
        if all(c["id"] != p["id"] and not (c["keys"] & p["keys"]) for p in picks):
            picks.append(c)
    mel = take(picks[0], math.exp(rng.uniform(math.log(4), math.log(30))))
    cuts: list[int] = []
    for c in picks[1:]:
        seg = take(c, math.exp(rng.uniform(math.log(4), math.log(30))))
        fade = int(rng.uniform(0.2, 2.0) / FRAME_S) if rng.random() < 0.3 else 0
        cuts.append(mel.shape[0] - fade // 2)
        mel = crossfade(mel, seg, fade)
    return mel, cuts


def augment(rng: np.random.Generator, x: np.ndarray) -> np.ndarray:
    """Frequency masks and mild noise only. No time masks or time shifts: a blanked stretch
    of time looks just like a cut, and that would change the correct answer."""
    x = x.copy()
    for _ in range(int(rng.integers(0, 3))):
        h = int(rng.integers(2, 10))
        f = int(rng.integers(0, N_MELS - h))
        x[:, f:f + h] = x.mean()
    if rng.random() < 0.5:
        x += rng.normal(0, 0.05, x.shape).astype(np.float32)
    return x


def make_batch(rng, pool, real_pos, real_neg, size: int):
    items = []
    for _ in range(size):
        r = rng.random()
        if r < 0.15 and real_pos:
            c = real_pos[int(rng.integers(len(real_pos)))]
            start = int(rng.integers(0, max(1, c["mel"].shape[0] - CHUNK_FRAMES + 1)))
            mel = c["mel"][start:start + CHUNK_FRAMES]
            if c["cuts"]:  # marked by hand: exact timing, full supervision
                items.append((mel, [x - start for x in c["cuts"] if 0 <= x - start < mel.shape[0]], [], 1.0))
                continue
            lo_hi = [(max(0.0, (b["lo"] + 3 - start * FRAME_S)), b["hi"] - 3 - start * FRAME_S)
                     for b in c["fp"]["boundaries"]]
            win = [(a, b) for a, b in lo_hi if b > 0 and a < mel.shape[0] * FRAME_S]
            items.append((mel, None, win, 1.0))
        elif r < 0.3 and real_neg:
            c = real_neg[int(rng.integers(len(real_neg)))]
            start = int(rng.integers(0, max(1, c["mel"].shape[0] - CHUNK_FRAMES + 1)))
            items.append((c["mel"][start:start + CHUNK_FRAMES], [], [], 0.0))
        else:
            want = rng.random() < 0.5
            mel, cuts = splice(rng, pool, want)
            items.append((mel[:CHUNK_FRAMES], [c for c in cuts if c < CHUNK_FRAMES], [], float(bool(cuts))))
    t_max = max(m.shape[0] for m, *_ in items)
    t_max = t_max - t_max % STEP_FRAMES + STEP_FRAMES
    steps = t_max // STEP_FRAMES
    xs = np.zeros((size, 1, N_MELS, t_max), dtype=np.float32)
    target = np.zeros((size, steps), dtype=np.float32)
    weight = np.zeros((size, steps), dtype=np.float32)
    regions: list[list[tuple[int, int]]] = []
    ys = np.zeros(size, dtype=np.float32)
    for i, (mel, cuts, win, y) in enumerate(items):
        xs[i, 0, :, :mel.shape[0]] = augment(rng, normalize(mel)).T
        used = mel.shape[0] // STEP_FRAMES
        if cuts is not None:  # exact timing known: full per-step supervision
            weight[i, :used] = 1.0
            for c in cuts:
                centre = c / STEP_FRAMES
                for s in range(max(0, int(centre) - 4), min(used, int(centre) + 5)):
                    target[i, s] = max(target[i, s], math.exp(-((s - centre) ** 2) / 2.0))
        regions.append([(max(0, int(a / STEP_S)), min(used, int(b / STEP_S) + 1)) for a, b in win])
        ys[i] = y
    return (torch.from_numpy(xs).to(DEVICE), torch.from_numpy(target).to(DEVICE),
            torch.from_numpy(weight).to(DEVICE), regions, torch.from_numpy(ys).to(DEVICE))


# ----------------------------------------------------------------------------- model

class TCNBlock(nn.Module):
    def __init__(self, ch: int, dilation: int, drop: float):
        super().__init__()
        self.conv = nn.Conv1d(ch, ch, 5, padding=2 * dilation, dilation=dilation)
        self.norm = nn.BatchNorm1d(ch)
        self.drop = nn.Dropout(drop)

    def forward(self, x):
        return x + self.drop(F.relu(self.norm(self.conv(x))))


class DetectorNet(nn.Module):
    """Two heads over one encoder, because they learn the same thing: a boundary head
    (per 0.256 s step: is there a cut here?) and a clip head (is this multi-song at all?).
    It stays fully convolutional in time: squeezing clips to a fixed size would average away
    exactly when a transition happens. The dilated stack sees about +/-16 s around each step,
    enough to compare "before" with "after"."""

    def __init__(self, ch: int = 96, drop: float = 0.15):
        super().__init__()
        def block(a, b, pool):
            return nn.Sequential(nn.Conv2d(a, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(),
                                 nn.Conv2d(b, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(),
                                 nn.MaxPool2d(pool))
        self.enc = nn.Sequential(block(1, 16, (2, 2)), block(16, 32, (2, 2)),
                                 block(32, 64, (2, 2)), block(64, 64, (2, 1)))
        self.proj = nn.Conv1d(64 * (N_MELS // 16), ch, 1)
        self.tcn = nn.Sequential(*[TCNBlock(ch, d, drop) for d in (1, 2, 4, 8, 16)])
        self.boundary = nn.Conv1d(ch, 1, 1)
        self.attn = nn.Conv1d(ch, 1, 1)
        self.clip = nn.Linear(ch, 1)

    def forward(self, x):
        h = self.enc(x)
        b, c, f, t = h.shape
        h = self.tcn(F.relu(self.proj(h.reshape(b, c * f, t))))
        boundary = self.boundary(h).squeeze(1)
        w = torch.softmax(self.attn(h), dim=2)
        clip = self.clip((h * w).sum(dim=2)).squeeze(1)
        return boundary, clip


POS_WEIGHT = 3.0  # how much more a missed cut costs than a false one (cross-validated: 3 beat 8)


def loss_fn(boundary, clip, target, weight, regions, ys):
    n = min(boundary.shape[1], target.shape[1])
    boundary, target, weight = boundary[:, :n], target[:, :n], weight[:, :n]
    per = F.binary_cross_entropy_with_logits(boundary, target, reduction="none",
                                             pos_weight=torch.tensor(POS_WEIGHT, device=boundary.device))
    loss_b = (per * weight).sum() / weight.sum().clamp(min=1.0)
    # Weak real timing: each region must hold at least one cut (noisy-OR inside it).
    log_q = F.logsigmoid(-boundary)
    mil = []
    for i, regs in enumerate(regions):
        for a, z in regs:
            z = min(z, n)
            if z > a:
                mil.append(-torch.log((1.0 - torch.exp(log_q[i, a:z].sum())).clamp(min=1e-5)))
    loss_mil = torch.stack(mil).mean() if mil else boundary.sum() * 0.0
    loss_c = F.binary_cross_entropy_with_logits(clip, ys)
    return loss_b + 0.5 * loss_mil + 0.5 * loss_c


def train_model(pool, real_pos, real_neg, steps: int, seed: int, tag: str) -> DetectorNet:
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)
    net = DetectorNet().to(DEVICE)
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=1e-3, total_steps=steps, pct_start=0.1)
    scaler = torch.amp.GradScaler(DEVICE, enabled=DEVICE == "cuda")
    net.train()
    t0, running = time.time(), None
    for step in range(steps):
        x, target, weight, regions, ys = make_batch(rng, pool, real_pos, real_neg, 12)
        with torch.amp.autocast(DEVICE, enabled=DEVICE == "cuda"):
            boundary, clip = net(x)
            loss = loss_fn(boundary, clip, target, weight, regions, ys)
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        before = scaler.get_scale()
        scaler.step(opt)
        scaler.update()
        if scaler.get_scale() >= before:  # the optimizer really stepped (no inf/nan this batch)
            sched.step()
        running = loss.item() if running is None else 0.98 * running + 0.02 * loss.item()
        if (step + 1) % 200 == 0:
            print(f"  [{tag}] step {step + 1}/{steps} loss {running:.3f} ({time.time() - t0:.0f}s)", flush=True)
    return net.eval()


@torch.no_grad()
def predict_clip(net: DetectorNet, mel: np.ndarray) -> dict:
    """Per-step boundary probs over a whole clip (overlapping chunks, averaged) + clip prob."""
    total = mel.shape[0]
    probs = np.zeros(total // STEP_FRAMES + 1, dtype=np.float32)
    counts = np.zeros_like(probs)
    clip_logits = []
    x = normalize(mel)
    starts = list(range(0, max(1, total - CHUNK_FRAMES + 1), CHUNK_HOP))
    if starts[-1] + CHUNK_FRAMES < total:
        starts.append(total - CHUNK_FRAMES)
    for st in starts:
        piece = x[st:st + CHUNK_FRAMES]
        piece = piece[: piece.shape[0] - piece.shape[0] % STEP_FRAMES or None]
        t = torch.from_numpy(piece.T[None, None].copy()).to(DEVICE)
        boundary, clip = net(t)
        p = torch.sigmoid(boundary)[0].cpu().numpy()
        a = st // STEP_FRAMES
        probs[a:a + p.size] += p[: probs.size - a]
        counts[a:a + p.size] += 1
        clip_logits.append(float(clip))
    probs = probs / np.maximum(counts, 1)
    return {"probs": probs, "p_clip": float(torch.sigmoid(torch.tensor(max(clip_logits)))),
            "chunk_logits": np.array(clip_logits, dtype=np.float32)}


def peaks(probs: np.ndarray, thr: float) -> list[float]:
    return signals.peaks(probs, thr, STEP_S)


def noisy_or(probs: np.ndarray) -> float:
    return signals.noisy_or(probs, STEP_S)


# ------------------------------------------------------------------------------- eval

def score_row(y, s) -> dict:
    y, s = np.asarray(y), np.asarray(s, dtype=float)
    out = {"auc": round(float(roc_auc_score(y, s)), 3), "ap": round(float(average_precision_score(y, s)), 3)}
    order = np.argsort(-s)
    tp = np.cumsum(y[order])
    prec = tp / np.arange(1, len(y) + 1)
    rec = tp / max(1, y.sum())
    ok = prec >= 0.8
    out["recall_at_p80"] = round(float(rec[ok].max()), 3) if ok.any() else 0.0
    ok = rec >= 0.9
    out["precision_at_r90"] = round(float(prec[ok].max()), 3) if ok.any() else 0.0
    return out


def synth_boundary_eval(net, pool, thr: float, n: int = 200, tol_s: float = 1.5, seed: int = 123) -> dict:
    rng = np.random.default_rng(seed)
    tp = fp = fn = 0
    jump_fa = jump_n = 0
    for _ in range(n):
        mel, cuts = splice(rng, pool, True)
        pred = peaks(predict_clip(net, mel)["probs"], thr)
        truth = [c * FRAME_S for c in cuts]
        used = set()
        for t in truth:
            m = [i for i, p in enumerate(pred) if abs(p - t) <= tol_s and i not in used]
            if m:
                used.add(m[0])
                tp += 1
            else:
                fn += 1
        fp += len(pred) - len(used)
    for _ in range(n // 2):
        mel, cuts = splice(rng, pool, False)
        if peaks(predict_clip(net, mel)["probs"], thr):
            jump_fa += 1
        jump_n += 1
    p = tp / max(1, tp + fp)
    r = tp / max(1, tp + fn)
    return {"thr": thr, "precision": round(p, 3), "recall": round(r, 3),
            "f1": round(2 * p * r / max(1e-6, p + r), 3),
            "negative_clip_false_alarm": round(jump_fa / max(1, jump_n), 3)}


def weak_boundary_eval(rows: list[dict]) -> dict:
    """On REAL positives: how many Shazam-derived cut intervals held a predicted peak?"""
    hit = total = 0
    fp = pred_total = 0
    for r in rows:
        ints = [(b["lo"] + 3, b["hi"] - 3) for b in r["fp"]["boundaries"]]
        if not ints:
            continue
        total += len(ints)
        hit += sum(1 for a, b in ints if any(a <= p <= b for p in r["peaks"]))
        pred_total += len(r["peaks"])
        fp += sum(1 for p in r["peaks"] if not any(a <= p <= b for a, b in ints))
    return {"cut_intervals": total, "interval_recall": round(hit / max(1, total), 3),
            "peaks": pred_total, "peaks_outside_any_interval": round(fp / max(1, pred_total), 3)}


def smart_shazam_eval(rows: list[dict], max_gap: float = 30.0) -> dict:
    """How much would predicted cuts save? Replays the REAL recorded dense windows of
    held-out positives: exhaustive = every window; smart = only windows the probe plan would
    have requested (nearest recording), with the same retries as production. Uses
    out-of-fold cuts, so the model never saw these videos."""
    exhaustive_windows = smart_windows = 0
    found = wanted = 0
    per_video = []
    for r in rows:
        wins = sorted(r["windows"], key=lambda w: w["start"])
        by_start = {w["start"]: w for w in wins}
        if not wins:
            continue
        keys = {w["key"] for w in wins if w.get("key")}
        if not keys:
            continue
        duration = float(wins[-1]["start"] + signals.WINDOW_S)
        got: set[str] = set()
        used: set[int] = set()
        for seg in signals.plan_segments(r["peaks"], duration, max_gap):
            for attempt in range(3):
                start = signals.probe_starts(seg, duration, attempt)
                nearest = min(by_start, key=lambda s: abs(s - start))
                used.add(nearest)
                w = by_start[nearest]
                if w.get("key"):
                    got.add(w["key"])
                    break
        exhaustive_windows += len(wins)
        smart_windows += len(used)
        found += len(got)
        wanted += len(keys)
        per_video.append(len(got) / len(keys))
    return {"videos": len(per_video), "song_recall": round(found / max(1, wanted), 3),
            "median_video_recall": round(float(np.median(per_video)), 3) if per_video else 0.0,
            "window_ratio": round(smart_windows / max(1, exhaustive_windows), 3),
            "exhaustive_windows": exhaustive_windows, "smart_windows": smart_windows}


def main() -> None:
    global MODEL_DIR, POS_WEIGHT
    ap = argparse.ArgumentParser()
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--steps", type=int, default=3000)
    ap.add_argument("--final-steps", type=int, default=4000)
    ap.add_argument("--no-final", action="store_true")
    ap.add_argument("--pos-weight", type=float, default=POS_WEIGHT)
    ap.add_argument("--out", default=None, help="write here instead of data/detector/model")
    ap.add_argument("--from-oof", default=None,
                    help="reuse the held-out network scores saved by an earlier run (its oof.npz) "
                         "instead of training the folds again: for trying verdict changes in minutes")
    ap.add_argument("--reuse-net", action="store_true",
                    help="no final network training: keep the live detector.onnx, write a new verdict only")
    # "plain": tried with the no-music features on 2026-11-20 and they made it slightly worse (D31).
    # Both are always scored and printed, so a later run shows if more labels change that.
    ap.add_argument("--stack", choices=("gap", "plain"), default="plain",
                    help="which verdict goes live: with the no-music features (D31) or without")
    args = ap.parse_args()
    POS_WEIGHT = args.pos_weight
    live_dir = MODEL_DIR
    if args.out:
        MODEL_DIR = Path(args.out)

    t0 = time.time()
    clips = load_clips()
    pos, neg, pool = split_labelled(clips)
    real = pos + neg
    y = np.array([1 if c["label"] == "multi" else 0 for c in real])
    print(f"device={DEVICE} clips={len(clips)} positives={len(pos)} "
          f"(tagged {sum(c['origin'] == 'tag' for c in pos)}, fingerprint-relabelled "
          f"{sum(c['origin'] == 'fingerprint' for c in pos)}) negatives={len(neg)} pool={len(pool)}", flush=True)
    print(f"device memory ok; {sum(c['mel'].nbytes for c in clips) / 1e6:.0f} MB of features", flush=True)

    oof_clip = np.zeros(len(real))
    oof_nor = np.zeros(len(real))
    oof_peaks: list[list[float]] = [[] for _ in real]
    oof_probs: list[np.ndarray] = [np.zeros(0) for _ in real]
    # Every 60 s chunk's clip logit, not just the max: for verdict inputs that use them all
    # (DETECTOR_ROADMAP 1f). Older oof.npz files don't have them.
    oof_chunks: list[np.ndarray] = [np.zeros(0, dtype=np.float32) for _ in real]
    synth_rows = []
    PEAK_THR = 0.5
    skf = StratifiedKFold(n_splits=args.folds, shuffle=True, random_state=0)
    folds = [] if args.from_oof else list(skf.split(np.zeros(len(real)), y))
    if args.from_oof:
        cache = np.load(Path(args.from_oof) / "oof.npz", allow_pickle=True)
        ids = [int(i) for i in cache["ids"]]
        if ids != [c["id"] for c in real] or list(cache["y"]) != list(y):
            raise SystemExit("Labels changed since that run, so its held-out scores don't line up. "
                             "Run without --from-oof.")
        oof_clip, oof_nor = cache["clip"], cache["nor"]
        oof_probs = list(cache["probs"])
        if "chunks" in cache.files:
            oof_chunks = list(cache["chunks"])
        oof_peaks = [peaks(p, PEAK_THR) for p in oof_probs]
        synth_rows = json.loads(str(cache["synth"]))
        print(f"Reusing held-out network scores from {args.from_oof}", flush=True)
    for fold, (tr, va) in enumerate(folds):
        held = {real[i]["id"] for i in va}
        tr_pos = [real[i] for i in tr if y[i] == 1]
        tr_neg = [real[i] for i in tr if y[i] == 0]
        tr_pool = [c for c in pool if c["id"] not in held]
        net = train_model(tr_pool, tr_pos, tr_neg, args.steps, seed=fold, tag=f"fold{fold}")
        for i in va:
            res = predict_clip(net, real[i]["mel"])
            oof_clip[i] = res["p_clip"]
            oof_nor[i] = noisy_or(res["probs"])
            oof_peaks[i] = peaks(res["probs"], PEAK_THR)
            oof_probs[i] = res["probs"]
            oof_chunks[i] = res["chunk_logits"]
        va_pool = [real[i] for i in va if y[i] == 0]
        if len(va_pool) >= 8:
            for thr in (0.3, 0.5, 0.7):
                row = synth_boundary_eval(net, va_pool, thr, n=60, seed=100 + fold)
                row["fold"] = fold
                synth_rows.append(row)
        print(f"fold {fold} done. running AUC clip-head on this fold: "
              f"{roc_auc_score(y[va], oof_clip[va]):.3f} noisy-or: {roc_auc_score(y[va], oof_nor[va]):.3f} "
              f"({time.time() - t0:.0f}s)", flush=True)
        del net
        torch.cuda.empty_cache()
    if not args.from_oof:
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        np.savez(MODEL_DIR / "oof.npz", ids=np.array([c["id"] for c in real]), y=y, clip=oof_clip,
                 nor=oof_nor, probs=np.array(oof_probs, dtype=object), synth=json.dumps(synth_rows),
                 chunks=np.array(oof_chunks + [None], dtype=object)[:-1])

    # Baselines + stack, all scored on the same out-of-fold real videos.
    nov = np.array([signals.novelty_features(c["mel"]) for c in real])
    cap = np.array([signals.caption_features(signals.video_text(c["title"], c["caption"])) for c in real])
    sparse = np.array([1.0 if sparse_fingerprint_says_multi(c) else 0.0 for c in real])
    n_peaks = np.array([len(p) for p in oof_peaks], dtype=float)
    gap_x, gap_info = gap_feature_rows(real, oof_probs, PEAK_THR)
    lr = lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced"))
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=1)
    oof = lambda X: cross_val_predict(lr(), X, y, cv=cv, method="predict_proba")[:, 1]
    plain_x = np.array([signals.stack_features(oof_clip[i], oof_nor[i], int(n_peaks[i]), list(nov[i]), list(cap[i]))
                        for i in range(len(real))])
    gap_stack_x = np.hstack([plain_x, gap_x])
    audio_x = plain_x[:, :3]
    plain_oof, gap_oof = oof(plain_x), oof(gap_stack_x)
    table = {
        "novelty baseline (no neural)": score_row(y, oof(nov)),
        "caption text only": score_row(y, oof(cap)),
        "novelty + caption": score_row(y, oof(np.hstack([nov, cap]))),
        "neural clip head": score_row(y, oof_clip),
        "neural boundary head (noisy-OR)": score_row(y, oof_nor),
        "neural both heads": score_row(y, oof(audio_x)),
        "stack: neural + novelty + caption": score_row(y, plain_oof),
        "stack + no-music features (D31)": score_row(y, gap_oof),
    }
    use_gap = args.stack == "gap"
    stack_x, stack_oof = (gap_stack_x, gap_oof) if use_gap else (plain_x, plain_oof)
    print("\n=== Real held-out videos ===", flush=True)
    for name, row in table.items():
        print(f"  {name:38s} {row}", flush=True)
    # Only positives kept their dense windows, so a fair rate needs the subset rule above.
    tag_pos = np.array([c.get("origin") == "tag" for c in real])
    print(f"  sparse Shazam rule: flags {sparse[tag_pos].mean():.1%} of tagged multi-song videos "
          f"(negatives can't count here: anything it flags was relabelled multi)", flush=True)

    # Tagged-only view: fingerprint-relabelled positives are "easy" by construction, so also
    # report the task on videos only the user's own tag calls multi-song.
    keep = tag_pos | (y == 0)
    tagged_only = score_row(y[keep], stack_oof[keep])
    print(f"  stack, tagged positives only:          {tagged_only}", flush=True)
    # And where the model matters most: videos Shazam can't separate.
    hard = keep & ~(sparse == 1)
    if y[hard].sum() >= 3:
        print(f"  stack, Shazam-sparse can't tell ({int(y[hard].sum())} pos): {score_row(y[hard], stack_oof[hard])}", flush=True)

    weak = weak_boundary_eval([{"fp": real[i]["fp"], "peaks": oof_peaks[i]} for i in range(len(real)) if y[i] == 1])
    print(f"  real cuts (weak timing): {weak}", flush=True)
    # Hand-marked videos: changes found by spacing, where false peaks sit, the curve at music edges
    # (DETECTOR_ROADMAP 0a). The yardstick for every phase 1 variant.
    from scripts import detector_report
    boundary = detector_report.boundary_report([c["id"] for c in real], oof_probs, STEP_S, PEAK_THR)
    detector_report.print_report(boundary)
    summary: dict[str, dict] = {}
    for thr in (0.3, 0.5, 0.7):
        rows = [r for r in synth_rows if r["thr"] == thr]
        if rows:
            summary[str(thr)] = {k: round(float(np.mean([r[k] for r in rows])), 3)
                                 for k in ("precision", "recall", "f1", "negative_clip_false_alarm")}
    print(f"  synthetic cuts on held-out songs (+/-1.5 s): {summary}", flush=True)

    # Decision threshold: catch as many as possible while 70%+ of flagged runs are real.
    def operating_point(scores):
        order = np.argsort(-scores)
        tp = np.cumsum(y[order])
        prec = tp / np.arange(1, len(y) + 1)
        ok = np.where(prec >= 0.7)[0]
        thr = float(scores[order[ok[-1]]]) if ok.size else 0.5
        flagged = scores >= thr
        return thr, flagged, {"threshold": round(thr, 4), "precision": round(float(y[flagged].mean()), 3),
                              "recall": round(float(flagged[y == 1].mean()), 3),
                              "flag_rate_on_negatives": round(float(flagged[y == 0].mean()), 3)}

    # Where the no-music features should matter: videos with talk or silence in them (D31).
    has_gap = np.array([g["has_gap"] for g in gap_info])
    hand_gap = np.array([g["hand_gaps"] for g in gap_info])
    groups = {"singles with no-music parts": (y == 0) & has_gap, "singles without": (y == 0) & ~has_gap,
              "singles you marked gaps in": (y == 0) & hand_gap,
              "multis with no-music parts": (y == 1) & has_gap, "multis without": (y == 1) & ~has_gap}
    by_group = {}
    print("  operating points, and the share flagged multi per group (singles: lower is better; "
          "multis: higher is better):", flush=True)
    for name, scores in (("plain", plain_oof), ("gap", gap_oof)):
        _, flagged, pt = operating_point(scores)
        by_group[name] = {"point": pt, **{g: {"n": int(m.sum()), "flagged": round(float(flagged[m].mean()), 3) if m.any() else None,
                                              "mean_p": round(float(scores[m].mean()), 3) if m.any() else None}
                                          for g, m in groups.items()}}
        print(f"    {name:5s} {pt}", flush=True)
        for g in groups:
            print(f"          {g:30s} {by_group[name][g]}", flush=True)
    threshold, flagged, point = operating_point(stack_oof)
    print(f"  chosen operating point ({args.stack}): {point}", flush=True)
    best_thr = max(summary, key=lambda k: summary[k]["f1"]) if summary else "0.5"
    # Smart Shazam has different stakes from the classifier: a missed cut can lose a song, an
    # extra probe costs a second. So it gets its own settings: the cheapest combination that
    # still finds 90%+ of what the full sweep finds on real held-out videos.
    tagged = [i for i in range(len(real)) if y[i] == 1 and real[i].get("origin") == "tag"]
    sweep = []
    for thr in (0.05, 0.1, 0.15, 0.2, 0.3, 0.5):
        for gap in (10.0, 15.0, 20.0, 30.0):
            row = smart_shazam_eval([{"windows": real[i]["windows"], "peaks": peaks(oof_probs[i], thr)}
                                     for i in tagged], gap)
            row.update(probe_threshold=thr, max_gap=gap)
            sweep.append(row)
    good = [r for r in sweep if r["song_recall"] >= 0.9]
    smart = min(good, key=lambda r: r["window_ratio"]) if good else max(sweep, key=lambda r: r["song_recall"])
    print("  smart Shazam sweep (threshold, gap -> song recall, share of windows):", flush=True)
    for r in sweep:
        print(f"    {r['probe_threshold']:<5} {r['max_gap']:<5} -> {r['song_recall']:.3f} {r['window_ratio']:.3f}", flush=True)
    print(f"  chosen for smart Shazam: {smart}", flush=True)

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    meta_lr = lr().fit(stack_x, y)
    scaler, clf = meta_lr.steps[0][1], meta_lr.steps[1][1]
    metrics = {
        "trained_at": time.strftime("%Y-%m-%d %H:%M"),
        "counts": {"positives": len(pos), "tagged": int(tag_pos.sum()), "negatives": len(neg), "pool": len(pool)},
        "table": table, "tagged_only": tagged_only, "weak_cuts": weak, "synthetic_cuts": summary,
        "operating_point": point, "smart_shazam": smart, "seconds": round(time.time() - t0),
        "suspect_negatives_moved": [c["id"] for c in pos if c["origin"] == "fingerprint"],
        "stack_kind": args.stack, "no_music_groups": by_group, "boundary_report": boundary,
    }
    (MODEL_DIR / "metrics.json").write_text(json.dumps(metrics, indent=1), encoding="utf-8")
    # Every real video's held-out verdict score and its true label, nothing else. The system
    # guide (docs/guide) draws its precision/recall threshold demo from these.
    (MODEL_DIR / "oof_scores.json").write_text(json.dumps({
        "trained_at": metrics["trained_at"], "stack_kind": args.stack, "threshold": round(threshold, 4),
        "y": [int(v) for v in y], "plain": [round(float(v), 4) for v in plain_oof],
        "gap": [round(float(v), 4) for v in gap_oof]}), encoding="utf-8")
    if args.no_final:
        print("--no-final: metrics written, no model exported.", flush=True)
        return
    stack_meta = {"mean": scaler.mean_.tolist(), "scale": scaler.scale_.tolist(),
                  "coef": clf.coef_[0].tolist(), "intercept": float(clf.intercept_[0]),
                  "gap_features": use_gap,
                  "gap_model": ((gaps.model_info() or {}).get("version") if use_gap else None)}
    if args.reuse_net:
        # Same network, new verdict. The held-out scores came from fold networks, as they always
        # do: the final network is never scored on videos it hasn't seen either.
        live = json.loads((live_dir / "meta.json").read_text(encoding="utf-8"))
        if MODEL_DIR.resolve() != live_dir.resolve():
            import shutil
            shutil.copyfile(live_dir / "detector.onnx", MODEL_DIR / "detector.onnx")
        meta = {**live, "version": f"{live['version'].split('+')[0]}+{time.strftime('%Y%m%d-%H%M')}",
                "threshold": threshold, "stack": stack_meta, "stack_peak_threshold": PEAK_THR}
        (MODEL_DIR / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        print(f"kept the live network; wrote meta.json with the new verdict ({meta['version']})", flush=True)
        return

    print("\nTraining the final model on everything…", flush=True)
    final = train_model(pool, pos, neg, args.final_steps, seed=99, tag="final").cpu()
    dummy = torch.zeros(1, 1, N_MELS, 1600)

    class Wrap(nn.Module):
        def __init__(self, m):
            super().__init__()
            self.m = m

        def forward(self, x):
            b, c = self.m(x)
            return torch.sigmoid(b), c
    wrapped = Wrap(final).eval()
    torch.onnx.export(wrapped, dummy, str(MODEL_DIR / "detector.onnx.tmp"), dynamo=False,
                      input_names=["mel"], output_names=["boundary", "clip_logit"],
                      dynamic_axes={"mel": {3: "t"}, "boundary": {1: "steps"}}, opset_version=17)
    # The app runs the ONNX copy, so prove it computes the same thing before it goes live.
    import onnxruntime as ort
    probe = normalize(pos[0]["mel"][:1600]).T[None, None].astype(np.float32)
    # eval() again: export() restores the mode it found, recursively, so a wrapper that was
    # left in train mode would flip the whole model into dropout here.
    with torch.no_grad():
        want_b, want_c = wrapped.eval()(torch.from_numpy(probe))
    got_b, got_c = ort.InferenceSession(str(MODEL_DIR / "detector.onnx.tmp"),
                                        providers=["CPUExecutionProvider"]).run(None, {"mel": probe})
    drift = max(float(np.abs(want_b.numpy() - got_b).max()),
                float(np.abs(want_c.numpy() - got_c).max()))
    if drift > 1e-3:
        raise SystemExit(f"ONNX export differs from the trained model (max diff {drift:.5f}); not deploying")
    print(f"ONNX matches the trained model (max diff {drift:.6f})", flush=True)
    (MODEL_DIR / "detector.onnx.tmp").replace(MODEL_DIR / "detector.onnx")
    meta = {
        "version": time.strftime("%Y%m%d-%H%M"),
        "peak_threshold": float(best_thr),
        "stack_peak_threshold": PEAK_THR,
        "probe_threshold": smart["probe_threshold"],
        "probe_max_gap": smart["max_gap"],
        "threshold": threshold,
        "stack": stack_meta,
        "step_s": STEP_S, "step_frames": STEP_FRAMES,
        "chunk_frames": CHUNK_FRAMES, "chunk_hop": CHUNK_HOP,
    }
    (MODEL_DIR / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"exported detector.onnx + meta.json ({time.time() - t0:.0f}s total)", flush=True)


if __name__ == "__main__":
    main()
