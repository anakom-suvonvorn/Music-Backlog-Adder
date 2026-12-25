"""Network fetchers used by resolvers. Kept separate so resolvers stay pure
logic and so fetching can be cached / swapped.

- oEmbed endpoints (YouTube, Spotify): fast, no API key, just title + author.
- yt-dlp: rich metadata (description, chapters, comments) and the universal
  fetcher we'll also lean on for Instagram in Phase 2.
"""
from __future__ import annotations

import os
import uuid

import httpx

from app import config
from app.resolve import reasons

_HTTP_TIMEOUT = 15.0


def oembed(endpoint: str, params: dict) -> tuple[dict | None, str | None]:
    """(answer, None) or (None, why not: a reasons.* code)."""
    try:
        r = httpx.get(endpoint, params=params, timeout=_HTTP_TIMEOUT, follow_redirects=True)
        if r.status_code == 200:
            return r.json(), None
        return None, reasons.from_http(r.status_code)
    except httpx.ConnectError as e:
        code = reasons.of(e)
        return None, reasons.BUSY if code == reasons.OTHER else code
    except httpx.TimeoutException:
        return None, reasons.BUSY
    except Exception as e:
        return None, reasons.of(e)


def oembed_youtube(url: str) -> tuple[dict | None, str | None]:
    return oembed("https://www.youtube.com/oembed", {"url": url, "format": "json"})


def oembed_spotify(url: str) -> tuple[dict | None, str | None]:
    return oembed("https://open.spotify.com/oembed", {"url": url})


def ytdlp_info(url: str, *, with_comments: bool = False) -> dict | None:
    """Fetch rich metadata without downloading media. Returns the info dict or
    None. Imported lazily so the module loads even if yt-dlp isn't installed.
    """
    try:
        from yt_dlp import YoutubeDL
    except Exception:
        return None

    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
        **config.YTDLP_YOUTUBE_OPTS,
    }
    if with_comments:
        opts["getcomments"] = True
    try:
        with YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False)
    except Exception:
        return None


class _Quiet:
    """Failures are returned, not printed."""
    def debug(self, msg): pass
    info = warning = error = debug


_TRIES = 4


def youtube_sound(video_id: str, mp3: bool = False, max_s: float | None = None) -> tuple[str | None, str | None]:
    """The sound of a YouTube (Music) video, smallest version: (path, None) or (None, reasons.* code).
    The caller deletes or moves it. YouTube refuses about one download in four at random (403) and
    gives the same one a moment later, so that is tried again with a fresh address (B43)."""
    from yt_dlp import YoutubeDL
    base = str(config.CACHE_DIR / f"yt_{uuid.uuid4().hex}")
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "socket_timeout": 20,
            "logger": _Quiet(), "format": "wa[ext=m4a]/ba[ext=m4a]/ba", "outtmpl": base + ".%(ext)s",
            **config.YTDLP_YOUTUBE_OPTS}
    if max_s:
        opts["match_filter"] = lambda info, *_, **__: "too long" if (info.get("duration") or 0) > max_s else None
    if mp3:
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]
    why = reasons.OTHER
    for _ in range(_TRIES):
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
                path = base + ".mp3" if mp3 else ydl.prepare_filename(info)
            if os.path.exists(path):
                return path, None
            if max_s and (info.get("duration") or 0) > max_s:
                return None, reasons.TOO_LONG
        except Exception as e:
            why = reasons.BUSY if "HTTP Error 403" in str(e) else reasons.of(e)
            if why != reasons.BUSY:
                break
    return None, why
