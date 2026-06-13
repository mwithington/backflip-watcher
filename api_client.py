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
        (True, response_json). On failure (False, error_message)."""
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
                    return False, err
                if attempt == 0:
                    time.sleep(5)
                    continue
                return False, err
            except httpx.TimeoutException:
                if attempt == 0:
                    time.sleep(5)
                    continue
                return False, "request timed out"
            except Exception as e:
                if attempt == 0:
                    time.sleep(5)
                    continue
                return False, str(e)
        return False, "upload failed"
