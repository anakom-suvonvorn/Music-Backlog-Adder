"""Find the song that plays in an item: prove a guess by sound, or let Shazam listen in several places.

Before this, one 10 s piece from the middle decided everything. Now:
  1. A guess that's already there (the site's song label, a full video's title) is looked up on
     YouTube Music and compared by sound. Lines up -> proven, Shazam isn't needed.
  2. Otherwise 10 s pieces: middle, start, end, then the middle of the biggest gap, until one gives
     a song.
  3. That song is compared by sound too. Proven: only a part it doesn't cover is listened to once more,
     for a second song. Not proven (a cover, sped up, talking over it): one more listen, far away.
No database in here, so the slow part never holds it up."""
from __future__ import annotations

import os
import subprocess
import uuid

from app import config
from app.resolve import ig_fetch, progress, reasons
from app.resolve.base import SongCandidate

PIECE_S = 10.0
# What "confidence" starts as for each outcome (PLAN_SINGLE_SONG_REWORK, "The %").
SURE = {"proven": 0.95, "twice": 0.75, "once": 0.5}
DEFAULTS = {"on": True, "need": 30, "jump": 15, "try": 3, "max": 10, "gap": 15.0, "rest": 10.0}


def options(s) -> dict:
    from app.db.session import get_setting
    from app.ytmusic import match
    num = lambda key, default: float(get_setting(s, key, default) or default)  # noqa: E731
    return {**match.options(s), "max": int(num("listen_max", "10")), "gap": num("listen_gap_s", "15"),
            "rest": num("listen_rest_s", "10")}


class ShazamSilent(Exception):
    """Shazam didn't answer while the song was still unknown: the item has to wait."""


def length_s(path: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


def next_spot(heard: list[float], dur: float, most: int = 10, gap: float = 15.0) -> float | None:
    """Where to listen next (start of the piece, seconds), or None when it's been heard well enough."""
    last = max(0.0, dur - PIECE_S)
    first = [last / 2, 0.0, last] if dur >= 14 else [last / 2, 0.0] if dur > PIECE_S + 1 else [0.0]
    if len(heard) >= most:
        return None
    for at in first:
        if all(abs(at - h) > 1 for h in heard):
            return round(at, 1)
    if dur <= PIECE_S + 1:
        return None
    order = sorted(heard)
    holes = [(b - a - PIECE_S, a + PIECE_S) for a, b in zip(order, order[1:])]
    size, begin = max(holes, key=lambda x: x[0], default=(0, 0))
    return round(begin + size / 2 - PIECE_S / 2, 1) if size >= gap else None


class _Ears:
    def __init__(self, path: str, opt: dict, steps: list[dict], before: list[float]):
        self.path, self.opt, self.steps = path, opt, steps
        self.dur = length_s(path)
        self.heard = list(before)

    def at(self, start: float, why: str) -> dict:
        start = round(min(max(0.0, start), max(0.0, self.dur - PIECE_S)), 1)
        progress.doing("listening with Shazam")
        piece = str(config.CACHE_DIR / f"piece_{uuid.uuid4().hex}.wav")
        try:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-nostdin", "-ss", str(start), "-t", str(PIECE_S), "-i", str(self.path),
                            "-ac", "1", "-ar", "16000", piece], capture_output=True)
            got = ig_fetch.hear(piece) if os.path.exists(piece) else {"status": "none", "error": "couldn't cut a piece"}
        finally:
            ig_fetch.cleanup(piece)
        no = self.opt.get("blocked")
        out = bool(no) and got["status"] == "song" and no(got["title"], got.get("artist"))
        self.steps.append({"step": "shazam", "result": "blocked" if out else got["status"], "at": start, "why": why,
                           **{k: v for k, v in got.items() if k != "status"}})
        if out:  # the owner said this song is wrong here: as good as hearing nothing
            got = {"status": "none"}
        if got["status"] != "failed":
            self.heard.append(start)
        return got

    def farthest(self) -> float | None:
        ends = [0.0, max(0.0, self.dur - PIECE_S)]
        spot = max(ends, key=lambda e: min((abs(e - h) for h in self.heard), default=0))
        return spot if min((abs(spot - h) for h in self.heard), default=0) >= PIECE_S / 2 else None


