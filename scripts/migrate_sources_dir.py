"""One-time: remap raw_mention content hashes from path-based to source-id-based,
then move the source files into data/sources/ and update their DB paths. Idempotent."""
import hashlib
import os
import shutil

from sqlalchemy import func, select

from app.config import ROOT, SOURCES_DIR
from app.db.models import RawMention, SourceFile
from app.db.session import get_session
from app.ingest.runner import PARSERS, _resolve_path

SOURCES_DIR.mkdir(parents=True, exist_ok=True)

with get_session() as s:
    for src in s.scalars(select(SourceFile)).all():
        parser = PARSERS.get(src.kind)
        old_path_str = src.path
        old_abs = _resolve_path(old_path_str)
        if not parser or not os.path.exists(old_abs):
            print(f"SKIP {src.name}: no parser or file missing ({old_abs})")
            continue
        updated = total = 0
        for pm in parser(old_abs):
            total += 1
            key = pm.occurrence_key or (pm.msg_timestamp or f"L{pm.line_ref}")
            old_h = hashlib.sha256(f"{old_path_str}|{key}|{pm.raw_text}".encode()).hexdigest()
            new_h = hashlib.sha256(f"{src.id}|{key}|{pm.raw_text}".encode()).hexdigest()
            if old_h == new_h:
                continue
            rm = s.scalar(select(RawMention).where(
                RawMention.content_hash == old_h,
                RawMention.source_file_id == src.id))
            if rm:
                rm.content_hash = new_h
                updated += 1
        fname = os.path.basename(old_abs)
        new_abs = str(SOURCES_DIR / fname)
        moved = False
        if os.path.abspath(old_abs) != os.path.abspath(new_abs):
            shutil.move(old_abs, new_abs)
            moved = True
        src.path = os.path.relpath(new_abs, ROOT).replace("\\", "/")
        print(f"{src.name}: parsed={total} remapped={updated} moved={moved} -> {src.path}")
    s.commit()

print("--- verify ---")
with get_session() as s:
    for src in s.scalars(select(SourceFile)).all():
        cnt = s.scalar(select(func.count()).select_from(RawMention)
                       .where(RawMention.source_file_id == src.id))
        ok = os.path.exists(_resolve_path(src.path))
        print(f"{src.name}: mentions={cnt} path={src.path} file_exists={ok}")
