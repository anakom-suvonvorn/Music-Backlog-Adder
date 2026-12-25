"""Local LLM backend via Ollama (http://localhost:11434).

Small instruction-following models (qwen2.5:3b, llama3.2:3b) run fine on the
user's RTX 3050 and are plenty for our extraction tasks. Returns the parsed JSON
result dict, or None on any failure (so callers fall back gracefully).
"""
from __future__ import annotations

import threading
import time

import httpx

from app.llm import prompts

# 127.0.0.1, not "localhost": on Windows, localhost resolves to ::1 (IPv6) first,
# so a probe when Ollama is down waits out BOTH the IPv6 and IPv4 connect attempts
# (~4.5s vs ~2.3s). A dead loopback port does NOT fast-refuse here (Windows SYN
# retransmit), so this probe is inherently slow when Ollama is off — hence the
# non-blocking cache below (`available_cached`) for anything on a page-render path.
OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:3b"


def _model() -> str:
    # Read the configured model lazily to avoid import cycles.
    try:
        from app.db.session import get_session, get_setting
        with get_session() as s:
            return get_setting(s, "llm_local_model", DEFAULT_MODEL) or DEFAULT_MODEL
    except Exception:
        return DEFAULT_MODEL


def available() -> tuple[bool, str]:
    """(reachable, info) — a REAL probe. Blocks 1–4.5s when Ollama is off (see the
    OLLAMA_URL note), so callers on a request path must use `available_cached()`."""
    try:
        r = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=1.5)
        if r.status_code == 200:
            models = [m.get("name") for m in r.json().get("models", [])]
            return True, ", ".join(models) or "no models pulled"
    except Exception as e:
        return False, str(e)[:60]
    return False, "unreachable"


# --- Non-blocking status for page renders --------------------------------
# The Settings and AI activity pages show Ollama reachability. Probing it inline made both
# pages take ~4.5s to load whenever Ollama was off (the common case, since
# llm_mode defaults to pure_only and Ollama isn't started). So cache the result
# and serve it stale-while-revalidate: always return instantly, refresh in the
# background when older than the TTL. `warm_status()` primes it at startup so
# even the first page view is instant.
_STATUS_TTL = 20.0
_status = {"ts": 0.0, "val": None}  # val: (bool, str) once probed, else None
_status_lock = threading.Lock()


def _refresh_status() -> None:
    if not _status_lock.acquire(blocking=False):
        return  # a refresh is already in flight
    try:
        _status["val"] = available()
        _status["ts"] = time.time()
    finally:
        _status_lock.release()


def available_cached() -> tuple[bool, str]:
    """Last-known (reachable, info) with NO blocking. Kicks a background refresh
    when the cached value is missing or stale. Safe for request handlers."""
    if _status["val"] is None:
        threading.Thread(target=_refresh_status, daemon=True).start()
        return (False, "checking…")
    if time.time() - _status["ts"] > _STATUS_TTL:
        threading.Thread(target=_refresh_status, daemon=True).start()
    return _status["val"]


def warm_status() -> None:
    """Prime the status cache in the background (call once at startup)."""
    threading.Thread(target=_refresh_status, daemon=True).start()


def ensure_running() -> bool:
    """Start `ollama serve` in the background if it isn't already running, so the
    user doesn't have to launch it themselves. Returns True if reachable."""
    import shutil
    import subprocess

    def _mark(res: tuple[bool, str]) -> None:
        _status["val"] = res
        _status["ts"] = time.time()

    res = available()
    if res[0]:
        _mark(res)  # keep the page-status cache fresh
        return True
    exe = shutil.which("ollama")
    if not exe:
        return False
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen([exe, "serve"], creationflags=flags,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        return False
    for _ in range(10):
        time.sleep(1)
        res = available()
        if res[0]:
            _mark(res)
            return True
    return False


def run(task_type: str, payload: dict) -> dict | None:
    user = prompts.build_user_prompt(task_type, payload)
    if user is None:
        return None
    body = {
        "model": _model(),
        "format": "json",
        "stream": False,
        "options": {"temperature": 0.1},
        "messages": [
            {"role": "system", "content": prompts.system_prompt()},
            {"role": "user", "content": user},
        ],
    }
    try:
        r = httpx.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=60)
        if r.status_code != 200:
            return None
        content = r.json().get("message", {}).get("content", "")
    except Exception:
        return None
    return prompts.parse(task_type, content)
