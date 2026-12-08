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
# Labels are read from here. --db points it at a frozen copy, so variants trained hours apart
# (while the owner keeps labelling) are compared on the same videos and the same labels.
DB = ROOT / "data" / "backlog.db"
STEP_FRAMES = 8                  # model output resolution: 8 frames = 0.256 s
STEP_S = STEP_FRAMES * FRAME_S
CHUNK_FRAMES = 1875              # 60 s: training crop + inference chunk
CHUNK_HOP = 1406
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
MIN_GAP_S = 3.0                  # no music shorter than this is a pause inside music (as sections_to_labels)

# Phase 1 variants (docs/DETECTOR_ROADMAP.md §5), each a flag, so they run back to back and each
# change's effect shows on the same held-out videos. The defaults are the November 2026 recipe; a run
# without recipe flags trains the LIVE model's recipe instead (see main: train_options).
OPT = argparse.Namespace(pieces="legacy", clean=False, real_gaps=False, policy="legacy", nm_head=False,
                         id_dim=0, crop_labels=False, width=96, seed_offset=0, id_weight=0.3, id_detach=False,
                         enc_extra=False, proj2=0, tcn_layers=5, sec_share=0.0, id_branch="head",
                         nm_branch="head", nm_detach=False, nm_weight=0.5, nm_only=False, nm_from=None, nm_pad=None)
ID_WEIGHT = 0.3    # loss weight of the song-identity head
ID_TEMP = 0.1      # contrastive temperature
ID_PER_ITEM = 24   # steps sampled per clip for the identity loss
REAL_SONG = 10 ** 9  # song ids of hand-marked multis, kept apart from link ids


# ------------------------------------------------------------------------------ data

def explicit_labels() -> dict[int, dict]:
    """Labels given on the /train page: {link_id: {label, cuts}}. They beat inferred ones."""
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        rows = db.execute("select link_id, label, data_json from training_labels "
                          "where task = 'multisong' and label in ('multi', 'single')").fetchall()
    except sqlite3.OperationalError:
        return {}  # table not created yet
    finally:
        db.close()
    out = {}
    for lid, label, data in rows:
        d = json.loads(data or "{}")
        out[lid] = {"label": label, "cuts": d.get("cuts") or [], "sections": d.get("sections") or [],
                    "duration": d.get("duration")}
    return out


def link_texts() -> dict[int, tuple[str, str]]:
    """{link_id: (title, caption)} as the app stores them, for videos labelled on the page
    without a harvest row. Without this they trained on blank text while the app reads their
    real caption (91 of 441 labelled videos on 2026-12-01; the B27 kind of mismatch)."""
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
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
                      "sections": (e or {}).get("sections") or [],
                      "sec_duration": (e or {}).get("duration") or mel.shape[0] * FRAME_S,
                      "windows": r.get("windows") or [], "caption": r.get("caption") or "",
                      "title": r.get("title") or "", "duration": mel.shape[0] * FRAME_S,
                      "keys": {w["key"] for w in (r.get("windows") or []) if w.get("key")}})
    return clips


def gap_feature_rows(real: list[dict], oof_probs: list[np.ndarray], peak_thr: float):
    """(gap features per real video, [{has_gap, hand_gaps}]). The no-music scores behind them
    come from a gap model that never saw the video: its fold models for the videos it learns
    from, the live gap model for the rest. In-sample scores would be too good, and the verdict
    would learn to trust them more than it should (D31)."""
    labels, clips, with_gaps, marked, hits, weak = gap_train.load_data(DB, BASE / "features")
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


# ---------------------------------------------------------------- phase 1 data (flags)

def needs_nomusic() -> bool:
    return OPT.clean or OPT.real_gaps or OPT.nm_head or OPT.id_dim > 0 or OPT.policy == "divider"


def prepare_nomusic(clips: list[dict]) -> None:
    """Per clip and second: `nm_s` (chance of no music: hand marks where there are some, else the
    live gap model with silence counted certain) and `nm_t` (a no-music head target: hand marks
    exactly; elsewhere only confident music counts, as 0; NaN = unknown). The gap model only
    picks source stretches and confident-music seconds here; the targets the no-music head is
    judged on are hand marks of videos it never saw."""
    t0 = time.time()
    for c in clips:
        sec = gaps.second_features(c["mel"])
        q = gaps.smoothed_probs(sec, gaps.model_info()) if gaps.model_info() else None
        nm = gaps.no_music_track(c["mel"], q).astype(np.float32)
        tgt = np.where(nm < 0.15, 0.0, np.nan).astype(np.float32)
        if c["sections"]:
            lab = signals.sections_to_labels(c["sections"], c["sec_duration"])
            hand = np.zeros(nm.size, dtype=np.float32)
            for a, b in lab["gaps"]:
                hand[int(math.ceil(a)):int(math.floor(b))] = 1.0
            nm, tgt = hand.copy(), hand.copy()
            for a, b in lab["gaps"]:  # a hand mark's edge is only good to about a second
                for e in (a, b):
                    tgt[max(0, int(e) - 1):int(e) + 1] = np.nan
        c["nm_s"], c["nm_t"] = nm, tgt
        if OPT.nm_pad is not None and c["sections"]:  # the same target per frame, from the exact mark times
            segs = sorted([(x["start"], x["end"], x["song"]) for x in lab["sections"]] + [(a, b, None) for a, b in lab["gaps"]])
            c["nm_tf"] = frames_from_segs(segs, c["mel"].shape[0], lambda s: s)[0]
    print(f"no-music track for {len(clips)} clips ({time.time() - t0:.0f}s)", flush=True)


def gap_bank(clips: list[dict]) -> list[dict]:
    """Real no-music stretches (talk, silence, noise) from hand-marked videos, to splice into
    synthetic clips. Each keeps its level relative to its own video's music."""
    by_id = {c["id"]: c for c in clips}
    out = []
    for lid, ranges in gap_train.load_labels(DB).items():
        c = by_id.get(lid)
        if c is None:
            p = BASE / "features" / f"{lid}.npy"
            if not p.exists():
                continue
            c = {"id": lid, "mel": np.load(p).astype(np.float32)}
        mel = c["mel"]
        for a, b in ranges:
            fa, fb = int((a + 0.5) / FRAME_S), min(mel.shape[0], int((b - 0.5) / FRAME_S))
            if (fb - fa) * FRAME_S >= 1.5:
                out.append({"id": lid, "mel": mel[fa:fb], "rel": float(mel[fa:fb].mean() - mel.mean())})
    print(f"real no-music stretches for splicing: {len(out)} from {len({g['id'] for g in out})} videos, "
          f"{sum(g['mel'].shape[0] for g in out) * FRAME_S:.0f} s", flush=True)
    return out


SECTIONS: list[dict] = []  # --section-pieces: the current training run's marked song sections


