"""Quick add (Tools > Quick add, D50): type or paste anything you'd send yourself in LINE, straight
into the backlog. Each line is one entry of the built-in "Quick add" source and goes through the
same path as an imported line (runner.record_mention: normalise, dedup into an item, count the
send), so a link the app already has counts as sent again, exactly like re-sending it in LINE.
"Want" makes one line count as several sends (stored as the entry's weight, so history can still
tell real sends from a weighted paste)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import review
from app.db.models import Link, RawMention, SourceFile
from app.ingest.base import ParsedMention
from app.ingest.obsidian import read_line
from app.ingest.runner import record_mention

KIND = "quick"           # SourceFile.kind of the built-in source; it has no file (import_all skips it)
NAME = "Quick add"
MAX_WANT = 10
MAX_LINES = 200          # one paste; more is almost surely a mistake (a whole export pasted in)

# Where an added item stands, in words: (label, pill tone, hover text).
STATES = {
    "looking":   ("Finding the song…", "muted", "The app is opening it and looking for the song"),
    "manual":    ("Needs you", "warn", "No song could be found by itself: it's in the Manual bin"),
    "not_music": ("Not music", "muted", "It was judged not to be music"),
    "in_review": ("In Review", "accent", "A song was found: it's waiting in Review"),
    "matching":  ("Matching…", "muted", "Its songs are being looked up on YouTube Music"),
    "saved":     ("Already saved", "good", "Nothing left to decide, and its song is in your playlists"),
    "ignored":   ("Ignored", "muted", "You ignored this item"),
    "rejected":  ("You rejected its song", "warn", "Every song found for it was rejected"),
    "find":      ("No song found", "warn", "Nothing was found for it: search for it in Review"),
}


def source(s: Session) -> SourceFile:
    """The built-in Quick add source, made on first use."""
    src = s.scalar(select(SourceFile).where(SourceFile.kind == KIND))
    if src is None:
        src = SourceFile(name=NAME, kind=KIND, path="")
        s.add(src)
        s.flush()
    return src


def split_lines(text: str) -> list[str]:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def add(s: Session, text: str, want: int = 1, note: str = "") -> list[dict]:
    """Add every non-empty line. Returns per line {link_id, text, new, sent}. Each line is its own
    entry keyed by the moment it was added, so the same thing added twice counts twice (LINE does
    the same). The paste's note joins any note written after a link on its line."""
    want = max(1, min(MAX_WANT, int(want or 1)))
    note = (note or "").strip()
    src = source(s)
    stamp = datetime.now(timezone.utc).isoformat()
    out = []
    for i, line in enumerate(split_lines(text)[:MAX_LINES]):
        raw, line_note = read_line(line)
        joined = " | ".join(n for n in (line_note, note) if n) or None
        pm = ParsedMention(raw_text=raw, user_note=joined, occurrence_key=f"{stamp}#{i}")
        link, is_new = record_mention(s, src, pm, pm.content_hash(str(src.id)), weight=want)
        out.append({"link_id": link.id, "text": raw, "new": is_new, "sent": link.times_mentioned})
    src.last_imported_at = datetime.now(timezone.utc)
    return out


def item_state(s: Session, link: Link) -> str:
    """One of STATES' keys. While the song finder hasn't opened it yet it's "looking"; after
    that it's the same reading the Do later page uses (review.do_later_state)."""
    if link.fetch_status == "pending":
        return "looking"
    if link.fetch_status in ("needs_manual", "failed"):
        return "manual"
    if link.fetch_status == "not_music":
        return "not_music"
    return review.do_later_state(s, link.id)


def states(s: Session, link_ids: list[int]) -> dict[int, str]:
    links = s.scalars(select(Link).where(Link.id.in_(link_ids))).all() if link_ids else []
    return {lk.id: item_state(s, lk) for lk in links}


def recent(s: Session, limit: int = 30) -> list[RawMention]:
    """The latest Quick add entries, newest first (one row per added line)."""
    src = s.scalar(select(SourceFile).where(SourceFile.kind == KIND))
    if src is None:
        return []
    return list(s.scalars(select(RawMention).where(RawMention.source_file_id == src.id)
                          .order_by(RawMention.id.desc()).limit(limit)))


def send_spread(s: Session) -> dict[int, int]:
    """{send count: how many items have it}, for the Want hint ("only 12 items were sent 5+ times")."""
    return {n: c for n, c in s.execute(select(Link.times_mentioned, func.count())
                                       .where(Link.times_mentioned > 0)
                                       .group_by(Link.times_mentioned)).all()}
