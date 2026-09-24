"""Phase 0 spike: can yt-dlp pull caption/track info from an Instagram reel?

Informs the Phase 2 default strategy (caption + audio fingerprint). If this
returns None, Instagram needs browser cookies (the documented Max-scrape path).
"""
from app.resolve.fetch import ytdlp_info

URLS = [
    "https://www.instagram.com/reel/DLnlLBWPzRF/",
]

for url in URLS:
    print(f"--- {url} ---")
    info = ytdlp_info(url)
    if not info:
        print("  -> None (likely needs login cookies for Instagram)")
        continue
    print("  title:", (info.get("title") or "")[:80])
    print("  caption:", (info.get("description") or "")[:160])
    print("  track:", info.get("track"), "| artist:", info.get("artist"))
    print("  uploader:", info.get("uploader"))
