"""Fill `audio_facts` (length, no-music share) for every video whose spectrogram is on disk, so the
labelling page can filter by them. New videos get theirs when scored or opened for labelling.

    .venv/Scripts/python.exe scripts/backfill_audio_facts.py            # dry run: counts only
    .venv/Scripts/python.exe scripts/backfill_audio_facts.py --apply    # write

Commits per video (CLAUDE.md invariant 5), so it can run beside the app.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db.models import AudioFacts, Link  # noqa: E402
from app.db.session import get_session, init_db  # noqa: E402
from app.multisong.detector import service  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--redo", action="store_true", help="recompute videos that already have facts")
    args = ap.parse_args()
    init_db()
    files = {int(p.stem): p for p in service.FEATURE_DIR.glob("*.npy") if p.stem.isdigit()}
    with get_session() as s:
        have = set(s.scalars(select(AudioFacts.link_id)).all())
        links = set(s.scalars(select(Link.id)).all())
    todo = sorted(i for i in files if i in links and (args.redo or i not in have))
    print(f"{len(files)} spectrograms on disk, {len(have)} videos already have facts, "
          f"{sum(1 for i in files if i not in links)} files without a link (skipped); to do: {len(todo)}", flush=True)
    if not args.apply:
        print("dry run: nothing written (add --apply)")
        return
    t0 = time.time()
    for k, i in enumerate(todo, 1):
        mel = np.load(files[i]).astype(np.float32)
        with get_session() as s:
            service.record_audio_facts(s, i, mel)
        if k % 200 == 0:
            print(f"  {k}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)
    with get_session() as s:
        rows = s.scalars(select(AudioFacts)).all()
        d = np.array([r.duration_s for r in rows])
        nm = np.array([r.nomusic_share for r in rows if r.nomusic_share is not None])
    print(f"done: {len(rows)} videos with facts ({time.time() - t0:.0f}s). Length: under 1 min {int((d < 60).sum())}, "
          f"1-2 min {int(((d >= 60) & (d < 120)).sum())}, 2-4 min {int(((d >= 120) & (d < 240)).sum())}, "
          f"4+ min {int((d >= 240).sum())}. No music >= 10%: {int((nm >= 0.1).sum())}, >= 30%: {int((nm >= 0.3).sum())}")


if __name__ == "__main__":
    main()
