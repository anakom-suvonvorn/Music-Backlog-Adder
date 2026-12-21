# Models that come with the app

These are used when you haven't trained your own (your own, in `data/detector/`, always wins). They were trained
on the project owner's videos (mostly Instagram reels and edits, some YouTube), so on very different videos they
may be less sharp; the app still sweeps the whole video when unsure, and labelling + retraining (Tools -> Train)
adapts them to yours. Only weights and thresholds are here, no per-video data.

| File | What | Version |
|---|---|---|
| `detector/detector.onnx` + `meta.json` | Song-change detector (where one song ends and the next starts), runs on the CPU | 20261204-0456, 525 labelled videos (130 with several songs) |
| `gap_model.json` | No-music detector (talking, silence between songs) | gaps-20261105-1753 |
| `caption_lr.json` | Caption model, trained part: "does this caption list several songs?" | caption-20261204-0447, 525 labelled + 2313 weakly labelled captions, cross-checked AP 0.686 |

The caption model also needs a text encoder: `intfloat/multilingual-e5-small` (MIT licence), exported to int8
ONNX (135 MB). It's too big for git, so Setup -> Multi-song finder downloads it from this project's GitHub release
`models-v1` (or run `.venv/Scripts/python.exe scripts/get_models.py`). Without it only the caption part is skipped.

Updated with `scripts/ship_models.py`.