def look_up(cand: SongCandidate, path: str, opt: dict, steps: list[dict]) -> None:
    """Look the song up on YouTube Music and compare the sound. A broken search leaves it open: the
    worker does it later, like for any other song."""
    if not opt["on"]:
        return
    from app.ytmusic import match
    try:
        cand.pick = match.pick(cand.title, cand.artist, match.look_up(cand.title, cand.artist, opt), path, opt)
    except Exception as e:
        steps.append({"step": "ytmusic", "result": "failed", "reason": reasons.of(e), "song": cand.title})


def proven(cand: SongCandidate) -> bool:
    return bool(cand.pick) and cand.pick["sound"] == "lines_up"


def _same(cand: SongCandidate, heard: dict, opt: dict, key: str | None = None) -> bool:
    """Is what Shazam heard this song, maybe under another name? Then the search for it brings up the
    same video."""
    from app.ytmusic import match, names
    if (key and key == heard.get("key")) or names.near(cand.title, heard["title"]):
        return True
    mine = ((cand.pick or {}).get("result") or {}).get("videoId")
    try:
        return bool(mine) and any(r["videoId"] == mine for r in match.search(heard["title"], heard.get("artist"), opt["first"]))
    except Exception:
        return False


def _second_song(ears: _Ears, cand: SongCandidate, key: str | None = None) -> dict | None:
    """The proven song leaves a long part uncovered: listen in the middle of that, once."""
    if (cand.pick.get("gap_s") or 0) < ears.opt["rest"] or len(ears.heard) >= ears.opt["max"]:
        return None
    got = ears.at(cand.pick["gap_at"] - PIECE_S / 2, "uncovered")
    return got if got["status"] == "song" and not _same(cand, got, ears.opt, key) else None


def find(path: str, opt: dict, steps: list[dict], guesses: list[SongCandidate] = (),
         before: list[float] = ()) -> tuple[SongCandidate | None, dict | None]:
    """(the song or None, another song that was heard too or None). `before`: spots where Shazam already
    found nothing in an earlier try. Raises ShazamSilent; then the item waits."""
    ears = _Ears(path, opt, steps, before)

    def done(cand: SongCandidate, word: str, also: dict | None) -> tuple[SongCandidate, dict | None]:
        cand.confidence = SURE[word]
        steps.append({"step": "sure", "result": "song", "word": word, "title": cand.title})
        if also:
            also = {k: also.get(k) for k in ("title", "artist")}
            steps.append({"step": "several", "result": "song", **also})
        return cand, also

    def settle(cand: SongCandidate, key: str | None = None) -> tuple[SongCandidate, dict | None]:
        also = _second_song(ears, cand, key)
        if also and cand.pick["covered"] < 0.5:  # the song that plays longest is the item's song
            other = SongCandidate(title=also["title"], artist=also.get("artist"), method="shazam")
            look_up(other, path, opt, steps)
            if proven(other) and other.pick["covered"] > cand.pick["covered"]:
                return done(other, "proven", {"title": cand.title, "artist": cand.artist})
        return done(cand, "proven", also)

    for g in guesses:
        look_up(g, path, opt, steps)
        if proven(g):
            return settle(g)

    got = None
    while (spot := next_spot(ears.heard, ears.dur, opt["max"], opt["gap"])) is not None:
        got = ears.at(spot, "search")
        if got["status"] == "failed":
            raise ShazamSilent(got["reason"], got.get("error"))
        if got["status"] == "song":
            break
    if not got or got["status"] != "song":
        return None, None

    song = SongCandidate(title=got["title"], artist=got.get("artist"), method="shazam")
    look_up(song, path, opt, steps)
    if proven(song):
        return settle(song, got.get("key"))
    if any(_same(g, got, opt) for g in guesses):
        return done(song, "twice", None)  # the label or title says the same: as good as a second listen
    far = ears.farthest()
    again = ears.at(far, "confirm") if far is not None and len(ears.heard) < opt["max"] else {"status": "none"}
    if again["status"] != "song":
        return done(song, "once", None)
    if _same(song, again, opt, got.get("key")):
        return done(song, "twice", None)
    other = SongCandidate(title=again["title"], artist=again.get("artist"), method="shazam")
    look_up(other, path, opt, steps)
    return done(other, "proven", got) if proven(other) else done(song, "once", again)
