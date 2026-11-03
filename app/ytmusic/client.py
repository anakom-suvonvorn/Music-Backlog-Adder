"""YouTube Music orchestration over a pluggable backend.

Picks the active backend from the `ytm_auth_mode` setting and exposes the same
DB-aware helpers the rest of the app already uses (search, sync playlists,
refresh cache, dedup, add, bootstrap). Swapping auth methods is a setting change;
nothing else in the app needs to know which one is active.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Playlist, PlaylistTrackCache, SuggestionStat
from app.db.session import get_session, get_setting
from app.ytmusic.backends.base import Backend, YTMusicNotConfigured

_backend: Backend | None = None
_backend_mode: str | None = None


def _read_mode() -> str:
    with get_session() as s:
        return get_setting(s, "ytm_auth_mode", "cookie_manual") or "cookie_manual"


def _make_backend(mode: str) -> Backend:
    if mode == "oauth":
        from app.ytmusic.backends.dataapi import DataApiBackend
        return DataApiBackend()
    if mode == "hybrid":
        from app.ytmusic.backends.hybrid import HybridBackend
        return HybridBackend()
    if mode == "cookie_auto":
        from app.ytmusic.backends.auto_cookie import make_auto_cookie_backend
        return make_auto_cookie_backend()
    # default
    from app.ytmusic.backends.cookie import CookieBackend
    return CookieBackend()


def get_backend() -> Backend:
    """Return the active backend, rebuilding it if the mode setting changed."""
    global _backend, _backend_mode
    mode = _read_mode()
    if _backend is None or _backend_mode != mode:
        _backend = _make_backend(mode)
        _backend_mode = mode
    return _backend


def reset_client() -> None:
    """Drop the cached backend so new auth/mode is picked up."""
    global _backend, _backend_mode
    _backend = None
    _backend_mode = None
    clear_health()


def is_configured() -> bool:
    try:
        return get_backend().is_ready()
    except Exception:
        return False


# Real connection health (validates the token/cookies with a tiny live call), cached
# briefly so the Setup page doesn't make an API call on every load.
import time as _time

_health: dict = {"ts": 0.0, "ok": None, "detail": ""}


def clear_health() -> None:
    _health.update(ts=0.0, ok=None, detail="")


def _classify_error(e: Exception) -> str:
    m = (str(e) + " " + type(e).__name__).lower()
    if "invalid_grant" in m or "expired or revoked" in m or "refresherror" in m:
        return "auth"
    if "no dataapi_token" in m or "no browser_auth" in m or "notconfigured" in m:
        return "unconfigured"
    from app.ytmusic.backends.dataapi import is_transient_net_error
    if is_transient_net_error(e):
        return "network"
    return "other"


def _probe_health() -> dict:
    """{ok, detail, transient}. `transient` = a network/SSL blip (e.g. laptop slept),
    NOT an auth problem — so the UI should NOT push a reconnect for it."""
    try:
        be = get_backend()
        if not be.is_ready():
            return {"ok": False, "detail": "Not configured.", "transient": False}
        hc = getattr(be, "health_check", None)
        if hc is None:
            return {"ok": True, "detail": "Connected.", "transient": False}
        hc()  # tiny live call (self-heals a stale connection); raises if truly dead
        return {"ok": True, "detail": "Connected.", "transient": False}
    except Exception as e:
        kind = _classify_error(e)
        if kind == "auth":
            return {"ok": False, "detail": "Login expired — reconnect.", "transient": False}
        if kind == "unconfigured":
            return {"ok": False, "detail": "Not configured.", "transient": False}
        if kind == "network":
            return {"ok": False, "transient": True,
                    "detail": "Couldn't reach YouTube right now (network/connection) — your "
                              "login is fine, it recovers on its own."}
        return {"ok": False, "detail": f"Error: {str(e)[:120]}", "transient": False}


def connection_health(force: bool = False, ttl: float = 60.0) -> dict:
    """{ok, detail, transient} for the active backend, validated by a real call.
    Successful checks are cached `ttl`s; failures are NOT cached, so once the network
    recovers the very next check reflects it."""
    now = _time.time()
    if not force and _health["ok"] is True and (now - _health["ts"]) < ttl:
        return {"ok": True, "detail": _health["detail"], "transient": False}
    res = _probe_health()
    _health.update(ts=now, ok=res["ok"], detail=res["detail"])
    return res


def backend_status() -> dict:
    """Readiness of each auth mode (for the Setup page)."""
    from app import config
    return {
        "active": _read_mode(),
        "modes": {
            "cookie_manual": config.YTMUSIC_AUTH_PATH.exists(),
            "cookie_auto": config.AUTO_COOKIE_PROFILE.exists(),
            "oauth": config.DATAAPI_TOKEN_PATH.exists(),
            "hybrid": config.DATAAPI_TOKEN_PATH.exists(),
        },
    }


# --- Search ---------------------------------------------------------------

def search_song(query: str, artist: str | None = None) -> dict | None:
    return get_backend().search_song(query, artist)


def search_top(query: str, artist: str | None = None, n: int = 5) -> list[dict]:
    """Top-N YT Music song matches (for the manual live-search picker). Uses the shared
    unauthenticated search so it works regardless of the active backend/auth."""
    from app.ytmusic import ytmusic_search
    try:
        return ytmusic_search.search_top(query, artist, n)
    except Exception:
        return []


def youtube_search_top(query: str, artist: str | None = None, n: int = 5) -> list[dict]:
    """Top-N REGULAR YouTube results (via yt-dlp) for songs that have no YouTube Music
    version. Returns [{videoId,title,artist(channel),source:'youtube'}]. A YT Music
    playlist can hold regular YouTube videos, so these are addable too."""
    try:
        from yt_dlp import YoutubeDL
    except Exception:
        return []
    q = f"{artist} {query}" if artist else query
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True,
            "skip_download": True, "noplaylist": True}
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{n}:{q}", download=False)
    except Exception:
        return []
    out = []
    for e in (info.get("entries") or []):
        vid = e.get("id")
        if not vid:
            continue
        out.append({"videoId": vid, "title": e.get("title"),
                    "artist": e.get("uploader") or e.get("channel"),
                    "source": "youtube"})
    return out


# --- Playlists + cache ----------------------------------------------------

def sync_library_playlists(s: Session) -> int:
    """Upsert the user's library playlists into the DB. Returns count."""
    playlists = get_backend().list_library_playlists()
    existing = {p.ytmusic_playlist_id: p for p in s.scalars(select(Playlist)).all()}
    n = 0
    for pl in playlists:
        pid = pl["playlistId"]
        if pid in existing:
            existing[pid].name = pl["title"]
            existing[pid].total_tracks = pl.get("itemCount")
        else:
            s.add(Playlist(ytmusic_playlist_id=pid, name=pl["title"],
                           is_selected=False, total_tracks=pl.get("itemCount")))
        n += 1
    return n


