"""Service layer for the review loop: building the review card and applying
user actions (add / reject / bin / note / manual-resolve). Keeps route handlers
thin and keeps all state transitions in one place.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import suggest
from app.db.session import get_setting
from app.db.models import (
    AddHistory,
    Bin,
    Link,
    LinkSong,
    Playlist,
    PlaylistTrackCache,
    RejectionTag,
    Song,
    SongPlaylist,
    SongRejectionTag,
)
from app.ytmusic import client


def _now():
    return datetime.now(timezone.utc)


def embed_for_link(link: Link) -> dict:
    """How the UI should embed/preview the source."""
    if link.kind in ("yt_video", "yt_shorts", "yt_music") and link.canonical_url:
        vid = link.canonical_url.split("v=")[-1]
        return {"type": "youtube", "video_id": vid, "url": link.canonical_url}
    if link.kind in ("ig_reel", "ig_post"):
        return {"type": "instagram", "url": link.canonical_url}
    if link.kind == "spotify":
        return {"type": "spotify", "url": link.canonical_url}
    return {"type": "text", "text": link.text_key or link.canonical_url}


def build_card(s: Session, link: Link) -> dict:
    """Everything the review screen needs for one link."""
    meta = json.loads(link.metadata_json) if link.metadata_json else {}
    # Only show fully-matched (playable/addable) songs — not ones still waiting on a
    # YouTube Music match, so "No YouTube Music match yet" cards don't appear.
    # Show every matched, still-resolved song (already-in songs are shown WITH their
    # playlists marked so you can confirm-to-clear). In "skip" mode the user doesn't
    # want already-in songs shown at all, so drop those.
    behavior = get_setting(s, "already_in_behavior", "confirm") or "confirm"
    songs = [ls.song for ls in link.link_songs
             if ls.song.status == "resolved" and ls.song.ytmusic_video_id]
    if behavior == "skip":
        songs = [sg for sg in songs
                 if not any(sp.status == "already_present" for sp in sg.playlists)]
    has_variants = any(sg.role == "original" for sg in songs)
    # Show detected versions first, then their originals.
    songs.sort(key=lambda sg: 0 if sg.role == "detected" else 1)

    songs_out = []
    for song in songs:
        already_ids = {
            sp.playlist_id for sp in song.playlists if sp.status == "already_present"
        }
        # Addable checkboxes = ranked selected playlists MINUS the ones it's already in.
        ranked = [(pl, sc) for pl, sc in suggest.rank_playlists(s, song)
                  if pl.id not in already_ids]
        if song.role == "original":
            role_label = "⭐ Original version"
        elif has_variants:
            role_label = "🎬 Version from the video (remix/cover)"
        else:
            role_label = "Detected"
        songs_out.append(
            {
                "song": song,
                "role_label": role_label,
                "ranked_playlists": ranked,
                "already_present": [s.get(Playlist, pid) for pid in already_ids],
                "yt_embed_id": song.ytmusic_video_id,
            }
        )
    sources = sorted({m.source_file.name for m in link.mentions})
    open_bins = {
        b.kind for b in s.scalars(
            select(Bin).where(Bin.link_id == link.id, Bin.status == "open")
        ).all()
    }
    return {
        "link": link,
        "embed": embed_for_link(link),
        "meta": meta,
        "songs": songs_out,
        "has_variants": has_variants,
        "bins": open_bins,
        "sources": sources,
        "times_mentioned": link.times_mentioned,
        "user_note": link.user_note,
    }


def add_song_to_playlists(
    s: Session, song_id: int, playlist_ids: list[int], *, mode: str = "manual"
) -> dict:
    """Add the song to the given playlists, then mark it done.

    Playlists it's already in (status 'already_present') are not re-added; they're
    flipped to 'confirmed' so the song counts as decided and leaves the review
    queue. Submitting with no new playlists is therefore a valid "I'm happy where
    it already is" confirmation.
    """
    song = s.get(Song, song_id)
    if not song:
        return {"ok": False, "error": "song not found"}
    results = {}
    # Compute already-in via query (not the relationship) and flush first — the session
    # is autoflush=False, so a just-created 'already_present' row (e.g. from matching a
    # manual pick moments ago) wouldn't otherwise be visible. This prevents both a
    # duplicate-insert crash and re-adding a song that's already in the playlist.
    s.flush()
    already_ids = {
        pid for (pid,) in s.execute(
            select(SongPlaylist.playlist_id).where(
                SongPlaylist.song_id == song_id,
                SongPlaylist.status == "already_present")).all()
    }
    configured = client.is_configured()
    added: list[int] = []
    failed: list[int] = []
    for pid in playlist_ids:
        if pid in already_ids:
            continue  # already there; handled by the confirm pass below
        pl = s.get(Playlist, pid)
        if not pl:
            continue
        # A real add REQUIRES a videoId AND a working YT Music connection that actually
        # accepts it. If it doesn't truly land in the playlist, DON'T record it — that
        # was the phantom-add bug (marked 'added' + decided while not really in YT).
        ok = False
        if song.ytmusic_video_id and configured:
            try:
                ok = bool(client.add_to_playlist(pl, song.ytmusic_video_id))
            except Exception:
                ok = False
        if not ok:
            failed.append(pid)
            continue

        # Success — record it and keep the local dedup cache in sync (only now that we
        # KNOW it's really in the playlist).
        exists_c = s.scalar(select(PlaylistTrackCache).where(
            PlaylistTrackCache.playlist_id == pid,
            PlaylistTrackCache.video_id == song.ytmusic_video_id))
        if not exists_c:
            s.add(PlaylistTrackCache(
                playlist_id=pid, video_id=song.ytmusic_video_id,
                title=song.title, artist=song.artist,
                norm_key=client.norm_key_for(song.title, song.artist)))
        sp = s.scalar(select(SongPlaylist).where(
            SongPlaylist.song_id == song_id, SongPlaylist.playlist_id == pid))
        status = "auto_added" if mode == "auto" else "added"
        if sp:
            sp.status = status
            sp.added_at = _now()
        else:
            s.add(SongPlaylist(song_id=song_id, playlist_id=pid, status=status,
                               confidence=song.confidence, added_at=_now()))
        s.add(AddHistory(song_id=song_id, playlist_id=pid, mode=mode,
                         confidence=song.confidence, action="added"))
        suggest.record_decision(s, song, pid, added=True)
        added.append(pid)

    # Confirm the playlists it's already in so the song is decided (query-based so it
    # catches rows added in this same transaction). DB-only, always safe.
    for sp in s.scalars(select(SongPlaylist).where(
            SongPlaylist.song_id == song_id,
            SongPlaylist.status == "already_present")).all():
        sp.status = "confirmed"

    # The same track is often saved multiple times in the backlog (separate Links →
    # separate Songs). Now that this one is really in the playlist, flag its still-
    # pending twins as 'already_present' immediately, so you don't keep seeing a song
    # you just added and have to hit "Refresh caches" for dedup to notice. (Matching /
    # dedup normally only runs at match time or on a manual refresh — see match.py.)
    if added:
        _flag_added_twins(s, song, added)
    return {"ok": not failed, "added": added, "failed": failed}


def _flag_added_twins(s: Session, song: Song, playlist_ids: list[int]) -> None:
    """Mark OTHER resolved songs that are the SAME track as `already_present` in the
    playlists we just added `song` to. Same track = same videoId always; also same
    normalized title|artist when dedup_match_mode='videoid_name'. Idempotent: never
    touches a twin that already has a decision/row for that playlist (won't override a
    reject/confirm). Cheap and scoped to the just-added track."""
    if not song.ytmusic_video_id or not playlist_ids:
        return
    twin_ids = set(s.scalars(select(Song.id).where(
        Song.status == "resolved",
        Song.ytmusic_video_id == song.ytmusic_video_id)).all())

    name_mode = (get_setting(s, "dedup_match_mode", "videoid") or "videoid") == "videoid_name"
    nk = client.norm_key_for(song.title, song.artist) if name_mode else None
    if name_mode and nk and not nk.endswith("|"):
        for tid, ttitle, tartist in s.execute(select(Song.id, Song.title, Song.artist).where(
                Song.status == "resolved", Song.ytmusic_video_id.is_not(None))).all():
            if client.norm_key_for(ttitle, tartist) == nk:
                twin_ids.add(tid)

    twin_ids.discard(song.id)
    if not twin_ids:
        return
    for pid in playlist_ids:
        have = {sid for (sid,) in s.execute(select(SongPlaylist.song_id).where(
            SongPlaylist.playlist_id == pid, SongPlaylist.song_id.in_(twin_ids))).all()}
        for tid in twin_ids - have:
            s.add(SongPlaylist(song_id=tid, playlist_id=pid, status="already_present"))


_LIKED_MUSIC_PID = "LM"  # YT Music's auto "Liked Music" playlist id


def _liked_music_playlist(s: Session) -> Playlist:
    """Get-or-create a local stand-in row for YT Music's auto 'Liked Music' playlist,
    so a 'like' can be recorded like a normal add (which marks the song decided). Kept
    is_selected=False — we never cache/dedup its contents, so it stays out of the Setup
    selection list, the dashboard 'selected playlists', and phantom-repair."""
    lm = s.scalar(select(Playlist).where(Playlist.ytmusic_playlist_id == _LIKED_MUSIC_PID))
    if lm is None:
        lm = Playlist(ytmusic_playlist_id=_LIKED_MUSIC_PID, name="Liked Music", is_selected=False)
        s.add(lm)
        s.flush()
    return lm


def like_song(s: Session, song_id: int) -> dict:
    """Like the song → YT Music 'Liked Music' (same as tapping the thumb). Recorded like
    an add to the Liked-Music playlist so the item is decided and leaves review. Records
    ONLY on a real successful like (same honesty rule as adds — B11/D10)."""
    song = s.get(Song, song_id)
    if not song:
        return {"ok": False, "error": "song not found"}
    if not song.ytmusic_video_id or not client.is_configured():
        return {"ok": False, "error": "no video / not connected"}
    ok = False
    try:
        ok = bool(client.like_song(song.ytmusic_video_id))
    except Exception:
        ok = False
    if not ok:
        return {"ok": False, "error": "like failed"}
    lm = _liked_music_playlist(s)
    sp = s.scalar(select(SongPlaylist).where(
        SongPlaylist.song_id == song_id, SongPlaylist.playlist_id == lm.id))
    if sp:
        sp.status = "added"
        sp.added_at = _now()
    else:
        s.add(SongPlaylist(song_id=song_id, playlist_id=lm.id, status="added",
                           confidence=song.confidence, added_at=_now()))
    s.add(AddHistory(song_id=song_id, playlist_id=lm.id, mode="like",
                     confidence=song.confidence, action="added"))
    return {"ok": True}


def resolve_item(s: Session, link_id: int, form) -> dict:
    """Process a WHOLE multi-song review item in one shot: per-song add / discard /
    confirm + per-song notes, a whole-item note, and any number of manually-searched
    songs. The single 'Confirm & next' action. Per-song reject here DISCARDS that one
    detection (it does NOT send the item to the Rejected page — that's 'Reject whole
    item'). Field names keyed by song id: add_<sid>=<pl_id> (repeatable), reject_<sid>=1,
    confirm_<sid>=1, note_<sid>; plus item_note and manual songs (m_indices, m_*_<i>).
    """
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}

    item_note = (form.get("item_note") or "").strip()
    link.user_note = item_note or None

    decided = 0
    add_failed = 0  # playlists we couldn't actually add to (YT not connected)
    for ls in list(link.link_songs):
        song = ls.song
        if song.status != "resolved":
            continue
        sid = song.id
        note = (form.get(f"note_{sid}") or "").strip() or None

        if form.get(f"reject_{sid}"):
            song.status = "discarded"   # drop just this detection, item stays
            if note:
                song.user_note = note
            decided += 1
            continue

        wants_like = bool(form.get(f"like_{sid}"))
        if wants_like and not like_song(s, sid).get("ok"):
            add_failed += 1  # like failed (not connected) — surface it like an add failure
        playlist_ids = [int(p) for p in form.getlist(f"add_{sid}") if str(p).isdigit()]
        wants_confirm = bool(form.get(f"confirm_{sid}"))
        if playlist_ids or wants_confirm:
            if note:
                song.user_note = note
            res = add_song_to_playlists(s, sid, playlist_ids)  # also confirms already_present
            add_failed += len(res.get("failed", []))
            decided += 1
        elif wants_like:
            if note:
                song.user_note = note
            decided += 1  # liking alone decides this song
        elif note:
            song.user_note = note

    add_failed += _add_manual_songs(s, link, form)
    return {"ok": add_failed == 0, "decided": decided, "add_failed": add_failed}


def _add_manual_songs(s: Session, link: Link, form) -> int:
    """Create + add the songs the user found via the live manual search. Each finalized
    search slot i contributes m_vid_<i>, m_title_<i>, m_artist_<i>, m_add_<i> (playlist
    ids). m_indices lists the active slot indices. Returns the number of playlist adds
    that FAILED (couldn't reach YT Music)."""
    created = 0
    failed = 0
    indices = [x for x in (form.get("m_indices") or "").split(",") if x.strip().isdigit()]
    for i in indices:
        title = (form.get(f"m_title_{i}") or "").strip()
        if not title:
            continue
        vid = (form.get(f"m_vid_{i}") or "").strip() or None
        artist = (form.get(f"m_artist_{i}") or "").strip() or None
        song = Song(title=title, artist=artist, status="resolved", confidence=1.0,
                    resolution_method="manual", ytmusic_video_id=vid,
                    ytmusic_url=(f"https://music.youtube.com/watch?v={vid}" if vid else None),
                    mention_count=link.times_mentioned)
        s.add(song)
        s.flush()
        s.add(LinkSong(link_id=link.id, song_id=song.id))
        if vid:  # flag already-in playlists for this manual pick
            from app.ytmusic import match
            try:
                match.match_song(s, song)
            except Exception:
                pass
        pls = [int(p) for p in form.getlist(f"m_add_{i}") if str(p).isdigit()]
        if pls:
            res = add_song_to_playlists(s, song.id, pls)
            failed += len(res.get("failed", []))
        created += 1
    if created:
        link.fetch_status = "fetched"  # so a manual-bin item leaves the bin once resolved
    return failed


def manual_replace(s: Session, link_id: int, video_id: str | None,
                   title: str, artist: str | None, note: str | None = None) -> dict:
    """Single-song flow: the detection was wrong, so discard it and replace it with the
    song the user picked from the live search. Keeps the item at one song."""
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}
    for ls in link.link_songs:
        if ls.song.status == "resolved":
            ls.song.status = "discarded"  # the wrong detection
    song = Song(title=title, artist=artist, status="resolved", confidence=1.0,
                resolution_method="manual", ytmusic_video_id=video_id or None,
                ytmusic_url=(f"https://music.youtube.com/watch?v={video_id}" if video_id else None),
                mention_count=link.times_mentioned, user_note=note)
    s.add(song)
    s.flush()
    s.add(LinkSong(link_id=link.id, song_id=song.id))
    link.fetch_status = "fetched"
    if video_id:
        from app.ytmusic import match
        try:
            match.match_song(s, song)
        except Exception:
            pass
    return {"ok": True, "song_id": song.id}


def manual_add(s: Session, link_id: int, video_id: str | None,
               title: str, artist: str | None, note: str | None = None) -> dict:
    """Single-song flow: ADD the picked song as an ADDITIONAL detection, KEEPING the
    existing one (e.g. a remix where you want both the original and the remix). The item
    then renders as multi-song and each can be added/handled. Mirrors manual_replace but
    doesn't discard the current detection."""
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}
    song = Song(title=title, artist=artist, status="resolved", confidence=1.0,
                resolution_method="manual", ytmusic_video_id=video_id or None,
                ytmusic_url=(f"https://music.youtube.com/watch?v={video_id}" if video_id else None),
                mention_count=link.times_mentioned, user_note=note)
    s.add(song)
    s.flush()
    s.add(LinkSong(link_id=link.id, song_id=song.id))
    link.fetch_status = "fetched"
    if video_id:
        from app.ytmusic import match
        try:
            match.match_song(s, song)
        except Exception:
            pass
    return {"ok": True, "song_id": song.id}


