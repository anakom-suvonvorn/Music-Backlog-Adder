"""Non-neural signals for the multi-song detector, shared by training and the app.

- `segments_from_windows`: Shazam windows -> continuous song segments, using match offsets.
- `caption_features`: cheap text hints. Audio can't see a "grid" video (one track playing,
  many songs named on screen), but its caption often says "Top 7..." or lists them.
- `novelty_features`: classic self-similarity novelty, the no-training baseline any
  learned model has to beat to justify itself.
"""
from __future__ import annotations

import math
import re

import numpy as np

from app.multisong.detector.features import FRAME_S
from app.multisong.detector.gaps import ranges_from

WINDOW_S = 10
_ALIGN_TOL_S = 2.5  # same track, and within this of the same alignment = one continuous play


def _song_name(title: str | None) -> str:
    """Title without version decoration: "Lemon (Remix)", "Lemon - Live" -> "lemon"."""
    t = re.sub(r"[\(\[].*?[\)\]]", " ", title or "")
    t = re.split(r"\s[-–—~]", t, maxsplit=1)[0]  # "Song - Live", "Song -subtitle-"
    return re.sub(r"\s+", " ", t).strip().lower()


def segments_from_windows(windows: list[dict]) -> dict:
    """Turn time-ordered Shazam windows [{start, key, title, offset}, ...] into segments.

    `offset - start` is where the song's zero would sit on the video timeline, so it stays
    constant while one recording plays straight through. Same track with a different
    alignment is a jump-cut inside one song, NOT a second song, so it's tracked apart.

    Returns {segments: [{key, title, start, last, n, anchor}], n_distinct, n_stable,
    boundaries: [{lo, hi}], n_identified, jumps}. A boundary is the interval the cut must lie
    in: after the previous song's last window started, before the next one's window ended.
    `n_stable` only counts tracks seen in 2+ aligned windows, which filters one-off false
    matches. It can only work when windows overlap a song more than once.
    """
    hits = [w for w in windows if w.get("key")]
    segments: list[dict] = []
    jumps = 0
    for w in sorted(hits, key=lambda x: x["start"]):
        anchor = (w.get("offset") or 0.0) - w["start"]
        cur = segments[-1] if segments else None
        if cur and cur["key"] == w["key"]:
            if abs(cur["anchor"] - anchor) <= _ALIGN_TOL_S:
                cur["last"] = w["start"]
                cur["n"] += 1
                continue
            jumps += 1  # same song, different position: a jump-cut
            cur["last"] = w["start"]
            cur["anchor"] = anchor
            cur["n"] += 1
            continue
        segments.append({"key": w["key"], "title": w.get("title"), "start": w["start"],
                         "last": w["start"], "n": 1, "anchor": anchor})
    # Shazam gives each release its own key, so a remix or live cut of the same song differs.
    # Count songs by normalized title: versions of one song aren't "multiple songs".
    per_song: dict[str, int] = {}
    for seg in segments:
        name = _song_name(seg.get("title")) or seg["key"]
        per_song[name] = per_song.get(name, 0) + seg["n"]
    boundaries = []
    for a, b in zip(segments, segments[1:]):
        if a["key"] != b["key"] and _song_name(a.get("title")) != _song_name(b.get("title")):
            boundaries.append({"lo": float(a["last"]), "hi": float(b["start"] + WINDOW_S)})
    return {
        "segments": segments,
        "n_distinct": len(per_song),
        "n_stable": sum(1 for c in per_song.values() if c >= 2),
        "boundaries": boundaries,
        "n_identified": len(hits),
        "jumps": jumps,
    }


_LIST_ITEM = re.compile(r"(?m)^\s*\d{1,2}\s*[.)\-:]\s*\S")
_TIMESTAMP = re.compile(r"\b\d{1,2}:\d{2}\b")
_TOP_N = re.compile(r"(?i)\b(top|best|my)\s*\d{1,3}\b|\b\d{1,3}\s*(songs?|tracks?|bangers?)\b")
_MANY = re.compile(
    r"(?i)\b(songs|tracks|playlist|mashup|medley|compilation|rank(ing|ed)?|anthems?|bangers|"
    r"evolution|decade|years? of|throwback|essentials)\b|เพลง|ยุค|曲|ランキング|メドレー|歌曲")
