"""Download the caption model's text encoder from the project's GitHub release (D54).

The encoder (public multilingual-e5-small, int8 ONNX) and its tokenizer are 135 MB, too big for git, so
they're release assets (`config.MODELS_RELEASE_URL`). Each file goes to a `.part` file, is checked against
its SHA-256 in `config.CAPTION_ENCODER_FILES` and only then renamed into place, so a broken or tampered
download never becomes the model. Background work = thread + progress dict + poll, like the other bars.
"""
from __future__ import annotations

import hashlib
import threading
import urllib.request

from app import config

DEST = config.DATA_DIR / "detector" / "caption"
_lock = threading.Lock()
PROGRESS: dict = {"active": False, "file": None, "done_bytes": 0, "total_bytes": 0, "error": None, "finished": False}


def missing() -> list[str]:
    return [name for name in config.CAPTION_ENCODER_FILES if not (DEST / name).exists()]


def _fetch(name: str, sha256: str, on_bytes) -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    part = DEST / (name + ".part")
    h = hashlib.sha256()
    req = urllib.request.Request(config.MODELS_RELEASE_URL + name, headers={"User-Agent": "music-backlog-adder"})
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        on_bytes(0, int(r.headers.get("Content-Length") or 0))
        while chunk := r.read(1 << 20):
            f.write(chunk)
            h.update(chunk)
            on_bytes(len(chunk), None)
    if h.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        raise ValueError(f"{name} didn't match its fingerprint (download damaged or changed); nothing was installed")
    part.replace(DEST / name)


def download_all(report=None) -> None:
    """Fetch every missing file. `report(name, done, total)` is told as bytes arrive."""
    for name in missing():
        state = {"done": 0, "total": 0}

        def on_bytes(n, total, name=name, state=state):
            if total is not None:
                state["total"] = total
            state["done"] += n
            if report:
                report(name, state["done"], state["total"])
        _fetch(name, config.CAPTION_ENCODER_FILES[name], on_bytes)


def _run() -> None:
    def report(name, done, total):
        PROGRESS.update(file=name, done_bytes=done, total_bytes=total)
    try:
        download_all(report)
        PROGRESS["finished"] = True
    except Exception as e:  # noqa: BLE001 - shown in Settings as is
        PROGRESS["error"] = (f"The download isn't there yet (HTTP {e.code}): the release may not be published."
                             if isinstance(e, urllib.error.HTTPError) else str(e))
    finally:
        PROGRESS["active"] = False


def start() -> bool:
    """Start the background download; False if one is already running."""
    with _lock:
        if PROGRESS["active"]:
            return False
        PROGRESS.update(active=True, file=None, done_bytes=0, total_bytes=0, error=None, finished=False)
    threading.Thread(target=_run, daemon=True, name="models-download").start()
    return True
