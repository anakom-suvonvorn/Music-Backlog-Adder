# DETECTOR_EXPLAINED

_A from-scratch guide to the multi-song detector: what it is, how it's built, how it learns, and where to change things._
_Last updated: 2026-12-13. Numbers are from the live model `20261204-0456` (caption model `caption-20261204-0447`, live since 2026-12-04, D40) and gap model `gaps-20261105-1753`._

`docs/MULTISONG_DETECTOR.md` holds the November design history and results; `docs/DETECTOR_WORK_EXPLAINED.md` and `docs/DETECTOR_ROADMAP.md` the December work. This file explains how the detector works.

**Changed since this guide was first written (Nov 2026), in short:**
- **The verdict (section 5)** is no longer a weighted sum: it's a small neural net (one layer of 16) that also gets a **caption sentence model**'s opinion and four **length** numbers (D38).
- **The network (section 4)** has a sixth time layer, so each moment sees about ±32 s instead of ±16 s, and it was trained on cleaner song pieces, real talk/silence stretches and the sections you marked on the labelling page (D40).
- **More labels:** 525 labelled videos (130 multi-song), up from 344. Numbers in 6.6 and 6.8 are the live model's.

---

## 0. The one-paragraph version

The detector listens to a video's audio and answers two questions: **"is this more than one song?"** and **"where do the songs change?"** It doesn't know *which* songs they are; that's still Shazam's job. It turns the audio into a picture of sound over time (a spectrogram). A small neural network scans that picture for moments where the music changes into different music. Its opinion is then combined with a few simple hand-made clues (how much the sound changes overall, and whether the caption looks like a list of songs) by a tiny final formula, which gives one number: the chance the video is multi-song. A second, much simpler model finds parts with **no music** (talking, silence) so Shazam doesn't waste time on them.

---

## 1. What it's used for (and what it isn't)

| Output | Used for | Where |
|---|---|---|
| `p_multi` (0–1): chance the video holds 2+ songs | The **screener** scores undecided videos in the background. Above the threshold (0.672) a video is flagged, and the multi-song pipeline may **auto-run** on it (max 10 a day). | `screener.py`, the hint in Review |
| `cuts`: times a song probably changes | The orange lines on the labelling page and debug screen | `model.predict_mel` |
| `probe_cuts`: a more eager set of cut times | **Smart Shazam**: instead of Shazam-ing every 10 s window, probe once per stretch between predicted cuts | `pipeline._smart_shazam` |
| No-music ranges (gap model) | Smart Shazam skips them | `gaps.find_gaps` |

What it does **not** do: name songs, or decide which songs get added. A wrong cut costs one extra Shazam call. A wrong "multi" verdict costs one wasted pipeline run, and the guard (hit rate ≥ 10% and 2+ different songs heard) stops that run from changing anything. The songs themselves always come from Shazam, comments, OCR or the LLM, never from this model.

---

## 2. The journey of one video

```
 video file
    │  ffmpeg: mono, 16,000 samples/s, first 10 minutes max
    ▼
 waveform  ──►  log-mel spectrogram  [frames × 64]   (features.py)
                    │
     ┌──────────────┼───────────────────────────┬──────────────────────┐
     ▼              ▼                           ▼                      ▼
 NEURAL NETWORK   NOVELTY CURVE            CAPTION CLUES          GAP MODEL
 (detector.onnx)  (no learning)            (no learning)          (gaps.py)
  │        │        5 numbers               8 numbers              "no music here"
  │        │                                                         ranges
  │   boundary head: cut chance every 0.256 s ──► peaks = cuts, probe_cuts
  │        │
  │   noisy-OR of peaks = p_boundary, number of peaks
  ▼
 clip head: p_clip
     │
     └──► STACK (logistic regression over 16 numbers) ──► p_multi ──► flag if ≥ 0.672
```

Each box is explained below, in that order.

---

## 3. Step 1: turning sound into a picture (`app/multisong/detector/features.py`)

A neural network can't use a raw waveform well at this size, so the audio becomes a **log-mel spectrogram**: a grid where each column is a moment in time and each row is a pitch band, and the value is how loud that band is at that moment.

