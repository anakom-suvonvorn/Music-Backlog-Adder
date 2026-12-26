"""How multi-song runs read on the runs list and a run's page: plain status names and short
summaries made from what the pipeline wrote (pipeline.py writes developer-ish summaries)."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from app.web.times import local


def status_of(status: str, summary: str | None) -> tuple[str, str]:
    """(label, pill colour class) for a run."""
    text = (summary or "").lower()
    if status == "running":
        return "Running", "warn"
    if status == "failed":
        return "Failed", "bad"
    if "nothing was added" in text:
        return "Held back", ""
    if "stays a one-song item" in text:
        return "One song", ""
    return "Done", "good"


def short_summary(summary: str | None) -> str:
    s = (summary or "").strip()
    m = re.match(r"(\d+) song\(s\) found, (\d+) new added", s)
    if m:
        n, new = int(m.group(1)), int(m.group(2))
        return f"{n} song{'' if n == 1 else 's'} found, {new} new"
    if s.lower().startswith("download failed"):
        low = s.lower()
        for needle, plain in (("timed out", "the site took too long to answer"),
                              ("requested format is not available", "that video format isn't available"),
                              ("private video", "the video is private"),
                              ("video unavailable", "the video is unavailable"),
                              ("login", "the site wants a login"), ("429", "the site said too many requests")):
            if needle in low:
                return f"Download failed: {plain}"
        why = re.sub(r"^download failed:\s*(ERROR:\s*)?(\[\w+\]\s*([\w-]+:\s*|Got error:\s*)?)?", "", s, flags=re.I)
        why = re.sub(r"\.?\s*Use --list-formats.*$", "", why).strip()
        return f"Download failed: {why[:1].lower() + why[1:] if why else 'unknown reason'}"
    s = s.replace("windows", "clips")
    return s[:1].upper() + s[1:]


def when(dt: datetime | None) -> str:
    """"today 14:02", "yesterday 09:10", "11 Dec, 22:40", or with the year when it isn't this year."""
    if not dt:
        return ""
    dt = local(dt)
    d, today = dt.date(), date.today()
    t = dt.strftime("%H:%M")
    if d == today:
        return f"today {t}"
    if d == today - timedelta(days=1):
        return f"yesterday {t}"
    fmt = "%d %b" if d.year == today.year else "%d %b %Y"
    return f"{dt.strftime(fmt).lstrip('0')}, {t}"


# ---- a run's details page ----------------------------------------------------------------

def clock(t: float | None) -> str:
    """Seconds as m:ss (or h:mm:ss)."""
    t = int(round(t or 0))
    h, m, s = t // 3600, (t // 60) % 60, t % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def took(ms) -> str:
    """How long a step took: "0.8 s", "42.5 s", "8 min 30 s"."""
    sec = (float(ms) if ms not in (None, "") else 0.0) / 1000
    if sec < 60:
        return f"{sec:.1f} s"
    m, s = divmod(int(round(sec)), 60)
    return f"{m} min {s} s" if s else f"{m} min"


def _clips(windows: list[dict], segments: list[list[float]]) -> list[dict]:
    """The Shazam clips with what the timeline and list need: which part each belongs to (the
    part holding its middle), which try it was for that part, and a lane so overlapping clips
    don't cover each other in the timeline's top strip."""
    out, tries, lanes = [], {}, []
    for w in windows:
        a, b = float(w.get("start") or 0), float(w.get("end") or 0)
        mid = (a + b) / 2
        part = next((i for i, (s0, s1) in enumerate(segments) if s0 <= mid < s1), None)
        if part is None and segments:  # in a skipped gap or past the end: the nearest part
            part = min(range(len(segments)), key=lambda i: min(abs(mid - segments[i][0]), abs(mid - segments[i][1])))
        tries[part] = tries.get(part, 0) + 1
        lane = next((i for i, end in enumerate(lanes) if end <= a), None)
        if lane is None:
            lanes.append(b); lane = len(lanes) - 1
        else:
            lanes[lane] = b
        r = w.get("result") or {}
        out.append({"start": a, "end": b, "part": part, "try": tries[part], "lane": lane,
                    "hit": bool(r.get("title")), "title": r.get("title"), "artist": r.get("artist"),
                    "clip": w.get("clip"), "sweep": bool(w.get("win_s") and w.get("stride_s")),
                    "when": f"{clock(a)}–{clock(b)}"})
    return out


