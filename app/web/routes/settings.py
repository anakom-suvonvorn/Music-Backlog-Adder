"""Preferences, save-as-you-go settings and Setup (its six tabs). (Split out of app/main.py, D46.)"""
from __future__ import annotations

import json
from pathlib import Path
from datetime import date, timedelta
from urllib.parse import quote, urlencode
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from app import analytics, paging, review, workers
from app import models_download as _models_download
from app.logsetup import log as _log
from app.db.models import (
    AddHistory,
    Bin,
    Link,
    LinkSong,
    Playlist,
    RawMention,
    Song,
    SourceFile,
)
from app.db.session import get_session, init_db, set_setting, get_setting
from app.ingest.runner import import_all
from app.picker import pick_next
from app.resolve.runner import resolve_pending
from app.ytmusic import client
from app.db.models import tier_label  # noqa: E402
from app.web.nav import kind_label, ui_frame  # noqa: E402
from app import item_dates, review_pool  # noqa: E402
from fastapi import APIRouter
from app import config as _config_static
from app.web.routes.shared import TEMPLATES, _inline, _review_url, _with_params  # noqa: F401

router = APIRouter()



def _line_who(path: str, name: str) -> dict | None:
    """For Setup: the name a LINE file is read as (the setting, or worked out) and the senders in it."""
    import os
    from app.ingest import line as _line
    from app.ingest.runner import _resolve_path
    full = _resolve_path(path)
    if not os.path.exists(full):
        return None
    counts = _line.senders(full)
    who = name or _line.guess_sender(counts, _line.other_person(full))
    others = [(n, c) for n, c in counts.most_common() if n != who][:4]
    return {"who": who, "n": counts.get(who, 0), "set": bool(name), "others": others}


@router.get("/preferences", response_class=HTMLResponse)
def preferences_page(request: Request):
    """How the app looks (light/dark, theme, your own colours) and behaves for you (review
    picking, snoozing, labelling, the Dashboard chart). Everything saves as it changes."""
    from app.web.nav import CUSTOM_KEYS
    keys = ["already_in_behavior", "pick_model", "pick_send_power", "pick_age_by", "picker_stepdown", "pick_dup_bonus", "pick_already_in_factor",
            "skip_delay_mode", "skip_delay_value", "label_skip_after", "others_mode",
            "others_threshold", "others_coverage", "others_buffer", "keep_sound"]
    with get_session() as s:
        vals = {k: get_setting(s, k, _config_static.DEFAULT_SETTINGS.get(k, "")) for k in keys}
    return TEMPLATES.TemplateResponse(request, "preferences.html", {"v": vals, "colour_keys": CUSTOM_KEYS})


@router.post("/settings/set")
def settings_set(request: Request, key: str = Form(...), value: str = Form(default="")):
    """Save one setting (Preferences and Setup save each as it changes). Picking a colour theme
    also drops your own colours, so the theme shows as it is (Preferences says so)."""
    from fastapi.responses import JSONResponse
    from app import settings_spec
    with get_session() as s:
        res = settings_spec.save(s, key, value)
        if res.get("ok") and key == "ui_theme":
            set_setting(s, "ui_custom_colours", "{}")
    if _inline(request):
        return JSONResponse(res, status_code=200 if res["ok"] else 400)
    back = request.headers.get("referer") or "/preferences"
    return RedirectResponse(back if back.startswith(str(request.base_url)) else "/preferences", status_code=303)


@router.post("/preferences/colour")
def preferences_colour(request: Request, key: str = Form(...), mode: str = Form(...), value: str = Form(default="")):
    """Your own colour for one theme variable in one mode; an empty value puts the theme's back."""
    from fastapi.responses import JSONResponse
    from app.web.nav import CUSTOM_KEYS, _is_colour, custom_colours
    if key not in CUSTOM_KEYS or mode not in ("light", "dark") or (value and not _is_colour(value)):
        return JSONResponse({"ok": False, "error": "That isn't a colour this page can set."}, status_code=400)
    with get_session() as s:
        cols = custom_colours(get_setting(s, "ui_custom_colours", "{}"))
        if value:
            cols[mode][key] = value
        else:
            cols[mode].pop(key, None)
        set_setting(s, "ui_custom_colours", json.dumps(cols))
    return JSONResponse({"ok": True, "custom": cols})


