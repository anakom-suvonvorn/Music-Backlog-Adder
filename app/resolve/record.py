"""The record: what the finder did for an item, step by step (table `item_steps`)."""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ItemStep

# Raise this when the way songs are found changes, so old and new results can be told apart.
# 1 = everything before the record existed (those items have no version stored).
FINDER_VERSION = 4


def add(s: Session, link_id: int, step: str, result: str, reason: str | None = None, **data) -> None:
    data = {k: v for k, v in data.items() if v is not None}
    s.add(ItemStep(link_id=link_id, finder_version=FINDER_VERSION, step=step, result=result, reason=reason,
                   data_json=json.dumps(data, ensure_ascii=False) if data else None))


def steps(s: Session, link_id: int) -> list[dict]:
    """Everything done for an item, oldest first."""
    return [{"step": r.step, "result": r.result, "reason": r.reason, "when": r.created_at,
             "version": r.finder_version, **(json.loads(r.data_json) if r.data_json else {})}
            for r in s.scalars(select(ItemStep).where(ItemStep.link_id == link_id).order_by(ItemStep.id))]
