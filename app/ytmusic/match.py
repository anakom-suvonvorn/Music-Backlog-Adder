"""Find each song on YouTube Music and flag duplicates.

Three helpers, any language: the search finds, the names sort (`names.py`), the SOUND decides
(`soundcheck.py`): the item's own sound is compared with the results, so a pick can be proven. Before
this, the first search result was simply taken. The song then carries one of these words:

  proven     the result is the recording that plays in the item
  name_fits  the name fits, but the sound doesn't line up or couldn't be compared
  check      neither: the first result, shown as "check this"
  picked     the owner chose another of the results in Review

"Doesn't line up" never counts as "wrong": sped up, live and covers don't either.
Then the playlist cache is checked: already in a selected playlist -> an `already_present`
SongPlaylist, so Review can say so instead of offering it again.
"""
from __future__ import annotations

import json
import os
import re
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import Link, LinkSong, Playlist, PlaylistTrackCache, Song, SongPlaylist, _now
from app.db.session import get_setting
from app.resolve import fetch, progress, reasons, record, sound
from app.ytmusic import client, names, soundcheck, ytmusic_search

OTHERS = 9             # at most this many other results are kept for "Use this one"
SEARCH_WAIT_MIN = 10   # the search broke: try the song again after this long
SEARCH_TRIES = 5       # ... but a search that breaks this often (with internet) counts as "not found"
# Not compared by sound: several songs in one video (its pieces need their own test first), and names
# typed on a page, where downloads would make the click wait.
_NO_SOUND = {"multisong", "chapters", "manual", "mix"}


def options(s: Session) -> dict:
    num = lambda key, default: int(float(get_setting(s, key, default) or default))  # noqa: E731
    return {"on": get_setting(s, "sound_check", "true") == "true", "need": num("sound_points", "30"),
            "jump": num("sound_points_jump", "15"), "try": num("sound_try_songs", "3"),
            "first": num("search_first", "5"), "wide": num("search_wide", "20"), "redo": num("redo_try_songs", "8")}


def search(title: str, artist: str | None, n: int) -> list[dict]:
    """The full title, then without brackets and "feat.", then regular YouTube. Raises if it broke."""
    progress.doing("searching YouTube Music")
    found = ytmusic_search.search_top(title, artist, n)
    short = re.sub(r"\b(feat|ft)\b.*", " ", re.sub(r"[(\[（【].*?[)\]）】]", " ", title), flags=re.IGNORECASE).strip()
    if not found and short and short != title:
        found = ytmusic_search.search_top(short, artist, n)
    return found or ytmusic_search.youtube_top(title, artist, n)


def wider(title: str, artist: str | None, n: int, *, everywhere: bool = False) -> list[dict]:
    """Further down the list, only what fits by name: the right one can be number 11 while the first five
    are other songs by that artist. `everywhere`: also by title alone, and on regular YouTube."""
    found = ytmusic_search.search_top(title, artist, n)
    if artist:  # the other word order gives another list: number 1 instead of 10 for the example
        found = ytmusic_search.search_top(f"{title} {artist}", None, n) + found
    if everywhere:
        found += (ytmusic_search.search_top(title, None, n) if artist else []) + ytmusic_search.youtube_top(title, artist, 10)
    seen: set[str] = set()
    return [r for r in found if names.fits(title, artist, r) and not (r["videoId"] in seen or seen.add(r["videoId"]))]


def _plus(results: list[dict], more: list[dict]) -> list[dict]:
    have = {r["videoId"] for r in results}
    return results + [r for r in more if r["videoId"] not in have]


def look_up(title: str, artist: str | None, opt: dict) -> list[dict]:
    """The normal search: the first few results, and further down the list if none of them fits by name."""
    results = search(title, artist, opt["first"])
    if results and not any(names.fits(title, artist, r) for r in results):
        try:
            results = _plus(results, wider(title, artist, opt["wide"]))
        except Exception:
            pass  # the first results are still there
    return results


