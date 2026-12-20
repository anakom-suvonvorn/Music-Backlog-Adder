"""Final combine: given ALL the gathered evidence, decide the song list in one LLM
pass. Prefers the Claude API (capable enough to untangle messy multi-song OCR, grids,
and noise); falls back to the local Ollama model, then to the raw Shazam hits. Records
the exact backend + prompt + raw output so the debug screen can show it."""
from __future__ import annotations

import json


def combine(evidence: dict) -> dict:
    """evidence = {meta:{title,caption,uploader}, comments:[...], comments_text, ocr:{frame_i:txt},
    shazam:[{title,artist,at}]}.
    Returns {songs, reasoning, llm_model, llm_input, llm_output}."""
    meta = evidence.get("meta") or {}
    payload = {
        "title": meta.get("title") or "",
        "caption": (meta.get("caption") or "")[:500],
        "uploader": meta.get("uploader") or "",
        # D52: the comment tree as indented lines (already cut to the character budget); old path: 25 texts
        "comments": evidence.get("comments_text") or json.dumps(evidence.get("comments", [])[:25],
                                                                ensure_ascii=False),
        "ocr": json.dumps(evidence.get("ocr", {}), ensure_ascii=False),
        "shazam": json.dumps(evidence.get("shazam", []), ensure_ascii=False),
    }
    from app.llm import api_anthropic, local_ollama, prompts
    user = prompts.build_user_prompt("songs_from_evidence", payload)

    model, raw = None, None
    # Prefer the API (best at this reasoning); fall back to local Ollama.
    if api_anthropic.available()[0]:
        model = api_anthropic._model()
        raw = api_anthropic.run("songs_from_evidence", payload)
    elif local_ollama.ensure_running() and local_ollama.available()[0]:
        model = local_ollama._model()
        raw = local_ollama.run("songs_from_evidence", payload)
    else:
        # No LLM — fall back to the raw Shazam hits (already real songs).
        songs = [{"title": s["title"], "artist": s.get("artist"), "source": "shazam",
                  "confidence": 0.7} for s in evidence.get("shazam", [])]
        return {"songs": songs, "reasoning": "no LLM available; using Shazam hits only",
                "llm_model": None, "llm_input": user, "llm_output": None}

    songs = (raw or {}).get("songs", []) if isinstance(raw, dict) else []
    return {
        "songs": songs,
        "reasoning": (raw or {}).get("reasoning") if isinstance(raw, dict) else None,
        "llm_model": model,
        "llm_input": user,
        "llm_output": raw,
    }
