"""Instagram resolver — pluggable strategy (Phase 2).

Default `FingerprintCaptionStrategy`:
  0. Read Instagram's own song label (`labels.py`). A photo post is done with that: there's nothing
     to listen to, and the label is the song its uploader picked.
  1. yt-dlp (with cookies) downloads the reel's audio + metadata.
  2. The label's song compared by sound, else Shazam in up to 10 places (`listen.py`).
  3. else the label, if there is one.
  4. else a "Song - Artist" line in the caption, only if it lines up by sound.
  5. else -> needs_manual (caption kept for the review screen).

Uses tier 1 (fingerprint). Failures stay retryable at tier 2 (LLM on the caption,
Phase 3). A future `MaxScrapeStrategy` (logged-in scraping of comments/attribution)
can be selected via the `ig_strategy` setting.
"""
from __future__ import annotations

import re
from typing import Protocol

from app.db.models import TIER_LOCAL, TIER_PURE
from app.resolve import ig_fetch, labels, listen, progress, reasons, sound
from app.resolve.base import (
    FAILED,
    NEEDS_MANUAL,
    RESOLVED,
    WAITING,
    ResolveOutcome,
    SongCandidate,
)

_HASHTAG_LINE = re.compile(r"^\s*(#\S+\s*)+$")
_SONG_HINT = re.compile(r"\s[-–—]\s|\bby\b", re.IGNORECASE)


def parse_caption_song(caption: str) -> str | None:
    """Very light heuristic: a short non-hashtag line shaped like 'Song - Artist'."""
    for line in (caption or "").splitlines():
        line = line.strip()
        if not line or _HASHTAG_LINE.match(line) or line.startswith("#"):
            continue
        if _SONG_HINT.search(line) and 3 <= len(line) <= 80 and "http" not in line:
            return re.sub(r"\s{2,}", " ", line)
    return None


class IgStrategy(Protocol):
    def resolve(self, canonical_url: str, max_tier: int, link_id: int | None = None,
                known: dict | None = None, read_label: bool = True, opt: dict | None = None,
                before: list[float] = ()) -> ResolveOutcome: ...


