"""Weighted random picker for the review loop.

Two forces shape which item you see next:

1. **Send-count tiers (rarity curve).** The user's habit: re-sending something in
   LINE = wanting it more. Items are grouped into send-count tiers, and tiers are
   picked with a geometric curve — the highest send-count tier is favoured, each
   step down multiplied by `(1 - picker_stepdown)`. This splits the total
   probability *between* tiers. (There is only ONE curve knob: `picker_stepdown`.
   An earlier `picker_top_chance` was removed because it cancels out under
   normalization and had no effect — see DECISIONS D20.)

2. **Within-tier weighting (song affinity).** Instead of picking uniformly inside
   a tier, each item gets a weight so the tier's probability is split unevenly:
   - **Popularity:** if the same detected song is reached by several still-pending
     items (you saved it many times across different videos), every one of those
     items is boosted — `weight = 1 + (dup_count - 1) * pick_dup_bonus`.
   - **Already-in penalty:** if the detected song is already in a selected
     playlist, its weight is multiplied by `pick_already_in_factor` (< 1) so it
     shows up less — but NOT zero, because the detection might be wrong and you
     still want a chance to fix it.

Weights are computed over the *candidate pool only* (undecided items), and the
per-tier totals stay fixed, so tiers keep their overall share. `pool_pick_info`
is the single source of truth for the final per-item probability — the picker
draws from it, and the dashboard displays it, so the two never diverge.

That is the **"tiers"** model (setting `pick_model`). The default since 2026-12-18 is
**"multiply"** (D51): every item's weight is one product,
`age part × sends ^ pick_send_power × same-song part × already-in part`, and its chance is its
weight over the sum. Nothing is all-or-nothing: a sent-once item still comes up, more sends
still count, and age leans without taking over. See `multiply_odds`.
"""
from __future__ import annotations

import random
from collections import Counter, defaultdict
from datetime import datetime, timezone

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.db.models import Link, LinkSong, Playlist, Song, SongPlaylist
from app.db.session import get_setting, set_setting

# A song is "decided" (won't show in review) once it has a playlist row in one of
# these states. "confirmed" = user acknowledged it's already filed where it is.
_DECIDED = ("added", "auto_added", "rejected", "confirmed")
# In "skip" mode, simply being already in a playlist also counts as done.
_DECIDED_SKIP = _DECIDED + ("already_present",)


def _fsetting(s: Session, key: str, default: float) -> float:
    try:
        return float(get_setting(s, key, str(default)) or default)
    except (TypeError, ValueError):
        return default


def _pending_song_exists_for_link(decided: tuple[str, ...]):
    return (
        select(LinkSong)
        .join(Song, Song.id == LinkSong.song_id)
        .where(
            LinkSong.link_id == Link.id,
            Song.status == "resolved",
            Song.ytmusic_video_id.is_not(None),  # only show fully-matched, playable songs
            ~exists().where(
                (SongPlaylist.song_id == Song.id) & (SongPlaylist.status.in_(decided))
            ),
        )
    )


def pick_counter(s: Session) -> int:
    return int(get_setting(s, "pick_counter", "0") or 0)


def candidate_links(s: Session, source_file_id: int | None = None) -> list[Link]:
    """Links that are fetched, still have a pending song, and aren't snoozed."""
    from sqlalchemy import or_

    behavior = get_setting(s, "already_in_behavior", "confirm") or "confirm"
    decided = _DECIDED_SKIP if behavior == "skip" else _DECIDED
    now = datetime.now(timezone.utc)
    counter = pick_counter(s)
    q = select(Link).where(
        Link.fetch_status == "fetched",
        exists(_pending_song_exists_for_link(decided)),
        or_(Link.snoozed_until_ts.is_(None), Link.snoozed_until_ts <= now),
        or_(Link.snoozed_until_pick.is_(None), Link.snoozed_until_pick <= counter),
    )
    links = s.scalars(q).all()
    if source_file_id is not None:
        links = [
            lk for lk in links
            if any(m.source_file_id == source_file_id for m in lk.mentions)
        ]
    return links


