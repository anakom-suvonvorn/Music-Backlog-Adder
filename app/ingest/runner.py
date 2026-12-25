"""Ingest runner: parse a source -> persist raw_mentions (idempotent) ->
normalize + dedup into links with send-count aggregation.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import ROOT
from app.db.models import Link, RawMention, SourceFile
from app.ingest import iphone, line, obsidian
from app.ingest.base import ParsedMention
from app.normalize.urls import NormalizedLink, normalize_item

PARSERS: dict[str, Callable[[str], Iterator[ParsedMention]]] = {
    "line": line.parse,
    "obsidian": obsidian.parse,
    "iphone": iphone.parse,
}


def _resolve_path(path: str) -> str:
    """Source paths are stored relative to the project root; resolve to absolute."""
    import os

    if os.path.isabs(path):
        return path
    return str(ROOT / path)


def _get_or_create_link(s: Session, norm: NormalizedLink) -> Link:
    link = s.scalar(select(Link).where(Link.dedup_key == norm.dedup_key))
    if link is None:
        link = Link(
            kind=norm.kind,
            canonical_url=norm.canonical_url,
            text_key=norm.text_key,
            dedup_key=norm.dedup_key,
            times_mentioned=0,
            priority_score=0.0,
        )
        s.add(link)
        s.flush()  # assign id
    return link


def record_mention(s: Session, source: SourceFile, pm: ParsedMention, content_hash: str,
                   weight: int = 1) -> tuple[Link, bool]:
    """Store one entry and count it toward its item: normalise + dedup into a Link, add `weight`
    sends (1 for an imported line; Quick add's "Want" can make it more, D50), merge the entry's
    note into the item's note. Returns (link, whether the item is new)."""
    norm = normalize_item(pm.raw_text)
    link = _get_or_create_link(s, norm)
    is_new = link.times_mentioned == 0
    link.times_mentioned += weight
    link.priority_score = float(link.times_mentioned)

    if pm.user_note:
        note = pm.user_note.strip()
        if note and (not link.user_note or note not in link.user_note):
            link.user_note = (link.user_note + " | " + note) if link.user_note else note

    s.add(
        RawMention(
            source_file_id=source.id,
            raw_text=pm.raw_text,
            extracted_url=norm.canonical_url,
            msg_timestamp=pm.msg_timestamp,
            line_ref=pm.line_ref,
            content_hash=content_hash,
            weight=weight,
            link_id=link.id,
        )
    )
    return link, is_new


def import_source(s: Session, source: SourceFile) -> dict[str, int]:
    """Import one source file. Returns counts. Safe to re-run (idempotent)."""
    parser = PARSERS.get(source.kind)
    if parser is None:
        raise ValueError(f"No parser for source kind: {source.kind}")

    path = _resolve_path(source.path)
    existing_hashes = set(
        s.scalars(
            select(RawMention.content_hash).where(RawMention.source_file_id == source.id)
        ).all()
    )

    new_mentions = 0
    new_links = 0
    seen_this_run: set[str] = set()
    line_info = None
    if source.kind == "line":   # whose messages to read: the setting, or worked out from the file (D53)
        from app.db.session import get_setting
        mentions, line_info = line.read(path, get_setting(s, "line_sender_name", "") or None)
    else:
        mentions = list(parser(path))

    for pm in mentions:
        h = pm.content_hash(str(source.id))
        if h in existing_hashes or h in seen_this_run:
            continue
        seen_this_run.add(h)

        link, is_new = record_mention(s, source, pm, h)
        new_links += is_new
        new_mentions += 1

    source.last_imported_at = datetime.now(timezone.utc)
    out = {"new_mentions": new_mentions, "new_links": new_links}
    if line_info is not None:
        out["line"] = {"sender": line_info.sender, "detected": line_info.detected, "kept": line_info.kept,
                       "messages": sum(line_info.senders.values())}
    return out


def line_note(res: dict) -> str:
    """The LINE part of an import message: whose messages were read, and a plain warning when a file
    has messages but none from that name (before D53 another person's export imported 0, silently)."""
    li = res.get("line")
    if not li:
        return ""
    if li["messages"] and not li["kept"]:
        return (f" Found {li['messages']:,} messages but none from “{li['sender']}”: set your name in LINE "
                "above (Settings → Your files) and update the file again.")
    how = "worked out from the file" if li["detected"] else "your setting"
    return f" Read messages from “{li['sender']}” ({how})."


def import_all(s: Session) -> dict[str, dict[str, int]]:
    results: dict[str, dict[str, int]] = {}
    for source in s.scalars(select(SourceFile)).all():
        if source.kind not in PARSERS:
            continue  # no file to read (Quick add's built-in source)
        results[source.name] = import_source(s, source)
    return results