_HANDLE = re.compile(r"@\w+")
_ARROW = re.compile(r"[-–—]\s*\S.*$", re.M)

CAPTION_NAMES = ["cap_list_items", "cap_timestamps", "cap_top_n", "cap_many_words",
                 "cap_lines", "cap_len", "cap_dash_lines", "cap_handles"]


def video_text(title: str | None, caption: str | None) -> str:
    """The text the detector reads. Training and the app both build it here, so the model is
    never served different text from what it learned on (B27)."""
    return f"{title or ''}\n{(caption or '')[:2000]}"


def caption_features(text: str | None) -> list[float]:
    t = text or ""
    return [
        min(len(_LIST_ITEM.findall(t)), 10) / 10.0,
        min(len(_TIMESTAMP.findall(t)), 10) / 10.0,
        1.0 if _TOP_N.search(t) else 0.0,
        min(len(_MANY.findall(t)), 5) / 5.0,
        min(t.count("\n"), 30) / 30.0,
        math.log1p(len(t)) / 8.0,
        min(len(_ARROW.findall(t)), 10) / 10.0,
        min(len(_HANDLE.findall(t)), 10) / 10.0,
    ]


def peaks(probs: np.ndarray, thr: float, step_s: float, min_gap_s: float = 3.0) -> list[float]:
    """Boundary times: local maxima above thr, keeping the strongest when two are closer
    than min_gap_s."""
    idx = [i for i in range(1, probs.size - 1)
           if probs[i] >= thr and probs[i] >= probs[i - 1] and probs[i] >= probs[i + 1]]
    idx.sort(key=lambda i: -probs[i])
    kept: list[int] = []
    gap = min_gap_s / step_s
    for i in idx:
        if all(abs(i - k) >= gap for k in kept):
            kept.append(i)
    return sorted(k * step_s for k in kept)


def noisy_or(probs: np.ndarray, step_s: float, thr: float = 0.15) -> float:
    """Clip score from the boundary head: the chance at least one peak is a real cut. Uses
    peak values rather than every step, since neighbouring steps belong to the same cut."""
    if probs.size == 0:
        return 0.0
    vals = [float(probs[int(round(t / step_s))]) for t in peaks(probs, thr, step_s)]
    return float(1.0 - np.prod([1.0 - v for v in vals])) if vals else float(probs.max())


def logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def stack_features(p_clip: float, p_boundary: float, n_peaks: int,
                   novelty: list[float], caption: list[float], gap: list[float] | None = None) -> list[float]:
    """The meta-model's inputs: both neural heads plus the cheap signals, plus `gap_features`
    when the model was trained with them (meta stack 'gap_features')."""
    return ([logit(p_clip), logit(p_boundary), min(n_peaks, 12) / 12.0] + list(novelty) + list(caption)
            + list(gap or []))


LENGTH_FEATURE_NAMES = ["log_duration", "second_peak", "third_peak", "strong_peaks_per_min"]


def length_features(probs: np.ndarray, step_s: float, duration_s: float) -> list[float]:
    """Length-aware verdict inputs (DETECTOR_ROADMAP §9/§11): the clip head and noisy-OR fill up
    on long videos, so the verdict also sees how long the video is, how strong its 2nd and 3rd
    peaks are (one strong peak is often a single song's drop) and strong peaks per minute."""
    p = np.asarray(probs, dtype=float)
    if p.size == 0:
        return [float(math.log(max(duration_s, 1.0))), 0.0, 0.0, 0.0]
    hs = sorted((p[min(p.size - 1, int(round(t / step_s)))] for t in peaks(p, 0.2, step_s)), reverse=True) + [0.0] * 3
    strong = sum(h >= 0.5 for h in hs)
    return [float(math.log(max(duration_s, 1.0))), float(hs[1]), float(hs[2]), strong / max(duration_s / 60.0, 0.5)]


# ---- what the no-music parts say about the verdict (D31) ----
# The network fires at the edges of talk and silence as if they were song changes (13 of 72 of its
# false peaks), and the verdict only counted peaks, so "talk, song, talk" looked like 2 changes.
GAP_FEATURE_NAMES = ["inner_cuts", "inner_strength", "music_starts", "start_strength", "music_stops",
                     "stop_strength", "gaps_between", "change_across", "no_music_share"]
