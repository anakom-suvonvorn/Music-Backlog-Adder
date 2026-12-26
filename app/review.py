"""Service layer for the review loop: building the review card and applying
user actions (add / reject / bin / note / manual-resolve). Keeps route handlers
thin and keeps all state transitions in one place.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app import sure, suggest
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
from app.logsetup import log as _log
from app.ytmusic import client


def _now():
    return datetime.now(timezone.utc)


# Live progress of an add action, polled by the review page while the form POST is in
# flight ("Adding 2/5"). Keyed by a client-made op id; in-memory and best-effort.
_OPS: dict[str, dict] = {}


def op_begin(op: str | None, total: int) -> None:
    if not op:
        return
    if len(_OPS) > 50:
        _OPS.clear()
    _OPS[op] = {"done": 0, "total": total, "label": "Starting…"}


def _op_label(op: str | None, label: str) -> None:
    if op and op in _OPS:
        _OPS[op]["label"] = label


def _op_done(op: str | None) -> None:
    if op and op in _OPS:
        _OPS[op]["done"] += 1


def op_progress(op: str) -> dict | None:
    return _OPS.get(op)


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


def _source_video(s: Session, link: Link, meta: dict, songs: list[Song]) -> dict | None:
    """The link's own YouTube video as an addable candidate, for when you want the video
    itself rather than (or as well as) the song detected from it. None for non-YouTube
    links, and when a detection already IS this exact video."""
    embed = embed_for_link(link)
    vid = embed.get("video_id") if embed["type"] == "youtube" else None
    if not vid or any(sg.ytmusic_video_id == vid for sg in songs):
        return None
    return {
        "videoId": vid,
        "title": meta.get("title") or link.canonical_url,
        "artist": meta.get("channel") or meta.get("uploader") or "",
        "source": "youtube",
        "already_in": [{"id": p.id, "name": p.name}
                       for p in client.playlists_containing(s, vid)],
    }


def build_card(s: Session, link: Link) -> dict:
    """Everything the review screen needs for one link."""
    meta = json.loads(link.metadata_json) if link.metadata_json else {}
    # Only show fully-matched (playable/addable) songs — not ones still waiting on a
    # YouTube Music match, so "No YouTube Music match yet" cards don't appear.
    # Show every matched, still-resolved song (already-in songs are shown WITH their
    # playlists marked so you can confirm-to-clear). In "skip" mode the user doesn't
    # want already-in songs shown at all, so drop those.
    from app.ytmusic import match
    behavior = get_setting(s, "already_in_behavior", "confirm") or "confirm"
    songs = [ls.song for ls in link.link_songs
             if ls.song.status == "resolved" and ls.song.ytmusic_video_id]
    if behavior == "skip":
        songs = [sg for sg in songs
                 if not any(sp.status == "already_present" for sp in sg.playlists)]
    has_variants = any(sg.role == "original" for sg in songs)
    # Show detected versions first, then their originals.
    songs.sort(key=lambda sg: 0 if sg.role == "detected" else 1)
    lm_id = s.scalar(select(Playlist.id).where(Playlist.ytmusic_playlist_id == _LIKED_MUSIC_PID))

    words = sure.view(s, [sg.id for sg in songs])
    songs_out = []
    for song in songs:
        already_ids = {
            sp.playlist_id for sp in song.playlists if sp.status == "already_present"
        }
        # Already added/confirmed here (e.g. the part of a multi-playlist add that worked
        # before another failed). Offering these again would put a duplicate on YouTube.
        done_ids = {
            sp.playlist_id for sp in song.playlists
            if sp.status in ("added", "auto_added", "confirmed")
        }
        # Addable checkboxes = ranked selected playlists MINUS the ones it's already in.
        ranked = [(pl, sc) for pl, sc in suggest.rank_playlists(s, song)
                  if pl.id not in already_ids and pl.id not in done_ids]
        if song.role == "original":
            role_label = "⭐ Original version"
        elif has_variants:
            role_label = "🎬 Version from the video (remix/cover)"
        else:
            role_label = "Detected"
        # One "already saved" list for the page: found there by the playlist sync
        # (already_present) OR put there through this app earlier (added/confirmed). They mean
        # the same thing to the user; two separate messages with different buttons confused.
        saved_ids = already_ids | done_ids
        songs_out.append(
            {
                "song": song,
                "role_label": role_label,
                "ranked_playlists": ranked,
                "already_present": [s.get(Playlist, pid) for pid in already_ids],
                "done_in": [s.get(Playlist, pid) for pid in done_ids],
                "saved_in": sorted((s.get(Playlist, pid) for pid in saved_ids), key=lambda p: p.name.lower()),
                "liked": lm_id is not None and lm_id in (already_ids | done_ids),
                "yt_embed_id": song.ytmusic_video_id,
                "match": match.info(song),
                "sure": words.get(song.id),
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
        "source_video": _source_video(s, link, meta, songs),
        "meta": meta,
        "songs": songs_out,
        # Songs the user put on the item by hand, so the header doesn't call them detected.
        "n_added": sum(1 for sg in songs if sg.resolution_method == "manual"),
        "has_variants": has_variants,
        "bins": open_bins,
        "sources": sources,
        "times_mentioned": link.times_mentioned,
        "user_note": link.user_note,
    }


def add_song_to_playlists(
    s: Session, song_id: int, playlist_ids: list[int], *, mode: str = "manual",
    op: str | None = None,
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
    errors: dict[int, str] = {}
    for pid in playlist_ids:
        if pid in already_ids:
            continue  # already there; handled by the confirm pass below
        pl = s.get(Playlist, pid)
        if not pl:
            continue
        # A real add REQUIRES a videoId AND a working YT Music connection that actually
        # accepts it. If it doesn't truly land in the playlist, DON'T record it — that
        # was the phantom-add bug (marked 'added' + decided while not really in YT).
        _op_label(op, f"{song.name} → {pl.name}")
        ok = False
        if not song.ytmusic_video_id:
            errors[pid] = "no video to add"
        elif not configured:
            errors[pid] = "YouTube Music isn't connected"
        else:
            try:
                ok = bool(client.add_to_playlist(pl, song.ytmusic_video_id))
                if not ok:
                    errors[pid] = "YouTube refused the add"
            except Exception as e:
                errors[pid] = client.describe_add_error(e)
                _log().warning("add failed: song %s -> playlist %s: %s", song_id, pid, e)
        if not ok:
            failed.append(pid)
            _op_done(op)
            continue

        # Success — record it and keep the local dedup cache in sync (only now that we
        # KNOW it's really in the playlist).
        exists_c = s.scalar(select(PlaylistTrackCache).where(
            PlaylistTrackCache.playlist_id == pid,
            PlaylistTrackCache.video_id == song.ytmusic_video_id))
        if not exists_c:
            s.add(PlaylistTrackCache(
                playlist_id=pid, video_id=song.ytmusic_video_id,
                title=song.name, artist=song.by,
                norm_key=client.norm_key_for(song.name, song.by)))
        sp = s.scalar(select(SongPlaylist).where(
            SongPlaylist.song_id == song_id, SongPlaylist.playlist_id == pid))
        status = "auto_added" if mode == "auto" else "added"
        if sp:
            sp.status = status
            sp.added_at = _now()
        else:
            s.add(SongPlaylist(song_id=song_id, playlist_id=pid, status=status,
                               confidence=sure.number(s, song), added_at=_now()))
        s.add(AddHistory(song_id=song_id, playlist_id=pid, mode=mode,
                         confidence=sure.number(s, song), action="added"))
        suggest.record_decision(s, song, pid, added=True)
        added.append(pid)
        # It IS on YouTube now, so record that immediately: a later failure or crash must
        # not lose it, and slow network calls must not hold the SQLite write lock (B1).
        s.commit()
        _op_done(op)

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
    return {"ok": not failed, "added": added, "failed": failed, "errors": errors}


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
    nk = client.norm_key_for(song.title, song.singer) if name_mode else None
    if name_mode and nk and not nk.endswith("|"):
        for tid, ttitle, tartist in s.execute(select(Song.id, Song.title, func.coalesce(Song.artist, Song.yt_artist)).where(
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
    is_selected=False — we never cache/dedup its contents, so it stays out of the Settings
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
        return {"ok": False, "error": "YouTube Music isn't connected"}
    try:
        if not client.like_song(song.ytmusic_video_id):
            return {"ok": False, "error": "YouTube refused the like"}
    except Exception as e:
        _log().warning("like failed: song %s: %s", song_id, e)
        return {"ok": False, "error": client.describe_add_error(e)}
    lm = _liked_music_playlist(s)
    sp = s.scalar(select(SongPlaylist).where(
        SongPlaylist.song_id == song_id, SongPlaylist.playlist_id == lm.id))
    if sp:
        sp.status = "added"
        sp.added_at = _now()
    else:
        s.add(SongPlaylist(song_id=song_id, playlist_id=lm.id, status="added",
                           confidence=sure.number(s, song), added_at=_now()))
    s.add(AddHistory(song_id=song_id, playlist_id=lm.id, mode="like",
                     confidence=sure.number(s, song), action="added"))
    s.flush()
    _flag_added_twins(s, song, [lm.id])  # other copies of this track now read "already liked"
    s.commit()
    return {"ok": True}


def _mark_already_liked(s: Session, song: Song) -> None:
    """Record 'YouTube says this is already liked' as `already_present` in the Liked Music
    stand-in, so it behaves exactly like "already in a playlist". Never overrides a row."""
    lm = _liked_music_playlist(s)
    have = s.scalar(select(SongPlaylist.id).where(
        SongPlaylist.song_id == song.id, SongPlaylist.playlist_id == lm.id))
    if not have:
        s.add(SongPlaylist(song_id=song.id, playlist_id=lm.id, status="already_present"))
        s.flush()


def sync_liked_for_link(s: Session, link_id: int) -> dict[int, bool]:
    """Ask YouTube which of this item's songs are ALREADY liked. Returns {song_id: liked}
    for the songs it answered about. The page calls this in the background after it loads
    (it's a network call, so it must stay off the render path — B17)."""
    link = s.get(Link, link_id)
    if not link:
        return {}
    return sync_liked(s, [ls.song for ls in link.link_songs
                          if ls.song.status == "resolved" and ls.song.ytmusic_video_id])


def sync_liked(s: Session, songs: list[Song]) -> dict[int, bool]:
    """The same for any songs that have a video. Liked ones are recorded as already saved."""
    ratings = client.get_ratings([sg.ytmusic_video_id for sg in songs])
    out: dict[int, bool] = {}
    for sg in songs:
        rating = ratings.get(sg.ytmusic_video_id)
        if rating is None:
            continue  # unknown: don't claim either way
        out[sg.id] = rating == "like"
        if rating == "like":
            _mark_already_liked(s, sg)
    return out


def _has_already_present(s: Session, song_id: int) -> bool:
    return s.scalar(select(SongPlaylist.id).where(
        SongPlaylist.song_id == song_id,
        SongPlaylist.status == "already_present").limit(1)) is not None


def is_saved_somewhere(s: Session, song_id: int) -> bool:
    """In some playlist already: found by the sync OR added/confirmed through the app. Then
    submitting with nothing ticked is a valid "keep it where it is", never a mistake."""
    return s.scalar(select(SongPlaylist.id).where(
        SongPlaylist.song_id == song_id,
        SongPlaylist.status.in_(("already_present", "added", "auto_added", "confirmed"))
    ).limit(1)) is not None


def wanted_unsaved():
    """SQL: rejected for its item, but tagged "add it anyway", and in no playlist yet."""
    from sqlalchemy import exists
    return ((Song.status == "rejected") & Song.ytmusic_video_id.is_not(None)
            & exists().where(SongRejectionTag.song_id == Song.id, RejectionTag.id == SongRejectionTag.tag_id,
                             RejectionTag.means == "want_anyway")
            & ~exists().where(SongPlaylist.song_id == Song.id, SongPlaylist.status.in_(_SAVED)))


def new_outcome() -> dict:
    """Accumulates what really happened during one submit, for the feedback banner."""
    return {"added": [], "failed": [], "confirmed": [], "discarded": []}


def collect_add(s: Session, out: dict, song: Song, res: dict) -> None:
    for pid in res.get("added", []):
        out["added"].append((song.name, s.get(Playlist, pid).name))
    for pid in res.get("failed", []):
        pl = s.get(Playlist, pid)
        out["failed"].append((song.name, pl.name if pl else "?",
                              res.get("errors", {}).get(pid, "failed")))


def collect_like(out: dict, song: Song, res: dict) -> None:
    if res.get("ok"):
        out["added"].append((song.name, "♥ Liked Music"))
    else:
        out["failed"].append((song.name, "♥ Liked Music", res.get("error", "failed")))


def save_song(s: Session, song_id: int, playlist_ids: list[int], *, like: bool = False,
              op: str | None = None) -> dict:
    """Add to playlists and/or like, with progress. Returns the outcome (new_outcome)."""
    song, out = s.get(Song, song_id), new_outcome()
    op_begin(op, len(playlist_ids) + bool(like))
    if playlist_ids:
        collect_add(s, out, song, add_song_to_playlists(s, song_id, playlist_ids, mode="manual", op=op))
    if like:
        _op_label(op, f"{song.name} → ♥ Liked Music")
        collect_like(out, song, like_song(s, song_id))
        _op_done(op)
    return out


def feedback_text(out: dict) -> tuple[str, str]:
    """(success text, failure text) for the banner on the next page."""
    grouped: dict[str, list[str]] = {}
    for title, target in out["added"]:
        grouped.setdefault(title, []).append(target)
    ok = [f"{t} → {', '.join(names)}" for t, names in grouped.items()]
    ok += [f"{t}: confirmed as already saved" for t in out["confirmed"]]
    ok += [f"{t}: discarded" for t in out["discarded"]]
    bad = [f"{t} → {target}: {why}" for t, target, why in out["failed"]]
    return " · ".join(ok)[:1500], " · ".join(bad)[:1500]


def count_resolve_steps(s: Session, link_id: int, form) -> int:
    """How many YouTube calls a multi-song submit will make, for the progress display."""
    link = s.get(Link, link_id)
    if not link:
        return 0
    total = 0
    for ls in link.link_songs:
        sid = ls.song.id
        if ls.song.status != "resolved" or form.get(f"reject_{sid}"):
            continue
        total += sum(1 for p in form.getlist(f"add_{sid}") if str(p).isdigit())
        total += 1 if form.get(f"like_{sid}") else 0
    for i in (x for x in (form.get("m_indices") or "").split(",") if x.strip().isdigit()):
        total += sum(1 for p in form.getlist(f"m_add_{i}") if str(p).isdigit())
        total += 1 if form.get(f"m_like_{i}") else 0
    return total


def resolve_item(s: Session, link_id: int, form, op: str | None = None) -> dict:
    """Process a WHOLE multi-song review item in one shot: per-song add / discard /
    confirm + per-song notes, a whole-item note, and any number of manually-searched
    songs. The single 'Confirm & next' action. Per-song reject here DISCARDS that one
    detection (it does NOT send the item to the Rejected page — that's 'Reject whole
    item'). A song that's already saved somewhere and was on screen counts as confirmed by
    this submit: "Add to more" is optional for those, so there's no separate confirm tick.
    Field names keyed by song id: add_<sid>=<pl_id> (repeatable), reject_<sid>=1, like_<sid>=1,
    shown_<sid>=1, note_<sid>; plus item_note and manual songs (m_indices, m_*_<i>).
    """
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}

    item_note = (form.get("item_note") or "").strip()
    link.user_note = item_note or None

    decided = 0
    out = new_outcome()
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
            out["discarded"].append(song.name)
            decided += 1
            continue

        liked = False
        if form.get(f"like_{sid}"):
            _op_label(op, f"{song.name} → ♥ Liked Music")
            res = like_song(s, sid)
            _op_done(op)
            collect_like(out, song, res)
            liked = bool(res.get("ok"))
        playlist_ids = [int(p) for p in form.getlist(f"add_{sid}") if str(p).isdigit()]
        wants_confirm = bool(form.get(f"shown_{sid}")) and is_saved_somewhere(s, sid)
        if note:
            song.user_note = note
        if playlist_ids or wants_confirm:
            res = add_song_to_playlists(s, sid, playlist_ids, op=op)  # also confirms already_present
            collect_add(s, out, song, res)
            if wants_confirm and not res.get("added") and not res.get("failed") and not liked:
                out["confirmed"].append(song.name)
            decided += 1
        elif liked:
            decided += 1  # liking alone decides this song

    _add_manual_songs(s, link, form, out, op)
    add_failed = len(out["failed"])
    return {"ok": add_failed == 0, "decided": decided, "add_failed": add_failed, "outcome": out}


