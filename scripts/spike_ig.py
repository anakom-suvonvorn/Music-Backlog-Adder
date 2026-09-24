"""Phase 2 spike: yt-dlp (with IG cookies) caption/attribution + Shazam fingerprint."""
import asyncio
import sys

from app.config import CACHE_DIR, IG_COOKIES_PATH

REELS = sys.argv[1:] or [
    "https://www.instagram.com/reel/DLnlLBWPzRF/",
    "https://www.instagram.com/reel/DNQ33IGh12h/",
    "https://www.instagram.com/reel/DOeJ5_UESmW/",
]


def metadata(url):
    from yt_dlp import YoutubeDL
    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "cookiefile": str(IG_COOKIES_PATH)}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return {
        "title": info.get("title"),
        "track": info.get("track"),
        "artist": info.get("artist"),
        "uploader": info.get("uploader"),
        "caption": (info.get("description") or "")[:200],
    }


def download_audio(url, out_base):
    from yt_dlp import YoutubeDL
    opts = {
        "quiet": True, "no_warnings": True,
        "cookiefile": str(IG_COOKIES_PATH),
        "format": "bestaudio/best",
        "outtmpl": out_base + ".%(ext)s",
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}],
    }
    with YoutubeDL(opts) as ydl:
        ydl.download([url])
    return out_base + ".mp3"


async def shazam(path):
    from shazamio import Shazam
    out = await Shazam().recognize(path)
    track = out.get("track")
    if track:
        return {"title": track.get("title"), "artist": track.get("subtitle")}
    return None


for i, url in enumerate(REELS):
    print(f"\n=== {url} ===")
    try:
        md = metadata(url)
        print("  caption/attribution:")
        for k, v in md.items():
            print(f"    {k}: {v}")
    except Exception as e:
        print("  metadata ERR:", str(e)[:120])
        continue
    try:
        audio = download_audio(url, str(CACHE_DIR / f"spike_{i}"))
        res = asyncio.run(shazam(audio))
        print("  SHAZAM ->", res)
    except Exception as e:
        print("  audio/shazam ERR:", str(e)[:160])
