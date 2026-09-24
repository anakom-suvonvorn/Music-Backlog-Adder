"""Backend protocol + shared result shapes.

All backends normalize to the same dict shapes so the orchestration layer
(client.py) and the rest of the app don't care which auth method is active:
  - playlist:  {"playlistId": str, "title": str}
  - track:     {"videoId": str, "title": str|None, "artist": str|None}
  - search:    {"videoId": str, "title": str|None, "artist": str|None}
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable


class YTMusicNotConfigured(RuntimeError):
    pass


@runtime_checkable
class Backend(Protocol):
    name: str

    def is_ready(self) -> bool:
        """True if this backend has working credentials."""
        ...

    def search_song(self, query: str, artist: str | None = None) -> dict | None:
        """Return best {videoId,title,artist} match or None."""
        ...

    def list_library_playlists(self) -> list[dict]:
        """Return [{playlistId,title}] for the user's library."""
        ...

    def list_playlist_tracks(self, playlist_id: str) -> list[dict]:
        """Return [{videoId,title,artist}] for one playlist."""
        ...

    def add_playlist_items(self, playlist_id: str, video_ids: list[str]) -> bool:
        """Add tracks to a playlist; return True on success."""
        ...

    def rate_song(self, video_id: str) -> bool:
        """Like a track (→ YT Music 'Liked Music'); return True on success."""
        ...
