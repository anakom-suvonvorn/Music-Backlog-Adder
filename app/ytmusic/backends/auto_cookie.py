"""Best-effort auto-cookie mode (Playwright).

Idea: keep a dedicated logged-in browser profile; whenever we need auth, launch
it headless, read the *current* cookies (fresh SIDTS and all), and hand them to
the cookie backend. This sidesteps the manual re-paste + fast expiry problem,
because the live session keeps the cookies fresh.

Caveats (why it's "best-effort", not the default): Playwright must be installed
(`pip install playwright` + `playwright install chromium`), and you must log into
YouTube Music once in the dedicated profile (scripts/setup_auto_cookie.py) — and
Google sometimes blocks sign-in inside automated browsers. When it works, it's
the smoothest cookie option; when it doesn't, use oauth/hybrid.
"""
from __future__ import annotations

from app import config
from app.ytmusic.backends.base import YTMusicNotConfigured
from app.ytmusic.backends.cookie import CookieBackend

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36")


def _extract_cookies(headless: bool = True) -> dict | None:
    """Launch the persistent profile and return a ytmusicapi headers dict, or None."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        raise YTMusicNotConfigured(
            "cookie_auto needs Playwright: `pip install playwright` then "
            "`playwright install chromium`, then run scripts/setup_auto_cookie.py."
        )
    if not config.AUTO_COOKIE_PROFILE.exists():
        raise YTMusicNotConfigured(
            "No logged-in profile yet — run scripts/setup_auto_cookie.py first."
        )

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(config.AUTO_COOKIE_PROFILE), headless=headless
        )
        try:
            page = ctx.new_page()
            page.goto("https://music.youtube.com", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
            cookies = ctx.cookies()
        finally:
            ctx.close()

    relevant = [c for c in cookies if "google" in c["domain"] or "youtube" in c["domain"]]
    if not any(c["name"] == "__Secure-3PAPISID" for c in relevant):
        return None  # not logged in
    cookie_str = "; ".join(f"{c['name']}={c['value']}" for c in relevant)
    return {
        "accept": "*/*",
        "accept-language": "en-US,en;q=0.9",
        "content-type": "application/json",
        "origin": "https://music.youtube.com",
        "user-agent": _UA,
        "x-goog-authuser": "0",
        "authorization": "SAPISIDHASH placeholder",
        "cookie": cookie_str,
    }


def make_auto_cookie_backend() -> CookieBackend:
    headers = _extract_cookies(headless=True)
    if not headers:
        raise YTMusicNotConfigured("Auto-cookie profile isn't logged in.")
    return CookieBackend(auth_source=headers)
