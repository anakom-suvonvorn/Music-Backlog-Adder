"""Instagram fetch + audio fingerprint helpers (Phase 2).

Instagram needs login cookies (instagram_cookies.txt) even to read a reel. yt-dlp
does NOT expose the music attribution, so we lean on Shazam over the downloaded
audio, with the caption as fallback/context. One download per reel yields both the
metadata and the audio; we Shazam it, then clean up.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time
import uuid

from app import config

# Be gentle: rapid bursts can get Instagram to block the cookies / rate-limit the
# account, and the Shazam endpoint is unofficial. Throttle both.
_SHAZAM_MIN_INTERVAL = 1.0
_SHAZAM_TIMEOUT_S = 45
_IG_MIN_INTERVAL = 2.5
_last_shazam = [0.0]
_last_ig = [0.0]
_lock = threading.Lock()
_ig_lock = threading.Lock()


def _throttle(last: list[float], min_interval: float, lock: threading.Lock) -> None:
    with lock:
        wait = min_interval - (time.time() - last[0])
        if wait > 0:
            time.sleep(wait)
        last[0] = time.time()


def cookies_available() -> bool:
    return config.IG_COOKIES_PATH.exists()


def _ydl_opts(out_base: str | None) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,  # else the download progress bar floods server.log
        "consoletitle": False,
        "cookiefile": str(config.IG_COOKIES_PATH),
        "noplaylist": True,
    }
    if out_base:
        opts.update({
            "format": "bestaudio/best",
            "outtmpl": out_base + ".%(ext)s",
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}],
        })
    else:
        opts["skip_download"] = True
    return opts


def download_with_info(url: str) -> tuple[dict | None, str | None]:
    """Download the reel's audio and return (info_dict, mp3_path). Either may be
    None on failure (deleted/private reel, expired cookies, etc.)."""
    try:
        from yt_dlp import YoutubeDL
    except Exception:
        return None, None
    out_base = str(config.CACHE_DIR / f"ig_{uuid.uuid4().hex}")
    _throttle(_last_ig, _IG_MIN_INTERVAL, _ig_lock)
    try:
        with YoutubeDL(_ydl_opts(out_base)) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception:
        return None, None
    mp3 = out_base + ".mp3"
    return info, (mp3 if os.path.exists(mp3) else None)


def shazam(path: str) -> dict | None:
    """Identify a song from an audio file. Returns {title, artist} or None."""
    _throttle(_last_shazam, _SHAZAM_MIN_INTERVAL, _lock)
    try:
        from shazamio import Shazam

        async def _run():
            # The library has no overall timeout. A stuck request would otherwise hang here
            # forever, and in a resolve pass that also means holding the pass lock forever.
            return await asyncio.wait_for(Shazam().recognize(path), timeout=_SHAZAM_TIMEOUT_S)

        out = asyncio.run(_run())
    except Exception:
        return None
    track = (out or {}).get("track")
    if track:
        return {"title": track.get("title"), "artist": track.get("subtitle")}
    return None


def cleanup(path: str | None) -> None:
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass
