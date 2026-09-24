"""Playlist-suggestion ranking (pure code, no LLM).

Ranks the user's selected playlists for a given song by how often songs with the
same features (artist, context) have gone into each playlist — seeded by the
one-time bootstrap from existing playlists, then refined by live add/reject
decisions. The review UI always shows *all* selected playlists; this just floats
the likely targets to the top.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Playlist, Song, SuggestionStat


def _features(song: Song) -> list[tuple[str, str]]:
    feats: list[tuple[str, str]] = []
    if song.artist:
        for a in song.artist.split(","):
            a = a.strip().lower()
            if a:
                feats.append(("artist", a))
    if song.context:
        feats.append(("context", song.context.strip().lower()))
    return feats


def rank_playlists(s: Session, song: Song) -> list[tuple[Playlist, float]]:
    """Return all selected playlists with a relevance score, highest first."""
    playlists = s.scalars(select(Playlist).where(Playlist.is_selected.is_(True))).all()
    feats = _features(song)
    scores: dict[int, float] = {pl.id: 0.0 for pl in playlists}

    if feats:
        conds = [
            (SuggestionStat.feature_type == ft) & (SuggestionStat.feature_value == fv)
            for ft, fv in feats
        ]
        cond = conds[0]
        for c in conds[1:]:
            cond = cond | c
        for stat in s.scalars(select(SuggestionStat).where(cond)).all():
            if stat.playlist_id in scores:
                # baseline (from existing playlist contents) + live evidence
                scores[stat.playlist_id] += (
                    stat.bootstrap_count + stat.add_count - 0.5 * stat.reject_count
                )

    ranked = sorted(playlists, key=lambda pl: scores[pl.id], reverse=True)
    return [(pl, scores[pl.id]) for pl in ranked]


def record_decision(s: Session, song: Song, playlist_id: int, added: bool) -> None:
    """Update live suggestion stats from a user decision."""
    for ft, fv in _features(song):
        # One row per (feature, playlist); don't filter by source (the unique key
        # doesn't include it). Upsert and bump the live add/reject counters.
        stat = s.scalar(
            select(SuggestionStat).where(
                SuggestionStat.feature_type == ft,
                SuggestionStat.feature_value == fv,
                SuggestionStat.playlist_id == playlist_id,
            )
        )
        if not stat:
            stat = SuggestionStat(
                feature_type=ft, feature_value=fv, playlist_id=playlist_id,
                bootstrap_count=0, add_count=0, reject_count=0,
            )
            s.add(stat)
            s.flush()  # materialize so a later same-key lookup in this txn finds it
        if added:
            stat.add_count += 1
        else:
            stat.reject_count += 1
