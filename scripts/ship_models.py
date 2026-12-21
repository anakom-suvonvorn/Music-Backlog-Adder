"""Copy your current trained models into models/ so they come with the app (D54).

Copies ONLY weights and thresholds: the detector (detector.onnx + meta.json), the gap model and the
caption model's trained part. Never the per-video results next to them (metrics, out-of-fold scores,
embedding caches), which hold scores of your own videos. Writes models/MODELS.md describing them.
Then commit models/ (the 135 MB caption encoder is not copied: it's a release download,
docs/HOW_TO_RELEASE_MODELS.md).

    .venv/Scripts/python.exe scripts/ship_models.py          # show what would be copied
    .venv/Scripts/python.exe scripts/ship_models.py --write
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import config  # noqa: E402

SRC = config.DATA_DIR / "detector"
OUT = config.SHIPPED_MODELS_DIR
COPIES = [  # (from, to): the full list of what may leave data/
    (SRC / "model" / "detector.onnx", OUT / "detector" / "detector.onnx"),
    (SRC / "model" / "meta.json", OUT / "detector" / "meta.json"),
    (SRC / "gap_model" / "gap_model.json", OUT / "gap_model.json"),
    (SRC / "caption" / "caption_lr.json", OUT / "caption_lr.json"),
]
# Keys each JSON may hold: a model file that grows anything else (e.g. per-video ids) is refused.
ALLOWED_KEYS = {
    "meta.json": {"version", "peak_threshold", "stack_peak_threshold", "probe_threshold", "probe_max_gap",
                  "threshold", "stack", "step_s", "step_frames", "chunk_frames", "chunk_hop"},
    "gap_model.json": {"mean", "scale", "coef", "intercept", "threshold", "version", "features"},
    "caption_lr.json": {"version", "trained_at", "encoder", "counts", "weak_weight", "C", "oof_ap", "oof_ap_sd",
                        "oof_auc", "rules_mean", "rules_scale", "coef", "intercept"},
}


def _check(src: Path) -> None:
    if src.suffix != ".json":
        return
    extra = set(json.loads(src.read_text(encoding="utf-8"))) - ALLOWED_KEYS[src.name]
    if extra:
        sys.exit(f"refused: {src} has keys not known to be safe to share: {sorted(extra)}")


def _models_md() -> str:
    meta = json.loads((SRC / "model" / "meta.json").read_text(encoding="utf-8"))
    gap = json.loads((SRC / "gap_model" / "gap_model.json").read_text(encoding="utf-8"))
    cap = json.loads((SRC / "caption" / "caption_lr.json").read_text(encoding="utf-8"))
    metrics_path = SRC / "model" / "metrics.json"
    m = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.exists() else {}
    mc = m.get("counts") or {}
    n_videos = (mc.get("positives") or 0) + (mc.get("negatives") or 0)
    c = cap.get("counts", {})
    return f"""# Models that come with the app

These are used when you haven't trained your own (your own, in `data/detector/`, always wins). They were trained
on the project owner's videos (mostly Instagram reels and edits, some YouTube), so on very different videos they
may be less sharp; the app still sweeps the whole video when unsure, and labelling + retraining (Tools -> Train)
adapts them to yours. Only weights and thresholds are here, no per-video data.

| File | What | Version |
|---|---|---|
| `detector/detector.onnx` + `meta.json` | Song-change detector (where one song ends and the next starts), runs on the CPU | {meta.get("version")}{f", {n_videos} labelled videos ({mc.get('positives')} with several songs)" if n_videos else ""} |
| `gap_model.json` | No-music detector (talking, silence between songs) | {gap.get("version")} |
| `caption_lr.json` | Caption model, trained part: "does this caption list several songs?" | {cap.get("version")}, {c.get("labelled")} labelled + {c.get("weak")} weakly labelled captions, cross-checked AP {cap.get("oof_ap")} |

The caption model also needs a text encoder: `intfloat/multilingual-e5-small` (MIT licence), exported to int8
ONNX (135 MB). It's too big for git, so Setup -> Multi-song finder downloads it from this project's GitHub release
`models-v1` (or run `.venv/Scripts/python.exe scripts/get_models.py`). Without it only the caption part is skipped.

Updated with `scripts/ship_models.py`.
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="copy (default: only show)")
    args = ap.parse_args()
    for src, dst in COPIES:
        if not src.exists():
            sys.exit(f"missing: {src} (train that model first)")
        _check(src)
        print(f"{'copy' if args.write else 'would copy'} {src.relative_to(ROOT)} -> {dst.relative_to(ROOT)} "
              f"({src.stat().st_size / 1e6:.2f} MB)")
    if not args.write:
        print("dry run: add --write to copy")
        return
    for src, dst in COPIES:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    (OUT / "MODELS.md").write_text(_models_md(), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}/MODELS.md. Now commit models/.")


if __name__ == "__main__":
    main()
