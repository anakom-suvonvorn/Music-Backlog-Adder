"""Detector bookkeeping shared by the screener, the review page and the /train page:
fetching audio, scoring a link and remembering the score, and the labelling queue."""
from __future__ import annotations

import json
import os
import shutil
import threading

import numpy as np
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app import config
from app.db.models import DetectorScore, Link, MultiSongRun, TrainingLabel
from app.logsetup import log as _log
from app.multisong.detector import features, gaps, model, signals

BASE = config.DATA_DIR / "detector"
AUDIO_DIR = BASE / "audio"
FEATURE_DIR = BASE / "features"
MANIFEST = BASE / "manifest.jsonl"
VIDEO_KINDS = ("ig_reel", "ig_post", "yt_video", "yt_shorts", "yt_music")
MAX_VIDEO_S = 1800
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


def fetch_audio(kind: str, url: str, tag: str) -> tuple[str | None, dict]:
    """Download a video's audio as mp3 into the cache: (path, info). Instagram goes through
    the app's throttled, cookied helper. Long YouTube videos are skipped by duration first."""
    from app.resolve import ig_fetch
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
        if (info.get("duration") or 0) > MAX_VIDEO_S:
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
        mel = features.from_file(str(audio if audio.exists() else tmp))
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
        mel = load_or_build_mel(link)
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
        row.cuts_json = json.dumps(res["cuts"])
        row.model_version = res["version"]
        row.is_multi = bool(res["multi"])
    s.commit()
    return row


def hint_for_link(s: Session, link: Link) -> dict | None:
    """What the review page shows: only when the detector flags it and no run has handled it.
    An automatic run that held back hasn't handled it, so the button stays, saying what happened."""
    row = s.scalar(select(DetectorScore).where(DetectorScore.link_id == link.id))
    if not row or row.status != "scored" or not row.is_multi:
        return None
    hint = {"p": row.p_multi, "cuts": json.loads(row.cuts_json or "[]")}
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


def next_to_label(s: Session, order: str = "unsure") -> Link | None:
    """Most useful item to label next. 'unsure': scored videos the model is least sure about.
    'multi': known multi-song videos first (audio already on disk before ones needing a
    download), then whatever the model thinks most likely to be multi-song."""
    labelled = set(s.scalars(select(TrainingLabel.link_id).where(TrainingLabel.task == TASK)).all())
    waiting = _skipped_waiting(s, len(labelled))
    scores = {row.link_id: row.p_multi or 0.0 for row in s.scalars(
        select(DetectorScore).where(DetectorScore.status == "scored")).all()}
    if order == "multi":
        ids = sorted(_known_multi() - labelled,
                     key=lambda i: (not (AUDIO_DIR / f"{i}.mp3").exists(), -scores.get(i, 0.0)))
        ids += sorted((i for i in scores if i not in labelled), key=lambda i: -scores[i])
    else:
        threshold = ((model.meta() or {}).get("threshold", 0.5))
        ids = sorted((i for i in scores if i not in labelled), key=lambda i: abs(scores[i] - threshold))
    # Skipped ones keep their place and come back once enough others have been labelled. If
    # they're all that's left, show them anyway rather than an empty page.
    for link_id in [i for i in ids if i not in waiting] + [i for i in ids if i in waiting]:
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
    if row is None:
        row = TrainingLabel(link_id=link_id, task=TASK)
        s.add(row)
    data: dict = {"cuts": []}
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
    step = max(1, int(round(0.25 / features.FRAME_S)))
    energy = mel.mean(axis=1)
    n = energy.size // step
    pooled = energy[: n * step].reshape(n, step).mean(axis=1) if n else np.zeros(0)
    if pooled.size:
        pooled = (pooled - pooled.min()) / max(float(pooled.max() - pooled.min()), 1e-6)
    out.update(duration=mel.shape[0] * features.FRAME_S, energy=[round(float(v), 3) for v in pooled],
               energy_step=step * features.FRAME_S, probs=[], cuts=[], p_multi=None)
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
