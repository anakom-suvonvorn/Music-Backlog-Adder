"""Detector bookkeeping shared by the screener, the review page and the /train page:
fetching audio, scoring a link and remembering the score, and the labelling queue."""
from __future__ import annotations

import json
import os
import shutil
import threading
from dataclasses import asdict, dataclass, fields

import numpy as np
from sqlalchemy import exists, func, select, update
from sqlalchemy.orm import Session

from app import config
from app.db.models import AudioFacts, DetectorScore, Link, MultiSongRun, TrainingLabel
from app.logsetup import log as _log
from app.multisong.detector import caption, features, gaps, model, signals

BASE = config.DATA_DIR / "detector"
AUDIO_DIR = BASE / "audio"
FEATURE_DIR = BASE / "features"
MANIFEST = BASE / "manifest.jsonl"
VIDEO_KINDS = ("ig_reel", "ig_post", "yt_video", "yt_shorts", "yt_music")
TASK = "multisong"
SKIP_TASK = "multisong_skip"   # "skip for now" on the labelling page: not a label, just a wait


def link_text(link: Link) -> str:
    """The caption/title text the detector reads, from what resolving already stored."""
    meta = json.loads(link.metadata_json) if link.metadata_json else {}
    return signals.video_text(meta.get("title"), meta.get("caption") or meta.get("description"))


def ensure_description(link: Link) -> None:
    """A YouTube link usually resolves from oEmbed, which gives a title and no description, but
    the model learned from real descriptions and reads a missing one as a sign of several songs
    (B27). So fetch it once. Raises if YouTube won't say, rather than scoring on the wrong text."""
    meta = json.loads(link.metadata_json) if link.metadata_json else {}
    if not link.kind.startswith("yt_") or "description" in meta:
        return
    from app.resolve import fetch
    info = fetch.ytdlp_info(link.canonical_url)
    if not info:
        raise RuntimeError("no video info")
    meta["description"] = (info.get("description") or "")[:4000]
    link.metadata_json = json.dumps(meta, ensure_ascii=False)


def _long_video_s() -> int:
    from app.db.session import get_session
    from app.resolve import sound
    with get_session() as s:
        return sound.long_video_s(s)


def fetch_audio(kind: str, url: str, tag: str, max_s: float | None = None) -> tuple[str | None, dict]:
    """Download a video's audio as mp3 into the cache: (path, info). Instagram goes through
    the app's throttled, cookied helper. Long YouTube videos are skipped by duration first."""
    from app.resolve import ig_fetch
    max_s = max_s or _long_video_s()
    if kind.startswith("ig_"):
        info, path = ig_fetch.download_with_info(url)
        return path, info or {}
    from yt_dlp import YoutubeDL
    base = str(config.CACHE_DIR / f"det_{tag}")
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
            "format": "bestaudio/best", "outtmpl": base + ".%(ext)s",
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}],
            **config.YTDLP_YOUTUBE_OPTS}
    try:
        with YoutubeDL({**opts, "skip_download": True, "postprocessors": []}) as ydl:
            info = ydl.extract_info(url, download=False)
        if (info.get("duration") or 0) > max_s:
            return None, {"skip": "too long", "duration": info.get("duration")}
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as e:
        return None, {"error": str(e)[:200]}
    path = base + ".mp3"
    return (path if os.path.exists(path) else None), info


def load_or_build_mel(link: Link, keep_audio: bool = False) -> np.ndarray | None:
    """The link's spectrogram. Features are kept once computed, so re-scoring after a retrain
    never has to download the video again."""
    feat = FEATURE_DIR / f"{link.id}.npy"
    if feat.exists():
        return np.load(feat).astype(np.float32)
    audio = AUDIO_DIR / f"{link.id}.mp3"
    tmp = None
    if not audio.exists():
        tmp, _info = fetch_audio(link.kind, link.canonical_url, str(link.id))
        if not tmp:
            return None
    try:
        mel = features.from_file(str(audio if audio.exists() else tmp), _long_video_s())
    finally:
        if tmp and not keep_audio and os.path.exists(tmp):
            os.remove(tmp)
    FEATURE_DIR.mkdir(parents=True, exist_ok=True)
    np.save(feat, mel.astype(np.float16))
    if tmp and keep_audio:
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        shutil.move(tmp, audio)
    return mel


