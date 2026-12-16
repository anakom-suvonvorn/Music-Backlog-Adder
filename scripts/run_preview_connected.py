"""Preview copy on port 8080 with YouTube Music faked as connected, to look at the "connected" page layouts.

Layout checks only: there is no real login, so never press Add / Like / Search here. Shares the preview
DB copy (`data/_preview/`) with scripts/run_preview.py. Used by `.claude/launch.json` "preview-connected".
"""
import os
import sys
from pathlib import Path

os.environ["MBA_PREVIEW"] = "1"
os.chdir(Path(__file__).resolve().parent.parent)
sys.path.insert(0, os.getcwd())

from app.ytmusic import client  # noqa: E402

client.connection_health = lambda force=False, ttl=60.0: {"ok": True, "detail": "faked (layout preview)", "transient": False}

import uvicorn  # noqa: E402
from app.main import app  # noqa: E402

uvicorn.run(app, host="127.0.0.1", port=8080, log_level="warning")