def _add_manual_songs(s: Session, link: Link, form, out: dict, op: str | None = None) -> None:
    """Create + add the songs the user found via the live manual search. Each finalized
    search slot i contributes m_vid_<i>, m_title_<i>, m_artist_<i>, m_add_<i> (playlist
    ids), m_like_<i>, m_note_<i>. m_indices lists the active slot indices. Outcomes go into `out`."""
    created = 0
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
                    mention_count=link.times_mentioned,
                    user_note=(form.get(f"m_note_{i}") or "").strip() or None)
        s.add(song)
        s.flush()
        s.add(LinkSong(link_id=link.id, song_id=song.id))
        if vid:  # flag already-in playlists for this manual pick
            from app.ytmusic import match
            try:
                match.match_song(s, song)
            except Exception:
                pass
            # Already liked on YouTube counts as already saved, like a playlist would.
            if client.get_ratings([vid]).get(vid) == "like":
                _mark_already_liked(s, song)
        if form.get(f"m_like_{i}"):
            _op_label(op, f"{song.name} → ♥ Liked Music")
            collect_like(out, song, like_song(s, song.id))
            _op_done(op)
        pls = [int(p) for p in form.getlist(f"m_add_{i}") if str(p).isdigit()]
        if pls or _has_already_present(s, song.id):
            collect_add(s, out, song, add_song_to_playlists(s, song.id, pls, op=op))
        created += 1
    if created:
        link.fetch_status, link.look_again = "fetched", None  # so a manual-bin item leaves the bin once resolved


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
    link.fetch_status, link.look_again = "fetched", None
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
    link.fetch_status, link.look_again = "fetched", None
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
        s.expire_all()  # that ran in its own session; see what it changed
    # Reject whatever's still live: every detection when there was no run, or the detection a
    # run kept alongside its own songs. Otherwise the item would just come straight back.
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


