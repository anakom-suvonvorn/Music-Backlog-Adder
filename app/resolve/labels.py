"""The song label the sites show themselves: the line with the song under a reel, photo post or Short.

Read almost for free, and nearly always right (43 of 44 judged reels, 27 of 28 Shorts). Two limits: it
names ONE song even when the video has several, and most videos only say "original audio", which counts
as no label.

Instagram: the same internal address the website uses, with the owner's cookies. Kept slow on purpose
(setting `ig_label_gap_s`), and one objection stops all label reads for a while (`ig_label_quiet_min`).
YouTube: the public Shorts page, no login."""
from __future__ import annotations

import json
import os
import random
import re
import subprocess
import threading
import time
import uuid
from urllib.parse import quote_plus

import httpx

from app import config
from app.resolve import ig_fetch, reasons, sound

_quiet_until = [0.0]
_last = [0.0]
_lock = threading.Lock()

_OBJECTS = re.compile(r"challenge_required|checkpoint_required|login_required|feedback_required")
_ORIGINAL = re.compile(r"^\s*original (sound|audio)\b", re.IGNORECASE)
_CONTAINS = re.compile(r"contains music from:\s*(.+?)\)?\s*$", re.IGNORECASE)


def ig_quiet_s() -> float:
    """Seconds until Instagram may be asked again; 0 = now."""
    return max(0.0, _quiet_until[0] - time.time())


def _number(key: str, default: float) -> float:
    from app.db.session import get_session, get_setting
    with get_session() as s:
        return float(get_setting(s, key, str(default)) or default)


def _pace() -> None:
    gap = max(2.0, _number("ig_label_gap_s", 8))
    with _lock:
        wait = _last[0] + gap * random.uniform(1, 1.8) - time.time()  # never at a steady beat
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()


def objected() -> float:
    """Instagram objected: ask nothing for a while. Returns the seconds."""
    _quiet_until[0] = time.time() + 60 * _number("ig_label_quiet_min", 60)
    return ig_quiet_s()


def instagram(url: str) -> dict:
    """{reason, error} when it couldn't be read, else {label, photo, meta}. `label` is None or
    {title, artist, start_s, length_s, link}; `photo` = there's no video to listen to. `link` is
    Instagram's copy of the song: it runs out after some days, so it's never stored."""
    if quiet := ig_quiet_s():
        return {"reason": reasons.LOGIN, "error": "Instagram objected earlier", "wait_s": quiet}
    try:
        media_id, headers, cookies = ig_fetch.web_request(url)
    except Exception as e:
        return {"reason": reasons.OTHER, "error": type(e).__name__}
    _pace()
    try:
        r = httpx.get(f"https://www.instagram.com/api/v1/media/{media_id}/info/", headers=headers, cookies=cookies,
                      timeout=20, follow_redirects=False)
    except httpx.HTTPError as e:
        code = reasons.of(e)
        return {"reason": reasons.BUSY if code == reasons.OTHER else code, "error": type(e).__name__}
    if r.status_code in (301, 302, 401, 403, 429) or _OBJECTS.search(r.text[:3000]):
        objected()
        return {"reason": reasons.LOGIN, "error": f"Instagram objected ({r.status_code})"}
    try:
        item = (r.json().get("items") or [None])[0]
    except ValueError:
        item = None
    if not item:
        return {"reason": reasons.from_http(r.status_code) if r.status_code != 200 else reasons.GONE,
                "error": f"no such post ({r.status_code})"}
    return read_ig_item(item)


