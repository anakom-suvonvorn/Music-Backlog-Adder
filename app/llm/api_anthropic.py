"""API LLM backend via Anthropic (Claude Haiku — cheap, used only for the hardest
items in `auto` mode, or always in `api` mode).

Key resolution: ANTHROPIC_API_KEY env var, else a local `anthropic_key.txt` file.
Returns the parsed JSON result dict, or None on failure.
"""
from __future__ import annotations

import os

from app import config
from app.llm import prompts

DEFAULT_MODEL = "claude-haiku-4-5-20251001"


def _api_key() -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key.strip()
    if config.ANTHROPIC_KEY_PATH.exists():
        return config.ANTHROPIC_KEY_PATH.read_text(encoding="utf-8").strip() or None
    return None


def available() -> tuple[bool, str]:
    if _api_key():
        return True, "key set"
    return False, "no API key"


def _model() -> str:
    try:
        from app.db.session import get_session, get_setting
        with get_session() as s:
            return get_setting(s, "llm_api_model", DEFAULT_MODEL) or DEFAULT_MODEL
    except Exception:
        return DEFAULT_MODEL


def run(task_type: str, payload: dict) -> dict | None:
    key = _api_key()
    if not key:
        return None
    user = prompts.build_user_prompt(task_type, payload)
    if user is None:
        return None
    try:
        import anthropic
    except Exception:
        return None
    try:
        client = anthropic.Anthropic(api_key=key)
        resp = client.messages.create(
            model=_model(),
            max_tokens=1024,
            system=prompts.system_prompt(),
            messages=[{"role": "user", "content": user}],
        )
        content = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    except Exception:
        return None
    return prompts.parse(task_type, content)
