# MULTISONG_DETECTOR

_Design notes for auto-detecting multi-song videos and their transition points._
_**History (Nov 2026).** How the detector works today: `DETECTOR_EXPLAINED.md`; the December work and the live model: `DETECTOR_WORK_EXPLAINED.md`, `DETECTOR_ROADMAP.md`, DECISIONS D33–D40._
_Last updated: 2026-11-02._

---

## 1. Fresh-slate plan (written BEFORE looking at the camp notebooks, on purpose)

**Data reality:** 66 positives (`multiple not just one` tag), 278 implicit negatives (one detection, really
added/confirmed), 4 pipeline runs, 0 split-point labels. Too small to train a deep model from raw audio.

**Ideas, in order of expected value:**

1. **Synthetic splicing = unlimited perfectly-labelled data.** The backlog has thousands of single-song clips.
   Concatenate segments of DIFFERENT songs (hard cuts, short crossfades) and every boundary is known to the
   frame. Hard negatives come free: jump-cuts inside the SAME song must NOT count as a boundary. The 66+278 real
   items become the validation set rather than the training set.
2. **Shazam offsets as weak timing labels.** Shazam returns where in the track a clip matched. Exhaustive windows
   over a real video give segments: same track + continuous offset = same segment; a break = a real transition.
   That produces real split points without hand labelling.
3. **One head can do both jobs (multiple-instance learning).** Per-second boundary probability `p_t`, and clip
   score `P(multi) = 1 - prod(1 - p_t)`. This encodes "has split => multiple" and lets clip-only labels
   (the 66/278) train the frame head weakly. A separate clip head only earns its place if evaluation shows it does.
4. **Audio alone cannot see everything.** The "grid" case (one track playing, many songs shown on screen, benchmark
   `DSKkQ4-Acvm`) has no audio boundary. So the final score is late fusion: audio model + cheap non-audio signals
   (caption text like numbered lists/timestamps, duration, and OCR if already available).
5. **Baseline first.** A no-training novelty curve (self-similarity on log-mel/chroma) plus logistic regression
   on its statistics. A neural model only ships if it beats this on the real held-out set.
6. **Runtime stays light.** App inference via `onnxruntime` + numpy (already installed). Training lives in a
   separate venv with torch and runs as a subprocess, so an OOM/native crash cannot kill the server (B19).
   Feature code is shared by training and inference, so they cannot drift.

**Product integration:**

- **Screen → pipeline → revert:** score undecided videos; above threshold, queue the pipeline (one at a time);
  if it finds <=1 song, keep the original detection and drop the run's output.
- **Smart Shazam:** segments from predicted boundaries, one or two probes per segment instead of a sliding window.
  `ms_shazam_mode` = smart (default) | exhaustive, with automatic fallback to exhaustive if smart finds nothing.
- **Training page** (`/train`, built to hold other tasks later): model metrics, retrain button, a labelling queue
  ordered by uncertainty (active learning), and click-on-waveform split-point marking.

**Metric:** multi-song recall at a tolerable precision on real, group-split videos (a false positive costs one
extra pipeline run; a false negative costs a missed song). Boundary F1 within +/-1.5 s for split points.

**Risks:** implicit negatives are noisy (accepted one song even though more existed); downloading audio uses the
IG session, so it must be throttled and resumable; auto-running the pipeline has an LLM cost, so it needs a limit.

---

## 2. What the NextGen AI camp notebooks changed

Looked at `echovision_real_data.ipynb` and `echovision_architectures_gallery.ipynb` AFTER section 1 was written.

**Taken from the camp:**

- **Log-mel into a small CNN**, with a shared encoder and several heads (their multi-task design). This confirms the
  user's instinct that correlated tasks should share a backbone.
- **Set the sample rate explicitly.** Their "sampling-rate pitfall" is why `features.decode` forces 16 kHz in ffmpeg
  and doesn't trust a default.
- **"Never augment in a way that changes the label."** Their task-aware table decided the augmentation here: frequency
  masks and mild noise are in, but SpecAugment's *time* masks are out, because a blanked stretch of time looks exactly
  like a cut. Same reasoning they use to ban time-shift for echo timing.
- **Stacking with out-of-fold predictions.** Their leakage warning is why the meta-model only ever sees predictions for
  videos the base model didn't train on.
- **Quantitative split checks / numbers decide.** Everything is scored on real held-out videos, never synthetic ones.
- **Their GPU install note** (`uv pip install --index-url .../cu126 torch==2.13.0`), which fixed the CPU-only build uv
  picked by default.

**Deliberately different, because the task is different:**

