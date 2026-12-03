# The detector work of 2026-12-01/02, in plain language

_Last updated: 2026-12-03. **The visual version is the guide page `docs/guide/experiments.html`** (map of the model per experiment, scoreboard, demos, dictionary); keep the two in step. Written for the owner, who asked (2026-12-02) for everything done in phases 0, 1 and 2 to be documented so it can be explained once it's settled. The technical record is `DETECTOR_ROADMAP.md` §6–§12 and decisions D33–D38; this is the readable version. Kept current as work continues._

## The starting point

The **detector** decides, from a video's audio (plus its caption), whether it probably holds **more than one song**. If it says yes, the app runs the expensive multi-song pipeline (Shazam probes etc.). It has two layers:

1. **The network** (`detector.onnx`): reads the sound and outputs, every quarter second, "is the song changing here?" (the *boundary head*), plus one overall "multi-song?" score for each minute of audio (the *clip head*).
2. **The verdict**: a small, simple formula (logistic regression) that combines the network's scores with a few hand-made signals (caption patterns like "Top 10", length, a no-training "novelty" measure) into the final yes/no.

How good it is gets measured on the **441 videos you labelled** (90 multi, 351 single), always on videos the model didn't learn from (*held out*). The main score is **AP** (average precision, 0 to 1): how well it ranks the real multis above the singles. It was about 0.72.

You sent notes and ideas on 2026-12-01: a no-music head, an MLP verdict, a caption text model, a "section divider" rule. They became a plan in phases.

## Phase 0: measure before changing anything (D33, D34)

No new network. Questions: would a bigger verdict help? Would reading the caption properly help?
- **Bigger verdicts (a small neural net, boosted trees): no.** Same or worse. The formula wasn't the limit.
- **Caption models:** a real sentence model (e5) reads captions much better than the hand-made rules (AP 0.625 vs 0.517 on its own), but adds only +0.007 to the verdict, because the audio already says most of it. Not shipped (it would add a big dependency to the app for almost nothing).
- **Found a real bug (B29):** 91 videos labelled on the page had been trained with *blank* captions, so the verdict learned "no caption = single". That had made the old numbers look better than they were, and was half of the "talk videos get flagged" problem.
- **Shipped (D34):** the verdict re-learned with the right captions, same network. Checked on the app's real scoring path before going live: videos flagged 15.2% → 13.1%, real multis caught the same. **This is live** (version `20261105-1749+20261201-2105`; it loads when you next start the app).

## Phase 1: retrain the network in different ways (D35)

Each idea became a switch on the training script, and each version was trained and compared on the same held-out videos (15 training runs, about 25 minutes each). The ideas:
- **Shorter, faster song pieces** in the made-up training clips (for fast edits): made things worse, didn't help fast changes. Dropped.
- **Real talk/silence spliced into the made-up clips:** a small step the right way.
- **"Inside" rule:** teach the network that music starting or stopping is *not* a song change. **Your "divider" rule:** mark every music edge, and count a song change only where there's music on both sides. Both nearly removed the false cuts at music edges (34 → about 6). Yours was slightly cleaner and steadier.
- **No-music head** (your idea): a third output, "is there music here?". Clearly better than the separate gap model the app uses now: it catches about 68% of no-music seconds vs 41%, at the same false-alarm rate. It held in every run.
- **Song-identity head** (my idea: a "fingerprint" per moment, to tell whether the music after a gap is the same song): it pulled the shared network away from the other heads and hurt them; on its own it was weak. Dropped in this form.

**The big lesson:** training the *same* recipe twice with different random seeds moved the score by up to 0.04 AP. So single runs mislead. The main recipes were re-run with 2–3 seeds and only the averages count. Averaged, **no recipe improved the verdict** (current 0.719, new ones 0.710–0.713). What held: the no-music head, and the cleaner cuts.

## Phase 2: let the verdict use the new head (D36)

The plan: use the divider + no-music network, and give the verdict new inputs from the no-music head (how much of the video is music, how many music stretches, where the song changes sit). Everything tested, all on phase 1's held-out scores (no new training needed):
- no-music inputs; the earlier D31 inputs fed from the new head; length-aware inputs; a tuned verdict; averaging 2–3 networks together.
- **All of it lands at AP 0.70–0.727 vs 0.723 today, within the noise.**

