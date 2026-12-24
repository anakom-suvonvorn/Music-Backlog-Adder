"""Comparing song names in any language. Only ever used to SORT search results and to note that a
name fits; it never says a song is wrong (a third of right songs are written differently on YouTube
Music: another script, a translation). The sound decides (`soundcheck.py`)."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

_VERSION = re.compile(r"\b(remix|cover|live|sped up|slowed|nightcore|acoustic|instrumental|karaoke|piano|reverb|8d"
                      r"|edit|mashup|version|ver)\b", re.IGNORECASE)
_BRACKETS = re.compile(r"[(\[（【].*?[)\]）】]")
_FEAT = re.compile(r"\b(feat|ft)\b.*", re.IGNORECASE)


def clean(text: str | None) -> str:
    """Lower case, no accents, single spaces. Letters of every script stay: dropping everything
    but a-z left 240 songs with Japanese, Korean or Thai names without any key to compare."""
    out = []
    for ch in unicodedata.normalize("NFKD", (text or "").lower()):
        if unicodedata.combining(ch) and ch < "\u0370":  # é -> e; marks of other scripts carry meaning
            continue
        out.append(ch if unicodedata.category(ch)[0] in "LNM" else " ")
    return unicodedata.normalize("NFC", " ".join("".join(out).split()))


def core(text: str | None) -> str:
    """The bare name: no brackets, no "feat. ...", no spaces."""
    return clean(_FEAT.sub(" ", _BRACKETS.sub(" ", text or ""))).replace(" ", "")


def near(a: str | None, b: str | None) -> bool:
    a, b = core(a), core(b)
    if not a or not b:
        return False
    if a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)):
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.85


def versions(text: str | None) -> set[str]:
    return {"version" if w == "ver" else w for w in (m.lower() for m in _VERSION.findall(text or ""))}


def fits(title: str | None, artist: str | None, result: dict) -> bool:
    """Same title, same version (remix, live...), and one artist in common. Without an artist
    (typed text, a video title) the result's artist may stand in the title instead."""
    found, by = result.get("title"), re.split(r",|&", result.get("artist") or "")
    if result.get("source") == "youtube":  # an upload: the artist is often in its title, not the channel
        by.append(found or "")
    if artist:
        return (near(title, found) and versions(title) == versions(found)
                and any(near(a, b) for a in re.split(r",|&| x |\bfeat\b\.?|\bft\b\.?", artist) for b in by))
    whole, name = core(title), core(found)
    if not name or name not in whole or versions(title) != versions(found):
        return False
    rest = whole.replace(name, "", 1)
    return not rest or any(core(b) and core(b) in rest for b in by)
