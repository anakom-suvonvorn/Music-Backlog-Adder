"""iPhone notes parser.

The file is plain-text song names / lyrics / "Title Artist", mixed Thai+English,
one item per non-empty line (the dominant and only pattern in the data). Same
multi-line reasoning as the Obsidian parser: don't over-merge consecutive lines.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterator

from app.ingest.base import ParsedMention


def parse(path: str) -> Iterator[ParsedMention]:
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    # Key each item by its CONTENT (with a per-text duplicate index), NOT its line
    # number — so inserting new items anywhere in the file doesn't shift existing
    # items' identities and re-import stays idempotent. (Same scheme LINE uses.)
    dup_index: Counter[str] = Counter()
    for i, line in enumerate(lines, start=1):
        text = line.strip()
        if not text:
            continue
        idx = dup_index[text]
        dup_index[text] += 1
        yield ParsedMention(raw_text=text, line_ref=i, occurrence_key=f"{text}#{idx}")
