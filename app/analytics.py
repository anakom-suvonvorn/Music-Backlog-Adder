"""Dashboard analytics — read-only aggregates for the visualizations.

Kept out of the route (routes stay thin) and out of the picker (the picker
mutates pick_counter; this must not). The one interesting piece is
`_pool_chances`: it does NOT reimplement the odds — it calls the picker's own
`picker.pool_pick_info`, so the dashboard shows the exact probabilities the real
picker draws from (send-count tier curve + within-tier song-affinity weighting).
Snooze is transient state, not a setting, so it's excluded here.
"""
from __future__ import annotations

import re

from collections import Counter, defaultdict

from sqlalchemy import and_, exists, func, not_, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    Link,
    LinkSong,
    Playlist,
    PlaylistTrackCache,
    RawMention,
    Song,
    SongPlaylist,
    SourceFile,
)
from app import item_dates
from app.db.session import get_setting
from app.picker import _DECIDED, _DECIDED_SKIP, _pending_song_exists_for_link

def _fnum(val, default: float) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default

# Explore results are capped (sorted by send count) so the page stays light; the
# match COUNT is always exact.
_EXPLORE_CAP = 300

# Explore's "where is this item at" filter. Opening the dashboard defaults to `todo`, so
# it isn't mostly a list of things already dealt with.
DEFAULT_STATE = "todo"
EXPLORE_STATES = [
    ("todo", "Still to do (review + manual)"),
    ("reviewable", "In the review queue"),
    ("manual", "Needs manual (no song found)"),
    ("added", "Added to a playlist / liked"),
    ("done", "Decided (nothing left to review)"),
    ("rejected", "Has a rejected detection"),
    ("all", "All items"),
]


def _state_condition(state: str, decided: tuple[str, ...]):
    """SQL condition for one EXPLORE_STATES value. `reviewable` is the picker's own pool
    query (minus transient snooze), so it can't disagree with what review actually serves."""
    reviewable = and_(Link.fetch_status == "fetched",
                      exists(_pending_song_exists_for_link(decided)))
    manual = Link.fetch_status.in_(("needs_manual", "failed"))
    if state == "reviewable":
        return reviewable
    if state == "manual":
        return manual
    if state == "todo":
        return or_(reviewable, manual)
    if state == "added":
        return Link.id.in_(
            select(LinkSong.link_id)
            .join(SongPlaylist, SongPlaylist.song_id == LinkSong.song_id)
            .where(SongPlaylist.status.in_(("added", "auto_added"))))
    if state == "done":
        return and_(Link.fetch_status == "fetched", not_(reviewable))
    if state == "rejected":
        return Link.id.in_(
            select(LinkSong.link_id).join(Song, Song.id == LinkSong.song_id)
            .where(Song.status == "rejected"))
    return None  # "all"


_ITEM_NO = re.compile(r"#(\d+)")


def item_numbers(q: str | None) -> list[int]:
    """The item numbers in a search made only of them ("#580", "#580 #612"; the number every item
    shows, _ui/item.html item_no), else []. Plain words and numbers stay a text search."""
    q = (q or "").strip()
    if not q or _ITEM_NO.sub("", q).replace(",", "").strip():
        return []
    return [int(n) for n in _ITEM_NO.findall(q)]


