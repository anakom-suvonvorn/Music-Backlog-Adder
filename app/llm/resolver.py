"""Single LLM entry point.

`llm_resolve()` is the seam every fuzzy step goes through. It honors the
`llm_mode` setting (pure_only | local | api | auto) and memoizes results in the
`llm_cache` table. In Phase 1 only `pure_only` is wired (always returns None,
signalling "no LLM available -> escalate to manual"); the local (Ollama) and
api (Anthropic) backends land in Phase 3 behind this same signature.
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import LlmCache
from app.db.session import get_setting

# Effort tiers a task can require (mirrors models.TIER_*).
TIER_LOCAL = 1
TIER_API = 2


def _input_hash(task_type: str, payload: dict) -> str:
    raw = task_type + "|" + json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _route(mode: str, difficulty: float, threshold: float) -> str | None:
    """Decide which backend to use, or None to skip LLM entirely."""
    if mode == "pure_only":
        return None
    if mode == "local":
        return "local"
    if mode == "api":
        return "api"
    if mode == "auto":
        return "api" if difficulty >= threshold else "local"
    return None


def _backend_chain(mode: str, difficulty: float, threshold: float) -> list[str]:
    """Ordered backends to try. In `auto`, fall back to the other path if the
    preferred one is unavailable/fails."""
    primary = _route(mode, difficulty, threshold)
    if primary is None:
        return []
    if mode == "auto":
        return ["api", "local"] if primary == "api" else ["local", "api"]
    return [primary]


def llm_resolve(
    s: Session,
    task_type: str,
    payload: dict,
    *,
    difficulty: float = 0.5,
) -> dict | None:
    """Run a fuzzy task through the configured LLM path, with caching.

    Returns the parsed result dict, or None if no LLM is available/enabled
    (caller should then mark the item needs_manual).
    """
    h = _input_hash(task_type, payload)
    cached = s.scalar(select(LlmCache).where(LlmCache.input_hash == h))
    if cached:
        return json.loads(cached.result_json)

    mode = get_setting(s, "llm_mode", "pure_only") or "pure_only"
    threshold = float(get_setting(s, "llm_difficulty_threshold", "0.6") or 0.6)

    for backend in _backend_chain(mode, difficulty, threshold):
        result = _dispatch(backend, task_type, payload)
        if result is not None:
            s.add(LlmCache(input_hash=h, task_type=task_type,
                           input_json=json.dumps(payload, ensure_ascii=False),
                           result_json=json.dumps(result, ensure_ascii=False),
                           mode_used=backend))
            return result
    return None


def _dispatch(backend: str, task_type: str, payload: dict) -> dict | None:
    """Backend dispatch. Stubbed until Phase 3."""
    if backend == "local":
        try:
            from app.llm import local_ollama  # noqa: F401

            return local_ollama.run(task_type, payload)
        except Exception:
            return None
    if backend == "api":
        try:
            from app.llm import api_anthropic  # noqa: F401

            return api_anthropic.run(task_type, payload)
        except Exception:
            return None
    return None
