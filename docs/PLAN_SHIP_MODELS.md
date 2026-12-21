# Plan: ship the trained models with the app

_Written 2026-12-21 (owner: "shouldn't we ship the model? not everybody has the hardware or wants to label").
Built 2026-12-21 as D54 (owner chose: ship the three small models, a GitHub release for the encoder, the live version)._

## 1. Why ship them
- **Most people can't train.** Training needs an NVIDIA GPU (`requirements-train.txt`, D-entries on training);
  using a trained model doesn't: the models run on the CPU through onnxruntime (checked on this weak borrowed laptop,
  no GPU: labelling page and multi-song runs work).
- **Nobody should have to label ~240 videos first.** Labelling is a bonus that improves the model for your own kind
  of videos, not a price of entry.
- Without a model the app still works (full Shazam sweep), but slower and with more mixed-up clips (clip test,
  D49: 63% vs 68–82% of songs named).

## 2. What exists (checked 2026-12-21, all in `data/detector/`, which git ignores)
| Model | Files | Size | Ship? |
|---|---|---|---|
| Change detector | `model/detector.onnx` + `model/meta.json` (thresholds; no item ids) | 1.8 MB | **yes, in git** |
| Gap (no-music) model | `gap_model/gap_model.json` | 1 KB | **yes, in git** |
| Caption model, trained part | `caption/caption_lr.json` | 9 KB | **yes, in git** |
| Caption model, text encoder | `caption/encoder.onnx` (int8 export of the public `intfloat/multilingual-e5-small`) + `tokenizer.json` | 118 MB + 17 MB | **no, too big for git**: download it on first use (below) |
| Per-video results | `model/metrics.json`, `model/oof_scores.json`, `caption/oof.json`, `caption/emb_cache.npz` | small–5 MB | **never**: they hold scores/embeddings of the owner's own videos and captions (repos-could-go-public rule) |

## 3. How it would work
1. **A `models/` folder in the repo** holds the shipped versions: `models/detector/{detector.onnx, meta.json}`,
   `models/gap_model.json`, `models/caption_lr.json`, plus `models/MODELS.md` (what each is, when and on how many
   labelled videos it was trained, its measured accuracy, licence of the base encoder).
2. **Lookup order:** your own trained model in `data/detector/…` if it exists, else the shipped one in `models/`.
   Retraining writes to `data/` as today, so your model always wins and the shipped one is never overwritten.
   Setup / Train show which one is in use ("Shipped model, trained 2026-12-04 on 241 videos" / "Your model").
3. **The caption encoder** (public model, MIT licence): `scripts/get_models.py` downloads the exported int8 ONNX +
   tokenizer once into `data/detector/caption/`. Where from: (a) a GitHub Release asset of this repo (the owner
   uploads the two files once; simplest for users, exactly the file we tested), or (b) Hugging Face's original
   model + an export step on the user's machine (needs extra libraries; slower; no upload needed). Suggested: (a).
   The app offers the download in Setup → Multi-song finder ("Download the caption model, 135 MB"), and works
   without it (the caption part is then skipped, as now when it's missing).
4. **Updating the shipped models:** a script `scripts/ship_models.py` copies the current trained model from
   `data/` into `models/` (only the files marked "yes" above), writes `MODELS.md`, and refuses if a per-video
   file would be included. The owner runs it when a retrain is clearly better; it's a normal commit.

## 4. Things to be honest about (go in MODELS.md and the README)
- **Trained on the owner's videos** (mostly Instagram reels and edits, some YouTube). Other people's videos may
  differ; it should still beat no model, and the full-sweep safety net stays. Labelling + retraining adapts it.
- **Thresholds** live in `meta.json` with the model, tuned on the same videos.
- Licence: the detector and gap model are this project's own; the encoder is `multilingual-e5-small` (MIT).

## 5. Order of work
`ship_models.py` + `models/` + lookup order (with a check that your own model still wins) → Setup/Train show which
model is in use → `get_models.py` + the Setup download button (after the owner chooses 3a or 3b, and uploads the
release asset if 3a) → fresh-install check (`scripts/run_fresh.py`: a new install uses the shipped model) →
README / guide / D# entry.

## 6. Owner's choices
1. Ship the detector, gap model and caption head in git (suggested: yes; 1.8 MB).
2. Caption encoder: GitHub Release download (suggested) or export from Hugging Face on the user's machine?
3. Which trained version to ship: the live one (`20261204-0456`) (suggested), or retrain first when the real
   laptop is back?
