"""The kept sound of an item: one mp3 per item, so a retry never downloads again.

It lives in the same folder the detector's training sound uses, under the same name, so whichever
part of the app downloads first, the others find it. Deleting (setting `keep_sound` = 30days) only
ever touches files the finder saved itself, never sound of an item the owner labelled."""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app import config
from app.db.models import ItemStep, Link, LinkSong, Song, SongPlaylist, TrainingLabel
from app.db.session import get_setting

DIR = config.DATA_DIR / "detector" / "audio"
LABEL_DIR = config.DATA_DIR / "label_sound"  # reels: the part of the labelled song they play (labels.py)
KEEP_DAYS = 30


def path_for(link_id: int) -> Path:
    return DIR / f"{link_id}.mp3"


def label_path(link_id: int) -> Path:
    return LABEL_DIR / f"{link_id}.mp3"


def keep(tmp: str, link_id: int, dest: Path | None = None) -> str:
    """Move a fresh download to its place; returns where it is now."""
    dest = dest or path_for(link_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        os.remove(tmp)
    else:
        shutil.move(tmp, dest)
    return str(dest)


def long_video_s(s: Session) -> int:
    """Longest video whose sound is downloaded and predicted on (setting `long_video_min`)."""
    try:
        return int(float(get_setting(s, "long_video_min", "30") or 30) * 60)
    except ValueError:
        return 1800


def _finished(s: Session, link: Link) -> bool:
    """Nothing left to do for it: ignored, or a song from it is saved and none is open. Stricter than
    "not in Review": a song still waiting for its YouTube Music match isn't there either, and an item
    with only rejected songs may be looked at again."""
    if link.fetch_status in ("ignored", "not_music"):
        return True
    saved = exists().where(SongPlaylist.song_id == Song.id, SongPlaylist.status.in_(("added", "auto_added", "confirmed")))
    songs = s.execute(select(Song.status, saved).join(LinkSong, LinkSong.song_id == Song.id)
                      .where(LinkSong.link_id == link.id)).all()
    return any(ok for _, ok in songs) and not any(st in ("resolved", "unmatched") and not ok for st, ok in songs)


def prune(s: Session, now: datetime | None = None) -> int:
    """Delete kept sound of items finished 30 days ago, when the setting says so. An item gets a
    "finished" step the first time it's seen with nothing left to decide, and the days count from
    there; if something is open again by then, it stays. Returns how many files were deleted."""
    if (get_setting(s, "keep_sound", "all") or "all") != "30days":
        return 0
    from app.resolve import record
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    links = s.scalars(select(Link).where(
        exists().where(ItemStep.link_id == Link.id, ItemStep.step == "sound", ItemStep.result == "ok"),
        ~exists().where(TrainingLabel.link_id == Link.id))).all()
    gone = 0
    for link in links:
        if not path_for(link.id).exists():
            continue
        done = _finished(s, link)
        seen = s.scalar(select(ItemStep).where(ItemStep.link_id == link.id, ItemStep.step == "finished")
                        .order_by(ItemStep.id.desc()).limit(1))
        if not done:
            if seen and seen.result == "ok":  # open again: the days start over
                record.add(s, link.id, "finished", "none")
        elif not seen or seen.result != "ok":
            record.add(s, link.id, "finished", "ok")
        elif seen.created_at <= now - timedelta(days=KEEP_DAYS):
            path_for(link.id).unlink()
            label_path(link.id).unlink(missing_ok=True)
            record.add(s, link.id, "sound", "none", why="deleted, finished 30 days ago")
            gone += 1
        s.commit()
    return gone