def _shazam(st: dict) -> dict:
    inp, art = st.get("input") or {}, st.get("artifacts") or {}
    mode = inp.get("mode") or "exhaustive"
    segments = inp.get("segments") or []
    clips = _clips(art.get("windows") or [], segments)
    chips = []
    smart = (mode.startswith("smart") or mode.startswith("marks")) and bool(segments)
    if mode.startswith("marks"):  # the owner's own marked parts (pipeline._marks_shazam)
        n = inp.get("songs_marked") or 0
        chips.append(f"{n} marked song{'' if n == 1 else 's'}")
        chips.append(f"{len(segments)} part{'' if len(segments) == 1 else 's'}")
        chips.append("clips inside each part")
    elif smart:
        chips.append(f"{len(segments)} part{'' if len(segments) == 1 else 's'}")
        chips.append("clips inside each part" if inp.get("clip_in_part") else "10 s clips")
    if not smart or mode == "smart+fallback":
        chips += [f"{p[0]} s / {p[1]} s" for p in (inp.get("pairs") or [])]
    gaps = [f"{clock(a)}–{clock(b)}" for a, b in (inp.get("gaps") or [])]
    p_multi = inp.get("p_multi")
    return {"mode": {"smart": "Smart", "smart+fallback": "Smart, then every clip", "marks": "Your marked parts",
                     "marks+fallback": "Your marked parts, then every clip"}.get(mode, "Every clip"),
            "smart": smart, "chips": chips, "gaps": gaps, "model": inp.get("model"),
            "p_multi": None if p_multi is None else round(p_multi * 100),
            "clips": clips, "has_curves": bool(inp.get("curves")),
            "timeline": {"parts": segments, "gaps": inp.get("gaps") or [], "cuts": inp.get("cuts") or [],
                         "clips": [{k: c[k] for k in ("start", "end", "part", "lane", "hit")} for c in clips],
                         **({"probs": inp["curves"].get("probs"), "probsStep": inp["curves"].get("probs_step"),
                             "gapProbs": inp["curves"].get("gap_probs")} if inp.get("curves") else {})}}


SOURCES = {"ocr": "on-screen text", "shazam": "Shazam", "comments": "comments", "combined": "combined",
           "caption": "caption", "title": "title"}


def comment_tree(tree: dict) -> dict:
    """A comments step that came from the comment-tree tool (D52): the nested comments plus one line on
    what was read ("50 / 63 / 17 by level, 1,834 in all, 1,704 not read")."""
    per: dict[int, int] = {}

    def walk(cs: list[dict], lvl: int) -> None:
        for c in cs:
            per[lvl] = per.get(lvl, 0) + 1
            walk(c.get("replies") or [], lvl + 1)
    walk(tree.get("comments") or [], 1)
    kept = sum(per.values())
    levels = ",".join("all" if w in (None, "all") else str(w) for w in tree.get("levels") or [])
    reported = tree.get("reported_total")
    return {"name": f"Comments ({kept} read" + (f" of {reported:,}" if reported is not None else "") + ")",
            "tree": tree.get("comments") or [],
            "tree_info": {"per": " / ".join(str(per.get(i, 0)) for i in range(1, len(tree.get("levels") or []) + 1)),
                          "levels": levels, "sort": "most liked first" if tree.get("sort") == "top" else "newest first",
                          "not_read": None if reported is None else max(0, reported - kept),
                          "notes": tree.get("notes") or [], "method": tree.get("method")}}