GAP_P = 0.5        # the verdict weighs these itself, so not the gap model's strict skip threshold
GAP_MIN_S = 3      # shorter than this is a pause, not a gap
EDGE_TOL_S = 3.0   # a peak this close to a gap edge belongs to the edge (gap edges are per second, smoothed)
SIDE_S = 10        # seconds of music either side of a gap compared for "same song?"


def _pooled(mel: np.ndarray) -> np.ndarray:
    """Per-second timbre vectors, as in novelty_curve: centred over the clip, unit length."""
    step = max(1, int(round(1.0 / FRAME_S)))
    n = mel.shape[0] // step
    x = mel[: n * step].reshape(n, step, -1).mean(axis=1)
    x = x - x.mean(axis=0, keepdims=True)
    return x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-6)


def _distance(x: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    """1 - cosine between the mean timbre of two sets of seconds."""
    u, v = x[a].mean(axis=0), x[b].mean(axis=0)
    return float(1.0 - (u @ v) / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-6))


def gap_features(probs: np.ndarray, step_s: float, no_music: np.ndarray, mel: np.ndarray,
                 peak_thr: float) -> list[float]:
    """Song changes sorted by kind, using the no-music chance per second (`no_music`, silence
    already counted as no music): changes inside music; music starting (after talk/silence);
    music stopping; and, for each gap with music both sides, whether that music sounds like the
    same song. Counting kinds alone can't tell "talk, song, talk" (1 song) from "song A, talk,
    song B" (2): both are one start and one stop, so the gaps-between count and the before/after
    comparison carry that."""
    n = int(min(no_music.size, mel.shape[0] * FRAME_S))
    music = no_music[:n] < GAP_P
    spans = ranges_from(~music, GAP_MIN_S)
    edges_start = [b for a, b in spans if b <= n - GAP_MIN_S]   # music follows the gap
    edges_stop = [a for a, b in spans if a >= GAP_MIN_S]        # music came before it
    edges = edges_start + edges_stop

    def near_edge(t: float) -> bool:
        return any(abs(t - e) <= EDGE_TOL_S for e in edges) or any(a <= t <= b for a, b in spans)

    def strength(e: float) -> float:
        lo, hi = int(max(0.0, e - EDGE_TOL_S) / step_s), int((e + EDGE_TOL_S) / step_s) + 1
        return float(probs[lo:hi].max()) if probs[lo:hi].size else 0.0

    inner = [t for t in peaks(probs, peak_thr, step_s) if not near_edge(t)]
    # Noisy-OR over the inner peaks, like `noisy_or`: the chance at least one is a real change.
    soft = [float(probs[int(round(t / step_s))]) for t in peaks(probs, 0.15, step_s) if not near_edge(t)]
    if soft:
        inner_strength = 1.0 - float(np.prod([1.0 - v for v in soft]))
    else:
        steps = [i for i in range(probs.size) if not near_edge(i * step_s)]
        inner_strength = float(probs[steps].max()) if steps else 0.0

    x = _pooled(mel)
    m = music[: x.shape[0]]
    between, change = 0, 0.0
    if x.shape[0] >= 2 * SIDE_S:
        idx = np.arange(m.size)
        # How much 10 s of music usually differs from the next 10 s in this clip, so a change
        # across a gap counts as big only relative to this clip's own variety.
        usual = [_distance(x, idx[t - SIDE_S:t], idx[t:t + SIDE_S])
                 for t in range(SIDE_S, m.size - SIDE_S + 1, 5) if m[t - SIDE_S:t + SIDE_S].all()]
        base = float(np.median(usual)) if usual else 0.0
        for a, b in spans:
            before = idx[max(0, int(a) - SIDE_S):int(a)][m[max(0, int(a) - SIDE_S):int(a)]]
            after = idx[int(b):int(b) + SIDE_S][m[int(b):int(b) + SIDE_S]]
            if before.size >= 5 and after.size >= 5:
                between += 1
                change = max(change, _distance(x, before, after) - base)
    return [min(len(inner), 12) / 12.0, logit(inner_strength),
            min(len(edges_start), 6) / 6.0, max((strength(e) for e in edges_start), default=0.0),
            min(len(edges_stop), 6) / 6.0, max((strength(e) for e in edges_stop), default=0.0),
            min(between, 6) / 6.0, change, float((~music).mean()) if n else 0.0]


