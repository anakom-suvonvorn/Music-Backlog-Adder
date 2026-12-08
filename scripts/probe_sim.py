"""Owner 2026-12-08 night: does a false mark at a pause edge cost anything once a good no-music model
decides what to skip? Simulates the app's smart Shazam planning (signals.plan_segments + probe_starts,
pipeline.py: 10 s windows, middle first, then 20% / 80% for segments whose window found nothing) on the
162 hand-marked videos, with held-out marks and no-music ranges, and judges every window against the
hand marks. No Shazam calls: a window "works" when one song fills >= 7 s of it and no other song has
>= 1 s (a stand-in for Shazam recognising it). Writes <dir>/probe_sim.json."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import detector_train as dt  # noqa: E402
from app.multisong.detector import gaps as dgaps, signals  # noqa: E402

W = signals.WINDOW_S


def judge(st: float, dur: float, secs) -> dict:
    a, b = st, min(dur, st + W)
    by = {}
    for s0, s1, song in secs:
        o = max(0.0, min(b, s1) - max(a, s0))
        if o > 0:
            by[song] = by.get(song, 0.0) + o
    top = max(by.values(), default=0.0)
    music = sum(by.values())
    rest = sorted(by.values())[-2] if len(by) >= 2 else 0.0
    return {"works": top >= 7.0 and rest < 1.0, "song": max(by, key=by.get) if by else None,
            "two_songs": rest >= 2.0, "no_music": (b - a) - music >= 5.0}


def simulate(dur, secs, cuts, ranges, max_gap):
    segs = signals.plan_segments(cuts, dur, max_gap, ranges)
    open_s, tried, wins = list(segs), set(), []
    for attempt in range(3):
        if not open_s:
            break
        starts = {sg: signals.probe_starts(sg, dur, attempt) for sg in open_s}
        new = sorted({x for x in starts.values() if x not in tried})
        tried.update(new)
        res = {x: judge(x, dur, secs) for x in new}
        wins += list(res.values())
        ok = {x for x, r in res.items() if r["works"]}
        open_s = [sg for sg in open_s if starts[sg] not in ok]
    return wins


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "data" / "detector" / "phase3"))
    ap.add_argument("--nm", default="nm-only", help="the separate no-music model's runs (<nm>-sN)")
    ap.add_argument("--thr", type=float, default=0.5, help="mark setting (live model's probe_threshold)")
    ap.add_argument("--max-gap", type=float, default=15.0, help="live model's probe_max_gap")
    ap.add_argument("--out", default="probe_sim.json")
    ap.add_argument("--div", default="div-sepnm3", help="option 2's marks (<div>-sN)")
    args = ap.parse_args()
    base = Path(args.dir)
    db = sqlite3.connect(f"file:{base / 'labels.db'}?mode=ro", uri=True)
    labs = {lid: json.loads(d) for lid, d in db.execute(
        "select link_id, data_json from training_labels where task = 'multisong'") if d}
    labs = {k: v for k, v in labs.items() if v.get("sections") and v.get("duration")}
    step = dt.STEP_S

    def load(run):
        z = np.load(base / run / "oof.npz", allow_pickle=True)
        return {int(i): k for k, i in enumerate(z["ids"])}, z

    # today's skipping: the live gap model on each video (it learned from some of these: a slight advantage)
    today = {}
    for lid in labs:
        f = ROOT / "data" / "detector" / "features" / f"{lid}.npy"
        if f.exists():
            today[lid] = [tuple(r) for r in dgaps.find_gaps(np.load(f).astype(np.float32))["ranges"]]
    vids = [lid for lid in labs if lid in today]
    out = {"videos": len(vids), "setting": args.thr, "max_gap_s": args.max_gap, "setups": {}}
    for seed in (0, 10, 20):
        nmi, nmz = load(f"{args.nm}-s{seed}")
        persec = {lid: signals_per_second(np.asarray(nmz["nm"][nmi[lid]], float), step) for lid in vids}
        # the threshold flagging 2% of hand-marked music seconds (as "caught at 2%" is measured)
        mus = np.concatenate([persec[l][music_mask(labs[l], persec[l].size)] for l in vids])
        t2 = float(np.quantile(mus, 0.98))
        nm_ranges = {m: {l: [tuple(r) for r in dgaps.ranges_from(persec[l] >= t2, m)] for l in vids} for m in (5, 3)}
        marks = {}
        for name, run in (("live", f"live-s{seed}"), ("div", f"{args.div}-s{seed}")):
            i, z = load(run)
            marks[name] = {l: signals.peaks(np.asarray(z["probs"][i[l]], float), args.thr, step) for l in vids}
        edges = {l: pause_edges(labs[l]) for l in vids}
        no_edge = {l: [t for t in marks["live"][l] if not any(abs(t - e) <= 1.5 for e in edges[l])] for l in vids}
        setups = {
            "today: live marks + today's gap model": (marks["live"], today),
            "option 1: live marks + no-music model (skip 5 s+)": (marks["live"], nm_ranges[5]),
            "option 1, its marks at pause edges removed": (no_edge, nm_ranges[5]),
            "option 1, skip 3 s+": (marks["live"], nm_ranges[3]),
            "option 2: fair divider marks + no-music model (skip 5 s+)": (marks["div"], nm_ranges[5]),
            "option 2, skip 3 s+": (marks["div"], nm_ranges[3]),
            "no marks + no-music model (skip 5 s+)": ({l: [] for l in vids}, nm_ranges[5]),
            "no marks, no skipping": ({l: [] for l in vids}, {l: [] for l in vids})}
        for name, (mk, rg) in setups.items():
            calls = works = two = nomus = 0
            found = total = 0
            for l in vids:
                d = labs[l]
                secs = [(float(x["start"]), float(x["end"]), int(x["song"])) for x in d["sections"]]
                wins = simulate(float(d["duration"]), secs, mk[l], rg[l], args.max_gap)
                calls += len(wins)
                works += sum(w["works"] for w in wins)
                two += sum(w["two_songs"] for w in wins)
                nomus += sum(w["no_music"] for w in wins)
                songs = {}
                for s0, s1, g in secs:
                    songs[g] = songs.get(g, 0.0) + (s1 - s0)
                ident = {g for g, t in songs.items() if t >= 7.0}
                total += len(ident)
                found += len(ident & {w["song"] for w in wins if w["works"]})
            r = out["setups"].setdefault(name, {k: [] for k in ("calls", "works", "two_songs", "no_music", "songs_found", "songs")})
            for k, v in (("calls", calls), ("works", works), ("two_songs", two), ("no_music", nomus), ("songs_found", found), ("songs", total)):
                r[k].append(v)
        print(f"seed {seed} done (no-music threshold {t2:.3f})", flush=True)
    for name, r in out["setups"].items():
        for k in list(r):
            r[k] = round(float(np.mean(r[k])), 1)
        print(f"{name:62s} calls {r['calls']:6.0f}  working {r['works']:5.0f}  two songs {r['two_songs']:4.0f}  "
              f"mostly no music {r['no_music']:4.0f}  songs found {r['songs_found']:.0f}/{r['songs']:.0f}", flush=True)
    (base / args.out).write_text(json.dumps(out, indent=1), encoding="utf-8")


def signals_per_second(curve: np.ndarray, step: float) -> np.ndarray:
    n = int(curve.size * step)
    idx = (np.arange(curve.size) * step).astype(int)
    out = np.zeros(n)
    cnt = np.zeros(n)
    ok = idx < n
    np.add.at(out, idx[ok], curve[ok])
    np.add.at(cnt, idx[ok], 1)
    return out / np.maximum(cnt, 1)


def music_mask(lab: dict, n: int) -> np.ndarray:
    m = np.zeros(n, dtype=bool)
    for x in lab["sections"]:
        m[int(np.ceil(x["start"]) + 1):max(0, int(np.floor(x["end"])) - 1)] = True
    return m


def pause_edges(lab: dict) -> list[float]:
    """Edges of hand-marked pauses of 3 s+ that are not song changes by the live rule's reading:
    every edge of a pause (live marks at a pause edge with a different song after are its own
    targets, but they still only split a probe; removing them all shows what all of them cost)."""
    s = sorted((float(x["start"]), float(x["end"])) for x in lab["sections"])
    out = []
    for (_a0, a1), (b0, _b1) in zip(s, s[1:]):
        if b0 - a1 >= 3.0:
            out += [a1, b0]
    if s and s[0][0] >= 3.0:
        out.append(s[0][0])
    if s and float(lab["duration"]) - s[-1][1] >= 3.0:
        out.append(s[-1][1])
    return out


if __name__ == "__main__":
    main()
