"""One-time: remap iphone/obsidian raw_mention hashes from line-number-based to
content-based occurrence keys (so mid-file insertions no longer duplicate). Idempotent."""
import hashlib

from sqlalchemy import select

from app.db.models import RawMention, SourceFile
from app.db.session import get_session
from app.ingest.runner import PARSERS, _resolve_path

with get_session() as s:
    for src in s.scalars(select(SourceFile).where(SourceFile.kind.in_(["iphone", "obsidian"]))).all():
        parser = PARSERS.get(src.kind)
        path = _resolve_path(src.path)
        updated = total = 0
        for pm in parser(path):
            total += 1
            # OLD stored hash used the line-number key (id-based prefix from prior migration)
            old_h = hashlib.sha256(f"{src.id}|L{pm.line_ref}|{pm.raw_text}".encode()).hexdigest()
            new_h = pm.content_hash(str(src.id))  # new content-based key
            if old_h == new_h:
                continue
            rm = s.scalar(select(RawMention).where(
                RawMention.content_hash == old_h, RawMention.source_file_id == src.id))
            if rm:
                rm.content_hash = new_h
                updated += 1
        print(f"{src.name} ({src.kind}): parsed={total} remapped={updated}")
    s.commit()
