"""Is this YouTube Music song really the one playing in the item? Compares the two sounds directly:
no Shazam, no names, any language.

Loud points are picked in both sounds and paired up. If it's the same recording, many pairs line up
at one and the same shift. Measured (docs/guide/plan-tests.html): wrong songs reached at most 14
points, right ones usually hundreds. Not lining up is NOT proof of a wrong song: sped up, live,
another performer or loud talking don't line up either.

The same numbers show WHICH PARTS of the item the song covers. Edits often jump inside a song, so
the uncovered part is looked up in the same song again before it counts as something else."""
from __future__ import annotations

import os
import subprocess
import uuid
from collections import Counter

import numpy as np

from app import config
from app.resolve import reasons

RATE, HOP, N = 8000, 256, 1024
STEP_S = 2            # the item is judged in blocks of 2 s
MAX_JUMPS = 6
TRIES = 4             # downloading one song
SONG_MAX_S = 900      # a longer "song" is a mix or an album; its first 15 minutes are enough


def _decode(path: str, max_s: float) -> np.ndarray:
    out = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-t", str(max_s), "-ac", "1",
                          "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.decode("utf-8", "replace")[:200])
    return np.frombuffer(out.stdout, "<i2").astype(np.float32) / 32768


def _local_max(a: np.ndarray, sizes: tuple[int, int]) -> np.ndarray:
    for ax, n in enumerate(sizes):  # one direction, then the other (no scipy needed)
        pad = [(0, 0), (0, 0)]
        pad[ax] = (n // 2, n // 2)
        a = np.lib.stride_tricks.sliding_window_view(np.pad(a, pad, constant_values=-99), n, axis=ax).max(-1)
    return a


def fingerprint(path: str, max_s: float = SONG_MAX_S) -> tuple[dict, float]:
    """(pairs of loud points -> when they happen, length in seconds)."""
    x = _decode(path, max_s)
    if len(x) < N * 4:
        return {}, len(x) / RATE
    frames = np.lib.stride_tricks.sliding_window_view(x, N)[::HOP]
    win = np.hanning(N).astype(np.float32)
    spec = np.concatenate([np.log(np.abs(np.fft.rfft(frames[i:i + 2000] * win, axis=1)) + 1e-4).astype(np.float32)
                           for i in range(0, len(frames), 2000)])  # in pieces: a long item stays small in memory
    spec -= spec.mean(1, keepdims=True)
    t, f = np.nonzero((spec == _local_max(spec, (15, 25))) & (spec > 1.0))
    t, f = t.tolist(), f.tolist()
    out: dict[tuple, list[int]] = {}
    for i in range(len(t)):
        for j in range(i + 1, min(i + 9, len(t))):
            d = t[j] - t[i]
            if 1 <= d <= 60:
                out.setdefault((f[i], f[j], d), []).append(t[i])
    return out, len(x) / RATE


def compare(item: dict, song: dict, item_s: float, need: int = 30, need_jump: int = 15) -> dict:
    """points (how many pairs line up) and, from `need` on, the parts of the item the song covers:
    [{at, song_at}] (`need_jump` is enough to find the proven song again after a jump), `gap_s` (the longest part it doesn't) and `gap_at` (the middle of that)."""
    shifts: dict[int, list[int]] = {}
    for key, at in item.items():
        for y in song.get(key, ()):
            for x in at:
                shifts.setdefault((y - x) // 2, []).append(x)
    if not shifts:
        return {"points": 0}
    block = lambda x: int(x * HOP / RATE // STEP_S)  # noqa: E731
    blocks = max(1, int(item_s // STEP_S))
    best = max(shifts, key=lambda o: len(shifts[o]))
    points = len(shifts[best])
    if points < need:
        return {"points": points}
    on: set[int] = set()
    parts = []
    for turn in range(MAX_JUMPS):
        seen = Counter(block(x) for z in (-1, 0, 1) for x in shifts.get(best + z, ()))
        new = {i for i in range(blocks) if seen.get(i, 0) >= 2} - on
        if not new:
            break
        on |= new
        first = min(new) * STEP_S
        parts.append({"at": first, "song_at": round(first + best * 2 * HOP / RATE, 1)})
        left = {o: n for o, xs in shifts.items() if (n := sum(block(x) not in on for x in xs)) >= need_jump}
        if not left:
            break
        best = max(left, key=left.get)
    run = gap = end = 0
    for i in range(blocks):
        run = 0 if i in on else run + 1
        if run > gap:
            gap, end = run, i + 1
    return {"points": points, "parts": parts, "covered": round(len(on) / blocks, 2),
            "gap_s": gap * STEP_S, "gap_at": round((end - gap / 2) * STEP_S) if gap else None}


class _Quiet:
    """Failures are returned, not printed."""
    def debug(self, msg): pass
    info = warning = error = debug


def download_song(video_id: str) -> tuple[str | None, str | None]:
    """A YouTube Music song's sound, smallest version: (path, None) or (None, reasons.* code).
    The caller deletes it. YouTube refuses about one download in four at random (403) and gives the
    same song a moment later, so that is tried again with a fresh address."""
    from yt_dlp import YoutubeDL
    base = str(config.CACHE_DIR / f"ytm_{uuid.uuid4().hex}")
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "socket_timeout": 20, "logger": _Quiet(),
            "format": "wa[ext=m4a]/ba[ext=m4a]/ba", "outtmpl": base + ".%(ext)s", **config.YTDLP_YOUTUBE_OPTS}
    why = reasons.OTHER
    for _ in range(TRIES):
        try:
            with YoutubeDL(opts) as ydl:
                path = ydl.prepare_filename(
                    ydl.extract_info(f"https://music.youtube.com/watch?v={video_id}", download=True))
            if os.path.exists(path):
                return path, None
        except Exception as e:
            why = reasons.BUSY if "HTTP Error 403" in str(e) else reasons.of(e)
            if why != reasons.BUSY:
                break
    return None, why