def _filter_conditions(f: dict, decided: tuple[str, ...] = _DECIDED) -> list:
    """Build the WHERE clauses for the Explore filter, reusable across queries.

    Text search (`q`) spans every text surface of an item: the link's text_key
    (plain-text items), canonical_url, the raw metadata_json blob (video
    title/caption/uploader/channel/description — whatever the resolver stored),
    the user note, AND the resolved song fields (title/artist/album/context).
    """
    ids = item_numbers(f.get("q"))
    if ids:  # "#580": exactly those items, whatever the other filters say
        return [Link.id.in_(ids)]
    conds: list = []
    state_cond = _state_condition(f.get("state") or DEFAULT_STATE, decided)
    if state_cond is not None:
        conds.append(state_cond)
    if f.get("kind"):
        conds.append(Link.kind == f["kind"])
    if f.get("status"):
        conds.append(Link.fetch_status == f["status"])
    if f.get("min_sends") is not None:
        conds.append(Link.times_mentioned >= int(f["min_sends"]))
    if f.get("max_sends") is not None:
        conds.append(Link.times_mentioned <= int(f["max_sends"]))
    if f.get("date_from") or f.get("date_to"):
        # Inclusive whole days on the item's first-seen date (local time, sortable strings).
        fs = item_dates.first_seen_query().subquery()
        dated = select(fs.c.link_id)
        if f.get("date_from"):
            dated = dated.where(fs.c.first_seen >= f["date_from"])
        if f.get("date_to"):
            dated = dated.where(fs.c.first_seen < _next_day(f["date_to"]))
        conds.append(Link.id.in_(dated))
    if f.get("source_id"):
        conds.append(Link.id.in_(
            select(RawMention.link_id).where(RawMention.source_file_id == int(f["source_id"]))))
    if f.get("resolution_method"):
        conds.append(Link.id.in_(
            select(LinkSong.link_id).join(Song, Song.id == LinkSong.song_id)
            .where(Song.resolution_method == f["resolution_method"])))
    q = (f.get("q") or "").strip()
    if q:
        like = f"%{q}%"
        song_hit = (
            select(LinkSong.link_id).join(Song, Song.id == LinkSong.song_id)
            .where(or_(Song.title.ilike(like), Song.artist.ilike(like),
                       Song.album.ilike(like), Song.context.ilike(like)))
        )
        conds.append(or_(
            Link.text_key.ilike(like),
            Link.canonical_url.ilike(like),
            Link.metadata_json.ilike(like),
            Link.user_note.ilike(like),
            Link.id.in_(song_hit),
        ))
    return conds


def _next_day(day: str) -> str:
    from datetime import date, timedelta
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


EXPLORE_SORTS = [("sends", "most sent"), ("least", "least sent"), ("newest", "newest first"), ("oldest", "oldest first")]


