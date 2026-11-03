"""Windowless launcher for the web app (used by 'Start Music Backlog Adder.bat').

Run via pythonw.exe (no console). pythonw has no stdout/stderr, which crashes
uvicorn's logging — so we point them at a log file BEFORE importing uvicorn.
"""
import os
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))
os.makedirs("data", exist_ok=True)
_log = open(os.path.join("data", "server.log"), "a", buffering=1, encoding="utf-8")
sys.stdout = _log
sys.stderr = _log

if os.name == "nt":
    # Without a console of its own, every console program this starts (ffmpeg from our code,
    # yt-dlp, pydub inside shazamio) gets a fresh window. Windows Terminal ignores the SW_HIDE
    # some of them ask for, so the screener flashed one every 30 s (B28). CREATE_NO_WINDOW is
    # the one that works, and setting it here covers code we don't own too.
    import subprocess

    _popen_init = subprocess.Popen.__init__
    _OWN_CONSOLE = subprocess.CREATE_NEW_CONSOLE | subprocess.DETACHED_PROCESS

    def _no_window(self, *args, **kwargs):
        flags = kwargs.get("creationflags", 0) or 0
        if not flags & _OWN_CONSOLE:
            kwargs["creationflags"] = flags | subprocess.CREATE_NO_WINDOW
        _popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _no_window

import uvicorn  # noqa: E402

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8077, log_level="warning")