def score_link(s: Session, link: Link) -> DetectorScore:
    """Score a link, update its row, commit. A video that can't be fetched gets status
    'failed' so the screener moves on rather than retrying it forever."""
    row = s.scalar(select(DetectorScore).where(DetectorScore.link_id == link.id))
    if row is None:
        row = DetectorScore(link_id=link.id)
        s.add(row)
    mel = None
    try:
        ensure_description(link)
        had = (AUDIO_DIR / f"{link.id}.mp3").exists()
        mel = load_or_build_mel(link, keep_audio=True)
        if not had and (AUDIO_DIR / f"{link.id}.mp3").exists():
            from app.resolve import record
            record.add(s, link.id, "sound", "ok")
    except Exception as e:
        _log().warning("detector: audio failed for link %s: %s", link.id, str(e)[:160])
    if mel is None:
        row.status = "failed"
    else:
        res = model.predict_mel(mel, link_text(link))
        row.status = "scored"
        row.p_multi = res["p_multi"]
        row.p_clip = res["p_clip"]
        row.p_boundary = res["p_boundary"]
        row.p_text = caption.chance(link_text(link))
        row.cuts_json = json.dumps(res["cuts"])
        row.model_version = res["version"]
        row.is_multi = bool(res["multi"])
        record_audio_facts(s, link.id, mel)
    s.commit()
    return row


def fill_text_scores(s: Session, limit: int) -> bool:
    """The text model's own opinion for videos scored before it was kept (or by an older text model): the
    label page's "Titles and captions" order needs it. Returns False when there's nothing left to do."""
    from app.db.session import get_setting, set_setting
    now = caption.version()
    if now is None:
        return False
    if get_setting(s, "text_scores_model", "") != now:
        s.execute(update(DetectorScore).values(p_text=None))
        set_setting(s, "text_scores_model", now)
    rows = s.execute(select(DetectorScore, Link).join(Link, Link.id == DetectorScore.link_id)
                     .where(DetectorScore.status == "scored", DetectorScore.p_text.is_(None)).limit(limit)).all()
    s.commit()  # the reading below is slow: hold no write lock (B1)
    got = [(row, caption.chance(link_text(link))) for row, link in rows]
    for row, p in got:
        row.p_text = p
    return bool(rows)


def record_audio_facts(s: Session, link_id: int, mel: np.ndarray) -> AudioFacts:
    """Length and no-music share, for the labelling queue's filters. No-music = the live gap
    model's chance (or silence) at the verdict's 0.5, the same reading signals uses."""
    track = gaps.no_music_track(mel, gaps.no_music_probs(mel))
    row = s.scalar(select(AudioFacts).where(AudioFacts.link_id == link_id))
    if row is None:
        row = AudioFacts(link_id=link_id, duration_s=0.0)
        s.add(row)
    row.duration_s = round(float(mel.shape[0] * features.FRAME_S), 2)
    row.nomusic_share = round(float((track >= signals.GAP_P).mean()), 4) if track.size else None
    return row


def hint_for_link(s: Session, link: Link) -> dict | None:
    """What the review page shows: only when the detector flags it and no run has handled it.
    An automatic run that held back hasn't handled it, so the button stays, saying what happened."""
    row = s.scalar(select(DetectorScore).where(DetectorScore.link_id == link.id))
    also = json.loads(link.metadata_json or "{}").get("also_heard")  # the finder heard a second song (listen.py)
    sure = row and row.status == "scored" and row.is_multi
    if not sure and not also:
        return None
    hint = {"p": row.p_multi if sure else None, "cuts": json.loads(row.cuts_json or "[]") if sure else [], "also": also}
    run = s.scalar(select(MultiSongRun).where(MultiSongRun.link_id == link.id)
                   .order_by(MultiSongRun.id.desc()).limit(1))
    if run:
        if not json.loads(run.result_json or "{}").get("held"):
            return None
        hint.update(held=run.summary, run_id=run.id)
    return hint


# --- Labelling queue --------------------------------------------------------------

def _known_multi() -> set[int]:
    """Videos already known to hold several songs: tagged by the user or found by a run, as the
    harvest recorded them. Marking their songs teaches the most, since that's where the cuts are."""
    if not MANIFEST.exists():
        return set()
    with MANIFEST.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return {r["link_id"] for r in rows if r.get("label") == "multi" and r.get("status") == "ok"}