def tag_means(s: Session, tag_ids: list[int]) -> set[str]:
    return set(s.scalars(select(RejectionTag.means).where(RejectionTag.id.in_(tag_ids)))) - {None, ""}


# --- Rejection tags -------------------------------------------------------

def _tag_models(kind: str):
    """(tag table, join table, the join table's column naming what is tagged) for a tag kind
    (D43): "reject" = why a detection was wrong, on the song; "item" = a label on the item."""
    from app.db.models import ItemTag, LinkItemTag
    if kind == "item":
        return ItemTag, LinkItemTag, LinkItemTag.link_id
    return RejectionTag, SongRejectionTag, SongRejectionTag.song_id


def list_tags(s: Session, kind: str = "reject") -> list:
    Tag, _, _ = _tag_models(kind)
    return s.scalars(select(Tag).order_by(Tag.name)).all()


def tag_use_counts(s: Session, kind: str = "reject") -> dict[int, int]:
    """{tag_id: how many songs (reject) or items (item) carry it}."""
    _, Join, _ = _tag_models(kind)
    return dict(s.execute(select(Join.tag_id, func.count()).group_by(Join.tag_id)).all())


def create_tag(s: Session, name: str, description: str | None = None, kind: str = "reject") -> dict:
    Tag, _, _ = _tag_models(kind)
    name = (name or "").strip()
    if not name:
        return {"ok": False, "error": "empty name"}
    existing = s.scalar(select(Tag).where(Tag.name == name))
    if existing:
        # Return the existing tag so the caller (e.g. inline creation in review) can
        # just select it instead of erroring on a harmless duplicate.
        return {"ok": False, "error": "exists", "id": existing.id, "name": existing.name}
    tag = Tag(name=name, description=(description or "").strip() or None)
    s.add(tag)
    s.flush()  # populate tag.id for the caller (inline creation needs it)
    return {"ok": True, "id": tag.id, "name": tag.name}


