"""Resolution runner.

For each pending link: classify -> dispatch to the right resolver -> persist
songs + link_songs. An item with a rejected song comes through here again when it's
marked (`links.look_again`, see again.py): the record says what was tried, so it goes
on from there.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models import (
    TIER_MAX,
    TIER_PURE,
    DetectorScore,
    ItemStep,
    Link,
    LinkSong,
    Song,
)
from app.db.session import get_setting
from app.resolve import again, classify, instagram, labels, listen, progress, reasons, record, share, sound, spotify, text, youtube
from app.resolve.base import FAILED, NEEDS_MANUAL, NOT_MUSIC, RESOLVED, WAITING, ResolveOutcome

# When an item that failed is tried again by itself. After the last one it stays in Manual.
_RETRY_AFTER = (timedelta(hours=1), timedelta(hours=6), timedelta(days=1))
_RETRY_GONE = (timedelta(days=1),)            # deleted or private: one more look the next day
_NO_RETRY = (reasons.NO_VIDEO,)               # trying again can't change it
_WAIT_S = 600                                 # no internet: look again after this long
_SHAZAM_WAIT_S = (60, 120, 600)               # Shazam didn't answer: the 1st, 2nd, later times
_CRASH_WAIT_S = 3600                          # a mistake in the app: a fix may be there after a restart
_SHAZAM_GIVE_UP = 8                           # this item's unanswered calls before it counts as failed


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _settle(s: Session, link: Link, outcome: ResolveOutcome) -> None:
    """Write down what was done, why it stopped, and when to try again. "It broke" is never
    "there's no song": no internet and a quiet Shazam only wait, and use up no try."""
    for st in outcome.steps:
        record.add(s, link.id, **st)
    link.finder_version = record.FINDER_VERSION
    link.stop_reason = outcome.reason
    link.retry_at = None
    if outcome.status == WAITING and outcome.reason == reasons.SHAZAM_QUIET and outcome.wait_s is None:
        s.flush()
        n = s.scalar(select(func.count()).select_from(ItemStep).where(
            ItemStep.link_id == link.id, ItemStep.step == "shazam", ItemStep.result == "failed")) or 0
        if n >= _SHAZAM_GIVE_UP:
            outcome.status = FAILED
        else:
            outcome.wait_s = _SHAZAM_WAIT_S[min(max(n, 1), len(_SHAZAM_WAIT_S)) - 1]
    if outcome.status == WAITING:  # nothing was decided yet
        link.retry_at = _now() + timedelta(seconds=outcome.wait_s or _WAIT_S)
    elif outcome.status == FAILED:
        link.fail_tries = (link.fail_tries or 0) + 1
        waits = () if outcome.reason in _NO_RETRY else _RETRY_GONE if outcome.reason == reasons.GONE else _RETRY_AFTER
        if link.fail_tries <= len(waits):
            link.retry_at = _now() + waits[link.fail_tries - 1]
        else:
            link.look_again = None  # given up: "Try again" in the Manual bin starts it anew
    else:
        link.fail_tries = None


def _dispatch(s: Session, link: Link, max_tier: int) -> ResolveOutcome:
    kind = link.kind
    read_label = get_setting(s, "read_labels", "true") == "true"
    hears = kind in ("yt_video", "yt_shorts", "ig_reel", "ig_post")
    from app.ytmusic import match
    opt = listen.options(s) if hears else None
    no = again.blocked(s, link.id)
    # Spots where Shazam already answered "don't know it": never asked twice.
    before = again.heard_before(record.steps(s, link.id), no) if hears else []
    if opt:
        opt.update(blocked=no, blocked_videos=no.videos)
    if link.look_again and (hears or link.look_again == "search"):
        steps: list[dict] = []
        kept = sound.path_for(link.id)
        path = str(kept) if kept.exists() else None
        try:
            found = (again.other_version(s, link, link.look_again, path, opt, steps) if link.look_again in ("original", "version")
                     else again.search_again(s, link, path, opt or {**match.options(s), "blocked_videos": no.videos}, steps)
                     if link.look_again == "search" else again.other_results(s, link, path, opt, steps))
        except Exception as e:  # the search broke: that says nothing about the song
            return ResolveOutcome(status=WAITING, tier_used=TIER_PURE, reason=reasons.of(e),
                                  steps=[{"step": "others", "result": "failed", "reason": reasons.of(e)}])
        if found or link.look_again != "look":
            return ResolveOutcome(status=RESOLVED if found else NEEDS_MANUAL, tier_used=TIER_PURE, songs=[found] if found else [],
                                  steps=steps, reason=None if found else reasons.NO_FIT if link.look_again == "search" else reasons.NO_ANSWER)
        for st in steps:
            record.add(s, link.id, **st)
    if kind in ("yt_video", "yt_shorts"):
        return youtube.resolve(link.canonical_url, max_tier, kind=kind, link_id=link.id, read_label=read_label,
                               opt=opt, before=before, max_s=sound.long_video_s(s))
    if kind == "yt_music":
        # Could be a single track or a whole playlist (dedup_key ytplaylist:*).
        if (link.dedup_key or "").startswith("ytplaylist:"):
            return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE,
                                  detail="youtube music playlist — expand later")
        return youtube.resolve(link.canonical_url, max_tier, kind=kind)
    if kind == "spotify":
        return spotify.resolve(link.canonical_url, max_tier)
    if kind in ("ig_reel", "ig_post"):
        strat = get_setting(s, "ig_strategy", "fingerprint_caption") or "fingerprint_caption"
        known = json.loads(link.metadata_json) if link.metadata_json else None
        return instagram.resolve(link.canonical_url, max_tier, strat, link_id=link.id, known=known,
                                 read_label=read_label, opt=opt, before=before)
    if kind == "text":
        return text.resolve(link.text_key, max_tier)
    return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE, detail=f"no resolver for {kind}")


def resolve_link(s: Session, link: Link) -> str:
    """Resolve one link; persist results; return the resulting fetch_status."""
    # Idempotency guard: if this link already produced songs (a concurrent or earlier
    # pass got here first), do NOT resolve again — re-resolving is what creates the
    # duplicate detections. Queried fresh so it sees another pass's committed rows.
    looking = link.look_again
    if looking == "mix":
        return _check_mix(s, link)
    if not looking and s.scalar(select(LinkSong.id).where(LinkSong.link_id == link.id).limit(1)):
        if link.fetch_status == "pending":
            link.fetch_status = "fetched"
        return "fetched"

    opened = None
    if share.is_share(link):
        progress.doing("opening the share link")
        opened = share.open_item(s, link)
        if opened == "merged":
            return "merged"

    link.classification = classify.classify(link.kind, link.text_key or link.canonical_url)
    if link.classification == "tip":
        link.fetch_status = "not_music"
        return "not_music"

    outcome = opened or _dispatch(s, link, TIER_MAX)
    if looking:
        # That took a while: did the owner settle it meanwhile (restored, searched by hand, ignored)?
        if s.scalar(select(Link.look_again).where(Link.id == link.id)) != looking:
            s.rollback()
            return "gone"
        _only_new(s, link, outcome)

    link.max_effort_tried = max(link.max_effort_tried, outcome.tier_used)
    if outcome.metadata:
        link.metadata_json = json.dumps(outcome.metadata, ensure_ascii=False)
    _settle(s, link, outcome)

    if outcome.status == WAITING:
        if not looking:
            link.fetch_status = "pending"
        return "waiting"

    if outcome.status == RESOLVED and outcome.songs:
        link.fetch_status, link.look_again = "fetched", None
        word = next((st["word"] for st in outcome.steps if st["step"] == "sure"), None)
        if looking in ("original", "version"):
            again.bring_back_if_both(s, link)
        _add_songs(s, link, outcome, word if word in ("twice", "once") else None)
        return "fetched"

    if outcome.status == NOT_MUSIC:
        link.fetch_status = "not_music"
        return "not_music"

    if outcome.status == FAILED:
        link.fetch_status = "failed"  # shown in Manual, and tried again at `retry_at`
        return "failed"

    # Multi-song video (compilation/mix/recommendations/etc.) with no chapters
    # → LLM multi-song extraction (if enabled).
    meta = outcome.metadata or {}
    if meta.get("is_multi_song"):
        from app.db.models import TIER_API
        from app.llm.resolver import llm_resolve
        res = llm_resolve(s, "multi_song",
                          {"title": meta.get("title", ""), "description": meta.get("description", "")},
                          difficulty=0.7)
        record.add(s, link.id, "ai", "song" if (res or {}).get("songs") else "none")
        created = 0
        for sd in (res or {}).get("songs", []):
            title = (sd.get("title") or "").strip()
            if not title:
                continue
            song = Song(title=title, artist=(sd.get("artist") or None), confidence=0.5,
                        resolution_method="llm_multisong", status="resolved",
                        max_effort_tried=TIER_API, mention_count=link.times_mentioned)
            s.add(song)
            s.flush()
            s.add(LinkSong(link_id=link.id, song_id=song.id))
            created += 1
        if created:
            link.fetch_status = "fetched"
            link.max_effort_tried = max(link.max_effort_tried, TIER_API)
            link.stop_reason = None
            return "fetched"

    link.fetch_status, link.look_again = "needs_manual", None
    return "needs_manual"


def _add_songs(s: Session, link: Link, outcome: ResolveOutcome, heard: str | None = None) -> None:
    for cand in outcome.songs:
        song = Song(
            title=cand.title,
            artist=cand.artist,
            album=cand.album,
            context=cand.context,
            confidence=cand.confidence,
            resolution_method=cand.method,
            heard=heard,
            status="resolved",
            max_effort_tried=outcome.tier_used,
            mention_count=link.times_mentioned,
        )
        s.add(song)
        s.flush()
        s.add(LinkSong(link_id=link.id, song_id=song.id))
        if cand.pick and cand.pick.get("result"):
            from app.ytmusic import match
            s.flush()
            match.store(s, song, link.id, cand.pick, cand.artist)
            match.flag_saved(s, song)


def _check_mix(s: Session, link: Link) -> str:
    """Only read a reel's label once more, for the ones read before mixes were known (D64). A mix adds its
    songs to the item; anything else leaves its songs and state as they are."""
    progress.doing("checking for a mix of songs")
    got = labels.instagram(link.canonical_url)  # slow: nothing written yet (B1)
    why = got.get("reason")
    if s.scalar(select(Link.look_again).where(Link.id == link.id)) != "mix":  # settled meanwhile
        s.rollback()
        return "gone"
    if why in (reasons.NO_INTERNET, reasons.LOGIN, reasons.BUSY):
        link.retry_at = _now() + timedelta(seconds=got.get("wait_s") or labels.ig_quiet_s() or _WAIT_S)
        return "waiting"
    link.look_again = link.retry_at = None
    if why and why != reasons.GONE:
        return link.fetch_status  # not checked: again.unchecked_mixes still lists it
    label, mix = got.get("label"), got.get("mix") or []
    meta = json.loads(link.metadata_json or "{}")
    link.metadata_json = json.dumps({**meta, "label": labels.stored(label), "mix": mix}, ensure_ascii=False)
    if not mix:
        return link.fetch_status
    record.add(s, link.id, "label", "song", mix=len(mix))
    outcome = ResolveOutcome(status=RESOLVED, tier_used=TIER_PURE, songs=labels.mix_songs(mix))
    link.look_again = "mix"  # _only_new goes by it
    _only_new(s, link, outcome)
    link.look_again = None
    if outcome.songs:
        _add_songs(s, link, outcome)
        link.fetch_status, link.stop_reason = "fetched", None
    return link.fetch_status


def _only_new(s: Session, link: Link, outcome: ResolveOutcome) -> None:
    """Looking again must bring something new: nothing that's ruled out, nothing the item already has.
    A typed text keeps its name (the text IS the search), its next result differs instead."""
    from app.ytmusic import names
    if outcome.status != RESOLVED or link.look_again in ("original", "version", "search"):
        return
    no = again.blocked(s, link.id)
    have = [t for t, in s.execute(select(Song.title).join(LinkSong, LinkSong.song_id == Song.id)
                                  .where(LinkSong.link_id == link.id, Song.status != "rejected"))]
    outcome.songs = [c for c in outcome.songs if ((c.pick or {}).get("result") or {}).get("videoId") not in (no.videos or {0})
                     and (link.kind in ("text", "spotify") or not (no(c.title, c.artist) or any(names.near(c.title, t) for t in have)))]
    if not outcome.songs:
        outcome.status, outcome.reason = NEEDS_MANUAL, reasons.NO_ANSWER


PASS_S = 60  # listening takes up to a minute per item, and a pass blocks the buttons that wait for it


def _several(s: Session, link: Link) -> None:
    """Several songs in it? The prediction is only written down: Review shows its hint, and the multi-song
    finder takes it by itself only when automatic runs are on."""
    from app.multisong.detector import model, service
    if (get_setting(s, "predict_several", "true") != "true" or link.kind not in service.VIDEO_KINDS or not model.available()
            or not sound.path_for(link.id).exists()
            or s.scalar(select(DetectorScore.id).where(DetectorScore.link_id == link.id))):
        return
    progress.doing("checking for several songs")
    try:
        service.score_link(s, link)
    except Exception as e:
        from app.logsetup import log
        log().warning("prediction failed for link %s: %s", link.id, str(e)[:160])
        s.rollback()


def due():
    """What the next pass can take: pending items, items to look at again, and failed ones whose time to be
    tried again has come (items from before 2026-12-24 have no such time, so they stay put)."""
    time_up = Link.retry_at <= _now()
    todo = or_(Link.fetch_status == "pending", Link.look_again.in_(("look", "original", "version", "search", "mix")))
    return or_(todo & or_(Link.retry_at.is_(None), time_up), (Link.fetch_status == "failed") & time_up)


def resolve_pending(s: Session, limit: int = 200, *, pass_s: float | None = PASS_S) -> dict[str, int]:
    """Resolve up to `limit` links (see `due`). New items go first, so a big "try again" never keeps
    something just sent waiting. A label check is short, and it's asked for by hand: first."""
    links = s.scalars(select(Link).where(due()).order_by(func.coalesce(Link.look_again, "") != "mix", Link.max_effort_tried >= 0, Link.times_mentioned.desc(), Link.id.desc()).limit(limit)).all()
    began = time.time()
    if links:
        from app.logsetup import log
        log().info("resolve_pending: %d link(s) to resolve", len(links))

    counts: dict[str, int] = {}
    for link in links:
        if pass_s and time.time() - began > pass_s:
            break  # the rest comes in the next pass
        # Log the CURRENT link before resolving. If the process hard-crashes mid-resolve
        # (e.g. a native ffmpeg/Shazam fault on a bad Instagram reel), this line names the
        # exact culprit — the last thing in app.log. See BUG_HISTORY B19.
        from app.logsetup import log
        link_id = link.id
        log().info("resolving link %d [%s] %s", link_id, link.kind,
                   (link.dedup_key or link.canonical_url or "")[:90])
        progress.begin(link_id, link.kind)
        try:
            status = resolve_link(s, link)
        except SQLAlchemyError:
            raise  # the database's trouble, not this item's
        except Exception:
            # One item that crashes must not hold up the queue: it's first in line again every pass (B45).
            log().exception("link %d crashed, trying it again in an hour", link_id)
            progress.crashed()
            s.rollback()
            link = s.get(Link, link_id)
            link.stop_reason, link.retry_at = reasons.CRASHED, _now() + timedelta(seconds=_CRASH_WAIT_S)
            s.commit()
            counts["crashed"] = counts.get("crashed", 0) + 1
            continue
        counts[status] = counts.get(status, 0) + 1
        # Commit per link so a slow (e.g. Instagram) resolve doesn't hold the
        # write lock for the whole batch and 500 the web requests.
        s.commit()
        if status != "merged":  # that one is gone, its messages are with the item you already had
            _several(s, link)
        progress.end(status != "waiting")
    return counts
