"""Verdict combinations (owner's notes, 2026-12-02): phase 0/2 tried each extra input on its own,
mostly with LR only. Here every final formula meets every combination of the extra input sets,
because an MLP or trees may only pay off when given more to work with. No GPU, uses each
phase 1 run's held-out network scores:

    .venv-train/Scripts/python.exe scripts/combo_lab.py [--runs base,noise,...] [--jobs 12]

Blocks on top of the live 16 inputs (B):
  C  every minute's clip score (decay-weighted mean, mean, log count)        (phase 0 "chunks")
  T  the caption sentence model's held-out score (e5 + rules + weak labels)   (phase 0 "text")
  N  no-music share, music-stretch count, longest stretch's share             (phase 2 "nm")
     from the network's no-music head when it has one, else the gap model (held out)
  G  the D31 pause inputs, fed by the same no-music track                     (phase 0/2 "gap")
  L  length: log duration, 2nd and 3rd strongest peak, strong peaks per minute (phase 2 "length")
  F  the separate fingerprint model's held-out comparisons (2026-12-04, --fp): how unalike the
     video's moments get, and the music either side of each predicted song change and each pause
Models: LR as live, MLP (1 hidden layer, tuned), boosted trees (tuned). 5 x 5 splits each,
the same splits for every row, so rows compare paired. Results are averaged over a recipe's
seeds. Writes data/detector/phase2/combo.json.
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")  # trees run one per worker; workers run in parallel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from joblib import Parallel, delayed  # noqa: E402
from sklearn.metrics import average_precision_score, roc_auc_score  # noqa: E402

from scripts import detector_report as dr, detector_train as dt, gap_train, verdict_lab as vl  # noqa: E402
from scripts.phase2_lab import nm_basic  # noqa: E402
from app.multisong.detector import gaps, signals  # noqa: E402

P1 = ROOT / "data" / "detector" / "phase1"
OUT = ROOT / "data" / "detector" / "phase2"
RECIPES = {"base": ["base", "noise", "base-seed3"], "divider": ["v4d-divider", "v4d-seed2", "v4d-seed3"],
           "divider+w160": ["v4dw-s0", "v4dw-s10", "v4dw-s20"], "v2": ["v2-gaps", "v2-seed2", "v2-seed3"],
           "v2+w160": ["v2w-s0", "v2w-s10", "v2w-s20"], "v2+nomusic": ["v2n-s0", "v2n-s10", "v2n-s20"],
           "v2+ctx6": ["v2c6-s0", "v2c6-s10", "v2c6-s20"], "v2+sections": ["v2s-s0", "v2s-s10", "v2s-s20"],
           "divider+id-tcn": ["v6t-s0", "v6t-s10", "v6t-s20"], "divider+id-tcn-joint": ["v6tj-s0", "v6tj-s10", "v6tj-s20"],
           "v2+ctx6+sections": ["v2cs-s0", "v2cs-s10", "v2cs-s20"],
           "v2+ctx6+sections+nomusic": ["v2csn-s0", "v2csn-s10", "v2csn-s20"],
           "divider+id-proj": ["v6p-s0", "v6p-s10", "v6p-s20"],
           "v2+ctx6+sections+divider": ["v2csd-s0", "v2csd-s10", "v2csd-s20"],
           "divider+id-proj-joint": ["v6pj-s0", "v6pj-s10", "v6pj-s20"],
           # Every earlier run too (2026-12-03 night), so every score on the guide page comes from one
           # procedure (5-fold x 3 re-splits) instead of two (this and phase1_compare's 5 x 5).
           "short-pieces": ["v1-short"], "rapid-only": ["v1b-rapid"], "inside": ["v3-inside"],
           "inside+nomusic": ["v4-nomusic", "v4-seed2", "v4-seed3"], "inside+id": ["v5-identity"],
           "inside+id05": ["v5a-id05"], "inside+crop": ["v5b-crop"], "inside+id-detach": ["v5c-detach"],
           "divider+id": ["v6-divider"], "divider+id05": ["v6a-divider-id05"],
           "w160": ["cap-w160-s0", "cap-w160-s10", "cap-w160-s20"], "big": ["cap-big-s0", "cap-big-s10", "cap-big-s20"],
           # Phase 3 (2026-12-04, data/detector/phase3, 525 labels; use --dir and --text): on top of the live recipe.
           "p3-live": ["live-s0", "live-s10", "live-s20"], "p3-div": ["div-s0", "div-s10", "div-s20"],
           "p3-ins": ["ins-s0", "ins-s10", "ins-s20"], "p3-nm": ["nm-s0", "nm-s10", "nm-s20"]}
# Phase 3 split-branch runs (no-music head's own branch): p3-<rule>-<branch>[-valve] -> runs <prefix>-s0/10/20
for _rule in ("div", "ins", "nm"):
    for _br in ("tcn", "proj", "head"):
        for _v in ("", "-valve"):
            if _br == "head" and not _v:
                continue
            _n = f"{_rule}-{_br}{_v}"
            RECIPES[f"p3-{_n}"] = [f"{_n}-s0", f"{_n}-s10", f"{_n}-s20"]
for _n in ("nm-w25", "nm-w10",  # stage 3 (2026-12-07): a lighter no-music lesson
           # stage 4 (2026-12-08, owner): the divider read with the separate no-music model, re-read
           # (no training) and trained fair (divider rule only, no no-music lesson)
           "div-readnm", "div-sepnm", "div-sepnm3",
           # stage 5: re-read with the short-pause no-music models (edge allowance 0.125 / 0 s; m15 = pauses from 1.5 s)
           "div-sep-p012", "div-sep-p0", "div-sep-p012-m15", "div-sep-p0-m15"):
    RECIPES[f"p3-{_n}"] = [f"{_n}-s0", f"{_n}-s10", f"{_n}-s20"]
MODELS = ["LR as live (C=1)", "MLP (1 hidden layer)", "boosted trees"]
BLOCKS = "CTNGLKF"
FP_MUSIC_ONLY = False  # --fp-music-only
# Owner's notes 2026-12-07: also the 2nd and 3rd lowest likeness at changes and across pauses (missing = 1),
# a fallback that never reaches across the change, and the mark setting (threshold) as a choice.
FP_EXTRA = False         # --fp-extra
FP_STRICT_SIDES = False  # --fp-strict-sides
PEAK_THR = 0.5           # --peak-thr
NM_FROM = None  # --nm-from
FP: dict = {}  # --fp: {link_id: (fingerprints per window, window centres)}, "win_s"
KINDS = ("yt_video", "yt_shorts", "ig_post")  # K: where the link came from (an IG reel = all zeros)


def link_kinds(ids: list[int]) -> np.ndarray:
    """Owner's idea (2026-12-03): tell the verdict the link's source, one column per non-reel kind."""
    import sqlite3
    db = sqlite3.connect(f"file:{dt.DB}?mode=ro", uri=True)
    kind = dict(db.execute("select id, kind from links"))
    db.close()
    return np.array([[float(kind.get(i) == k) for k in KINDS] for i in ids])


def gap_model_tracks(real: list[dict]) -> list[np.ndarray]:
    """Per-second no-music chance from the gap model, held out where it learned (as gap_feature_rows)."""
    labels, clips, with_gaps, marked, hits, weak = gap_train.load_data(dt.DB, dt.BASE / "features")
    held = gap_train.held_out(labels, clips, with_gaps, hits, weak) if (
        len(with_gaps) >= gaps.GAP_MIN_VIDEOS and marked >= gaps.GAP_MIN_SECONDS) else {}
    live = gaps.model_info()
    out = []
    for c in real:
        q = held.get(c["id"])
        if q is None and live:
            q = gaps.smoothed_probs(gaps.second_features(c["mel"]), live)
        out.append(gaps.no_music_track(c["mel"], q))
    return out


def load_fp(path: Path) -> None:
    z = np.load(path, allow_pickle=True)
    for i, e, c in zip(z["ids"], z["emb"], z["centres"]):
        FP[int(i)] = (np.asarray(e, dtype=np.float32), np.asarray(c, dtype=float))
    res = path.parent / "results.json"
    FP["win_s"] = json.loads(res.read_text(encoding="utf-8")).get("window_s", 6.0) if res.exists() else 6.0
    print(f"fingerprints for {len(FP) - 1} videos ({FP['win_s']} s windows) from {path}", flush=True)


def fp_features(lid: int, probs: np.ndarray, nm_sec: np.ndarray, dur: float) -> list[float]:
    """7 numbers from the separate fingerprint model (1 = alike, low = a different song):
    whole video: 5th and 25th percentile of the likeness of moments 8+ s apart, share of such pairs
    under 0.5; at predicted song changes (peaks >= 0.5): lowest likeness of the 11 s either side,
    how many under 0.5; across pauses (no-music >= 3 s with music both sides): the same two."""
    emb, cen = FP[lid]
    half = FP["win_s"] / 2
    if FP_MUSIC_ONLY:
        # Only windows that are mostly music: talk sounds unlike any song, so comparing it would
        # look like a second song (talky singles were flagged more, 2026-12-04).
        nm = np.asarray(nm_sec, dtype=float)
        keep = np.array([nm[int(max(0, t - half)):int(t + half) + 1].mean() < signals.GAP_P if nm.size else True
                         for t in cen])
        if keep.sum() >= 2:
            emb, cen = emb[keep], cen[keep]

    def stretch(a: float, b: float, lo: float = -np.inf, hi: float = np.inf):
        inside = (cen - half >= a - 0.5) & (cen + half <= b + 0.5)
        if not inside.any():
            if b - a < 2.0:
                return None
            # No slice fits (near the video's start or end): the nearest one. With --fp-strict-sides it must
            # stay on its side of the change [lo, hi], or a slice holding both songs would be compared.
            ok = (cen - half >= lo - 0.5) & (cen + half <= hi + 0.5) if FP_STRICT_SIDES else np.ones(len(cen), bool)
            if not ok.any():
                return None
            idx = np.flatnonzero(ok)
            inside = np.zeros(len(cen), dtype=bool)
            inside[idx[int(np.argmin(np.abs(cen[idx] - (a + b) / 2)))]] = True
        m = emb[inside].mean(0)
        return m / (np.linalg.norm(m) + 1e-9)

    def sim(x, y):
        return None if x is None or y is None else float(x @ y)

    sub = np.arange(0, len(cen), 2)
    e, c = emb[sub], cen[sub]
    far = np.abs(c[:, None] - c[None, :]) >= 8
    s = (e @ e.T)[np.triu(far, 1)]
    whole = [float(np.percentile(s, 5)), float(np.percentile(s, 25)), float((s < 0.5).mean())] if s.size else [1.0, 1.0, 0.0]
    cuts = [sim(stretch(t - 12, t - 1, hi=t), stretch(t + 1, t + 12, lo=t)) for t in dt.peaks(probs, PEAK_THR)]
    cuts = [x for x in cuts if x is not None]
    n = int(min(nm_sec.size, dur))
    spans = signals.ranges_from(~(nm_sec[:n] < signals.GAP_P), signals.GAP_MIN_S)
    pauses = [sim(stretch(max(0, a - 12), a, hi=a), stretch(b, min(dur, b + 12), lo=b))
              for a, b in spans if a >= 3 and b <= dur - 3]
    pauses = [x for x in pauses if x is not None]
    out = whole + [min(cuts, default=1.0), float(sum(x < 0.5 for x in cuts)),
                   min(pauses, default=1.0), float(sum(x < 0.5 for x in pauses))]
    if FP_EXTRA:
        low3 = lambda v: (sorted(v) + [1.0, 1.0, 1.0])[1:3]  # 2nd and 3rd lowest, 1 (= alike) when missing
        out += low3(cuts) + low3(pauses)
    return out


def blocks_for(run: str, real, y, nov, cap, text, gm_tracks, kinds) -> dict:
    cache = np.load(P1 / run / "oof.npz", allow_pickle=True)
    assert [int(i) for i in cache["ids"]] == [c["id"] for c in real] and list(cache["y"]) == list(y)
    probs = list(cache["probs"])
    nmc = cache
    if NM_FROM:  # the no-music track from a separate no-music model trained with the same seed
        nmc = np.load(P1 / f"{NM_FROM}-s{run.rsplit('-s', 1)[1]}" / "oof.npz", allow_pickle=True)
        assert [int(i) for i in nmc["ids"]] == [c["id"] for c in real]
    has_nm = "nm" in nmc.files and nmc["nm"][0] is not None
    nm_sec = ([gaps.no_music_track(c["mel"], dr.per_second(np.asarray(nmc["nm"][i], dtype=float), dt.STEP_S))
               for i, c in enumerate(real)] if has_nm else gm_tracks)
    b = {"B": np.array([signals.stack_features(cache["clip"][i], cache["nor"][i], len(dt.peaks(probs[i], PEAK_THR)),
                                               list(nov[i]), list(cap[i])) for i in range(len(real))]),
         "T": text,
         "N": np.array([nm_basic(s) for s in nm_sec]),
         "G": np.array([signals.gap_features(probs[i], dt.STEP_S, nm_sec[i], c["mel"], PEAK_THR) for i, c in enumerate(real)]),
         "L": np.array([signals.length_features(probs[i], dt.STEP_S, c["mel"].shape[0] * dt.FRAME_S) for i, c in enumerate(real)]),
         "K": kinds}
    if FP:
        b["F"] = np.array([fp_features(c["id"], probs[i], nm_sec[i], c["mel"].shape[0] * dt.FRAME_S)
                           for i, c in enumerate(real)])
    if "chunks" in cache.files and cache["chunks"][0] is not None:
        b["C"] = np.array([vl.chunk_features(ch) for ch in cache["chunks"]])
    return b


def one(run: str, combo: str, model: str, X: np.ndarray, y: np.ndarray, repeats: int, groups: dict):
    outs = vl.repeated_oof(vl.models()[model], X, y, repeats)
    ap = [float(average_precision_score(y, o)) for o in outs]
    auc = [float(roc_auc_score(y, o)) for o in outs]
    fl = vl.flagged_by_group(y, np.mean(outs, axis=0), groups)
    return run, combo, model, ap, auc, fl


def load_all(text_file: Path | None = None):
    """Everything the formula labs share: the frozen labelled videos, their fixed inputs, the caption
    model's held-out score (phase 0's best unless `text_file` = {"ids", "logit"} from another caption
    formula), the gap model's no-music tracks, link kinds and the report groups."""
    dt.DB = P1 / "labels.db"
    clips = dt.load_clips()
    pos, neg, _ = dt.split_labelled(clips)
    real = pos + neg
    ids = [c["id"] for c in real]
    y = np.array([int(c["label"] == "multi") for c in real])
    nov = np.array([signals.novelty_features(c["mel"]) for c in real])
    cap = np.array([signals.caption_features(signals.video_text(c["title"], c["caption"])) for c in real])
    if text_file is not None:
        tx = json.loads(Path(text_file).read_text(encoding="utf-8"))
        pos_of = {i: k for k, i in enumerate(tx["ids"])}
        assert all(i in pos_of for i in ids), f"{text_file} scores other videos"
        text = np.array([[tx["logit"][pos_of[i]]] for i in ids])
        tname = Path(text_file).stem
    else:
        tx = json.loads((ROOT / "data/detector/text_lab/oof_text.json").read_text(encoding="utf-8"))
        res = json.loads((ROOT / "data/detector/text_lab/results.json").read_text(encoding="utf-8"))["results"]
        tname = max(res, key=lambda k: res[k]["ap"])
        pos_of = {i: k for k, i in enumerate(tx["ids"])}
        assert all(i in pos_of for i in ids), "text scores are for other videos: rerun caption_lab.py"
        text = np.array([[signals.logit(tx["scores"][tname][pos_of[i]])] for i in ids])
    print(f"{len(real)} videos ({int(y.sum())} multi); caption model '{tname}'", flush=True)
    gm = gap_model_tracks(real)
    kinds = link_kinds(ids)
    dur = np.array([c["mel"].shape[0] * dt.FRAME_S for c in real])
    talk = np.array([float((t >= signals.GAP_P).mean()) > 0.05 for t in gm])
    groups = {"singles with talk": (y == 0) & talk, "singles 2-4 min": (y == 0) & (dur >= 120) & (dur < 240),
              "multis 2-4 min": (y == 1) & (dur >= 120) & (dur < 240)}
    return real, y, nov, cap, text, tname, gm, kinds, groups


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--recipes", default=",".join(RECIPES))
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--max-blocks", type=int, default=5)
    ap.add_argument("--only", default="", help="confirm just these input sets, e.g. B,BT,BTL (default: every subset)")
    ap.add_argument("--models", default="", help="comma list of lr,mlp,trees (default: all)")
    ap.add_argument("--out", default="combo.json")
    ap.add_argument("--dir", default=None, help="the runs' folder (default data/detector/phase1); its labels.db is used")
    ap.add_argument("--text", default=None, help="caption scores {ids, logit} covering its labels (e.g. data/detector/caption/oof.json)")
    ap.add_argument("--fp", default=None, help="the separate fingerprint model's oof.npz: adds input set F")
    ap.add_argument("--fp-music-only", action="store_true", help="F compares only windows that are mostly music")
    ap.add_argument("--fp-extra", action="store_true", help="F also gets the 2nd and 3rd lowest at changes and pauses")
    ap.add_argument("--fp-strict-sides", action="store_true", help="F's fallback slice never reaches across the change")
    ap.add_argument("--peak-thr", type=float, default=0.5, help="the mark setting: peaks above this count as changes")
    ap.add_argument("--nm-from", default=None, help="take the no-music track from these runs' folder prefix "
                    "(e.g. nm-only: run X-sN reads nm-only-sN/oof.npz), for a separate no-music model")
    args = ap.parse_args()
    ap_fp_music = args.fp_music_only
    global FP_EXTRA, FP_STRICT_SIDES, PEAK_THR, NM_FROM
    FP_EXTRA, FP_STRICT_SIDES, PEAK_THR, NM_FROM = args.fp_extra, args.fp_strict_sides, args.peak_thr, args.nm_from
    if args.fp:
        load_fp(Path(args.fp))
        global FP_MUSIC_ONLY
        FP_MUSIC_ONLY = ap_fp_music
    global P1
    if args.dir:
        P1 = Path(args.dir)
    only = set(filter(None, args.only.split(",")))
    if only:
        only.add("B")  # the live inputs: every row is paired against them
    short = {"lr": MODELS[0], "mlp": MODELS[1], "trees": MODELS[2]}
    use_models = [short[m] for m in args.models.split(",") if m] or MODELS
    if MODELS[0] not in use_models:
        use_models = [MODELS[0]] + use_models  # the live formula is the reference every row is paired with
    t0 = time.time()
    real, y, nov, cap, text, tname, gm, kinds, groups = load_all(Path(args.text) if args.text else None)

    tasks, runs_of = [], {}
    for rname in args.recipes.split(","):
        runs = [r for r in RECIPES[rname] if (P1 / r / "oof.npz").exists()]
        if not runs:
            continue
        runs_of[rname] = runs
        for run in runs:
            b = blocks_for(run, real, y, nov, cap, text, gm, kinds)
            for k in range(0, args.max_blocks + 1):
                for sub in itertools.combinations([x for x in BLOCKS if x in b], k):
                    if only and "B" + "".join(sub) not in only:
                        continue
                    X = np.hstack([b["B"]] + [b[x] for x in sub])
                    for m in use_models:
                        tasks.append((run, "B" + "".join(sub), m, X))
    print(f"{len(tasks)} fits of 5 x {args.repeats} on {args.jobs} workers; runs {runs_of}", flush=True)
    done = Parallel(n_jobs=args.jobs, verbose=5)(delayed(one)(r, c, m, X, y, args.repeats, groups) for r, c, m, X in tasks)

    by = {(r, c, m): (a, u, f) for r, c, m, a, u, f in done}
    rows = []
    for rname, runs in runs_of.items():
        combos = sorted({c for r, c, m in by if r in runs}, key=lambda s: (len(s), s))
        for c in combos:
            for m in use_models:
                got = [by[(r, c, m)] for r in runs if (r, c, m) in by]
                ref = [by[(r, "B", MODELS[0])] for r in runs if (r, c, m) in by]
                aps = [float(np.mean(a)) for a, _, _ in got]
                paired = [float(np.mean(np.array(a) - np.array(ra))) for (a, _, _), (ra, _, _) in zip(got, ref)]
                fl = {k: round(float(np.mean([f[k] for _, _, f in got])), 3) for k in got[0][2]}
                rows.append({"recipe": rname, "inputs": c, "model": m, "seeds": len(got), "ap": round(float(np.mean(aps)), 4),
                             "ap_per_seed": [round(a, 3) for a in aps], "ap_seed_sd": round(float(np.std(aps)), 4),
                             "vs_live_formula_same_net": round(float(np.mean(paired)), 4),
                             "auc": round(float(np.mean([np.mean(u) for _, u, _ in got])), 4), "flagged": fl})
    rows.sort(key=lambda r: -r["ap"])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / args.out).write_text(json.dumps({"run_at": time.strftime("%Y-%m-%d %H:%M"), "caption_model": tname,
                                                 "runs": runs_of, "rows": rows}, indent=1), encoding="utf-8")
    for rname in runs_of:
        print(f"\n=== {rname} ({len(runs_of[rname])} seeds): top 12, and the live recipe ===")
        rr = [r for r in rows if r["recipe"] == rname]
        live = next(r for r in rr if r["inputs"] == "B" and r["model"] == MODELS[0])
        for r in rr[:12] + [live]:
            print(f"  {r['inputs']:7s} {r['model']:22s} AP {r['ap']:.3f} {r['ap_per_seed']}  vs live {r['vs_live_formula_same_net']:+.3f}"
                  f"  AUC {r['auc']:.3f}  recall {r['flagged']['recall']:.2f}  singles {r['flagged']['flag_rate_singles']:.3f}"
                  f"  talk {r['flagged']['singles with talk']:.3f}  2-4min singles {r['flagged']['singles 2-4 min']:.3f}")
        for m in use_models:
            best = max((r for r in rr if r["model"] == m), key=lambda r: r["ap"])
            print(f"  best {m}: {best['inputs']} {best['ap']:.3f}")
    print(f"\nwrote {OUT / args.out} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
