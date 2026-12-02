# NEXT_SESSION

_The live working state. READ THIS FIRST every session. Keep it short and current — update it whenever you finish or start something._
_Last updated: 2026-12-02._

---

## Where things stand right now

The app is **stable and in daily use**, running windowless on detector model `20261105-1749+20261201-2105` (same network, verdict retrained with real text 2026-12-01, D34) and gap model `gaps-20261105-1753`. Everything is committed (Claude commits as it goes; the owner pushes). Secrets and `/data/` are gitignored. The owner's way into the whole system is the guide at `/guide/` (`docs/guide/`).

**Waiting on the owner (2026-12-01):** they sent notes/questions on the model pages and three model ideas (no-music head after the TCN, MLP verdict, caption text model). Claude answered them and wrote a phased plan in **`docs/DETECTOR_ROADMAP.md`** (measured facts, Scam_Detect reference comparison, phases 0–2, targets). It supersedes "step 2" below (folded into phase 1). **Owner's answers (same day):** phase 0 first (no GPU training: verdict LR vs MLP, caption text model, better report), `sentence-transformers` into `.venv-train` OK, weak text labels OK. Identity head: yes; both gap label rules run as phase 1 variants. **Phase 0 DONE 2026-12-01** (roadmap §6, D33): verdict stays LR (MLP/trees/chunks/D31 don't help), e5 caption model best alone (AP 0.625 vs 0.517) but +0.007 in the verdict, so not shipped; found and fixed B29 (91 labelled videos trained on blank text), which made the old numbers look better than they were (honest baseline AP 0.723, singles with talk 6.5%). **Owner said yes to both (2026-12-01, fourth message).** (1) **DONE, live:** verdict retrained with real text (D34), checked on the real serving path first (`scripts/verdict_replay.py`: single-song videos flagged 10.0% -> 8.3%, 2+ songs unchanged 78.8%); backup of the old model in `data/detector/model-backup-20261105-1749/`. The owner had stopped the app (17:10, Setup button); Claude briefly started it and stopped it again the same way, so it loads the new verdict and `_drop_run_video` on the owner's next start. (2) **DONE 2026-12-02, nothing live:** phase 1 ablation, 15 runs in `data/detector/phase1/` (frozen labels `labels.db`; compare with `scripts/phase1_compare.py --runs ...`). Results roadmap §7, conclusions §8, **D35**: single runs swing ~0.04 AP by seed, so only recipe means count; no recipe beats base on the verdict (0.719); robust: the no-music head beats the gap model (~68% vs 41% caught) and the inside/divider gap policies cut music-edge false peaks 34 -> ~6. Dropped: short/rapid pieces, identity head, crop labels. **Phase 2 DONE 2026-12-02 (owner: "go with your recommendation, do what you think is best, document everything"), nothing live:** roadmap §9, **D36**, `scripts/phase2_lab.py`. No verdict input/model change beats the live 0.723 AP (no-music inputs, length-aware inputs, ensembles, tuned LR); the verdict is data-limited. Real remaining error = length (2-4 min singles flagged 26%, multis > 4 min missed), not talk. The no-music head ships later together with a use for it (smart-Shazam gap skipping). **Capacity experiments DONE** (owner's ideas, roadmap §10): width 160 = level (0.724 ± 0.014 vs 0.719), width 160 + `--enc-extra` + `--proj2 256` slightly worse (0.713); size isn't the limit, labels are. Nothing live. Detector work is settled until more labels come in. **Owner wants a full plain-language explanation of phases 0-2 when it's settled:** keep `docs/DETECTOR_WORK_EXPLAINED.md` current and explain from it. New `detector_train.py` flags: `--db`, `--pieces`, `--clean-sources`, `--real-gaps`, `--gap-policy`, `--nomusic-head`, `--identity-head`, `--id-weight`, `--id-detach`, `--crop-labels`, `--width`, `--seed-offset`, `--enc-extra`, `--proj2`. Also done: run videos deleted when a run ends (`_drop_run_video`), 1.37 GB of old ones removed.

No task is mid-flight. In the background the screener keeps scoring videos (older-model scores first, then ~2,400 unscored at one per 30 s of uptime), and auto-runs the pipeline on flagged ones, capped at 10 per 24 h.

## Most recent completed work (for continuity)