# The labelling page's filters and sort orders (owner, 2026-12-02): combine any filters, pick
# one order. Stored in the `label_filters` setting so the page keeps them between visits.
SORTS = {
    "known": "Known multi-song first, then most likely multi",
    "likely": "Most likely multi-song first",
    "unsure": "Model least sure first",
    "unlikely": "Least likely multi-song first",
    "longest": "Longest first",
    "shortest": "Shortest first",
    "talk": "Most talk / no music first",
    "random": "Shuffled (same order each time)",
    "text": "Title and caption hardest to judge first",
}
STATES = {
    "new": "Not labelled by you yet",
    "nomarks": "Labelled by you, songs not marked yet",
    "auto": "Only auto-labelled (from your tags or runs)",
    "marked": "Songs already marked (to check or fix)",
    "any": "Everything",
}
TALK = {
    "any": "Any amount",
    "none": "Almost none (under 5%)",
    "some": "Some (10% or more)",
    "lots": "Lots (30% or more)",
    "mixed": "Some, but music too (10–90%)",
}
GUESS = {"any": "Anything", "multi": "Likely multi-song", "single": "Likely one song"}


@dataclass
class LabelFilter:
    sort: str = "known"
    state: str = "new"
    min_minutes: float | None = None
    max_minutes: float | None = None
    talk: str = "any"
    guess: str = "any"
    known_only: bool = False

    @classmethod
    def from_params(cls, p) -> "LabelFilter":
        def num(k):
            try:
                v = float(str(p.get(k) if p.get(k) is not None else "").strip())
                return v if v >= 0 else None
            except ValueError:
                return None
        f = cls(sort=p.get("sort") if p.get("sort") in SORTS else "known",
                state=p.get("state") if p.get("state") in STATES else "new",
                min_minutes=num("min_minutes"), max_minutes=num("max_minutes"),
                talk=p.get("talk") if p.get("talk") in TALK else "any",
                guess=p.get("guess") if p.get("guess") in GUESS else "any",
                known_only=str(p.get("known_only") or "").lower() in ("1", "on", "true"))
        if f.min_minutes is not None and f.max_minutes is not None and f.min_minutes > f.max_minutes:
            f.min_minutes, f.max_minutes = f.max_minutes, f.min_minutes
        return f

    @classmethod
    def from_json(cls, text: str | None) -> "LabelFilter":
        try:
            d = json.loads(text or "{}")
        except ValueError:
            d = {}
        names = {x.name for x in fields(cls)}
        return cls.from_params({k: v for k, v in (d if isinstance(d, dict) else {}).items() if k in names})

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    def describe(self) -> list[str]:
        """Plain words for the active filters (the sort is shown separately)."""
        out = [] if self.state == "new" else [STATES[self.state]]
        lo, hi = self.min_minutes, self.max_minutes
        if lo is not None or hi is not None:
            out.append(f"{lo:g}–{hi:g} min" if lo is not None and hi is not None
                       else f"at least {lo:g} min" if lo is not None else f"up to {hi:g} min")
        if self.talk != "any":
            out.append(f"talk/no music: {TALK[self.talk].lower()}")
        if self.guess != "any":
            out.append(GUESS[self.guess].lower())
        if self.known_only:
            out.append("known multi-song only")
        return out


def _manifest_labels() -> dict[int, str]:
    """Harvested labels (from your tags and pipeline runs), for videos whose audio was fetched."""
    if not MANIFEST.exists():
        return {}
    with MANIFEST.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return {r["link_id"]: r.get("label") or "unlabelled" for r in rows if r.get("status") == "ok"}


def queue_data(s: Session) -> tuple:
    """What label_queue reads from the database: once is enough to count several sets of picks."""
    explicit = {r.link_id: (r.label, json.loads(r.data_json or "{}")) for r in s.scalars(
        select(TrainingLabel).where(TrainingLabel.task == TASK)).all()}
    scored = s.scalars(select(DetectorScore).where(DetectorScore.status == "scored")).all()
    facts = {r.link_id: (r.duration_s, r.nomusic_share) for r in s.scalars(select(AudioFacts)).all()}
    return (explicit, {r.link_id: r.p_multi for r in scored}, {r.link_id: r.p_text for r in scored},
            _manifest_labels(), facts, _known_multi())


