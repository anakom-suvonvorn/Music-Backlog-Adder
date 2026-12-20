"""How an item (Link) is shown in lists (D44, Figma section 8): real title instead of a cut URL,
channel, times sent, first sent date and the sources it came from. Used by the bin pages and
History; the row markup is `templates/_ui/item.html`."""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import item_dates
from app.db.models import Link, RawMention, SourceFile


def _short_url(url: str | None) -> str:
    """A link the app never opened, shortened to read: "instagram.com/p/ABCdefGHijk"."""
    if not url:
        return ""
    for p in ("https://", "http://", "www.", "m."):
        url = url.removeprefix(p)
    base, _, query = url.partition("?")
    if base.endswith("/watch"):  # the video id is the only thing telling two of these apart
        vid = next((kv[2:] for kv in query.split("&") if kv.startswith("v=")), "")
        return f"{base}?v={vid}" if vid else base
    return base.rstrip("/")


def item_title(lk: Link, meta: dict | None = None) -> tuple[str, str]:
    """(title, channel) for an item as people read it: the video's title, "Reel by @account" for
    Instagram, the note's text, and only as a last resort the link itself. Bin pages and Explore."""
    if meta is None:
        try:
            meta = json.loads(lk.metadata_json or "{}") or {}
        except ValueError:
            meta = {}
    title = (meta.get("title") or "").strip()
    channel = meta.get("channel") or meta.get("uploader") or ""
    if not title or title.startswith("Video by "):
        # Instagram titles are "Video by <account>": "Reel by <account>" reads better, and then
        # the account needn't be repeated under it.
        who = meta.get("uploader") or meta.get("channel") or title.removeprefix("Video by ")
        at = "" if " " in who else "@"
        title = (f"Reel by {at}{who}" if lk.kind == "ig_reel" and who else
                 f"Post by {at}{who}" if lk.kind == "ig_post" and who else
                 lk.text_key or _short_url(lk.canonical_url) or "Untitled")
        if who:
            channel = ""
    return title, channel


def item_views(s: Session, links: list[Link]) -> dict[int, dict]:
    """{link_id: {title, channel, url, kind, sent, first_sent, sources}} for the given items,
    in three queries whatever the number of items."""
    ids = [lk.id for lk in links]
    if not ids:
        return {}
    fs = item_dates.first_seen_query().subquery()
    first = {lid: item_dates.parse(when) for lid, when in
             s.execute(select(fs.c.link_id, fs.c.first_seen).where(fs.c.link_id.in_(ids))).all()}
    sources: dict[int, list[str]] = {}
    for lid, name in s.execute(select(RawMention.link_id, SourceFile.name).join(
            SourceFile, SourceFile.id == RawMention.source_file_id)
            .where(RawMention.link_id.in_(ids)).distinct()).all():
        sources.setdefault(lid, []).append(_short_source(name))
    out = {}
    for lk in links:
        meta = {}
        if lk.metadata_json:
            try:
                meta = json.loads(lk.metadata_json) or {}
            except ValueError:
                meta = {}
        title, channel = item_title(lk, meta)
        when = first.get(lk.id)
        out[lk.id] = {
            "id": lk.id, "title": title, "channel": channel,
            "url": lk.canonical_url, "kind": lk.kind, "sent": lk.times_mentioned or 1,
            "first_sent": when.strftime("%d %b %Y").lstrip("0") if when else "",
            "sources": sorted(set(sources.get(lk.id, []))),
            "is_text": lk.kind == "text",
        }
    return out


def _short_source(name: str) -> str:
    """'LINE - Music stuff' -> 'LINE', 'iPhone notes' stays, 'Obsidian note' -> 'Obsidian'."""
    n = name.strip()
    if n.upper().startswith("LINE"):
        return "LINE"
    return n.removesuffix(" note").removesuffix(" notes") if n.lower().startswith("obsidian") else n
