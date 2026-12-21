"""Run the trained multi-song detector inside the app: onnxruntime + numpy, CPU only.

Training lives in scripts/detector_train.py (torch, separate venv) and exports to
data/detector/model/. Without those files `available()` is False and every caller falls
back to the pre-detector behaviour (exhaustive Shazam, no screening). A retrain swaps the
files; the next prediction notices the new file time and reloads.
"""
from __future__ import annotations

import json
import math
import threading
from pathlib import Path

import numpy as np

from app import config
from app.multisong.detector import features, gaps, signals

MODEL_DIR = config.DATA_DIR / "detector" / "model"
_ONNX = MODEL_DIR / "detector.onnx"
_META = MODEL_DIR / "meta.json"
SHIPPED_DIR = config.SHIPPED_MODELS_DIR / "detector"   # used when you haven't trained your own (D54)

_lock = threading.Lock()
_loaded: dict = {"mtime": None, "session": None, "meta": None}


def _files() -> tuple[Path, Path]:
    """Your own trained model if there is one, else the one that came with the app."""
    if _ONNX.exists() and _META.exists():
        return _ONNX, _META
    return SHIPPED_DIR / "detector.onnx", SHIPPED_DIR / "meta.json"


def available() -> bool:
    onnx, meta_ = _files()
    return onnx.exists() and meta_.exists()


def source() -> str | None:
    """"own" (trained here), "shipped" (came with the app) or None."""
    if _ONNX.exists() and _META.exists():
        return "own"
    return "shipped" if available() else None


def _load():
    with _lock:
        onnx, meta_path = _files()
        mtime = (str(onnx), onnx.stat().st_mtime)
        if _loaded["mtime"] != mtime:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2  # this runs next to the web app; leave it room
            _loaded["session"] = ort.InferenceSession(str(onnx), opts,
                                                      providers=["CPUExecutionProvider"])
            _loaded["meta"] = json.loads(meta_path.read_text(encoding="utf-8"))
            _loaded["mtime"] = mtime
        return _loaded["session"], _loaded["meta"]


def meta() -> dict | None:
    if not available():
        return None
    return _load()[1]


def predict_mel(mel: np.ndarray, text: str = "") -> dict:
    """{p_multi, p_clip, p_boundary, cuts: [seconds], version, multi: bool, probs}."""
    session, m = _load()
    step_frames, chunk, hop = m["step_frames"], m["chunk_frames"], m["chunk_hop"]
    total = mel.shape[0]
    probs = np.zeros(total // step_frames + 1, dtype=np.float32)
    counts = np.zeros_like(probs)
    clip_logit = -math.inf
    x = features.normalize(mel)
    starts = list(range(0, max(1, total - chunk + 1), hop))
    if starts[-1] + chunk < total:
        starts.append(total - chunk)
    for st in starts:
        piece = x[st:st + chunk]
        piece = piece[: piece.shape[0] - piece.shape[0] % step_frames or None]
        if piece.shape[0] < step_frames * 4:
            continue
        boundary, logit = session.run(None, {"mel": piece.T[None, None].astype(np.float32)})
        p = boundary[0]
        a = st // step_frames
        probs[a:a + p.size] += p[: probs.size - a]
        counts[a:a + p.size] += 1
        clip_logit = max(clip_logit, float(logit[0]))
    probs = probs / np.maximum(counts, 1)
    step_s = m["step_s"]
    p_clip = 1.0 / (1.0 + math.exp(-clip_logit)) if clip_logit > -math.inf else 0.0
    p_boundary = signals.noisy_or(probs, step_s)
    cuts = signals.peaks(probs, m["peak_threshold"], step_s)
    # Count peaks at the threshold the meta-model was trained with, NOT the display one above,
    # or this input means something different here than it did in training.
    stack_peaks = signals.peaks(probs, m["stack_peak_threshold"], step_s)
    st = m["stack"]
    gap = None
    if st.get("gap_features"):
        # Training used held-out scores from the gap model; here the live one scores it.
        gap = signals.gap_features(probs, step_s, gaps.no_music_track(mel, gaps.no_music_probs(mel)),
                                   mel, m["stack_peak_threshold"])
    row = signals.stack_features(p_clip, p_boundary, len(stack_peaks),
                                 signals.novelty_features(mel), signals.caption_features(text), gap)
    caption_logit = None
    if st.get("caption_model"):
        from app.multisong.detector import caption
        caption_logit = caption.logit(text)
        # Without the caption model installed, its average training value: the verdict then leans on the rest.
        row.append(caption_logit if caption_logit is not None else st["caption_fallback"])
    if st.get("length_features"):
        row += signals.length_features(probs, step_s, mel.shape[0] * features.FRAME_S)
    p_multi = verdict(st, np.array(row))
    return {"p_multi": p_multi, "p_clip": p_clip, "p_boundary": p_boundary,
            "cuts": [round(c, 2) for c in cuts], "version": m["version"],
            # More eager than `cuts`: for choosing Shazam windows, where a miss costs more.
            "probe_cuts": [round(c, 2) for c in signals.peaks(probs, m.get("probe_threshold", 0.2), step_s)],
            "probe_max_gap": m.get("probe_max_gap", 20.0),
            "multi": p_multi >= m["threshold"], "probs": probs, "step_s": step_s, "caption_logit": caption_logit}


def verdict(st: dict, row: np.ndarray) -> float:
    """The verdict from meta.json's "stack" (scripts/detector_train.export_verdict): a logistic
    regression, or a small MLP (relu hidden layers, logistic output), both on scaled inputs."""
    z = (row - np.array(st["mean"])) / np.array(st["scale"])
    if st.get("kind", "lr") == "mlp":
        for k, (w, b) in enumerate(zip(st["weights"], st["biases"])):
            z = z @ np.array(w) + np.array(b)
            if k < len(st["weights"]) - 1:
                z = np.maximum(z, 0.0)
        out = float(z[0])
    else:
        out = float(z @ np.array(st["coef"])) + st["intercept"]
    return 1.0 / (1.0 + math.exp(-max(min(out, 50.0), -50.0)))


def predict_file(path: str, text: str = "") -> dict:
    return predict_mel(features.from_file(path), text)
