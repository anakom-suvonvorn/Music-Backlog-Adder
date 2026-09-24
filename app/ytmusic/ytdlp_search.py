"""Free YouTube search via yt-dlp (no API quota, no cookies).

Used by the hybrid backend so song matching doesn't burn Data API quota. Returns
a regular YouTube videoId, which YT Music playlists accept fine.
"""
from __future__ import annotations


def search(query: str, artist: str | None = None) -> dict | None:
    try:
        from yt_dlp import YoutubeDL
    except Exception:
        return None
    q = f"{artist} {query}" if artist else query
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": "in_playlist",  # don't fetch each video, just the list
        "noplaylist": True,
        "default_search": "ytsearch",
    }
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch3:{q} audio", download=False)
    except Exception:
        return None
    entries = (info or {}).get("entries") or []
    for e in entries:
        vid = e.get("id")
        if vid:
            return {
                "videoId": vid,
                "title": e.get("title"),
                "artist": e.get("uploader") or e.get("channel"),
            }
    return None
