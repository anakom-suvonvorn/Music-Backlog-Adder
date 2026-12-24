"""Unauthenticated YouTube Music search.

ytmusicapi can search YouTube Music without login, returning real YT Music *song*
tracks (the proper audio version) rather than yt-dlp's generic YouTube uploads or
the Data API's quota-heavy video search. So everything searches through here, whatever the login
method is: free, no cookies, no quota. The backends are only for playlists, adding and liking.

A search that BROKE raises. It used to look like "nothing found", which parked songs as not on
YouTube Music when only the connection was gone (B43).
"""
from __future__ import annotations

import threading

_yt = None
_lock = threading.Lock()


def _client():
    global _yt
    if _yt is None:
        with _lock:
            if _yt is None:
                from ytmusicapi import YTMusic
                _yt = YTMusic()
    return _yt


def search_top(query: str, artist: str | None = None, n: int = 5) -> list[dict]:
    """Up to `n` matches as [{videoId,title,artist,seconds}], best first: songs, or anything
    playable if there is no such song."""
    yt = _client()
    q = f"{artist} {query}" if artist else query
    results, broke = [], None
    for kwargs in ({"filter": "songs"}, {}):
        try:
            results = yt.search(q, limit=n, **kwargs)
        except Exception as e:
            results, broke = [], e
        if results:
            break
    if broke and not results:
        raise broke
    out, seen = [], set()
    for r in results:
        vid = r.get("videoId")
        if not vid or vid in seen:
            continue
        seen.add(vid)
        artists = r.get("artists") or []
        out.append({
            "videoId": vid,
            "title": r.get("title"),
            "artist": ", ".join(a.get("name", "") for a in artists) or None,
            "seconds": r.get("duration_seconds"),
        })
        if len(out) >= n:
            break
    return out


def youtube_top(query: str, artist: str | None = None, n: int = 5) -> list[dict]:
    """The same from REGULAR YouTube (yt-dlp), for songs without a YouTube Music version; `artist`
    is the channel. A YouTube Music playlist can hold these too."""
    from yt_dlp import YoutubeDL
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "noplaylist": True}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{n}:{f'{artist} {query}' if artist else query}", download=False)
    return [{"videoId": e["id"], "title": e.get("title"), "artist": e.get("uploader") or e.get("channel"),
             "seconds": e.get("duration"), "source": "youtube"}
            for e in (info.get("entries") or []) if e.get("id")]