def update_tag(s: Session, tag_id: int, name: str | None = None,
               description: str | None = None, kind: str = "reject") -> dict:
    """Edit a tag. Renaming updates it everywhere automatically — songs/items reference the
    tag by id, not by name, so no rows need rewriting."""
    Tag, _, _ = _tag_models(kind)
    tag = s.get(Tag, tag_id)
    if not tag:
        return {"ok": False, "error": "not found"}
    if name is not None:
        name = name.strip()
        if not name:
            return {"ok": False, "error": "empty name"}
        clash = s.scalar(select(Tag).where(Tag.name == name, Tag.id != tag_id))
        if clash:
            return {"ok": False, "error": "another tag already has that name"}
        tag.name = name
    if description is not None:
        tag.description = description.strip() or None
    return {"ok": True}


def delete_tag(s: Session, tag_id: int, kind: str = "reject") -> dict:
    Tag, Join, _ = _tag_models(kind)
    tag = s.get(Tag, tag_id)
    if tag:
        for row in s.scalars(select(Join).where(Join.tag_id == tag_id)).all():
            s.delete(row)
        s.delete(tag)
    return {"ok": True}


def tags_for_link(s: Session, link_id: int) -> list:
    from app.db.models import ItemTag, LinkItemTag
    return s.scalars(select(ItemTag).join(LinkItemTag, LinkItemTag.tag_id == ItemTag.id)
                     .where(LinkItemTag.link_id == link_id).order_by(ItemTag.name)).all()


