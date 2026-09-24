"""Controlled Shazam test: download a known mainstream song's audio, then identify it.
Confirms the audio pipeline + shazamio work (isolates from obscure-reel non-matches)."""
import asyncio

from app.config import CACHE_DIR

# A well-known track (official audio on YouTube).
KNOWN = "https://www.youtube.com/watch?v=4NRXx6U8ABQ"  # The Weeknd - Blinding Lights


def download_audio(url, out_base):
    from yt_dlp import YoutubeDL
    opts = {"quiet": True, "no_warnings": True, "format": "bestaudio/best",
            "outtmpl": out_base + ".%(ext)s",
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]}
    with YoutubeDL(opts) as ydl:
        ydl.download([url])
    return out_base + ".mp3"


async def shazam(path):
    from shazamio import Shazam
    out = await Shazam().recognize(path)
    t = out.get("track")
    return {"title": t.get("title"), "artist": t.get("subtitle")} if t else None


audio = download_audio(KNOWN, str(CACHE_DIR / "shazam_known"))
print("downloaded:", audio)
print("SHAZAM ->", asyncio.run(shazam(audio)))