| Camp (EchoVision) | Here | Why |
|---|---|---|
| Pad/truncate audio to a fixed length | Fully convolutional in time, overlapping 60 s chunks | The cut can be anywhere; a late transition must not be truncated away |
| `AdaptiveAvgPool2d` collapses time | Keeps time, per-0.256 s output | Averaging over time erases *when* something happened, which is the whole question |
| No pretrained weights, plenty of labels (6,000) | 66 tagged positives, so synthetic splicing supplies the training data | Their rule was a competition rule; our constraint is label scarcity |
| Time-mask augmentation recommended | Banned | Same principle as theirs, opposite conclusion for this label |

**Harvest lesson:** Shazam rate-limits by IP. About 100 requests in 8 minutes made it stop answering, and the library's
silent retries looked like a hang. Hence separate audio and fingerprint passes, and a timeout on every Shazam call
(`ig_fetch._SHAZAM_TIMEOUT_S`), which also protects the resolve worker from hanging while holding the pass lock.

---

## 3. Results (model `20261102-1205`)

**Data:** 721 usable videos: 65 positives (58 Instagram, 7 YouTube; includes those relabelled from fingerprints), 270 negatives (230 / 40), 386 unlabelled pool. 5-fold cross-validation on real videos with no leakage; the stack only sees out-of-fold predictions.

| On real held-out videos | AUC | AP | Recall at 80% precision |
|---|---|---|---|
| Novelty baseline (no neural) | .768 | .480 | 1% |
| Caption text only | .715 | .603 | 42% |
| Novelty + caption | .832 | .737 | 55% |
| Neural clip head | .816 | .610 | 21% |
| Neural boundary head | .817 | .542 | 1% |
| Neural both heads | .838 | .603 | 1% |
| **Stack: neural + novelty + caption** | **.867** | **.803** | **68%** |
| Stack, tagged positives only | .908 | .849 | 74% |

- **Operating point** (threshold .544): precision .71, recall .75, flags 9.3% of negatives.
- **Neural alone doesn't beat novelty + caption on AP.** Its value only shows inside the stack, and in cut timing, which novelty can't provide usefully. Say so rather than calling it a deep-learning win.
- **Cut timing is weak on real videos:** 53.5% of real cut intervals caught, 40% of peaks outside any interval. Those labels are themselves weak (Shazam offsets). On synthetic held-out songs, F1 is about .7 at ±1.5 s. The detector false-alarms on most negative clips, which only costs extra probes, since the stack decides multi-or-not.
- **Smart Shazam** (replay on 62 fingerprinted videos, probe threshold .3, max gap 15 s): **92.2% of the songs a 10/5 sweep finds, using 69.7% of its windows**, median per-video recall 1.0. It really does lose about 8% of songs compared with the sweep. The user's configured sweep is [[10,5],[5,2]], so the real saving is larger than this.

**What real runs showed, which none of the above could** (B24, B27): of the first 8 automatic runs, 2 were real compilations, 1 was a single song plus an on-screen album title, and 5 were single YouTube tracks.

- Fixed: a text mismatch between training and serving, and a guard on applying automatic results (below).
- **Not fixed: a length bias.** Flag rate on labelled singles climbs from 1.6% under 30 s to 15% at 1–2 min and 32% at 2–4 min, because long songs have more internal changes and the boundary head saturates. Single YouTube videos still flag 22.5% (training data, so optimistic) against 4.8% on Instagram; 36.4% of unlabelled YouTube videos flag. The model has seen only 47 YouTube examples. More long single-song examples, and labels on `/train/multisong`, are the obvious next step.

**The guard** decides whether an automatic run's result is applied: Shazam hit rate >= 10% and at least 2 different songs heard. Over all 12 real runs it holds the 6 non-compilations and applies the 6 real ones. That's a consistency check, since the floor was set after seeing them. The independent evidence: 0 of 47 real multi-song videos with >=2 songs fall below 30% in the fingerprint replay, and the lowest smart-mode real run was 22%. A false flag now costs one pipeline run (a download, up to about 100 Shazam calls, one LLM call), not bad data.

**No-music gaps** (D28): only 0.2% of seconds are silent (8 of 721 videos), and Shazam misses look the same as hits (best single-feature AUC about .59), so talk and sound effects can only be learned from hand marks. They come from the songs marked on `/train/multisong`: whatever no song covers is no music (D29). There are none yet, so **there's no real accuracy number**. Tested only with computer speech spliced into real music, which is much easier than real talking: 89–97% of the spliced speech caught on 4 unseen videos, nothing flagged in the same videos without it, and 15 Shazam calls down to 5 on one mix. Those numbers prove the plumbing, not the model. After labelling, read the numbers on `/train`.

**Retraining:** `/train` → Retrain, or `.venv-train/Scripts/python.exe scripts/detector_train.py --out <dir>` to stage it first (about 27 min on the RTX 3050). Fresh audio: `scripts/detector_harvest.py audio`, then `fingerprint --gap 4`, gently, because of the rate limit.