class FingerprintCaptionStrategy:
    def resolve(self, canonical_url: str, max_tier: int, link_id: int | None = None,
                known: dict | None = None, read_label: bool = True, opt: dict | None = None,
                before: list[float] = ()) -> ResolveOutcome:
        """`link_id`: where the sound is kept. `known`: what an earlier try already read about the
        item. With both there, nothing is downloaded again."""
        steps: list[dict] = []

        def end(status: str, reason: str | None = None, **kw) -> ResolveOutcome:
            return ResolveOutcome(status=status, reason=reason, steps=steps, **kw)

        # A reel always needs Shazam, so while it's quiet there's no point in opening one.
        post = "/p/" in canonical_url
        if not post and (quiet := ig_fetch.shazam_quiet_s()):
            return end(WAITING, reasons.SHAZAM_QUIET, tier_used=TIER_PURE, wait_s=quiet)

        def by_label(label: dict, meta: dict, pick: dict | None = None) -> ResolveOutcome:
            cand = SongCandidate(title=label["title"], artist=label.get("artist"), confidence=0.8, method="label", pick=pick)
            return end(RESOLVED, tier_used=TIER_PURE, songs=[cand], metadata=meta, detail="Instagram's song label")

        kept = sound.path_for(link_id) if link_id is not None else None
        label = (known or {}).get("label")  # an earlier try read it already
        if "label" not in (known or {}) and ig_fetch.cookies_available() and (post or read_label):
            progress.doing("reading the song label")
            got = labels.instagram(canonical_url)
            label, why = got.get("label"), got.get("reason")
            steps.append({"step": "label", "result": "failed" if why else "song" if label or got.get("mix") else "none", "reason": why,
                          **({"mix": len(got["mix"])} if got.get("mix") else {}),
                          "error": got.get("error"), "title": (label or {}).get("title"), "artist": (label or {}).get("artist")})
            if why == reasons.NO_INTERNET:
                return end(WAITING, why, tier_used=TIER_PURE)
            if why == reasons.GONE:
                return end(FAILED, why, tier_used=TIER_PURE, detail=got["error"])
            if why and post:  # without the answer a post can't go on; a reel can still be listened to
                return end(WAITING if got.get("wait_s") else FAILED, why, tier_used=TIER_PURE, detail=got["error"],
                           wait_s=got.get("wait_s"))
            if not why:
                known = {**(known or {}), "label": labels.stored(label)}
                if got.get("mix"):  # Instagram lists them all: nothing to listen for. A second look does listen.
                    return end(RESOLVED, tier_used=TIER_PURE, detail="Instagram's list of songs",
                               metadata={**got["meta"], "label": None, "mix": got["mix"]},
                               songs=[SongCandidate(title=m["title"], artist=m["artist"], confidence=0.8, method="mix") for m in got["mix"]])
                if got["photo"]:
                    meta = {**got["meta"], "label": known["label"]}
                    if not label:
                        return end(NEEDS_MANUAL, reasons.NO_ANSWER, tier_used=TIER_PURE, metadata=meta)
                    clip = labels.song_part(label) if kept and not kept.exists() else None
                    if clip:
                        sound.keep(clip, link_id)
                        steps.append({"step": "sound", "result": "ok", "of": "the part the post plays"})
                    return by_label(label, meta)
                if label:
                    # There's a video, so its own sound is kept as always; the song's part is for the owner's ears.
                    if post:
                        known["label"]["video"] = True
                    part = labels.song_part(label) if link_id is not None else None
                    if part:
                        sound.keep(part, link_id, sound.label_path(link_id))

        if kept and kept.exists() and (known or {}).get("source") == "instagram":
            meta, audio, tmp = dict(known), str(kept), None
        else:
            if not ig_fetch.cookies_available():
                steps.append({"step": "download", "result": "failed", "reason": reasons.LOGIN,
                              "error": "no instagram_cookies.txt"})
                return end(NEEDS_MANUAL, reasons.LOGIN, tier_used=TIER_PURE, detail="no instagram_cookies.txt")
            progress.doing("getting the sound")
            info, tmp, reason, error = ig_fetch.fetch_reel(canonical_url)
            steps.append({"step": "download", "result": "failed" if reason else "ok", "reason": reason, "error": error})
            if info is None:
                status = WAITING if reason == reasons.NO_INTERNET else FAILED
                return end(status, reason, tier_used=TIER_PURE, detail=error)
            meta = {
                "title": info.get("title"),
                "uploader": info.get("uploader"),
                "caption": info.get("description") or "",
                "source": "instagram",
            }
            if "label" in (known or {}):
                meta["label"] = known["label"]
            audio = tmp
            if tmp and link_id is not None:
                audio, tmp = sound.keep(tmp, link_id), None
                steps.append({"step": "sound", "result": "ok"})
        caption = meta.get("caption") or ""

        no = (opt or {}).get("blocked")
        if label and no and no(label["title"], label.get("artist")):
            label = None
        guesses = [SongCandidate(title=label["title"], artist=label.get("artist"), method="label")] if label else []
        try:
            try:
                found, also = listen.find(audio, opt or listen.DEFAULTS, steps, guesses, before) if audio else (None, None)
            except listen.ShazamSilent as e:
                return end(WAITING, e.args[0], tier_used=TIER_PURE, metadata=meta, detail=e.args[1])
            if found:
                if also:
                    meta["also_heard"] = also
                found.evidence = caption[:80] or meta.get("uploader")
                return end(RESOLVED, tier_used=TIER_LOCAL, songs=[found], metadata=meta, detail="identified by sound")

            if label:
                return by_label(label, meta, guesses[0].pick if guesses else None)

            # A caption only suggests a song: believed as it was, it was wrong nearly as often as right (14 to 11).
            cap_song = parse_caption_song(caption)
            cand = SongCandidate(title=cap_song, confidence=0.95, method="ig_caption", evidence=cap_song) if cap_song else None
            if cand and audio:
                listen.look_up(cand, audio, opt or listen.DEFAULTS, steps)
            good = bool(cand) and listen.proven(cand)
            steps.append({"step": "caption", "result": "song" if good else "none", "title": cap_song,
                          "why": "doesn't line up" if cand and not good else None})
            if good:
                found = cand.pick["found"]
                cand.title, cand.artist = found["title"], found["artist"]
                return end(RESOLVED, tier_used=TIER_LOCAL, songs=[cand], metadata=meta, detail="caption, proven by sound")

            # Nothing automatic — manual review with the reel + caption.
            return end(NEEDS_MANUAL, reasons.NO_ANSWER if audio else reasons.NO_VIDEO, tier_used=TIER_LOCAL,
                       metadata=meta, detail="no fingerprint/caption match")
        finally:
            ig_fetch.cleanup(tmp)


class ManualStrategy:
    """Fallback when fingerprinting isn't desired/available."""

    def resolve(self, canonical_url: str, max_tier: int, link_id: int | None = None,
                known: dict | None = None, read_label: bool = True, opt: dict | None = None,
                before: list[float] = ()) -> ResolveOutcome:
        return ResolveOutcome(status=NEEDS_MANUAL, tier_used=TIER_PURE,
                              detail="instagram: manual review")


def get_strategy(name: str) -> IgStrategy:
    if name == "fingerprint_caption":
        return FingerprintCaptionStrategy()
    # max_scrape lands in Phase 4; fall back to fingerprint for now.
    return FingerprintCaptionStrategy()


def resolve(canonical_url: str, max_tier: int, strategy_name: str = "fingerprint_caption",
            link_id: int | None = None, known: dict | None = None, read_label: bool = True, opt: dict | None = None,
                before: list[float] = ()) -> ResolveOutcome:
    return get_strategy(strategy_name).resolve(canonical_url, max_tier, link_id, known, read_label, opt, before)
