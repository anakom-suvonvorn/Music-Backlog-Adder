"""What each runtime setting may hold, and saving one setting at a time (D44 UI rebuild).

Settings saves every setting the moment it changes (POST /settings/set), so each value
is checked here first: a choice must be one of its options, a number must parse and sit inside its
range. Where each one is on the page, and its name: settings_page.py.
"""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.db.session import set_setting

BOOL = ("true", "false")

# key: ("choice", options) | ("number", lo, hi) | ("whole", lo, hi) | ("text", max_len[, "may be empty"]) | ("levels", depth, max)
SPEC: dict[str, tuple] = {
    # The look
    "ui_theme": ("choice", ("tomato", "lime")),
    "ui_mode": ("choice", ("light", "dark", "system")),
    # Review, labelling, the Dashboard
    "already_in_behavior": ("choice", ("confirm", "skip")),
    "picker_stepdown": ("number", 0.0, 0.99),
    "pick_age_bias": ("number", -1.0, 1.0),        # Review's "Random leans to" (also on the Dashboard)
    "pick_model": ("choice", ("multiply", "tiers")),
    "line_sender_name": ("text", 100, "may be empty"),
    "pick_send_power": ("number", 0.0, 3.0),
    "pick_age_by": ("choice", ("time", "order")),
    "pick_dup_bonus": ("number", 0.0, 10.0),
    "pick_already_in_factor": ("number", 0.01, 1.0),   # never 0: a song must still be able to come up
    "skip_delay_mode": ("choice", ("items", "minutes", "off")),
    "skip_delay_value": ("whole", 0, 100000),
    "label_skip_after": ("whole", 0, 10000),
    "text_scores_per_min": ("whole", 0, 600),
    "others_mode": ("choice", ("threshold", "coverage")),
    "others_threshold": ("number", 0.0, 0.5),
    "others_coverage": ("number", 0.05, 1.0),
    "others_buffer": ("number", 0.0, 1.0),
    "keep_sound": ("choice", ("all", "30days")),
    # Finding songs
    "shazam_gap_s": ("number", 1.0, 60.0),
    "read_labels": ("choice", BOOL),
    "ig_label_gap_s": ("number", 2.0, 120.0),
    "ig_label_quiet_min": ("whole", 10, 1440),
    "listen_max": ("whole", 1, 30),
    "listen_gap_s": ("number", 5.0, 120.0),
    "listen_rest_s": ("number", 4.0, 120.0),
    "after_wrong": ("choice", ("look", "ask")),
    "after_multiple": ("choice", ("run", "ask")),
    "retry_batch": ("whole", 1, 1000),
    "unsure_songs": ("choice", ("mixed", "hidden")),
    "predict_several": ("choice", BOOL),
    "long_video_min": ("whole", 5, 180),
    "sound_check": ("choice", BOOL),
    "sound_points": ("whole", 15, 500),
    "sound_points_jump": ("whole", 5, 500),
    "sound_try_songs": ("whole", 1, 5),
    "search_first": ("whole", 1, 10),
    "search_wide": ("whole", 5, 50),
    "redo_try_songs": ("whole", 1, 20),
    "stuck_min": ("whole", 0, 240),
    "names_per_min": ("whole", 0, 120),
    "dedup_match_mode": ("choice", ("videoid", "videoid_name")),
    "auto_add_enabled": ("choice", BOOL),
    "auto_add_threshold": ("number", 0.0, 1.0),
    "llm_mode": ("choice", ("pure_only", "local", "api", "auto")),
    "llm_difficulty_threshold": ("number", 0.0, 1.0),
    "llm_local_model": ("text", 100),
    "ms_ocr_fps": ("number", 0.1, 10.0),
    "ms_ocr_max_frames": ("whole", 1, 1000),
    "ms_shazam_mode": ("choice", ("smart", "exhaustive")),
    "ms_comment_levels": ("levels", 3, 500),
    "ms_comment_sort": ("choice", ("top", "new")),
    "ms_comment_chars": ("whole", 500, 50000),
    "ms_gap_skip": ("choice", BOOL),
    "ms_use_marks": ("choice", BOOL),
    "ms_clip_in_part": ("choice", BOOL),
    "ms_auto_run_marked": ("choice", BOOL),
    "ms_screen_enabled": ("choice", BOOL),
    "ms_screen_gap_s": ("whole", 1, 86400),
    "ms_auto_run": ("choice", BOOL),
    "ms_auto_daily_limit": ("whole", 0, 10000),
    "ms_auto_min_hit_rate": ("number", 0.0, 1.0),
}


def check(key: str, value: str) -> tuple[str | None, str | None]:
    """(clean value, None) or (None, why it can't be saved)."""
    spec = SPEC.get(key)
    if not spec:
        return None, "That setting can't be changed here."
    value = (value or "").strip()
    kind = spec[0]
    if kind == "choice":
        return (value, None) if value in spec[1] else (None, "That isn't one of the options.")
    if kind == "levels":  # "50,10,3": up to `depth` widths, each 1..max or "all" (comment-tree's format)
        parts = [p.strip().lower() for p in value.split(",")]
        ok = 0 < len(parts) <= spec[1] and all(p == "all" or (p.isdigit() and 1 <= int(p) <= spec[2])
                                                for p in parts)
        return ((",".join(parts), None) if ok else
                (None, f"Write up to {spec[1]} numbers with commas, like 50,10,3 (each 1 to {spec[2]}, or all)."))
    if kind == "text":
        return (value, None) if (value or len(spec) > 2) and len(value) <= spec[1] else (None, "Fill this in (it can't be empty).")
    try:
        n = float(value)
    except ValueError:
        return None, "That needs to be a number."
    lo, hi = spec[1], spec[2]
    if kind == "whole":
        if n != int(n):
            return None, "That needs to be a whole number."
        n = int(n)
    if not lo <= n <= hi:
        return None, f"Pick a number from {lo:g} to {hi:g}."
    return (str(n) if kind == "whole" else f"{n:g}"), None


def save(s: Session, key: str, value: str) -> dict:
    clean, why = check(key, value)
    if why:
        return {"ok": False, "error": why}
    set_setting(s, key, clean)
    return {"ok": True, "value": clean}


def save_shazam_passes(s: Session, pairs: list) -> dict:
    """The Shazam window passes: [[window_s, stride_s], ...], each a whole number of seconds > 0."""
    clean = []
    for p in pairs or []:
        try:
            w, st = int(float(p[0])), int(float(p[1]))
        except (TypeError, ValueError, IndexError):
            continue
        if 0 < w <= 120 and 0 < st <= 120:
            clean.append([w, st])
    if not clean:
        return {"ok": False, "error": "Keep at least one pass (for example 10 s clips every 5 s)."}
    set_setting(s, "ms_shazam_windows", json.dumps(clean))
    return {"ok": True, "value": clean}