def pool_pick_info(
    s: Session,
    links: list[Link],
    *,
    step: float | None = None,
    dup_bonus: float | None = None,
    already_factor: float | None = None,
    age_bias: float | None = None,
) -> dict[int, dict]:
    """Per-link pick probability + the factors behind it, for the given pool.

    Returns `{link_id: {prob, weight, dup, already_in, vid}}`. `prob` is the real
    chance that link is the next item served (all probs sum to ~1). Shared by
    `pick_next` (draws from it) and the dashboard (displays it) so they can't drift.

    `dup` = how many pool links resolve to the SAME song (by videoId); `already_in`
    = the representative song is already in a selected playlist. Reads the picker
    settings when the numeric args are omitted. `age_bias` (-1..1, setting `pick_age_bias`)
    then tilts the odds toward older or newer items; see `apply_age_bias`.
    """
    behavior = get_setting(s, "already_in_behavior", "confirm") or "confirm"
    decided = _DECIDED_SKIP if behavior == "skip" else _DECIDED
    if step is None:
        step = _fsetting(s, "picker_stepdown", 0.5)
    if dup_bonus is None:
        dup_bonus = _fsetting(s, "pick_dup_bonus", 1.0)
    if already_factor is None:
        already_factor = _fsetting(s, "pick_already_in_factor", 0.5)

    link_ids = [lk.id for lk in links]
    info: dict[int, dict] = {
        lid: {"vid": None, "dup": 1, "already_in": False, "weight": 1.0, "prob": 0.0}
        for lid in link_ids
    }

    if link_ids:
        # Representative pending song per link = first resolved+matched+undecided song.
        rep_song: dict[int, int] = {}
        rep_vid: dict[int, str] = {}
        rows = s.execute(
            select(LinkSong.link_id, Song.id, Song.ytmusic_video_id)
            .join(Song, Song.id == LinkSong.song_id)
            .where(
                LinkSong.link_id.in_(link_ids),
                Song.status == "resolved",
                Song.ytmusic_video_id.is_not(None),
                ~exists().where(
                    (SongPlaylist.song_id == Song.id) & (SongPlaylist.status.in_(decided))
                ),
            )
            .order_by(LinkSong.link_id, Song.id)
        ).all()
        for lid, sid, vid in rows:
            if lid not in rep_song:
                rep_song[lid] = sid
                rep_vid[lid] = vid

        # Which representative songs are already in a selected playlist.
        rep_sids = set(rep_song.values())
        already: set[int] = set()
        if rep_sids:
            already = {
                sid for (sid,) in s.execute(
                    select(SongPlaylist.song_id)
                    .join(Playlist, Playlist.id == SongPlaylist.playlist_id)
                    .where(
                        SongPlaylist.song_id.in_(rep_sids),
                        SongPlaylist.status == "already_present",
                        Playlist.is_selected.is_(True),
                    )
                ).all()
            }

        # How many pool links share each detected song (by videoId).
        vid_count = Counter(v for v in rep_vid.values() if v)
        for lid in link_ids:
            vid = rep_vid.get(lid)
            info[lid]["vid"] = vid
            info[lid]["dup"] = vid_count.get(vid, 1) if vid else 1
            info[lid]["already_in"] = rep_song.get(lid) in already

    # Weight = popularity boost, then already-in penalty.
    for lid in link_ids:
        d = info[lid]
        w = 1.0 + (d["dup"] - 1) * dup_bonus
        if d["already_in"]:
            w *= already_factor
        d["weight"] = max(w, 1e-9)

    # Tier share (send-count curve) split within-tier by weight; per-tier totals fixed.
    tiers: dict[int, list[int]] = defaultdict(list)
    for lk in links:
        tiers[lk.times_mentioned].append(lk.id)
    tier_values = sorted(tiers, reverse=True)
    tier_w = [(1.0 - step) ** i for i in range(len(tier_values))]
    ttot = sum(tier_w) or 1.0
    for i, tv in enumerate(tier_values):
        p_tier = tier_w[i] / ttot
        wsum = sum(info[l]["weight"] for l in tiers[tv]) or 1.0
        for l in tiers[tv]:
            info[l]["prob"] = p_tier * info[l]["weight"] / wsum

    if age_bias is None:
        age_bias = _fsetting(s, "pick_age_bias", 0.0)
    if (get_setting(s, "pick_model", "multiply") or "multiply") == "multiply":
        seen = {}
        if age_bias and link_ids:
            from app.item_dates import first_seen_map
            seen = first_seen_map(s)
        multiply_odds(info, {lk.id: lk.times_mentioned or 1 for lk in links}, seen, age_bias,
                      _fsetting(s, "pick_send_power", 1.0), get_setting(s, "pick_age_by", "time") or "time")
        return info

    if age_bias and link_ids:
        from app.item_dates import first_seen_map
        seen = first_seen_map(s)
        tilted = apply_age_bias({l: info[l]["prob"] for l in link_ids}, seen, age_bias)
        for l in link_ids:
            info[l]["prob"] = tilted[l]
    return info