def tag_link(s: Session, link_id: int, tag_id: int) -> dict:
    from app.db.models import ItemTag, LinkItemTag
    if not s.get(Link, link_id) or not s.get(ItemTag, tag_id):
        return {"ok": False, "error": "not found"}
    if not s.scalar(select(LinkItemTag).where(LinkItemTag.link_id == link_id, LinkItemTag.tag_id == tag_id)):
        s.add(LinkItemTag(link_id=link_id, tag_id=tag_id))
    return {"ok": True}


def untag_link(s: Session, link_id: int, tag_id: int) -> dict:
    from app.db.models import LinkItemTag
    for row in s.scalars(select(LinkItemTag).where(LinkItemTag.link_id == link_id,
                                                   LinkItemTag.tag_id == tag_id)).all():
        s.delete(row)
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
    from app.resolve import again
    for link in s.scalars(select(Link).join(LinkSong, LinkSong.link_id == Link.id).where(LinkSong.song_id == song_id)):
        again.stop(link)  # the search for a replacement ends, and the item is back in Review
    return {"ok": True}


def unrestore_song(s: Session, song_id: int) -> dict:
    """Undo restore_song() straight after it (the Rejected page's Undo). Tags and note were
    never touched by the restore, so only the status goes back."""
    song = s.get(Song, song_id)
    if not song or song.status != "resolved":
        return {"ok": False, "error": "Nothing to undo."}
    song.status = "rejected"
    return {"ok": True}