def read_ig_item(item: dict) -> dict:
    music = ((item.get("music_metadata") or {}).get("music_info")
             or (item.get("clips_metadata") or {}).get("music_info") or {})
    song, part = music.get("music_asset_info") or {}, music.get("music_consumption_info") or {}
    label = None
    if song.get("title"):
        label = {"title": song["title"], "artist": song.get("display_artist") or None,
                 "start_s": (part.get("audio_asset_start_time_in_ms") or 0) / 1000,
                 "length_s": (part.get("overlap_duration_in_ms") or 30000) / 1000,
                 "link": song.get("progressive_download_url") or song.get("fast_start_progressive_download_url")}
    mix = [] if label else _mix(item)
    if len(mix) == 1:
        label, mix = {"title": mix[0]["title"], "artist": mix[0]["artist"]}, []
    user = item.get("user") or {}
    video = bool(item.get("video_versions")) or any(x.get("video_versions") for x in item.get("carousel_media") or [])
    name = user.get("full_name") or user.get("username")
    return {"label": label, "mix": mix, "photo": not video,
            "meta": {"title": f"Post by {name}" if name else None, "uploader": name,
                     "caption": (item.get("caption") or {}).get("text") or "", "source": "instagram"}}


def _mix(item: dict) -> list[dict]:
    """The songs of a reel whose sound its creator put together from several ("<name> · Mix" in the app),
    in the order they play: {title, artist, at_s, length_s}. One that comes back counts once."""
    out: dict[tuple, dict] = {}
    parts = ((item.get("clips_metadata") or {}).get("original_sound_info") or {}).get("audio_parts") or []
    for p in sorted(parts, key=lambda p: p.get("parent_start_time_in_ms") or 0):
        title, artist = (p.get("display_title") or "").strip(), (p.get("display_artist") or "").strip() or None
        if title and p.get("audio_type") == "licensed_music":  # not somebody's own recording
            out.setdefault((title.lower(), (artist or "").lower()), {
                "title": title, "artist": artist, "at_s": (p.get("parent_start_time_in_ms") or 0) / 1000,
                "length_s": (p.get("duration_in_ms") or 0) / 1000})
    return list(out.values())


def mix_songs(mix: list[dict]) -> list:
    from app.resolve.base import SongCandidate
    return [SongCandidate(title=m["title"], artist=m["artist"], confidence=0.8, method="mix") for m in mix]


def song_part(label: dict) -> str | None:
    """The part of the song the item plays, as an mp3. For a photo post that IS its sound. The song
    itself isn't stored."""
    if not label.get("link"):
        return None
    out = str(config.CACHE_DIR / f"part_{uuid.uuid4().hex}.mp3")
    try:
        done = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", str(label["start_s"]), "-i", label["link"],
                               "-t", str(min(label["length_s"], 90)), "-vn", "-b:a", "128k", out], capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        done = None
    if done and done.returncode == 0 and os.path.exists(out):
        return out
    if os.path.exists(out):
        os.remove(out)
    return None


def short_id(url: str) -> str | None:
    m = re.search(r"(?:shorts/|v=|youtu\.be/)([\w-]{11})", url)
    return m[1] if m else None


def _text(page: str, pattern: str) -> str | None:
    m = re.search(pattern + r'((?:[^"\\]|\\.)*)"', page)
    return json.loads(f'"{m[1]}"') if m else None


def read_short(pill: str | None, sound: str | None) -> dict | None:
    """`pill` = "Song · Artist, Trending", `sound` = the sound's own title. An uploader's own sound
    is "Original Sound", and its pill then holds the video's title and "@uploader"."""
    pill = re.sub(r", (Trending|New)\b.*$", "", pill or "").strip()
    if inside := _CONTAINS.search(pill) or _CONTAINS.search(sound or ""):
        pill, sound = inside[1], None
    title, _, artist = (x.strip() for x in pill.partition(" · "))
    own = artist.startswith("@") or "#" in title or bool(_ORIGINAL.match(title))
    if sound and not _ORIGINAL.match(sound):
        title = sound.strip()  # the song's own spelling; the pill may be translated
    elif own or not artist:
        return None
    return {"title": title, "artist": None if own else artist or None}


