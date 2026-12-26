"""Filesystem paths and a few static defaults.

Runtime-tunable settings (llm_mode, auto-add threshold, picker curve, etc.)
live in the DB `settings` table, not here. This module only knows where
things are on disk and the seed defaults for first run.
"""
from __future__ import annotations

from pathlib import Path

import os

# Project root = the folder that contains this app/ package.
ROOT = Path(__file__).resolve().parent.parent

# MBA_DATA_DIR (optional, relative to ROOT or absolute) points the app at another data folder: used to
# check what a brand-new install looks like (an empty folder; with MBA_PREVIEW=1 so no logins are read).
# Keep it on the project's drive: source paths are stored relative to ROOT.
DATA_DIR = (ROOT / os.environ["MBA_DATA_DIR"]) if os.environ.get("MBA_DATA_DIR") else ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
MULTISONG_DIR = DATA_DIR / "multisong"   # per-run artifacts (OCR frames, audio clips)
SOURCES_DIR = DATA_DIR / "sources"       # imported source files (LINE/notes/obsidian)
DB_PATH = DATA_DIR / "backlog.db"

# Trained models that come with the app (D54): used when you haven't trained your own in data/detector/.
# Only weights and thresholds live here, never per-video results. Refreshed by scripts/ship_models.py.
SHIPPED_MODELS_DIR = ROOT / "models"
# The caption model's text encoder (public intfloat/multilingual-e5-small, int8 ONNX, 135 MB) is too big for
# git: it's a download from this project's GitHub release (docs/HOW_TO_RELEASE_MODELS.md), checked by SHA-256.
MODELS_RELEASE_URL = "https://github.com/anakom-suvonvorn/Music-Backlog-Adder/releases/download/models-v1/"
CAPTION_ENCODER_FILES = {
    "encoder.onnx": "da62f31732482ba6ccb3aecbde06a6b347985c6c078293ce19247d1dd93864c5",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
}

# Preview mode (MBA_PREVIEW=1, used by `.claude/launch.json` "preview"): a second copy of the app
# for working on the pages while the real one runs. It reads a COPY of the database and keeps its
# log and login files in data/_preview/, where there are none, so it can't reach YouTube or
# Instagram and nothing it does touches real data. Run/media files are still read from the real
# folders. Background work is skipped too (see main._startup). Refresh the copy with
# `scripts/preview_db.py`.
PREVIEW = os.environ.get("MBA_PREVIEW") == "1"
PREVIEW_DIR = DATA_DIR / "_preview"
if PREVIEW:
    DB_PATH = PREVIEW_DIR / "backlog.db"

# Auth material for the unofficial YouTube Music client (created during setup).
# OAuth (durable, preferred) needs both a token file (oauth.json) and the OAuth
# client credentials (oauth_client.json: {client_id, client_secret}). Browser
# cookies (browser_auth.json) are the fragile fallback.
YTMUSIC_AUTH_PATH = ROOT / "browser_auth.json"
OAUTH_TOKEN_PATH = ROOT / "oauth.json"
OAUTH_CLIENT_PATH = ROOT / "oauth_client.json"

# Official YouTube Data API v3 (durable OAuth) — a "Desktop app" OAuth client's
# downloaded JSON, and the refresh-token store we create after the login flow.
DATAAPI_CLIENT_PATH = ROOT / "dataapi_client.json"
DATAAPI_TOKEN_PATH = ROOT / "dataapi_token.json"

# Playwright persistent profile dir for best-effort auto-cookie mode.
AUTO_COOKIE_PROFILE = DATA_DIR / "yt_profile"

# Instagram cookies (Netscape cookies.txt) for yt-dlp — needed to read reels.
IG_COOKIES_PATH = ROOT / "instagram_cookies.txt"

# yt-dlp needs a JavaScript runtime to fetch YouTube media, and only auto-detects Deno. Without
# one it can still read a video's info, but its downloads fail with HTTP 403. Node is here anyway
# (Drizzle Studio uses it), so point it there. Merge into any options used on YouTube.
YTDLP_YOUTUBE_OPTS = {"js_runtimes": {"node": {}}}