def section_pieces(clips: list[dict]) -> list[dict]:
    """Owner's idea (2026-12-03): every hand-marked song section is a clean piece of one real song,
    cut the way real compilations cut, so splice2 can use it like a single-song clip. Parts of
    one song share an id (so a "multi" never pairs a song with itself); `src` is the video, so a
    fold leaves out the sections of the videos it is scored on, like everything else."""
    out = []
    trim = int(0.5 / FRAME_S)  # hand marks land a little off: keep the neighbour's edge out
    for c in clips:
        if not c["sections"]:
            continue
        lab = signals.sections_to_labels(c["sections"], c["sec_duration"])
        for x in lab["sections"]:
            fa, fb = int(x["start"] / FRAME_S) + trim, min(c["mel"].shape[0], int(x["end"] / FRAME_S) - trim)
            if (fb - fa) * FRAME_S >= 3.0:
                out.append({"id": REAL_SONG + c["id"] * 1000 + int(x["song"]), "src": c["id"], "section": True,
                            "mel": c["mel"][fa:fb], "duration": (fb - fa) * FRAME_S, "keys": set()})
    print(f"marked song sections as splice pieces: {len(out)} from {len({s['src'] for s in out})} videos, "
          f"{sum(s['duration'] for s in out):.0f} s (share of picks {OPT.sec_share})", flush=True)
    return out


def policy_cuts(segs: list[tuple[float, float, int | None]], duration: float) -> list[float]:
    """Boundary targets (seconds) for a timeline of (start, end, song) pieces, song None = no music.
    legacy: sections_to_labels (a change across a gap is a cut at BOTH gap edges, so the head is
      asked to fire at A's end before B is in view);
    inside: only song changes inside continuous music (a gap under MIN_GAP_S still counts as
      inside); music edges are target 0, and a change across a longer gap is left to the
      identity head;
    divider (the owner's): inside, plus every music edge of a gap >= MIN_GAP_S, whatever follows."""
    music = [(a, b, s) for a, b, s in segs if s is not None and b > a]
    if OPT.policy == "legacy":
        return signals.sections_to_labels([{"start": a, "end": b, "song": s} for a, b, s in music],
                                          duration)["cuts"]
    cuts: list[float] = []
    for (_a0, a1, sa), (b0, _b1, sb) in zip(music, music[1:]):
        if b0 - a1 < MIN_GAP_S:
            if sa != sb:
                cuts.append(round((a1 + b0) / 2, 2))
        elif OPT.policy == "divider":
            cuts += [round(a1, 2), round(b0, 2)]
    if OPT.policy == "divider" and music:
        if music[0][0] >= MIN_GAP_S:
            cuts.append(round(music[0][0], 2))
        if duration - music[-1][1] >= MIN_GAP_S:
            cuts.append(round(music[-1][1], 2))
    return sorted(cuts)


def frames_from_segs(segs, n: int, sid_of) -> tuple[np.ndarray, np.ndarray]:
    """Per-frame no-music target and song id from a timeline: NaN/-1 = unknown. Song ids skip
    the second around every edge, where the window holds both sides."""
    nm = np.full(n, np.nan, dtype=np.float32)
    sid = np.full(n, -1, dtype=np.int64)
    pad = int(0.5 / FRAME_S)
    # --nm-edge-pad (owner 2026-12-08: the marks are precise, so a short pause shouldn't vanish into
    # the edge allowance): the no-music target's allowance at each edge; song ids keep 0.5 s.
    npad = pad if OPT.nm_pad is None else int(round(OPT.nm_pad / FRAME_S))
    for a, b, s in segs:
        fa, fb = int(a / FRAME_S), min(n, int(b / FRAME_S))
        if s is None:
            nm[fa + npad:fb - npad] = 1.0
        else:
            nm[fa + npad:fb - npad] = 0.0
            sid[fa + 2 * pad:fb - 2 * pad] = sid_of(s)
    return nm, sid


def real_item(c: dict, start: int, n: int, positive: bool):
    """A crop of a real labelled video under the phase 1 options: (cuts frames or None, MIL
    windows, clip label, per-frame no-music target, per-frame song id)."""
    end_s = (start + n) * FRAME_S
    nm_t = np.full(n, np.nan, dtype=np.float32)
    sid = np.full(n, -1, dtype=np.int64)
    if c["sections"]:
        lab = signals.sections_to_labels(c["sections"], c["sec_duration"])
        secs = [(x["start"], x["end"], x["song"]) for x in lab["sections"]]
        segs = sorted(secs + [(a, b, None) for a, b in lab["gaps"]])
        cuts = [int(t / FRAME_S) - start for t in policy_cuts(segs, c["sec_duration"])]
        cuts = [x for x in cuts if 0 <= x < n]
        nm_full, sid_full = frames_from_segs(segs, c["mel"].shape[0],
                                             (lambda s: REAL_SONG + c["id"] * 1000 + s) if positive else (lambda s: c["id"]))
        nm_t, sid = nm_full[start:start + n], sid_full[start:start + n]
        in_crop = {s for a, b, s in secs if min(b, end_s) - max(a, start * FRAME_S) >= 1.0}
        y = float(len(in_crop) >= 2) if OPT.crop_labels else float(positive)
        return cuts, [], y, nm_t, sid
    if positive and c["cuts"]:
        return [x - start for x in c["cuts"] if 0 <= x - start < n], [], 1.0, nm_t, sid
    if positive:
        lo_hi = [(max(0.0, (b["lo"] + 3 - start * FRAME_S)), b["hi"] - 3 - start * FRAME_S)
                 for b in c["fp"]["boundaries"]]
        return None, [(a, b) for a, b in lo_hi if b > 0 and a < n * FRAME_S], 1.0, nm_t, sid
    # An unmarked single: one song, so every confidently-music second is that song.
    if "nm_s" in c:
        sec = np.clip((np.arange(n) + start) * FRAME_S, 0, c["nm_s"].size - 1).astype(int)
        sid = np.where(c["nm_s"][sec] < 0.15, c["id"], -1).astype(np.int64)
    return [], [], 0.0, nm_t, sid


