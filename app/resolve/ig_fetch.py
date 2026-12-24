"""Instagram fetch + audio fingerprint helpers (Phase 2).

Instagram needs login cookies (instagram_cookies.txt) even to read a reel. yt-dlp
does NOT expose the music attribution, so we lean on Shazam over the downloaded
audio, with the caption as fallback/context. One download per reel yields both the
metadata and the audio; we Shazam it, then clean up.
"""
from __future__ import annotations

import asyncio
import http.cookiejar
import os
import re
import threading
import time
import uuid

from app import config
from app.resolve import reasons

# Be gentle: rapid bursts can get Instagram to block the cookies / rate-limit the
# account, and the Shazam endpoint is unofficial. Throttle both (Shazam's gap is the setting
# `shazam_gap_s`).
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


BROWSER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/149.0.0.0 Safari/537.36")
_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def web_request(url: str) -> tuple[int, dict, dict]:
    """(media id, headers, cookies) for asking Instagram's internal addresses the way its website
    does. Raises if the link has no shortcode or there are no cookies."""
    code = re.search(r"/(?:p|reel|reels|tv)/([\w-]+)", url)[1][:11]  # longer = a private share code behind it
    media_id = 0
    for ch in code:
        media_id = media_id * 64 + _ALPHABET.index(ch)
    jar = http.cookiejar.MozillaCookieJar(str(config.IG_COOKIES_PATH))
    jar.load(ignore_discard=True, ignore_expires=True)
    cookies = {c.name: c.value for c in jar if "instagram" in c.domain}
    return media_id, {
        "User-Agent": BROWSER, "X-IG-App-ID": "936619743392459", "X-Requested-With": "XMLHttpRequest",
        "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9", "Origin": "https://www.instagram.com", "Referer": url,
        "X-ASBD-ID": "359341", "X-IG-WWW-Claim": "0", "Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin", "X-CSRFToken": cookies.get("csrftoken", ""),
    }, cookies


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


def fetch_reel(url: str) -> tuple[dict | None, str | None, str | None, str | None]:
    """Download a reel's sound: (info, mp3 path, reason, error text). `reason` (a reasons.* code)
    is set whenever there's no sound."""
    try:
        from yt_dlp import YoutubeDL
    except Exception as e:
        return None, None, reasons.OTHER, str(e)[:200]
    out_base = str(config.CACHE_DIR / f"ig_{uuid.uuid4().hex}")
    _throttle(_last_ig, _IG_MIN_INTERVAL, _ig_lock)
    try:
        with YoutubeDL(_ydl_opts(out_base)) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as e:
        return None, None, reasons.of(e), str(e)[:200]
    mp3 = out_base + ".mp3"
    if os.path.exists(mp3):
        return info, mp3, None, None
    return info, None, reasons.NO_VIDEO, "nothing to listen to in it"


def download_with_info(url: str) -> tuple[dict | None, str | None]:
    """(info, mp3 path); either may be None on failure. `fetch_reel` also says why."""
    info, mp3, _reason, _error = fetch_reel(url)
    return info, mp3


# --- Shazam ---------------------------------------------------------------
# It gives no "too fast" error: it answers slower and slower, then not at all (B20). So the app
# watches how long answers take. Slow or missing answers double the wait between calls (up to 8x),
# quick ones halve it again, and three missing in a row mean Shazam is quiet: nobody asks for 10 min.
SLOW_ANSWER_S = 20
QUIET_AFTER = 3
QUIET_S = 600
_pace = {"factor": 1.0, "missing": 0, "quiet_until": 0.0}


def shazam_quiet_s() -> float:
    """Seconds until Shazam may be asked again; 0 = now."""
    return max(0.0, _pace["quiet_until"] - time.time())


def _gap_s() -> float:
    from app.db.session import get_session, get_setting
    try:
        with get_session() as s:
            gap = float(get_setting(s, "shazam_gap_s", "4") or 4)
    except Exception:
        gap = 4.0
    return max(1.0, gap) * _pace["factor"]


def _note_answer(took: float, missing: bool) -> None:
    slow = missing or took > SLOW_ANSWER_S
    _pace["factor"] = min(8.0, _pace["factor"] * 2) if slow else max(1.0, _pace["factor"] / 2)
    _pace["missing"] = _pace["missing"] + 1 if missing else 0
    if _pace["missing"] >= QUIET_AFTER:
        _pace.update(missing=0, quiet_until=time.time() + QUIET_S)


def hear(path: str) -> dict:
    """Ask Shazam about one piece of sound. status: "song" (title, artist, key, offset), "none"
    (it answered, and doesn't know it) or "failed" (reason, error): it never answered, which says
    NOTHING about the song. Those two used to be the same "no song"."""
    _throttle(_last_shazam, _gap_s(), _lock)
    began = time.time()
    try:
        from shazamio import Shazam

        async def _run():
            # The library has no overall timeout. A stuck request would otherwise hang here
            # forever, and in a resolve pass that also means holding the pass lock forever.
            return await asyncio.wait_for(Shazam().recognize(path), timeout=_SHAZAM_TIMEOUT_S)

        out = asyncio.run(_run()) or {}
    except Exception as e:
        took = round(time.time() - began, 1)
        reason = reasons.of(e)
        if reason != reasons.NO_INTERNET:  # no internet isn't Shazam's doing
            _note_answer(took, missing=True)
            reason = reasons.SHAZAM_QUIET
        return {"status": "failed", "reason": reason, "error": (str(e) or type(e).__name__)[:200], "took": took}
    took = round(time.time() - began, 1)
    _note_answer(took, missing=False)
    track = out.get("track")
    if not track or not track.get("title"):
        return {"status": "none", "took": took}
    return {"status": "song", "title": track.get("title"), "artist": track.get("subtitle"), "key": track.get("key"),
            "offset": (out.get("matches") or [{}])[0].get("offset"), "took": took}


def cleanup(path: str | None) -> None:
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass
