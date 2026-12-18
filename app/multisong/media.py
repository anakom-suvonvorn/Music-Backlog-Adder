"""Media helpers for the multi-song pipeline: download the video+audio (with IG
cookies when needed), extract frames for OCR, and cut audio windows for Shazam.
Everything goes under data/multisong/<run_id>/ so the debug screen can show it.
"""
from __future__ import annotations

import os
import subprocess

from app import config


def _is_instagram(url: str) -> bool:
    return "instagram.com" in (url or "")


def download(url: str, run_dir: str) -> dict:
    """Download the video (and extract its mp3). Returns paths + info dict."""
    try:
        from yt_dlp import YoutubeDL
    except Exception:
        return {"error": "yt-dlp missing"}
    base = os.path.join(run_dir, "media")
    opts = {
        "quiet": True, "no_warnings": True, "noplaylist": True,
        "format": "best[ext=mp4]/best",
        "outtmpl": base + ".%(ext)s",
        "keepvideo": True,
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}],
    }
    if _is_instagram(url):
        if config.IG_COOKIES_PATH.exists():
            opts["cookiefile"] = str(config.IG_COOKIES_PATH)
    else:
        opts.update(config.YTDLP_YOUTUBE_OPTS)
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as e:
        return {"error": str(e)[:160]}

    video = None
    for ext in ("mp4", "mkv", "webm"):
        if os.path.exists(base + "." + ext):
            video = base + "." + ext
            break
    audio = base + ".mp3" if os.path.exists(base + ".mp3") else None
    return {
        "video": video, "audio": audio,
        "duration": info.get("duration"),
        "title": info.get("title"),
        "caption": info.get("description") or "",
        "uploader": info.get("uploader"),
    }


def extract_frames(video: str, run_dir: str, fps: float = 1.0, max_frames: int = 80) -> list[dict]:
    """Extract frames at `fps` (downscaled), spanning the WHOLE video. Returns [{t, path}].
    Only sampled down (evenly) if the count exceeds max_frames, so we always reach the end
    of the video (we were missing late songs before)."""
    if not video or not os.path.exists(video):
        return []
    fdir = os.path.join(run_dir, "frames")
    os.makedirs(fdir, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-i", video, "-vf", f"fps={fps},scale=640:-1",
         os.path.join(fdir, "f_%04d.jpg")],
        capture_output=True,
    )
    files = sorted(f for f in os.listdir(fdir) if f.endswith(".jpg"))
    # If too many, sample evenly down to max_frames.
    if len(files) > max_frames:
        step = len(files) / max_frames
        files = [files[int(i * step)] for i in range(max_frames)]
    out = []
    for i, f in enumerate(files):
        # frame index -> approx timestamp (seconds) given fps
        t = round((int(f.split("_")[1].split(".")[0]) - 1) / fps, 1)
        out.append({"t": t, "path": os.path.join(fdir, f), "name": f})
    return out


def cut_audio_at(audio: str, run_dir: str, starts: list[int], duration: float | None,
                 window_s: int = 10, prefix: str = "smart-") -> list[dict]:
    """Cut one window per requested start time (the smart Shazam plan). Same output shape as
    cut_audio_windows, so the rest of the pipeline and the debug screen don't care which."""
    if not audio or not os.path.exists(audio):
        return []
    wdir = os.path.join(run_dir, "windows")
    os.makedirs(wdir, exist_ok=True)
    out = []
    for start in starts:
        clip = os.path.join(wdir, f"w_{prefix}{start:03d}.mp3")
        subprocess.run(["ffmpeg", "-y", "-ss", str(start), "-t", str(window_s), "-i", audio,
                        "-acodec", "libmp3lame", clip], capture_output=True)
        if os.path.exists(clip):
            end = start + window_s
            out.append({"start": start, "end": min(end, int(duration)) if duration else end, "path": clip})
    return out


def cut_audio_clips(audio: str, run_dir: str, clips: list[tuple[float, float]],
                    prefix: str = "smart-") -> list[dict]:
    """Cut clips of any length, [(start, length)] in seconds: the in-part clips (a short part is
    sent whole, signals.part_clip / marks_plan). Same output shape as cut_audio_windows."""
    if not audio or not os.path.exists(audio):
        return []
    wdir = os.path.join(run_dir, "windows")
    os.makedirs(wdir, exist_ok=True)
    out = []
    for start, length in clips:
        clip = os.path.join(wdir, f"w_{prefix}{start:07.2f}-{length:05.2f}.mp3")
        subprocess.run(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", audio,
                        "-acodec", "libmp3lame", clip], capture_output=True)
        if os.path.exists(clip):
            out.append({"start": round(start, 2), "end": round(start + length, 2), "path": clip})
    return out


def cut_audio_windows(audio: str, run_dir: str, duration: float | None,
                      window_s: int = 10, stride_s: int = 5, prefix: str = "") -> list[dict]:
    """Cut the audio into OVERLAPPING windows for Shazam. With window_s>stride_s the
    windows overlap (e.g. 0-10, 5-15, 10-20), so a song that starts mid-window still gets
    a clean ~10s clip somewhere and Shazam can lock onto it. `prefix` keeps clip filenames
    unique across multiple window/stride passes. Returns [{start, end, path}]."""
    if not audio or not os.path.exists(audio):
        return []
    wdir = os.path.join(run_dir, "windows")
    os.makedirs(wdir, exist_ok=True)
    dur = int(duration or 0)
    if dur <= 0:
        dur = 60  # fallback if duration unknown
    stride_s = max(1, stride_s)
    out = []
    start = 0
    while start < dur:
        clip = os.path.join(wdir, f"w_{prefix}{start:03d}.mp3")
        subprocess.run(
            ["ffmpeg", "-y", "-ss", str(start), "-t", str(window_s), "-i", audio,
             "-acodec", "libmp3lame", clip],
            capture_output=True,
        )
        if os.path.exists(clip):
            out.append({"start": start, "end": min(start + window_s, dur), "path": clip})
        start += stride_s
    return out