# --- Setup ----------------------------------------------------------------

@router.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request, msg: str | None = None):
    with get_session() as s:
        # Exclude the "Liked Music" stand-in — it's an internal target for the ♥ Like
        # action, not a syncable/selectable playlist.
        playlists = s.scalars(select(Playlist).where(
            Playlist.ytmusic_playlist_id != review._LIKED_MUSIC_PID)).all()
        selected_count = sum(1 for p in playlists if p.is_selected)
        # Every setting Setup shows (Preferences has the rest); each saves itself (/settings/set).
        from app import settings_spec
        settings = {k: get_setting(s, k, _config_static.DEFAULT_SETTINGS.get(k, "")) or
                    _config_static.DEFAULT_SETTINGS.get(k, "") for k in settings_spec.SPEC}
        settings.setdefault("ms_ocr_fps", "1.0")
        if not settings.get("ms_ocr_fps"):
            settings["ms_ocr_fps"] = "1.0"
        if not settings.get("ms_ocr_max_frames"):
            settings["ms_ocr_max_frames"] = "80"
        from app.multisong import pipeline as _msp
        ms_windows = _msp._shazam_pairs(s)  # [(window, stride), ...] for the UI
        from app.db.models import RawMention as _RM
        # "last_new" = when this file last brought in new items (the newest mention's time).
        # last_imported_at changes on every re-read, even one that finds nothing new.
        sources_info = [
            {"src": sf, "mentions": n, "last_new": newest}
            for sf in s.scalars(select(SourceFile).order_by(SourceFile.id)).all()
            for n, newest in [s.execute(select(func.count(), func.max(_RM.created_at))
                                        .where(_RM.source_file_id == sf.id)).one()]
        ]
        # LINE sources: whose messages are read, and who else is in the file (D53).
        line_name = get_setting(s, "line_sender_name", "") or ""
        for it in sources_info:
            if it["src"].kind == "line":
                it["line"] = _line_who(it["src"].path, line_name)
        settings["line_sender_name"] = line_name
        from app import config as _cfg
        ig_ready = _cfg.IG_COOKIES_PATH.exists()
        ig_pending = s.scalar(select(func.count()).select_from(Link).where(
            Link.kind.in_(["ig_reel", "ig_post"]), Link.fetch_status == "pending"))
        from app.llm import api_anthropic, local_ollama
        # Non-blocking (see /llm note): keep the Setup page from waiting on a dead Ollama.
        llm_status = {"ollama": local_ollama.available_cached(), "api": api_anthropic.available()}
        return TEMPLATES.TemplateResponse(
            request, "setup.html",
            {"playlists": playlists, "msg": msg, "selected_count": selected_count,
             "refreshing": workers.status().get("refreshing", False),
             "ytm_configured": client.is_configured(),
             "ig_ready": ig_ready, "ig_pending": ig_pending, "llm_status": llm_status,
             "caption_missing": _models_download.missing(),
             "auth": client.backend_status(), "settings": settings,
             "ms_windows": ms_windows, "sources_info": sources_info,
             "ytm_health": client.connection_health()},
        )


@router.post("/setup/llm-test")
def setup_llm_test():
    from app.llm.resolver import llm_resolve
    with get_session() as s:
        mode = get_setting(s, "llm_mode", "pure_only")
        if mode == "pure_only":
            msg = "The AI helper is off. Pick how to use it above, then test again."
        else:
            if mode in ("local", "auto"):
                from app.llm import local_ollama
                local_ollama.ensure_running()
            res = llm_resolve(s, "clean_query",
                              {"text": "300 memes in one song"}, difficulty=0.6)
            msg = (f"The AI helper answered: {res}" if res else
                   "The AI helper didn't answer. Check that it's running (on this computer) or that a key is set (online).")
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@router.get("/setup/ig-progress")
def ig_progress():
    from fastapi.responses import JSONResponse
    kinds = ["ig_reel", "ig_post"]
    with get_session() as s:
        def c(st):
            return s.scalar(select(func.count()).select_from(Link).where(
                Link.kind.in_(kinds), Link.fetch_status == st)) or 0
        pending, fetched = c("pending"), c("fetched")
        manual, failed = c("needs_manual"), c("failed")
        shazam = s.scalar(select(func.count()).select_from(Song).where(Song.resolution_method == "shazam")) or 0
        caption = s.scalar(select(func.count()).select_from(Song).where(Song.resolution_method == "ig_caption")) or 0
    total = pending + fetched + manual + failed
    return JSONResponse({"total": total, "pending": pending, "fetched": fetched,
                         "manual": manual, "failed": failed,
                         "by_shazam": shazam, "by_caption": caption,
                         "processed": total - pending})


