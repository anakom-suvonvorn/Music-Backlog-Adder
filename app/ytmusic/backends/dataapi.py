"""Official YouTube Data API v3 backend (durable OAuth).

Uses a refresh token (set up via scripts/setup_dataapi.py) that auto-renews, so
it never needs re-pasting. Trade-off is quota: default 10,000 units/day —
  search.list           = 100 units   (matching a song)
  playlistItems.insert  = 50 units    (adding a song)
  playlists.list        = 1 unit/page
  playlistItems.list    = 1 unit/page (dedup cache)
So search is the quota hog; adds are ~200/day. Fine for gradual sorting.
"""
from __future__ import annotations

import threading

from app import config
from app.ytmusic.backends.base import YTMusicNotConfigured


class QuotaExceeded(RuntimeError):
    pass


def is_transient_net_error(e: Exception) -> bool:
    """A dropped/stale connection (e.g. after the laptop sleeps) or a network blip —
    NOT an auth problem. Recoverable by rebuilding the connection and retrying."""
    import socket
    import ssl
    from http.client import RemoteDisconnected
    # ConnectionError covers ConnectionReset/Aborted/Refused + BrokenPipe; RemoteDisconnected
    # subclasses it too. TimeoutError == socket.timeout in modern Python.
    if isinstance(e, (ConnectionError, TimeoutError, ssl.SSLError,
                      socket.timeout, socket.gaierror, RemoteDisconnected)):
        return True
    m = (str(e) + " " + type(e).__name__).lower()
    needles = (
        "eof occurred", "ssl", "timed out", "timeout", "connection reset", "reset by peer",
        "connection aborted", "broken pipe", "remotedisconnected", "connection refused",
        "getaddrinfo", "temporarily unavailable", "bad handshake", "forcibly closed",
        "connectionerror", "connectionreset", "transport", "server disconnected",
        "10054", "10053", "10060",
    )
    return any(n in m for n in needles)


class DataApiBackend:
    name = "oauth"

    def __init__(self):
        self._yt = None
        self._creds = None
        self._mine = threading.local()  # .http: each thread's own connection, see _http

    # --- lifecycle --------------------------------------------------------
    def _service(self):
        if self._yt is not None:
            return self._yt
        if not config.DATAAPI_TOKEN_PATH.exists():
            raise YTMusicNotConfigured(
                "No dataapi_token.json — run scripts/setup_dataapi.py."
            )
        import json

        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        info = json.loads(config.DATAAPI_TOKEN_PATH.read_text(encoding="utf-8"))
        self._creds = Credentials.from_authorized_user_info(info, info.get("scopes"))
        self._yt = build("youtube", "v3", credentials=self._creds, cache_discovery=False)
        return self._yt

    def _http(self):
        """This thread's own connection. Google's library (httplib2) can't be used by two threads at
        once: that crashed the whole app, without a trace in its log (B44)."""
        if getattr(self._mine, "http", None) is None:
            from google_auth_httplib2 import AuthorizedHttp
            from googleapiclient.http import build_http
            self._mine.http = AuthorizedHttp(self._creds, http=build_http())
        return self._mine.http

    def is_ready(self) -> bool:
        return config.DATAAPI_TOKEN_PATH.exists()

    def _do(self, build_request):
        """Execute an API request, rebuilding the (possibly stale, e.g. post-sleep)
        connection and retrying ONCE on a transient network/SSL error. `build_request`
        takes the service and returns the request to .execute()."""
        for attempt in (0, 1):
            yt = self._service()
            try:
                return build_request(yt).execute(http=self._http())
            except Exception as e:
                if attempt == 0 and is_transient_net_error(e):
                    self._mine.http = None  # drop the dead connection; _http() opens a new one
                    continue
                raise

    def health_check(self) -> bool:
        """Make a tiny real call (1 quota unit) that forces an OAuth token refresh, so
        an expired/revoked token surfaces as an error instead of a false 'connected'.
        Self-heals a stale connection via _do's retry."""
        self._do(lambda yt: yt.playlists().list(part="id", mine=True, maxResults=1))
        return True

    @staticmethod
    def _is_quota(e) -> bool:
        return "quotaExceeded" in str(e) or "dailyLimitExceeded" in str(e)

    # --- ops --------------------------------------------------------------
    def list_library_playlists(self) -> list[dict]:
        out, token = [], None
        while True:
            resp = self._do(lambda yt, t=token: yt.playlists().list(
                part="snippet,contentDetails", mine=True, maxResults=50, pageToken=t))
            for item in resp.get("items", []):
                out.append({
                    "playlistId": item["id"],
                    "title": item.get("snippet", {}).get("title", "(untitled)"),
                    "itemCount": item.get("contentDetails", {}).get("itemCount"),
                })
            token = resp.get("nextPageToken")
            if not token:
                break
        return out

    def list_playlist_tracks(self, playlist_id: str, on_progress=None) -> list[dict]:
        out, token = [], None
        while True:
            resp = self._do(lambda yt, t=token: yt.playlistItems().list(
                part="snippet,contentDetails", playlistId=playlist_id,
                maxResults=50, pageToken=t))
            for item in resp.get("items", []):
                vid = item.get("contentDetails", {}).get("videoId")
                if not vid:
                    continue
                sn = item.get("snippet", {})
                out.append({"videoId": vid, "title": sn.get("title"),
                            "artist": sn.get("videoOwnerChannelTitle")})
            if on_progress:
                on_progress(len(out))
            token = resp.get("nextPageToken")
            if not token:
                break
        return out

    def add_playlist_items(self, playlist_id: str, video_ids: list[str]) -> bool:
        """Raises on failure (rather than returning False) so the review page can say WHY
        an add failed: quota, expired login, network, a removed video..."""
        for vid in video_ids:
            body = {"snippet": {"playlistId": playlist_id,
                                "resourceId": {"kind": "youtube#video", "videoId": vid}}}
            try:
                self._do(lambda yt, b=body: yt.playlistItems().insert(part="snippet", body=b))
            except Exception as e:
                if self._is_quota(e):
                    raise QuotaExceeded(str(e))
                raise
        return True

    def get_ratings(self, video_ids: list[str]) -> dict[str, str]:
        """{videoId: 'like'|'dislike'|'none'} for the signed-in user. Read-only, 1 quota
        unit per call, up to 50 ids per call."""
        out: dict[str, str] = {}
        for i in range(0, len(video_ids), 50):
            ids = ",".join(video_ids[i:i + 50])
            resp = self._do(lambda yt, q=ids: yt.videos().getRating(id=q))
            for item in resp.get("items", []):
                out[item.get("videoId")] = item.get("rating") or "none"
        return out

    def rate_song(self, video_id: str) -> bool:
        """Like a track (rating='like'), which is what puts it in YT Music's auto
        'Liked Music' playlist — same as tapping the thumb. `videos.rate` returns 204
        (no body), so success = no exception. Needs the youtube scope (already granted;
        same one add_playlist_items uses). ~50 quota units."""
        try:
            self._do(lambda yt: yt.videos().rate(id=video_id, rating="like"))
        except Exception as e:
            if self._is_quota(e):
                raise QuotaExceeded(str(e))
            raise
        return True
