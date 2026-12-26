"""Labelling goals ("Where is each song?", D64): one choice that sets every other pick to what is most
useful to label for one of the models. The picks stay the only thing that's stored (`label_filters`): a goal
is just a name for a set of picks, so changing one of them by hand is never hidden behind a goal's name.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db.session import get_setting, set_setting
from app.multisong.detector.service import LabelFilter

OWN_PICKS = "own"      # shown when the picks are no goal's
_MINE = "mine:"        # + the name of a goal the owner saved


@dataclass(frozen=True)
class Goal:
    name: str
    how: str           # what to do with each video, shown under the picks
    picks: LabelFilter


GOALS = {
    "verdict": Goal("Several songs or not",
                    "One click for each video: multiple songs, or just one. These are the ones the model is least sure about, "
                    "so each answer teaches it the most.",
                    LabelFilter(sort="unsure")),
    "text": Goal("Titles and captions",
                 "One click for each video, as above. These are the ones whose title and caption are hardest to judge, "
                 "which is what the text model learns from. Judge the video, not the text.",
                 LabelFilter(sort="text")),
    "changes": Goal("Where songs change",
                    "Mark every song from its first to its last second. Where two songs touch is what the model learns, "
                    "so take a moment to get that line right.",
                    LabelFilter(sort="known", guess="multi")),
    "nomusic": Goal("No music",
                    "Mark only the parts with a song, also when it's just one. Everything you leave open counts as no music. "
                    "These videos have both.",
                    LabelFilter(sort="random", talk="mixed")),
    "same": Goal("Same song or another",
                 "Mark every song, and give a song that comes back the same number as before. Longer videos, where that "
                 "happens most. The app doesn't use this model yet, so the other goals help more.",
                 LabelFilter(sort="known", guess="multi", min_minutes=1)),
    "finish": Goal("Finish the quick ones",
                   "You already said multiple songs or one song here. Mark where each song is, and the same video also "
                   "teaches song changes and no music.",
                   LabelFilter(sort="likely", state="nomarks")),
}


def mine(s: Session) -> dict[str, Goal]:
    """The goals the owner saved, {key: Goal}."""
    try:
        rows = json.loads(get_setting(s, "label_goals", "") or "[]")
    except ValueError:
        rows = []
    return {_MINE + r["name"]: Goal(r["name"], "Your own goal.", LabelFilter.from_params(r.get("picks") or {}))
            for r in rows if isinstance(r, dict) and r.get("name")}


def every(s: Session) -> dict[str, Goal]:
    return {**GOALS, **mine(s)}


def current(s: Session, f: LabelFilter) -> str:
    """The goal these picks are, or OWN_PICKS."""
    return next((k for k, g in every(s).items() if g.picks == f), OWN_PICKS)


def _store(s: Session, goals: dict[str, Goal]) -> None:
    set_setting(s, "label_goals", json.dumps([{"name": g.name, "picks": json.loads(g.picks.to_json())}
                                              for g in goals.values()], ensure_ascii=False))


def save(s: Session, name: str, f: LabelFilter) -> str | None:
    """Keep these picks as a goal of your own; the same name again replaces it. Returns what's wrong, if anything."""
    name = " ".join(name.split())[:40]
    if not name:
        return "Give the goal a name first."
    if any(name.lower() == g.name.lower() for g in GOALS.values()):
        return f'"{name}" is one of the app\'s own goals. Pick another name.'
    if (same := current(s, f)) != OWN_PICKS:
        return f'These picks are already the goal "{every(s)[same].name}".'
    keep = {k: g for k, g in mine(s).items() if g.name.lower() != name.lower()}
    _store(s, {**keep, _MINE + name: Goal(name, "", f)})
    return None


def delete(s: Session, key: str) -> None:
    _store(s, {k: g for k, g in mine(s).items() if k != key})