def label_queue(s: Session, f: LabelFilter, data: tuple | None = None) -> list[int]:
    """Every video matching the filters, in the chosen order. Candidates: scored by the
    screener, harvested, or labelled. "Can't tell" ones never come back (the button says so).
    A filter on length or talk leaves out videos whose audio hasn't been analysed yet."""
    explicit, scores, texts, harvest, facts, known = data or queue_data(s)
    threshold = (model.meta() or {}).get("threshold", 0.5)
    lo = None if f.min_minutes is None else f.min_minutes * 60
    hi = None if f.max_minutes is None else f.max_minutes * 60
    talk_ok = {"any": lambda v: True, "none": lambda v: v is not None and v < 0.05,
               "some": lambda v: v is not None and v >= 0.10, "lots": lambda v: v is not None and v >= 0.30,
               "mixed": lambda v: v is not None and 0.10 <= v <= 0.90}[f.talk]

    def keep(i: int) -> bool:
        e = explicit.get(i)
        if e and e[0] == "unsure":
            return False
        if f.state == "new" and e:
            return False
        if f.state == "nomarks" and not (e and e[0] in ("multi", "single") and not e[1].get("sections")
                                         and not e[1].get("checked")):
            return False
        if f.state == "auto" and (e or harvest.get(i) not in ("multi", "single")):
            return False
        if f.state == "marked" and not (e and e[1].get("sections")):
            return False
        dur, share = facts.get(i, (None, None))
        if (lo is not None or hi is not None) and (dur is None or (lo is not None and dur < lo)
                                                   or (hi is not None and dur > hi)):
            return False
        if not talk_ok(share):
            return False
        p = scores.get(i)
        if f.guess != "any" and (p is None or (p >= threshold) != (f.guess == "multi")):
            return False
        return not (f.known_only and i not in known)

    ids = [i for i in set(scores) | set(harvest) | set(explicit) if keep(i)]

    def p_of(i):  # unscored last
        return scores[i] if scores.get(i) is not None else -1.0

    def dur_of(i):
        return facts.get(i, (None, None))[0]

    key = {
        "known": lambda i: (i not in known, i in known and not (AUDIO_DIR / f"{i}.mp3").exists(), -p_of(i)),
        "likely": lambda i: -p_of(i),
        "unsure": lambda i: abs(scores[i] - threshold) if scores.get(i) is not None else 9.0,
        "unlikely": lambda i: scores[i] if scores.get(i) is not None else 9.0,
        "longest": lambda i: -(dur_of(i) or -1.0),
        "shortest": lambda i: dur_of(i) if dur_of(i) is not None else 1e9,
        "talk": lambda i: -(facts.get(i, (None, None))[1] or -1.0),
        "random": lambda i: (i * 2654435761) % 4294967296,
        "text": lambda i: abs(texts[i] - 0.5) if texts.get(i) is not None else 9.0,
    }[f.sort]
    ids.sort(key=lambda i: (key(i), i))
    # Skipped ones keep their place and come back once enough others have been labelled. If
    # they're all that's left, show them anyway rather than an empty page.
    waiting = _skipped_waiting(s, len(explicit))
    return [i for i in ids if i not in waiting] + [i for i in ids if i in waiting]


def next_to_label(s: Session, f: LabelFilter | None = None) -> Link | None:
    """The first video in the filtered, sorted queue that still exists."""
    for link_id in label_queue(s, f or LabelFilter()):
        link = s.get(Link, link_id)
        if link:
            return link
    return None


def _skipped_waiting(s: Session, n_labelled: int) -> set[int]:
    """Items skipped for now that are still waiting: each comes back once the label count
    reaches the number stored when it was skipped."""
    out = set()
    for row in s.scalars(select(TrainingLabel).where(TrainingLabel.task == SKIP_TASK)).all():
        if n_labelled < json.loads(row.data_json or "{}").get("until_labelled", 0):
            out.add(row.link_id)
    return out