def steps(trace: list[dict]) -> list[dict]:
    """Each trace step as {n, kind, name, took, ...} in plain words (pipeline.py writes them)."""
    out = []
    for i, st in enumerate(trace, 1):
        kind, inp, outp = st.get("step"), st.get("input") or {}, st.get("output") or {}
        v: dict = {"n": i, "kind": kind, "took": took(st.get("duration_ms"))}
        if kind == "download":
            rows = [("Title", outp.get("title")), ("Uploader", outp.get("uploader")),
                    ("Length", clock(outp["duration"]) if outp.get("duration") else None),
                    ("Caption", outp.get("caption"))]
            v.update(name="Download", rows=[r for r in rows if r[1]], error=outp.get("error") if isinstance(outp, dict) else None,
                     raw=None if isinstance(outp, dict) else str(outp))
        elif kind == "comments":
            cs = outp.get("comments") or []
            v.update(name=f"Comments ({len(cs) if cs else 'none'})", comments=cs, error=outp.get("error"),
                     tool_error=outp.get("tool_error"), source=outp.get("source"))
            if outp.get("tree"):
                v.update(comment_tree(outp["tree"]))
        elif kind == "ocr":
            frames = (st.get("artifacts") or {}).get("frames") or []
            per = outp.get("per_frame") or outp.get("by_frame") or outp.get("segments") or {}
            fps = inp.get("fps") or 1
            rate = "1 per second" if fps == 1 else f"{fps:g} per second"
            v.update(name=f"On-screen text ({inp.get('frames', len(frames))} frames, {rate}, up to {inp.get('max_frames', '?')}; "
                          f"{len(frames)} had text, {'all ' if len(per) == len(frames) and per else ''}{len(per)} sent to the AI)",
                     frames=[{"img": f.get("img"), "t": clock(f.get("t")), "texts": f.get("texts") or []} for f in frames],
                     sent=per)
        elif kind == "shazam":
            v.update(_shazam(st))
            v["name"] = f"Listening with Shazam ({len(v['clips'])} clip{'' if len(v['clips']) == 1 else 's'})"
        elif kind == "auto_guard":
            held = bool(outp.get("held"))
            v.update(name="Automatic-run check", held=held, windows=inp.get("windows"), recognised=inp.get("recognised"),
                     heard=inp.get("songs_heard"), floor=round((inp.get("floor") or 0) * 100),
                     candidates=outp.get("candidates"))
        elif st.get("llm_model") is not None or kind and kind.startswith("llm"):
            model = (st.get("llm_model") or "").removesuffix("-20251001")
            v.update(kind="llm", name=f"AI combines everything ({model})" if kind == "llm_combine_final" else f"AI: {kind}",
                     songs=[{**sg, "source": SOURCES.get(sg.get("source"), sg.get("source") or ""),
                             "pct": round((sg.get("confidence") or 0) * 100)} for sg in st.get("songs") or []],
                     reasoning=st.get("reasoning"), asked=st.get("llm_input") or "", answer=st.get("llm_output") or "")
        else:
            v.update(name=str(kind), raw=str({k: st.get(k) for k in ("input", "output")}))
        out.append(v)
    return out


def found_songs(songs: list, result: dict, held: bool = False, earlier: list = ()) -> list[dict]:
    """Songs found: the Song rows the run made (with whether YouTube Music has them), plus every
    other song the AI named, saying why it isn't a new song here. `earlier` = the item's songs
    from before the run (its first detection). Until 2026-12-13 every song the run didn't add
    read "not found on YouTube Music", though nearly all were simply already on the item (the
    run skips a song the item has) or were never added (held back, or the item stayed one song)."""
    held = held or bool(result.get("held"))

    def same(a, b) -> bool:
        a, b = (a or "").strip().casefold(), (b or "").strip().casefold()
        return bool(a and b and (a in b or b in a))

    def row(title, artist, pct, song=None, why="", note=""):
        on = bool(song is not None and song.ytmusic_video_id)
        if song is not None and not on:
            why = "not found on YouTube Music"
        return {"title": title, "artist": artist, "pct": pct, "on_ytm": on,
                "url": song.ytmusic_url if on else None, "why": why, "note": note}

    rows = [row(sg.title, sg.artist, round((sg.confidence or 0) * 100), sg,
                note=f"YouTube Music gave: {sg.name}" if sg.other_name else "") for sg in songs]
    for sg in result.get("songs") or []:
        t = (sg.get("title") or "").strip()
        if not t or any(same(t, x.title) for x in songs):
            continue
        pct = round((sg.get("confidence") or 0) * 100)
        prev = next((x for x in earlier if same(t, x.title)), None)
        if prev is not None:
            rows.append(row(t, sg.get("artist"), pct, prev, note="already on this item before the run"))
        elif held:
            rows.append(row(t, sg.get("artist"), pct, why="held back, not added"))
        elif not songs:
            rows.append(row(t, sg.get("artist"), pct, why="not added, the item kept its first song"))
        else:
            rows.append(row(t, sg.get("artist"), pct, why="not added, same track as another song here"))
    return rows
