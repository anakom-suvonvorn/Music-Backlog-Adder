"""Download the caption model's text encoder (135 MB) from the project's GitHub release (D54).
Same as Setup -> Multi-song finder -> Download. Files already there are skipped.

    .venv/Scripts/python.exe scripts/get_models.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import models_download  # noqa: E402

if not models_download.missing():
    print("already downloaded")
    sys.exit(0)
last = {"pct": -1}


def report(name, done, total):
    pct = int(done * 100 / total) if total else 0
    if pct != last["pct"]:
        last["pct"] = pct
        print(f"\r{name}: {pct}% of {total / 1e6:.0f} MB", end="", flush=True)


models_download.download_all(report)
print("\ndone: installed in data/detector/caption/")
