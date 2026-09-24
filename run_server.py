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

import uvicorn  # noqa: E402

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8077, log_level="warning")
