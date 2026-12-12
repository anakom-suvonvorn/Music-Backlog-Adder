"""Start the app in preview mode (config.PREVIEW) on port 8079, next to the real one on 8077.

Used by `.claude/launch.json` "preview". Refresh its database copy with scripts/preview_db.py.
"""
import os
import sys
from pathlib import Path

os.environ["MBA_PREVIEW"] = "1"
os.chdir(Path(__file__).resolve().parent.parent)
sys.path.insert(0, os.getcwd())

import uvicorn  # noqa: E402

uvicorn.run("app.main:app", host="127.0.0.1", port=8079, log_level="warning")
