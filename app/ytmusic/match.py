"""Match resolved songs to YouTube Music tracks and flag duplicates.

For each resolved song without a videoId: search YT Music, store the videoId/
url, then check the playlist cache — if it's already in a selected playlist,
record an `already_present` SongPlaylist so the review UI can show "you already
have this" instead of offering it again.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Playlist, PlaylistTrackCache, Song, SongPlaylist
from app.ytmusic import client


def _llm_assisted_search(s: Session, song: Song) -> dict | None:
    """When a plain search fails, ask the LLM (if enabled) to turn the messy text
    into a clean query, then re-search. No-op in pure_only mode."""
    from app.llm.resolver import llm_resolve

    cleaned = llm_resolve(s, "clean_query", {"text": song.title or ""}, difficulty=0.6)
    if not cleaned or not cleaned.get("query"):
        return None
    res = client.search_song(cleaned["query"], cleaned.get("artist") or song.artist)
    if res and cleaned.get("artist") and not song.artist:
        song.artist = cleaned["artist"]
    if res:
        song.resolution_method = (song.resolution_method or "") + "+llm"
    return res


def match_song(s: Session, song: Song) -> bool:
    """Resolve a song to a YT Music videoId + dedup check. Returns True on match."""
    if song.ytmusic_video_id:
        result = {"videoId": song.ytmusic_video_id}
    else:
        result = client.search_song(song.title or "", song.artist)
        if not result:
            result = _llm_assisted_search(s, song)  # escalate garbled/obscure text
        if not result:
            return False
        song.ytmusic_video_id = result["videoId"]
        song.ytmusic_url = f"https://music.youtube.com/watch?v={result['videoId']}"
        if result.get("artist") and not song.artist:
            song.artist = result["artist"]

    for pl in client.playlists_containing_song(s, song):
        exists = s.scalar(
            select(SongPlaylist).where(
                SongPlaylist.song_id == song.id, SongPlaylist.playlist_id == pl.id
            )
        )
        if not exists:
            s.add(SongPlaylist(song_id=song.id, playlist_id=pl.id, status="already_present"))
    return True


def recheck_duplicates(s: Session) -> int:
    """Flag every already-matched song that's now in a selected playlist's cache —
    matched by exact videoId OR by normalized title+artist (so a different upload of
    the same song still counts). Needed because matching can happen before playlists
    are selected/cached. Returns the number of new already_present rows created.

    Idempotent: skips songs/playlists that already have any SongPlaylist row.
    """
    existing = {
        (sp.song_id, sp.playlist_id) for sp in s.scalars(select(SongPlaylist)).all()
    }
    created = 0

    def flag(song_id, playlist_id):
        nonlocal created
        if (song_id, playlist_id) in existing:
            return
        s.add(SongPlaylist(song_id=song_id, playlist_id=playlist_id,
                           status="already_present"))
        existing.add((song_id, playlist_id))
        created += 1

    # 1) exact videoId matches
    for song_id, playlist_id in s.execute(
        select(Song.id, PlaylistTrackCache.playlist_id)
        .join(PlaylistTrackCache, PlaylistTrackCache.video_id == Song.ytmusic_video_id)
        .join(Playlist, Playlist.id == PlaylistTrackCache.playlist_id)
        .where(Song.ytmusic_video_id.is_not(None), Playlist.is_selected.is_(True))
    ).all():
        flag(song_id, playlist_id)

    # 2) normalized title+artist matches (different upload of the same song) — opt-in
    from app.db.session import get_setting
    if (get_setting(s, "dedup_match_mode", "videoid") or "videoid") != "videoid_name":
        return created
    name_idx: dict[str, set[int]] = {}
    for key, pid in s.execute(
        select(PlaylistTrackCache.norm_key, PlaylistTrackCache.playlist_id)
        .join(Playlist, Playlist.id == PlaylistTrackCache.playlist_id)
        .where(Playlist.is_selected.is_(True), PlaylistTrackCache.norm_key.is_not(None))
    ).all():
        name_idx.setdefault(key, set()).add(pid)
    for song in s.scalars(select(Song).where(Song.ytmusic_video_id.is_not(None))).all():
        key = client.norm_key_for(song.title, song.artist)
        if not key or key.endswith("|"):
            continue
        for pid in name_idx.get(key, ()):
            flag(song.id, pid)
    return created


_DECIDED = ("added", "auto_added", "rejected", "confirmed")


def rematch_undecided(s: Session) -> int:
    """Clear the matched videoId of every still-undecided song so the worker
    re-matches it with the (improved) YT Music search. Songs you've already added
    keep their videoId untouched. Stale 'already_present' rows are dropped so dedup
    re-evaluates against the new videoId. Returns how many were queued."""
    from sqlalchemy import exists

    decided = exists().where(
        (SongPlaylist.song_id == Song.id) & (SongPlaylist.status.in_(_DECIDED))
    )
    songs = s.scalars(
        select(Song).where(
            Song.status.in_(["resolved", "unmatched"]),
            ~decided,
        )
    ).all()
    n = 0
    for song in songs:
        for sp in list(song.playlists):
            if sp.status == "already_present":
                s.delete(sp)
        song.status = "resolved"          # revive parked 'unmatched' ones
        song.ytmusic_video_id = None
        song.ytmusic_url = None
        n += 1
        if n % 100 == 0:
            s.commit()
    s.commit()
    return n


def retry_unmatched(s: Session) -> int:
    """Revive only the songs that previously failed to match (status 'unmatched')
    so the worker tries them again. Successfully-matched songs are untouched.
    Newly-resolved songs are already picked up automatically."""
    songs = s.scalars(select(Song).where(Song.status == "unmatched")).all()
    for song in songs:
        song.status = "resolved"
        song.ytmusic_video_id = None
        song.ytmusic_url = None
    return len(songs)


def match_pending(s: Session, limit: int = 100) -> dict[str, int]:
    songs = s.scalars(
        select(Song).where(
            Song.status == "resolved", Song.ytmusic_video_id.is_(None)
        ).limit(limit)
    ).all()
    counts = {"matched": 0, "unmatched": 0}
    for song in songs:
        ok = match_song(s, song)
        if not ok:
            # No YT Music match found — park it so it isn't retried forever and
            # doesn't show up half-ready in review. The Re-match button revives it.
            song.status = "unmatched"
        counts["matched" if ok else "unmatched"] += 1
        s.commit()  # release the write lock between songs (avoids web-request 500s)
    return counts