def explore_items(s: Session, f: dict, chance_by_link: dict[int, float]) -> dict:
    """Filtered, searchable item list for the dashboard's Explore panel.

    Returns exact `total`, the top `_EXPLORE_CAP` matches by send count (each with
    its song label, kind, sends, source(s), resolution method, status, and real
    pick-chance if it's in the review pool), and by-kind / by-status breakdowns of
    the whole match set. Pick-chance stays the GLOBAL value (from the full pool) so
    the number is truthful, not a renormalized subset figure.
    """
    behavior = get_setting(s, "already_in_behavior", "confirm") or "confirm"
    conds = _filter_conditions(f, _DECIDED_SKIP if behavior == "skip" else _DECIDED)
    state = f.get("state") or DEFAULT_STATE
    # "active" = narrowed beyond what a fresh page shows (drives Clear + the breakdown).
    sort = f.get("sort") or "sends"
    active = state != DEFAULT_STATE or sort != "sends" or any(
        f.get(k) not in (None, "") for k in
        ("q", "kind", "status", "resolution_method", "source_id", "min_sends", "max_sends",
         "date_from", "date_to"))

    total = s.scalar(select(func.count()).select_from(Link).where(*conds))
    # How many of the matches Review can still show (the "Review the N still waiting" button).
    waiting = sum(1 for lid in s.scalars(select(Link.id).where(*conds)) if lid in chance_by_link)
    fs = item_dates.first_seen_query().subquery()
    order = {
        "newest": (fs.c.first_seen.is_(None), fs.c.first_seen.desc(), Link.id.desc()),
        "oldest": (fs.c.first_seen.is_(None), fs.c.first_seen.asc(), Link.id),
        "least": (Link.times_mentioned.asc(), Link.id),
    }.get(sort, (Link.times_mentioned.desc(), Link.id))
    rows = s.execute(
        select(Link, fs.c.first_seen).outerjoin(fs, fs.c.link_id == Link.id)
        .where(*conds).order_by(*order).limit(_EXPLORE_CAP)
    ).all()
    links = [lk for lk, _ in rows]
    first_seen = {lk.id: (when or "")[:16] for lk, when in rows}
    ids = [lk.id for lk in links]

    # Per-shown-link: a representative song label + how it resolved (first song wins).
    title_map: dict[int, str] = {}
    method_map: dict[int, str] = {}
    if ids:
        for lid, title, artist, method in s.execute(
            select(LinkSong.link_id, Song.title, Song.artist, Song.resolution_method)
            .join(Song, Song.id == LinkSong.song_id)
            .where(LinkSong.link_id.in_(ids))
        ).all():
            if lid not in title_map:
                lbl = (title or "(untitled)").strip()
                if artist:
                    lbl += f" — {artist.strip()}"
                title_map[lid] = lbl
                method_map[lid] = method or "—"

    # Per-shown-link: the distinct source names it came from.
    src_map: dict[int, list[str]] = defaultdict(list)
    if ids:
        for lid, name in s.execute(
            select(RawMention.link_id, SourceFile.name)
            .join(SourceFile, SourceFile.id == RawMention.source_file_id)
            .where(RawMention.link_id.in_(ids)).distinct()
        ).all():
            if name not in src_map[lid]:
                src_map[lid].append(name)

    added_ids: set[int] = set()
    if ids:
        added_ids = set(s.scalars(
            select(LinkSong.link_id)
            .join(SongPlaylist, SongPlaylist.song_id == LinkSong.song_id)
            .where(LinkSong.link_id.in_(ids),
                   SongPlaylist.status.in_(("added", "auto_added")))).all())

    items = []
    for lk in links:
        from app.web.items import item_title  # readable name, same as the bin pages
        label = title_map.get(lk.id) or item_title(lk)[0][:120]
        chance = chance_by_link.get(lk.id)
        if chance is not None:
            state_label = "to review"
        elif lk.fetch_status != "fetched":
            state_label = lk.fetch_status
        else:
            state_label = "added" if lk.id in added_ids else "decided"
        items.append({
            "id": lk.id, "t": label, "k": lk.kind, "m": lk.times_mentioned,
            "own": lk.id not in title_map, "text": lk.kind == "text",
            "u": lk.canonical_url if lk.kind != "text" else None,
            "status": lk.fetch_status, "state": state_label,
            "method": method_map.get(lk.id, "—"),
            "sources": src_map.get(lk.id, []),
            "chance": chance, "in_pool": chance is not None,
            "first": first_seen.get(lk.id) or "",
        })

    return {
        "waiting": waiting,
        "rows": items,  # NB: not "items" — Jinja's data.explore.items would hit dict.items()
        "total": total,
        "shown": len(items),
        "capped": total > len(items),
        "sort_label": dict(EXPLORE_SORTS).get(sort, "most sent"),
        "active": active,
        "by_kind": _grouped(s, Link.kind, *conds),
        "by_status": _grouped(s, Link.fetch_status, *conds),
    }


def _grouped(s: Session, col, *where) -> list[list]:
    """[[value, count], ...] for a group-by, biggest first; None -> 'unknown'."""
    q = select(col, func.count()).group_by(col).order_by(func.count().desc())
    for w in where:
        q = q.where(w)
    return [[(v if v not in (None, "") else "unknown"), c] for v, c in s.execute(q).all()]


def _primary_songs(s: Session) -> dict[int, list[str]]:
    """link_id -> ["Title — Artist", ...] for its resolved, matched songs.

    One bulk query (a few thousand rows) instead of N+1 over the pool.
    """
    rows = s.execute(
        select(LinkSong.link_id, Song.title, Song.artist)
        .join(Song, Song.id == LinkSong.song_id)
        .where(Song.status == "resolved", Song.ytmusic_video_id.is_not(None))
    ).all()
    out: dict[int, list[str]] = defaultdict(list)
    for lid, title, artist in rows:
        label = (title or "(untitled)").strip()
        if artist:
            label += f" — {artist.strip()}"
        out[lid].append(label)
    return out


