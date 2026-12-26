"""URL detection + canonicalization, link-kind classification, and text-key
normalization. Pure functions, no DB — used by ingest and dedup.

The goal: collapse the many ways the same item can appear (tracking params,
youtu.be vs watch vs shorts, /reel/ vs /p/) down to one stable `dedup_key`,
and tag each with a `kind` so resolvers know how to handle it.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

URL_RE = re.compile(r"https?://[^\s)]+", re.IGNORECASE)
# Markdown link: [label](url)
MD_LINK_RE = re.compile(r"\[(?P<label>[^\]]*)\]\((?P<url>https?://[^)]+)\)")


@dataclass
class NormalizedLink:
    kind: str            # yt_video|yt_shorts|yt_music|spotify|ig_reel|ig_post|text|other
    canonical_url: str | None
    text_key: str | None
    dedup_key: str       # the unique collapse key


def find_first_url(text: str) -> str | None:
    """Return the first bare URL in a string, if any."""
    m = URL_RE.search(text)
    return m.group(0).rstrip(".,;") if m else None


def parse_markdown_link(text: str) -> tuple[str, str] | None:
    """Return (label, url) if `text` contains a markdown link, else None."""
    m = MD_LINK_RE.search(text)
    if m:
        return m.group("label"), m.group("url")
    return None


def _youtube_id(parsed) -> str | None:
    host = parsed.netloc.lower()
    path = parsed.path
    if "youtu.be" in host:
        return path.strip("/").split("/")[0] or None
    if "youtube.com" in host or "music.youtube.com" in host:
        if path.startswith("/watch"):
            v = parse_qs(parsed.query).get("v")
            return v[0] if v else None
        if path.startswith("/shorts/"):
            return path.split("/shorts/")[1].split("/")[0] or None
        if path.startswith("/embed/"):
            return path.split("/embed/")[1].split("/")[0] or None
    return None


def _instagram_id(parsed) -> tuple[str, str] | None:
    """Return (kind, shortcode) for an instagram reel/post, else None."""
    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        return None
    if parts[0] in ("reel", "reels") and len(parts) >= 2:
        return "ig_reel", parts[1]
    if parts[0] == "p" and len(parts) >= 2:
        return "ig_post", parts[1]
    if parts[0] == "share" and len(parts) >= 2:
        # share/<code>, share/reel/<code>, share/p/<code>: a link to the real one, with a code of its own.
        # What it really is comes out when the finder follows it (resolve/share.py, B48).
        return "ig_reel" if parts[1] in ("reel", "reels") else "ig_post", parts[-1]
    return None


def normalize_url(url: str) -> NormalizedLink:
    """Canonicalize a URL and tag its kind."""
    url = url.strip().rstrip(".,;")
    parsed = urlparse(url)
    host = parsed.netloc.lower()

    # YouTube family
    if "youtu.be" in host or "youtube.com" in host:
        vid = _youtube_id(parsed)
        is_music = "music.youtube.com" in host
        is_short = "/shorts/" in parsed.path
        if "/playlist" in parsed.path:
            plist = parse_qs(parsed.query).get("list", [""])[0]
            key = f"ytplaylist:{plist}" if plist else f"url:{url}"
            return NormalizedLink("yt_music", url, None, key)
        if vid:
            kind = "yt_music" if is_music else ("yt_shorts" if is_short else "yt_video")
            canonical = f"https://www.youtube.com/watch?v={vid}"
            return NormalizedLink(kind, canonical, None, f"yt:{vid}")

    # Spotify
    if "spotify.com" in host or "spotify" in host:
        # path like /album/<id> or /track/<id>
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2:
            canonical = f"https://open.spotify.com/{parts[0]}/{parts[1]}"
            return NormalizedLink("spotify", canonical, None, f"spotify:{parts[0]}:{parts[1]}")
        return NormalizedLink("spotify", url, None, f"url:{url}")

    # Instagram
    if "instagram.com" in host:
        ig = _instagram_id(parsed)
        if ig:
            kind, code = ig
            canonical = (f"https://www.instagram.com{parsed.path.rstrip('/')}" if parsed.path.startswith("/share/")
                         else f"https://www.instagram.com/{'reel' if kind == 'ig_reel' else 'p'}/{code}/")
            return NormalizedLink(kind, canonical, None, f"ig:{code}")
        return NormalizedLink("other", url, None, f"url:{url}")

    # Unknown URL — keep whole (without query) as key
    stripped = f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")
    return NormalizedLink("other", url, None, f"url:{stripped or url}")


def normalize_text(text: str) -> NormalizedLink:
    """Normalize a plain-text item into a stable text_key."""
    key = unicodedata.normalize("NFKC", text).strip().lower()
    key = re.sub(r"\s+", " ", key)
    return NormalizedLink("text", None, key, f"text:{key}")


def normalize_item(text: str) -> NormalizedLink:
    """Top-level: markdown link -> URL -> bare URL -> else plain text."""
    md = parse_markdown_link(text)
    if md:
        return normalize_url(md[1])
    url = find_first_url(text)
    if url:
        return normalize_url(url)
    return normalize_text(text)
