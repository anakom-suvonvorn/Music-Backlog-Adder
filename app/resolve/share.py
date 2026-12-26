"""Instagram's share links (instagram.com/share/<code>, B48). The code is not the post's own: the page behind
it sends you on to the real reel or post. So the item keeps the share link until the finder has followed it,
and only then is it known what it is, and whether you had already sent it another way."""
from __future__ import annotations

import re

import httpx
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.db.models import TIER_PURE, Bin, ItemStep, Link, LinkItemTag, LinkSong, RawMention
from app.resolve import ig_fetch, labels, reasons
from app.resolve.base import FAILED, WAITING, ResolveOutcome

_REAL = re.compile(r"/(reel|reels|tv|p)/([\w-]+)")
_SENT = re.compile(r"https?://[\w.]*instagram\.com/share/[^\s?#]+")
_HEADERS = {"User-Agent": ig_fetch.BROWSER, "Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en;q=0.9",
            "Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "none", "Upgrade-Insecure-Requests": "1"}


def is_share(link: Link) -> bool:
    return bool(_SENT.match(link.canonical_url or ""))


def follow(url: str) -> dict:
    """{kind, code} of the real reel or post, or {reason, error, wait_s?}. Needs no login."""
    if quiet := labels.ig_quiet_s():
        return {"reason": reasons.LOGIN, "error": "Instagram objected earlier", "wait_s": quiet}
    labels._pace()
    try:
        r = httpx.get(url, headers=_HEADERS, timeout=20, follow_redirects=False)
    except httpx.HTTPError as e:
        return {"reason": reasons.of(e), "error": type(e).__name__}
    to = r.headers.get("location") or ""
    if m := _REAL.search(to):
        return {"kind": "ig_post" if m[1] == "p" else "ig_reel", "code": m[2]}
    if r.status_code in (401, 403, 429) or labels._OBJECTS.search(to):
        return {"reason": reasons.LOGIN, "error": f"Instagram objected ({r.status_code})", "wait_s": labels.objected()}
    return {"reason": reasons.GONE if r.status_code in (404, 410) else reasons.OTHER, "error": f"the share link leads nowhere ({r.status_code})"}


def open_item(s: Session, link: Link) -> ResolveOutcome | str | None:
    """Find out what a share link is. None: it's known now, carry on. "merged": you already had that reel or
    post, so this one went into it. An outcome: it couldn't be opened."""
    got = follow(link.canonical_url)  # slow: nothing written yet (B1)
    if why := got.get("reason"):
        waits = why == reasons.NO_INTERNET or got.get("wait_s")
        return ResolveOutcome(status=WAITING if waits else FAILED, tier_used=TIER_PURE, reason=why, wait_s=got.get("wait_s"), detail=got["error"],
                              steps=[] if waits else [{"step": "share", "result": "failed", "reason": why, "error": got["error"]}])
    key = f"ig:{got['code']}"
    other = s.scalar(select(Link).where(Link.dedup_key == key, Link.id != link.id))
    if other:
        _merge(s, link, other)
        s.commit()
        return "merged"
    link.kind, link.dedup_key = got["kind"], key
    link.canonical_url = f"https://www.instagram.com/{'p' if got['kind'] == 'ig_post' else 'reel'}/{got['code']}/"
    s.commit()  # what follows is slow
    return None


def _merge(s: Session, link: Link, into: Link) -> None:
    s.execute(update(RawMention).where(RawMention.link_id == link.id).values(link_id=into.id))
    s.execute(update(Bin).where(Bin.link_id == link.id).values(link_id=into.id))
    have = set(s.scalars(select(LinkItemTag.tag_id).where(LinkItemTag.link_id == into.id)))
    for tag in s.scalars(select(LinkItemTag).where(LinkItemTag.link_id == link.id)).all():
        if tag.tag_id in have:
            s.delete(tag)
        else:
            tag.link_id = into.id
    for step in s.scalars(select(ItemStep).where(ItemStep.link_id == link.id)).all():
        s.delete(step)
    if link.user_note:
        into.user_note = "\n".join(x for x in (into.user_note, link.user_note) if x)
    into.times_mentioned += link.times_mentioned
    into.priority_score = float(into.times_mentioned)
    s.flush()
    s.delete(link)


def give_back(s: Session) -> int:
    """Items made before B48 had the share code taken for the post's: put the share link back and try again.
    Items that got a song by hand stay as they are. Finds nothing the second time."""
    n = 0
    for link in s.scalars(select(Link).where(
            Link.kind == "ig_post", func.length(Link.dedup_key) < 14, Link.canonical_url.like("%instagram.com/p/%"),
            or_(Link.fetch_status == "pending", (Link.fetch_status == "failed") & (Link.stop_reason == reasons.GONE)),
            ~select(LinkSong.id).where(LinkSong.link_id == Link.id).exists())).all():
        code = link.dedup_key.removeprefix("ig:")
        sent = next((m[0] for t in s.scalars(select(RawMention.raw_text).where(RawMention.link_id == link.id))
                     for m in _SENT.finditer(t or "") if m[0].rstrip("/").endswith("/" + code)), None)
        if sent:
            link.canonical_url, link.fetch_status = sent, "pending"
            link.stop_reason = link.retry_at = link.fail_tries = None
            n += 1
    return n
