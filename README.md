# Music Backlog Adder

Turns a messy music backlog (LINE self-chat, iPhone notes, Obsidian note, links of
every shape) into a fast review-and-add loop for YouTube Music. Ingests all sources,
dedupes, resolves each item to a song with **minimal LLM use** (pure code first),
checks against your existing playlists, and lets you listen + add with one click.

See `…/.claude/plans/ok-so-i-have-lovely-diffie.md` for the full design.

## Status — Phase 1 MVP (built)

Working now:
- **Ingest** of LINE / iPhone / Obsidian, idempotent re-import (safe to re-drop a
  fresh LINE export), URL canonicalization + dedup with send-count aggregation.
- **Resolvers (pure code):** YouTube (oEmbed + chapter-split for compilations),
  Spotify (oEmbed), plain text → search query. Instagram → manual bin (Phase 2).
- **Effort tiers + escalating retry** scaffolding; **LLM seam** (`pure_only` live,
  local/api/auto land in Phase 3).
- **YouTube Music client** (search, playlist read → dedup cache, add, suggestion
  bootstrap) — needs one-time auth (below).
- **Review web UI:** weighted picker, embedded source/player, ranked playlists,
  add / reject / do-later / rabbit-hole bin / note / manual-resolve.
- **Background worker**, manual bin + "re-run at higher effort", add history.

Deferred: Instagram fingerprinting (Phase 2), LLM paths + web search (Phase 3),
auto-add mode UI + revert, rabbit-hole exploration (Phase 3), max-scrape (Phase 4).

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Secret / auth files (not in git)

All credentials and the personal backlog live outside the repo (see `.gitignore`).
Each secret file has a committed `*.example.*` template — copy it and fill in your
own values (details in **Connect YouTube Music** below):

| real file (gitignored) | template | what it is |
|---|---|---|
| `oauth_client.json` | `oauth_client.example.json` | Google OAuth client id/secret |
| `dataapi_token.json` | `dataapi_token.example.json` | YouTube Data API refresh token (written by `scripts/setup_dataapi.py`) |
| `browser_auth.json` | `browser_auth.example.json` | YT Music browser-cookie auth (fallback) |
| `instagram_cookies.txt` | `instagram_cookies.example.txt` | Instagram cookies for yt-dlp (reels) |
| `anthropic_key.txt` | `anthropic_key.example.txt` | Anthropic API key (optional; multi-song combine) |

The `data/` folder (DB, logs, cache, and your `data/sources/` files) is also
gitignored and recreated at runtime — re-add your sources via **Setup → Sources**.

### Run the app
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8077
```
Open http://127.0.0.1:8077 . Click **Import / re-import sources** on the dashboard,
then go to **Review**.

### CLI (no server)
```powershell
.\.venv\Scripts\python.exe manage.py import
.\.venv\Scripts\python.exe manage.py resolve 300
.\.venv\Scripts\python.exe manage.py stats
```

### Connect YouTube Music (pluggable auth — pick a mode in Setup)

Four interchangeable auth modes (set via **Setup → Auth method**, stored as
`ytm_auth_mode`):

| mode | how | durability | notes |
|---|---|---|---|
| **hybrid** ⭐ | free `yt-dlp` search + official Data API adds | durable (refresh token) | recommended; only adds use quota (~200/day) |
| **oauth** | official Data API v3 for everything | durable | search uses quota (~100/day) |
| **cookie_manual** | paste browser cookies | expires fast (re-paste) | unlimited search/adds |
| **cookie_auto** | Playwright auto-cookie | best-effort | needs one-time browser login |

**Recommended setup (hybrid/oauth — durable, never re-paste):**
1. One-time Google Cloud: enable **YouTube Data API v3**, an OAuth consent screen
   (External + add yourself as Test user), and an OAuth client (the device-flow /
   "TVs and Limited Input" client works). Put its id/secret in `oauth_client.json`.
2. Device login (prints a URL + code; approve in your browser):
   ```powershell
   $env:PYTHONPATH='.'; .\.venv\Scripts\python.exe scripts\setup_dataapi.py
   ```
   Writes `dataapi_token.json` (auto-renewing refresh token).
3. In Setup pick **hybrid** (or **oauth**), then **Sync my playlists → select → Save**.

**cookie_manual** (fallback, no quota): capture request headers from a
`music.youtube.com` `/youtubei/v1/` POST → paste into `data/_headers_raw.txt` →
`python scripts\setup_ytmusic.py`. Keep ALL cookies incl. `__Secure-*PSIDTS`
(they're required). Expires when Google rotates the session (can be minutes).

**cookie_auto** (best-effort): `pip install playwright` + `playwright install
chromium`, then `python scripts\setup_auto_cookie.py` and log in once.

Verify any mode: `.\.venv\Scripts\python.exe manage.py ytmusic-test`

## Phase 0 spike results (verified against the real data)
- ✅ Ingest: 3,830 mentions → 3,218 unique links; re-import is idempotent (0 new).
- ✅ Pure-code resolve: YouTube/Spotify/text resolve to songs; compilation
  chapter-split wired via yt-dlp.
- ⚠️ **Instagram needs login cookies** even to read a caption. Phase 2's default
  strategy must use `yt-dlp --cookies-from-browser`; without it, reels fall to the
  manual bin (current Phase 1 behavior).
- ⏳ `ytmusicapi` / `shazamio` are unofficial — isolated behind their own modules.

## Layout
```
app/
  ingest/     parsers (line, obsidian, iphone) + dedup runner
  normalize/  URL canonicalization + link-kind detection
  resolve/    resolvers (youtube, spotify, text, instagram), classify, runner
  ytmusic/    ytmusicapi wrapper + match/dedup + suggestion bootstrap
  llm/        single llm_resolve() seam (pure/local/api/auto)
  web/        Jinja templates
  picker.py suggest.py workers.py review.py main.py
manage.py     CLI
scripts/      Phase 0 spikes
```