def refresh_playlist_cache(s: Session, playlist: Playlist, on_progress=None) -> int:
    """Pull all tracks of a playlist into PlaylistTrackCache. Returns count."""
    tracks = get_backend().list_playlist_tracks(playlist.ytmusic_playlist_id, on_progress)
    for row in s.scalars(
        select(PlaylistTrackCache).where(PlaylistTrackCache.playlist_id == playlist.id)
    ).all():
        s.delete(row)
    # Execute the deletes BEFORE inserting, otherwise SQLAlchemy flushes the new
    # inserts first and they collide with the old rows on the unique constraint.
    s.flush()
    n = 0
    seen: set[str] = set()
    for t in tracks:
        vid = t["videoId"]
        if vid in seen:
            continue  # a video can appear twice in a playlist; cache it once
        seen.add(vid)
        s.add(PlaylistTrackCache(
            playlist_id=playlist.id, video_id=vid,
            title=t.get("title"), artist=t.get("artist"),
            norm_key=norm_key_for(t.get("title"), t.get("artist")),
        ))
        n += 1
    playlist.track_cache_updated_at = datetime.now(timezone.utc)
    return n


def playlists_containing(s: Session, video_id: str) -> list[Playlist]:
    """Selected playlists that already contain this video (the 'already have')."""
    rows = s.execute(
        select(Playlist)
        .join(PlaylistTrackCache, PlaylistTrackCache.playlist_id == Playlist.id)
        .where(PlaylistTrackCache.video_id == video_id, Playlist.is_selected.is_(True))
    ).all()
    return [r[0] for r in rows]


