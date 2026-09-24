"""Create browser_auth.json from a pasted block of request headers.

When YouTube Music auth expires, re-do this:
  1. Open music.youtube.com (logged in) -> F12 -> Network tab.
  2. Click around so requests appear; click a POST to a `/youtubei/v1/` URL.
  3. Under "Request Headers", copy EVERYTHING (must include the `authorization`
     and `cookie` lines).
  4. Paste into a file named `data/_headers_raw.txt` (key and value can be on the
     same `key: value` line, or on alternating lines like Chrome's raw view).
  5. Run:  python scripts/setup_ytmusic.py

Writes browser_auth.json in the project root. The temp headers file is deleted
afterwards. browser_auth.json is gitignored.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from app.config import ROOT, YTMUSIC_AUTH_PATH

RAW_DEFAULT = ROOT / "data" / "_headers_raw.txt"


def normalize(raw: str) -> str:
    """Accept both 'key: value' lines and Chrome's alternating key/value lines;
    return canonical 'key: value' text for ytmusicapi.setup()."""
    lines = [ln.rstrip("\n") for ln in raw.splitlines()]
    out: list[str] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        if ": " in ln or ln.rstrip().endswith(":"):
            out.append(ln)
            i += 1
        else:
            # alternating format: this is a key, next non-empty line is the value
            key = ln.strip().lstrip(":")  # drop HTTP/2 pseudo-header colon
            val = lines[i + 1].strip() if i + 1 < len(lines) else ""
            out.append(f"{key}: {val}")
            i += 2
    return "\n".join(out)


def main() -> None:
    raw_path = Path(sys.argv[1]) if len(sys.argv) > 1 else RAW_DEFAULT
    if not raw_path.is_file():
        print(f"Paste your request headers into {raw_path} first (see this file's docstring).")
        sys.exit(1)

    from ytmusicapi import setup

    raw = normalize(raw_path.read_text(encoding="utf-8"))
    setup(filepath=str(YTMUSIC_AUTH_PATH), headers_raw=raw)

    data = json.loads(YTMUSIC_AUTH_PATH.read_text(encoding="utf-8"))

    # ytmusicapi classifies the file as "browser" only if an authorization header
    # containing SAPISIDHASH is present. If the paste lacked it, add a placeholder
    # (the real hash is recomputed from the cookie on every request).
    if "authorization" not in {k.lower() for k in data}:
        data["authorization"] = "SAPISIDHASH placeholder"
        print("note: no authorization header found in paste — added a placeholder.")
        YTMUSIC_AUTH_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    # NOTE: keep ALL cookies including __Secure-*PSIDTS — they are REQUIRED for
    # auth; stripping them logs you out.

    raw_path.unlink(missing_ok=True)
    print(f"Wrote {YTMUSIC_AUTH_PATH.name}. Test with: python manage.py ytmusic-test")


if __name__ == "__main__":
    main()