@router.get("/setup/match-progress")
def match_progress():
    from fastapi.responses import JSONResponse
    with get_session() as s:
        matched = s.scalar(select(func.count()).select_from(Song).where(
            Song.status == "resolved", Song.ytmusic_video_id.is_not(None))) or 0
        pending = s.scalar(select(func.count()).select_from(Song).where(
            Song.status == "resolved", Song.ytmusic_video_id.is_(None))) or 0
        failed = s.scalar(select(func.count()).select_from(Song).where(
            Song.status == "unmatched")) or 0
    return JSONResponse({"total": matched + pending + failed, "matched": matched,
                         "pending": pending, "failed": failed})


@router.post("/setup/models/download")
def models_download_start():
    """Fetch the caption model's 135 MB text encoder from the project's release (D54); Setup polls."""
    started = _models_download.start()
    return JSONResponse({"ok": True, "started": started})


@router.get("/setup/models/progress")
def models_download_progress():
    return JSONResponse({**_models_download.PROGRESS, "missing": _models_download.missing()})


@router.post("/setup/rematch")
def setup_rematch():
    """Re-match ALL undecided songs to proper YouTube Music versions (clears their
    videoId so the worker re-resolves them via YT Music search)."""
    with get_session() as s:
        from app.ytmusic import match
        n = match.rematch_undecided(s)
    return RedirectResponse(f"/setup?msg={quote(f'{n} songs queued for re-matching to YT Music versions.')}", status_code=303)


@router.post("/setup/retry-unmatched")
def setup_retry_unmatched():
    """Retry only the songs that failed to match (status 'unmatched')."""
    with get_session() as s:
        from app.ytmusic import match
        n = match.retry_unmatched(s)
    return RedirectResponse(f"/setup?msg={quote(f'{n} failed songs queued to retry matching.')}", status_code=303)


@router.post("/setup/reprocess-instagram")
def reprocess_instagram():
    """Reset Instagram reels/posts that couldn't be auto-resolved back to pending so
    the worker re-runs them with the fingerprint+caption strategy."""
    with get_session() as s:
        from sqlalchemy import update
        s.execute(
            update(Link)
            .where(Link.kind.in_(["ig_reel", "ig_post"]),
                   Link.fetch_status.in_(["needs_manual", "failed"]),
                   Link.resolution_exhausted.is_(False))
            .values(fetch_status="pending", max_effort_tried=-1, retry_at=None, fail_tries=None)
        )
    return RedirectResponse(f"/setup?msg={quote('Instagram reels queued for processing.')}", status_code=303)


@router.get("/setup/cache-progress")
def setup_cache_progress():
    from fastapi.responses import JSONResponse
    return JSONResponse(workers.cache_progress())


@router.post("/setup/auth-mode")
def setup_auth_mode(ytm_auth_mode: str = Form(...)):
    with get_session() as s:
        set_setting(s, "ytm_auth_mode", ytm_auth_mode)
    client.reset_client()
    return RedirectResponse(f"/setup?msg={quote('Auth mode set to ' + ytm_auth_mode)}", status_code=303)