# Far end of "Random leans to" in the multiply model: the item at the favoured end is this many
# times as likely as the middle one, so oldest vs newest is its square (30 -> 900x).
MAX_AGE_RATIO = 30.0


def age_position(ids: list[int], when: dict, by: str = "time") -> dict[int, float]:
    """Where each item sits in age, from -1 (newest) to +1 (oldest). `by` "time": in a straight
    line of time between the newest and oldest first-sent dates (a quiet year spans more than a
    busy week: the owner's intent, "old or newly added stuff"). "order": each item one step,
    items sent at the same moment sharing a step. Items with no date sit in the middle (0)."""
    dated = {l: when[l].timestamp() for l in ids if when.get(l)}
    pos = {l: 0.0 for l in ids}
    if len(dated) < 2:
        return pos
    if by == "order":
        stamps = sorted(set(dated.values()))
        rank = {t: i for i, t in enumerate(stamps)}
        last = max(len(stamps) - 1, 1)
        for l, t in dated.items():
            pos[l] = 1.0 - 2.0 * rank[t] / last
        return pos
    lo, hi = min(dated.values()), max(dated.values())
    if hi == lo:
        return pos
    for l, t in dated.items():
        pos[l] = 1.0 - 2.0 * (t - lo) / (hi - lo)
    return pos


def age_ratio(bias: float) -> float:
    """The slider (-1..1) as "the favoured end is R times the middle": 1 at the middle (off),
    MAX_AGE_RATIO at either end."""
    return MAX_AGE_RATIO ** min(1.0, abs(bias))


def multiply_odds(info: dict[int, dict], sends: dict[int, int], when: dict, bias: float,
                  send_power: float, by: str = "time") -> None:
    """The multiply model (D51), in place: each item's `weight` (already holding its same-song
    and already-in parts) is multiplied by its age part `R ^ position` (R from `age_ratio`;
    position from `age_position`, flipped when leaning newer) and its sends part
    `sends ^ send_power`; `prob` = weight / sum. Never negative, never zero, and the middle
    item's age part is exactly 1."""
    ids = list(info)
    pos = age_position(ids, when, by) if bias else {}
    r = age_ratio(bias)
    sign = 1.0 if bias > 0 else -1.0
    for l in ids:
        age = r ** (sign * pos.get(l, 0.0)) if bias else 1.0
        info[l]["age"] = age
        info[l]["weight"] = max(info[l]["weight"] * age * max(sends.get(l, 1), 1) ** send_power, 1e-12)
    total = sum(info[l]["weight"] for l in ids) or 1.0
    for l in ids:
        info[l]["prob"] = info[l]["weight"] / total


def apply_age_bias(probs: dict[int, float], when: dict, bias: float) -> dict[int, float]:
    """Tilt pick chances toward older (bias > 0) or newer (bias < 0) items. (D30)

    `abs(bias)` is the share of picks that follow age: the result is
    `(1 - |bias|) * normal chance + |bias| * age chance`, where the age chance rises in a
    straight line with how long ago an item was first seen (by time, not list position):
    the oldest item gets the most, the newest none. So 0 changes nothing, 0.5 means half
    the picks follow the usual odds and half favour older items, and 1 means age alone
    decides. Mixing rather than adding a fixed bonus per item keeps the slider meaningful
    with ~1,500 items: a per-item bonus sized to the top chance flattened every odd at 1%.
    An item with no date gets no age chance.
    """
    share = min(1.0, abs(bias))
    times = {l: when[l].timestamp() for l in probs if when.get(l)}
    if not share or len(times) < 2 or max(times.values()) == min(times.values()):
        return dict(probs)
    lo, hi = min(times.values()), max(times.values())
    lean = {l: ((hi - t) if bias > 0 else (t - lo)) / (hi - lo) for l, t in times.items()}
    total_lean = sum(lean.values()) or 1.0
    return {l: (1 - share) * p + share * lean.get(l, 0.0) / total_lean for l, p in probs.items()}


def pick_next(s: Session, source_file_id: int | None = None) -> Link | None:
    links = candidate_links(s, source_file_id)
    if not links:
        return None
    # Count this as an item shown (drives the items-mode snooze delay).
    set_setting(s, "pick_counter", str(pick_counter(s) + 1))

    info = pool_pick_info(s, links)
    weights = [info[lk.id]["prob"] for lk in links]
    if sum(weights) <= 0:  # degenerate (e.g. all weights zero) — fall back to uniform
        return random.choice(links)
    # A single weighted draw over `prob` == the two-step (tier then within-tier) draw.
    return random.choices(links, weights=weights, k=1)[0]
