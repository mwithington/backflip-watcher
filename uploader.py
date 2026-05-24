# uploader.py
import time
from pathlib import Path

import httpx

_NO_RETRY = {401, 422}


def upload(api_url: str, api_key: str, path: Path, session_id: str | None = None) -> tuple[bool, str]:
    """Upload a replay file. Returns (ok, message). Retries once on 5xx / network error."""
    for attempt in range(2):
        try:
            with open(path, "rb") as f:
                resp = httpx.post(
                    api_url,
                    files={"file": (path.name, f, "application/octet-stream")},
                    data={"session_id": session_id} if session_id else None,
                    headers={"X-API-Key": api_key},
                    timeout=30,
                )
            if resp.status_code == 200:
                return True, "ok"
            try:
                error_msg = resp.json().get("error", f"HTTP {resp.status_code}")
            except Exception:
                error_msg = f"HTTP {resp.status_code}"
            if resp.status_code in _NO_RETRY:
                return False, error_msg
            if attempt == 0:
                time.sleep(5)
                continue
            return False, error_msg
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