**Why**, from looking at the actual mistakes:
- **The talk problem is mostly gone already** (fixed by B29/D34): singles with talk are flagged 7.5% vs about 6% without. So the no-music inputs had nothing left to fix.
- **Length is the real problem:** 26% of 2–4 minute singles get flagged (vs 2–8% for shorter ones), and the few multis over 4 minutes all get missed. A long single nearly always has one moment that looks like a change, and there are only 41 labelled videos of that length to learn from.
- **Rare cases don't generalise:** a "30 songs" compilation with timestamps in its caption is unlike any other labelled video, so held out it scored 0.00.

**Decision:** nothing new goes live; the live verdict stays. The no-music head is the one real win. It's worth shipping once something uses it (letting smart Shazam skip no-music parts better than the gap model does), and that's its own small project.

**What would actually improve the detector: more labels**, especially long videos (2–4 min) of both kinds, long multis, and song-section marks (those feed every part of training).

## After phase 2: your bigger-network ideas (roadmap §10)

You suggested giving the network more room: more numbers per moment (96 → 160), extra layers between the pooling stages, two projection steps. Tested as averages over 3 seeds, like everything else:
- **2× wider (160 numbers per moment):** AP 0.724 vs 0.719. Level, within the noise (its three runs scored 0.732, 0.733 and 0.708). Finds a few more song changes.
- **All three ideas together (2.6× bigger):** AP 0.713, slightly worse, and it flags more talky singles. A bigger network learns the made-up training clips better, which doesn't carry over to real videos.

So **size isn't the limit either.** Every direction tried across phases 0–2 and this one (bigger verdict, caption model, new heads, new rules, new inputs, ensembles, bigger network) ends at about the same score. That's strong evidence the detector is limited by how many real labelled videos it has, which was your hunch. The wider network costs nothing measurable, so it's a reasonable default for the next real retrain, once more labels are in.

## Trying things together (roadmap §11, D38)

You read the guide page and pointed out that every idea had been tried alone, mostly with the simple verdict formula, and that some recipes had only one or two seeds. So: the missing seeds (v2 holds up at 0.732 over 3 seeds, the best network recipe; the divider is 0.707), and a grid of every verdict formula (simple, MLP, trees) × every mix of extra clues (each minute's score, the caption sentence model, music share, the gap model's pause clues, length) on every network.

- **You were right.** The MLP, the caption sentence model and the length clues each did nothing alone; together they gave 0.738 vs 0.720. **That's live since 2026-12-02 (D38):** same network, new verdict; on the app's own data, single-song videos flagged 7.9% → 5.6%.
- Adding *everything* is worse (0.721): past two or three good clues, more clues add noise. Trees are always last.
- The shelf items trained together (divider + no-music head + width 160) are worse (0.699), but the divider network catches up (0.733–0.736) once its verdict reads the music share.
- On the v2 network the MLP reaches 0.757.

## Your ideas while labelling (roadmap §12)

1. **Link source as a verdict input:** no gain (0.737 vs 0.738). YouTube videos are multi-song as often as reels in your labels, and length already says what the source would.
2. **The detector's curves on the labelling page:** done, a checkbox under the timeline.
3. **Longer context (6 time layers, ±32 s):** 0.736 (v2: 0.732), MLP 0.760. Small gain.
4. **Fingerprint with its own branch** (own time layers frozen, trained together, own projection): no better at telling "two halves of one song" from "two different songs" (0.61–0.71 vs 0.69 shared), and it lowers the verdict whenever it's used. The last step in your order is a separate model.
5. **Your marked sections as training pieces:** 0.735, MLP 0.752, the steadiest recipe. Small gain.

**3 + 5 together stack: 0.748 with the simple formula, 0.770 with the MLP**, the best of everything tried (live recipe: 0.738). Adding the no-music head on top makes it worse (0.761). **Candidate for the next real model: v2 + longer context + your sections, with the MLP verdict.** It needs a full retrain and a check on the app's own path before going live; your call.

## Where it ends up

- **Live:** the original network + the MLP verdict over the 16 clues, the caption sentence model and length (D38).
- **Next real model (your call):** v2 + longer context + your marked sections, MLP verdict (0.770 held out vs 0.738).
- **Ready for later:** the no-music head (better than the gap model; ship it together with smarter Shazam skipping), the divider rule (cleaner cuts).
- **What would move the detector further:** more labels, especially 2–4 minute videos of both kinds, long multis, and song-section marks (they now feed training directly as pieces, too).
