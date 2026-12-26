"""The caption sentence model: reads a video's title + caption and says how multi-song it sounds.

A frozen multilingual sentence encoder (intfloat/multilingual-e5-small, exported to int8 ONNX by
scripts/caption_export.py) turns the text into 384 numbers; a logistic regression over those plus
the 8 hand-made caption rules (signals.caption_features) gives a logit. The verdict can use that
logit as one input (DETECTOR_ROADMAP §11).

Training (scripts/caption_train.py) embeds text through `embed()` here, never through
sentence-transformers, so training and serving share one code path (B26/B27). Without the files
`available()` is False and callers carry on without the caption score.
"""
from __future__ import annotations

import json
import threading

import numpy as np

from app import config
from app.multisong.detector import signals

CAPTION_DIR = config.DATA_DIR / "detector" / "caption"
ENCODER = CAPTION_DIR / "encoder.onnx"
TOKENIZER = CAPTION_DIR / "tokenizer.json"
WEIGHTS = CAPTION_DIR / "caption_lr.json"
SHIPPED_WEIGHTS = config.SHIPPED_MODELS_DIR / "caption_lr.json"   # used when you haven't trained your own (D54)


def _weights():
    return WEIGHTS if WEIGHTS.exists() else SHIPPED_WEIGHTS
PREFIX = "query: "   # what e5 expects in front of a text it should embed
MAX_TOKENS = 256     # the length used when the model was chosen (phase 0, caption_lab)
DIM = 384

_lock = threading.Lock()
_loaded: dict = {"key": None, "session": None, "tok": None, "lr": None}


def encoder_available() -> bool:
    return ENCODER.exists() and TOKENIZER.exists()


def available() -> bool:
    return encoder_available() and _weights().exists()


def source() -> str | None:
    """"own" / "shipped" for the trained part; None when it or the downloaded encoder is missing."""
    if not available():
        return None
    return "own" if WEIGHTS.exists() else "shipped"


def _load(threads: int = 2):
    with _lock:
        w = _weights()
        key = (ENCODER.stat().st_mtime, str(w), w.stat().st_mtime if w.exists() else None)
        if _loaded["key"] != key:
            import onnxruntime as ort
            from tokenizers import Tokenizer
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = threads  # runs next to the web app; leave it room
            _loaded["session"] = ort.InferenceSession(str(ENCODER), opts, providers=["CPUExecutionProvider"])
            tok = Tokenizer.from_file(str(TOKENIZER))
            tok.enable_truncation(max_length=MAX_TOKENS)
            tok.no_padding()
            _loaded["tok"] = tok
            _loaded["lr"] = json.loads(w.read_text(encoding="utf-8")) if w.exists() else None
            _loaded["key"] = key
        return _loaded["session"], _loaded["tok"], _loaded["lr"]


def embed(texts: list[str], batch: int = 1, threads: int = 2) -> np.ndarray:
    """Texts -> (n, 384) unit vectors: e5's mean of token vectors over the real tokens, normalised.
    One text per run by default: the int8 model picks its number scale per run, so a text batched
    with others comes out slightly different from the same text alone (how the app serves it).
    Batches (sorted by length, little padding) are only for quick experiments."""
    session, tok, _ = _load(threads)
    enc = tok.encode_batch([PREFIX + t for t in texts])
    out = np.zeros((len(texts), DIM), dtype=np.float32)
    order = np.argsort([len(e.ids) for e in enc])
    pad = tok.token_to_id("<pad>") or 1
    for k in range(0, len(order), batch):
        idx = order[k:k + batch]
        width = max(len(enc[i].ids) for i in idx)
        ids = np.full((len(idx), width), pad, dtype=np.int64)
        mask = np.zeros((len(idx), width), dtype=np.int64)
        for r, i in enumerate(idx):
            n = len(enc[i].ids)
            ids[r, :n], mask[r, :n] = enc[i].ids, 1
        hidden = session.run(None, {"input_ids": ids, "attention_mask": mask})[0]
        m = mask[..., None].astype(np.float32)
        v = (hidden * m).sum(1) / np.maximum(m.sum(1), 1e-9)
        out[idx] = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
    return out


def features_for(texts: list[str], emb: np.ndarray, lr: dict) -> np.ndarray:
    """The caption LR's inputs: the embedding, then the 8 caption rules scaled as in training."""
    rules = np.array([signals.caption_features(t) for t in texts], dtype=np.float64)
    rules = (rules - np.array(lr["rules_mean"])) / np.array(lr["rules_scale"])
    return np.hstack([emb.astype(np.float64), rules])


def logit(text: str) -> float | None:
    """The caption model's logit for one video text (title + caption, signals.video_text), or None
    when the model isn't installed."""
    if not available():
        return None
    _, _, lr = _load()
    x = features_for([text], embed([text]), lr)[0]
    return float(x @ np.array(lr["coef"]) + lr["intercept"])


def chance(text: str) -> float | None:
    """The same as a 0 to 1 chance of several songs."""
    x = logit(text)
    return None if x is None else float(1 / (1 + np.exp(-np.clip(x, -30, 30))))


def version() -> str | None:
    """Which trained text model is in use, without loading the encoder."""
    return str(json.loads(_weights().read_text(encoding="utf-8")).get("version")) if available() else None


def unload() -> None:
    """Give the encoder's memory back; the next text loads it again."""
    with _lock:
        _loaded.update(key=None, session=None, tok=None, lr=None)


def _embed_files(src: str, dst: str) -> None:
    """`python -m app.multisong.detector.caption IN.json OUT.npy`: embed a JSON list of texts with
    THIS interpreter's onnxruntime. The trainer calls it with the app's .venv, because int8 results
    differ between onnxruntime versions (1.27 vs 1.31: up to 0.26 in the logit, 2026-12-02)."""
    from pathlib import Path
    texts = json.loads(Path(src).read_text(encoding="utf-8"))
    np.save(dst, embed(texts, threads=4))


if __name__ == "__main__":
    import sys
    _embed_files(sys.argv[1], sys.argv[2])


def info() -> dict | None:
    """What's installed: version and training counts, for the /train page and the guide."""
    if not available():
        return None
    lr = _load()[2]
    return {k: lr.get(k) for k in ("version", "trained_at", "counts", "C", "oof_ap")}