@router.post("/setup/sync-playlists")
def setup_sync():
    with get_session() as s:
        try:
            n = client.sync_library_playlists(s)
            msg = (f"Synced {n} playlists. Note: this only updates the playlist list — "
                   "use “Refresh playlist caches” below to pull their tracks for duplicate detection.")
        except Exception:
            msg = "Sync failed — check the YouTube Music connection in Auth method."
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@router.post("/setup/refresh-caches")
def setup_refresh_caches():
    """Re-pull selected playlists' tracks into the cache + re-flag duplicates,
    in the background (shows the cache-progress bar). Use after adding songs to a
    playlist outside the app, or if a duplicate isn't being detected."""
    if client.is_configured():
        workers.refresh_selected_async()
        msg = "Refreshing playlist track caches + re-checking duplicates in the background…"
    else:
        msg = "Connect YouTube Music first (Auth method)."
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@router.post("/setup/restart-server")
def setup_restart_server(request: Request):
    """Restart the app in one click (to load code changes) instead of Stop + the launcher.
    A hidden helper (scripts/restart_app.py, its own process so it outlives this one) waits for
    the port to free and starts the app with the same command; this process exits right after
    answering. setup.js then waits for the app to answer again and reloads the page."""
    import os
    import subprocess
    import sys
    import threading
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    # The project's own Python (.venv), not the base one Windows' venv launcher hands over in
    # sys.executable; pythonw again if the app was started windowless.
    scripts = Path(sys.prefix) / "Scripts"
    name = "pythonw.exe" if Path(sys.executable).name.lower() == "pythonw.exe" else "python.exe"
    exe = scripts / name if (scripts / name).exists() else Path(sys.executable)
    quiet = scripts / "pythonw.exe"  # no console window for the helper
    helper_py = str(quiet if quiet.exists() else exe)
    port = request.url.port or 8077
    log = root / "data" / ("_preview" if os.environ.get("MBA_PREVIEW") else "") / "server.log"
    cmd = [str(exe), str(Path(sys.argv[0]).resolve()), *sys.argv[1:]]
    args = [helper_py, str(root / "scripts" / "restart_app.py"), str(port), str(log), *cmd]
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        try:  # leave any job object the app runs in, so the helper isn't killed with it
            subprocess.Popen(args, cwd=str(root), creationflags=flags | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        except OSError:  # the job doesn't allow leaving it: start the helper inside it
            subprocess.Popen(args, cwd=str(root), creationflags=flags,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    except OSError as e:
        _log().warning("restart: couldn't start the helper: %s", e)
        return JSONResponse({"error": f"Couldn't restart: {e}. Use Stop the app and the launcher instead."}, status_code=500)
    _log().info("restart: helper started, exiting (port %s)", port)

    def _exit():
        import time
        time.sleep(0.6)  # let the answer reach the page first
        os._exit(0)

    threading.Thread(target=_exit, daemon=True).start()
    return JSONResponse({"ok": True})


@router.post("/setup/stop-server")
def setup_stop_server():
    """Shut the app down (since it now runs windowless via the launcher, there's no
    terminal to Ctrl+C). Exits the process shortly after this response is sent."""
    import os
    import threading

    def _shutdown():
        import time
        time.sleep(0.6)  # let the HTTP response flush first
        os._exit(0)

    threading.Thread(target=_shutdown, daemon=True).start()
    return HTMLResponse(
        "<html><body style='font-family:system-ui;background:#14151a;color:#e8e8ee;"
        "padding:40px'><h2>🛑 Music Backlog Adder is shutting down…</h2>"
        "<p>You can close this tab. To start it again, run "
        "<b>Start Music Backlog Adder</b>.</p></body></html>"
    )


@router.post("/setup/oauth/start")
def setup_oauth_start():
    """Begin in-app Google re-authentication (device flow). Returns the URL + code."""
    from fastapi.responses import JSONResponse
    from app.ytmusic import oauth_setup
    try:
        return JSONResponse(oauth_setup.start())
    except Exception as e:
        return JSONResponse({"error": str(e)[:200]}, status_code=400)


@router.get("/setup/oauth/poll")
def setup_oauth_poll():
    """Poll whether the user approved the device flow; writes the token when done."""
    from fastapi.responses import JSONResponse
    from app.ytmusic import oauth_setup
    return JSONResponse(oauth_setup.poll())


@router.post("/setup/source/update")
async def source_update(source_id: int = Form(...), file: UploadFile = File(...)):
    """Replace an existing source with a newer version (a superset) and re-import.
    Re-import is idempotent (id-based content hash), so only genuinely new lines add
    new items; the background worker then resolves them."""
    import os
    from app.ingest.runner import _resolve_path, import_source, line_note
    content = await file.read()
    with get_session() as s:
        src = s.get(SourceFile, source_id)
        if not src:
            return RedirectResponse(f"/setup?msg={quote('Source not found.')}", status_code=303)
        if src.kind == "quick":  # Quick add has no file to update (D50)
            return RedirectResponse(f"/setup?msg={quote('Quick add has no file: add things on its page.')}", status_code=303)
        dest = _resolve_path(src.path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(content)
        res = import_source(s, src)
        s.commit()
        name = src.name
    _log().info("source update '%s': +%d mentions, +%d links (file %d bytes)",
                name, res["new_mentions"], res["new_links"], len(content))
    workers.kick()
    msg = (f"Updated “{name}”: +{res['new_mentions']} new items "
           f"({res['new_links']} new unique). Resolving in the background.") + line_note(res)
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@router.post("/setup/source/add")
async def source_add(name: str = Form(...), kind: str = Form(...), file: UploadFile = File(...)):
    """Add a NEW source file: save it into data/sources/, register it, and import."""
    import os
    from app import config as _cfg
    from app.ingest.runner import PARSERS, import_source, line_note
    if kind not in PARSERS:
        return RedirectResponse(f"/setup?msg={quote('Unknown source type.')}", status_code=303)
    content = await file.read()
    fname = os.path.basename(file.filename or "") or f"{name}.txt"
    _cfg.SOURCES_DIR.mkdir(parents=True, exist_ok=True)
    dest = _cfg.SOURCES_DIR / fname
    i = 1
    while dest.exists():
        stem, ext = os.path.splitext(fname)
        dest = _cfg.SOURCES_DIR / f"{stem} ({i}){ext}"
        i += 1
    dest.write_bytes(content)
    rel = os.path.relpath(str(dest), _cfg.ROOT).replace("\\", "/")
    with get_session() as s:
        src = SourceFile(name=name.strip() or fname, kind=kind, path=rel)
        s.add(src)
        s.flush()
        res = import_source(s, src)
        s.commit()
    workers.kick()
    msg = (f"Added “{name}”: {res['new_mentions']} items "
           f"({res['new_links']} new unique). Resolving in the background.") + line_note(res)
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@router.post("/setup/verify-added")
def setup_verify_added():
    """Re-pull the playlists, then check every 'added' song is REALLY in its playlist;
    revert phantom adds (e.g. made while disconnected) so they return to review."""
    if client.is_configured():
        workers.refresh_selected_async(verify=True)
        msg = ("Re-pulling playlists and verifying your added songs in the background — "
               "phantom adds (marked added but not actually in the playlist) will be sent "
               "back to review.")
    else:
        msg = "Connect YouTube Music first (Auth method)."
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@router.post("/setup/select-playlists")
def setup_select(selected: list[int] = Form(default=[])):
    with get_session() as s:
        chosen = set(selected)
        for pl in s.scalars(select(Playlist)).all():
            pl.is_selected = pl.id in chosen
    # Heavy work (caching thousands of tracks + bootstrap) runs in the background
    # so this request returns immediately.
    if client.is_configured():
        workers.refresh_selected_async()
    msg = "Saved. Refreshing playlist caches + learning in the background…"
    return RedirectResponse(f"/setup?msg={quote(msg)}", status_code=303)


@router.post("/settings/shazam-passes")
def settings_shazam_passes(request: Request, pairs: str = Form(...)):
    """Setup > Multi-song finder > listening passes, saved whenever a row changes. `pairs` is
    JSON [[clip_s, every_s], ...]. (The old one-big-form /setup/settings is gone: every setting
    now saves itself through /settings/set.)"""
    from fastapi.responses import JSONResponse
    from app import settings_spec
    try:
        data = json.loads(pairs)
    except ValueError:
        data = []
    with get_session() as s:
        res = settings_spec.save_shazam_passes(s, data)
    return JSONResponse(res, status_code=200 if res["ok"] else 400)
