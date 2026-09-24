"""One-time login for cookie_auto mode.

Opens a dedicated Chromium window (persistent profile). Log into YouTube Music in
it, then return here and press Enter. After that, the app can pull fresh cookies
from this profile automatically (no more manual pasting).

Prereqs:  pip install playwright   &&   playwright install chromium
Run:      python scripts/setup_auto_cookie.py
"""
from __future__ import annotations

import sys

from app.config import AUTO_COOKIE_PROFILE


def main() -> None:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("Playwright not installed. Run: pip install playwright && playwright install chromium")
        sys.exit(1)

    AUTO_COOKIE_PROFILE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(AUTO_COOKIE_PROFILE), headless=False)
        page = ctx.new_page()
        page.goto("https://music.youtube.com")
        print("\nLog into YouTube Music in the opened window.")
        input("When you're logged in and see your library, press Enter here… ")
        cookies = ctx.cookies()
        ctx.close()

    ok = any(c["name"] == "__Secure-3PAPISID" for c in cookies)
    print("Login detected ✓" if ok else "Could not detect login — try again.")


if __name__ == "__main__":
    main()
