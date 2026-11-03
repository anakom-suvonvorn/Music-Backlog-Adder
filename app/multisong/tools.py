"""The individual evidence-gathering tools. Each returns structured data that the
pipeline records into the trace and feeds to the LLM.
"""
from __future__ import annotations

import http.cookiejar

import httpx

from app import config

_ocr = None


# --- Comments -------------------------------------------------------------

def fetch_comments(url: str, max_c: int = 25) -> dict:
    """YouTube comments via yt-dlp; Instagram via a best-effort cookie scrape."""
    if "instagram.com" in url:
        return _ig_comments(url, max_c)
    try:
        from yt_dlp import YoutubeDL
        opts = {"quiet": True, "no_warnings": True, "skip_download": True,
                "getcomments": True, "noplaylist": True,
                "extractor_args": {"youtube": {"max_comments": [str(max_c)]}},
                **config.YTDLP_YOUTUBE_OPTS}
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        comments = [(c.get("text") or "").strip() for c in (info.get("comments") or [])]
        return {"source": "youtube", "comments": [c for c in comments if c][:max_c]}
    except Exception as e:
        return {"source": "youtube", "comments": [], "error": str(e)[:120]}


_IG_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def _ig_comments(url: str, max_c: int) -> dict:
    try:
        shortcode = url.rstrip("/").split("/")[-1]
        mid = 0
        for ch in shortcode:
            mid = mid * 64 + _IG_ALPHABET.index(ch)
        jar = http.cookiejar.MozillaCookieJar(str(config.IG_COOKIES_PATH))
        jar.load(ignore_discard=True, ignore_expires=True)
        cookies = {c.name: c.value for c in jar}
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
            "X-IG-App-ID": "936619743392459",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": url,
        }
        if cookies.get("csrftoken"):
            headers["X-CSRFToken"] = cookies["csrftoken"]
        api = f"https://www.instagram.com/api/v1/media/{mid}/comments/?permalink_enabled=false"
        r = httpx.get(api, headers=headers, cookies=cookies, timeout=15, follow_redirects=True)
        data = r.json()
        comments = [(c.get("text") or "").strip() for c in data.get("comments", [])]
        return {"source": "instagram", "comments": [c for c in comments if c][:max_c]}
    except Exception as e:
        # IG blocks scraping aggressively; this is best-effort.
        return {"source": "instagram", "comments": [], "error": str(e)[:120]}


# --- OCR ------------------------------------------------------------------

def _get_ocr():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    return _ocr


def ocr_frames(frames: list[dict], min_conf: float = 0.5, progress_cb=None) -> list[dict]:
    """OCR each frame. Returns [{t, name, path, texts:[...]}] (frames with text)."""
    ocr = _get_ocr()
    total = len(frames)
    out = []
    for i, fr in enumerate(frames):
        try:
            result, _ = ocr(fr["path"])
        except Exception:
            result = None
        texts = [t.strip() for _, t, c in (result or []) if c >= min_conf and t.strip()]
        out.append({"t": fr["t"], "name": fr["name"], "path": fr["path"], "texts": texts})
        if progress_cb:
            progress_cb(i + 1, total)
    return out


def ocr_by_frame(ocr_results: list[dict]) -> dict:
    """RAW per-frame text as a {frame_<i>: "text"} dict, in time order (frames at
    timestamp t). No grouping, no noise-stripping — we hand the LLM exactly what was on
    screen each moment and let it decide what matters (titles can hide anywhere)."""
    out: dict[str, str] = {}
    i = 0
    for fr in ocr_results:
        txt = " | ".join(t for t in fr["texts"] if t.strip()).strip()
        if txt:
            out[f"frame_{i}"] = txt
            i += 1
    return out


def distinct_ocr_texts(ocr_results: list[dict]) -> list[str]:
    seen, out = set(), []
    for fr in ocr_results:
        for t in fr["texts"]:
            key = t.lower()
            if key not in seen and len(t) >= 2:
                seen.add(key)
                out.append(t)
    return out


# --- Windowed Shazam ------------------------------------------------------

def shazam_windows(windows: list[dict], progress_cb=None) -> list[dict]:
    """Shazam each audio window. Returns [{start, end, path, result}]."""
    from app.resolve import ig_fetch
    total = len(windows)
    out = []
    for i, w in enumerate(windows):
        res = ig_fetch.shazam(w["path"])
        out.append({"start": w["start"], "end": w["end"], "path": w["path"], "result": res})
        if progress_cb:
            progress_cb(i + 1, total)
    return out


def distinct_shazam_songs(shazam_results: list[dict]) -> list[dict]:
    seen, out = set(), []
    for w in shazam_results:
        r = w.get("result")
        if r and r.get("title"):
            key = (r["title"].lower(), (r.get("artist") or "").lower())
            if key not in seen:
                seen.add(key)
                out.append({"title": r["title"], "artist": r.get("artist"),
                            "at": f"{w['start']}-{w['end']}s"})
    return out