# Anthropic API key for the `api`/`auto` LLM path (env ANTHROPIC_API_KEY wins).
ANTHROPIC_KEY_PATH = ROOT / "anthropic_key.txt"

if PREVIEW:  # no logins in preview mode: point every secret at the (empty) preview folder
    YTMUSIC_AUTH_PATH = PREVIEW_DIR / "browser_auth.json"
    OAUTH_TOKEN_PATH = PREVIEW_DIR / "oauth.json"
    OAUTH_CLIENT_PATH = PREVIEW_DIR / "oauth_client.json"
    DATAAPI_CLIENT_PATH = PREVIEW_DIR / "dataapi_client.json"
    DATAAPI_TOKEN_PATH = PREVIEW_DIR / "dataapi_token.json"
    AUTO_COOKIE_PROFILE = PREVIEW_DIR / "yt_profile"
    IG_COOKIES_PATH = PREVIEW_DIR / "instagram_cookies.txt"
    ANTHROPIC_KEY_PATH = PREVIEW_DIR / "anthropic_key.txt"

# Sources made on first start. None (D53): each person adds their own files in Settings -> Your files
# (a fresh install used to get three sources named after the owner's files, which it didn't have).
DEFAULT_SOURCES: list[dict] = []

# Default values seeded into the `settings` table on first run.
DEFAULT_SETTINGS = {
    "ytm_auth_mode": "cookie_manual",       # cookie_manual | cookie_auto | oauth | hybrid
    "ig_strategy": "fingerprint_caption",   # fingerprint_caption | max_scrape
    "shazam_gap_s": "4",                    # seconds between two Shazam calls (4 has held up for hours)
    "read_labels": "true",                  # the song label Instagram and YouTube show on reels and Shorts
    "ig_label_gap_s": "8",                  # seconds between two label reads on Instagram (up to 1.8x, at random)
    "ig_label_quiet_min": "60",             # Instagram objected: no label reads for this long
    "listen_max": "10",                     # most 10 s pieces Shazam hears of one item (resolve/listen.py)
    "listen_gap_s": "15",                   # a stretch this long that wasn't heard yet gets another piece
    "listen_rest_s": "10",                  # a proven song leaves this much uncovered: listen for a second one
    "after_wrong": "look",                  # look | ask: rejected as wrong -> keep looking by itself
    "after_multiple": "run",                # run | ask: rejected as "several songs" -> the multi-song finder (needs ms_auto_run)
    "retry_batch": "25",                    # Manual bin: how many "Try the next ..." takes
    "unsure_songs": "mixed",                # mixed | hidden: "check this one" songs in Review
    "predict_several": "true",              # predict "several songs" for new items, also with the screener off
    "long_video_min": "30",                 # song-change prediction and sound download: at most this long
    "sound_check": "true",                  # compare the item's sound with the YouTube Music results
    "sound_points": "30",                   # this many points line up = same recording (wrong ones: 14 at most)
    "sound_points_jump": "15",              # enough to find a proven song again after a jump inside it
    "sound_try_songs": "3",                 # at most this many results are downloaded and compared
    "search_first": "5",                    # how many YouTube Music results a search takes
    "search_wide": "20",                    # none of those fits by name: look at this many
    "redo_try_songs": "8",                  # only the search was wrong: compare up to this many by sound
    "stuck_min": "10",                      # items wait but nothing finishes this long: warn, 0 = never
    "names_per_min": "30",                  # real names of older songs asked from YouTube, 0 = off
    "keep_sound": "all",                    # all | 30days (after the item is finished)
    "auto_add_enabled": "false",
    "auto_add_threshold": "0.9",            # min confidence to auto-add
    "already_in_behavior": "confirm",       # confirm | skip (songs already in a playlist)
    "dedup_match_mode": "videoid",          # videoid | videoid_name (how 'already in' is matched)
    "skip_delay_mode": "items",             # items | minutes | off (snooze on Skip/Do-later)
    "skip_delay_value": "20",               # how many items / minutes to snooze
    "text_scores_per_min": "60",            # older videos the title + caption model reads, 0 = off (label page's order)
    "label_skip_after": "10",               # labelling "Skip for now": back after this many more labels
    "pick_counter": "0",                    # internal: items shown so far (for items-mode)
    "llm_mode": "pure_only",                # pure_only | local | api | auto
    "llm_difficulty_threshold": "0.6",      # auto: escalate above this difficulty
    "llm_local_model": "qwen2.5:3b",        # Ollama model for the local path
    "llm_api_model": "claude-haiku-4-5-20251001",  # Anthropic model for the api path
    # Weighted picker. Rarity curve: each lower send-count tier gets (1-stepdown)x
    # the share of the one above it. Within a tier, items are weighted by song
    # affinity: +dup_bonus of weight per EXTRA pending item that resolves to the same
    # song (so a song you saved many times shows up more), and x already_in_factor
    # if the song is already in a selected playlist (shows up less, but never zero).
    "picker_stepdown": "0.5",
    "pick_dup_bonus": "1.0",
    "pick_already_in_factor": "0.5",
    # Dashboard "Odds of being shown next" donut — how the "Others" slice is decided.
    #  threshold: fold any item below `others_threshold` share into Others (the classic).
    #  coverage:  show the top items until they cover ~`others_coverage` of the chart,
    #             folding the rest; `others_buffer` is how far past coverage the LAST
    #             equal-probability group may push before it's dropped instead.
    "others_mode": "threshold",
    "others_threshold": "0.01",
    "others_coverage": "0.5",
    "others_buffer": "0.1",
    # Multi-song Shazam passes: JSON list of [window_s, stride_s] pairs. Each pair is a
    # separate sweep (short windows catch fast cuts; longer ones catch sustained songs).
    "ms_shazam_windows": "[[10, 5]]",
    # Multi-song detector. smart = probe only around predicted cuts (falls back to the full
    # sweep when there's no model, or when smart finds nothing); exhaustive = always sweep.
    "pick_age_bias": "0",            # -1 newer .. 0 off .. 1 older; tilts the pick odds by item age (D30)
    "line_sender_name": "",          # whose LINE messages are items; empty = whoever sent the most in the file (D53)
    "pick_model": "multiply",        # how Review's odds are made (D51): multiply (age x sends x ...) | tiers (send groups, the old way)
    "pick_send_power": "1.0",        # multiply model: sends part = sends ^ this (0 ignores sends, 1 = sent 5x is 5x as likely)
    "pick_age_by": "time",           # multiply model: age measured by first-sent time (default) or by order
    "ms_shazam_mode": "smart",
    "ms_use_marks": "true",          # a video with song parts marked on "Where is each song?": Shazam those, not the model's guesses
    "ms_clip_in_part": "true",       # smart mode: the clip stays inside its part (a short part sent whole); clip test 2026-12-19: 67.8% vs 63.2% named, fewer calls (D49)
    "ms_auto_run_marked": "true",    # auto-runs also take marked multi-song videos that were never run (first)
    "ms_comment_levels": "50,10,3",  # comments read, per parent: top comments, replies each, replies to those (D52)
    "ms_comment_sort": "top",        # "top" (most liked first) or "new"
    "ms_comment_chars": "6000",      # most characters of comments the AI is given
    "ms_gap_skip": "true",           # smart mode doesn't probe parts with no music (the sweep still does)
    "ms_screen_enabled": "true",     # score undecided videos in the background
    "ms_screen_gap_s": "30",         # seconds between videos (each is an Instagram request)
    "ms_auto_run": "true",           # run the pipeline by itself on flagged videos
    "ms_auto_daily_limit": "10",     # most automatic runs per 24 h (each can use an LLM call)
    "ms_auto_min_hit_rate": "0.1",   # an automatic run below this Shazam hit rate changes nothing
}


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    MULTISONG_DIR.mkdir(parents=True, exist_ok=True)
    SOURCES_DIR.mkdir(parents=True, exist_ok=True)