- **2026-11-21:** built the **system guide** (`docs/guide/`, `/guide/`, D32) at the owner's request: 20 interactive pages covering the whole app and the detector, generated data via `scripts/build_guide_data.py`, glossary, search. Verified: all pages load with no console errors, 0 broken internal links, no sideways scroll at 375 px, picker simulator matches the app (max diff 1.6e-8). **Keep it current** (CLAUDE.md protocol; checklist in `docs/guide/DESIGN.md` §4). Small side changes: `detector_train.py` writes `oof_scores.json`; `gap_train.py` records all tried thresholds; 📖 Guide in the menu. Step 2 of the detector work (A+B3+metric, see `training.html` notebook) is on hold by the owner's choice.
- **2026-11-20:** tried the user's idea of giving the verdict the music/no-music context (D31: changes sorted into inside-music / music starts / music stops, gaps between music, same-song-across-gap, no-music share; held-out gap scores). It made things slightly worse (AUC 0.845 -> 0.835, singles with talk still 14% flagged) across 5 splits and 7 variants, so it's OFF (`--stack plain` default); nothing live changed. Kept: `detector_train.py --from-oof DIR` (verdict experiments in minutes from a run's `oof.npz`; `data/detector/staging-d31/` has one, valid until labels change), `--reuse-net`, per-group report; `gap_train.held_out()` refactor. Gap trainer now has 64 marked videos (31 with gaps, 571 s) vs 53 in the live gap model: worth a retrain from /train.
- **2026-11-16:** labelling "⏭ Skip for now" (task `multisong_skip` rows; back after `label_skip_after` more labels; the old "Not sure" is now "Can't tell (don't show again)"). S/C keys: only real text boxes block them; player/dropdowns drop focus after use. Review multi header: "N detected + M you added". Wrote `docs/DETECTOR_EXPLAINED.md` (full model walkthrough + gap-edge fix options A–E, recommended A+B3+metric; awaiting the user's call).
- **2026-11-15:** labelling page: Do-later button (JSON, keeps unsaved marks) and S/C keys work while the audio player has focus (capture-phase listener). Rejected: "Restore & review" opens the item at once. Dashboard: items added / songs added / playlist adds (the old "added" was per song-playlist pair).
- **2026-11-03:** song labelling: "Start from the orange lines" now matches them (it used Shazam's matches before); split/merge/joint-edge editing. Dashboard **age slider** (D30) with live odds preview + Apply; Explore **first-sent date range** + **sort**. Item dates come from `app/item_dates.py`. The user now lets Claude commit as it goes (never push).

- **Review & Explore notes:** add the source YouTube video itself (replace / alongside / into a slot); success/fail feedback with real reasons; "Adding 2 of 5" overlay (D27); Explore state filter defaulting to "to review", and review links on `needs_manual` rows; multi-song: confusing confirm tick gone, Discard hides the other controls; "already liked" check (D23); multi-song search got Like, stop-on-re-search and instant "← back to results" (also in single).
- **Multi-song detector** (D25, `docs/MULTISONG_DETECTOR.md`): `app/multisong/detector/`, `/train` page, screener daemon, smart Shazam default with exhaustive as setting + fallback (D26), runs keep a live detection and only add (D24).
- **The first real automatic runs went wrong, and were fixed** (B24, B27): 4 items got junk songs (chance Shazam matches + an album title). Added an evidence guard for automatic runs, removed the 12 songs after a dry run, and found and fixed a training/serving text mismatch that made most YouTube videos look multi-song.
- **No-music gaps + song-section labelling** (D28, D29): `/train/multisong` now marks where each song plays; cuts, gaps and the verdict come from that. `detector/gaps.py`, `scripts/gap_train.py`, smart Shazam skipping (`ms_gap_skip`). Gap model live since 2026-11-05 (`gaps-20261105-1753`, trained on 53 marked videos).
- **Other real bugs fixed:** B20 Shazam had no timeouts; B21 YouTube downloads 403 without a JS runtime; B22 "Back to rejected" deleted records of real adds; B23 event-loop block, quote truncation, partial-add duplicates.

## The open threads

1. **Detector length bias** (not fixed, see `docs/MULTISONG_DETECTOR.md` §3): long single songs get flagged more (32% at 2–4 min vs 1.6% under 30 s). Costs a wasted pipeline run, no bad data, since the guard holds them back. Best next step: label on `/train/multisong`, especially long YouTube videos, then retrain.
2. **Watch the guard on new automatic runs.** The 10% floor rests on 47 replayed videos + 12 real runs. Check `/multisong` after some have run: a real compilation held back shows "Find all songs anyway" in review. Tune `ms_auto_min_hit_rate` in Setup if needed.
3. **Gap model: retrain with the newer labels.** Live model learned from 53 marked videos (catches 32% of no-music seconds, flags 1.4% of music); 64 are marked now, so press Retrain gaps on `/train` (it only goes live if it passes its safety limits). Then re-check the automatic-run guard on real runs, because skipped windows raise the hit rate it reads. Much of the Shazam waste is probably music Shazam doesn't know, which skipping gaps can't fix (D28).
4. **Multi-song detection accuracy.** The pipeline + debug screen are trustworthy; extraction quality on hard cases (grids, fast cuts, garbled OCR) needs tuning. **The user drives this: they run it, inspect the debug screen, and say what to adjust.** Do NOT tune it unprompted. Benchmarks: reel `DYV32HliacW` (5-song timeline) and `DSKkQ4-Acvm` (grid). Needs `anthropic_key.txt` for the API path. The guard deliberately doesn't change pipeline output (D24).

5. **Music↔silence edges look like cuts to the detector** (checked 2026-11-15, not fixed, user to decide; options in `docs/DETECTOR_EXPLAINED.md` §8). On the hand-marked videos, the boundary probability at a gap edge that isn't a song change averages 0.44 (13 of 35 above 0.5), against 0.06 median mid-song and 0.66 median at real cuts; 13 of the 72 false cut peaks sit on gap edges. Why: synthetic training never shows music→nothing as a non-cut, and `sections_to_labels` puts a cut on BOTH gap edges for song A–gap–B. **2026-11-20: a verdict-only fix was tried and failed (D31); the worst singles are mostly-talk videos where the network's clip head and peaks both go near 1, so the fix must be in network training.** Fix ideas: splice real no-music stretches (from marked gaps) into synthetic negatives; label A–gap–B as one cut mid-gap or leave the gap unweighted. Only affects screening/auto-run triggers and Shazam probe spots; the actual songs still come from Shazam. **The planned fix is "step 2" (A real no-music spliced into synthetic clips + B3 grading + a gap-edge metric), written up in the guide's `training.html` notebook; ON HOLD by the owner's choice (2026-11-21).**

## Priorities / candidate next steps (when the user asks)

1. Labelling + retrain (above), and multi-song accuracy tuning (user-driven).
2. Auto-add high-confidence mode + revert UI (schema ready).
3. Rabbit-hole exploration mode.
4. Suggestion-learning refinement.
5. Maybe: publish the Google OAuth app to kill the ~7-day token expiry.

## Things to be careful about (live landmines)

- **Never fake a side-effect as done** before the external system confirms (adds → real YT success only). See D10.
- **Never run two resolution passes at once** and never create songs for a link that already has some. See D9.
- **`connection_health()` is truth**, not `is_configured()`/`is_ready()` (those only check a file exists).
- **`autoflush=False`** — flush before queries that must see pending rows; don't trust stale ORM relationships. See B14.
- **Commit per item** in any loop doing slow IO under the DB write lock.
- **Decisions live on `SongPlaylist`, not `Song.status`.** B22 was this again.
- **Don't generalize the single vs multi review UI.** See D16.
- **Anything writing to real data unasked needs a harder evidence bar than something the user requested** (B24). User-started runs are never held back; automatic ones are.
- **Training and serving must share code**, not matching constants (B26, B27). Held-out metrics can't see a mismatch: after any model or feature change, run the real serving path on real outcomes.
- **Stop the server before touching `.venv`,** and keep upgrades narrow (B25). The server runs from `.venv`; torch lives only in `.venv-train`. Restart after Python changes. To test the launcher, use `Start-Process` on the .bat, NOT `cmd /c "spaced name"`.
- **The app runs windowless**: `run_server.py` gives every subprocess `CREATE_NO_WINDOW` (B28). Running the app another way (e.g. `uvicorn` directly) brings the flashing windows back.
- **Shazam rate-limits by IP** (~100 requests in 8 minutes) and fails silently without a timeout (B20). Any bulk Shazam job needs a gap, and it competes with the screener's runs for the same limit.
- **YouTube downloads need Node + `yt-dlp-ejs`** or they 403 while metadata still works (B21). Merge `config.YTDLP_YOUTUBE_OPTS` into any new YouTube yt-dlp call.
- The Data API token expires ~weekly — if playlist ops fail with `invalid_grant`, reconnect in Setup (in-app).
- `data/detector/features/` grows with the screener (could reach about 600 MB). Safe to delete; the screener would have to re-download to re-score.

## Handy commands

- Start/open: double-click `Start Music Backlog Adder.bat`. Stop: Setup → 🛑 Stop the app.
- DB browser: `Open DB Studio.bat` (or `npx drizzle-kit studio`).
- Restart for testing (PowerShell): stop pythonw/python, then `Start-Process "<root>\.venv\Scripts\pythonw.exe" -ArgumentList 'run_server.py' -WorkingDirectory "<root>\"`. First request after start can be a slow cold hit — allow ~10-15s.
- Logs: `data/app.log` (`/logs`), `data/server.log`.
- Retrain to staging: `.venv-train/Scripts/python.exe scripts/detector_train.py --out <dir>` (~1 h; the live model's run took 62 min, ~50 min with `--no-final`), then compare before copying into `data/detector/model/`.
