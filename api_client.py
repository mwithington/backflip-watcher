# api_client.py
import time
from pathlib import Path

import httpx

_UPLOAD_NO_RETRY = {401, 422}


class ApiClient:
    """All HTTP access to the backflip API. Methods return (ok, data_or_error):
    on success `data` is the parsed JSON (dict/list) or raw bytes; on failure
    `error` is a human-readable string.
    """

    def __init__(self, base_url: str, api_key: str, *, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._client = client  # injected in tests; None → one-shot httpx calls

    # ---- low-level helpers -------------------------------------------------

    def _headers(self) -> dict:
        return {"X-API-Key": self.api_key}

    def _send(self, method: str, path: str, *, timeout: float, **kw) -> httpx.Response:
        url = self.base_url + path
        if self._client is not None:
            return self._client.request(method, url, headers=self._headers(), **kw)
        return httpx.request(method, url, headers=self._headers(), timeout=timeout, **kw)

    @staticmethod
    def _error_text(resp: httpx.Response) -> str:
        try:
            return resp.json().get("error", f"HTTP {resp.status_code}")
        except Exception:
            return f"HTTP {resp.status_code}"

    # ---- upload ------------------------------------------------------------

    def upload_replay(self, path: Path, *, session_id: str | None = None,
                      alias: str | None = None) -> tuple[bool, dict | str]:
        """POST /replay. Retries once on 5xx / network error. On success returns
        (True, response_json). On failure returns (False, {"error": str,
        "permanent": bool}) — permanent=True for 401/422 (never auto-retry)."""
        data = {}
        if session_id:
            data["session_id"] = session_id
        if alias:
            data["alias"] = alias
        for attempt in range(2):
            try:
                with open(path, "rb") as f:
                    resp = self._send(
                        "POST", "/replay", timeout=30,
                        files={"file": (path.name, f, "application/octet-stream")},
                        data=data or None,
                    )
                if resp.status_code == 200:
                    try:
                        return True, resp.json()
                    except Exception:
                        return True, {}
                err = self._error_text(resp)
                if resp.status_code in _UPLOAD_NO_RETRY:
                    return False, {"error": err, "permanent": True}
                if attempt == 0:
                    time.sleep(5)
                    continue
                return False, {"error": err, "permanent": False}
            except httpx.TimeoutException:
                if attempt == 0:
                    time.sleep(5)
                    continue
                return False, {"error": "request timed out", "permanent": False}
            except Exception as e:
                if attempt == 0:
                    time.sleep(5)
                    continue
                return False, {"error": str(e), "permanent": False}
        return False, {"error": "upload failed", "permanent": False}

    def start_session(self, name: str = "") -> tuple[bool, dict | str]:
        """POST /session/start. (True, json) on 200; (False, error) otherwise.
        On 409 the error string includes the existing session_id when present."""
        try:
            resp = self._send("POST", "/session/start", timeout=10,
                              json={"name": name} if name else {})
        except Exception as e:
            return False, str(e)
        if resp.status_code == 200:
            return True, resp.json()
        if resp.status_code == 409:
            try:
                body = resp.json()
            except Exception:
                body = {}
            sid = body.get("session_id", "")
            base = body.get("error", "conflict")
            if base == "active session already exists" and sid:
                return False, (f"session already active: {sid} — end it first via "
                               f"/backflip session end {sid} in Discord")
            return False, f"{base} ({sid})" if sid else base
        return False, self._error_text(resp)

    def end_session(self, session_id: str) -> tuple[bool, dict | str]:
        """POST /session/end."""
        try:
            resp = self._send("POST", "/session/end", timeout=10,
                              json={"session_id": session_id})
        except Exception as e:
            return False, str(e)
        if resp.status_code == 200:
            return True, resp.json()
        return False, self._error_text(resp)

    # ---- list endpoints ----------------------------------------------------

    def _get_json(self, path: str, *, params: dict | None = None,
                  key: str | None = None) -> tuple[bool, object]:
        try:
            resp = self._send("GET", path, timeout=15, params=params or None)
        except Exception as e:
            return False, str(e)
        if resp.status_code != 200:
            return False, self._error_text(resp)
        try:
            body = resp.json()
        except Exception:
            return False, "invalid response from server"
        return True, (body.get(key, []) if key else body)

    def get_players(self) -> tuple[bool, object]:
        return self._get_json("/players", key="players")

    def get_sessions(self) -> tuple[bool, object]:
        return self._get_json("/sessions", key="sessions")

    def get_replays(self, *, player_id: str = "", session_id: str = "") -> tuple[bool, object]:
        params = {}
        if player_id:
            params["player_id"] = player_id
        if session_id:
            params["session_id"] = session_id
        return self._get_json("/replays", params=params, key="replays")

    def get_replay_stats(self, id_or_alias: str) -> tuple[bool, object]:
        return self._get_json(f"/replays/{id_or_alias}/stats")

    def get_session_stats(self, session_id: str, player_id: str) -> tuple[bool, object]:
        return self._get_json(f"/sessions/{session_id}/stats",
                              params={"player_id": player_id})

    def set_alias(self, replay_id: str, alias: str | None) -> tuple[bool, object]:
        """PATCH /replays/{id}/alias. alias=None clears it."""
        try:
            resp = self._send("PATCH", f"/replays/{replay_id}/alias",
                              timeout=10, json={"alias": alias})
        except Exception as e:
            return False, str(e)
        if resp.status_code == 200:
            return True, resp.json()
        return False, self._error_text(resp)

    def get_heatmap(self, id_or_alias: str, player_id: str) -> tuple[bool, bytes | str]:
        """GET /replays/{id}/heatmap?player_id=. (True, png_bytes) or (False, error)."""
        try:
            resp = self._send("GET", f"/replays/{id_or_alias}/heatmap",
                              timeout=30, params={"player_id": player_id})
        except Exception as e:
            return False, str(e)
        if resp.status_code == 200 and resp.headers.get("Content-Type", "").startswith("image/png"):
            return True, resp.content
        if resp.status_code == 200:
            return False, "unexpected content type from server"
        return False, self._error_text(resp)
