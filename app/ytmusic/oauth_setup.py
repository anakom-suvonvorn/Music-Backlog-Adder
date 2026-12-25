"""In-app Google Data API re-authentication (device flow).

Same flow as scripts/setup_dataapi.py, but driven from the Settings page: start() gets
a device code (URL + user code to show), poll() checks whether the user approved and,
once they have, writes dataapi_token.json and resets the client. Single in-flight flow
held in module state (this is a local single-user app)."""
from __future__ import annotations

import json
import time

from app import config

SCOPE = "https://www.googleapis.com/auth/youtube"
_state: dict = {}


def _oauth_client() -> tuple[str, str]:
    if not config.OAUTH_CLIENT_PATH.exists():
        raise RuntimeError(f"Missing {config.OAUTH_CLIENT_PATH.name} (your OAuth client id+secret).")
    j = json.loads(config.OAUTH_CLIENT_PATH.read_text(encoding="utf-8"))
    return j["client_id"], j["client_secret"]


def start() -> dict:
    """Begin the device flow. Returns {verification_url, user_code} to show the user."""
    cid, csec = _oauth_client()
    from ytmusicapi.auth.oauth import OAuthCredentials
    oc = OAuthCredentials(client_id=cid, client_secret=csec)
    code = oc.get_code()
    _state.clear()
    _state.update(
        oc=oc, device_code=code["device_code"], cid=cid, csec=csec,
        interval=int(code.get("interval", 5)),
        deadline=time.time() + int(code.get("expires_in", 1800)),
    )
    return {"verification_url": code["verification_url"], "user_code": code["user_code"]}


def poll() -> dict:
    """Check approval. Returns {status: idle|pending|connected|expired|error, ...}."""
    if not _state.get("oc"):
        return {"status": "idle"}
    if time.time() > _state.get("deadline", 0):
        _state.clear()
        return {"status": "expired"}
    raw = _state["oc"].token_from_code(_state["device_code"])
    if "access_token" in raw:
        token_info = {
            "token": raw["access_token"], "refresh_token": raw["refresh_token"],
            "client_id": _state["cid"], "client_secret": _state["csec"],
            "token_uri": "https://oauth2.googleapis.com/token", "scopes": [SCOPE],
        }
        config.DATAAPI_TOKEN_PATH.write_text(
            json.dumps(token_info, ensure_ascii=False, indent=2), encoding="utf-8")
        _state.clear()
        from app.ytmusic import client
        client.reset_client()  # drop the dead backend + clear the health cache
        return {"status": "connected"}
    err = raw.get("error")
    if err in ("authorization_pending", "slow_down"):
        return {"status": "pending"}
    _state.clear()
    return {"status": "error", "detail": str(raw)[:200]}
