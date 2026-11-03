"""Hybrid backend: free YT Music search + durable Data API for playlists/adds.

Best of both: matching songs uses unauthenticated YouTube Music search (free, no
cookies, no quota, and returns the proper YT Music *song* version), while playlist
reads/dedup/adds use the durable OAuth Data API. Recommended durable mode — only
adds consume meaningful quota (~200/day).
"""
from __future__ import annotations

from app.ytmusic import ytmusic_search
from app.ytmusic.backends.dataapi import DataApiBackend


class HybridBackend:
    name = "hybrid"

    def __init__(self):
        self._data = DataApiBackend()

    def is_ready(self) -> bool:
        return self._data.is_ready()

    def health_check(self) -> bool:
        return self._data.health_check()

    def search_song(self, query: str, artist: str | None = None) -> dict | None:
        return ytmusic_search.search(query, artist)

    def list_library_playlists(self) -> list[dict]:
        return self._data.list_library_playlists()

    def list_playlist_tracks(self, playlist_id: str, on_progress=None) -> list[dict]:
        return self._data.list_playlist_tracks(playlist_id, on_progress)

    def add_playlist_items(self, playlist_id: str, video_ids: list[str]) -> bool:
        return self._data.add_playlist_items(playlist_id, video_ids)

    def rate_song(self, video_id: str) -> bool:
        return self._data.rate_song(video_id)

    def get_ratings(self, video_ids: list[str]) -> dict[str, str]:
        return self._data.get_ratings(video_ids)