def skip_for_now(s: Session, link_id: int) -> None:
    """Put an item back in the queue, out of the way until `label_skip_after` more are labelled."""
    from app.db.session import get_setting
    try:
        after = max(1, int(get_setting(s, "label_skip_after", "10") or 10))
    except ValueError:
        after = 10
    n = s.scalar(select(func.count()).select_from(TrainingLabel).where(TrainingLabel.task == TASK)) or 0
    row = s.scalar(select(TrainingLabel).where(TrainingLabel.link_id == link_id,
                                               TrainingLabel.task == SKIP_TASK))
    if row is None:
        row = TrainingLabel(link_id=link_id, task=SKIP_TASK, label="skip")
        s.add(row)
    row.data_json = json.dumps({"until_labelled": n + after})


def parse_sections(text: str) -> list[dict]:
    """The page's JSON [{start, end, song}, ...] -> clean sections; anything malformed is dropped."""
    try:
        raw = json.loads(text or "[]")
    except ValueError:
        return []
    out = []
    for x in raw if isinstance(raw, list) else []:
        try:
            a, b, g = float(x["start"]), float(x["end"]), int(x["song"])
        except (KeyError, TypeError, ValueError):
            continue
        if b > a >= 0 and g >= 1:
            out.append({"start": a, "end": b, "song": g})
    return out


def save_label(s: Session, link_id: int, label: str, sections: list[dict], duration: float) -> None:
    """With song sections, the verdict comes from them (2+ different songs = multi), and the cuts
    the detector trains on are worked out from them, as are the gaps the gap model trains on."""
    row = s.scalar(select(TrainingLabel).where(TrainingLabel.link_id == link_id,
                                               TrainingLabel.task == TASK))
    had_label = row is not None and row.label in ("multi", "single")
    if row is None:
        row = TrainingLabel(link_id=link_id, task=TASK)
        s.add(row)
    data: dict = {"cuts": []}
    if had_label and not sections:
        # Labelled without marks a second time: you've looked again and chose not to mark it,
        # so it leaves the "songs not marked yet" list instead of coming straight back.
        data["checked"] = True
    if sections and duration > 0:
        derived = signals.sections_to_labels(sections, duration)
        label = "multi" if derived["songs"] >= 2 else "single"
        data = {"cuts": derived["cuts"], "sections": derived["sections"], "duration": round(duration, 2)}
    row.label = label
    row.data_json = json.dumps(data)
    for skipped in s.scalars(select(TrainingLabel).where(TrainingLabel.link_id == link_id,
                                                         TrainingLabel.task == SKIP_TASK)).all():
        s.delete(skipped)  # labelled now, so it's no longer waiting


def saved_label(s: Session, link_id: int) -> dict | None:
    row = s.scalar(select(TrainingLabel).where(TrainingLabel.link_id == link_id,
                                               TrainingLabel.task == TASK))
    return {"label": row.label, **json.loads(row.data_json or "{}")} if row else None


def label_counts(s: Session) -> dict:
    """Verdicts, plus what the gap model has to learn from: videos marked and seconds of no music.
    Counts ranges from the old /train/gaps page too (task 'gaps'), as scripts/gap_train.py reads them."""
    out = {"multi": 0, "single": 0, "unsure": 0, "sectioned": 0, "gap_marked": 0, "with_gaps": 0, "gap_seconds": 0.0}
    per_video: dict[int, list] = {}
    for row in s.scalars(select(TrainingLabel).where(TrainingLabel.task == "gaps",
                                                     TrainingLabel.label.in_(("gaps", "clean")))).all():
        per_video[row.link_id] = json.loads(row.data_json or "{}").get("gaps", [])
    for row in s.scalars(select(TrainingLabel).where(TrainingLabel.task == TASK)).all():
        out[row.label] = out.get(row.label, 0) + 1
        data = json.loads(row.data_json or "{}")
        if data.get("sections"):
            out["sectioned"] += 1
            per_video[row.link_id] = signals.sections_to_labels(data["sections"], data["duration"])["gaps"]
    out["gap_marked"] = len(per_video)
    out["with_gaps"] = sum(1 for g in per_video.values() if g)
    out["gap_seconds"] = sum(b - a for g in per_video.values() for a, b in g)
    return out


def _manifest_row(link_id: int) -> dict | None:
    if not MANIFEST.exists():
        return None
    with MANIFEST.open(encoding="utf-8") as f:
        for line in f:
            if f'"link_id": {link_id},' in line:
                return json.loads(line)
    return None


# Audio for the labelling page, fetched in the background so the page never blocks on it.
_fetching: dict[int, str] = {}


