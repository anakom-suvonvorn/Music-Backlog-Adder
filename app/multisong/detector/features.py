"""Audio features for the multi-song detector: log-mel spectrograms, numpy + ffmpeg only.

Training (torch, separate venv) and the running app (onnxruntime) both call this exact
code, so what the model sees in production can't drift from what it was trained on. The
sample rate is forced explicitly at decode time so no clip silently comes in at another
rate. Stored values are raw dB; per-clip normalization happens at model input
(`normalize`), because training splices clips together BEFORE normalizing.
"""
from __future__ import annotations

import subprocess

import numpy as np

SR = 16_000
N_FFT = 1024
HOP = 512          # 32 ms per spectrogram frame
N_MELS = 64
FMIN, FMAX = 30.0, 8000.0
FRAME_S = HOP / SR
MAX_SECONDS = 600  # very long videos: only the first 10 minutes get analysed


def decode(path: str, max_s: float = MAX_SECONDS) -> np.ndarray:
    """Any audio/video file -> mono float32 at SR. Raises RuntimeError if ffmpeg can't."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-t", str(max_s),
           "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:200])
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def _mel_filterbank() -> np.ndarray:
    def hz_to_mel(f):
        return 2595.0 * np.log10(1.0 + f / 700.0)

    def mel_to_hz(m):
        return 700.0 * (10.0 ** (m / 2595.0) - 1.0)

    edges = mel_to_hz(np.linspace(hz_to_mel(FMIN), hz_to_mel(FMAX), N_MELS + 2))
    bins = np.fft.rfftfreq(N_FFT, 1.0 / SR)
    fb = np.zeros((N_MELS, bins.size), dtype=np.float32)
    for i in range(N_MELS):
        lo, mid, hi = edges[i], edges[i + 1], edges[i + 2]
        rise = (bins - lo) / max(mid - lo, 1e-6)
        fall = (hi - bins) / max(hi - mid, 1e-6)
        fb[i] = np.clip(np.minimum(rise, fall), 0.0, None)
    return fb


_FB = _mel_filterbank()
_WINDOW = np.hanning(N_FFT).astype(np.float32)


def log_mel(y: np.ndarray) -> np.ndarray:
    """Mono waveform -> float32 array [frames, N_MELS] in dB. Runs in chunks so a
    10-minute clip doesn't need one giant STFT allocation."""
    if y.size < N_FFT:
        y = np.pad(y, (0, N_FFT - y.size))
    n_frames = 1 + (y.size - N_FFT) // HOP
    out = np.empty((n_frames, N_MELS), dtype=np.float32)
    chunk = 2048
    for start in range(0, n_frames, chunk):
        idx = np.arange(start, min(start + chunk, n_frames))[:, None] * HOP + np.arange(N_FFT)
        power = np.abs(np.fft.rfft(y[idx] * _WINDOW, axis=1)) ** 2
        out[start:start + idx.shape[0]] = 10.0 * np.log10(power @ _FB.T + 1e-10)
    return out


def normalize(mel: np.ndarray) -> np.ndarray:
    """Per-clip standardization, applied at model input (loudness shouldn't matter)."""
    return (mel - mel.mean()) / (mel.std() + 1e-6)


def from_file(path: str, max_s: float = MAX_SECONDS) -> np.ndarray:
    return log_mel(decode(path, max_s))
