# Detector roadmap: the owner's notes of 2026-12-01 and the plan from them

_Last updated: 2026-12-10._

The owner read the guide's model pages (`docs/guide/detector.html`, `training.html`) and sent notes, questions and three model ideas. This file holds the plan that came out of them, so it survives compaction. The answers to the questions themselves are in the chat of 2026-12-01; the facts found while answering are below.

---

## 1. Facts measured on 2026-12-01 (for the plan)

From the 55 videos with hand-marked song sections, and the held-out (out-of-fold) network scores in `data/detector/staging-d31/oof.npz`:

- **Fast song changes are common.** 43 of 255 gaps between consecutive changes are under 3 s, 124 under 6 s. Videos 580 (changes every ~1.1 s), 1179 (1–3 s), 2295, 825, 4550, 3618 are the fast ones.
- **The 3 s peak spacing is NOT what loses them.** Lowering it to 2 / 1.5 / 1 / 0.75 s finds the same 111 of 296 changes. The network simply doesn't fire there: the median boundary chance within 1 s of a change is 0.19 when the next change is under 3 s away, 0.35 for 3–6 s, 0.52 for 6 s or more (found: 15% / 35% / 51%). Why: synthetic pieces are 4–30 s long, so the network has never seen a song shorter than 4 s.
- **Long gaps between two different songs do happen.** 17 song-A-gap-song-B cases; 4 are longer than the TCN's ±15.9 s reach (16.4, 24.1, 31.4, 64.5 s). Of all 63 gaps, 8 are longer than 15.9 s.
- **Clip-label noise is small.** Only 4% of possible 60 s training crops of hand-marked multi videos hold no change yet are labelled multi (median video 40 s; 32% are over 60 s).
- **Files on disk:** per-run folders `data/multisong/<run>/` (video .mp4, OCR frames, Shazam windows, .mp3) are kept until the item is re-run: 149 runs, 2.1 GB (1.3 GB of it .mp4). `data/detector/audio/` 676 MB (labelling-page audio, kept), `data/detector/features/` 481 MB (spectrograms, kept), `data/cache/` 41 MB (stray temp downloads, some `.temp`/`.part` leftovers).
- **Text labels available:** 4,223 video links; 706 harvested clips carry a caption; 2,838 video links have songs (135 with 2+ songs, 2,703 with 1), a possible weak label source for a text model.
- **The splicing sources aren't clean music.** Of 656 single/unlabelled source clips, the live gap model (which misses about two-thirds of no-music, so this is a floor) finds 10%+ no music in 27% and 50%+ in 9%. A synthetic "song change" can land on a talk-to-music edge, which teaches exactly the gap-edge false alarm.
- **Fast changes: synthetic training never shows pieces under 4 s** (`splice`: log-uniform 4–30 s), nor jump-cuts under 4 s.
- **The A–gap–B label is impossible for long gaps.** `sections_to_labels` puts a cut at BOTH edges of a gap between different songs, so at song A's end the network is told "a change is here" while song B may be up to 64 s away, outside what it can see. It can only learn "music stopping = change": the gap-edge false alarms of thread 5.
- **The debug screen only needs a run's `frames/` and `windows/`.** `media.mp4` (1.3 GB over 149 runs) and `media.mp3` (172 MB) are unused once a run finishes.
- **A full training run took 62 min** for the live model (`metrics.json` seconds 3692); about 50 min without the final model (`--no-final`).
- **Libraries:** the app's `.venv` has numpy + onnxruntime only (no scikit-learn, no tokenizers). `.venv-train` has torch, scikit-learn, onnx, onnxruntime; no transformers/tokenizers.

---

## 2. Caption/text classifier: my plan from a clean slate (written BEFORE reading the owner's Scam_Detect project)

**Goal:** a probability "this text says the video holds several songs", fed to the verdict as one more input (not replacing the 8 hand-made caption rules at first; keep both and let held-out scores decide).

**Constraints that shape it:**
- Few labels: ~420 labelled videos (87 multi). Weak labels could add ~2,800 (links with 2+ songs vs 1), but those are biased (multi-song videos where the user kept one song look "single").
- Text is mixed Thai / Japanese / English / emoji, often short (a title plus hashtags).
- Must run in the app's `.venv` on CPU with numpy + onnxruntime, and training and serving must share the same text code (B26/B27).
- Feeding it to the verdict needs held-out scores, or the verdict over-trusts it (the D31 lesson).

**Options, cheapest first:**
1. **Character n-gram TF-IDF + logistic regression.** Character n-grams (2–5 chars) work for Thai and Japanese without a word splitter. Tiny, trains in seconds, can be exported as a vocabulary + weights JSON and run in numpy. Learns phrases like "top 10", "เพลง", "メドレー", numbered lines.
2. **Frozen multilingual sentence embedding + small classifier.** A small multilingual encoder (e.g. a MiniLM/E5-small class model, ~100–120 MB) turns text into a 384-number vector; a logistic regression or 1-hidden-layer MLP on top. Understands meaning, not just strings ("my favourite songs this year" without a keyword). Costs: a tokenizer at serve time (a new dependency in `.venv`, or a pure-numpy port), ~0.1 s per text, a model download.
3. **Fine-tuning the encoder.** Best in principle; with ~420 labels it would overfit. Revisit past ~1,500 labels.

**How it'd be judged:** 5-fold out-of-fold AUC/AP on the same real videos, alone and added to the verdict, against the current 8 rules (caption-only AUC 0.694, AP 0.541 today). Ship only if the verdict improves on held-out videos.