def ignore_link(s: Session, link_id: int) -> dict:
    """Permanently hide an item from review (reversible). The picker only shows
    'fetched' links, so flipping the status removes it from the pool."""
    link = s.get(Link, link_id)
    if not link:
        return {"ok": False}
    link.fetch_status, link.look_again = "ignored", None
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


def still_in_review(s: Session, link_id: int) -> bool:
    """The picker's own rule (fetched + a pending song under `already_in_behavior`), for one link."""
    from app.picker import _DECIDED, _DECIDED_SKIP, _pending_song_exists_for_link

    behavior = get_setting(s, "already_in_behavior", "confirm") or "confirm"
    decided = _DECIDED_SKIP if behavior == "skip" else _DECIDED
    return s.scalar(select(Link.id).where(
        Link.id == link_id, Link.fetch_status == "fetched",
        exists(_pending_song_exists_for_link(decided)))) is not None


_SAVED = ("added", "auto_added", "confirmed", "already_present")


def decided(s: Session, link_id: int) -> dict:
    """{added, had, rejected, left, done} songs of an item, for pages that link to its review. `done` =
    you decided every song, so there's nothing left to review."""
    from app.picker import _DECIDED
    n = {"added": 0, "had": 0, "rejected": 0, "left": 0}
    for song in s.scalars(select(Song).join(LinkSong, LinkSong.song_id == Song.id).where(LinkSong.link_id == link_id)).all():
        states = {sp.status for sp in song.playlists}
        if song.status == "rejected":
            n["rejected"] += 1
        elif states & {"added", "auto_added"}:
            n["added"] += 1
        elif "confirmed" in states:
            n["had"] += 1
        elif song.status == "resolved" and not states & set(_DECIDED):
            n["left"] += 1
    fetched = s.scalar(select(Link.fetch_status).where(Link.id == link_id)) == "fetched"
    return {**n, "done": fetched and any(n.values()) and not still_in_review(s, link_id)}


