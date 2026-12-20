"""Prompt building + result parsing for the LLM tasks, shared by the local
(Ollama) and API (Anthropic) backends so they stay consistent.

Every task asks for strict JSON so a small local model can be parsed reliably.
Tasks:
  - clean_query:     messy note/lyric -> a searchable song query (+ title/artist)
  - multi_song:      a video that contains multiple songs -> list of songs
  - classify_music:  is this text about a song, or a tip/note?
"""
from __future__ import annotations

import json
import re

_SYSTEM = (
    "You identify songs from messy user notes about music. "
    "Always reply with ONLY a single JSON object, no prose, no markdown."
)

_TEMPLATES = {
    "clean_query": (
        'The user jotted a note that refers to a song (it may be a lyric fragment, '
        'a partial/garbled title, a mojibake transcription, or a description). '
        'Turn it into the best YouTube Music search query for the intended song.\n'
        'Note: {text!r}\n'
        'Reply JSON: {{"query": <search string>, "title": <song title or null>, '
        '"artist": <artist or null>, "confidence": <0..1>}}. '
        'If it is clearly not about a specific song, set "query" to null.'
    ),
    "multi_song": (
        'This video features MULTIPLE songs (it could be a compilation, mix, tier list, '
        'ranking, recommendations, album rundown, "songs in X" video, etc.). From its '
        'title and description, extract every individual song mentioned.\n'
        'Title: {title!r}\nDescription: {description!r}\n'
        'Reply JSON: {{"songs": [{{"title": <song>, "artist": <artist or null>}}, ...]}}. '
        'Only include real songs you can identify; empty list if none.'
    ),
    "songs_from_evidence": (
        'A short video features one or more songs. Tools gathered the evidence below. '
        'Your job: list EVERY distinct song the video features, using ALL three sources.\n'
        'TREAT THESE AS REAL SONGS:\n'
        '- ON-SCREEN TEXT (OCR): videos like this usually DISPLAY each song title on screen '
        '(a timeline or a grid/list). These captions ARE the answer — extract every song '
        'title shown, even if Shazam did not catch it. A single title is often split across '
        'fragments within one frame, e.g. "IT\'S | RAINING | NEVERTHELESS" = the song '
        '"It\'s Raining Nevertheless", and "UNDER | HEROINE" = "Under Heroine". Join the '
        'fragments back into the full title.\n'
        '- SHAZAM hits (real audio matches) and song names in COMMENTS.\n'
        'DO NOT treat these as songs (they are noise): dates/months/years (e.g. "MAY 2023", '
        '"APRIL2024"), view/like counts (e.g. "9.6 MILLION", "22MILLION"), and UI/app labels and other unrelated text '
        '("REMOVED FROM SPOTIFY", "YT CHANNEL", "COMMENT DOWN BELOW", "Add to playlist"), '
        'hashtags and usernames.\n'
        'Do NOT invent a song that appears in NONE of the evidence. Merge duplicates (the '
        'same song may appear in OCR and Shazam, or in both English and original-language '
        'titles — keep one entry, prefer the clearer title).\n'
        'Video title: {title!r}\n'
        'Video caption/description: {caption!r}\n'
        'Uploader: {uploader!r}\n'
        'Viewer comments (most liked first; a reply is indented under the comment it answers; '
        '[N likes] / [N] = its likes; often someone answers "what song is this?" in the replies): '
        '{comments}\n'
        'On-screen text (OCR), raw per frame in time order, keyed by frame (the same '
        'caption usually repeats across consecutive frames): {ocr}\n'
        'Audio fingerprint (Shazam) hits: {shazam}\n'
        'Reply JSON: {{"songs": [{{"title": <song>, "artist": <artist or null>, '
        '"source": <"comments"|"ocr"|"shazam"|"combined">, "confidence": <0..1>}}], '
        '"reasoning": <one short sentence>}}.'
    ),
    "classify_music": (
        'Decide whether this note is about a specific piece of music to listen to/'
        'save, versus a general tip, reminder, or non-music note.\n'
        'Note: {text!r}\n'
        'Reply JSON: {{"is_music": true|false}}.'
    ),
}


def system_prompt() -> str:
    return _SYSTEM


def build_user_prompt(task_type: str, payload: dict) -> str | None:
    tmpl = _TEMPLATES.get(task_type)
    if tmpl is None:
        return None
    safe = {k: (v if v is not None else "") for k, v in payload.items()}
    try:
        return tmpl.format(**safe)
    except KeyError:
        return None


def parse(task_type: str, raw: str) -> dict | None:
    """Extract the JSON object from a model reply."""
    if not raw:
        return None
    # Grab the first {...} block (handles stray prose / code fences).
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
