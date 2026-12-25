"""Tag-driven re-detection for rejected songs.

When you reject a detection and tag *why*, the tag tells us how to try again
instead of blindly bumping the effort tier. Each tag maps to a corrective method;
the result is one or more fresh `resolved` songs on the same link, ready to review
again. The rejected song stays rejected (kept as history).

Tag → action:
  remix not original / instrumental not original  -> search the ORIGINAL (strip remix/instrumental terms)
  original not remix                              -> search a remix/cover version
  multiple not just one                           -> LLM multi-song extraction from the source video
  wrong song / same name / same creator / (other) -> LLM re-resolve from the source context, avoiding the wrong hit
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import TIER_API, Link, LinkSong, RejectionTag, Song, SongRejectionTag
from app.resolve import variants


def _tags(s: Session, song_id: int) -> set[str]:
    rows = s.execute(
        select(RejectionTag.name).join(SongRejectionTag, SongRejectionTag.tag_id == RejectionTag.id)
        .where(SongRejectionTag.song_id == song_id)
    ).all()
    return {r[0].lower() for r in rows}


def _link_for(s: Session, song_id: int) -> Link | None:
    ls = s.scalar(select(LinkSong).where(LinkSong.song_id == song_id))
    return s.get(Link, ls.link_id) if ls else None


def _context(link: Link) -> str:
    meta = json.loads(link.metadata_json) if link and link.metadata_json else {}
    return (meta.get("title") or meta.get("caption") or
            (link.text_key if link else "") or (link.canonical_url if link else "") or "")


def _new_song(link: Link, title: str, *, artist: str | None = None, method: str,
              context: str | None = None) -> Song:
    return Song(title=title, artist=artist, context=context, confidence=0.4,
                resolution_method=method, status="resolved", role="detected",
                max_effort_tried=TIER_API, mention_count=link.times_mentioned)


def redetect(s: Session, song_id: int) -> dict:
    """Re-detect a rejected song using its tags. Returns {ok, created, method}."""
    rejected = s.get(Song, song_id)
    if not rejected:
        return {"ok": False, "error": "not found"}
    link = _link_for(s, song_id)
    if not link:
        return {"ok": False, "error": "no link"}
    tags = _tags(s, song_id)
    ctx = _context(link)
    created: list[Song] = []
    method = None

    def add(song: Song):
        s.add(song)
        s.flush()
        s.add(LinkSong(link_id=link.id, song_id=song.id))
        created.append(song)

    # 1) Wrong version wanted: original <-> remix/cover/instrumental.
    if {"remix not original", "instrumental not original"} & tags:
        method = "redetect:original"
        base = variants.original_query(rejected.title or "") or (rejected.title or "")
        if base:
            add(_new_song(link, base, artist=rejected.artist, method=method))
    elif "original not remix" in tags:
        method = "redetect:other-version"
        for suffix in ("remix", "cover", "acoustic"):
            add(_new_song(link, f"{(rejected.title or '').strip()} {suffix}".strip(),
                          method=method))

    # 2) Multiple songs in the source -> LLM multi-song extraction.
    elif "multiple not just one" in tags:
        method = "redetect:multisong"
        meta = json.loads(link.metadata_json) if link.metadata_json else {}
        from app.llm.resolver import llm_resolve
        res = llm_resolve(s, "multi_song",
                          {"title": meta.get("title", ctx), "description": meta.get("description", "")},
                          difficulty=0.7)
        for sd in (res or {}).get("songs", []):
            t = (sd.get("title") or "").strip()
            if t:
                add(_new_song(link, t, artist=sd.get("artist"), method=method))

    # 3) Wrong song (incl. same name / same creator) -> LLM from the source context.
    else:
        method = "redetect:llm"
        from app.llm.resolver import llm_resolve
        hint = f"{ctx}".strip()
        if "wrong song, same creator" in tags and rejected.artist:
            hint = f"{ctx} (a different song by {rejected.artist}, not '{rejected.title}')"
        elif rejected.title:
            hint = f"{ctx} (not the song '{rejected.title}')"
        res = llm_resolve(s, "clean_query", {"text": hint}, difficulty=0.8)
        if res and res.get("query"):
            add(_new_song(link, res.get("title") or res["query"], artist=res.get("artist"),
                          method=method))

    if not created:
        return {"ok": False, "method": method,
                "error": "nothing produced (try enabling AI mode in Settings, or resolve manually)"}
    # The re-detected songs need a fresh YT Music match; the worker handles it.
    return {"ok": True, "method": method, "created": len(created)}
