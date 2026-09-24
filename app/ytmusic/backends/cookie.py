"""Cookie backend: unofficial ytmusicapi using browser cookies.

No quota limits and full search/library access, but the session expires when
Google rotates the (required) SIDTS cookies, so it needs periodic re-capture.
The cookie material comes from a provider:
  - manual: browser_auth.json written by scripts/setup_ytmusic.py
  - auto:   a Playwright persistent profile (best-effort; see auto_cookie.py)
"""
from __future__ import annotations

from app import config
from app.ytmusic.backends.base import Backend, YTMusicNotConfigured


class CookieBackend:
    name = "cookie"

    def __init__(self, auth_source=None):
        # auth_source: path (str) or a dict of headers. Defaults to the manual file.
        self._auth_source = auth_source or str(config.YTMUSIC_AUTH_PATH)
        self._client = None

    # --- lifecycle --------------------------------------------------------
    def _get(self):
        if self._client is not None:
            return self._client
        try:
            from ytmusicapi import YTMusic
        except Exception as e:  # pragma: no cover
            raise YTMusicNotConfigured(f"ytmusicapi not installed: {e}")
        if isinstance(self._auth_source, str) and not config.YTMUSIC_AUTH_PATH.exists():
            raise YTMusicNotConfigured("No browser_auth.json (run scripts/setup_ytmusic.py).")
        self._client = YTMusic(self._auth_source)
        return self._client

    def is_ready(self) -> bool:
        if isinstance(self._auth_source, dict):
            return True
        return config.YTMUSIC_AUTH_PATH.exists()

    # --- ops --------------------------------------------------------------
    def search_song(self, query: str, artist: str | None = None) -> dict | None:
        yt = self._get()
        q = f"{artist} {query}" if artist else query
        results = []
        for kwargs in ({"filter": "songs"}, {}):
            try:
                results = yt.search(q, limit=5, **kwargs)
            except Exception:
                results = []
            if results:
                break
        for r in results:
            vid = r.get("videoId")
            if vid:
                artists = r.get("artists") or []
                return {
                    "videoId": vid,
                    "title": r.get("title"),
                    "artist": ", ".join(a.get("name", "") for a in artists) or None,
                }
        return None

    def list_library_playlists(self) -> list[dict]:
        yt = self._get()
        out = []
        for pl in yt.get_library_playlists(limit=200):
            pid = pl.get("playlistId")
            if pid:
                count = pl.get("count")
                try:
                    count = int(str(count).replace(",", "")) if count is not None else None
                except (TypeError, ValueError):
                    count = None
                out.append({"playlistId": pid, "title": pl.get("title", "(untitled)"),
                            "itemCount": count})
        return out

    def list_playlist_tracks(self, playlist_id: str, on_progress=None) -> list[dict]:
        yt = self._get()
        data = yt.get_playlist(playlist_id, limit=None)
        tracks = data.get("tracks", []) if data else []
        out = []
        for t in tracks:
            vid = t.get("videoId")
            if not vid:
                continue
            artists = t.get("artists") or []
            out.append({
                "videoId": vid,
                "title": t.get("title"),
                "artist": ", ".join(a.get("name", "") for a in artists) or None,
            })
        if on_progress:
            on_progress(len(out))
        return out

    def add_playlist_items(self, playlist_id: str, video_ids: list[str]) -> bool:
        yt = self._get()
        try:
            return bool(yt.add_playlist_items(playlist_id, video_ids))
        except Exception:
            return False

    def rate_song(self, video_id: str) -> bool:
        """Like a track via ytmusicapi (LIKE rating → 'Liked Music')."""
        yt = self._get()
        yt.rate_song(video_id, "LIKE")
        return True


_: Backend = CookieBackend()  # structural type check
