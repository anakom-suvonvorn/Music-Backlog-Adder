"""Start the app as a brand-new install would see it, on port 8081: an empty data folder
(data/_fresh, wiped first), preview mode (no logins, no background work). For checking the first-run
path (docs/PLAN_WORKS_FOR_ANYONE.md). Used by `.claude/launch.json` "fresh"."""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
fresh = ROOT / "data" / "_fresh"
shutil.rmtree(fresh, ignore_errors=True)
(fresh / "_preview").mkdir(parents=True)
os.environ["MBA_PREVIEW"] = "1"
os.environ["MBA_DATA_DIR"] = "data/_fresh"
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

uvicorn.run("app.main:app", host="127.0.0.1", port=8081, log_level="warning")