def pick(title: str, artist: str | None, results: list[dict], sound_path: str | None, opt: dict) -> dict:
    """Choose among the search results. No database in here, so the slow part can't hold it up.
    Returns {result | None, word, sound: lines_up|no|not_checked|none, others, points, parts, ...}."""
    no = opt.get("blocked_videos") or ()
    results = [{**r, "fits": names.fits(title, artist, r)} for r in results if r["videoId"] not in no]
    order = sorted(results, key=lambda r: not r["fits"])  # stable: the rest keeps YouTube Music's order
    best, item = None, None
    for r in order[:opt["try"]] if sound_path else ():
        if (r.get("seconds") or 0) > soundcheck.SONG_MAX_S:
            continue
        progress.doing("comparing the sound")
        path, why = fetch.youtube_sound(r["videoId"])
        if why:
            r["failed"] = why
            if why in (reasons.NO_INTERNET, reasons.BOT_CHECK):
                break  # the next one would fail the same way
            continue
        try:
            item = item or soundcheck.fingerprint(sound_path)
            r["match"] = soundcheck.compare(item[0], soundcheck.fingerprint(path)[0], item[1], opt["need"], opt["jump"])
            r["points"] = r["match"]["points"]
        except Exception as e:  # a broken file: this one just isn't compared
            r["failed"] = reasons.of(e)
            continue
        finally:
            os.remove(path)
        if r["points"] >= opt["need"]:
            if not best or r["points"] > best["points"]:
                best = r
            if r["fits"]:
                break  # name and sound agree. Otherwise look at all of them: the most points win.
    chosen, word = best, "proven"
    if not chosen:
        # A regular YouTube upload is only taken when something speaks for it.
        chosen = next((r for r in order if r["fits"] or r.get("source") != "youtube"), None)
        word = "name_fits" if chosen and chosen["fits"] else "check"
    state = "none" if not sound_path or not chosen else "lines_up" if best else "no" if "points" in chosen else "not_checked"
    out = {"result": chosen, "word": word if chosen else None, "sound": state,
           "failed": next((r["failed"] for r in order if r.get("failed")), None),
           "others": [{k: r.get(k) for k in ("videoId", "title", "artist", "seconds", "source", "points") if r.get(k) is not None}
                      for r in order if r is not chosen][:OTHERS]}
    if chosen:
        out["found"] = {"title": chosen.get("title"), "artist": chosen.get("artist")}
    if chosen and chosen.get("match"):
        out.update(chosen["match"])
    return out


def _llm_query(s: Session, song: Song) -> tuple[str, str | None] | None:
    """When a plain search finds nothing, ask the LLM (if enabled) to turn the messy text into a
    clean query. No-op in pure_only mode."""
    from app.llm.resolver import llm_resolve

    cleaned = llm_resolve(s, "clean_query", {"text": song.title or ""}, difficulty=0.6)
    return (cleaned["query"], cleaned.get("artist") or song.artist) if cleaned and cleaned.get("query") else None


def _item(s: Session, song: Song) -> int | None:
    return s.scalar(select(LinkSong.link_id).where(LinkSong.song_id == song.id).order_by(LinkSong.link_id).limit(1))


def _wait(s: Session, song: Song, link_id: int | None, error: Exception) -> str:
    """The search broke. That says nothing about the song, so it waits (B43)."""
    why = reasons.of(error)
    tries = (json.loads(song.match_json).get("tries", 0) if song.match_json else 0) + (why != reasons.NO_INTERNET)
    if link_id and why != reasons.NO_INTERNET:
        record.add(s, link_id, "ytmusic", "failed", why, song=song.title)
    if tries >= SEARCH_TRIES:
        song.match_json, song.match_retry_at = None, None
        return "unmatched"
    song.match_json = json.dumps({"tries": tries})
    song.match_retry_at = _now() + timedelta(minutes=SEARCH_WAIT_MIN)
    return "waiting"


def match_song(s: Session, song: Song) -> str:
    """Find a song on YouTube Music + dedup check. Returns matched | unmatched | waiting | gone
    (decided or removed while this was looking). A song that already has its video (picked by hand, a
    YouTube Music link) only gets the dedup check. Flush changes to `song` before calling this: its
    status and video are read again from the database after the slow part."""
    if not song.ytmusic_video_id:
        link_id, opt, query, llm = _item(s, song), options(s), (song.title or "", song.artist), False
        if link_id:
            from app.resolve import again
            opt["blocked_videos"] = again.blocked(s, link_id).videos
        kept = sound.path_for(link_id) if link_id else None
        # An "original" is another recording than the one playing: the sound would pick the remix.
        compare = (opt["on"] and kept is not None and kept.exists() and song.role != "original"
                   and (song.resolution_method or "").split("+")[0] not in _NO_SOUND)
        try:
            results = look_up(*query, opt)
            if not results and (cleaned := _llm_query(s, song)):
                query, llm = cleaned, True
                results = look_up(*query, opt)
        except Exception as e:
            return _wait(s, song, link_id, e)
        got = pick(*query, results, str(kept) if compare else None, opt)
        s.refresh(song, ["status", "ytmusic_video_id"])  # comparing takes seconds: did something happen meanwhile?
        if song.status != "resolved" or song.ytmusic_video_id:
            return "gone"
        if not store(s, song, link_id, got, query[1]):
            return "unmatched"
        if llm:
            song.resolution_method = (song.resolution_method or "") + "+llm"
    flag_saved(s, song)
    return "matched"


def store(s: Session, song: Song, link_id: int | None, got: dict, artist: str | None = None) -> bool:
    """Write a pick (see `pick`) to the song. False if nothing was found."""
    got = dict(got)
    song.match_retry_at = None
    result, found = got.pop("result"), got.pop("found", None) or {}
    if link_id:
        record.add(s, link_id, "ytmusic", "song" if result else "none", None if result else reasons.NO_ANSWER,
                   song=song.title, got=found.get("title"), video=result and result["videoId"],
                   **{k: v for k, v in got.items() if k != "others"})
    if not result:
        song.match_word, song.match_json = None, None
        return False
    song.match_word = got.pop("word")
    song.match_json = json.dumps(got, ensure_ascii=False)
    _set_video(song, result["videoId"], found.get("title"), found.get("artist"))
    if not song.artist:
        song.artist = artist  # only what was searched for; the result's own is yt_artist
    return True