**Clean-slate recommendation:** try 1 first (a morning's work), then 2 frozen; use whichever wins held out; no fine-tuning yet. Add weak labels only as a separate experiment.

## 3. What the owner's Scam_Detect project adds (read 2026-12-01, read-only)

What it is: Thai call transcripts → a fully fine-tuned WangchanBERTa (CamemBERT architecture, 12 layers, 768 wide, ~110M weights, Thai-only vocabulary of 25k) → scam / normal. Trained with Hugging Face `Trainer`, lr 1e-5, up to 20 epochs, early stopping on F1, on roughly 1–3k rows. Long texts are cut into 800-character windows with 50% overlap; each window is scored; the windows' scores are sorted and combined with a **decay-weighted average** (weights 1, 0.6, 0.36, … so the riskiest window counts most but not alone). SHAP gives each word a "risk" contribution. Dataset versions named `no_data_leakage` / `no_file_overlap` show leakage between train and test was found and fixed by splitting per source file.

**Taken:**
- **The decay-weighted chunk score** is exactly the owner's "use all the chunks, not just the max" idea, already tried there. Planned as extra verdict inputs for the clip head (§5, 1e).
- **Per-word explanations.** With a character n-gram model they're exact (weight × count), no SHAP needed: show "these bits of the caption pushed toward multi-song" on the labelling/debug pages.
- **Split by group, not by row.** Here: by link (already), and also by near-identical caption (reposts share captions), so the text model can't score a caption it has effectively seen.
- **Text augmentation by removing spaces** in Thai (they drop spaces in half the rows); cheap robustness for caption text, worth trying.

**Not taken, and why:**
- **Fully fine-tuning a 110M-weight encoder:** ~420 labelled videos (87 multi) is a fraction of their data, so it would memorise. Also too heavy for the app's CPU-only `.venv`.
- **A Thai-only model:** captions here mix Thai, Japanese, English and emoji; a multilingual encoder or character n-grams fit better.
- **Choosing the best epoch on the test set** (their `eval_dataset` is the test set with `load_best_model_at_end`), which makes the reported score optimistic. Here selection stays inside the training folds and scores stay out-of-fold.

**Result of comparing:** the clean-slate plan stands (char n-grams first, then a frozen multilingual encoder, fine-tuning only past ~1,500 labels), plus the four things above.

---

## 4. The owner's three model ideas, judged

1. **A no-music head after the TCN, beside the boundary head.** Agree, as proposed: a 1×1 conv on the TCN output, one no-music chance per 0.256 s step. It needs the TCN's ±16 s context (the encoder alone sees only ~2 s). It shares what the network learns, so the boundary head can learn "talk edge ≠ song change", and it can replace the separate hand-feature gap model if it beats it held out.
2. **A small MLP instead of logistic regression for the verdict.** Worth testing, cheaply (minutes, `--from-oof`). Partly agree: an MLP can learn interactions ("peaks only matter when there's little talk") that LR can't. But D31's worst singles had the clip head and peaks near 1 on talk, so their inputs looked like real multis; no verdict can separate rows that look the same. Expect the MLP to pay off once the inputs are richer (§5 phase 2), not before. With 423 rows, judge it by repeated cross-validation: D31's 0.01 AUC differences are within noise.
3. **A caption text model feeding the verdict.** Agree, as an added input next to the 8 rules (§2, §3). Text needs no download, so it could also learn from ~2,800 weakly-labelled links.

**Added by Claude (from the "how does it know it's a different song after a gap?" question):** a **song-identity embedding head**: per step, a short vector that's the same for the same song and different for different songs, trained free from synthetic splices (pieces from one source clip = same, from different clips = different, jump-cuts = same). Averaging it over each music section and comparing sections answers "same song or new song?" across a gap of any length, counts distinct songs, and treats jump-cuts as one song.

---

## Owner's answers (2026-12-01, second message)

1. **Order: phase 0 first** (Claude's recommendation). Phase 0 needs no GPU: the verdict trains on 423 rows, the caption models on a few hundred texts; only training the audio network needs the GPU.
2. **Song-identity head + label policy at gaps: still under discussion.** The owner asked how the identity head works, and proposed an alternative label policy: **"section divider"**, where the boundary head fires at EVERY change, including music→no-music and no-music→music, and the no-music head then labels each section between dividers as music or not. Claude's view: both policies are consistent (the label never depends on something out of sight, which the current A–gap–B rule does), so both are learnable. Claude prefers "song changes inside music only, music edges get target 0" (each head owns one fact; peak count keeps meaning "song changes"), but both can run as phase 1 variants and be compared. Either way, "same song across a gap?" needs the identity head (or the D31 hand-made comparison).
   - **Decided (2026-12-01, third message): include the identity head, and run BOTH label policies as phase 1 variants** ("song changes inside music, edges target 0" vs the owner's "section divider"); pick by held-out results. Phase 0 started the same day.
   - Revised 1c: music edges get **target 0** on the boundary head (consistently "not a song change", whatever follows), rather than weight 0.
3. **Install `sentence-transformers` into `.venv-train`:** yes.
4. **Weak "2+ songs" text labels experiment:** yes.
5. **Disk cleanup:** left to Claude. Done 2026-12-01: run videos are deleted when a run ends (`pipeline._drop_run_video`; only OCR frame extraction read them, a re-run re-downloads anyway), and 156 old files were removed (139 run `media.mp4`, 2 `.part`, 15 interrupted-download leftovers in `data/cache/`), 1.37 GB. Kept: run mp3s, frames and clips; the spike scripts' test files in `data/cache/`.
6. **Labelling:** same page and same way as now (mark song sections); the ask is only which videos are worth the extra minute: fast changes and songs with talk/silence between them.

## 5. The plan (nothing started; the owner decides the order)

Every change is judged on real held-out videos with out-of-fold scores, never on videos a model saw. Live models change only when the owner says so.

### Phase 0: measure first, cheap (minutes to an hour, no GPU training, nothing live changes)
- **0a. Better report from `detector_train.py`:** change recall split by spacing to the next change (<3 s / 3–6 s / ≥6 s); false peaks at gap edges vs inside music; A–gap–B handled right; repeated CV (5×5) for verdict comparisons, so small differences aren't mistaken for real ones.
- **0b. Verdict: logistic regression vs small MLP** (one hidden layer, ~8–16 units, strong weight decay) on the existing out-of-fold inputs, plain and with D31's features. If the MLP wins beyond noise, it's exported as weights JSON and run in numpy (no new dependency).
- **0c. Caption text model:** char n-gram (2–5) TF-IDF + LR, out-of-fold over the same 423 videos, alone and added to the verdict. Then a frozen multilingual sentence encoder + LR for comparison (needs `sentence-transformers` in `.venv-train`; the app would need a tokenizer to serve it, so it must win clearly). Optional: weak labels from links with 2+ songs vs 1.

### Phase 1: retrain the network (GPU, ~50 min per variant; run as an ablation so each change's effect is visible)
Each item is a flag on `detector_train.py`, so variants run back to back in the background.
- **1a. Fast changes:** synthetic pieces log-uniform 1–30 s (from 4–30), plus ~15% "rapid-fire" clips of 6–20 pieces of 0.8–3 s, and short jump-cuts inside one song (so fast edits of ONE song still don't count). Then lower the peak spacing to ~1 s (useless before this, measured).
- **1b. Cleaner sources + real gaps (step 2's "A"):** skip source pieces that are mostly no music; splice real no-music stretches (from marked gaps, never from a held-out fold's videos) into synthetic clips: same song–gap–same song (no change), talk–song–talk (single), A–gap–B.
- **1c. Label policy at gaps (step 2's "B3", revised):** the boundary head means "the song changes inside continuous music" only. Changes across a gap longer than 3 s get no boundary target and zero weight ±2 s around each gap edge; the no-music head marks the edges, the embedding head decides same/different. This removes the impossible "fire at A's end without seeing B" target.
- **1d. No-music head** (owner's idea 1): targets from hand-marked sections and the gap task (reuse `gap_train.load_data`, so labels can't drift), plus the spliced real gaps; unknown steps get weight 0. Loss weight ~0.5. Compare with the gap model on its own held-out metric (catches 32% of no-music seconds at 1.4% of music flagged today).
- **1e. Song-identity embedding head** (Claude's addition): 1×1 conv to 32 numbers per step, unit length; supervised contrastive loss on steps sampled per clip (same source = pull together, different = push apart; steps within 1 s of a change left out). Real hand-marked sections supervise it too. Loss weight ~0.25–0.5.
- **1f. Clip head, all chunks** (owner's idea): keep every chunk's clip score, and give the verdict max, decay-weighted mean (0.6, as in Scam_Detect) and chunk count, instead of the max alone. Also label a hand-marked multi crop with no change in it as single (4% of crops; cheap).
- Optional: projection/TCN width 64 vs 96 vs 128, one variant each, to settle "why 96" with data.

### Phase 2: rebuild the verdict on the richer inputs
New inputs, all out-of-fold: chunk stats; noisy-OR; changes inside music (count, strength); no-music share; **estimated number of distinct songs** (embedding sections clustered); biggest different-song score across a gap; caption text probability; the 8 caption rules; novelty; length. LR vs small MLP, decided by repeated CV. Post-processing (sections, clustering) goes in `signals.py`, shared by training and the app (B26/B27). Then: replay on the real serving path, compare with the live model on real outcomes, write D#, update the guide (`detector.html`, `training.html` notebook "before/after"), and only then go live, on the owner's word.

### Later
- Fine-tune the text encoder once ~1,500 labelled videos exist.
- Use the embedding in smart Shazam: a section that matches an already-identified one needn't be probed (fewer calls, kinder to the rate limit).
- The owner's earlier "4-class softmax / fully learned verdict" when labels are several times more.

### Targets (held out)
Verdict AP up by more than the repeated-CV spread (honest baseline AUC 0.836 / AP 0.723, spread ~0.008); singles with talk flagged below 6.5% (the old 14% was half bug B29); change recall when the next change is < 3 s away ≥ 50% (15% now); gap-edge false peaks halved (13 of 72 now); no-music head at least as good as the gap model; A–gap–B same/different right on the 17 hand-marked cases.

### Risks
More heads means more loss weights to balance (start from the values above, adjust only on held-out results). Real test sets are small, so measurements are noisy. A new ONNX output changes `model.py`, `meta.json` and the guide. Training time goes up ~10–20%.

### Labelling that would help most
Mark song sections (not just multi/single) on more videos with fast changes and with long gaps between songs: sections feed all three heads.

### Not model work, noticed while answering
Delete a run's `media.mp4`/`media.mp3` once it finishes (1.5 GB now, unused by the debug screen) and clear `data/cache/` leftovers. Separate small task, owner's call.

---

## 6. Phase 0 results (2026-12-01)

Baseline: the live recipe's network re-scored on all 441 labelled videos (90 multi) with `detector_train.py --out data/detector/staging-p0 --no-final` (~25 min; folds ~4.5 min each); it also saves every chunk's clip score now. Every comparison: 5 repeats × 5-fold, compared with the live recipe on the same splits.

**0a. Boundary report** (`scripts/detector_report.py`, now printed and stored by every training run), 78 hand-marked videos, threshold 0.5:
- Changes found 171/396, peak precision 0.57. By time to the next change: < 3 s 23%, 3–6 s 41%, ≥ 6 s 51%. Spacing 1 s instead of 3 s: same.
- False peaks: 17 at music edges, 19 inside no music, **92 inside music** (the biggest group; worth a look in phase 1: jump-cuts, section changes inside a song, or unmarked changes).
- Curve at music edges: song differs across the gap, median 0.45 (43% over 0.5); talk or same song resumes, median 0.47 (50% over 0.5). The network can't tell them apart.

**0b. Verdict** (`scripts/verdict_lab.py`): AUC / AP / singles-with-talk flagged at the live operating rule.

| Inputs, model | AUC | AP | Talk singles |
|---|---|---|---|
| base, LR as live (honest baseline) | 0.836 | 0.723 | 6.5% |
| base, LR tuned | 0.837 | 0.720 | 6.5% |
| base, MLP | 0.830 | 0.710 | 6.5% |
| base, boosted trees | 0.806 | 0.665 | 7.5% |
| + chunks, LR | 0.832 | 0.718 | 5.6% |
| + D31 gap inputs, LR | 0.837 | 0.708 | 6.5% |
| + e5 caption score, LR | 0.840 | 0.730 | 6.5% |
| + e5 caption score, MLP | 0.847 | 0.731 | 6.5% |
| everything, best | 0.839 | 0.723 | 9.3% |

Spread between repeats ~0.005–0.010. Only the caption score moves AP up consistently (+0.007, 4/5 repeats).

**0c. Caption models alone** (`scripts/caption_lab.py`): rules 0.677 / 0.517; char n-grams 0.663 / 0.393; char + rules + weak 0.725 / 0.574; MiniLM 0.738 / 0.502; e5 0.752 / 0.550; e5 + rules 0.736 / 0.587; **e5 + rules + weak 0.755 / 0.625**. Weak labels (2,397 links, 121 with 2+ songs, weight 0.3) help every model. Thai no-space augmentation: no effect. In the verdict, char + rules + weak adds nothing (AP 0.722).

**B29 check:** putting the blank text back gives AP 0.750 and 13.1% of singles with talk flagged, vs 0.723 and 6.5% with real text. The blank caption was a fake clue ("labelled on the page" ≈ single).

**Decision (D33):** keep LR; no text model or chunk features in the app yet; all three re-tested in phase 2. Pending the owner: retrain the live verdict with real text (`--from-oof data/detector/staging-p0 --reuse-net`, minutes, verdict only).


---

## 7. Phase 1 results (2026-12-01 to 12-02)

Setup: labels frozen in `data/detector/phase1/labels.db` (441 videos, 90 multi, 78 hand-marked); every run 5 folds × 3000 steps, `--no-final`, same folds; compared by `scripts/phase1_compare.py` (live verdict recipe on each run's held-out scores, 5 × 5 splits, paired vs base). Baseline = `phase1/base`, which also became the live verdict (D34).

**Noise (same recipe, seeds +10) vs base**, i.e. what a retrain moves by chance: verdict AP 0.721 vs 0.723 (−0.002); false peaks inside music 79 vs 92; changes found 3–6 s 36% vs 41%, ≥ 6 s 56% vs 51%, < 3 s 23% both; singles with talk flagged 6.5% vs 7.5% (one video ≈ 1%). A variant has to beat differences of this size.

**v1-short (pieces 1–30 s, 15% rapid-fire clips, jump-cuts down to 1 s) vs base: worse.** Verdict AP 0.684 (−0.039, worse in 5/5; noise moves 0.002), clip head AUC 0.768 vs 0.795, singles with talk flagged 10.3% vs 7.5%; and it barely helped what it was for: changes < 3 s apart found 25% vs 23% (26% at 1 s spacing). So the ablation was re-queued at 21:50 with the later variants on the normal piece lengths (v2–v6 = clean sources + real gaps, then each head/policy), plus `v1b-rapid` (`--pieces rapid`: only the rapid-fire clips) to tell which half did the damage.

**v2-gaps (clean sources + real gaps spliced in, legacy gap labels) vs base: a small step the right way.** Verdict AP 0.730 (+0.007, better in 4/5; noise 0.002); peak precision 0.63 vs 0.57; false peaks inside music 70 vs 92 (noise run 79), at music edges 11 vs 17; the curve at talk/same-song edges median 0.33 vs 0.47. Not better: fast changes (< 3 s 20%), singles with talk flagged 9.3% vs 7.5% (2 videos).

**v3-inside (v2 + music edges get target 0, changes across a gap left to the identity head):** at music edges it does what it should: false peaks there 3 (vs 17 base, 11 v2), the curve at talk/same-song edges over 0.5 in 9% of cases (vs 50%). Verdict AP 0.707 (−0.016 vs base): expected, since song A–gap–B no longer makes peaks and the verdict has no identity input yet (v5 + `phase1_compare.identity_features` test that). The report was unfair to it (it counted the two cuts at A–gap–B edges as misses), so `boundary_report(inside_only=True)` now counts only changes inside music (354 of 396). On that, at threshold 0.5 v3 finds fewer (125 vs 146 v2, 153 base) but is more cautious overall; matched for recall it's as good as the others with half the edge false peaks: v3 at 0.3 finds 190, precision 0.50, edge FP 23; base at 0.4 finds 179, precision 0.47, edge FP 45; v2 at 0.4 177, 0.53, 35. So inside-policy networks need their own peak threshold (picked on held-out, as training already does for `peak_threshold`).

**v4-nomusic (v3 + no-music head): best so far.** No-music head on hand-marked seconds of videos it never saw: AUC 0.958, catches 65% of no-music seconds at 2% of music flagged; the gap model on the same seconds (its own held-out folds): AUC 0.911, 41%. Verdict AP 0.737 (+0.014 vs base, better in 4/5), AUC 0.843, though the verdict doesn't read the new head yet (shared training helps the other heads). Changes inside music 144/354 at precision 0.63 (base 153 at 0.51), edge false peaks 10 (base 35), curve at talk/same-song edges median 0.10. Watch: singles with talk flagged 10.3% (base 7.5%, ~3 videos), rising since v2; the verdict has no no-music input yet (phase 2: no-music share from this head).

**v5-identity (v4 + identity head, weight 0.3, + crop labels): worse.** Clip head AUC 0.741 (v4 0.796), verdict AP 0.701 (−0.022 vs base; with the identity inputs from `phase1_compare.identity_features` 0.688), changes inside music 103/354 (v4 144). The identity head itself: tells a different song from the same song across a gap well (AUC 0.94, 18 cases vs 48 same-song halves), elsewhere only fairly (0.69 overall; median distance 0.07 same vs 0.11 different). Cause, likely: the identity loss was ~3/4 of the total (end of training 1.19 vs 0.32 in v4), so the shared network served it at the others' expense; 0.3 was a starting guess (§5 "Risks"). Queued after the main queue (`run_more.sh`): `v5a-id05` (identity at weight 0.05, no crop labels) and `v5b-crop` (crop labels alone). The no-music head kept improving (AUC 0.961, 70% caught at 2%).

**v6-divider (the owner's policy; otherwise as v5) vs v5-inside: a tie within noise.** Verdict AP 0.701 both (with identity inputs 0.696 vs 0.688); changes inside music 112 vs 103 at precision 0.65 vs 0.62 (the noise run moves ~6); music-edge false peaks 6 vs 7; singles with talk flagged 9.3% vs 8.4% (1 video). Both carry v5's over-weighted identity loss, so the deciding pair is `v5a-id05` vs `v6a-divider-id05` (queued, `run_more2.sh`).

**v1b-rapid (only the rapid-fire clips, normal piece lengths): also worse,** so the rapid-fire clips were the damage, not the 1 s jump-cuts: verdict AP 0.695 (−0.028, 0/5), clip head AUC 0.769, and still no help with fast changes (< 3 s apart 21%, base 21%). Synthetic rapid-fire edits (0.8–3 s pieces of random songs) don't look like the owner's real fast changes, and they teach the clip head a kind of "multi" real videos don't have. Dropped. Fast changes need real examples (hand-marked fast-change videos) rather than synthetic ones.

**v5a-id05 (identity at weight 0.05, no crop labels): still worse than v4.** Verdict AP 0.699 (v4 0.737), clip head AUC 0.762 (0.796), changes inside music 124 (144); identity head weaker too (across a gap AUC 0.86, overall 0.68). So it isn't only the loss's size: training the shared network toward "same song = same fingerprint" costs the other heads. Next (`run_more3.sh`): `v5c-detach` (`--id-detach`: the identity head reads the shared features without training them, with two layers of its own) and `v4d-divider` (v4 with the owner's divider policy, no identity head: the cleanest inside-vs-divider test).

**v5b-crop (v4 + crop labels alone): worse too.** Clip head AUC 0.764 (v4 0.796), verdict AP 0.708 (v4 0.737), changes inside music 135. Almost every change on top of v4 lands at clip AUC 0.74–0.77 while base, noise, v2 and v4 sit at ~0.795, so v4 itself is re-run with other seeds (`v4-seed2`, `run_more4.sh`) before it's called the winner: the noise run only measured the base recipe's spread.

**v6a-divider-id05 vs v5a-id05 (same except the gap policy): tie again, divider slightly ahead on the curve.** Verdict AP 0.698 vs 0.699 (with identity inputs 0.698 vs 0.680); changes inside music 126 vs 124 at precision 0.66 vs 0.62, false peaks inside music 55 vs 67, edges 7 both; clip head AUC 0.794 vs 0.762; singles with talk 9.3% vs 6.5% (3 videos). The no-identity pair (v4d vs v4) decides.

**v4d-divider (v4 with the owner's divider policy, no identity head) vs v4:** verdict AP 0.712 vs 0.737, changes inside music 135 vs 144 at precision 0.65 vs 0.63, edge false peaks 5 vs 10, no-music head AUC 0.964 vs 0.958, singles with talk 7.5% vs 10.3%.

**v5c-detach (identity head can't train the shared network) — and what it says about noise.** Verdict AP 0.694, clip AUC 0.781; identity head weaker (across a gap 0.76). Since a detached head can't change the shared network, v5c is effectively **v4 with other random draws**, yet it scored 0.043 AP below v4. So the run-to-run spread of these recipes is far bigger than the one base/noise pair suggested (0.002 was luck), and single-run differences of ~0.03–0.04 AP tonight (v4 "best", v5a/v5b/v4d "worse") are not trustworthy. Queued (`run_more5.sh`): `base-seed3`, `v4-seed3`, `v4d-seed2`, to compare recipe means (base × 3, v4 × 3 + v5c, divider × 2). Holding conclusions until then. Robust so far regardless of noise: the no-music head beats the gap model in every run (AUC 0.935–0.964 vs 0.911; 64–70% caught vs 41%), and every inside/divider run cuts music-edge false peaks from ~17 to 2–10.

**v4-seed2 (v4 again, other seeds): AP 0.699.** v4 recipe over 2 seeds: verdict AP 0.718 ± 0.028 vs base recipe 0.722 ± 0.001 (base + noise). So **v4's verdict gain was luck**; what holds across seeds is the boundary curve (changes inside music 137 ± 10 at precision 0.62 vs 156 ± 4 at 0.53; music-edge false peaks 8 vs 34) and the no-music head. The base recipe is very stable seed to seed, the new recipes swing a lot (likely the small real-gap bank, 57 stretches / 544 s, sampled at random). Waiting for base-seed3, v4-seed3, v4d-seed2.

**Final seeds (base-seed3, v4-seed3, v4d-seed2) and recipe means** (`phase1_compare.py`, 5 × 5 verdict CV per run, then averaged over seeds):

| recipe (runs) | verdict AP | changes inside music found (of 354) | precision | music-edge false peaks | singles with talk flagged | no-music head AUC / caught at 2% |
|---|---|---|---|---|---|---|
| base (base, noise, base-seed3) | 0.719 ± 0.005 | 153 ± 7 | 0.53 | 34 | 7.8% | — (gap model 0.911 / 41%) |
| v4 inside + no-music head (v4, v4-seed2, v4-seed3) | 0.713 ± 0.021 | 134 ± 9 | 0.63 | 6 | 9.4% | 0.942–0.958 / 65–72% |
| v4d divider + no-music head (v4d, v4d-seed2) | 0.710 ± 0.002 | 138 ± 4 | 0.66 | 6 | 7.5% | 0.947–0.964 / 66–70% |

base-seed3 alone scored 0.714, so the base recipe moves ~0.01 between seeds too (the 0.002 base/noise pair was lucky).

## 8. Phase 1 conclusions (2026-12-02, decision D35)

1. **No recipe makes the verdict better.** Every recipe's mean verdict AP sits within its seed spread of base (0.719). The phase 1 verdict target (beat 0.723 by more than the spread) is not met; v4's 0.737 was one lucky seed. The verdict still reads only the old inputs, so this is "the network's other heads didn't spill over into the clip head", not "the new heads are useless".
2. **What holds in every seed:**
   - **No-music head beats the live gap model** in all 6 runs that had it (AUC 0.935–0.964 vs 0.911; 64–72% of no-music seconds caught at 2% of music flagged vs 41%). Meets its target.
   - **Inside/divider policies fix the music-edge false peaks** (34 → ~6, target was "halve"), and the precision of changes inside music rises 0.53 → 0.63–0.66, at the cost of ~15 fewer changes found at threshold 0.5 (matched for recall they're as good, §7 v3).
   - **Divider ≈ inside, divider slightly ahead:** precision 0.66 vs 0.63, steadier between seeds (AP spread 0.002 vs 0.021), singles with talk 7.5% (= base) vs 9.4%. The owner's policy is the better pick when it's a tie on the main number.
3. **Didn't work, dropped in this form:** short/rapid-fire synthetic pieces (v1, v1b: AP −0.03 to −0.04, no help on changes < 3 s apart; fast changes need real marked examples); identity head trained jointly (v5/v5a/v6/v6a: costs the other heads even at weight 0.05) or detached (v5c: weak, across-gap AUC 0.76; as verdict input AP −0.037); crop labels (v5b). Fast changes (< 3 s apart, ~20% found) are not improved by anything tried.
4. **Recipes with real gaps swing more between seeds** than base (v4 ±0.021). Likely cause: the small real-gap bank (57 stretches, 544 s, 34 videos) sampled at random. More hand-marked gaps would help this and the no-music head.

**Recommendation (owner decides; nothing live changed):** make the **v4d recipe** (`--clean-sources --real-gaps --nomusic-head --gap-policy divider`) the phase 2 network, because of the cleaner boundaries and the better no-music head, not because of the verdict. Phase 2 then feeds the verdict what it can't see now: no-music share and changes inside music from the no-music head (`song_change_probs`), which is the plausible route to the talk-singles problem. Before any of it goes live: `app/multisong/detector/model.py` must request ONNX outputs by name (it unpacks exactly 2 today), the gap model use is replaced or compared on the real serving path (`verdict_replay.py`), D#, guide. Cheapest next labelling: hand-mark more videos with fast changes and with gaps between songs.

## 9. Phase 2 results (2026-12-02, decision D36): the verdict is capped by the data, nothing new goes live

The owner said go ahead with phase 2 as recommended (2026-12-02: "just do what you think is best… and document everything"). Labels unchanged since the phase 1 snapshot, so all of this reuses phase 1's held-out network scores (no GPU). Script: `scripts/phase2_lab.py` (writes `data/detector/phase2/lab.json`). Every number: live verdict recipe (LR), 5 × 5 splits, AP; the live recipe's own figure is 0.723.

**What the verdict was given, and what it did** (AP, mean over the runs named; seed spread ~0.01):

| verdict inputs | on | AP | note |
|---|---|---|---|
| live 16 inputs | current network (3 seeds) | 0.719 | the reference |
| live 16 | divider + no-music network (2 seeds) | 0.710 | |
| + no-music share, music-stretch count, longest stretch (`nm_basic`) | divider (2) | 0.709 | AUC up in all 5 no-music runs (+0.01–0.02), AP not: helps the middle of the ranking, not the top |
| + D31 inputs read from the no-music head | divider (2) | 0.696 | worse, as D31 was with the gap model (0.708 on the current network) |
| + both | divider (2) | 0.698 | |
| average of 3 networks (ensemble), live 16 | current recipe | 0.727 | +0.004, the best of all, too small for 3× the app's compute |
| average of 2–3 networks | divider / inside | 0.721 / 0.725 | |
| LR with its strength tuned | current / divider | 0.720 / 0.711 | |
| + length-aware peak inputs (2nd and 3rd strongest peak, strong peaks per minute, instead of or beside noisy-OR) | current (3) / divider (2) | −0.01 / +0.005 | |

Phase 0 already found the same for an MLP or trees as the verdict, every chunk's clip score, and a caption sentence model (+0.007 at best). So **no change to the verdict's inputs or model moves it past ~0.72 on these 441 videos.**

**Why, from looking at the mistakes** (current recipe, at the live operating point: 23 of 351 singles flagged, 36 of 90 multis missed):
- **Talk is no longer the main false alarm.** 16 of the 23 flagged singles have under 10% no-music. The old "14% of singles with talk flagged" was half bug B29 (fixed, D34); now it's 7.5%, close to the 6% of singles without talk. That's why no-music inputs have nothing left to fix.
- **Length is.** Singles flagged by length: under 30 s 2%, 30–60 s 7%, 1–2 min 8%, **2–4 min 26%**; and all 3 multis over 4 min missed. A long single almost always has one strong false peak somewhere, so noisy-OR reads 1.0 for nearly every long video, single or multi. Length-aware inputs didn't fix it: there are only 41 videos of 2–4 min (10 multi) to learn the difference from.
- **Rare caption patterns don't generalise.** "30 Nostalgic Internet Songs…" (10+ timestamps, list items) scores 0.99 from a verdict trained on everything, but 0.00 held out: no other labelled video looks like it, so the fold without it learned "timestamps = single".
- **Some false alarms may be label questions,** e.g. dramatic game/vocaloid tracks with big section changes (`2266` Lanota, `2234`, `2174`) and reels whose audio was edited. Worth a look on `/train/multisong` sorted by score.
- **Shazam probing doesn't gain either:** smart-Shazam windows needed for 90% of songs: ~0.62–0.68 for every recipe (from each run's metrics).

**Decision:** nothing from phase 2 goes live. The divider + no-music network isn't better at the job the app uses it for (the verdict and probe cuts), and swapping it needs app changes (`model.py` reading outputs by name) for a cleaner debug curve and a better no-music head. The no-music head is the one real win; it becomes worth shipping when something uses it (smart-Shazam gap skipping, replacing the separate gap model), which is its own small project. What would move the verdict: **more labels**, especially long (2–4 min) videos of both kinds and long multis; and section marks (they feed every head).

## 10. Capacity experiments (owner's ideas, 2026-12-02)

The owner's ideas for a bigger network (their words, paraphrased): more numbers per moment (96 → 128/160/192); a separate TCN or projection per head; extra non-pooling conv blocks between the encoder's pooling stages; two projection steps (256 → 128 → 96); and generally trying other structures, while noting that none of it helps if the data is the limit.

My read before measuring: phase 2 says the verdict is data-limited, and the network trains mostly on spliced synthetic clips (unlimited), so a bigger network may well learn the synthetic task better without transferring to real videos. It's cheap to test, so it's tested rather than argued. Design: base recipe (most stable across seeds, 0.719 ± 0.005), same 3 seeds as base/noise/base-seed3, `--no-final`, compared by `phase1_compare.py` recipe means.
- `cap-w160-s{0,10,20}`: `--width 160` (830k parameters vs 403k).
- `cap-big-s{0,10,20}`: `--width 160 --enc-extra --proj2 256` (1.07M): all three ideas at once. If this doesn't beat base, ablating its parts is pointless; if it does, they get ablated.
- New flags: `--enc-extra` (one more conv pair after each encoder stage, no pooling), `--proj2 N` (256 → N → width). Not built yet: a separate TCN per head (matters for the no-music/identity heads, not for the verdict; next if the identity head comes back).
- Caveat: same 3000 steps for all; a bigger network might need more. If one shows promise, it gets a longer run.

Queue: `data/detector/phase1/run_capacity.sh`, 05:21–07:23 (wider ~18 min a run, big ~22 min).

**Results (recipe means over the 3 seeds, `phase1_compare.py`):**

| recipe | weights | verdict AP | clip head AUC | changes inside music found / precision | music-edge false peaks | singles with talk flagged |
|---|---|---|---|---|---|---|
| base (live recipe) | 403k | 0.719 ± 0.005 | 0.793 | 153 / 0.53 | 34 | 7.8% |
| `--width 160` | 830k | 0.724 ± 0.014 | 0.775 | 160 / 0.54 | 34 | 7.8% |
| `--width 160 --enc-extra --proj2 256` | 1.07M | 0.713 ± 0.008 | 0.799 | 135 / 0.48 | 37 | 11.5% |

**Conclusion: size isn't the limit.** The wider network is level with base within its seed spread (+0.005; two seeds 0.732–0.733, one 0.708), finds a few more changes at the same precision. The biggest one is slightly worse on cuts (fewer found, lower precision) and flags more talky singles, the usual sign of a network fitting the made-up training clips better than real videos. Together with phases 0–2: the detector is limited by its real labelled videos, not its structure or size. Not tried (no reason to expect otherwise now): a separate TCN per head, more training steps for the big network. Nothing changes live. A wider network is a reasonable default for the next real retrain (more labels), as it costs nothing measurable; to be re-checked then.

## 11. Combinations and missing seeds (owner's notes on the guide page, 2026-12-02 evening)

The owner read `docs/guide/experiments.html` and pointed out:
- **The divider recipe had only 2 seeds** (v4d-seed3 was never queued), which may flatter its steadiness. **v2-gaps had 1** (kept as a stepping stone on a single run).
- **Ideas were tested one at a time, and the extra inputs mostly with LR only.** An MLP or trees may pay off only with more inputs (chunks + caption model + no-music + gap + length together). Same for networks: the shelf items (divider + no-music head + width 160) were never trained together. Standing instruction: always also test combinations (pairs and "everything together"), not just single changes.
- **Ship the e5 caption model anyway:** the owner is fine with ~100 MB + libraries; it reads captions much better and may improve as labels grow. To be decided with the combination results (which formula uses it best).

Running (2026-12-02 18:41 →):
- GPU queue `data/detector/phase1/run_combo.sh`: `v4d-seed3`; `v4dw-s{0,10,20}` (divider + no-music + `--width 160`); `v2-seed2`, `v2-seed3`. Log `queue.log`.
- `scripts/combo_lab.py`: every verdict model (LR, MLP, trees) × every subset of {C chunks, T e5 caption score, N music share, G D31 pause inputs, L length inputs} on top of the live 16, per seed, averaged per recipe; scan with 3 repeats, then confirm the top with 5. Output `data/detector/phase2/combo_<recipe>.json` / `.log`.

**Shipping the e5 caption model (owner OK with ~100 MB + libraries), plan:** model `intfloat/multilingual-e5-small` (prefix "query: ", 471 MB in the HF cache). The app's `.venv` has onnxruntime but no tokenizers/transformers/torch, so: export the encoder to ONNX (optionally int8, ~120 MB) from `.venv-train`; add `tokenizers` (small wheel) to the app; mean-pool + normalise in numpy; the caption LR (e5 + 8 rules, weak labels at 0.3) as JSON weights; one extra verdict input. Must pass a parity check: app-path embeddings vs sentence-transformers on all labelled captions (max diff ~1e-5), then `verdict_replay.py` on the real serving path before going live (B26/B27). Which verdict formula reads it is decided by the `combo_lab.py` grid.

**Labelling (same evening, D37):** the labelling page now has combinable filters + one order (incl. "labelled, songs not marked yet" and length ranges), backed by a new `audio_facts` table (`scripts/backfill_audio_facts.py`). Lets the owner label 2–4 min videos and quick multi/single labels now, song marks later.

**e5 caption model, built (2026-12-02 19:43, nothing live yet):** `app/multisong/detector/caption.py` (ONNX encoder + tokenizer + LR weights in `data/detector/caption/`; `embed`, `logit`), `scripts/caption_export.py` (export + int8 + check), `scripts/caption_train.py` (held-out logits `oof.json` for the verdict + final `caption_lr.json`). Training embeds through the app's own `caption.embed`, one text per run (int8 picks its number scale per run, so batching would differ slightly from serving). Results: encoder 118 MB int8; cosine vs sentence-transformers mean 0.987, min 0.955 over 2,838 texts; **caption AP alone 0.639 ± 0.010** (449 labelled, 5 repeats) vs 0.625 ± 0.009 for the full-precision reference in phase 0, so int8 costs nothing; app scoring path = fit (max diff 2e-15). Embedding takes ~0.2 s per text on a busy CPU. Still to do: verdict input (`detector_train --caption`, formula from the grid), `tokenizers` into `.venv` (`pip install --no-deps --no-cache-dir tokenizers==0.23.3`; it only needs huggingface_hub for `from_pretrained`, which the app doesn't use), `verdict_replay.py`. Drive C: was full during the export: the quantizer's temp file now goes next to the model.

**Combination grid, base recipe (= the live network), 2026-12-02 20:00** (`combo_base.json`, 288 fits, 3 seeds × 3 repeats): best is the **MLP with caption model + length inputs** (BTL 0.741, BCTL 0.742) vs the live formula 0.719; trees last (best 0.715). Neither input helps the MLP alone, but together they do: exactly the owner's point. **Re-checked on the exact shipping inputs** (int8 caption model from `caption_train.py`, 3 seeds × 5 repeats, `data/detector/phase2/ship_check.log`): live B/LR 0.720 (AUC 0.832); MLP B+L 0.718; MLP B+T 0.734; **MLP B+T+L 0.745 (AUC 0.854)**; LR B+T 0.727.

**5-repeat confirmation with the phase-0 caption scores** (`combo_base_confirm.json`, 3 seeds × 5): MLP B+T+L 0.738, B+C+T+L 0.736, B+T 0.733; LR B+T 0.727; live 0.720; "everything" (B+C+T+N+G+L) only 0.721 MLP / 0.706 LR: more inputs past T+L add noise. **Staged, not live:** `data/detector/staging-mlp/` (`detector_train --reuse-net --from-oof phase1/base --db phase1/labels.db --caption --length --verdict mlp`; same network, threshold 0.357). **Real serving path** (`verdict_replay.py`, 2,535 stored videos): flagged 13.1% → 10.8%; resolved 1-song videos flagged 7.9% → 5.5% (68 fewer, 14 new: ~54 fewer wasted runs); 2+ songs caught 77.6% → 75.7% (lost 607 [10 songs], 3248, 3599; gained 2173); AUC for 2+ songs 0.865 → 0.880. At matched catch rates the gain is at the high end (80% caught: 1-song flagged 16.8% → 9.3%), about even at 76–78%. **Owner chose to go live as staged (option A): live 2026-12-02 21:00, D38.**

**Missing seeds, filled (2026-12-02 23:10, `phase1_compare.py`, LR verdict as before, 5 × 5):**

| Recipe | Seeds | AP each | AP mean ± spread | Changes / precision | Edge FP | Talky singles |
|---|---|---|---|---|---|---|
| base (live network) | 3 | 0.723, 0.721, 0.714 | 0.719 ± 0.005 | 153 / 0.53 | 34 | 7.8% |
| **v2** clean pieces + real talk | 3 | 0.730, 0.723, 0.743 | **0.732 ± 0.010** | 144 / 0.58 | 26 | 9.9% |
| divider + no-music head | 3 | 0.712, 0.709, 0.701 | 0.707 ± 0.006 | 137 / 0.65 | 5 | 7.8% |
| divider + no-music + width 160 | 3 | 0.695, 0.708, 0.693 | 0.699 ± 0.008 | 134 / 0.64 | 5 | 7.5% |

- The divider's 3rd seed (0.701) is its lowest: the recipe costs ~0.012 AP vs base on the verdict score, while still giving by far the cleanest cuts (edge FP 34 → 5, precision 0.53 → 0.65) and the best no-music head (65–70% caught vs the gap model's 41%).
- **Combining the shelf items made it worse:** divider + no-music + width 160 is 0.699, below both divider alone (0.707) and width 160 alone (0.724). Width 160 helped the plain recipe a little but not this one.
- **v2 holds up over 3 seeds** and is the best network recipe so far (+0.013 over base; paired, its seeds beat base in 4/5, 3/5 and 5/5 splits). It was only a stepping stone before. So the next combinations build on v2 instead of the divider.

**Queued (2026-12-02 23:20):** GPU `run_v2combo.sh`: `v2w-s{0,10,20}` (v2 + width 160), `v2n-s{0,10,20}` (v2 + no-music head with the old teaching rule: does the head help without the rule change?). CPU: `combo_lab --recipes divider,divider+w160` (running), then `--recipes v2` (does the new D38 verdict stack on the v2 network?).

**Combination grid on the divider networks (2026-12-03 01:00, `combo_divider.json`, 3 seeds × 3 repeats each):**

| Network | Plain (B, LR) | Best LR | Best MLP | Best trees | D38 live kind (MLP B+T+L) |
|---|---|---|---|---|---|
| base (for reference, `combo_base`) | 0.719 | BT 0.727 | BCTL 0.742 / BTL 0.741 | 0.715 | 0.741 |
| divider + no-music | 0.706 | BT 0.722 | **BCTN 0.733**, BTN 0.732 | BCTN 0.724 | 0.725 |
| divider + no-music + width 160 | 0.699 | BT 0.720 | **BTNL 0.736**, BTN 0.736 | BTN 0.726 | not in top 12 (< 0.727) |

- **Here the no-music share (N) is what helps**, which it never did with the LR alone or on the base network: on networks with the no-music head, the MLP + caption model + music share beats the MLP + caption + length that won on base. Another "only together" effect.
- The combinations close most of the divider's gap: plain it is 0.013–0.020 behind base; with its best formula it is 0.733–0.736 vs base's 0.741, within the wobble. So a divider network with an MLP + T + N verdict would score about like the live D38 model **and** keep the much cleaner cuts and the better no-music head. Not a reason to swap now (no gain on the flag decision), but it means the next real retrain can take the divider network without losing anything, as long as its verdict gets N.
- Trees are again last or tied.

**Combination grid on v2 (2026-12-03 ~01:30, `combo_v2.json`, 3 seeds × 3 repeats):** the best so far. Plain (B, LR) 0.728; best LR BTN 0.738; **best MLP BTN 0.757** (seeds 0.761, 0.744, 0.767; AUC 0.868), BTNG 0.755, BTL 0.751 (the live D38 kind on this network); best trees 0.741. N here comes from the gap model (v2 has no no-music head). Trade-off to watch: with N, singles with talk are flagged 11.3% (BTL: 8.2%, base live kind 7.4%), so the gain is in other videos. **Candidate for the next real model: the v2 network + MLP over B+T+N** (about +0.016 over the live D38 recipe's 0.741 on base). Needs a full network retrain, so it's the owner's call; to be weighed with the §12 runs (v2 + sections / context / width / no-music head) before proposing anything.

## 12. The owner's ideas while labelling (2026-12-03)

1. **Link source as a verdict input** ("YouTube videos look mostly single"). In the 441 scored videos: IG reels 75/381 multi (20%), YT videos 8/43 (19%), YT shorts 6/16 (38%), IG posts 1/1. YT videos aren't more often single there (the newer labels may differ: the live DB has 1 multi in 17 explicit YT-video labels, most not in the frozen copy). Only ~60 non-reel videos, and labels are picked with filters, so a source input can learn labelling habits. Length is already an input (L, D38), so the MLP can combine "this length + this source". Test: `combo_lab.py` block **K** (one column each for yt_video, yt_shorts, ig_post), `--only B,BK,BL,BLK,BT,BTK,BTL,BTLK,BTN,BTNK,BCTL,BCTLK` on base, 5 repeats → `combo_kind.json`.
2. **The detector's curves on the labelling page** (togglable): done, template only (the page's data call already had `probs` and `gap_probs`). The no-music curve is the gap model's until a network with the no-music head goes live.
3. **Longer context:** `--tcn-layers 6` adds dilation 32: +/-32 s instead of +/-16 s (403k → 450k weights). Aimed at "song A, long pause, song B", where B is out of sight today. On v2 (`v2c6-s{0,10,20}`).
4. **Fingerprint with its own branch:** `--id-branch tcn` = its own TCN on the shared projection's output; `--id-branch proj` = its own projection + TCN on the encoder output; `--id-detach` freezes the shared part for it (its loss trains only its branch; checked: zero gradient into the projection). Owner's order: frozen first, then trained jointly, then own projection, then a separate model if all else fails. Runs on the divider recipe (where gap edges are dividers and the fingerprint is what would say "same song or not"): `v6t-s*` (tcn, frozen), `v6tj-s*` (tcn, joint). Judge on the identity report (different vs same song across a gap; v5/v6 were AUC 0.69 halves / 0.93 across a gap with a shared head, v5c-detach 0.71 / 0.76) and on the verdict with identity inputs, not just the plain AP.
5. **Marked song sections as splice pieces:** wasn't done (the splice pool was singles + unlabelled videos only). `--section-pieces 0.3`: 30% of piece picks come from the 364 hand-marked song sections (75 videos, 65 min; 0.5 s trimmed off each end; parts of one song share an id, so a made-up "multi" never pairs a song with itself). No leak: each fold drops the sections of the videos it scores, as with every other training material. On v2 (`v2s-s{0,10,20}`).

Queue: GPU `run_ideas.sh` after `run_v2combo.sh`; CPU `combo_kind` after the v2 grid. Then rescore everything with `phase1_compare.py`, run the combination grid on the winners, and try winners together (e.g. v2 + sections + ctx6).

**Result, idea 1 (link source, `combo_kind.json`, base network, 3 seeds × 5 repeats):** no gain. With vs without K: MLP B+T+L 0.738 → 0.737, B+T 0.733 → 0.730, B+T+N 0.731 → 0.731, B+C+T+L 0.736 → 0.742 (inside the seed spread 0.731–0.760); LR B+T 0.727 → 0.720. Not used. As expected from the data: YT videos are multi as often as reels in the labelled set, and length already carries what source would.

### §12 results (2026-12-03, `compare_all.log`, 3 seeds each unless noted)

| Recipe | plain AP (LR verdict) | best verdict (combo grid) | edge FP |
|---|---|---|---|
| v2 | 0.732 +/-0.010 | MLP B+T+N 0.757 | 26 |
| v2 + `--tcn-layers 6` (idea 3) | **0.736** +/-0.016 | **MLP B+T+N 0.760** (LR B+T+N 0.752 vs v2's 0.738) | 28 |
| v2 + `--section-pieces 0.3` (idea 5) | **0.735** +/-0.004 | MLP B+C+T+N+L+K 0.752 (LR B+T 0.742) | 24 |
| **v2 + ctx6 + sections (`v2cs`)** | (rescore pending) | **MLP B+T+L+K 0.770**, B+C+T+N 0.769, B+T+N+K 0.768; **LR B+T 0.756** (best of every grid so far) | |
| v2 + ctx6 + sections + no-music head (`v2csn`) | (rescore pending) | MLP B+C+T+N+L+K 0.761; LR B+T 0.739 (the no-music head costs again, as on v2) | |
| v2 + `--nomusic-head` | 0.732 +/-0.007 | MLP B+C+T+L+K 0.753 | 23 |
| v2 + `--width 160` | 0.724 | MLP B+T+L+K 0.751 | 27 |
| divider (v4d, shared fingerprint off) | 0.707 | (§11) | 5 |
| divider + fingerprint own TCN, frozen (`v6t`, idea 4 step 1) | 0.701 +/-0.009 | MLP B+T+N+K 0.738 (divider: 0.733) | 6 |
| divider + fingerprint own TCN, joint (`v6tj`, step 2) | 0.686 +/-0.008 | | 6 |

- **Idea 1 (link source, K):** no gain (MLP B+T+L 0.738 vs B+T+L+K 0.737 on base).
- **Ideas 3 and 5** each move the network a little in the right direction (within the seed spread on their own); combined runs queued: `v2cs` (ctx6 + sections), `v2csn` (+ no-music head), 3 seeds each (`run_winners.sh`).
- **Idea 4 (fingerprint branch):** no better at its actual job. Same-song halves vs different songs: shared head (v5/v6) AUC 0.69, own TCN frozen 0.61 / 0.62 / 0.67, own TCN joint 0.68 / 0.71 / 0.71; across a gap all ~0.89-0.96 (easy case, as before). Feeding identity inputs to the verdict still loses AP in every run (0.67-0.70 vs base 0.72), and training it jointly costs the detector ~0.015 AP. Next in the owner's order: own projection + TCN, frozen (`v6p`, `run_idproj.sh`, queued after the winners); then a separate model only if that also fails.
- **Own projection + TCN, frozen (`v6p`, idea 4 step 3, 2026-12-03 evening):** same-song halves vs different AUC 0.665 / 0.68 / 0.669, across a gap 0.89-0.95; detector and verdict grid identical to `v6t` (plain 0.701, MLP B+T+N+K 0.738), as they must be: frozen, the fingerprint can't change the shared network. Idea 4 fails at all three steps; a separate fingerprint model (trained on real marked same-song-across-a-pause pairs, not splices) is the owner's last step, not started.
- **Combination grids on the winners:** `v2cs` MLP B+T+L+K 0.770, **B+T+L (the live kind) 0.764** (talky singles 7.7%), LR B+T 0.756; `v2csn` 0.761. **Proposed to the owner as the next real model:** v2 + `--tcn-layers 6 --section-pieces 0.3`, MLP verdict B+T+L, fresh label snapshot, staged + `verdict_replay.py` first.

## 13. The owner's notes of 2026-12-03 night (results 2026-12-04, decision D39)

Owner's asks: deeper final formula + other formula kinds, the caption model's formula, why the 2nd/3rd peak, best network + divider, the skipped fingerprint step, and a full rewrite of `docs/guide/experiments.html` in plain words (done; every number generated from the files below). **One scoring procedure** for all formula comparisons: `combo_lab.py`, 5-fold x 3 re-splits, mean over the 3 network seeds (`phase2/combo_*.json`; `combo_rest.json` re-scores every earlier run). `phase1/compare.json` (5x5) only for cuts / no-music / fingerprint / talky singles. Live recipe on this scoring: app network + MLP B+T+L = **0.741** (simple formula B 0.719); best network `v2cs` MLP B+T+L = **0.764**.

- **Final-formula shape** (`formula_shapes_lab.py` -> `shapes_verdict.json`, 728 settings): MLP 1-4 layers x widths x penalty (alpha) 0.1-100. At alpha 10 depth is irrelevant (base B+T+L: 0.750 / 0.750 / 0.749 / 0.749); weaker penalty -> deeper worse (0.723 vs ~0.635), stronger -> deeper collapse (alpha 100: 0.726 vs 0.217-0.352). Fair nested pick (penalty/shape chosen inside the training part): 1 layer of 8/16 0.746 (best net 0.765), any shape 0.710 (0.749), LR with picked C 0.739 (0.769). Other kinds, best setting (base / best net): LR 0.743 / 0.770 (C at range edge), kNN 0.723 / 0.755, extra trees 0.715 / 0.736, boosted 0.714 / 0.739, random forest 0.708 / 0.728, SVM 0.683 / 0.726. **Keep MLP 1x16 alpha 10; drop trees** (owner agreed to drop boosted trees).
- **Caption formula** (`caption_shapes_lab.py` -> `shapes_caption.json`, LR at 9 C values + MLP 1-4 layers 16-256 at 4 penalties, with/without weak rows): caption alone best MLP 1x64 alpha 10 + weak 0.617, best LR (C=1000 + weak) 0.607, live caption model 0.615, phase-0 score 0.626; weak rows help (4 of top 5). In the final formula (MLP B+T+L, base / best net): live caption 0.749 / 0.767, phase-0 score 0.741 / 0.764, new LR 0.744 / 0.770, new MLP 0.743 / 0.771. **Not the bottleneck; keep the live caption model.** Note: the page's tables use the phase-0 caption score (what every grid used); the live one is ~0.005 better.
- **1st peak** (`peak_test.py` -> `peak_test.json`): rank agreement with noisy-OR only 0.60, so tested as a 5th length input: base MLP 0.741 -> 0.740, LR 0.724 -> 0.720; best net MLP 0.764 -> 0.764, LR 0.750 -> 0.745. **No gain.**
- **Best network + no-music head + divider** (`v2csd-s*`, 3 seeds): simple 0.717 vs 0.746 (combo), MLP B+T+L 0.728 vs 0.764, best mix B+T+K 0.743; edge false peaks 9 vs 29, no-music caught 69%. Same trade as every divider network: cleaner cuts, lower verdict. **Not a candidate.**
- **Fingerprint own projection + own TCN, joint** (`v6pj-s*`, idea 4 skipped step): halves-vs-different AUC 0.724 / 0.712 / 0.744 (best of any wiring; shared 0.69, others 0.61-0.71), across a gap 0.91-0.97; plain verdict (5x5) 0.686 / 0.718 / 0.682, **with identity inputs 0.718 / 0.722 / 0.706 (mean 0.695 -> 0.715): the first wiring where identity inputs help**, a little above the divider network (0.707) but below `v2cs` (0.748). Combo best 0.728 (BTN). Idea 4 inside one network: done at all four steps; a separate fingerprint model on real same-song-across-a-pause pairs remains, not started.
- **Network part sizes** (`net_parts.py` -> `net_parts.json`): base 403,155 weights (encoder 146k, projection 25k, time layers 232k, heads ~300); drawn on the page.

**LIVE 2026-12-04 05:08 after the owner's yes (D40):** the model below, trained on 525 labels; replay check and numbers in D40. **Was proposed as:** `v2cs` recipe (clean pieces + real gaps + `--tcn-layers 6 --section-pieces 0.3`), live verdict kind (MLP 1x16 alpha 10, B+T+L), fresh label snapshot, `verdict_replay.py` on the serving path, live only on the owner's yes.

## 14. Owner's asks of 2026-12-04 (after D40): no-music head on the live recipe, and a separate fingerprint model

**A. No-music head + rules on the live recipe** (`data/detector/phase3/`, labels = `labels-20261204.db`, 525 videos, 130 multi; `run_stage1.sh`): live recipe (`live-s0` = the live model's own folds, `live-s10/20`), + no-music head old rule (`nm-s*`), + divider (`div-s*`), + inside (`ins-s*`), 3 seeds each. Judge on every measure (`phase1_compare.py --dir data/detector/phase3`: cuts found/precision, edge false peaks, no-music caught vs the gap model, talky singles) and the verdict grids (`combo_lab.py --dir data/detector/phase3 --text data/detector/caption/oof.json --models lr,mlp`, recipes `p3-*`). If the no-music head costs the rest, stage 2 = its own branch: `--nm-branch tcn|proj`, `--nm-detach` (valve; on the plain head the valve brings 2 own layers), recipes `p3-<rule>-<branch>[-valve]`. Smoke-tested: valve = zero gradient into shared parts.

**B. Separate fingerprint model** (`scripts/fingerprint_lab.py`, planned 2026-12-04, before writing it):
- *Job:* "same song or not?" for two stretches of audio, mainly either side of a pause (divider rule, verdict inputs), robust to talk over music, EQ, edits.
- *Data (counted):* 162 marked videos / 873 sections (song ids per video); Shazam windows (10 s, track key + offset in the song): 519 songs, 55 in 2+ videos (91 videos) = cross-video positives; 407 single videos = one identity each. Section ids are joined to Shazam keys where a keyed window falls inside a section (union-find), so identities can span videos.
- *Real targets (small):* neighbouring sections across a pause: 13 same song vs 63 different; touching: 9 same vs 626 different; halves of 117 sections >= 16 s.
- *Design:* own CNN on 6 s log-mel windows (4 conv blocks 32-64-128-128, pitch averaged, 2 temporal convs, attentive mean+std pooling, 128-d unit vector); supervised contrastive loss over batches of P identities x K windows, half the identities from multi-song videos (so the hard pair, two songs of one video, is in most batches); augmentation: EQ tilt, time stretch +/-8%, mixing in real talk/silence stretches (`gap_bank`) at random levels, small pitch-row shift. Stretch fingerprint = mean of window fingerprints (1 s hop) inside it.
- *Honest scoring:* 5 folds grouped by video (videos sharing a Shazam song stay in one fold); metrics: halves-vs-different AUC (comparable to the in-network 0.61-0.74), across-a-pause same-vs-different AUC (the real job), cross-video same-key vs different-key AUC. **Baseline without learning first** (cosine of each stretch's mean+std per pitch row): the model must beat it.
- *Then:* out-of-fold fingerprints for every labelled video -> "same song across this pause?" inputs for the verdict and the divider rule, scored like everything else.

### §14 results (2026-12-04/05, 3 seeds each; `phase3/compare.txt`, `compare_stage2.txt`, `phase2/combo_p3_*.json`, `combo_p3s2_*.json`)

**Fingerprint model** (`data/detector/fingerprint/<variant>/`, held-out videos, all variants on the same pairs; AUC halves vs different neighbours / same song in another video / across a pause (8 same) / touching (5 same)): first design 0.940/0.916/0.877/0.777; half width 0.939/0.897/0.894/0.753; no augmentation 0.941/0.906/0.868/0.804; short repeated pieces 0.943/0.890/0.896/0.753; 3 s windows 0.944/0.888/0.902/0.818; 10 s windows 0.945/0.900/0.825/0.655; no-learning baseline 0.767/0.713/0.833/0.977. The learned model is far better than the in-network fingerprint (0.61-0.74) and the baseline except on touching (5 pairs, 3-5 s stretches).

**Networks alone** (simple formula over the 16 basic inputs, as phase1_compare scores every run; mean of 3): verdict AP live 0.784 / no-music 0.770 / divider 0.755 / inside 0.742; changes inside music found 309/298/285/266 of 627; precision 0.48/0.45/0.55/0.54; edge false peaks 85/106/4/9; talky singles 16.0/14.1/13.2/13.2%; no-music head caught at 2% music flagged ~80% (gap model 28%).

**Stage 2, the no-music output on its own branch** (no-music recipe): valve on the shared head 0.781 AP, 310 found, edge FP 86, caught 47% (s10/s20 are bit-identical to the live network: the valve leaves it untouched, so this is "live network + a no-music readout"); own time layers 0.774, 294, 94, 80%; own time layers + valve 0.770, 305, 85, 70%; own projection + time layers 0.769, 300, 90, 79%. Joint branches keep the 80% catch but not the cut measures; the valve keeps the cuts but halves the catch.

**Final formula with fingerprint inputs** (1x16 neural, caption + length + 7 fingerprint numbers from mostly-music windows, `--fp-music-only`; AP mean of 3 seeds; first design / short pieces): live 0.815/0.817, no-music 0.820/0.825, valve readout 0.824/**0.828** (seeds 0.827-0.829), own time layers 0.821/0.823, own time layers + valve 0.824/0.827, own projection 0.827/0.822, divider 0.821/0.820, inside 0.807/0.801. Without fingerprint the same formula: 0.792 live. Other variants (half width lowest) in `combo_p3_fp_*.json`. The no-music output helps the fingerprint inputs even when it cannot touch the network (valve readout 0.828 vs live 0.817 with the same network): it picks better music-only windows than the gap model.

**Conclusion (proposal, needs the owner's yes):** fingerprint inputs are the real gain (+0.025 to +0.065); once they are in, live / no-music / divider / valve are tied within seed noise. Recommended: the live network unchanged + a no-music readout behind a valve + the separate fingerprint model (music-only windows) + the 1x16 final formula over live inputs + caption + length + fingerprint: highest and steadiest score, cut-finding identical to live. Alternative if clean edges matter more: divider network + fingerprint (same score, 4 vs ~85 edge false marks, ~25 fewer changes found). Going live needs: final fingerprint model on all data, ONNX export + per-video window fingerprints in the app, the 7 fingerprint numbers in app code, retrain + replay check.


## 15. Owner's notes of 2026-12-07: results (nothing live)

Means of 3 training runs, `data/detector/phase3` + `phase2/combo_p4*`, final formula = MLP BTLF with the tile fingerprint, music-only, strict sides.
- **Threshold sweep** (`scripts/threshold_sweep.py`, `phase3/threshold_sweep.json`): at matched marks the divider network wins; divider @0.45: 312 found / 616 marks / 6 edge false; live @0.5: 309 / 647 / 85. A lower setting inside the final formula (`--peak-thr` 0.45/0.4/0.35) changes no decision score (divider 0.819 -> 0.822/0.819/0.822; live 0.814 -> 0.812/0.811/0.813).
- **Fingerprint fallback fix** (`--fp-strict-sides`): <= 0.003 change; keep (correct). **2nd + 3rd lowest** (`--fp-extra`, 11 numbers): -0.002 to -0.009 everywhere; dropped.
- **No-music lesson weight** (`--nm-weight`): 0.25 -> simple-formula AP 0.768, 300 found, 98 edge, 79% caught, with fp 0.821; 0.1 -> 0.773, 312, 88, 71%, fp 0.824 (0.5: 0.770, 298, 106, 81%, fp 0.824). Trade-off, no gain.
- **Own projection + time layers + valve** (`--nm-branch proj --nm-detach`): 69% caught, fp 0.830 (valve on the head: 47%, 0.829).
- **Separate no-music model** (`--nm-only`, same design, only the no-music lesson): 81% caught (AUC 0.974); live network + its curve (`combo_lab --nm-from nm-only`) + fp: **0.832** (runs 0.820/0.836/0.838), best so far.
- **Updated proposal (needs the owner's yes):** (1) live network + separate no-music model + fingerprint + live formula with 7 numbers (0.832; costs a second network run per video); or (2) divider network at setting 0.45 + fingerprint (0.822; ~6 edge false marks instead of ~85).

## 16. Owner's question of 2026-12-08: a fair divider (results, nothing live)

The owner: the divider network should differ from the live one ONLY by the rule; it shouldn't carry the shared no-music lesson when a separate no-music model is better. Right: the divider was built in phase 1 with the shared output (its reading rule "a change only with music on both sides", `detector_train.song_change_probs`, needs a no-music curve) and never rebuilt. Two tests, means of 3 runs, `data/detector/phase3`, `phase2/combo_p5_*.json`, final formula = MLP BTLF, tile fingerprint, music-only, strict sides:
- **Re-read, no training** (`scripts/reread_divider.py` -> `div-readnm-s*`): the old divider curves read with the separate no-music model's curve.
- **Fair divider** (`detector_train.py --gap-policy divider --nm-from phase3/nm-only-sN`, no no-music output or lesson; queue `phase3/run_stage4.sh`, log `queue4.log`) -> `div-sepnm-s*`. Its no-music = the separate model (81%).

| | live (0.5) | old divider (0.5 / 0.45) | re-read (0.5 / 0.45) | fair divider (0.5 / 0.45 / 0.4) |
|---|---|---|---|---|
| changes found of 627 | 309 | 285 / 312 | 299 / 327 | **309 / 341 / 374** |
| marks | 647 | 520 / 616 | 567 / 667 | 576 / 676 / 800 |
| false at pause edges | 85 | 4 / 6 | 9 / 14 | 12 / 15 / 21 |
| precision | 0.48 | 0.55 / 0.51 | 0.53 / 0.49 | 0.54 / 0.50 / 0.47 |
| network alone (simple formula) | 0.784 | 0.755 | 0.756 | 0.761 |
| final formula + fingerprint | 0.814 (+ separate no-music: 0.832; at 0.45: **0.835**, at 0.4: 0.835) | 0.819 / 0.822 | 0.821 / 0.822 | 0.816 / 0.819 / 0.813 |

Conclusions: removing the shared lesson fixed the divider's marks (as many changes as live at 0.5 with 12 instead of 85 pause-edge false marks; at 0.45 more changes than live at 0.5 with similar marks) but NOT its decision score (0.816-0.819, = old divider; option 1 0.832-0.835, higher in every seed). Likely why (measured on seed 0): the live network marks 48% (mean of 3) of pause edges where a different song follows the pause (126 edges), which is evidence for "several songs"; the divider rule deliberately reads none of them (2%), and the fingerprint's across-pause numbers don't fully replace that. Spacing 3 s vs 1 s (`boundary_1s`): +1 to +4 changes, not the limit.

**Owner's follow-up checks (8 Dec, no training; page `experiments.html#round7`, `assets/experiments-page5.js`):**
- **Short pauses** (`scripts/pause_check.py` -> `phase3/pause_check.json`): 47 of 123 marked pauses are under 3 s (38 between different songs); nearly all pauses are in videos with short sections. The separate no-music model sees 3% / 39% / 50% of 0-1 / 1-2 / 2-3 s pauses (90%+ from 3 s): the no-music lesson drops the second around each hand-marked edge, so short pauses teach ~nothing. The divider's reading rule vetoed marks at them (26 of 38 changes across short pauses marked before reading, 17 after; live 24). Fix: read ignoring no-music stretches < 3 s (`reread_divider.py --src div-sepnm --name div-sepnm3 --min-pause 3`): 0.5 -> 322 found / 622 marks / 23 edge / 0.52 precision; decision 0.818 / 0.817 / 0.816 at 0.5/0.45/0.4 (unchanged). Fingerprint: slices from 1 s either side of a mark, marks sit inside the pause ~86-92%, so short pauses aren't mixed in. Untested idea: teach short pauses (no edge blur for short ones).
- **Spacing** 3/2/1.5/1 s (`phase3/spacing_sweep.json`): at most +3 changes; changes < 3 s apart found 16-18 of 78 at every spacing and setting. Not the limit.
- **13-s halves** (`scripts/fp_halves.py`, `fingerprint/halves13.json`): 175 pairs instead of 117; model 0.930 (tile 0.935) vs 0.940 (0.943) at 16 s; the 58 new pairs alone 0.91 (0.918); no-learning 0.77.
- **Proposal (page `#r7-proposal`, needs the owner's yes):** option 1 (live + separate no-music + fingerprint) 0.832 (0.835 at 0.45), higher than every divider version in every run; option 2 (fair divider, short pauses read as music, setting 0.5) 0.818 with 322 found / 23 edge false marks. Recommendation: option 1 (the decision drives auto-runs; pause-edge marks mostly stop mattering for Shazam once the no-music model replaces the gap model: probes skip no-music >= 5 s and ignore marks within 3 s of one). Untested: a final-formula input "pauses where a different song follows" (fingerprint) to recover what the divider rule throws away.

## 17. Owner's notes of 2026-12-08 (evening): plan (written first, owner: "don't run anything yet, just plan"; then "go"; status at the end)

1. **Prove the Shazam claim** (no training, no Shazam calls): `scripts/probe_sim.py`. For the 162 marked videos, held-out curves: marks (peaks at the setting) + no-music ranges -> `signals.plan_segments` + `signals.probe_starts` exactly as `pipeline.py` (10 s windows, attempt 0, then 1/2 as the app retries) -> judged against the hand marks: Shazam calls per video; windows mostly no-music (wasted); windows holding two songs (muddled); marked songs with at least one clean window (covered) / none (missed); calls from false marks at pause edges vs inside music. Setups: today (live marks + live gap model `find_gaps`, 5 s limit); option 1 (live marks + separate no-music model ranges, at its 2%-music point and at 0.5, limit 5 s and 3 s); option 2 (fair divider marks, short pauses as music, + the same ranges); no marks at all (fixed 30 s pieces) as the floor. Report every setup x every measure.
2. **Extra pause inputs in the final formula** (no training, `combo_lab.py`): note F already has "pauses with likeness under 0.5" (count) and the lowest likeness across pauses (pauses >= 3 s); so test the other pause evidence the divider rule drops: + G (pause inputs: inner changes, music starts/stops, pauses between music, timbre change across a pause, no-music share) and + N (no-music share, music-stretch count, longest stretch) on top of BTLF, i.e. BTLF, BTLFG, BTLFN, BTLFGN, for option 1 (p3-live --nm-from nm-only), p3-div-sepnm, p3-div-sepnm3; settings 0.5 (and 0.45 for the best); MLP + LR. Also a new F variant if useful: pauses counted from 1.5 s (after step 3).
3. **Teach short pauses** (training): the no-music lesson works in whole seconds (`prepare_nomusic`: `hand[ceil(a):floor(b)]`, then `tgt[int(e)-1:int(e)+1] = NaN` at each edge) -> a 1.5 s pause can get zero target seconds. Fix: targets at the network's own step (0.256 s) from the exact mark times; edge blur as a flag `--nm-edge-blur S` (variants 0.25 s and 0; today ~1-2 s). Check what else uses `nm_s`/`nm_t` (real-gap splicing, song ids, the divider's unmarked-singles mask) and keep those as they are unless the target change needs them. Separate no-music model (`--nm-only`) x 2 variants x 3 seeds = 6 runs (~2.5 h). Measure: no-music caught (overall, at 2% music flagged) and by pause length (`pause_check.py`), music wrongly flagged; then re-read the fair divider with it (and try the reading limit at 2 s / 1.5 s instead of 3 s), formulas for both options, and step 1 again.
4. **The 3 s numbers, explained to the owner (chat 8 Dec):** none came from label accuracy; they were defaults set with the first detector (November) and never measured until the spacing test: marks >= 3 s apart (`signals.peaks min_gap_s`), two different songs < 3 s apart = one change (`TOUCH_S`), no music < 3 s = a pause inside music (`GAP_MIN_S` / `MIN_GAP_S`: training rules, fingerprint pauses, formula pause inputs); Shazam skipping only >= 5 s (10 s windows). The 1 s edge blur was an assumption (2 Dec), wrong for the owner's marks (saved to 0.01 s, placed carefully; only 119 of 1,746 section edges on whole seconds). Possible later test (training): the training rules' 3 s pause limit at 2 / 1.5 s, once short pauses are learnable.
Order: 1 and 2 first (CPU, ~1 h), 3 as a training queue, then 1-2 again with the new no-music model. Page section + notebook + roadmap after.

**Status 2026-12-10 (the owner's laptop died 2026-12-08 ~15:51, mid step 3):**
- **Step 1 DONE** (`phase3/probe_sim.json`; settings and setups as above, 162 videos, 464 songs with >= 7 s, mean of 3), Shazam calls / mostly-no-music windows / two-song windows / songs found: today 2214 / 241 / 836 / 312; option 1 2065 / 106 / 840 / 310; option 1 without its pause-edge marks 2020 / 88 / 827 / 309 (pause-edge marks cost ~45 calls, 2%, no songs); option 2 2086 / 111 / 858 / 311; no marks 1680 / 79 / 646 / 285. Skip limit 3 s ~ same as 5 s. ~40% of calls are two-song windows (short sections in fast videos).
- **Step 2 DONE** (`phase2/combo_p6_pause_*.json`, MLP, mean of 3; set names follow block order, so BTLF+G = BTGLF): option 1 BTLF 0.832 / BTGLF 0.824 / BTNLF 0.830 / BTNGLF 0.824; fair divider 0.816 / 0.811 / 0.822 / 0.816; fair divider with short pauses as music 0.818 / 0.810 / 0.817 / 0.812. Talky singles flagged rise with G/N (option 1 0.139 -> 0.151-0.158). The pause inputs don't close the gap; F already carries "different song after a pause".
- **Step 3 INTERRUPTED:** `--nm-edge-pad` built (`detector_train.py`; 0.125 s and 0 instead of the blur), queue `phase3/run_stage5.sh`: 4 of 6 runs done (`nmo-pad012-s0/s10`, `nmo-pad0-s0/s10`), `nmo-pad012-s20` died at fold 4/5, `nmo-pad0-s20` not started, `score_stage5.sh` never ran. Resume with `bash data/detector/phase3/run_stage5.sh` on the GPU laptop (skips finished runs, then scores).
