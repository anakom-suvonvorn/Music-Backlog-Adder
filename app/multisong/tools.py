"""The individual evidence-gathering tools. Each returns structured data that the
pipeline records into the trace and feeds to the LLM.
"""
from __future__ import annotations

import http.cookiejar
import time

import httpx

from app import config

_ocr = None


# --- Comments -------------------------------------------------------------

def fetch_comments(url: str, levels: str = "50,10,3", sort: str = "top", max_chars: int = 6000) -> dict:
    """The video's comments as a tree, via the owner's comment-tree tool (../comment-tree, D52): YouTube
    3 levels (comment, reply, reply to a reply), Instagram 2; `levels` = how many to keep at each level,
    per parent ("50,10,3" = 50 comments, up to 10 replies each, up to 3 under each reply).

    Returns {source, method, comments: flat texts (what old runs held), tree: the whole tree as JSON
    (kept in the run's trace), text: indented lines for the AI within max_chars}. If the tool isn't
    installed, or breaks unexpectedly, the old code below runs and `tool_error` says why. A clear answer
    from the platform (blocked, cookies expired, comments off, not found) is recorded as `error` without
    asking the platform again the old way."""
    source = "instagram" if "instagram.com" in url else "youtube"
    try:
        import comment_tree
    except ImportError:
        out = _fetch_comments_old(url)
        out["tool_error"] = "the comment-tree tool isn't installed in this app's Python"
        return out
    try:
        t = comment_tree.fetch(url, levels=levels, sort=sort,
                               cookies=str(config.IG_COOKIES_PATH) if source == "instagram" else None)
    except comment_tree.CommentTreeError as e:
        return {"source": source, "method": "comment-tree", "comments": [], "error": str(e)[:300]}
    except Exception as e:  # a bug in the tool: fall back to the old way, but say so
        out = _fetch_comments_old(url)
        out["tool_error"] = f"{type(e).__name__}: {str(e)[:250]}"
        return out
    flat = [c.text.strip() for _, c in t.walk() if c.text.strip()]
    return {"source": source, "method": t.method, "comments": flat, "tree": t.to_dict(),
            "text": t.to_text(max_chars=max_chars)}


def _fetch_comments_old(url: str, max_c: int = 25) -> dict:
    """Before D52: the first 25 YouTube comments as flat text; Instagram's call never worked (B40)."""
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
            # Without these Instagram answers with its whole web page (the "Expecting value" in every run
            # before B40); the same set comment-tree sends. This is the fallback when that tool is missing.
            "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9", "Origin": "https://www.instagram.com",
            "X-ASBD-ID": "359341", "X-IG-WWW-Claim": "0",
            "Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-origin",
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
    """Shazam each audio window. Returns [{start, end, path, result}], plus `failed` (why) where
    Shazam never answered: that piece is unknown, not song-less. If Shazam goes quiet, this waits
    twice, then stops the run: going on would store a whole video as "nothing there" (item #4829)."""
    from app.resolve import ig_fetch, reasons
    total = len(windows)
    out = []
    for i, w in enumerate(windows):
        res = ig_fetch.hear(w["path"])
        for _ in range(2):
            if res["status"] != "failed":
                break
            time.sleep(min(ig_fetch.shazam_quiet_s(), 600) or 5)
            res = ig_fetch.hear(w["path"])
        if res["status"] == "failed" and (ig_fetch.shazam_quiet_s() or res["reason"] == "no_internet"):
            raise RuntimeError(reasons.TEXT[res["reason"]] + ". Try this run again later.")
        row = {"start": w["start"], "end": w["end"], "path": w["path"],
               "result": {"title": res["title"], "artist": res["artist"]} if res["status"] == "song" else None}
        if res["status"] == "failed":
            row["failed"] = res["reason"]
        out.append(row)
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