- **Decode:** ffmpeg converts anything to mono at 16 kHz. The rate is forced explicitly, since a clip silently arriving at another rate would look stretched. Only the first 10 minutes are used.
- **Frames:** a 1024-sample window (64 ms) slides along in steps of 512 samples, so **one column every 32 ms**. That's about 31 columns per second.
- **FFT:** each window is split into its frequencies.
- **Mel bands:** the frequencies are grouped into **64 bands** between 30 Hz and 8 kHz, spaced the way human hearing is (finer at low pitches).
- **dB:** values are converted to decibels (log scale), because loudness is perceived logarithmically.
- **Normalize:** at model input, each clip is shifted and scaled to mean 0, spread 1, so a quiet video and a loud one look alike. This happens *after* splicing in training (section 6), on purpose.

So a 60 s clip becomes a 1875 × 64 grid. The same function feeds both training and the app, so they can't drift apart.

---

## 4. Step 2: the neural network (`DetectorNet` in `scripts/detector_train.py`)

About **403,000 learned numbers (parameters)**, which is small: it trains in about an hour on the RTX 3050 and runs on CPU in the app via ONNX. There are three parts.

### 4a. The encoder: a CNN that reads the picture (146k parameters)

A **convolution** is a small learned stencil (3×3 here) slid across the picture, lighting up wherever its pattern appears: a drum hit, a held note, a vocal. Stacking them lets later layers combine simple patterns into complex ones.

Four blocks, each **conv 3×3 → batch-norm → ReLU, twice, then max-pool**:

| Block | Channels (patterns tracked) | Pool | Pitch bands left | Time resolution |
|---|---|---|---|---|
| input | 1 | – | 64 | 32 ms |
| 1 | 16 | 2×2 | 32 | 64 ms |
| 2 | 32 | 2×2 | 16 | 128 ms |
| 3 | 64 | 2×2 | 8 | 256 ms |
| 4 | 64 | 2×1 (pitch only) | 4 | **256 ms** |

- **Batch-norm** keeps the numbers in a sensible range, which makes training stable.
- **ReLU** throws away negatives, which lets the network learn non-linear things.
- **Max-pool** keeps the strongest response in each 2×2 patch, shrinking the grid.

Pitch is squeezed from 64 to 4 bands, but **time is never squeezed below one step per 0.256 s**. That's deliberate: the whole question is *when* something changes, so averaging over time (what most audio classifiers do) would destroy the answer. After block 4, each 0.256 s step is described by 64 × 4 = 256 numbers. A 1×1 conv (`proj`) mixes them down to **96 numbers per step**.

### 4b. The TCN: comparing "before" with "after" (232k parameters)

A song change only makes sense in context: the music before has to differ from the music after. The **temporal convolutional network** is six 1-D convolutions along time (kernel 5) with **dilations 1, 2, 4, 8, 16, 32** (five until D40). Dilation means the stencil skips steps: with dilation 16 it looks at steps −32, −16, 0, +16, +32. Stacking the six lets each step see about **±32 seconds** around itself, while staying cheap. (Parameter counts in this section are from the five-layer network; the sixth layer adds one more block of the same size.)

Each block is *residual* (`x + f(x)`): it adds a correction to its input instead of replacing it, which makes deep stacks train reliably. Dropout (15%) randomly blanks parts during training so it can't memorize.

### 4c. Two heads (291 parameters)

- **Boundary head:** a 1×1 conv turning each step's 96 numbers into one score. After a sigmoid this becomes the **chance a song changes at this 0.256 s step**. This is the probability curve behind the orange lines.
- **Clip head:** "is this whole clip multi-song?". An *attention* layer gives each step a weight (softmax, so the weights sum to 1). The 96-number descriptions are averaged with those weights, so the network decides which moments matter. Then one linear layer gives a single score.

Both heads share the encoder and TCN, because they need the same knowledge: what a song change sounds like.

### 4d. Long videos

The network works on **60 s chunks** that overlap by 15 s (start every 45 s). The overlapping probabilities are averaged. The clip score is the *highest* chunk's, since one multi-song chunk makes the video multi-song.

---

## 5. Step 3: turning curves into a verdict (`signals.py`, `model.py`)