def reject_whole_item(s: Session, link_id: int) -> dict:
    """Multi-song 'Reject whole item': send it back to the Rejected page. If it came
    from the multi-song pipeline, restore the original tagged ('multiple not just one')
    rejected entry; otherwise reject every shown detection."""
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}
    from_multisong = any(ls.song.resolution_method == "multisong" for ls in link.link_songs)
    if from_multisong:
        from app.multisong import pipeline
        pipeline.revert_to_rejected(link_id)
        return {"ok": True, "reverted": True}
    for ls in link.link_songs:
        if ls.song.status == "resolved":
            ls.song.status = "rejected"
    return {"ok": True}


def verify_added_songs(s: Session) -> dict:
    """Validate that every song the DB thinks is in a playlist REALLY is (checked
    against the freshly-pulled cache). Reverts phantom entries — e.g. adds that
    'succeeded' locally while YT Music was disconnected — by deleting the SongPlaylist
    row, so the song returns to the review queue. Assumes the playlist caches were just
    refreshed. Only touches the DECIDED statuses (which hide a song from review); leaves
    'already_present' alone so a name-matched flag can't cause a duplicate re-add.
    Returns {checked, reverted}."""
    statuses = ("added", "auto_added", "confirmed")
    rows = s.scalars(select(SongPlaylist).where(SongPlaylist.status.in_(statuses))).all()
    by_song: dict[int, list] = {}
    for sp in rows:
        by_song.setdefault(sp.song_id, []).append(sp)

    # Only SELECTED playlists have a cache to verify against; rows for unselected
    # playlists (e.g. the 'Liked Music' stand-in) can't be checked, so leave them.
    selected_ids = {p.id for p in s.scalars(
        select(Playlist).where(Playlist.is_selected.is_(True))).all()}

    reverted = 0
    for song_id, sps in by_song.items():
        song = s.get(Song, song_id)
        # playlists that REALLY contain this song now (fresh cache, videoId [+name])
        real = {pl.id for pl in client.playlists_containing_song(s, song)} if song else set()
        for sp in sps:
            if sp.playlist_id not in selected_ids:
                continue  # unverifiable (no cache, e.g. Liked Music) — keep
            if sp.playlist_id in real:
                continue  # genuinely there — keep
            if sp.status in ("added", "auto_added"):
                s.add(AddHistory(song_id=song_id, playlist_id=sp.playlist_id, mode="manual",
                                 confidence=(song.confidence if song else 0.0),
                                 action="reverted"))
            s.delete(sp)  # phantom — remove; an 'added'/'confirmed' removal re-opens review
            reverted += 1
    s.commit()
    return {"checked": len(rows), "reverted": reverted}