def _set_video(song: Song, video_id: str, title: str | None, artist: str | None) -> None:
    song.ytmusic_video_id = video_id
    song.yt_title, song.yt_artist = title, (artist or "").removesuffix(" - Topic") or None
    song.ytmusic_url = f"https://music.youtube.com/watch?v={video_id}"


def flag_saved(s: Session, song: Song) -> None:
    """Already in a selected playlist? Then Review says so."""
    for pl in client.playlists_containing_song(s, song):
        exists = s.scalar(
            select(SongPlaylist).where(
                SongPlaylist.song_id == song.id, SongPlaylist.playlist_id == pl.id
            )
        )
        if not exists:
            s.add(SongPlaylist(song_id=song.id, playlist_id=pl.id, status="already_present"))


def info(song: Song) -> dict:
    """What Review shows about the pick; {} for songs matched before this existed."""
    return {"word": song.match_word, **json.loads(song.match_json or "{}")} if song.match_word else {}


def swap(s: Session, song: Song, video_id: str) -> bool:
    """The owner takes another of the results found for the same song. Only for an undecided song."""
    data = json.loads(song.match_json or "{}")
    new = next((r for r in data.get("others") or [] if r["videoId"] == video_id), None)
    if not new or song.status != "resolved" or any(sp.status in _DECIDED for sp in song.playlists):
        return False
    old = {"videoId": song.ytmusic_video_id, "title": song.name, "artist": song.by}
    for sp in list(song.playlists):
        if sp.status == "already_present":
            s.delete(sp)
    s.flush()
    song.match_word = "picked"
    # Points and covered parts belonged to the old pick.
    song.match_json = json.dumps({"sound": data.get("sound"), "was": old["videoId"],
                                  "others": [old] + [r for r in data["others"] if r is not new]}, ensure_ascii=False)
    _set_video(song, video_id, new.get("title"), new.get("artist"))
    flag_saved(s, song)
    if link_id := _item(s, song):
        record.add(s, link_id, "ytmusic", "song", song=song.title, got=new.get("title"), video=video_id, word="picked", was=old["videoId"])
    return True


def ask_name(s: Session, song: Song) -> str | None:
    """Ask YouTube what the song's video is called (one small public request, no login). Returns why it
    didn't work (reasons.*), None = the name is known now, or known to be missing."""
    video = song.ytmusic_video_id
    if not video or song.yt_title is not None:
        return None
    data, why = fetch.oembed_youtube(f"https://www.youtube.com/watch?v={video}")
    if why and why != reasons.GONE:
        return why
    data = data or {}
    song.yt_title = (data.get("title") or "").strip()
    # The search's artist beats the channel's name ("SomebodyVEVO").
    song.yt_artist = song.yt_artist or (data.get("author_name") or "").removesuffix(" - Topic") or None
    return None


def fill_names(s: Session, limit: int) -> str | None:
    """Real names for songs from before they were kept, what's still in Review first. Stops at the
    first problem and returns why."""
    for song in s.scalars(select(Song).where(Song.yt_title.is_(None), Song.ytmusic_video_id.is_not(None))
                          .order_by(Song.status != "resolved", Song.id.desc()).limit(limit)).all():
        if why := ask_name(s, song):
            return why
        s.commit()  # per song: the network part must not hold the write lock (B1)
    return None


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
        key = client.norm_key_for(song.title, song.singer)
        if not key or key.endswith("|"):
            continue
        for pid in name_idx.get(key, ()):
            flag(song.id, pid)
    return created


def _forget(song: Song) -> None:
    song.ytmusic_video_id = song.ytmusic_url = song.yt_title = song.yt_artist = None
    song.match_word = song.match_json = song.match_retry_at = None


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
        _forget(song)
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
        _forget(song)
    return len(songs)


def match_pending(s: Session, limit: int = 10) -> dict[str, int]:
    """The newest first: something just sent shouldn't wait behind a big redo. Few at a time, because
    comparing sound takes seconds per song and a pass blocks the "try again" buttons meanwhile."""
    songs = s.scalars(
        select(Song).where(
            Song.status == "resolved", Song.ytmusic_video_id.is_(None),
            or_(Song.match_retry_at.is_(None), Song.match_retry_at <= _now()),
        ).order_by(Song.id.desc()).limit(limit)
    ).all()
    from app.resolve import again
    counts = {"matched": 0, "unmatched": 0, "waiting": 0, "gone": 0}
    for song in songs:
        progress.begin(_item(s, song), None)
        how = match_song(s, song)
        progress.end(how != "waiting")
        if how == "unmatched":
            # Not on YouTube Music: parked, so it isn't searched forever and doesn't show up
            # half-ready in Review. "Try the failed ones again" revives it.
            song.status = "unmatched"
            s.flush()
            link = s.get(Link, _item(s, song) or 0)
            if link and not again.live(s, link.id):  # nothing left to show in Review: search by hand
                link.fetch_status = "needs_manual"
        counts[how] += 1
        s.commit()  # release the write lock between songs (avoids web-request 500s)
    return counts
