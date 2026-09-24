"""Unauthenticated YouTube Music search.

ytmusicapi can search YouTube Music without login, returning real YT Music *song*
tracks (the proper audio version) rather than yt-dlp's generic YouTube uploads or
the Data API's quota-heavy video search. So all backends use this for matching —
free, no cookies, no quota — and only use their auth for playlist read/add.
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
    """Return up to `n` YT Music song matches as [{videoId,title,artist}], best first."""
    yt = _client()
    q = f"{artist} {query}" if artist else query
    results = []
    for kwargs in ({"filter": "songs"}, {}):
        try:
            results = yt.search(q, limit=n, **kwargs)
        except Exception:
            results = []
        if results:
            break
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
        })
        if len(out) >= n:
            break
    return out


def search(query: str, artist: str | None = None) -> dict | None:
    """Return the best YT Music song match {videoId,title,artist} or None."""
    top = search_top(query, artist, n=5)
    return top[0] if top else None