def saved_playlists(s: Session, link_id: int) -> list[str]:
    """Names of the playlists a song from this item is in (added, confirmed or found there).
    A rejected song doesn't count: "already in Thai songs" for a wrong guess is that wrong song."""
    return list(s.scalars(select(Playlist.name).distinct()
                          .join(SongPlaylist, SongPlaylist.playlist_id == Playlist.id)
                          .join(LinkSong, LinkSong.song_id == SongPlaylist.song_id)
                          .join(Song, Song.id == LinkSong.song_id)
                          .where(LinkSong.link_id == link_id, SongPlaylist.status.in_(_SAVED),
                                 Song.status != "rejected")))


def do_later_state(s: Session, link_id: int) -> str:
    """Where a Do-later item stands. Do later means "I want music from this item" (owner,
    2026-12-17), which is a different question from "was the detection right": an item can be
    rejected and still wanted. So only a saved song or Ignore finishes it, never rejecting.
      in_review  songs still to decide in Review
      saved      nothing left to decide and a song from it is in a playlist   -> done
      ignored    the whole item was ignored                                   -> done
      matching   new songs (e.g. from a re-detect) are still being matched
      rejected   every guess was rejected and nothing saved: restore them and fix by hand
      find       no song at all (couldn't open, nothing found): search and add by hand"""
    s.flush()  # autoflush=False: a decision just made has to count (B14)
    link = s.get(Link, link_id)
    if link is None or link.fetch_status == "ignored":
        return "ignored"
    if still_in_review(s, link_id):
        return "in_review"
    if saved_playlists(s, link_id):
        return "saved"
    statuses = set(s.scalars(select(Song.status).join(LinkSong, LinkSong.song_id == Song.id)
                             .where(LinkSong.link_id == link_id)))
    if "unresolved" in statuses:
        return "matching"
    return "rejected" if "rejected" in statuses else "find"


def close_do_later_if_done(s: Session, link_id: int | None) -> int:
    """Close the item's Do-later entry once it's done: a song from it saved (with nothing left
    to decide), or the item ignored. Rejecting every guess does NOT close it (the owner may
    still want the song; the Do later page offers Restore & review). Called after a decision,
    never by sweeping. Rabbit-hole entries stay (exploring comes after)."""
    if not link_id:
        return 0
    if do_later_state(s, link_id) not in ("saved", "ignored"):
        return 0
    rows = s.scalars(select(Bin).where(Bin.link_id == link_id, Bin.kind == "do_later",
                                       Bin.status == "open")).all()
    for b in rows:
        b.status = "done"
    return len(rows)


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


def remove_from_bin(s: Session, bin_id: int) -> dict:
    """Take an entry out of its bin. Kept as status "removed" (not deleted) so the page's Undo
    can put it back exactly as it was; everything else only reads "open" entries."""
    b = s.get(Bin, bin_id)
    if not b or b.status != "open":
        return {"ok": False, "error": "That entry isn't in the bin any more."}
    b.status = "removed"
    return {"ok": True, "bin_id": b.id, "kind": b.kind}


def undo_bin_remove(s: Session, bin_id: int) -> dict:
    """Undo remove_from_bin()."""
    b = s.get(Bin, bin_id)
    if not b or b.status != "removed":
        return {"ok": False, "error": "Nothing to undo."}
    b.status = "open"
    return {"ok": True, "bin_id": b.id}