def splice2(rng: np.random.Generator, pool: list[dict], want_multi: bool, bank: list[dict]):
    """The phase 1 synthetic clip: (mel, cuts, y, per-frame no-music target, per-frame song id).
    --pieces short: pieces 1-30 s (was 4-30), 15% rapid-fire clips of 6-20 pieces of 0.8-3 s,
      jump-cuts inside one song down to 1 s; fast changes were found 23% of the time.
    --clean-sources: a piece avoids stretches its own video has no music in (else "talk -> song"
      inside one piece teaches the head that talk edges are cuts, or that they never are).
    --real-gaps: real no-music stretches spliced in: song-gap-same song, talk-song-talk (singles),
      A-gap-B (multis); what the boundary head should do there is --gap-policy's call."""
    level = float(rng.uniform(-25, -10))
    short = OPT.pieces == "short"
    lo_len = 1.0 if short else 4.0
    # "rapid": only the rapid-fire clips, normal piece and jump-cut lengths (short pieces made
    # things worse on 2026-12-01; this tells which half did it).
    rapid_ok = OPT.pieces in ("short", "rapid")

    def take(clip, seconds):
        n = max(1, min(int(seconds / FRAME_S), clip["mel"].shape[0]))
        best = None
        for _ in range(6 if OPT.clean else 1):
            st = int(rng.integers(0, clip["mel"].shape[0] - n + 1))
            share = 0.0
            if OPT.clean and "nm_s" in clip:
                a, b = int(st * FRAME_S), int((st + n) * FRAME_S) + 1
                share = float(clip["nm_s"][a:b].mean()) if clip["nm_s"][a:b].size else 0.0
            if best is None or share < best[0]:
                best = (share, st)
            if share < 0.2:
                break
        st = best[1]
        seg = equalize(clip["mel"][st:st + n], level + float(rng.uniform(-3, 3)))
        return seg, st

    def gap(seconds):
        g = bank[int(rng.integers(len(bank)))]
        n = max(1, min(int(seconds / FRAME_S), g["mel"].shape[0]))
        st = int(rng.integers(0, g["mel"].shape[0] - n + 1))
        seg = g["mel"][st:st + n]
        return seg - seg.mean() + level + g["rel"] + float(rng.uniform(-3, 3))

    def gap_len():
        return math.exp(rng.uniform(math.log(1.5), math.log(20)))

    def pick():
        if SECTIONS and rng.random() < OPT.sec_share:
            return SECTIONS[int(rng.integers(len(SECTIONS)))]
        return pool[int(rng.integers(len(pool)))]

    plan: list[tuple[str, dict | None, float]] = []  # (kind, source clip, seconds)
    use_gaps = OPT.real_gaps and bank
    if not want_multi:
        clip = pick()
        r = rng.random()
        if use_gaps and r < 0.35:
            pattern = ["gS", "Sg", "gSg", "SgS", "SgSgS", "gSgS"][int(rng.integers(6))]
            plan = [("gap", None, gap_len()) if ch == "g" else ("music", clip, float(rng.uniform(4, 25)))
                    for ch in pattern]
        elif rng.random() < 0.3 and clip["duration"] > 20:  # jump-cut inside ONE song
            k = int(rng.integers(2, 9 if short else 5))
            plan = [("music", clip, math.exp(rng.uniform(math.log(lo_len), math.log(15)))) for _ in range(k)]
        else:
            plan = [("music", clip, float(rng.uniform(10, 60)))]
    else:
        rapid = rapid_ok and rng.random() < 0.15
        n_seg = int(rng.integers(6, 21)) if rapid else int(rng.integers(2, 8))
        picks: list[dict] = []
        tries = 0
        while len(picks) < n_seg and tries < 80:
            tries += 1
            c = pick()
            if all(c["id"] != p["id"] and not (c["keys"] & p["keys"]) for p in picks):
                picks.append(c)
        lens = ([float(rng.uniform(0.8, 3.0)) for _ in picks] if rapid else
                [math.exp(rng.uniform(math.log(lo_len), math.log(30))) for _ in picks])
        with_gaps = use_gaps and not rapid and rng.random() < 0.4
        if with_gaps and rng.random() < 0.2:
            plan.append(("gap", None, gap_len()))
        for k, (c, sec) in enumerate(zip(picks, lens)):
            plan.append(("music", c, sec))
            if with_gaps and k < len(picks) - 1 and rng.random() < 0.5:
                plan.append(("gap", None, gap_len()))
                if rng.random() < 0.3:  # the same song resumes after the gap, then the next one
                    plan += [("music", c, math.exp(rng.uniform(math.log(lo_len), math.log(20)))),
                             ("gap", None, gap_len())] if rng.random() < 0.5 else \
                            [("music", c, math.exp(rng.uniform(math.log(lo_len), math.log(20))))]
        if with_gaps and rng.random() < 0.2:
            plan.append(("gap", None, gap_len()))

    # Assemble. Different songs crossfade 30% of the time (as before); talk edges get a short
    # fade half the time; jump-cuts inside one song are hard cuts.
    mel = None
    segs: list[tuple[float, float, int | None]] = []
    pieces: list[tuple[int, int, dict, int]] = []  # (frame in the output, frames, source, frame in source)
    prev = None
    for kind, clip, sec in plan:
        if kind == "gap":
            seg, src_st = gap(sec), 0
        else:
            seg, src_st = take(clip, sec)
        song = None if kind == "gap" else clip["id"]
        fade = 0
        if mel is not None and prev is not None:
            if kind == "music" and prev[0] == "music" and prev[1] is not clip and rng.random() < 0.3:
                fade = int(rng.uniform(0.2, 2.0) / FRAME_S)
            elif (kind == "gap") != (prev[0] == "gap") and rng.random() < 0.5:
                fade = int(rng.uniform(0.1, 0.5) / FRAME_S)
        if mel is None:
            start = 0
            mel = seg
        else:
            if fade and fade <= seg.shape[0] and fade <= mel.shape[0]:
                start = mel.shape[0] - fade // 2
                segs[-1] = (segs[-1][0], start * FRAME_S, segs[-1][2])  # the edge is mid-fade
            else:
                start, fade = mel.shape[0], 0
            mel = crossfade(mel, seg, fade)
        segs.append((start * FRAME_S, (start + seg.shape[0] - fade // 2) * FRAME_S, song))
        if kind == "music":
            pieces.append((start - fade // 2, seg.shape[0], clip, src_st))
        prev = (kind, clip)
    # Pieces from one source in a row are one stretch of that song (a jump-cut): merge them.
    merged: list[list] = []
    for a, b, s in segs:
        if merged and merged[-1][2] == s and abs(a - merged[-1][1]) < 1e-6 and s is not None:
            merged[-1][1] = b
        else:
            merged.append([a, b, s])
    segs = [(a, b, s) for a, b, s in merged]
    duration = mel.shape[0] * FRAME_S
    cuts = [int(t / FRAME_S) for t in policy_cuts(segs, duration)]
    nm, sid = frames_from_segs(segs, mel.shape[0], lambda s: s)
    # Inside a source piece, its own no-music seconds aren't music (--clean-sources only makes
    # them rarer): only the source's known or confident music counts, for both extra heads.
    for at, n, clip, src_st in pieces:
        if "nm_t" not in clip:
            continue
        if "nm_tf" in clip:  # --nm-edge-pad: per frame, exact
            t = clip["nm_tf"][np.clip(np.arange(n) + src_st, 0, clip["nm_tf"].size - 1)]
        else:
            sec = np.clip(((np.arange(n) + src_st) * FRAME_S).astype(int), 0, clip["nm_t"].size - 1)
            t = clip["nm_t"][sec]
        lo, hi = max(0, at), min(mel.shape[0], at + n)
        t = t[lo - at:hi - at]
        unknown, talk = np.isnan(t), t > 0.5
        nm[lo:hi][unknown] = np.nan
        nm[lo:hi][talk] = 1.0
        sid[lo:hi][unknown | talk] = -1
    return mel, cuts, segs, nm, sid


def make_batch(rng, pool, real_pos, real_neg, size: int, bank=None):
    if OPT.pieces != "legacy" or OPT.clean or OPT.real_gaps or OPT.policy != "legacy" or OPT.nm_head \
            or OPT.id_dim or OPT.crop_labels or OPT.sec_share:
        return make_batch2(rng, pool, real_pos, real_neg, size, bank or [])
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


def make_batch2(rng, pool, real_pos, real_neg, size: int, bank: list[dict]) -> dict:
    """make_batch under the phase 1 options. Same mix (15% real multi, 15% real single, 70%
    synthetic), plus per-step targets for the no-music and song-identity heads."""
    items = []
    for _ in range(size):
        r = rng.random()
        if (r < 0.15 and real_pos) or (r < 0.3 and real_neg):
            positive = r < 0.15
            c = (real_pos if positive else real_neg)[int(rng.integers(len(real_pos if positive else real_neg)))]
            start = int(rng.integers(0, max(1, c["mel"].shape[0] - CHUNK_FRAMES + 1)))
            mel = c["mel"][start:start + CHUNK_FRAMES]
            cuts, win, y, nm, sid = real_item(c, start, mel.shape[0], positive)
            mask_near = []
            if OPT.policy == "divider" and not positive and not c["sections"] and "nm_s" in c:
                # An unmarked single may have talk: its music edges would be dividers, so leave
                # the seconds around likely edges out of the boundary loss.
                m = c["nm_s"] > 0.5
                edges = np.where(m[1:] != m[:-1])[0] + 1
                mask_near = [e / FRAME_S - start for e in edges if 0 <= e / FRAME_S - start < mel.shape[0]]
            items.append((mel, cuts, win, y, nm, sid, mask_near))
        else:
            mel, cuts, segs, nm, sid = splice2(rng, pool, rng.random() < 0.5, bank)
            n = min(mel.shape[0], CHUNK_FRAMES)
            songs = {s for a, b, s in segs if s is not None and min(b, n * FRAME_S) - a >= 1.0}
            items.append((mel[:n], [c for c in cuts if c < n], [], float(len(songs) >= 2), nm[:n], sid[:n], []))
    t_max = max(m.shape[0] for m, *_ in items)
    t_max = t_max - t_max % STEP_FRAMES + STEP_FRAMES
    steps = t_max // STEP_FRAMES
    xs = np.zeros((size, 1, N_MELS, t_max), dtype=np.float32)
    target = np.zeros((size, steps), dtype=np.float32)
    weight = np.zeros((size, steps), dtype=np.float32)
    nm_t = np.zeros((size, steps), dtype=np.float32)
    nm_w = np.zeros((size, steps), dtype=np.float32)
    regions: list[list[tuple[int, int]]] = []
    ys = np.zeros(size, dtype=np.float32)
    id_b, id_s, id_lab = [], [], []
    for i, (mel, cuts, win, y, nm, sid, mask_near) in enumerate(items):
        xs[i, 0, :, :mel.shape[0]] = augment(rng, normalize(mel)).T
        used = mel.shape[0] // STEP_FRAMES
        if cuts is not None:
            weight[i, :used] = 1.0
            for c in cuts:
                centre = c / STEP_FRAMES
                for s in range(max(0, int(centre) - 4), min(used, int(centre) + 5)):
                    target[i, s] = max(target[i, s], math.exp(-((s - centre) ** 2) / 2.0))
            for e in mask_near:
                centre = int(e / STEP_FRAMES)
                weight[i, max(0, centre - 8):min(used, centre + 9)] = 0.0
        regions.append([(max(0, int(a / STEP_S)), min(used, int(b / STEP_S) + 1)) for a, b in win])
        ys[i] = y
        mid = np.arange(used) * STEP_FRAMES + STEP_FRAMES // 2
        mid = mid[mid < nm.size]
        v = nm[mid]
        ok = ~np.isnan(v)
        nm_t[i, :mid.size][ok] = v[ok]
        nm_w[i, :mid.size][ok] = 1.0
        if OPT.id_dim:
            sv = sid[mid]
            cand = np.where(sv >= 0)[0]
            if cand.size:
                pick = rng.choice(cand, size=min(ID_PER_ITEM, cand.size), replace=False)
                id_b += [i] * pick.size
                id_s += pick.tolist()
                id_lab += sv[pick].tolist()
    t = lambda a: torch.from_numpy(a).to(DEVICE)
    return {"x": t(xs), "target": t(target), "weight": t(weight), "regions": regions, "ys": t(ys),
            "nm_t": t(nm_t), "nm_w": t(nm_w),
            "id": (t(np.array(id_b, dtype=np.int64)), t(np.array(id_s, dtype=np.int64)),
                   t(np.array(id_lab, dtype=np.int64))) if id_b else None}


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
    exactly when a transition happens. The dilated stack sees about +/-16 s around each step
    (5 layers; --tcn-layers 6 doubles it), enough to compare "before" with "after"."""

    def __init__(self, ch: int = 96, drop: float = 0.15, nomusic: bool = False, id_dim: int = 0,
                 id_detach: bool = False, enc_extra: bool = False, proj2: int = 0, tcn_layers: int = 5,
                 id_branch: str = "head", nm_branch: str = "head", nm_detach: bool = False):
        super().__init__()
        def block(a, b, pool):
            layers = [nn.Conv2d(a, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(),
                      nn.Conv2d(b, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(), nn.MaxPool2d(pool)]
            if enc_extra:
                # Owner's idea (2026-12-02): one more conv pair per stage at the pooled size, no
                # pooling, so each stage has more to work with before the next halving.
                layers += [nn.Conv2d(b, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(),
                           nn.Conv2d(b, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU()]
            return nn.Sequential(*layers)
        self.enc = nn.Sequential(block(1, 16, (2, 2)), block(16, 32, (2, 2)),
                                 block(32, 64, (2, 2)), block(64, 64, (2, 1)))
        flat = 64 * (N_MELS // 16)
        # Owner's idea: two projection steps (flat -> proj2 -> ch) instead of one.
        self.proj = (nn.Sequential(nn.Conv1d(flat, proj2, 1), nn.ReLU(), nn.Conv1d(proj2, ch, 1)) if proj2
                     else nn.Conv1d(flat, ch, 1))
        dil = [2 ** i for i in range(tcn_layers)]  # 1..16 sees +/-16 s; each extra layer doubles it
        self.tcn = nn.Sequential(*[TCNBlock(ch, d, drop) for d in dil])
        self.boundary = nn.Conv1d(ch, 1, 1)
        self.attn = nn.Conv1d(ch, 1, 1)
        self.clip = nn.Linear(ch, 1)
        # Phase 1 heads, both 1x1 convs on the TCN output like the boundary head: per step, the
        # chance of no music, and a unit-length "which song is this" fingerprint.
        self.nomusic = nn.Conv1d(ch, 1, 1) if nomusic else None
        self.ident = nn.Conv1d(ch, id_dim, 1) if id_dim else None
        # --id-detach: the identity head reads the shared features without training them (with
        # gradients into the trunk it cost the other heads, even at weight 0.05: 2026-12-02), so
        # it gets two layers of its own to learn with.
        self.id_detach = bool(id_dim and id_detach)
        self.id_branch = id_branch if id_dim else "head"
        if self.id_detach and self.id_branch == "head":
            self.ident = nn.Sequential(nn.Conv1d(ch, 64, 1), nn.ReLU(), nn.Conv1d(64, id_dim, 1))
        # Owner's idea (2026-12-03): the fingerprint splits off earlier, with its own time layers
        # ("tcn": after the shared projection) or its own projection too ("proj": right after the
        # encoder), so the other heads keep the shared TCN to themselves. With --id-detach the
        # shared part it reads is frozen for it (its loss doesn't train anything shared).
        if self.id_branch in ("tcn", "proj"):
            self.id_tcn = nn.Sequential(*[TCNBlock(ch, d, drop) for d in dil])
        if self.id_branch == "proj":
            self.id_proj = nn.Conv1d(flat, ch, 1)
        # Owner's idea (2026-12-04), as for the fingerprint: if the no-music head drags the other
        # heads down, give it its own time layers ("tcn") or its own projection too ("proj"), and
        # optionally a one-way valve (--nm-detach: its loss trains nothing shared). On the plain
        # head the valve comes with two layers of its own, like the fingerprint's.
        self.nm_branch = nm_branch if nomusic else "head"
        self.nm_detach = bool(nomusic and nm_detach)
        if self.nm_branch in ("tcn", "proj"):
            self.nm_tcn = nn.Sequential(*[TCNBlock(ch, d, drop) for d in dil])
        if self.nm_branch == "proj":
            self.nm_proj = nn.Conv1d(flat, ch, 1)
        if self.nm_detach and self.nm_branch == "head":
            self.nomusic = nn.Sequential(nn.Conv1d(ch, 64, 1), nn.ReLU(), nn.Conv1d(64, 1, 1))

    def forward(self, x):
        h = self.enc(x)
        b, c, f, t = h.shape
        z = h.reshape(b, c * f, t)
        p = F.relu(self.proj(z))
        h = self.tcn(p)
        boundary = self.boundary(h).squeeze(1)
        w = torch.softmax(self.attn(h), dim=2)
        clip = self.clip((h * w).sum(dim=2)).squeeze(1)
        if self.nomusic is None and self.ident is None:
            return boundary, clip  # the live model's two outputs, unchanged
        nm = None
        if self.nomusic is not None:
            if self.nm_branch == "tcn":
                nm = self.nomusic(self.nm_tcn(p.detach() if self.nm_detach else p)).squeeze(1)
            elif self.nm_branch == "proj":
                nm = self.nomusic(self.nm_tcn(F.relu(self.nm_proj(z.detach() if self.nm_detach else z)))).squeeze(1)
            else:
                nm = self.nomusic(h.detach() if self.nm_detach else h).squeeze(1)
        emb = None
        if self.ident is not None:
            if self.id_branch == "tcn":
                e = self.ident(self.id_tcn(p.detach() if self.id_detach else p))
            elif self.id_branch == "proj":
                e = self.ident(self.id_tcn(F.relu(self.id_proj(z.detach() if self.id_detach else z))))
            else:
                e = self.ident(h.detach() if self.id_detach else h)
            emb = F.normalize(e.float(), dim=1)
        return boundary, clip, nm, emb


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


def supcon(emb: torch.Tensor, ident) -> torch.Tensor:
    """Supervised contrastive loss on sampled steps: steps of the same song pull together, of
    different songs push apart, across the whole batch (so across clips too)."""
    bi, si, lab = ident
    keep = si < emb.shape[2]
    bi, si, lab = bi[keep], si[keep], lab[keep]
    z = emb[bi, :, si].float()
    sim = z @ z.T / ID_TEMP
    eye = torch.eye(z.shape[0], dtype=torch.bool, device=z.device)
    pos = (lab[:, None] == lab[None, :]) & ~eye
    logp = sim.masked_fill(eye, -1e9)
    logp = logp - torch.logsumexp(logp, dim=1, keepdim=True)
    n_pos = pos.sum(1)
    ok = (n_pos > 0) & (n_pos < z.shape[0] - 1)  # needs a same-song step and a different-song one
    if not ok.any():
        return emb.sum() * 0.0
    return (-(logp * pos).sum(1)[ok] / n_pos[ok]).mean()


def loss_all(out, batch) -> torch.Tensor:
    boundary, clip = out[0], out[1]
    loss = loss_fn(boundary, clip, batch["target"], batch["weight"], batch["regions"], batch["ys"])
    if OPT.nm_only:  # a separate no-music model built like the network: only the no-music lesson trains it
        loss = loss * 0.0
    if len(out) > 2 and out[2] is not None:
        n = min(out[2].shape[1], batch["nm_t"].shape[1])
        w = batch["nm_w"][:, :n]
        per = F.binary_cross_entropy_with_logits(out[2][:, :n].float(), batch["nm_t"][:, :n], reduction="none")
        loss = loss + (1.0 if OPT.nm_only else OPT.nm_weight) * (per * w).sum() / w.sum().clamp(min=1.0)
    if len(out) > 3 and out[3] is not None and batch["id"] is not None:
        with torch.autocast(DEVICE, enabled=False):  # fp16 would turn the -1e9 mask into -inf, then NaN
            loss = loss + ID_WEIGHT * supcon(out[3], batch["id"])
    return loss


def train_model(pool, real_pos, real_neg, steps: int, seed: int, tag: str, bank=None,
                sections=None) -> DetectorNet:
    global SECTIONS
    SECTIONS = list(sections or [])
    seed += OPT.seed_offset
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)
    net = DetectorNet(OPT.width, nomusic=OPT.nm_head, id_dim=OPT.id_dim, id_detach=OPT.id_detach,
                      enc_extra=OPT.enc_extra, proj2=OPT.proj2, tcn_layers=OPT.tcn_layers,
                      id_branch=OPT.id_branch, nm_branch=OPT.nm_branch, nm_detach=OPT.nm_detach).to(DEVICE)
    if tag in ("fold0", "final"):
        print(f"  parameters: {sum(p.numel() for p in net.parameters()):,}", flush=True)
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=1e-3, total_steps=steps, pct_start=0.1)
    scaler = torch.amp.GradScaler(DEVICE, enabled=DEVICE == "cuda")
    net.train()
    t0, running = time.time(), None
    for step in range(steps):
        batch = make_batch(rng, pool, real_pos, real_neg, 12, bank)
        with torch.amp.autocast(DEVICE, enabled=DEVICE == "cuda"):
            if isinstance(batch, dict):
                loss = loss_all(net(batch["x"]), batch)
            else:
                x, target, weight, regions, ys = batch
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
    nm_acc = np.zeros_like(probs)
    emb_acc = np.zeros((probs.size, OPT.id_dim), dtype=np.float32) if OPT.id_dim else None
    clip_logits = []
    x = normalize(mel)
    starts = list(range(0, max(1, total - CHUNK_FRAMES + 1), CHUNK_HOP))
    if starts[-1] + CHUNK_FRAMES < total:
        starts.append(total - CHUNK_FRAMES)
    for st in starts:
        piece = x[st:st + CHUNK_FRAMES]
        piece = piece[: piece.shape[0] - piece.shape[0] % STEP_FRAMES or None]
        t = torch.from_numpy(piece.T[None, None].copy()).to(DEVICE)
        out = net(t)
        boundary, clip = out[0], out[1]
        p = torch.sigmoid(boundary)[0].cpu().numpy()
        a = st // STEP_FRAMES
        k = min(p.size, probs.size - a)
        probs[a:a + k] += p[:k]
        counts[a:a + k] += 1
        if len(out) > 2 and out[2] is not None:
            nm_acc[a:a + k] += torch.sigmoid(out[2])[0].float().cpu().numpy()[:k]
        if emb_acc is not None:
            emb_acc[a:a + k] += out[3][0].T.float().cpu().numpy()[:k]
        clip_logits.append(float(clip))
    probs = probs / np.maximum(counts, 1)
    res = {"probs": probs, "p_clip": float(torch.sigmoid(torch.tensor(max(clip_logits)))),
           "chunk_logits": np.array(clip_logits, dtype=np.float32)}
    if OPT.nm_head:
        res["nm"] = nm_acc / np.maximum(counts, 1)
    if emb_acc is not None:
        res["emb"] = (emb_acc / (np.linalg.norm(emb_acc, axis=1, keepdims=True) + 1e-6)).astype(np.float16)
    return res


def song_change_probs(probs: np.ndarray, nm: np.ndarray, side_steps: int = 6) -> np.ndarray:
    """Divider policy: the boundary head fires at music edges too, so a song change is a divider
    with music on both sides (the no-music head's mean over 1.5 s each side)."""
    pad = np.pad(nm, side_steps, mode="edge")
    c = np.cumsum(np.r_[0.0, pad])
    n = probs.size
    before = (c[side_steps:side_steps + n] - c[0:n]) / side_steps
    after = (c[2 * side_steps + 1:2 * side_steps + 1 + n] - c[side_steps + 1:side_steps + 1 + n]) / side_steps
    return (probs * (1 - before) * (1 - after)).astype(np.float32)


def verdict_mlp():
    """The MLP verdict the combination grid picked (verdict_lab "MLP (1 hidden layer)"): a small
    network, its size and weight decay chosen by inner cross-validation on average precision."""
    from sklearn.model_selection import GridSearchCV
    from sklearn.neural_network import MLPClassifier
    inner = StratifiedKFold(n_splits=3, shuffle=True, random_state=11)
    return GridSearchCV(make_pipeline(StandardScaler(), MLPClassifier(max_iter=3000, random_state=0)),
                        {"mlpclassifier__hidden_layer_sizes": [(8,), (16,)], "mlpclassifier__alpha": [0.3, 1.0, 3.0, 10.0]},
                        scoring="average_precision", cv=inner)


def export_verdict(fitted) -> dict:
    """The fitted verdict as plain numbers for app/multisong/detector/model.py (numpy only)."""
    pipe = getattr(fitted, "best_estimator_", fitted)
    scaler, clf = pipe.steps[0][1], pipe.steps[1][1]
    out = {"mean": scaler.mean_.tolist(), "scale": scaler.scale_.tolist()}
    if hasattr(clf, "coefs_"):  # MLP: relu hidden layers, logistic output
        out.update(kind="mlp", weights=[w.tolist() for w in clf.coefs_], biases=[b.tolist() for b in clf.intercepts_],
                   params={k: str(v) for k, v in getattr(fitted, "best_params_", {}).items()})
    else:
        out.update(kind="lr", coef=clf.coef_[0].tolist(), intercept=float(clf.intercept_[0]))
    return out


CAPTION_STAGED = "caption_staged"  # in MODEL_DIR: a caption model retrained for this verdict, swapped in with it


def caption_oof_column(real: list[dict], db: str | None = None) -> tuple[str, np.ndarray]:
    """Each labelled video's held-out caption logit (scripts/caption_train.py), in `real` order.
    If the live caption model's scores don't cover today's labels (new videos, changed labels), the
    caption model is retrained first, into MODEL_DIR/caption_staged, so the live one isn't touched
    until the verdict that reads the new one goes live with it (`install_caption`)."""
    import subprocess

    def load(path: Path):
        if not path.exists():
            return None
        d = json.loads(path.read_text(encoding="utf-8"))
        at = {i: k for k, i in enumerate(d["ids"])}
        ok = all(c["id"] in at and d["y"][at[c["id"]]] == int(c["label"] == "multi") for c in real)
        return (d["version"], np.array([[d["logit"][at[c["id"]]]] for c in real])) if ok else None

    got = load(config.DATA_DIR / "detector" / "caption" / "oof.json") or load(MODEL_DIR / CAPTION_STAGED / "oof.json")
    if got:
        return got
    print("caption scores are stale for these labels: retraining the caption model first", flush=True)
    cmd = [sys.executable, str(Path(__file__).parent / "caption_train.py"), "--out", str(MODEL_DIR / CAPTION_STAGED)]
    subprocess.run(cmd + (["--db", db] if db else []), check=True)
    got = load(MODEL_DIR / CAPTION_STAGED / "oof.json")
    if not got:
        raise SystemExit("caption scores still don't match the labels after retraining the caption model")
    return got


def install_caption(version: str | None) -> None:
    """Going live in the app's folder: put the caption model this verdict was trained with in place
    first (encoder + tokenizer are unchanged; only the LR weights and held-out scores move)."""
    import shutil
    staged = MODEL_DIR / CAPTION_STAGED
    if not version or not (staged / "caption_lr.json").exists():
        return
    if json.loads((staged / "caption_lr.json").read_text(encoding="utf-8"))["version"] != version:
        return
    live = config.DATA_DIR / "detector" / "caption"
    for f in ("oof.json", "caption_lr.json"):
        shutil.copyfile(staged / f, live / f)
    print(f"caption model {version} installed", flush=True)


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
    global MODEL_DIR, POS_WEIGHT, DB, ID_WEIGHT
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
    ap.add_argument("--db", default=None, help="read labels from this copy of backlog.db (a frozen snapshot)")
    # Verdict extras (DETECTOR_ROADMAP §11): the combination grid found MLP + caption model + length
    # inputs beats the plain LR (AP 0.742 vs 0.719, base recipe, 3 seeds); none alone did.
    # With none of these three given, the verdict copies the live one's kind (meta.json), so the
    # /train Retrain button keeps what's live instead of falling back to the old LR (D38).
    ap.add_argument("--caption", action="store_true",
                    help="verdict input: the e5 caption model's held-out logit (retrains the caption model if stale)")
    ap.add_argument("--length", action="store_true", help="verdict inputs: signals.length_features")
    ap.add_argument("--verdict", choices=("lr", "mlp"), default=None, help="the verdict formula")
    # Phase 1 variants (DETECTOR_ROADMAP §5). None of them is live; defaults = the live recipe.
    ap.add_argument("--pieces", choices=("legacy", "short", "rapid"), default="legacy",
                    help="1a: synthetic piece lengths (short: 1-30 s + rapid-fire + 1 s jump-cuts; rapid: rapid-fire only)")
    ap.add_argument("--clean-sources", action="store_true", help="1b: pieces avoid their video's no-music parts")
    ap.add_argument("--real-gaps", action="store_true", help="1b: splice real hand-marked no-music stretches in")
    ap.add_argument("--gap-policy", choices=("legacy", "inside", "divider"), default="legacy",
                    help="1c: what the boundary head is asked at music edges")
    ap.add_argument("--nomusic-head", action="store_true", help="1d: per-step no-music head")
    ap.add_argument("--identity-head", type=int, default=0, metavar="DIM", help="1e: song fingerprint head (e.g. 32)")
    ap.add_argument("--crop-labels", action="store_true",
                    help="1f: a hand-marked crop is multi only if 2+ songs are in it")
    ap.add_argument("--id-weight", type=float, default=ID_WEIGHT,
                    help="identity loss weight (0.3 made it ~3/4 of the total loss and hurt the other heads, 2026-12-01)")
    ap.add_argument("--id-detach", action="store_true",
                    help="identity head doesn't train the shared network (its own 2 layers instead)")
    ap.add_argument("--width", type=int, default=96, help="projection/TCN channels")
    ap.add_argument("--seed-offset", type=int, default=0, help="another run of the same recipe, to measure noise")
    ap.add_argument("--enc-extra", action="store_true", help="capacity: a non-pooling conv pair after each encoder stage")
    ap.add_argument("--proj2", type=int, default=0, metavar="N", help="capacity: two-step projection (256 -> N -> width)")
    ap.add_argument("--tcn-layers", type=int, default=5, help="context: 5 sees +/-16 s, 6 sees +/-32 s")
    ap.add_argument("--section-pieces", type=float, default=0.0, metavar="SHARE",
                    help="splice hand-marked song sections in as pieces, this share of picks (e.g. 0.3)")
    ap.add_argument("--id-branch", choices=("head", "tcn", "proj"), default="head",
                    help="fingerprint: on the shared TCN (head), its own TCN, or its own projection + TCN")
    ap.add_argument("--nm-branch", choices=("head", "tcn", "proj"), default="head",
                    help="no-music head: on the shared TCN (head), its own TCN, or its own projection + TCN")
    ap.add_argument("--nm-detach", action="store_true", help="no-music head behind a one-way valve")
    # Owner's ideas 2026-12-07: a lighter no-music lesson (does it still pull the cuts down?), and a
    # whole network of the same design that learns ONLY no-music (its cut outputs are untrained: ignore them).
    ap.add_argument("--nm-weight", type=float, default=0.5, help="loss weight of the no-music head")
    ap.add_argument("--nm-only", action="store_true", help="train only the no-music output (a separate no-music model)")
    # Owner 2026-12-08: a fair divider network = the live network with only the divider rule; its marks
    # are read with a separate no-music model's curve, so no no-music lesson pulls on its layers.
    ap.add_argument("--nm-from", default=None,
                    help="run dir whose held-out no-music curve (oof.npz 'nm', same labels) replaces this "
                         "network's own: the divider rule reads with it; experiments only (needs --no-final)")
    ap.add_argument("--nm-edge-pad", type=float, default=None,
                    help="seconds left out of the no-music target at each marked edge, per frame from the exact "
                         "mark times (default: 0.5 s for whole marked videos, ~1 s whole seconds for pieces of them)")
    ap.add_argument("--fresh-recipe", action="store_true",
                    help="use the flag defaults even when no recipe flag is given (normally: the live model's recipe)")
    args = ap.parse_args()
    POS_WEIGHT = args.pos_weight
    if args.db:
        DB = Path(args.db)
    OPT.pieces, OPT.clean, OPT.real_gaps, OPT.policy = args.pieces, args.clean_sources, args.real_gaps, args.gap_policy
    OPT.nm_head, OPT.id_dim, OPT.crop_labels = args.nomusic_head, args.identity_head, args.crop_labels
    OPT.width, OPT.seed_offset = args.width, args.seed_offset
    OPT.enc_extra, OPT.proj2 = args.enc_extra, args.proj2
    ID_WEIGHT = args.id_weight
    OPT.id_weight = ID_WEIGHT
    OPT.id_detach = args.id_detach
    OPT.tcn_layers, OPT.sec_share, OPT.id_branch = args.tcn_layers, args.section_pieces, args.id_branch
    OPT.nm_branch, OPT.nm_detach = args.nm_branch, args.nm_detach
    OPT.nm_weight, OPT.nm_only = args.nm_weight, args.nm_only
    OPT.nm_from = args.nm_from
    OPT.nm_pad = args.nm_edge_pad
    # No network-recipe flag given (the /train Retrain button, a plain rerun): train the live model's
    # recipe, not the bare defaults, or a retrain would silently undo how the live network was made
    # (2026-12-04: the live network uses clean pieces, real gaps, 6 time layers, section pieces).
    # Read from meta.json's train_options, else the live metrics.json's options. --fresh-recipe opts out.
    recipe_flags = ("--pieces", "--clean-sources", "--real-gaps", "--gap-policy", "--nomusic-head", "--identity-head",
                    "--crop-labels", "--width", "--enc-extra", "--proj2", "--tcn-layers", "--section-pieces",
                    "--id-branch", "--id-weight", "--id-detach", "--nm-branch", "--nm-detach", "--nm-weight", "--nm-only", "--nm-from", "--nm-edge-pad")
    if not args.fresh_recipe and not any(a.split("=")[0] in recipe_flags for a in sys.argv[1:]):
        live_opts = None
        for f, key in ((MODEL_DIR / "meta.json", "train_options"), (MODEL_DIR / "metrics.json", "options")):
            if f.exists():
                live_opts = json.loads(f.read_text(encoding="utf-8")).get(key)
                if live_opts:
                    break
        if live_opts:
            for k, v in live_opts.items():
                if k != "seed_offset" and hasattr(OPT, k):
                    setattr(OPT, k, v)
            ID_WEIGHT = OPT.id_weight
            print("network recipe like the live one (no recipe flags given; --fresh-recipe for the defaults)", flush=True)
    if OPT.nm_only and not OPT.nm_head:
        raise SystemExit("--nm-only needs --nomusic-head")
    if OPT.nm_from and not args.no_final:
        raise SystemExit("--nm-from is for experiments (--no-final): the app has no separate no-music model yet")
    if OPT.policy == "divider" and not OPT.nm_head and not OPT.nm_from:
        raise SystemExit("--gap-policy divider needs --nomusic-head: dividers are read as song changes "
                         "only where there's music on both sides")
    print(f"options: {vars(OPT)}", flush=True)
    live_dir = MODEL_DIR
    if args.verdict is None and not args.caption and not args.length:
        st = (json.loads((live_dir / "meta.json").read_text(encoding="utf-8")).get("stack", {})
              if (live_dir / "meta.json").exists() else {})
        args.verdict, args.caption, args.length = (st.get("kind", "lr"), bool(st.get("caption_model")),
                                                   bool(st.get("length_features")))
        print(f"verdict like the live one: {args.verdict}, caption={args.caption}, length={args.length}", flush=True)
    args.verdict = args.verdict or "lr"
    if args.out:
        MODEL_DIR = Path(args.out)

    t0 = time.time()
    clips = load_clips()
    pos, neg, pool = split_labelled(clips)
    real = pos + neg
    y = np.array([1 if c["label"] == "multi" else 0 for c in real])
    nm_ext = None
    if OPT.nm_from:  # the separate no-music model's held-out curve, video by video (same folds: same labels)
        ext = np.load(Path(OPT.nm_from) / "oof.npz", allow_pickle=True)
        if [int(i) for i in ext["ids"]] != [c["id"] for c in real]:
            raise SystemExit(f"{OPT.nm_from} was trained on other labels: its no-music curves don't line up")
        nm_ext = list(ext["nm"])
    print(f"device={DEVICE} clips={len(clips)} positives={len(pos)} "
          f"(tagged {sum(c['origin'] == 'tag' for c in pos)}, fingerprint-relabelled "
          f"{sum(c['origin'] == 'fingerprint' for c in pos)}) negatives={len(neg)} pool={len(pool)}", flush=True)
    print(f"device memory ok; {sum(c['mel'].nbytes for c in clips) / 1e6:.0f} MB of features", flush=True)
    if needs_nomusic():
        prepare_nomusic(clips)
    bank_all = gap_bank(clips) if OPT.real_gaps else []
    sec_all = section_pieces(clips) if OPT.sec_share else []

    oof_clip = np.zeros(len(real))
    oof_nor = np.zeros(len(real))
    oof_peaks: list[list[float]] = [[] for _ in real]
    oof_probs: list[np.ndarray] = [np.zeros(0) for _ in real]
    # Every 60 s chunk's clip logit, not just the max: for verdict inputs that use them all
    # (DETECTOR_ROADMAP 1f). Older oof.npz files don't have them.
    oof_chunks: list[np.ndarray] = [np.zeros(0, dtype=np.float32) for _ in real]
    oof_nm: list = [None for _ in real]
    oof_emb: list = [None for _ in real]
    oof_raw: list = [None for _ in real]  # divider: the boundary head's own curve, before song_change_probs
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
        tr_bank = [g for g in bank_all if g["id"] not in held]
        tr_sec = [g for g in sec_all if g["src"] not in held]
        net = train_model(tr_pool, tr_pos, tr_neg, args.steps, seed=fold, tag=f"fold{fold}", bank=tr_bank,
                          sections=tr_sec)
        for i in va:
            res = predict_clip(net, real[i]["mel"])
            if nm_ext is not None:
                res["nm"] = nm_ext[i].astype(np.float32)
            oof_nm[i], oof_emb[i] = res.get("nm"), res.get("emb")
            if OPT.policy == "divider":
                oof_raw[i] = res["probs"]
                res["probs"] = song_change_probs(res["probs"], res["nm"])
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
                 chunks=np.array(oof_chunks + [None], dtype=object)[:-1],
                 nm=np.array(oof_nm + [None], dtype=object)[:-1], emb=np.array(oof_emb + [None], dtype=object)[:-1],
                 raw=np.array(oof_raw + [None], dtype=object)[:-1], options=json.dumps(vars(OPT)))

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
    caption_version, extra_cols = None, []
    if args.caption:
        caption_version, col = caption_oof_column(real, args.db)
        extra_cols.append(col)
    if args.length:
        extra_cols.append(np.array([signals.length_features(oof_probs[i], STEP_S, real[i]["mel"].shape[0] * FRAME_S)
                                    for i in range(len(real))]))
    make_verdict = lr if args.verdict == "lr" else verdict_mlp
    if extra_cols or args.verdict != "lr":
        stack_x = np.hstack([stack_x] + extra_cols)
        stack_oof = cross_val_predict(make_verdict(), stack_x, y, cv=cv, method="predict_proba")[:, 1]
        table[f"chosen: {args.verdict}" + (" + caption" if args.caption else "") + (" + length" if args.length else "")] =             score_row(y, stack_oof)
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
    marked = detector_report.marked_videos(DB)
    boundary = detector_report.boundary_report([c["id"] for c in real], oof_probs, STEP_S, PEAK_THR, marked=marked)
    detector_report.print_report(boundary)
    boundary_1s = detector_report.boundary_report([c["id"] for c in real], oof_probs, STEP_S, PEAK_THR, 1.0, marked=marked)
    print(f"    peak spacing 1 s: found {boundary_1s['changes_found']}/{boundary_1s['changes']}, "
          f"precision {boundary_1s['precision']}, by spacing "
          f"{ {k: v['share'] for k, v in boundary_1s['changes_found_by_spacing'].items()} }", flush=True)
    heads = {}
    if OPT.nm_head or OPT.nm_from:
        g_labels, g_clips, g_with, _m, g_hits, g_weak = gap_train.load_data(DB, BASE / "features", quiet=True)
        g_held = gap_train.held_out(g_labels, g_clips, g_with, g_hits, g_weak)
        heads["no_music"] = detector_report.nomusic_report([c["id"] for c in real], oof_nm, STEP_S, marked, g_held)
        print(f"  no-music head vs the gap model, held out, same seconds: {heads['no_music']}", flush=True)
    if OPT.id_dim:
        heads["identity"] = detector_report.identity_report([c["id"] for c in real], oof_emb, STEP_S, marked)
        print(f"  song-identity head, neighbouring sections (AUC: different vs same song): {heads['identity']}", flush=True)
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
    fitted = make_verdict().fit(stack_x, y)
    metrics = {
        "trained_at": time.strftime("%Y-%m-%d %H:%M"),
        "counts": {"positives": len(pos), "tagged": int(tag_pos.sum()), "negatives": len(neg), "pool": len(pool)},
        "table": table, "tagged_only": tagged_only, "weak_cuts": weak, "synthetic_cuts": summary,
        "operating_point": point, "smart_shazam": smart, "seconds": round(time.time() - t0),
        "suspect_negatives_moved": [c["id"] for c in pos if c["origin"] == "fingerprint"],
        "stack_kind": args.stack, "no_music_groups": by_group, "boundary_report": boundary,
        "boundary_report_1s": boundary_1s, "heads": heads, "options": vars(OPT),
    }
    (MODEL_DIR / "metrics.json").write_text(json.dumps(metrics, indent=1), encoding="utf-8")
    # Every real video's held-out verdict score and its true label, nothing else. The system
    # guide (docs/guide) draws its precision/recall threshold demo from these.
    (MODEL_DIR / "oof_scores.json").write_text(json.dumps({
        "trained_at": metrics["trained_at"], "stack_kind": args.stack, "threshold": round(threshold, 4),
        "y": [int(v) for v in y], "chosen": [round(float(v), 4) for v in stack_oof],
        "plain": [round(float(v), 4) for v in plain_oof],
        "gap": [round(float(v), 4) for v in gap_oof]}), encoding="utf-8")
    if args.no_final:
        print("--no-final: metrics written, no model exported.", flush=True)
        return
    stack_meta = {**export_verdict(fitted),
                  "caption_model": caption_version, "length_features": bool(args.length),
                  "caption_fallback": float(np.mean(extra_cols[0])) if args.caption else None,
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
        if MODEL_DIR.resolve() == live_dir.resolve():
            install_caption(caption_version)
        (MODEL_DIR / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        print(f"kept the live network; wrote meta.json with the new verdict ({meta['version']})", flush=True)
        return

    print("\nTraining the final model on everything…", flush=True)
    final = train_model(pool, pos, neg, args.final_steps, seed=99, tag="final", bank=bank_all,
                        sections=sec_all).cpu()
    dummy = torch.zeros(1, 1, N_MELS, 1600)

    class Wrap(nn.Module):
        def __init__(self, m):
            super().__init__()
            self.m = m

        def forward(self, x):
            out = self.m(x)
            extra = []
            if len(out) > 2 and out[2] is not None:
                extra.append(torch.sigmoid(out[2]))
            if len(out) > 3 and out[3] is not None:
                extra.append(out[3])
            return (torch.sigmoid(out[0]), out[1], *extra)
    wrapped = Wrap(final).eval()
    # Extra heads are extra named outputs. NOTE: app/multisong/detector/model.py unpacks exactly
    # two outputs today; it must ask for them by name before a model with extra heads goes live.
    names = ["boundary", "clip_logit"] + (["nomusic"] if OPT.nm_head else []) + (["embedding"] if OPT.id_dim else [])
    axes = {"mel": {3: "t"}, "boundary": {1: "steps"}}
    if OPT.nm_head:
        axes["nomusic"] = {1: "steps"}
    if OPT.id_dim:
        axes["embedding"] = {2: "steps"}
    torch.onnx.export(wrapped, dummy, str(MODEL_DIR / "detector.onnx.tmp"), dynamo=False,
                      input_names=["mel"], output_names=names, dynamic_axes=axes, opset_version=17)
    # The app runs the ONNX copy, so prove it computes the same thing before it goes live.
    import onnxruntime as ort
    probe = normalize(pos[0]["mel"][:1600]).T[None, None].astype(np.float32)
    # eval() again: export() restores the mode it found, recursively, so a wrapper that was
    # left in train mode would flip the whole model into dropout here.
    with torch.no_grad():
        want = wrapped.eval()(torch.from_numpy(probe))
    got = ort.InferenceSession(str(MODEL_DIR / "detector.onnx.tmp"),
                               providers=["CPUExecutionProvider"]).run(None, {"mel": probe})
    drift = max(float(np.abs(w.numpy() - g).max()) for w, g in zip(want, got))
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
        "train_options": {k: v for k, v in vars(OPT).items() if k != "seed_offset"},  # the next plain retrain repeats it
    }
    if MODEL_DIR.resolve() == live_dir.resolve():
        install_caption(caption_version)
    (MODEL_DIR / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"exported detector.onnx + meta.json ({time.time() - t0:.0f}s total)", flush=True)


if __name__ == "__main__":
    main()