**Peaks.** Cut times are local maxima of the boundary curve above a threshold. If two are closer than 3 s, only the stronger is kept.
- `peak_threshold` 0.5 → `cuts` (orange lines).
- `probe_threshold` 0.5 → `probe_cuts` (smart Shazam). This is chosen separately in training (section 6.6).

**p_boundary (noisy-OR).** "Chance that at least one peak is a real cut" = 1 − Π(1 − peak value). Two peaks of 0.5 give 0.75.

**Novelty curve (no learning).** The classic Foote method:
1. Average the spectrogram into 1 s steps.
2. For each second, compare the 3 s before with the 3 s after. If "before" resembles itself and "after" resembles itself, but they don't resemble each other, novelty is high.

This gives 5 numbers: max, 95th percentile, number of strong peaks, peaks per 30 s, and log duration. It was built as the baseline the network had to beat.

**Caption clues (no learning).** 8 numbers from the title + caption:
- numbered list lines, timestamps like `1:23`
- "top 10" / "5 songs" wording
- words like *playlist, medley, compilation, ranking, เพลง, 曲*
- line count, length, lines with dashes, @handles

They're there because audio can't see a "grid" video (one track playing, many songs shown on screen), but its caption often lists them.

**Length numbers (D38).** The clip head and the noisy-OR fill up on long videos just because there's more of them, so the verdict also gets 4 numbers: the video's length (log), how strong the 2nd and 3rd strongest peaks are (one strong peak is often just a single song's drop), and strong peaks per minute (`signals.length_features`).

**Caption model (D38).** A small sentence model (e5-small, int8 ONNX, `detector/caption.py`) reads the title + caption and, with the 8 rules, gives one score for "this text lists several songs". It reads captions much better than the rules alone.

**The verdict.** A small neural net (**MLP**: one hidden layer of 16) over 21 numbers:

```
[logit(p_clip), logit(p_boundary), peaks/12]  +  5 novelty  +  8 caption rules  +  caption model  +  4 length   →   p_multi
```

It learns how much to trust each clue, and (unlike the weighted sum it replaced) how clues combine: neither the caption model nor the length numbers helped alone, together they did. **Flagged if p_multi ≥ 0.326.** (Until 2026-12-02 this was a logistic regression over the first 16 numbers, flagged at 0.672.)

---

## 6. Training (`scripts/detector_train.py`, runs in `.venv-train` as a subprocess)

### 6.1 The data and where its labels come from

The harvest (`scripts/detector_harvest.py audio` then `fingerprint`) downloads audio and stores spectrograms under `data/detector/features/` (gitignored). Labels:

| Kind | Source | How sure |
|---|---|---|
| **Positives** (multi) | Your "multiple not just one" tag, or a pipeline run that found 2+ songs | Good |
| **Negatives** (single) | One detection that you really added/confirmed | Noisy: you may have kept one song out of several |
| **Fingerprint-relabelled** | A "negative" where Shazam windows found 2+ songs is moved to positives | Automatic clean-up |
| **Your labelling page** | Multi / single / song sections | Best; overrides all the above |
| **Pool** | Negatives + unlabelled single-detection reels | Raw material for splicing |

Shazam's windows also give **weak timing**: if song A's last window is at 40 s and song B's first window ends at 60 s, there's a cut somewhere in 40–60 s, exact position unknown.

Current counts: 87 positives (75 tagged), 336 negatives, 707 videos in the splicing pool.

### 6.2 The big trick: synthetic splicing

87 real multi-song videos is far too few to train a network. But there are hundreds of single-song clips, and cutting pieces of **different** songs together gives a multi-song clip where every cut is known to the exact frame. That gives unlimited perfectly-labelled examples. In `splice()`:

- **Multi:** 2–7 pieces from different songs (no shared Shazam keys), each 4–30 s. 30% of joins get a 0.2–2 s crossfade; the rest are hard cuts.
- **Single:** one piece of 10–60 s. Or, 30% of the time, a **jump-cut inside one song**: 2–4 pieces of the same song in random order. This is the important hard case: a sudden jump within a song must *not* count as a song change.
- **Levels are equalized** (each piece is set to the same loudness ± 3 dB) so the network can't cheat by learning "volume changed = new song".

### 6.3 One training batch = 12 clips

| Share | What | What it's told |
|---|---|---|
| 15% | A 60 s crop of a **real positive** | If you marked the songs: exact cuts, every step graded. Otherwise the Shazam intervals, "at least one cut somewhere in here". |
| 15% | A 60 s crop of a **real negative** | No cuts anywhere, every step graded |
| 70% | A **synthetic** clip (half multi, half single) | Exact cuts, every step graded |

**Augmentation** (random changes so it can't memorize):
- Blank 0–2 random pitch stripes.
- Add mild noise.
- *Time* masking is **banned**: a blanked stretch of time looks just like a cut, so it would teach the wrong answer.

### 6.4 What "correct" looks like, and the loss

- **Boundary target:** a small bump around each cut, 1.0 at the cut fading to ~0 over ±4 steps (±1 s). Being 0.25 s off is nearly right, not totally wrong.
- **Boundary loss:** binary cross-entropy per step. A missed cut costs **3×** a false one (`POS_WEIGHT`, cross-validated).
- **Weak-region loss (MIL):** for a Shazam interval, the chance of at least one cut inside it should be high. It doesn't care *where*.
- **Clip loss:** binary cross-entropy on the clip head (multi or not).
- **Total** = boundary + 0.5 × region + 0.5 × clip.

**Optimizer:** AdamW, learning rate up to 0.001 with a one-cycle schedule (warm up, then decay), mixed precision on the GPU. 3,000 batches per fold, 4,000 for the final model.

### 6.5 Honest scoring: 5-fold cross-validation

The real videos are split into 5 groups. Five networks are trained, each never seeing one group, and each scores the group it didn't see. So every real video gets an **out-of-fold** prediction from a model that never trained on it. All metrics come from these, never from synthetic clips.

The stack (logistic regression) is also trained on out-of-fold predictions only. Otherwise it would learn to trust the network's over-confident scores on videos the network had memorized (**leakage**).

### 6.6 Choosing thresholds

- **p_multi threshold:** the lowest value that keeps **≥ 70% of flagged videos really multi-song**, which catches as many as possible. Now 0.326: precision .70, recall .73, flags 10.1% of singles.
- **Smart Shazam:** replays the real recorded Shazam windows of held-out positives and tries probe thresholds × max gaps. It picks the **cheapest that still finds ≥ 90% of the songs** a full sweep finds. Now threshold 0.5, gap 15 s: 90% of songs using 63% of the windows.

### 6.7 Export

A final model is trained on everything and exported to **ONNX**, a portable format the app runs with `onnxruntime` (no torch in the app). The export is checked against the trained model (max difference < 0.001) or it won't deploy. `meta.json` holds the thresholds and the stack's weights.

### 6.8 Current numbers (real held-out videos; live model `20261204-0456`)

| | AUC | AP | Recall at 80% precision |
|---|---|---|---|
| Novelty only | .745 | .471 | 0% |
| Caption rules only | .689 | .564 | 25% |
| Novelty + caption rules | .815 | .673 | 31% |
| Neural (both heads) | .830 | .646 | 43% |
| Stack (network + novelty + caption rules) | .865 | .784 | 62% |
| **Live verdict (MLP + caption model + length)** | **.872** | **.774** | **62%** |

- **AUC** is the chance a random multi video scores above a random single (0.5 = coin flip, 1 = perfect).
- **AP** is precision averaged over all thresholds.
- On its own, the network is about as good as the simple clues together. It earns its place by adding to them in the verdict, and by giving cut **times**. The live verdict was chosen over the plain stack because it ranks the top of the list better on the app's real scoring path (automatic runs take the highest scores first, D40), even though its held-out AP here is about the same.

Cut timing on real videos (November model): 56% of Shazam cut intervals contain a predicted peak, and 39% of peaks fall outside any interval. The live model's own report (`metrics.json` `boundary_report_1s`, 162 labelled videos, matching within 1 s): 354 of 751 marked song changes have a peak, and 57% of peaks are at a marked change. On synthetic held-out clips at ±1.5 s: precision .68, recall .71.

---

## 7. The gap model (`gaps.py`, `scripts/gap_train.py`)

This is a separate and much simpler model. **10 hand-made numbers per second**, each reading ~3 s around it:
- loudness, loudness vs the video's median, loudness wobble
- share of quiet moments
- **4 Hz modulation** (syllable rate, the classic speech giveaway)
- spectral change (flux), bass share, treble share
- flatness (noise-like vs tonal)
- persistence (held notes, which music has and speech doesn't)

A logistic regression turns these into "chance this second has no music", smoothed over 5 s. A stretch is a gap when it's **≥ 5 s** above the threshold (0.95), or genuinely silent (< −50 dB).

- **Labels:** whatever your marked songs don't cover.
- **Strictness:** the threshold is chosen strictly, because skipping music would lose songs. Limits: ≤ 2% of music flagged, ≤ 1% of hit windows skipped, ≤ 1% of songs lost.
- **Now:** 53 marked videos, 26 with gaps, 485 s of no-music. Catches 32% of no-music seconds, flags 1.4% of music, would have lost 5 of 581 songs.

---

## 8. The music ↔ silence problem (checked 2026-11-16)

### What was measured

The live model was run on your 54 hand-marked videos. It scores each moment 0–1 for "song changes here"; the table shows the highest score within ±2 s of each kind of spot:

| Spot | Average | Above 0.5 |
|---|---|---|
| Middle of a song (±1 s) | 0.16 | 28 of 325 |
| Edge of a no-music part, **not** a song change | **0.44** | **13 of 35** |
| Real song change | 0.61 | 202 of 286 |

Of the 72 predicted cuts that aren't real changes, 13 sit on gap edges. The model trained on most of these videos, so on new videos it's likely worse.

### Why

1. **Synthetic clips never contain silence or talk.** Every made-up example goes music→music. The model has never been shown "music → nothing → same music, no change".
2. **Your marks say gap edges *are* cuts when the songs differ.** For "song A, talk, song B", `sections_to_labels` puts one cut at each edge of the talk. So the model is taught that "music stops" and "music starts" are change points.
3. Only your single-song videos with gaps (11 of them) teach the opposite, and that's a handful of clips against thousands of synthetic ones.

### What it costs

- **False flags.** Extra peaks raise `p_boundary` and the peak count, which push `p_multi` up. A talk-heavy single-song video is more likely to be flagged and auto-run.
- **A few extra Shazam probes**, which is harmless.
- **No bad data.** The guard and Shazam still decide the songs.

### Ways to fix it

**Option A: splice no-music into the synthetic clips (training data).** In `splice()`, sometimes insert a no-music stretch:
- *Single:* song A → 3–15 s no-music → song A again (or start/end with talk). Target: **no cut**.
- *Multi:* song A → no-music → song B. Target: per Option B.

Where the no-music audio comes from, best first:
1. **Your marked gaps.** Real talk, crowd noise and sound effects, cut from the stored spectrograms. 485 s now, and it grows as you label.
2. **The gap model's confident gaps** on unlabelled videos. Much more of it, but some will really be music.
3. **Made-up silence or noise.** Easy, but real gaps are mostly talk, so this teaches the wrong lesson.

- **Pros:** fixes the root cause; thousands of examples per training run.
- **Cons:** the levels need care. Talk shouldn't be equalized to music loudness, or the "it got quieter" cue is lost, which is a legitimate cue for a gap and not a cut.

**Option B: change how "A, gap, B" is graded (labels).**
1. *Keep the two edge cuts* (now). Simple, but it teaches "edge = cut".
2. *One cut in the middle of the gap.* Honest about one change, but arbitrary: the model has to point at the middle of a talk segment, where nothing audible happens.
3. *Don't grade the gap at all, but require "at least one cut somewhere in it".* This reuses the region loss already used for Shazam intervals. The model is no longer punished or rewarded for where in the gap it fires. The song count still comes out right, and smart Shazam doesn't care, since it already probes either side of a gap separately.
   - This needs the trainer to read your marked *sections* (already stored) instead of the stored cut list. That's a training-script change only; nothing you labelled is lost or redone.

**Option C: correct it after the fact (no retraining).** Drop predicted cuts within ~2 s of a detected gap edge.
- **Pros:** cheap, instant.
- **Cons:**
  - The gap model only catches 32% of gaps, so most edges would be missed.
  - It would also drop real A→gap→B changes.
  - The stack was trained on the *uncorrected* peak count, so changing the peaks changes what its input means (the same trap as B27) unless the stack is retrained too.

  Worth it only as a stopgap.

**Option D: give the network a "no music" input.** Feed the gap model's per-second probability in as an extra input row.
- **Pros:** in principle the network could learn "edge of a gap ≠ cut".
- **Cons:** it ties the two models together (a gap-model change would mean retraining the detector), and it only helps where the gap model notices the gap.

  Not worth it now.

**Option E: just label more.** Every single-song video with talk you mark adds real "edge ≠ cut" examples. It helps, but slowly, and it's swamped by synthetic clips unless A is done too.

**Also worth adding either way:** a **gap-edge false-alarm metric** in the training report (section 8's measurement, done out-of-fold), so a retrain shows whether the fix worked rather than us assuming it.

**Recommendation: A (with your marked gaps as the source) + B3 + the new metric, then one retrain.**
- **Code:** `splice()` and `make_batch()`, plus `load_clips` reading sections.
- **Time:** about an hour of training.
- **How to judge it:**
  - Gap-edge false-alarm rate down.
  - Real-cut recall and the stack's AP not worse.
  - Singles-with-talk flagged less.

The new model would first be trained into a separate folder (`--out`) and only swapped in if the real-video numbers hold up; otherwise the current one stays live.

### Tried 2026-11-20: telling the verdict about the gaps (no retrain). Didn't help.

The verdict was given what the labelling page shows: song changes sorted into inside-music / music-starts / music-stops (count and strength each), gaps with music on both sides, how different the music sounds across each gap, and the no-music share. The gap scores it learned from were held out, as they would be on a new video. Full write-up in D31.

| Verdict (same held-out network outputs, 5 splits averaged) | AUC | AP |
|---|---|---|
| Current (plain) | **0.845** | **0.733** |
| + the 9 no-music features | 0.835 | 0.713 |
| best of 6 other variants (fewer features, regularised, interactions, small trees) | 0.841 | 0.718 |

Singles with no-music parts were flagged 14% of the time either way (vs 4–5% for singles without).

What it showed:
- **Peaks only at gap edges isn't a single-song sign.** 4% of singles have that, and 7% of multis (song A, talk, song B looks the same).
- **The worst singles are mostly talk** (69–81% no-music). There, the network's whole-clip head and its peaks both go near 1. The network is misfiring on talk, and no reading of its output fixes that.

So the fix has to go into the network's training (Option A, + B3), which this result supports more strongly than before. Both verdicts are still scored on every training run, so more labels can change the answer.

---

## 9. Where to change things

| To change… | Edit | Then |
|---|---|---|
| What the audio looks like (rate, bands, frame size) | `features.py` | Re-extract **all** features + retrain (both sides share it) |
| Network shape (layers, channels, context) | `DetectorNet` in `detector_train.py` | Retrain; `model.py` reads ONNX and doesn't care about the inside |
| What training clips look like | `splice()`, `make_batch()`, `augment()` | Retrain |
| How wrong answers are punished | `loss_fn`, `POS_WEIGHT` | Retrain |
| Hand-made clues | `signals.novelty_features` / `caption_features` | Retrain (the stack's inputs change) |
| How thresholds are chosen | end of `main()` in `detector_train.py` | Retrain (or recompute from metrics) |
| How labels from the page become training targets | `signals.sections_to_labels`, `detector_train.load_clips` | Retrain |
| How predictions are used | `model.predict_mel`, `signals.plan_segments`, `pipeline._smart_shazam` | Restart the server |
| Gap features / strictness | `gaps.second_features`, `gap_train.py` | Retrain gaps (`/train`) |
| Flag threshold by hand | `data/detector/model/meta.json` → `threshold` | Takes effect on next load |
| The verdict only (its inputs or model) | `signals.stack_features`, `gap_features`, the stack part of `main()` | `detector_train.py --from-oof <earlier --out dir> --no-final` (minutes, no network training); `--reuse-net` to make it live |

**Retrain:** `/train` → Retrain (the live model is only replaced if the export check passes). To try something without touching the live model: `.venv-train/Scripts/python.exe scripts/detector_train.py --out data/detector/model_try`, then compare its `metrics.json` with the live one.

**Rule of thumb:** judge every change by the out-of-fold numbers on real videos (section 6.8), never by how good the synthetic numbers look.
