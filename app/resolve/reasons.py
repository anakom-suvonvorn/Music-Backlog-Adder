"""Why something failed, as one short code. Before this, every failure looked the same ("failed"),
so nobody could tell a deleted reel from a lost connection (PLAN_SINGLE_SONG_REWORK, "Why things fail")."""
from __future__ import annotations

NO_INTERNET = "no_internet"
GONE = "gone"                    # deleted, private, or never there
LOGIN = "login"                  # no or expired cookies, or the site objects
NO_VIDEO = "no_video"            # a photo post: there's no sound to download this way
BOT_CHECK = "bot_check"          # YouTube: "prove you're not a bot"
BUSY = "busy"                    # the site is asked too often, or is down
SHAZAM_QUIET = "shazam_quiet"    # Shazam doesn't answer
NO_ANSWER = "no_answer"          # everything worked, but no song came out
NO_FIT = "no_fit"                # the name is right, but no search result fits it
TOO_LONG = "too_long"            # longer than the setting `long_video_min`
CRASHED = "crashed"              # a mistake in the app itself, see data/app.log
OTHER = "other"

# What a person reads. Kept next to the codes so a new one can't be forgotten.
TEXT = {
    NO_INTERNET: "No internet connection",
    GONE: "Deleted or private",
    LOGIN: "Instagram wants a login, or objects",
    NO_VIDEO: "A post without a video",
    BOT_CHECK: "YouTube asked to prove you're not a bot",
    BUSY: "The site was busy or down",
    SHAZAM_QUIET: "Shazam didn't answer",
    NO_ANSWER: "No song found",
    NO_FIT: "Right name, but no result on YouTube Music fits",
    TOO_LONG: "Too long to listen to",
    CRASHED: "The app made a mistake on this one, it tries again every hour",
    OTHER: "Something else went wrong",
}

# First match wins, so the specific ones come before the vague ones. Instagram's "not available,
# rate-limit reached or login required" can mean all three; it's counted as login (tried again later).
_PATTERNS = (
    (NO_INTERNET, ("getaddrinfo", "failed to resolve", "name resolution", "network is unreachable",
                   "winerror 10051", "winerror 10065", "winerror 11001", "no route to host")),
    (BOT_CHECK, ("not a bot",)),
    (NO_VIDEO, ("no video formats", "there is no video in this post")),
    (LOGIN, ("login required", "log in", "rate-limit reached", "cookies")),
    (BUSY, ("http error 429", "too many requests", "http error 5", "timed out", "timeout",
            "connection reset", "connection aborted", "remote end closed")),
    (GONE, ("private", "unavailable", "not available", "removed", "deleted", "not found",
            "http error 404", "http error 410", "http error 400")),
)


def of(error: BaseException | str) -> str:
    text = str(error).lower() or type(error).__name__.lower()
    return next((code for code, words in _PATTERNS if any(w in text for w in words)), OTHER)


def from_http(status: int) -> str:
    """An oEmbed answer: 400/401/403/404 mean the video is gone or private."""
    return GONE if status in (400, 401, 403, 404, 410) else BUSY if status == 429 or status >= 500 else OTHER