def ensure_audio_async(link_id: int) -> str:
    """'ready' | 'fetching' | 'failed'. Starts a background download when needed."""
    if (AUDIO_DIR / f"{link_id}.mp3").exists():
        return "ready"
    state = _fetching.get(link_id)
    if state in ("fetching", "failed"):
        return state
    _fetching[link_id] = "fetching"

    def _job():
        from app.db.session import get_session
        try:
            with get_session() as s:
                link = s.get(Link, link_id)
                kind, url = link.kind, link.canonical_url
            tmp, _ = fetch_audio(kind, url, str(link_id))
            if not tmp:
                _fetching[link_id] = "failed"
                return
            AUDIO_DIR.mkdir(parents=True, exist_ok=True)
            shutil.move(tmp, AUDIO_DIR / f"{link_id}.mp3")
            _fetching.pop(link_id, None)
        except Exception as e:
            _log().warning("detector: audio fetch failed for link %s: %s", link_id, str(e)[:160])
            _fetching[link_id] = "failed"

    threading.Thread(target=_job, daemon=True).start()
    return "fetching"


def waveform(mel: np.ndarray) -> dict:
    """The drawn waveform for a timeline: loudness per 0.25 s bar, scaled 0..1 (from the log-mel
    features), plus the audio's length. Used by the labelling page and a run's details."""
    step = max(1, int(round(0.25 / features.FRAME_S)))
    energy = mel.mean(axis=1)
    n = energy.size // step
    pooled = energy[: n * step].reshape(n, step).mean(axis=1) if n else np.zeros(0)
    if pooled.size:
        pooled = (pooled - pooled.min()) / max(float(pooled.max() - pooled.min()), 1e-6)
    return {"duration": mel.shape[0] * features.FRAME_S, "energy": [round(float(v), 3) for v in pooled],
            "energy_step": step * features.FRAME_S}


def file_waveform(audio: Path) -> dict | None:
    """waveform() for any audio file, cached next to it as <name>.wave.json (a multi-song run
    keeps its media.mp3; the timeline on its details page needs this)."""
    import json
    if not audio.exists():
        return None
    cache = audio.with_suffix(".wave.json")
    if cache.exists() and cache.stat().st_mtime >= audio.stat().st_mtime:
        return json.loads(cache.read_text(encoding="utf-8"))
    out = waveform(features.from_file(str(audio)))
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


def label_page_data(s: Session, link_id: int) -> dict:
    """Waveform-ish energy, the model's boundary curve, and any fingerprinted segments, for
    the click-to-mark timeline. Computed from the stored features or the fetched audio."""
    link = s.get(Link, link_id)
    state = ensure_audio_async(link_id)
    out: dict = {"audio": state}
    if state != "ready":
        return out
    audio = AUDIO_DIR / f"{link_id}.mp3"
    feat = FEATURE_DIR / f"{link_id}.npy"
    if feat.exists():
        mel = np.load(feat).astype(np.float32)
    else:
        mel = features.from_file(str(audio))
        FEATURE_DIR.mkdir(parents=True, exist_ok=True)
        np.save(feat, mel.astype(np.float16))
    if s.scalar(select(AudioFacts.id).where(AudioFacts.link_id == link_id)) is None:
        record_audio_facts(s, link_id, mel)
        s.commit()
    out.update(waveform(mel), probs=[], cuts=[], p_multi=None)
    if model.available():
        res = model.predict_mel(mel, link_text(link))
        out.update(probs=[round(float(v), 3) for v in res["probs"]], probs_step=res["step_s"],
                   cuts=res["cuts"], p_multi=res["p_multi"])
    found = gaps.find_gaps(mel)
    probs = gaps.no_music_probs(mel)
    out.update(gap_guess=found["ranges"], gap_probs=[] if probs is None else [round(float(v), 3) for v in probs],
               saved=saved_label(s, link_id))
    side = BASE / "windows" / f"{link_id}.json"
    rec = _manifest_row(link_id) or {}
    windows = json.loads(side.read_text(encoding="utf-8")) if side.exists() else rec.get("windows")
    if windows:
        fp = signals.segments_from_windows(windows)
        out["segments"] = [{"title": g.get("title"), "start": g["start"], "end": g["last"] + signals.WINDOW_S}
                           for g in fp["segments"]]
    return out
