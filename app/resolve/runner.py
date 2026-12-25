"""Resolution runner.

For each pending link: classify -> dispatch to the right resolver -> persist
songs + link_songs, update effort/exhaustion state. Drives escalating retry:
re-running a needs_manual link attempts tiers above what was already tried, and
only marks `manual_only` once the top tier (TIER_API) itself has failed.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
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
from app.resolve import classify, instagram, listen, reasons, record, sound, spotify, text, youtube
from app.resolve.base import FAILED, NEEDS_MANUAL, NOT_MUSIC, RESOLVED, WAITING, ResolveOutcome

# When an item that failed is tried again by itself. After the last one it stays in Manual.
_RETRY_AFTER = (timedelta(hours=1), timedelta(hours=6), timedelta(days=1))
_RETRY_GONE = (timedelta(days=1),)            # deleted or private: one more look the next day
_NO_RETRY = (reasons.NO_VIDEO,)               # trying again can't change it
_WAIT_S = 600                                 # no internet: look again after this long
_SHAZAM_WAIT_S = (60, 120, 600)               # Shazam didn't answer: the 1st, 2nd, later times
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
    if outcome.status == WAITING:
        link.retry_at = _now() + timedelta(seconds=outcome.wait_s or _WAIT_S)
    elif outcome.status == FAILED:
        link.fail_tries = (link.fail_tries or 0) + 1
        waits = () if outcome.reason in _NO_RETRY else _RETRY_GONE if outcome.reason == reasons.GONE else _RETRY_AFTER
        if link.fail_tries <= len(waits):
            link.retry_at = _now() + waits[link.fail_tries - 1]
    else:
        link.fail_tries = None


def _dispatch(s: Session, link: Link, max_tier: int) -> ResolveOutcome:
    kind = link.kind
    read_label = get_setting(s, "read_labels", "true") == "true"
    hears = kind in ("yt_video", "yt_shorts", "ig_reel", "ig_post")
    opt = listen.options(s) if hears else None
    # Spots where Shazam already answered "don't know it": never asked twice.
    before = [st["at"] for st in record.steps(s, link.id)
              if st["step"] == "shazam" and st["result"] == "none" and isinstance(st.get("at"), (int, float))] if hears else []
    if kind in ("yt_video", "yt_shorts"):
        return youtube.resolve(link.canonical_url, max_tier, kind=kind, link_id=link.id, read_label=read_label,
                               opt=opt, before=before, max_s=sound.long_video_s(s))
    if kind == "yt_music":
        # Could be a single track or a whole playlist (dedup_key ytplaylist:*).
        if (link.dedup_key or "").startswith("ytplaylist:"):
            return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE,
                                  detail="youtube music playlist — expand later")
        return youtube.resolve(link.canonical_url, max_tier)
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
    if s.scalar(select(LinkSong.id).where(LinkSong.link_id == link.id).limit(1)):
        if link.fetch_status == "pending":
            link.fetch_status = "fetched"
        return "fetched"

    link.classification = classify.classify(link.kind, link.text_key or link.canonical_url)
    if link.classification == "tip":
        link.fetch_status = "not_music"
        return "not_music"

    # Escalating retry: attempt tiers above what's already been tried.
    max_tier = TIER_MAX
    outcome = _dispatch(s, link, max_tier)

    link.max_effort_tried = max(link.max_effort_tried, outcome.tier_used)
    if outcome.metadata:
        link.metadata_json = json.dumps(outcome.metadata, ensure_ascii=False)
    _settle(s, link, outcome)

    if outcome.status == WAITING:
        link.fetch_status = "pending"
        return "waiting"

    if outcome.status == RESOLVED and outcome.songs:
        link.fetch_status = "fetched"
        for cand in outcome.songs:
            song = Song(
                title=cand.title,
                artist=cand.artist,
                album=cand.album,
                context=cand.context,
                confidence=cand.confidence,
                resolution_method=cand.method,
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

    # NEEDS_MANUAL: retryable unless the top tier itself was attempted.
    link.fetch_status = "needs_manual"
    if link.max_effort_tried >= TIER_MAX:
        link.resolution_exhausted = True
    return "needs_manual"


PASS_S = 60  # listening takes up to a minute per item, and a pass blocks the buttons that wait for it


def _several(s: Session, link: Link) -> None:
    """Several songs in it? The prediction is only written down: Review shows its hint, and the multi-song
    finder takes it by itself only when automatic runs are on."""
    from app.multisong.detector import model, service
    if (get_setting(s, "predict_several", "true") != "true" or link.kind not in service.VIDEO_KINDS or not model.available()
            or not sound.path_for(link.id).exists()
            or s.scalar(select(DetectorScore.id).where(DetectorScore.link_id == link.id))):
        return
    try:
        service.score_link(s, link)
    except Exception as e:
        from app.logsetup import log
        log().warning("prediction failed for link %s: %s", link.id, str(e)[:160])
        s.rollback()


def resolve_pending(s: Session, limit: int = 200, *, include_retryable: bool = False,
                    pass_s: float | None = PASS_S) -> dict[str, int]:
    """Resolve up to `limit` links. By default fresh (pending) links and failed ones whose time to be
    tried again has come (items from before 2026-12-24 have no such time, so they stay put);
    set include_retryable to also re-attempt non-exhausted needs_manual links
    (the 'run bin at higher effort' action)."""
    due = Link.retry_at <= _now()
    q = select(Link).where(or_((Link.fetch_status == "pending") & or_(Link.retry_at.is_(None), due),
                               (Link.fetch_status == "failed") & due))
    if include_retryable:
        q = select(Link).where(
            Link.fetch_status.in_(["pending", "needs_manual", "failed"]),
            Link.resolution_exhausted.is_(False),
        )
    links = s.scalars(q.order_by(Link.times_mentioned.desc(), Link.id.desc()).limit(limit)).all()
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
        log().info("resolving link %d [%s] %s", link.id, link.kind,
                   (link.dedup_key or link.canonical_url or "")[:90])
        status = resolve_link(s, link)
        counts[status] = counts.get(status, 0) + 1
        # Commit per link so a slow (e.g. Instagram) resolve doesn't hold the
        # write lock for the whole batch and 500 the web requests.
        s.commit()
        _several(s, link)
    return counts