def _pool_chances(s: Session, age_bias: float | None = None) -> tuple[list[dict], list[dict], float]:
    """Return (pool_items, tier_hist, stepdown). `age_bias` previews the age tilt without
    saving it; None uses the saved setting, as the real picker does.

    pool_items: one per reviewable link, sorted most-sent first, each
      {t, m, p: next-pick chance, k, n, dup, already_in}.
    tier_hist: one per distinct send-count, {m, c: #items, share: tier's total pick %}.

    The per-item chance comes from `picker.pool_pick_info` — the SAME function the
    real picker draws from — so the numbers on the dashboard are exactly the odds in
    play (song-affinity weighting and all). Snooze is ignored here (transient state),
    so this is the settings-based steady-state chance.
    """
    from app.picker import pool_pick_info

    behavior = get_setting(s, "already_in_behavior", "confirm") or "confirm"
    decided = _DECIDED_SKIP if behavior == "skip" else _DECIDED
    try:
        step = float(get_setting(s, "picker_stepdown", "0.5") or 0.5)
    except (TypeError, ValueError):
        step = 0.5

    pool = s.scalars(
        select(Link).where(
            Link.fetch_status == "fetched",
            exists(_pending_song_exists_for_link(decided)),
        )
    ).all()

    titles = _primary_songs(s)
    info = pool_pick_info(s, pool, age_bias=age_bias)  # single source of truth for the odds
    seen = item_dates.first_seen_map(s)

    items: list[dict] = []
    for lk in pool:
        songs = titles.get(lk.id) or []
        if songs:
            label = songs[0]
        else:  # a reviewable link should have a song, but be defensive
            label = f"[{lk.kind}] " + (lk.text_key or lk.canonical_url or "")[:60]
        d = info.get(lk.id, {})
        items.append({"id": lk.id, "t": label, "m": lk.times_mentioned,
                      "p": d.get("prob", 0.0), "k": lk.kind, "n": len(songs),
                      "dup": d.get("dup", 1), "already_in": bool(d.get("already_in")),
                      "d": seen[lk.id].strftime("%Y-%m-%d") if lk.id in seen else None})
    # Send-count tier stays the primary axis (higher send-count always to the LEFT);
    # WITHIN a tier, order by pick chance descending. So a low-send item boosted by
    # affinity never jumps ahead of a higher-send item — it only leads its own tier.
    items.sort(key=lambda d: (-d["m"], -d["p"], d["t"].lower()))

    # Per-tier total pick share (within-tier is no longer uniform, so we report the
    # tier's collective share rather than a single per-item chance).
    tier_share: dict[int, float] = defaultdict(float)
    tier_count: Counter = Counter()
    for lk in pool:
        tier_share[lk.times_mentioned] += info.get(lk.id, {}).get("prob", 0.0)
        tier_count[lk.times_mentioned] += 1
    tier_hist = [
        {"m": tv, "c": tier_count[tv], "share": tier_share[tv]}
        for tv in sorted(tier_count)
    ]
    return items, tier_hist, step


def _coverage_pick(ordered: list[dict], coverage: float, buffer: float) -> list[dict]:
    """Take the highest-probability items until they cover ~`coverage` of the chart,
    adding WHOLE equal-probability groups at a time (never half of a tie). The group
    that would push cumulative past `coverage + buffer` is dropped instead — unless
    nothing is included yet (so a single dominant item is always shown). `ordered` is
    already sorted by probability descending.
    """
    included: list[dict] = []
    cum = 0.0
    i, n = 0, len(ordered)
    while i < n:
        p = ordered[i]["p"]
        j = i
        while j < n and abs(ordered[j]["p"] - p) < 1e-12:  # gather this equal-prob group
            j += 1
        group = ordered[i:j]
        gsum = sum(it["p"] for it in group)
        if cum >= coverage:
            break
        if included and cum + gsum > coverage + buffer:
            break  # this group overshoots too far — drop it, accept a slight undershoot
        included.extend(group)
        cum += gsum
        i = j
    return included


