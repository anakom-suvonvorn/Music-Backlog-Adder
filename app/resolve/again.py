"""Looking at an item again: "Try again" in the Manual bin, and carrying on after a rejection.

Never the same thing twice: spots Shazam already heard stay heard, a rejected song counts as "nothing"
wherever it's heard again, and the kept sound is used, so nothing is downloaded twice. What's waiting is
`links.look_again`; the worker does it (runner.py), so it survives a restart:
    look      go on with what hasn't been tried yet
    original  a remix was found, the original is wanted     version  the other way round
    search    the name was right, only YouTube Music's result was wrong: search again, listen to nothing
    mix       only read Instagram's label once more, for a mix of songs; nothing else changes
    multi     for the multi-song finder (detector/screener.py, within its daily limit)"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.orm import Session

from app.db.models import Link, LinkSong, Song
from app.db.session import get_setting
from app.resolve import reasons, record, why

# Since which finder version an item of this kind gets something it didn't have before.
_NEW_SINCE = {"ig_reel": 3, "yt_shorts": 3, "yt_video": 3, "ig_post": 2}
_BROKE = (reasons.NO_INTERNET, reasons.LOGIN, reasons.BOT_CHECK, reasons.BUSY, reasons.SHAZAM_QUIET, reasons.OTHER)
MANUAL = ("needs_manual", "failed")


def has_new():
    """Condition: an item in the Manual bin where trying again does something new, or something that broke."""
    newer = [and_(Link.kind == kind, func.coalesce(Link.finder_version, 1) < v) for kind, v in _NEW_SINCE.items()]
    return and_(Link.fetch_status.in_(MANUAL), Link.retry_at.is_(None), or_(*newer, Link.stop_reason.in_(_BROKE)))


def nothing_new():
    return and_(Link.fetch_status.in_(MANUAL), not_(func.coalesce(has_new(), False)))


# --- Songs that are ruled out for an item ------------------------------------------------------------

@dataclass
class Blocked:
    songs: list[tuple[str, str | None]] = field(default_factory=list)
    videos: set[str] = field(default_factory=set)

    def __call__(self, title: str | None, artist: str | None = None) -> bool:
        from app.ytmusic import names
        return any(names.near(title, t) and (not artist or not a or names.near(artist, a)) for t, a in self.songs)


def blocked(s: Session, link_id: int) -> Blocked:
    """What was rejected here as wrong. Only for this item, and Restore undoes it by itself, because it's
    read from the rejected songs. "There are more songs" and "I wanted both" leave the song allowed."""
    out = Blocked()
    for song in s.scalars(select(Song).join(LinkSong, LinkSong.song_id == Song.id)
                          .where(LinkSong.link_id == link_id, Song.status.in_(("rejected", "superseded")))):
        means = why.codes(s, song.id)
        if song.status == "superseded" and not means & why.WRONG_SONG:
            continue  # replaced by a multi-song run, not judged
        if why.was_right(means):
            continue
        if song.ytmusic_video_id:
            out.videos.add(song.ytmusic_video_id)
        if not means & {"broken", "bad_match"} and song.title:  # there the name may be right, that video isn't
            out.songs.append((song.title, song.artist))
    return out


def heard_before(steps: list[dict], no: Blocked) -> list[float]:
    """Spots Shazam doesn't need to hear again: it knew nothing there, or a song that's ruled out."""
    for i in range(len(steps) - 1, -1, -1):
        if steps[i]["step"] == "again":  # "do it all again anyway"
            steps = steps[i + 1:]
            break
    return [st["at"] for st in steps if st["step"] == "shazam" and isinstance(st.get("at"), (int, float))
            and (st["result"] in ("none", "blocked") or (st["result"] == "song" and no(st.get("title"), st.get("artist"))))]


# --- Starting and stopping ---------------------------------------------------------------------------

def queue(s: Session, link: Link, how: str = "look", everything: bool = False) -> None:
    """Hand the item to the worker. `everything` forgets what was tried, except what was rejected."""
    if everything:
        record.add(s, link.id, "again", "ok")
        meta = json.loads(link.metadata_json or "{}")
        meta.pop("mix", None)
        if meta.pop("label", 0) != 0:
            link.metadata_json = json.dumps(meta, ensure_ascii=False)
    if s.scalar(select(LinkSong.id).where(LinkSong.link_id == link.id).limit(1)):
        link.look_again = how
    else:
        link.fetch_status = "pending"
    link.retry_at = link.fail_tries = None


def unchecked_mixes():
    """Condition: a reel whose label was read as "none" before mixes were known (D64)."""
    return and_(Link.kind == "ig_reel", Link.fetch_status.in_(("fetched", *MANUAL)), Link.look_again.is_(None),
                func.json_type(Link.metadata_json, "$.label") == "null", func.json_type(Link.metadata_json, "$.mix").is_(None))


def stop(link: Link) -> None:
    """The owner settled it: a search that's still going must not add anything any more."""
    link.look_again = None
    if link.fetch_status in MANUAL:
        link.fetch_status = "fetched"


def live(s: Session, link_id: int) -> bool:
    return s.scalar(select(LinkSong.id).join(Song, Song.id == LinkSong.song_id)
                    .where(LinkSong.link_id == link_id, Song.status == "resolved").limit(1)) is not None