def youtube_short(url: str) -> dict:
    """{reason, error} or {label: None | {title, artist}}."""
    if not (video_id := short_id(url)):
        return {"reason": reasons.OTHER, "error": "no video id in the link"}
    try:
        r = httpx.get(f"https://www.youtube.com/shorts/{video_id}", cookies={"SOCS": "CAI"}, follow_redirects=True, timeout=25,
                      headers={"User-Agent": ig_fetch.BROWSER, "Accept-Language": "en-US,en;q=0.9"})
    except httpx.HTTPError as e:
        code = reasons.of(e)
        return {"reason": reasons.BUSY if code == reasons.OTHER else code, "error": type(e).__name__}
    if r.status_code != 200:
        return {"reason": reasons.from_http(r.status_code), "error": str(r.status_code)}
    return {"label": read_short(
        _text(r.text, r'"tag":"engagement-panel-shorts-audio-pivot"\}+,"accessibilityText":"'),
        _text(r.text, r'"soundAttributionTitle":\{"content":"'))}


# --- On the item's page -----------------------------------------------------

_WHAT = {"ig_reel": "reel", "ig_post": "post", "yt_shorts": "Short"}


def stored(label: dict | None) -> dict | None:
    """What is remembered of a label: everything but the link, which runs out."""
    return label and {k: v for k, v in label.items() if k != "link"}


def view(link_id: int, kind: str, meta: dict) -> dict | None:
    """What the item's page shows (_ui/song_label.html), or None for items that never have a label."""
    if kind not in _WHAT:
        return None
    song, src = meta.get("label"), None
    if song and sound.label_path(link_id).exists():
        src = f"/labelfiles/{link_id}.mp3"
    elif song and kind == "ig_post" and not song.get("video") and sound.path_for(link_id).exists():
        src = f"/detfiles/{link_id}.mp3"  # a photo post's kept sound is that part of the song
    part = None
    if song and "start_s" in song:
        a, b = int(song["start_s"]), int(song["start_s"] + song["length_s"])
        part = f"{a // 60}:{a % 60:02d} to {b // 60}:{b % 60:02d}"
    return {"id": link_id, "site": "YouTube" if kind == "yt_shorts" else "Instagram", "what": _WHAT[kind],
            "read": "label" in meta, "song": song,
            "mix": [{**m, "at": f"{int(m['at_s']) // 60}:{int(m['at_s']) % 60:02d}"} for m in meta.get("mix") or []], "part": part, "sound": src,
            "search": song and "https://music.youtube.com/search?q="
                               + quote_plus(f"{song['title']} {song.get('artist') or ''}".strip())}


def look_up(link_id: int) -> dict:
    """The owner asks for one item's label. Only remembers it: the item's songs and state stay as
    they are. Returns {reason?, wait_s?}."""
    from app.db.models import Link
    from app.db.session import get_session
    from app.resolve import record
    with get_session() as s:
        link = s.get(Link, link_id)
        if link is None or link.kind not in _WHAT:
            return {"reason": reasons.OTHER}
        url, kind = link.canonical_url, link.kind
    if kind != "yt_shorts" and not ig_fetch.cookies_available():
        return {"reason": reasons.LOGIN}
    got = youtube_short(url) if kind == "yt_shorts" else instagram(url)  # slow: no database open (B1)
    label = got.get("label")
    if label and label.get("link") and (part := song_part(label)):
        sound.label_path(link_id).unlink(missing_ok=True)
        sound.keep(part, link_id, sound.label_path(link_id))
    with get_session() as s:
        mix = got.get("mix") or []
        record.add(s, link_id, "label", "failed" if got.get("reason") else "song" if label or mix else "none",
                   got.get("reason"), mix=len(mix) or None, error=got.get("error"), title=(label or {}).get("title"),
                   artist=(label or {}).get("artist"), asked="by hand")
        if not got.get("reason"):
            link = s.get(Link, link_id)
            meta = json.loads(link.metadata_json or "{}") or {}
            meta = {**(got.get("meta") or {}), **{k: v for k, v in meta.items() if v}, "label": stored(label), "mix": mix}
            link.metadata_json = json.dumps(meta, ensure_ascii=False)
    return {k: got[k] for k in ("reason", "wait_s") if got.get(k)}