def reject_song(s: Session, song_id: int, note: str | None = None,
                tag_ids: list[int] | None = None) -> dict:
    song = s.get(Song, song_id)
    if not song:
        return {"ok": False}
    song.status = "rejected"
    if note:
        song.user_note = note
    for tid in (tag_ids or []):
        exists = s.scalar(select(SongRejectionTag).where(
            SongRejectionTag.song_id == song_id, SongRejectionTag.tag_id == tid))
        if not exists:
            s.add(SongRejectionTag(song_id=song_id, tag_id=tid))
    # Negative signal for any playlists the suggester had floated (light touch:
    # we only learn positives on add; rejection of the detection itself isn't a
    # per-playlist reject, so we skip stat changes here).
    return {"ok": True}


# --- Rejection tags -------------------------------------------------------

def list_tags(s: Session) -> list[RejectionTag]:
    return s.scalars(select(RejectionTag).order_by(RejectionTag.name)).all()


def create_tag(s: Session, name: str, description: str | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        return {"ok": False, "error": "empty name"}
    existing = s.scalar(select(RejectionTag).where(RejectionTag.name == name))
    if existing:
        # Return the existing tag so the caller (e.g. inline creation in review) can
        # just select it instead of erroring on a harmless duplicate.
        return {"ok": False, "error": "exists", "id": existing.id, "name": existing.name}
    tag = RejectionTag(name=name, description=(description or "").strip() or None)
    s.add(tag)
    s.flush()  # populate tag.id for the caller (inline creation needs it)
    return {"ok": True, "id": tag.id, "name": tag.name}


def update_tag(s: Session, tag_id: int, name: str | None = None,
               description: str | None = None) -> dict:
    """Edit a tag. Renaming updates it everywhere automatically — songs reference the
    tag by id (SongRejectionTag.tag_id), not by name, so no rows need rewriting."""
    tag = s.get(RejectionTag, tag_id)
    if not tag:
        return {"ok": False, "error": "not found"}
    if name is not None:
        name = name.strip()
        if not name:
            return {"ok": False, "error": "empty name"}
        clash = s.scalar(select(RejectionTag).where(
            RejectionTag.name == name, RejectionTag.id != tag_id))
        if clash:
            return {"ok": False, "error": "another tag already has that name"}
        tag.name = name
    if description is not None:
        tag.description = description.strip() or None
    return {"ok": True}


def delete_tag(s: Session, tag_id: int) -> dict:
    tag = s.get(RejectionTag, tag_id)
    if tag:
        for row in s.scalars(select(SongRejectionTag).where(SongRejectionTag.tag_id == tag_id)).all():
            s.delete(row)
        s.delete(tag)
    return {"ok": True}


def tags_for_song(s: Session, song_id: int) -> list[RejectionTag]:
    rows = s.execute(
        select(RejectionTag).join(SongRejectionTag, SongRejectionTag.tag_id == RejectionTag.id)
        .where(SongRejectionTag.song_id == song_id)
    ).all()
    return [r[0] for r in rows]


def restore_song(s: Session, song_id: int) -> dict:
    """Un-reject a song so it returns to the review queue."""
    song = s.get(Song, song_id)
    if not song:
        return {"ok": False}
    song.status = "resolved"
    return {"ok": True}


def ignore_link(s: Session, link_id: int) -> dict:
    """Permanently hide an item from review (reversible). The picker only shows
    'fetched' links, so flipping the status removes it from the pool."""
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}
    link.fetch_status = "ignored"
    return {"ok": True}


