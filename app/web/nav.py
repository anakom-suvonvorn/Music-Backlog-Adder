"""What every page's frame needs (D44): the sidebar menu with its counts, and the colour theme.

base.html calls `ui_frame(request)` (a Jinja global set in main.py). Counts are cached for a few
seconds so a page load costs at most a handful of quick COUNT queries.
"""
from __future__ import annotations

import json
import time

from sqlalchemy import func, select

from app.db.models import Bin, Link
from app.db.session import get_session, get_setting

# (section, [(label, path, count key or None)])
MENU = [
    (None, [("Review", "/review", "review"), ("Dashboard", "/", None)]),
    ("Bins", [("Manual bin", "/manual", "manual"), ("Do later", "/bins?tab=do_later", "do_later"),
              ("Rabbit hole", "/bins?tab=rabbit_hole", "rabbit_hole"), ("Rejected", "/rejected", None),
              ("Ignored", "/ignored", None)]),
    ("Tools", [("Quick add", "/quick-add", None), ("Multi-song", "/multisong", None), ("Train", "/train", None), ("Tags", "/tags", None),
               ("AI activity", "/llm", None)]),
    ("System", [("History", "/history", None), ("Logs", "/logs", None), ("Guide", "/guide/", None),
                ("Preferences", "/preferences", None), ("Setup", "/setup", None)]),
]

# Item kinds (Link.kind) in words, for pills. kind_label() falls back to the code with spaces.
KIND_LABELS = {"yt_video": "YouTube video", "yt_shorts": "YouTube short", "yt_music": "YouTube Music",
               "ig_reel": "Instagram reel", "ig_post": "Instagram post", "text": "Text note",
               "spotify": "Spotify", "other": "Link"}


# How a song was found (Song.resolution_method) in words: one list for Review and the Dashboard.
METHOD_LABELS = {"shazam": "Shazam", "oembed": "video title", "ig_caption": "reel caption", "text": "your note",
                 "chapters": "video chapters", "description": "video description", "comment": "comments",
                 "multisong": "multi-song finder", "label": "song label", "variant_original": "original of a remix", "spotify": "Spotify link",
                 "manual": "you searched", "llm": "AI helper", "ocr": "on-screen text", "title": "title",
                 "link": "link", "search": "search"}


def method_label(method: str | None) -> str:
    return METHOD_LABELS.get(method or "", (method or "found").replace("_", " "))


def kind_label(kind: str | None) -> str:
    return KIND_LABELS.get(kind or "", (kind or "item").replace("_", " "))


THEMES = ("tomato", "lime")
MODES = ("light", "dark", "system")   # system = follow the computer (static/js/mode.js)
# The colour names Preferences > Custom colours can override (themes.css documents each).
CUSTOM_KEYS = ("bg", "panel", "raised", "line", "text", "muted", "accent", "button", "button-text",
               "soft", "good", "warn", "bad")

_cache: dict = {"at": 0.0, "counts": {}}
_TTL = 8.0


def _counts() -> dict:
    if time.monotonic() - _cache["at"] < _TTL:
        return _cache["counts"]
    from app.analytics import _DECIDED, _state_condition
    with get_session() as s:
        def n(q):
            return s.scalar(q) or 0
        counts = {
            "review": n(select(func.count()).select_from(Link)
                        .where(_state_condition("reviewable", _DECIDED))),
            "manual": n(select(func.count()).select_from(Link).where(
                # everything the Manual bin page lists (all three tabs), like its header
                (Link.fetch_status.in_(("needs_manual", "failed"))) | Link.resolution_exhausted.is_(True))),
            "do_later": n(select(func.count()).select_from(Bin).where(
                Bin.kind == "do_later", Bin.status == "open")),
            "rabbit_hole": n(select(func.count()).select_from(Bin).where(
                Bin.kind == "rabbit_hole", Bin.status == "open")),
        }
    _cache.update(at=time.monotonic(), counts=counts)
    return counts


def forget_counts() -> None:
    """Call after an action that changes a count, so the next page shows it at once."""
    _cache["at"] = 0.0


def custom_colours(raw: str | None) -> dict:
    """The ui_custom_colours setting as {"light": {name: colour}, "dark": {...}}: your own colours
    are kept per mode, since a dark background makes no sense in light mode. An older flat
    {name: colour} counts for both modes."""
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not ({"light", "dark"} & data.keys()):
        data = {"light": data, "dark": data}
    return {m: {k: v for k, v in (data.get(m) or {}).items() if k in CUSTOM_KEYS and _is_colour(v)}
            for m in ("light", "dark")}


def theme() -> dict:
    """{theme, mode, custom: {"light": {name: colour}, "dark": {...}}} from the settings table."""
    with get_session() as s:
        t = get_setting(s, "ui_theme", "tomato") or "tomato"
        m = get_setting(s, "ui_mode", "light") or "light"
        custom = custom_colours(get_setting(s, "ui_custom_colours", "{}"))
    return {"theme": t if t in THEMES else "tomato", "mode": m if m in MODES else "light", "custom": custom}


def _is_colour(v) -> bool:
    return isinstance(v, str) and len(v) == 7 and v.startswith("#") and all(
        c in "0123456789abcdefABCDEF" for c in v[1:])


def _active(path: str, href: str, query: str) -> bool:
    base, _, q = href.partition("?")
    if base == "/":
        return path == "/"
    if not path.startswith(base):
        return False
    return not q or q in query or (q == "tab=do_later" and "tab=" not in query)


def ui_frame(request) -> dict:
    path, query = request.url.path, request.url.query
    counts = _counts()
    menu = [(title, [{"label": label, "href": href, "count": counts.get(key) if key else None,
                      "on": _active(path, href, query)} for label, href, key in items])
            for title, items in MENU]
    return {"menu": menu, "theme": theme()}