def _norm(text: str | None) -> str:
    """Lowercase, drop non-alphanumeric (keep spaces), collapse whitespace."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", (text or "").lower())).strip()


def norm_key_for(title: str | None, artist: str | None) -> str | None:
    """The dedup key: '<norm title>|<norm primary artist>'. None if title missing."""
    nt = _norm(title)
    if not nt:
        return None
    # Use only the first artist (before a comma/&/feat) so "TUYU" matches "TUYU, x".
    first_artist = re.split(r"[,&]| feat| ft", (artist or ""), maxsplit=1)[0]
    return f"{nt}|{_norm(first_artist)}"


def playlists_containing_song(s: Session, song) -> list[Playlist]:
    """Selected playlists that already contain this song. Always matches by exact
    videoId; ALSO matches by normalized title+artist when the `dedup_match_mode`
    setting is 'videoid_name' (so a different upload of the same song still counts as
    'already have'). Name matching requires both title and artist to be present."""
    found: dict[int, Playlist] = {}
    if song.ytmusic_video_id:
        for pl in playlists_containing(s, song.ytmusic_video_id):
            found[pl.id] = pl
    mode = get_setting(s, "dedup_match_mode", "videoid") or "videoid"
    key = norm_key_for(song.title, song.artist)
    # only trust the name match when enabled AND we have an artist (avoids big-playlist
    # false positives on a bare common title)
    if mode == "videoid_name" and key and not key.endswith("|"):
        rows = s.execute(
            select(Playlist)
            .join(PlaylistTrackCache, PlaylistTrackCache.playlist_id == Playlist.id)
            .where(PlaylistTrackCache.norm_key == key, Playlist.is_selected.is_(True))
        ).all()
        for (pl,) in rows:
            found.setdefault(pl.id, pl)
    return list(found.values())


# --- Add ------------------------------------------------------------------

def add_to_playlist(playlist: Playlist, video_id: str) -> bool:
    return get_backend().add_playlist_items(playlist.ytmusic_playlist_id, [video_id])


def like_song(video_id: str) -> bool:
    """Like a track → YT Music's auto 'Liked Music' playlist. Raises if the active
    backend can't rate (older cookie modes may not); callers treat that as failure."""
    fn = getattr(get_backend(), "rate_song", None)
    if fn is None:
        raise RuntimeError("This YouTube Music mode can't 'like' songs.")
    ok = bool(fn(video_id))
    if ok:
        _rating_cache[video_id] = (_time.time(), "like")
    return ok


# Ratings barely change and this is hit on every review page, so remember them briefly.
_rating_cache: dict[str, tuple[float, str]] = {}
_RATING_TTL = 600.0


def get_ratings(video_ids: list[str]) -> dict[str, str]:
    """{videoId: rating} from YouTube, cached. Missing ids mean "unknown" (cookie modes
    can't tell, or the call failed), which must never read as liked or not liked. Makes a
    network call on a cache miss, so never call this from a page render (B17)."""
    ids = [v for v in dict.fromkeys(video_ids) if v]
    now = _time.time()
    out = {v: _rating_cache[v][1] for v in ids
           if v in _rating_cache and now - _rating_cache[v][0] < _RATING_TTL}
    missing = [v for v in ids if v not in out]
    if not missing:
        return out
    try:
        fn = getattr(get_backend(), "get_ratings", None)
        fresh = fn(missing) if fn else {}
    except Exception:
        return out
    for v, r in fresh.items():
        _rating_cache[v] = (now, r)
        out[v] = r
    return out


def describe_add_error(e: Exception) -> str:
    """Short human reason for a failed add/like, shown on the review page."""
    if "QuotaExceeded" in type(e).__name__ or "quotaExceeded" in str(e):
        return "YouTube's daily API quota is used up (resets at midnight Pacific)"
    kind = _classify_error(e)
    if kind == "auth":
        return "YouTube Music login expired, reconnect in Setup"
    if kind == "unconfigured":
        return "YouTube Music isn't connected"
    if kind == "network":
        return "couldn't reach YouTube (network problem), try again"
    return f"YouTube refused it: {str(e)[:140]}"


# --- Suggestion bootstrap -------------------------------------------------

def bootstrap_suggestions(s: Session) -> int:
    """Mine artist -> playlist stats from existing (cached) playlist contents so
    the suggester ranks sensibly before any in-app adds. Idempotent: writes the
    baseline into `bootstrap_count` (separate from live add/reject), upserting one
    row per (feature, playlist) so it never collides with or clobbers learned data."""
    selected = s.scalars(select(Playlist).where(Playlist.is_selected.is_(True))).all()
    counts: dict[tuple[str, str, int], int] = {}
    for pl in selected:
        tracks = s.scalars(
            select(PlaylistTrackCache).where(PlaylistTrackCache.playlist_id == pl.id)
        ).all()
        for t in tracks:
            if not t.artist:
                continue
            for artist in [a.strip() for a in t.artist.split(",") if a.strip()]:
                key = ("artist", artist.lower(), pl.id)
                counts[key] = counts.get(key, 0) + 1

    # Reset all baselines (so de-selecting a playlist / removed tracks shrink it),
    # then set from the freshly computed counts. Live add/reject are untouched.
    for row in s.scalars(select(SuggestionStat).where(SuggestionStat.bootstrap_count > 0)).all():
        row.bootstrap_count = 0
    s.flush()

    for (ftype, fval, pid), c in counts.items():
        stat = s.scalar(select(SuggestionStat).where(
            SuggestionStat.feature_type == ftype,
            SuggestionStat.feature_value == fval,
            SuggestionStat.playlist_id == pid,
        ))
        if stat:
            stat.bootstrap_count = c
        else:
            s.add(SuggestionStat(feature_type=ftype, feature_value=fval,
                                 playlist_id=pid, bootstrap_count=c))
    return len(counts)


# Backwards-compat alias (older code referenced get_client()).
def get_client():
    return get_backend()