def _prob_slices(s: Session, pool_items: list[dict]) -> list[dict]:
    """Donut slices of next-pick probability. Which items get their own slice vs. fold
    into "Others" depends on `others_mode`:
      - threshold: items with share >= `others_threshold` (default 1%) get a slice.
      - coverage:  the top items covering ~`others_coverage` of the chart get slices.
    """
    ordered = sorted(pool_items, key=lambda d: -d["p"])
    mode = get_setting(s, "others_mode", "threshold") or "threshold"
    if mode == "coverage":
        coverage = _fnum(get_setting(s, "others_coverage", "0.5"), 0.5)
        buffer = _fnum(get_setting(s, "others_buffer", "0.1"), 0.1)
        big = _coverage_pick(ordered, coverage, buffer)
    else:
        thr = _fnum(get_setting(s, "others_threshold", "0.01"), 0.01)
        big = [it for it in ordered if it["p"] >= thr]

    big_ids = {it["id"] for it in big}
    # `id` lets the dashboard link a slice/legend row straight to that review item;
    # the "Others" bucket has no single item, so id=None (not clickable).
    slices = [{"label": it["t"], "value": it["p"], "id": it["id"]} for it in big]
    rest_items = [it for it in ordered if it["id"] not in big_ids]
    rest = sum(it["p"] for it in rest_items)
    if rest > 0:
        slices.append({"label": f"Others ({len(rest_items)} items)", "value": rest, "id": None})
    return slices


def age_split(pool_items: list[dict]) -> dict:
    """The average first-seen date of a pick, weighted by pick chance: the age slider's effect
    in one number, since spread over ~1,500 items each bar barely moves."""
    from datetime import date
    dated = [(date.fromisoformat(it["d"]).toordinal(), it["p"]) for it in pool_items if it.get("d")]
    weight = sum(p for _, p in dated)
    if not weight:
        return {"average": None}
    return {"average": date.fromordinal(round(sum(o * p for o, p in dated) / weight)).isoformat()}


def odds_data(s: Session, age_bias: float) -> dict:
    """The odds charts for a previewed age tilt, nothing saved (dashboard slider)."""
    pool_items, tier_hist, _ = _pool_chances(s, age_bias)
    return {"pool": pool_items, "tier_hist": tier_hist,
            "prob_slices": _prob_slices(s, pool_items), "age_split": age_split(pool_items)}