TOUCH_S = 3.0  # different songs closer than this are one change, not a change with a gap between


def sections_to_labels(sections: list[dict], duration: float) -> dict:
    """Song sections marked by hand -> what each model learns from: cuts, gaps and song count.

    One kind of mark gives all three. A gap is time no section covers. A cut is where a song
    gives way to a DIFFERENT one: one cut if they touch or crossfade, else one at each edge of
    the gap between them. The same song either side of a gap is one song interrupted, so that's
    a gap and not a cut. Returns {cuts, gaps: [(a, b)], songs, sections}."""
    secs = sorted((max(0.0, float(x["start"])), min(float(duration), float(x["end"])), int(x["song"]))
                  for x in sections)
    secs = [x for x in secs if x[1] > x[0]]
    cuts: list[float] = []
    for (_a0, a1, sa), (b0, _b1, sb) in zip(secs, secs[1:]):
        if sa == sb:
            continue
        if b0 - a1 <= TOUCH_S:
            cuts.append(round((a1 + b0) / 2, 2))
        else:
            cuts += [round(a1, 2), round(b0, 2)]
    found: list[tuple[float, float]] = []
    at = 0.0
    for a, b, _ in secs:
        if a > at:
            found.append((round(at, 2), round(a, 2)))
        at = max(at, b)
    if duration > at:
        found.append((round(at, 2), round(float(duration), 2)))
    return {"cuts": cuts, "gaps": found, "songs": len({x[2] for x in secs}),
            "sections": [{"start": round(a, 2), "end": round(b, 2), "song": g} for a, b, g in secs]}


def music_spans(duration: float, gaps=()) -> list[tuple[float, float]]:
    """The video minus its no-music ranges. Anything under 3 s left over is too short to identify."""
    spans: list[tuple[float, float]] = []
    at = 0.0
    for a, b in sorted(gaps):
        if a - at >= 3.0:
            spans.append((at, min(a, duration)))
        at = max(at, b)
    if duration - at >= 3.0:
        spans.append((at, duration))
    return spans


def plan_segments(cuts: list[float], duration: float, max_gap: float = 30.0,
                  gaps=()) -> list[tuple[float, float]]:
    """Predicted cuts -> segments to probe. Long stretches are split as a hedge against a
    cut the model missed, so a miss costs a little extra Shazam rather than a lost song.
    No-music ranges are left out, and the music either side of one is probed separately."""
    segs: list[tuple[float, float]] = []
    for lo, hi in music_spans(duration, gaps):
        # A "cut" right at either end would only make a segment too short to identify anything.
        edges = [lo] + [c for c in sorted(cuts) if lo + 3.0 < c < hi - 3.0] + [hi]
        for a, b in zip(edges, edges[1:]):
            n = max(1, math.ceil((b - a) / max_gap))
            width = (b - a) / n
            segs += [(a + i * width, a + (i + 1) * width) for i in range(n)]
    return segs


def probe_starts(seg: tuple[float, float], duration: float, attempt: int) -> int:
    """Where to place a 10 s Shazam window in a segment: the middle first, then toward either
    end if that found nothing (an intro or speech can hide a song in the middle)."""
    a, b = seg
    centre = {0: (a + b) / 2, 1: a + (b - a) * 0.2, 2: a + (b - a) * 0.8}[attempt]
    return int(max(0.0, min(centre - WINDOW_S / 2, max(0.0, duration - WINDOW_S))))


NOVELTY_NAMES = ["nov_max", "nov_p95", "nov_peaks", "nov_peak_rate", "log_duration"]


