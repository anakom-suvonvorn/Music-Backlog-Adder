"""Shared types for ingest parsers.

A parser reads one source file and yields ParsedMention objects. The runner
(runner.py) is responsible for content-hash idempotency, persistence, and
normalize/dedup into links — parsers stay pure and source-specific.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass
class ParsedMention:
    raw_text: str
    line_ref: int | None = None
    msg_timestamp: str | None = None  # source-local, free-form (e.g. "2025.11.12 00:54")
    user_note: str | None = None      # trailing context the user wrote (Obsidian)
    # Stable per-occurrence key fragment. LINE uses timestamp (idempotent across
    # re-exports where line numbers shift); note files use the line number.
    occurrence_key: str | None = None

    def content_hash(self, source_key: str) -> str:
        """Idempotency key for one occurrence. `source_key` is the source's STABLE id
        (not its file path) so moving/renaming a source file never breaks re-import
        dedup. Two sources with an identical line still differ (different id)."""
        key = self.occurrence_key or (self.msg_timestamp or f"L{self.line_ref}")
        raw = f"{source_key}|{key}|{self.raw_text}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()
