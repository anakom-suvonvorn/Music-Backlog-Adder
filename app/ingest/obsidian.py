"""Obsidian note parser.

Handles markdown links `[title](url)`, bare URLs (sometimes with a trailing
context note the user wrote, e.g. "https://... cool violin"), and plain-text
song names.

Multi-line note: the actual data is overwhelmingly one item per line, and
consecutive lines are usually *separate* songs (e.g. three song names in a row),
not one wrapped item. So we parse one item per non-empty line. Genuinely
wrapped multi-line lyrics are rare here and are left to the classifier to merge
later (the safer direction than over-merging the common case).
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator

from app.ingest.base import ParsedMention
from app.normalize.urls import MD_LINK_RE, URL_RE

# Lines that are note metadata / headings we skip entirely.
SKIP_RE = re.compile(r"^\s*(#|Type:|Status:|Tags:|\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}\s*$)")


def _split_bare_url_note(line: str) -> tuple[str, str | None]:
    """For a bare-URL line, separate the URL from any trailing context note."""
    m = URL_RE.search(line)
    if not m:
        return line.strip(), None
    url = m.group(0).rstrip(".,;")
    trailing = line[m.end():].strip()
    return url, (trailing or None)


def read_line(line: str) -> tuple[str, str | None]:
    """One note line -> (the item's text, a trailing note or None). Also used by Quick add."""
    if MD_LINK_RE.search(line):
        return line.strip(), None  # markdown link: whole line as raw_text
    if URL_RE.search(line):
        return _split_bare_url_note(line)
    return line.strip(), None


def parse(path: str) -> Iterator[ParsedMention]:
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    # Key each item by its CONTENT (with a per-text duplicate index), NOT its line
    # number — so inserting new items anywhere in the file doesn't shift existing
    # items' identities and re-import stays idempotent.
    dup_index: Counter[str] = Counter()
    for i, line in enumerate(lines, start=1):
        if not line.strip() or SKIP_RE.match(line):
            continue

        raw, note = read_line(line)
        idx = dup_index[raw]
        dup_index[raw] += 1
        yield ParsedMention(raw_text=raw, line_ref=i, user_note=note, occurrence_key=f"{raw}#{idx}")