def novelty_curve(mel: np.ndarray, kernel_s: float = 6.0) -> tuple[np.ndarray, float]:
    """Foote novelty on ~1 s pooled mel vectors: how different is the next few seconds from
    the previous few? Returns (curve z-scored within the clip, seconds per curve step)."""
    step = max(1, int(round(1.0 / FRAME_S)))
    n = mel.shape[0] // step
    if n < 4:
        return np.zeros(0, dtype=np.float32), step * FRAME_S
    x = mel[: n * step].reshape(n, step, -1).mean(axis=1)
    x = x - x.mean(axis=0, keepdims=True)
    x /= np.linalg.norm(x, axis=1, keepdims=True) + 1e-6
    half = max(1, int(kernel_s / (step * FRAME_S) / 2))
    curve = np.zeros(n, dtype=np.float32)
    for t in range(half, n - half):
        a, b = x[t - half:t], x[t:t + half]
        within = 0.5 * (float((a @ a.T).mean()) + float((b @ b.T).mean()))
        curve[t] = within - float((a @ b.T).mean())
    std = float(curve.std()) or 1.0
    return (curve - float(curve.mean())) / std, step * FRAME_S


def novelty_features(mel: np.ndarray) -> list[float]:
    curve, _ = novelty_curve(mel)
    duration = mel.shape[0] * FRAME_S
    if curve.size < 3:
        return [0.0, 0.0, 0.0, 0.0, math.log1p(duration) / 6.0]
    peaks = [i for i in range(1, curve.size - 1)
             if curve[i] > 2.0 and curve[i] >= curve[i - 1] and curve[i] >= curve[i + 1]]
    return [float(curve.max()) / 5.0, float(np.percentile(curve, 95)) / 5.0,
            min(len(peaks), 12) / 12.0, min(len(peaks) / max(duration / 30.0, 1.0), 6.0) / 6.0,
            math.log1p(duration) / 6.0]


# ---- Clips that stay inside their part (owner, 2026-12-18) -------------------------------------
# The Shazam library fingerprints the centred 10 s of a file and uses a shorter file whole
# (shazamio_core SearchParams), so a part shorter than 10 s can be sent as itself instead of a
# 10 s clip reaching into the songs either side. Very short audio identifies badly, so a part under
# MIN_CLIP_S is widened to that, evenly, which reaches out as little as possible.
MIN_CLIP_S = 3.0


def part_clip(seg: tuple[float, float], duration: float, attempt: int) -> tuple[float, float] | None:
    """(start, length) of the clip for a part. A part up to WINDOW_S is sent whole (one try: the
    others would be the same audio, so attempts 1-2 give None); a longer one gets a WINDOW_S clip
    at its middle, then 20% and 80%, as probe_starts."""
    a, b = max(0.0, seg[0]), min(float(duration), seg[1])
    length = b - a
    if length <= WINDOW_S:
        if attempt:
            return None
        if length < MIN_CLIP_S:
            mid = (a + b) / 2
            a = max(0.0, min(mid - MIN_CLIP_S / 2, float(duration) - MIN_CLIP_S))
            length = min(MIN_CLIP_S, float(duration))
        return round(a, 2), round(length, 2)
    centre = {0: (a + b) / 2, 1: a + length * 0.2, 2: a + length * 0.8}[attempt]
    start = max(a, min(centre - WINDOW_S / 2, b - WINDOW_S))
    return round(start, 2), float(WINDOW_S)


MAX_CLIPS_PER_SONG = 4


def marks_plan(sections: list[dict], duration: float) -> list[list[tuple[float, float]]]:
    """The owner's marked parts -> per marked song, the clips to try in order, stopping at the
    first Shazam answer: its longest part, then its other parts (longest first), then the 20% and
    80% points of the longest part when that's over WINDOW_S. At most MAX_CLIPS_PER_SONG each."""
    by_song: dict[int, list[tuple[float, float]]] = {}
    for x in sections:
        a, b = max(0.0, float(x["start"])), min(float(duration), float(x["end"]))
        if b > a:
            by_song.setdefault(int(x["song"]), []).append((a, b))
    plan = []
    for song in sorted(by_song):
        parts = sorted(by_song[song], key=lambda p: -(p[1] - p[0]))
        tries = [part_clip(p, duration, 0) for p in parts]
        tries += [part_clip(parts[0], duration, k) for k in (1, 2)]
        seen, clips = set(), []
        for c in tries:
            if c and c not in seen:
                seen.add(c)
                clips.append(c)
        plan.append(clips[:MAX_CLIPS_PER_SONG])
    return plan
