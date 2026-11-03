"""Network fetchers used by resolvers. Kept separate so resolvers stay pure
logic and so fetching can be cached / swapped.

- oEmbed endpoints (YouTube, Spotify): fast, no API key, just title + author.
- yt-dlp: rich metadata (description, chapters, comments) and the universal
  fetcher we'll also lean on for Instagram in Phase 2.
"""
from __future__ import annotations

import httpx

from app import config

_HTTP_TIMEOUT = 15.0


def oembed_youtube(url: str) -> dict | None:
    try:
        r = httpx.get(
            "https://www.youtube.com/oembed",
            params={"url": url, "format": "json"},
            timeout=_HTTP_TIMEOUT,
            follow_redirects=True,
        )
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def oembed_spotify(url: str) -> dict | None:
    try:
        r = httpx.get(
            "https://open.spotify.com/oembed",
            params={"url": url},
            timeout=_HTTP_TIMEOUT,
            follow_redirects=True,
        )
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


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
