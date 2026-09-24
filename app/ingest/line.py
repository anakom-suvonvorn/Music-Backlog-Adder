"""LINE chat export parser.

Format observed in the export:
    2025.11.12 Wednesday          <- date header
    00:54 Anakom <body>           <- a message (body is text or a URL)
    <continuation line>           <- belongs to the previous message
    03:12 Message unsent.         <- skip

Send-count matters (the user re-sends things they want more), but LINE only
records minute granularity, so two identical messages in the same minute would
hash-collide. We disambiguate with a per-(timestamp, body) duplicate index that
is stable across re-exports (history is append-only and order-preserving), so
re-import stays idempotent while still counting every send.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator

from app.ingest.base import ParsedMention

DATE_RE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2})\s+\w+\s*$")
MSG_RE = re.compile(r"^(\d{2}:\d{2})\s+Anakom\s+(.*)$", re.DOTALL)
UNSENT_RE = re.compile(r"^\d{2}:\d{2}\s+Message unsent\.\s*$")


def parse(path: str) -> Iterator[ParsedMention]:
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    current_date: str | None = None
    dup_index: Counter[tuple[str, str]] = Counter()
    pending: ParsedMention | None = None
    pending_ts: str | None = None  # "date time" for the pending message

    def finalize(m: ParsedMention | None) -> Iterator[ParsedMention]:
        if m is None:
            return
        body = m.raw_text.strip()
        if not body:
            return
        key = (m.msg_timestamp or "", body)
        idx = dup_index[key]
        dup_index[key] += 1
        m.raw_text = body
        m.occurrence_key = f"{m.msg_timestamp}#{idx}"
        yield m

    for i, line in enumerate(lines, start=1):
        date_m = DATE_RE.match(line)
        if date_m:
            yield from finalize(pending)
            pending = None
            current_date = f"{date_m.group(1)}.{date_m.group(2)}.{date_m.group(3)}"
            continue

        if UNSENT_RE.match(line):
            yield from finalize(pending)
            pending = None
            continue

        msg_m = MSG_RE.match(line)
        if msg_m:
            yield from finalize(pending)
            time = msg_m.group(1)
            ts = f"{current_date} {time}" if current_date else time
            pending = ParsedMention(
                raw_text=msg_m.group(2),
                line_ref=i,
                msg_timestamp=ts,
            )
            pending_ts = ts
            continue

        # Continuation of the previous message (multi-line body).
        if pending is not None and line.strip():
            pending.raw_text += "\n" + line

    yield from finalize(pending)