def dashboard_data(s: Session, filters: dict | None = None) -> dict:
    """Everything the dashboard visualizations need, in one call.

    `filters` (optional) drives the Explore panel only — the overview charts stay
    global so the pick-chance math remains truthful.
    """
    filters = filters or {}
    stats = {
        "mentions": s.scalar(select(func.count()).select_from(Link)),
        "raw": s.scalar(select(func.count()).select_from(RawMention)),
        "songs": s.scalar(select(func.count()).select_from(Song)),
        "pending": s.scalar(select(func.count()).select_from(Link).where(Link.fetch_status == "pending")),
        "fetched": s.scalar(select(func.count()).select_from(Link).where(Link.fetch_status == "fetched")),
        "needs_manual": s.scalar(select(func.count()).select_from(Link).where(Link.fetch_status == "needs_manual")),
        "added": s.scalar(select(func.count()).select_from(SongPlaylist).where(SongPlaylist.status.in_(["added", "auto_added"]))),
    }
    # `added` counts each song-to-playlist add; these count what those adds came from.
    real_adds = SongPlaylist.status.in_(["added", "auto_added"])
    stats["songs_added"] = s.scalar(select(func.count(func.distinct(SongPlaylist.song_id))).where(real_adds))
    stats["items_added"] = s.scalar(
        select(func.count(func.distinct(LinkSong.link_id)))
        .join(SongPlaylist, SongPlaylist.song_id == LinkSong.song_id).where(real_adds))

    pool_items, tier_hist, step = _pool_chances(s)
    stats["pool"] = len(pool_items)

    # Per-source: mentions (occurrences) and distinct links reached.
    src_rows = s.execute(
        select(
            SourceFile.name,
            func.count(RawMention.id),
            func.count(func.distinct(RawMention.link_id)),
        )
        .join(RawMention, RawMention.source_file_id == SourceFile.id, isouter=True)
        .group_by(SourceFile.id)
        .order_by(func.count(RawMention.id).desc())
    ).all()
    by_source = [{"name": n, "mentions": m, "links": l} for n, m, l in src_rows]

    # Selected playlists: cached-track count + how many we've added into them.
    cache_rows = dict(
        s.execute(
            select(Playlist.name, func.count(PlaylistTrackCache.id))
            .join(PlaylistTrackCache, PlaylistTrackCache.playlist_id == Playlist.id, isouter=True)
            .where(Playlist.is_selected.is_(True))
            .group_by(Playlist.id)
        ).all()
    )
    add_rows = dict(
        s.execute(
            select(Playlist.name, func.count(SongPlaylist.id))
            .join(SongPlaylist, SongPlaylist.playlist_id == Playlist.id)
            .where(SongPlaylist.status.in_(["added", "auto_added"]))
            .group_by(Playlist.id)
        ).all()
    )
    playlists = sorted(
        [{"name": n, "cached": c, "added": add_rows.get(n, 0)} for n, c in cache_rows.items()],
        key=lambda d: -d["cached"],
    )

    by_kind = _grouped(s, Link.kind)
    link_status = _grouped(s, Link.fetch_status)
    res_method = _grouped(s, Song.resolution_method)

    # Explore panel: filtered item list. Pick-chance stays the real global value.
    chance_by_link = {it["id"]: it["p"] for it in pool_items}
    explore = explore_items(s, filters, chance_by_link)
    source_opts = [{"id": sf.id, "name": sf.name}
                   for sf in s.scalars(select(SourceFile).order_by(SourceFile.id)).all()]

    return {
        "stats": stats,
        "pool": pool_items,
        "tier_hist": tier_hist,
        "prob_slices": _prob_slices(s, pool_items),
        "stepdown": step,
        "age_bias": _fnum(get_setting(s, "pick_age_bias", "0"), 0.0),
        "pick_model": get_setting(s, "pick_model", "multiply") or "multiply",   # the slider's wording (D51)
        "age_split": age_split(pool_items),
        "by_kind": by_kind,
        "link_status": link_status,
        "song_status": _grouped(s, Song.status),
        "res_method": res_method,
        "decisions": _grouped(s, SongPlaylist.status),
        "by_source": by_source,
        "playlists": playlists,
        "explore": explore,
        "filters": {
            "q": filters.get("q", "") or "",
            "kind": filters.get("kind", "") or "",
            "resolution_method": filters.get("resolution_method", "") or "",
            "status": filters.get("status", "") or "",
            "state": filters.get("state") or DEFAULT_STATE,
            "source_id": filters.get("source_id"),
            "min_sends": filters.get("min_sends"),
            "max_sends": filters.get("max_sends"),
            "date_from": filters.get("date_from") or "",
            "date_to": filters.get("date_to") or "",
            "sort": filters.get("sort") or "sends",
        },
        "filter_options": {
            "states": EXPLORE_STATES,
            "kinds": [k for k, _ in by_kind],
            "statuses": [k for k, _ in link_status],
            "methods": [k for k, _ in res_method if k != "unknown"],
            "sources": source_opts,
            "sorts": EXPLORE_SORTS,
        },
    }
