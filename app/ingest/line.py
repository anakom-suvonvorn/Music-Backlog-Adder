"""LINE chat export parser (PC and phone layouts, any sender; D53).

LINE's PC app exports:
    2025.11.12 Wednesday          <- date header
    00:54 Anakom <body>           <- a message: time, sender, body (spaces)
    <continuation line>           <- belongs to the previous message
    03:12 Message unsent.         <- skip

The phone apps export (checked on the owner's 2026-12-21 samples):
    [LINE] Chat history with X    <- header lines, ignored
    Saved on: 21/12/2569 BE, 13:29
    Mon, 26/01/2569 BE            <- date header: day first; "BE" = Thai Buddhist year (CE + 543)
    20:34<TAB>Anakom<TAB><body>   <- a message (tabs)
    19:48<TAB>Anakom<TAB>"line 1  <- a multi-line body is quoted and may contain blank lines
    line 2"

Only one person's messages are items: `sender` (setting `line_sender_name`), or, when that's empty,
whoever sent the most messages in the file (a chat with yourself, or a group of one), never the person
a phone export's header says the chat is "with". Media
placeholders ("[Photo]", "[Sticker]"…) are skipped.

Send-count matters (the user re-sends things they want more), but LINE only records minute
granularity, so two identical messages in the same minute would hash-collide. We disambiguate with
a per-(timestamp, body) duplicate index that is stable across re-exports (history is append-only and
order-preserving), so re-import stays idempotent while still counting every send. Timestamps are
always written "YYYY.MM.DD HH:MM" whatever the layout (item_dates reads that form), so the PC file's
keys are exactly what they were before D53.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.ingest.base import ParsedMention

PC_DATE_RE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2})\s+\S+\s*$")
PHONE_DATE_RE = re.compile(r"^[^\d\s,]+,\s*(\d{1,2})/(\d{1,2})/(\d{4})(\s*BE)?\s*$")
TAB_MSG_RE = re.compile(r"^(\d{1,2}:\d{2})\t([^\t]*)\t(.*)$", re.DOTALL)
SPACE_MSG_RE = re.compile(r"^(\d{1,2}:\d{2})\s+(.*)$", re.DOTALL)
UNSENT_RE = re.compile(r"^\d{1,2}:\d{2}\s+Message unsent\.\s*$")
PLACEHOLDER_RE = re.compile(r"^\[[A-Za-z ]{2,20}\]$")   # [Photo], [Sticker], [File], [Video]…
HEADER_WITH_RE = re.compile(r"^\[LINE\] Chat history with (.+?)\s*$")   # phone 1-to-1 chat: names the OTHER person


@dataclass
class _Msg:
    ts: str
    sender: str
    body: str
    line_ref: int


@dataclass
class ReadInfo:
    """What a read found, for Settings and the import message: who was read and who else was there."""
    sender: str = ""
    detected: bool = False                         # the sender was worked out, not set
    senders: Counter = field(default_factory=Counter)   # every sender's message count
    kept: int = 0


def _date(line: str) -> str | None:
    m = PC_DATE_RE.match(line)
    if m:
        return f"{m.group(1)}.{m.group(2)}.{m.group(3)}"
    m = PHONE_DATE_RE.match(line)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if m.group(4) or year > 2400:   # Thai Buddhist era
            year -= 543
        return f"{year:04d}.{month:02d}.{day:02d}"
    return None


def _messages(path: str, known: str | None) -> Iterator[_Msg]:
    """Every message in the file, any sender. In the PC layout (spaces) a sender's name can contain
    spaces, so when the name is known it's matched whole; otherwise the first word is the sender."""
    with open(path, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()
    current_date: str | None = None
    pending: _Msg | None = None
    in_quote = False

    for i, line in enumerate(lines, start=1):
        if in_quote and pending is not None:   # inside a quoted multi-line phone message
            if line.endswith('"'):
                pending.body += "\n" + line[:-1]
                in_quote = False
            else:
                pending.body += "\n" + line
            continue

        d = _date(line)
        if d:
            if pending:
                yield pending
            pending, current_date = None, d
            continue
        if UNSENT_RE.match(line):
            if pending:
                yield pending
            pending = None
            continue

        m = TAB_MSG_RE.match(line)
        if m:
            time, sender, body = m.groups()
        else:
            m = SPACE_MSG_RE.match(line)
            sender = body = ""
            if m:
                time, rest = m.groups()
                if known and rest.startswith(known + " "):
                    sender, body = known, rest[len(known) + 1:]
                elif known and rest == known:
                    sender, body = known, ""
                else:
                    sender, _, body = rest.partition(" ")
        if m and current_date is not None:
            if pending:
                yield pending
            time = time.zfill(5)
            if TAB_MSG_RE.match(line) and body.startswith('"') and not (len(body) > 1 and body.endswith('"')):
                body, in_quote = body[1:], True   # phone layout: a quoted multi-line body starts here
            pending = _Msg(f"{current_date} {time}", sender, body, i)
            continue

        # Continuation of the previous message (multi-line body, PC layout).
        if pending is not None and line.strip():
            pending.body += "\n" + line
    if pending:
        yield pending


def senders(path: str) -> Counter:
    """How many messages each sender has in the file (Settings shows this)."""
    return Counter(m.sender for m in _messages(path, None) if m.sender)


def other_person(path: str) -> str | None:
    """A phone export of a 1-to-1 chat starts "[LINE] Chat history with X": X is the other person."""
    with open(path, encoding="utf-8-sig") as f:
        m = HEADER_WITH_RE.match(f.readline().strip())
    return m.group(1) if m else None


def guess_sender(counts: Counter, other: str | None) -> str:
    """You = whoever sent the most messages, never the person the chat is "with"."""
    for name, _ in counts.most_common():
        if name != other:
            return name
    return ""


def read(path: str, sender: str | None = None) -> tuple[list[ParsedMention], ReadInfo]:
    """The chosen sender's messages as mentions, plus what was found."""
    info = ReadInfo(sender=(sender or "").strip())
    if not info.sender:
        info.senders = senders(path)
        info.sender = guess_sender(info.senders, other_person(path))
        info.detected = True
    out: list[ParsedMention] = []
    dup_index: Counter[tuple[str, str]] = Counter()
    for msg in _messages(path, info.sender or None):
        if not info.detected:
            info.senders[msg.sender] += 1
        if msg.sender != info.sender:
            continue
        body = msg.body.strip()
        if not body or PLACEHOLDER_RE.match(body):
            continue
        key = (msg.ts, body)
        idx = dup_index[key]
        dup_index[key] += 1
        out.append(ParsedMention(raw_text=body, line_ref=msg.line_ref, msg_timestamp=msg.ts,
                                 occurrence_key=f"{msg.ts}#{idx}"))
    info.kept = len(out)
    return out, info


def parse(path: str, sender: str | None = None) -> Iterator[ParsedMention]:
    yield from read(path, sender)[0]
