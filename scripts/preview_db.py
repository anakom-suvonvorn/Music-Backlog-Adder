"""Copy the real database into data/_preview/ for preview mode (config.PREVIEW).

Uses SQLite's backup API, so it is safe while the real app is running (WAL included).
Run: .venv/Scripts/python.exe scripts/preview_db.py
"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402

src = config.DATA_DIR / "backlog.db"
config.PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
dst = config.PREVIEW_DIR / "backlog.db"
with sqlite3.connect(src) as a, sqlite3.connect(dst) as b:
    a.backup(b)
print(f"copied {src} -> {dst} ({dst.stat().st_size // 1024} KB)")