def after_reject(s: Session, song: Song) -> str | None:
    """What a rejection leads to, by its reasons. Returns what to tell the owner; None = nothing."""
    s.flush()
    link = s.scalar(select(Link).join(LinkSong, LinkSong.link_id == Link.id).where(LinkSong.song_id == song.id))
    if not link or live(s, link.id):
        return None
    means = why.codes(s, song.id)
    if "several" in means and get_setting(s, "ms_auto_run", "true") == "true" and get_setting(s, "after_multiple", "run") == "run":
        link.look_again = "multi"
        return "The multi-song finder looks for all of them, up to its daily limit. The item comes back with what it finds."
    if get_setting(s, "after_wrong", "look") != "look":
        return None
    if "bad_match" in means:
        queue(s, link, "search")
        return "The name stays, only YouTube Music is searched again. It comes back as a second guess, or goes to the Manual bin."
    if "broken" in means:
        queue(s, link, everything=True)
    elif means & {"want_original", "add_original"}:
        queue(s, link, "original")
        return "Looking for the original. It comes back to Review."
    elif means & {"want_version", "add_version"}:
        queue(s, link, "version")
        return "Looking for the version that plays in it. It comes back to Review."
    elif means & why.WRONG_SONG:
        queue(s, link)
    else:
        return None
    return "Still looking for the right song. It comes back as a second guess, or goes to the Manual bin."


# --- What only makes sense after a rejection ---------------------------------------------------------

def _last_rejected(s: Session, link_id: int) -> Song | None:
    return s.scalar(select(Song).join(LinkSong, LinkSong.song_id == Song.id)
                    .where(LinkSong.link_id == link_id, Song.status == "rejected").order_by(Song.id.desc()).limit(1))


def other_results(s: Session, link: Link, path: str | None, opt: dict, steps: list[dict]):
    """The other YouTube Music results for the rejected name (or that artist's songs), by sound only."""
    from app.resolve.base import SongCandidate
    from app.ytmusic import match
    song = _last_rejected(s, link.id)
    if not song or not path or not opt["on"]:
        return None
    results = [r for r in json.loads(song.match_json or "{}").get("others") or [] if r.get("points") is None]
    if "same_artist" in why.codes(s, song.id) and song.artist:
        try:
            results = match.search(song.artist, None, opt["first"]) + results
        except Exception as e:
            steps.append({"step": "others", "result": "failed", "reason": reasons.of(e)})
    if not results:
        return None
    got = match.pick(song.title or "", None, results, path, opt)
    if got["sound"] != "lines_up":
        steps.append({"step": "others", "result": "none", "count": min(len(results), opt["try"])})
        return None
    found = got["found"]
    steps.append({"step": "others", "result": "song", **found})
    return SongCandidate(title=found["title"], artist=found["artist"], method="search", confidence=0.95, pick=got)


def how_to_go_on(s: Session, link_id: int) -> str:
    song = _last_rejected(s, link_id)
    return "search" if song and "bad_match" in why.codes(s, song.id) else "look"


def search_again(s: Session, link: Link, path: str | None, opt: dict, steps: list[dict]):
    """The rejected song's name was right: keep it, look much further on YouTube Music, and compare more
    results by sound. Something that fits neither by name nor by sound isn't offered a second time."""
    from app.resolve.base import SongCandidate
    from app.ytmusic import match
    song = _last_rejected(s, link.id)
    if not song or not song.title:
        return None
    results = match.search(song.title, song.artist, opt["first"])
    results = match._plus(match.wider(song.title, song.artist, opt["wide"], everywhere=True), results)
    left = [r for r in results if r["videoId"] not in opt["blocked_videos"]]
    got = match.pick(song.title, song.artist, left, path if opt["on"] and song.role != "original" else None, {**opt, "try": opt["redo"]})
    ok = got["word"] in ("proven", "name_fits")
    steps.append({"step": "search", "result": "song" if ok else "none", "count": len(left), "title": song.title, "artist": song.artist})
    if not ok:
        return None
    if song.heard:
        steps.append({"step": "sure", "result": "ok", "word": song.heard})
    return SongCandidate(title=song.title, artist=song.artist, method=song.resolution_method, confidence=song.confidence, pick=got)


def other_version(s: Session, link: Link, how: str, path: str | None, opt: dict, steps: list[dict]):
    """The original of a rejected remix, or the version that plays when the original was found."""
    from app.resolve import variants
    from app.resolve.base import SongCandidate
    from app.ytmusic import match, names
    song = _last_rejected(s, link.id)
    if not song or not song.title:
        return None
    base = variants.original_query(song.title) or song.title
    if how == "original":  # another recording than the one playing, so the sound can't help
        got = match.pick(base, None, [r for r in match.search(base, None, opt["first"]) if not names.versions(r["title"])], None, opt)
    else:
        results = {r["videoId"]: r for word in ("remix", "cover") for r in match.search(f"{base} {word}", song.artist, opt["first"])}
        keep = [r for r in results.values() if names.versions(r["title"])]
        got = match.pick(song.title, song.artist, keep, path, {**opt, "try": max(opt["try"], 5)})
    if not got["result"]:
        steps.append({"step": "version", "result": "none", "want": how})
        return None
    found = got["found"]
    steps.append({"step": "version", "result": "song", "want": how, **found})
    return SongCandidate(title=found["title"], artist=found["artist"], method="search", pick=got,
                         confidence=0.95 if got["word"] == "proven" else 0.5)


def bring_back_if_both(s: Session, link: Link) -> None:
    """"I wanted both": the rejected one was fine, only not alone."""
    song = _last_rejected(s, link.id)
    if song and why.codes(s, song.id) & {"add_original", "add_version"}:
        song.status = "resolved"
