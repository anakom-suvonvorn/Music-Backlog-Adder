"""How multi-song runs read on the runs list and a run's page: plain status names and short
summaries made from what the pipeline wrote (pipeline.py writes developer-ish summaries)."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta


def status_of(status: str, summary: str | None) -> tuple[str, str]:
    """(label, pill colour class) for a run."""
    text = (summary or "").lower()
    if status == "running":
        return "Running", "warn"
    if status == "failed":
        return "Failed", "bad"
    if "nothing was added" in text:
        return "Held back", ""
    if "stays a one-song item" in text:
        return "One song", ""
    return "Done", "good"


def short_summary(summary: str | None) -> str:
    s = (summary or "").strip()
    m = re.match(r"(\d+) song\(s\) found, (\d+) new added", s)
    if m:
        n, new = int(m.group(1)), int(m.group(2))
        return f"{n} song{'' if n == 1 else 's'} found, {new} new"
    if s.lower().startswith("download failed"):
        why = re.sub(r"^download failed:\s*(ERROR:\s*)?(\[\w+\]\s*[\w-]+:\s*)?", "", s, flags=re.I)
        why = re.sub(r"\.?\s*Use --list-formats.*$", "", why).strip()
        return f"Download failed: {why[:1].lower() + why[1:] if why else 'unknown reason'}"
    s = s.replace("windows", "clips")
    return s[:1].upper() + s[1:]


def when(dt: datetime | None) -> str:
    """"today 14:02", "yesterday 09:10", "11 Dec, 22:40", or with the year when it isn't this year."""
    if not dt:
        return ""
    d, today = dt.date(), date.today()
    t = dt.strftime("%H:%M")
    if d == today:
        return f"today {t}"
    if d == today - timedelta(days=1):
        return f"yesterday {t}"
    fmt = "%d %b" if d.year == today.year else "%d %b %Y"
    return f"{dt.strftime(fmt).lstrip('0')}, {t}"
