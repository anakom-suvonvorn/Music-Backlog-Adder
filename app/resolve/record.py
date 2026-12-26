"""The record: what the finder did for an item, step by step (table `item_steps`)."""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ItemStep, Link
from app.resolve import reasons

# Raise this when the way songs are found changes, so old and new results can be told apart.
# 1 = everything before the record existed (those items have no version stored).
FINDER_VERSION = 4


def add(s: Session, link_id: int, step: str, result: str, reason: str | None = None, **data) -> None:
    data = {k: v for k, v in data.items() if v is not None}
    s.add(ItemStep(link_id=link_id, finder_version=FINDER_VERSION, step=step, result=result, reason=reason,
                   data_json=json.dumps(data, ensure_ascii=False) if data else None))


def _as_dict(r: ItemStep) -> dict:
    return {"step": r.step, "result": r.result, "reason": r.reason, "when": r.created_at,
            "version": r.finder_version, **(json.loads(r.data_json) if r.data_json else {})}


def steps(s: Session, link_id: int) -> list[dict]:
    """Everything done for an item, oldest first."""
    return [_as_dict(r) for r in s.scalars(select(ItemStep).where(ItemStep.link_id == link_id).order_by(ItemStep.id))]


# --- In words: "What was tried" on Review and in the Manual bin -----------------------------------------

_OLD = {"ig_reel": "Shazam heard one piece in the middle, then the caption was read", "yt_video": "Only the title was read",
        "yt_shorts": "Only the title was read", "ig_post": "Tried to open it as a video"}
_SOUND = {"lines_up": "same sound", "no": "the sound doesn't line up", "not_checked": "the sound couldn't be compared",
          "same_video": "it's the video itself"}
_SKIP = {"sure", "finished", "multi_auto"}


def _name(d: dict) -> str:
    return f"{d['title']}{' by ' + d['artist'] if d.get('artist') else ''}" if d.get("title") else ""


def _line(d: dict) -> str:
    step, result, song = d["step"], d["result"], _name(d)
    why = reasons.TEXT.get(d.get("reason"), "")
    if step == "label" and d.get("mix"):
        return f"Song label: a mix of {d['mix']} songs"
    if step == "label":
        return f"Song label: {song}" if song else "Song label: none" if result == "none" else "Song label: couldn't be read"
    if step == "share":
        return "The share link couldn't be opened"
    if step in ("download", "sound"):
        return "Got the sound" if result == "ok" else "Couldn't get the sound"
    if step == "ytmusic":
        word = _SOUND.get(d.get("sound"))
        return ("YouTube Music: search didn't work" if result == "failed" else f"YouTube Music: nothing for {d.get('song')}" if result == "none"
                else f"YouTube Music: you picked {d.get('got') or 'another result'}" if d.get("word") == "picked"
                else f"YouTube Music: searched for {d.get('song')}, got {d.get('got') or 'a result'}" + (f" ({word})" if word else ""))
    if step in ("title", "caption"):
        what = step.capitalize()
        if result == "failed":
            return f"{what}: couldn't be read"
        return f"{what}: {song}" + (", but the sound doesn't line up" if result == "none" else "") if song else f"{what}: names no song"
    return {"search": f"Searched again for {song}: " + (f"{d.get('count', 0)} other results, one fits" if result == "song" else f"none of {d.get('count', 0)} other results fits"),
            "others": f"Other YouTube Music results: {song or 'none lines up'}", "chapters": "Chapters: " + ("one song each" if result == "song" else "none"),
            "several": f"Also heard: {song}", "again": "Started all over", "text": "Searched for your text", "version": f"Another version: {song or 'none found'}",
            "ai": "AI helper: " + ("named songs" if result == "song" else "nothing")}.get(step, why or step)


def in_words(link: Link, steps: list[dict]) -> dict:
    """{lines: [{text, state: song|none|failed|ok, why}], stopped}: what the finder did, for people."""
    lines: list[dict] = []
    if (link.finder_version or 1) == 1 and not (steps and steps[0]["version"] == 1) and link.kind in _OLD:
        lines.append({"text": "Old finder: " + _OLD[link.kind], "state": "none", "why": ""})
    called = {ls.song.ytmusic_video_id: ls.song.yt_title for ls in link.link_songs}  # for older records
    for d in steps:
        if d["step"] == "ytmusic" and not d.get("got"):
            d = {**d, "got": called.get(d.get("video"))}
        if d["step"] in _SKIP:
            continue
        if d["step"] == "shazam":  # pieces that gave the same answer go on one line
            at = f"{int(d['at'] // 60)}:{int(d['at'] % 60):02d}" if isinstance(d.get("at"), (int, float)) else "?"
            said = {"song": _name(d), "blocked": f"{_name(d)} (you rejected it)", "none": "nothing", "failed": "no answer"}[d["result"]]
            state = "none" if d["result"] == "blocked" else d["result"]
            if lines and lines[-1].get("said") == said:
                lines[-1]["spots"].append(at)
            else:
                lines.append({"said": said, "spots": [at], "state": state, "why": ""})
            lines[-1]["text"] = f"Shazam at {', '.join(lines[-1]['spots'])}: {said}"
            continue
        text = _line(d)
        if lines and lines[-1]["text"] == text:
            continue
        lines.append({"text": text, "state": d["result"], "why": reasons.TEXT.get(d["reason"], "") if d["result"] == "failed" else ""})
    return {"lines": [{k: ln[k] for k in ("text", "state", "why")} for ln in lines], "stopped": reasons.TEXT.get(link.stop_reason, "")}


def views(s: Session, links: list[Link]) -> dict[int, dict]:
    by: dict[int, list] = {lk.id: [] for lk in links}
    for r in s.scalars(select(ItemStep).where(ItemStep.link_id.in_(by)).order_by(ItemStep.id)):
        by[r.link_id].append(_as_dict(r))
    return {lk.id: in_words(lk, by[lk.id]) for lk in links}
