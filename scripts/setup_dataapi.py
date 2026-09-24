"""Set up durable OAuth for the official YouTube Data API v3.

Reuses the existing OAuth client in oauth_client.json (the device-flow client).
Its token carries the `youtube` scope, which is exactly the Data API v3 scope, so
we reuse it and just save the credentials in Google's format. Auto-polls (no
manual keypress): prints a URL + code, you approve, it writes dataapi_token.json.

Run:  python scripts/setup_dataapi.py
"""
from __future__ import annotations

import json
import sys
import time

from app.config import DATAAPI_TOKEN_PATH, OAUTH_CLIENT_PATH

SCOPE = "https://www.googleapis.com/auth/youtube"


def main() -> None:
    if not OAUTH_CLIENT_PATH.exists():
        print(f"Missing {OAUTH_CLIENT_PATH.name} (your OAuth client id+secret).")
        sys.exit(1)
    creds_json = json.loads(OAUTH_CLIENT_PATH.read_text(encoding="utf-8"))
    client_id, client_secret = creds_json["client_id"], creds_json["client_secret"]

    from ytmusicapi.auth.oauth import OAuthCredentials

    oc = OAuthCredentials(client_id=client_id, client_secret=client_secret)
    code = oc.get_code()
    print("=" * 60, flush=True)
    print(f"OPEN THIS URL:  {code['verification_url']}", flush=True)
    print(f"ENTER THIS CODE: {code['user_code']}", flush=True)
    print("Waiting for approval…", flush=True)
    print("=" * 60, flush=True)

    interval = int(code.get("interval", 5))
    deadline = time.time() + int(code.get("expires_in", 1800))
    while time.time() < deadline:
        time.sleep(interval)
        raw = oc.token_from_code(code["device_code"])
        if "access_token" in raw:
            token_info = {
                "token": raw["access_token"],
                "refresh_token": raw["refresh_token"],
                "client_id": client_id,
                "client_secret": client_secret,
                "token_uri": "https://oauth2.googleapis.com/token",
                "scopes": [SCOPE],
            }
            DATAAPI_TOKEN_PATH.write_text(
                json.dumps(token_info, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(f"\nSUCCESS — wrote {DATAAPI_TOKEN_PATH.name}.", flush=True)
            return
        err = raw.get("error")
        if err in ("authorization_pending", "slow_down"):
            if err == "slow_down":
                interval += 2
            continue
        print(f"\nAuth failed: {raw}", flush=True)
        sys.exit(1)
    print("\nTimed out.", flush=True)
    sys.exit(1)


if __name__ == "__main__":
    main()
