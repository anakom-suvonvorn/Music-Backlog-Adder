"""Finding the parts of a video with no music, so smart Shazam doesn't probe them.

Two layers. Real silence needs no training, but it's rare (0.2% of seconds in real videos).
Most gaps are talking or sound effects, and those come from a small model trained on the song
sections the user marks on /train/multisong: whatever no song covers is no music
(scripts/gap_train.py, D29). Without that model only silence counts.

Hand-picked features and logistic regression rather than a network, because the labels are
few and these are the classic music/speech cues: it runs on plain numpy, and training and the
app share `second_features`, so they can't drift apart (B26, B27).
"""
from __future__ import annotations

import json
import threading

import numpy as np

from app import config
from app.multisong.detector.features import FRAME_S

MODEL_DIR = config.DATA_DIR / "detector" / "gap_model"
_MODEL = MODEL_DIR / "gap_model.json"
METRICS = MODEL_DIR / "metrics.json"
SHIPPED = config.SHIPPED_MODELS_DIR / "gap_model.json"   # used when you haven't trained your own (D54)


def _model_file():
    return _MODEL if _MODEL.exists() else SHIPPED

SILENCE_DB = -50.0  # a second this quiet has nothing Shazam could match
MIN_GAP_S = 5       # shorter than this, a 10 s window would still reach music on one side
CONTEXT_S = 3       # speech cues need a few seconds to show
GAP_MIN_VIDEOS = 5  # scripts/gap_train.py refuses with fewer videos with no-music parts than this...
GAP_MIN_SECONDS = 60  # ...or fewer seconds of them, since it couldn't check itself

FEATURE_NAMES = ["level", "level_rel", "level_std", "low_energy", "mod_4hz", "flux",
                 "bass", "treble", "flatness", "persistence"]

_lock = threading.Lock()
_loaded: dict = {"mtime": None, "model": None}


def second_features(mel: np.ndarray) -> np.ndarray:
    """[seconds, features] from a log-mel spectrogram, each row reading a few seconds around it."""
    step = max(1, int(round(1.0 / FRAME_S)))
    n = mel.shape[0] // step
    if n == 0:
        return np.zeros((0, len(FEATURE_NAMES)), dtype=np.float32)
    level = mel.mean(axis=1)
    median = float(np.median(level))
    power = 10.0 ** (np.clip(level, -100.0, 60.0) / 10.0)
    flux = np.r_[0.0, np.abs(np.diff(mel, axis=0)).mean(axis=1)]
    # Timbre with loudness and broad tilt removed, so persistence follows held notes.
    shape = mel - mel.mean(axis=1, keepdims=True)
    shape = shape - shape.mean(axis=0, keepdims=True)
    norm = np.linalg.norm(shape, axis=1) + 1e-6
    lag = max(1, int(round(0.25 / FRAME_S)))
    persist = np.r_[np.zeros(lag), (shape[lag:] * shape[:-lag]).sum(axis=1) / (norm[lag:] * norm[:-lag])]
    linear = 10.0 ** (np.clip(mel, -100.0, 60.0) / 10.0)
    flat = np.exp(np.log(linear + 1e-10).mean(axis=1)) / (linear.mean(axis=1) + 1e-10)
    bass = linear[:, :6].sum(axis=1) / (linear.sum(axis=1) + 1e-10)
    treble = linear[:, 44:].sum(axis=1) / (linear.sum(axis=1) + 1e-10)
    half = CONTEXT_S * step // 2
    freqs = np.fft.rfftfreq(2 * half, FRAME_S)
    band = (freqs >= 3.0) & (freqs <= 6.0)  # syllable rate, the classic speech giveaway
    out = np.zeros((n, len(FEATURE_NAMES)), dtype=np.float32)
    for i in range(n):
        mid = i * step + step // 2
        lo, hi = max(0, mid - half), min(level.size, mid + half)
        lev, pow_ = level[lo:hi], power[lo:hi]
        env = pow_ / (pow_.mean() + 1e-10)
        mod = 0.0
        if hi - lo == 2 * half:
            spec = np.abs(np.fft.rfft(env - env.mean())) ** 2
            mod = float(spec[band].sum() / (spec[1:].sum() + 1e-10))
        out[i] = [float(lev.mean()) / 50.0, (float(lev.mean()) - median) / 30.0, float(lev.std()) / 20.0,
                  float((env < 0.5).mean()), mod, float(flux[lo:hi].mean()) / 10.0,
                  float(bass[lo:hi].mean()), float(treble[lo:hi].mean()),
                  float(flat[lo:hi].mean()), float(persist[lo:hi].mean())]
    return out


def ranges_from(mask: np.ndarray, min_s: int = MIN_GAP_S) -> list[tuple[float, float]]:
    """Runs of True seconds at least min_s long, as (start, end) seconds."""
    out: list[tuple[float, float]] = []
    start = None
    for i, v in enumerate(list(mask) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= min_s:
                out.append((float(start), float(i)))
            start = None
    return out


def silence_mask(mel: np.ndarray) -> np.ndarray:
    step = max(1, int(round(1.0 / FRAME_S)))
    n = mel.shape[0] // step
    if n == 0:
        return np.zeros(0, dtype=bool)
    return mel[: n * step].mean(axis=1).reshape(n, step).mean(axis=1) < SILENCE_DB


def _load() -> dict | None:
    path = _model_file()
    if not path.exists():
        return None
    with _lock:
        mtime = (str(path), path.stat().st_mtime)
        if _loaded["mtime"] != mtime:
            _loaded["model"] = json.loads(path.read_text(encoding="utf-8"))
            _loaded["mtime"] = mtime
        return _loaded["model"]


def model_info() -> dict | None:
    return _load()


def smoothed_probs(x: np.ndarray, m: dict) -> np.ndarray:
    """Chance each second has no music, smoothed over 5 s. Training scores its held-out videos
    with this too, so the numbers it reports are for what the app really does."""
    if not x.shape[0]:
        return np.zeros(0, dtype=np.float32)
    z = (x - np.array(m["mean"])) / np.array(m["scale"])
    p = 1.0 / (1.0 + np.exp(-(z @ np.array(m["coef"]) + m["intercept"])))
    return np.convolve(np.pad(p, 2, mode="edge"), np.ones(5) / 5.0, mode="valid")


def no_music_probs(mel: np.ndarray) -> np.ndarray | None:
    """None without a trained model."""
    m = _load()
    return smoothed_probs(second_features(mel), m) if m else None


def no_music_track(mel: np.ndarray, probs: np.ndarray | None) -> np.ndarray:
    """Chance each second has no music, silence counted as certain. With no model (probs None)
    it's silence alone. What the verdict's gap features read, in training and in the app."""
    quiet = silence_mask(mel).astype(np.float32)
    if probs is None:
        return quiet
    n = min(quiet.size, probs.size)
    return np.maximum(quiet[:n], probs[:n].astype(np.float32))


def find_gaps(mel: np.ndarray) -> dict:
    """{ranges: [(start, end)], silence: [...], model: version or None, probs: the model's chance
    of no music per second, or None}. Uses silence alone until
    a model has been trained. Only ever covers the analysed part of a long video."""
    quiet = silence_mask(mel)
    mask = quiet.copy()
    probs = no_music_probs(mel)
    m = _load()
    if probs is not None and probs.size:
        mask = mask | (probs[: mask.size] >= m["threshold"])
    return {"ranges": ranges_from(mask), "silence": ranges_from(quiet),
            "model": m["version"] if m else None, "probs": probs}