def restore_link(s: Session, link_id: int) -> dict:
    """Un-ignore an item so it returns to review."""
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}
    link.fetch_status = "fetched"
    return {"ok": True}


def manual_resolve(
    s: Session, link_id: int, title: str, artist: str | None, note: str | None
) -> dict:
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}
    song = Song(
        title=title, artist=artist, status="resolved", confidence=1.0,
        resolution_method="manual", mention_count=link.times_mentioned,
        user_note=note,
    )
    s.add(song)
    s.flush()
    s.add(LinkSong(link_id=link.id, song_id=song.id))
    link.fetch_status = "fetched"
    if note:
        link.user_note = ((link.user_note + " | ") if link.user_note else "") + note
    # Try to match it to YT Music right away if configured.
    if client.is_configured():
        from app.ytmusic import match
        try:
            match.match_song(s, song)
        except Exception:
            pass
    return {"ok": True, "song_id": song.id}


def bin_item(
    s: Session, *, link_id: int | None = None, song_id: int | None = None,
    kind: str = "do_later", priority: int = 0, note: str | None = None,
    toggle: bool = True,
) -> dict:
    """Add a link/song to a bin. Binning does NOT finish the item or remove it from
    review — you can still add it to playlists afterward. With toggle=True a repeat
    call removes it (used by the rabbit-hole bin button); toggle=False just ensures
    membership (used by Do-later)."""
    existing = s.scalar(
        select(Bin).where(
            Bin.link_id == link_id, Bin.song_id == song_id,
            Bin.kind == kind, Bin.status == "open",
        )
    )
    if existing:
        if toggle:
            s.delete(existing)
            return {"ok": True, "action": "removed"}
        return {"ok": True, "action": "kept"}
    s.add(Bin(link_id=link_id, song_id=song_id, kind=kind, priority=priority, note=note))
    return {"ok": True, "action": "added"}


def snooze_link(s: Session, link_id: int) -> dict:
    """Temporarily hide a link from the picker (Skip / Do-later) so a high-frequency
    item doesn't immediately reappear. Mode + amount come from settings."""
    from datetime import timedelta

    from app.db.session import get_setting
    from app.picker import pick_counter

    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}
    mode = get_setting(s, "skip_delay_mode", "items") or "items"
    try:
        value = int(get_setting(s, "skip_delay_value", "20") or 20)
    except ValueError:
        value = 20
    if mode == "minutes":
        link.snoozed_until_ts = _now() + timedelta(minutes=value)
        link.snoozed_until_pick = None
    elif mode == "items":
        link.snoozed_until_pick = pick_counter(s) + value
        link.snoozed_until_ts = None
    # mode == "off": leave it immediately eligible
    return {"ok": True}


def set_note(s: Session, link_id: int, note: str) -> dict:
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}
    link.user_note = note
    return {"ok": True}
