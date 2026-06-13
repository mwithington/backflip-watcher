# Watcher Stats UI Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restructure the backflip-watcher tkinter app into a tabbed UI that displays the full stats the bot provides — post-game, session aggregates, player history, and heatmaps — by consuming the new HTTP API, plus a player picker and at-upload replay aliasing.

**Architecture:** All HTTP moves into a testable `api_client.ApiClient` class (absorbing `uploader.py`). All display logic that can be tested without a display lives in pure modules (`stats_format.py`, `bridge.py`, extended `config.py`) covered by unit tests. The tkinter layer becomes a `ttk.Notebook` whose tab modules are thin widget-wiring over those tested functions — verified manually, not by UI automation. Network calls run in daemon threads; results marshal to the UI via `root.after(0, ...)` (the pattern the existing session code already uses).

**Tech Stack:** Python 3.11+ (ships as a Windows PyInstaller one-file EXE), tkinter/ttk, httpx, Pillow (new — heatmap display), watchdog, pytest + httpx MockTransport for tests.

**Spec:** `/home/manny/projects/backflip-watcher/docs/superpowers/specs/2026-06-12-in-app-stats-and-qol-design.md` (Part 2)

**Working directory:** `/home/manny/projects/backflip-watcher` (all paths relative to it)

**Running tests:** The repo has no committed venv and CI only *builds* (it does not test). Implementers create a throwaway venv in the worktree:
`python -m venv .venv && .venv/bin/pip install pytest httpx pillow watchdog`, then run `.venv/bin/python -m pytest tests/ -q`. Tests must import only the tkinter-free modules (`api_client`, `stats_format`, `bridge`, `config`, `state`) — never `main` or `tabs/*` (those import tkinter, which has no display in headless envs). The existing tests already follow this by `sys.path.insert`-ing the repo root and importing modules directly.

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `api_client.py` | Create | `ApiClient` class — every HTTP call (upload, sessions, players, replays, stats, heatmap, alias). Returns `(ok, data_or_error)`. Absorbs `uploader.py`. |
| `uploader.py` | Delete | Folded into `api_client.py` |
| `stats_format.py` | Create | Pure functions: render a stats payload dict into aligned monospaced text sections (scoreboard/boost/positioning/demos), mirroring the bot's Discord embed columns. No tkinter. |
| `bridge.py` | Create | Pure helpers: platform_id↔player_id resolution via the `/players` list, win/loss result from winner+team. No tkinter. |
| `config.py` | Modify | Add `player_id`/`player_name` fields (defaulted) and persist them |
| `main.py` | Modify | App shell + `ttk.Notebook` + Watcher tab + threading helpers; migrate session/upload/catch-up to `ApiClient` |
| `tabs/__init__.py` | Create | Package marker |
| `tabs/last_game.py` | Create | Renders the most recent upload's stats via `stats_format` |
| `tabs/session.py` | Create | Session picker + player picker → session aggregate stats |
| `tabs/history.py` | Create | Replay list (`/replays`) with View stats / Heatmap / Rename row actions |
| `tabs/heatmap.py` | Create | Player dropdown → fetch PNG → display via Pillow `ImageTk` |
| `tests/test_api_client.py` | Create | MockTransport coverage of every endpoint wrapper |
| `tests/test_stats_format.py` | Create | Rendering unit tests |
| `tests/test_bridge.py` | Create | Bridging/result unit tests |
| `tests/test_config.py` | Modify | New-field roundtrip + back-compat |
| `tests/test_uploader.py` | Delete | Replaced by `tests/test_api_client.py` upload tests |
| `.github/workflows/build.yml` | Modify | Add `pillow` to the PyInstaller pip line |

**Conventions to follow (from existing code):**
- Tests start with `sys.path.insert(0, str(Path(__file__).parent.parent))` then `import <module>` (see `tests/test_config.py`).
- `(ok, msg)` tuple returns (from `uploader.upload`) — generalize to `(ok, data_or_error)`.
- UI updates from threads go through `self.root.after(0, callback, *args)` (see `main.py` session methods).
- The configured `api_url` points at `.../replay`; the base URL is derived by `urlparse`/`urlunparse` stripping the path (see `main.py:_base_url`).

---

## Chunk 1: API client

### Task 1: `ApiClient` skeleton + `upload_replay` (absorb uploader)

**Files:**
- Create: `api_client.py`
- Create: `tests/test_api_client.py`
- Delete: `uploader.py`, `tests/test_uploader.py` (after upload tests are ported)

- [ ] **Step 1: Write the failing tests**

Create `tests/test_api_client.py`:

```python
# tests/test_api_client.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx
import pytest

from api_client import ApiClient


def _client(handler):
    """ApiClient wired to a MockTransport handler."""
    transport = httpx.MockTransport(handler)
    http = httpx.Client(transport=transport)
    return ApiClient("http://host", "secret", client=http)


def test_upload_replay_returns_stats_on_200(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")

    def handler(request):
        assert request.url.path == "/replay"
        assert request.headers["X-API-Key"] == "secret"
        return httpx.Response(200, json={"ok": True, "replay_id": "r1",
                                         "stats": {"winner": "blue", "players": []}})

    ok, data = _client(handler).upload_replay(replay)
    assert ok is True
    assert data["replay_id"] == "r1"
    assert data["stats"]["winner"] == "blue"


def test_upload_replay_sends_session_and_alias(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    seen = {}

    def handler(request):
        body = request.content
        seen["has_session"] = b"sess-1" in body
        seen["has_alias"] = b"clutch" in body
        return httpx.Response(200, json={"ok": True})

    ok, _ = _client(handler).upload_replay(replay, session_id="sess-1", alias="clutch")
    assert ok is True
    assert seen["has_session"] and seen["has_alias"]


def test_upload_replay_no_retry_on_401(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(401, json={"error": "unauthorized"})

    ok, msg = _client(handler).upload_replay(replay)
    assert ok is False
    assert "unauthorized" in msg.lower()
    assert calls["n"] == 1


def test_upload_replay_no_retry_on_422(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(422, json={"error": "corrupt"})

    ok, msg = _client(handler).upload_replay(replay)
    assert ok is False
    assert calls["n"] == 1


def test_upload_replay_retries_once_on_500(tmp_path, monkeypatch):
    import api_client
    monkeypatch.setattr(api_client.time, "sleep", lambda *_: None)
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(500, json={})

    ok, _ = _client(handler).upload_replay(replay)
    assert ok is False
    assert calls["n"] == 2


def test_upload_replay_succeeds_on_second_attempt(tmp_path, monkeypatch):
    import api_client
    monkeypatch.setattr(api_client.time, "sleep", lambda *_: None)
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    seq = [httpx.Response(500, json={}), httpx.Response(200, json={"ok": True})]

    def handler(request):
        return seq.pop(0)

    ok, _ = _client(handler).upload_replay(replay)
    assert ok is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_api_client.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'api_client'`

- [ ] **Step 3: Implement `api_client.py`**

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_api_client.py -q`
Expected: PASS (6 tests)

- [ ] **Step 5: Remove the ported upload tests; KEEP `uploader.py` for now**

`uploader.py` is logically absorbed, but `main.py` still does `from uploader import upload` until Task 8 migrates it — so **do not delete `uploader.py` in this task** (Task 8 deletes it in the same commit that removes its last importer). Only the redundant upload tests are removed now:

```bash
git rm tests/test_uploader.py
git add api_client.py tests/test_api_client.py
git commit -m "feat: ApiClient with upload_replay (ports uploader, returns stats)"
```

### Task 2: Session start/end

**Files:**
- Modify: `api_client.py`
- Test: `tests/test_api_client.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_api_client.py`:

```python
def test_start_session_returns_id():
    def handler(request):
        assert request.url.path == "/session/start"
        assert request.method == "POST"
        return httpx.Response(200, json={"session_id": "s1", "name": "friday"})
    ok, data = _client(handler).start_session("friday")
    assert ok is True
    assert data["session_id"] == "s1"


def test_start_session_409_returns_error_with_existing_id():
    def handler(request):
        return httpx.Response(409, json={"error": "active session already exists",
                                         "session_id": "old"})
    ok, data = _client(handler).start_session("x")
    assert ok is False
    # error string surfaces the existing id so the UI can tell the user
    assert "old" in data


def test_end_session_ok():
    def handler(request):
        assert request.url.path == "/session/end"
        return httpx.Response(200, json={"ok": True})
    ok, _ = _client(handler).end_session("s1")
    assert ok is True


def test_end_session_failure():
    def handler(request):
        return httpx.Response(500, json={"error": "internal error"})
    ok, msg = _client(handler).end_session("s1")
    assert ok is False
    assert "internal" in msg.lower()
```

- [ ] **Step 2: Run → fail** (`AttributeError: 'ApiClient' object has no attribute 'start_session'`)

- [ ] **Step 3: Implement** — append to `ApiClient`:

```python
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
```

- [ ] **Step 4: Run → pass.** Run: `.venv/bin/python -m pytest tests/test_api_client.py -q`

- [ ] **Step 5: Commit**

```bash
git add api_client.py tests/test_api_client.py
git commit -m "feat: ApiClient session start/end"
```

### Task 3: List endpoints — players, sessions, replays

**Files:**
- Modify: `api_client.py`
- Test: `tests/test_api_client.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_get_players():
    def handler(request):
        assert request.url.path == "/players"
        return httpx.Response(200, json={"players": [
            {"id": "u1", "name": "Withy", "platform_id": "steam-1"}]})
    ok, players = _client(handler).get_players()
    assert ok is True
    assert players[0]["name"] == "Withy"


def test_get_sessions():
    def handler(request):
        assert request.url.path == "/sessions"
        return httpx.Response(200, json={"sessions": [
            {"id": "s1", "name": "friday", "replay_count": 4}]})
    ok, sessions = _client(handler).get_sessions()
    assert ok is True
    assert sessions[0]["replay_count"] == 4


def test_get_replays_passes_filters():
    seen = {}
    def handler(request):
        assert request.url.path == "/replays"
        seen["player"] = request.url.params.get("player_id")
        seen["session"] = request.url.params.get("session_id")
        return httpx.Response(200, json={"replays": [{"id": "r1", "alias": None}]})
    ok, replays = _client(handler).get_replays(player_id="u1", session_id="s1")
    assert ok is True
    assert seen == {"player": "u1", "session": "s1"}


def test_get_replays_omits_empty_filters():
    def handler(request):
        assert "player_id" not in request.url.params
        assert "session_id" not in request.url.params
        return httpx.Response(200, json={"replays": []})
    ok, _ = _client(handler).get_replays()
    assert ok is True


def test_get_players_error():
    def handler(request):
        return httpx.Response(500, json={"error": "internal error"})
    ok, msg = _client(handler).get_players()
    assert ok is False
    assert "internal" in msg.lower()
```

- [ ] **Step 2: Run → fail.**

- [ ] **Step 3: Implement** — append a shared list helper and the three methods:

```python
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
```

- [ ] **Step 4: Run → pass.**

- [ ] **Step 5: Commit**

```bash
git add api_client.py tests/test_api_client.py
git commit -m "feat: ApiClient get_players/get_sessions/get_replays"
```

### Task 4: Stats, session stats, alias, heatmap

**Files:**
- Modify: `api_client.py`
- Test: `tests/test_api_client.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_get_replay_stats():
    def handler(request):
        assert request.url.path == "/replays/r1/stats"
        return httpx.Response(200, json={"replay_id": "r1", "winner": "blue", "players": []})
    ok, stats = _client(handler).get_replay_stats("r1")
    assert ok is True
    assert stats["winner"] == "blue"


def test_get_session_stats_requires_player():
    seen = {}
    def handler(request):
        assert request.url.path == "/sessions/s1/stats"
        seen["player"] = request.url.params.get("player_id")
        return httpx.Response(200, json={"replay_count": 3, "stats": {}})
    ok, body = _client(handler).get_session_stats("s1", "u1")
    assert ok is True
    assert seen["player"] == "u1"
    assert body["replay_count"] == 3


def test_set_alias():
    seen = {}
    def handler(request):
        assert request.method == "PATCH"
        assert request.url.path == "/replays/r1/alias"
        import json as _j
        seen["alias"] = _j.loads(request.content)["alias"]
        return httpx.Response(200, json={"ok": True, "alias": "clutch"})
    ok, body = _client(handler).set_alias("r1", "clutch")
    assert ok is True
    assert seen["alias"] == "clutch"


def test_set_alias_clear_sends_null():
    seen = {}
    def handler(request):
        import json as _j
        seen["alias"] = _j.loads(request.content)["alias"]
        return httpx.Response(200, json={"ok": True, "alias": None})
    ok, _ = _client(handler).set_alias("r1", None)
    assert ok is True
    assert seen["alias"] is None


def test_set_alias_409():
    def handler(request):
        return httpx.Response(409, json={"error": "alias already taken"})
    ok, msg = _client(handler).set_alias("r1", "dup")
    assert ok is False
    assert "taken" in msg.lower()


def test_get_heatmap_returns_png_bytes():
    png = b"\x89PNG\r\n\x1a\n" + b"rest"
    def handler(request):
        assert request.url.path == "/replays/r1/heatmap"
        assert request.url.params.get("player_id") == "u1"
        return httpx.Response(200, content=png, headers={"Content-Type": "image/png"})
    ok, data = _client(handler).get_heatmap("r1", "u1")
    assert ok is True
    assert data[:8] == b"\x89PNG\r\n\x1a\n"


def test_get_heatmap_json_error_is_surfaced():
    def handler(request):
        return httpx.Response(404, json={"error": "no positioning data for this player"},
                              headers={"Content-Type": "application/json"})
    ok, msg = _client(handler).get_heatmap("r1", "u1")
    assert ok is False
    assert "positioning" in msg.lower()
```

- [ ] **Step 2: Run → fail.**

- [ ] **Step 3: Implement** — append:

```python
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
        return False, self._error_text(resp)
```

- [ ] **Step 4: Run → pass.** Run the whole client suite: `.venv/bin/python -m pytest tests/test_api_client.py -q`

- [ ] **Step 5: Commit**

```bash
git add api_client.py tests/test_api_client.py
git commit -m "feat: ApiClient replay stats, session stats, set_alias, heatmap"
```

---

## Chunk 2: Pure logic — config, rendering, bridging

### Task 5: Config gains player fields

**Files:**
- Modify: `config.py`
- Test: `tests/test_config.py`

- [ ] **Step 1: Write the failing tests** — append to `tests/test_config.py`:

```python
def test_config_defaults_player_fields():
    c = cfg.Config(watch_dir="d", api_url="u", api_key="k")
    assert c.player_id == ""
    assert c.player_name == ""


def test_save_and_load_roundtrip_with_player(tmp_path):
    p = tmp_path / "config.toml"
    c = cfg.Config(watch_dir="d", api_url="u", api_key="k",
                   player_id="u1", player_name="Withy")
    cfg.save(c, p)
    loaded = cfg.load(p)
    assert loaded.player_id == "u1"
    assert loaded.player_name == "Withy"


def test_load_old_config_without_player_fields(tmp_path):
    # A config.toml written by a previous version (no player_* keys) must still load.
    p = tmp_path / "config.toml"
    p.write_text('watch_dir = "d"\napi_url = "u"\napi_key = "k"\n', encoding="utf-8")
    loaded = cfg.load(p)
    assert loaded is not None
    assert loaded.player_id == ""
```

- [ ] **Step 2: Run → fail** (`TypeError: __init__() missing` / attribute errors)

- [ ] **Step 3: Implement** — in `config.py`:

Add defaulted fields to the dataclass:

```python
@dataclass
class Config:
    watch_dir: str
    api_url: str
    api_key: str
    player_id: str = ""
    player_name: str = ""
```

Extend `save()` to write them (append two lines before the closing of the `write_text` call):

```python
def save(config: Config, path: Path = CONFIG_PATH) -> None:
    path.write_text(
        f"watch_dir   = {_toml_str(config.watch_dir)}\n"
        f"api_url     = {_toml_str(config.api_url)}\n"
        f"api_key     = {_toml_str(config.api_key)}\n"
        f"player_id   = {_toml_str(config.player_id)}\n"
        f"player_name = {_toml_str(config.player_name)}\n",
        encoding="utf-8",
    )
```

(`load()` is unchanged: `Config(**data)` supplies defaults for absent keys, and an old file with only the three original keys still constructs.)

- [ ] **Step 4: Run → pass.** Run: `.venv/bin/python -m pytest tests/test_config.py -q`

- [ ] **Step 5: Commit**

```bash
git add config.py tests/test_config.py
git commit -m "feat: config stores selected player_id/player_name"
```

### Task 6: Stats rendering (`stats_format.py`)

The bot returns stats as a JSON dict (from `replay_to_dict`): top-level `map_name, game_mode, winner, team_0_score, team_1_score, duration_seconds, players` where each player is a flat dict (`name, team, score, goals, assists, saves, shots, avg_boost, time_zero_boost, time_full_boost, boost_used, wasted_boost, ball_cam, time_on_ground, time_in_air, time_supersonic, time_defensive_half, time_offensive_half, avg_speed, demos_inflicted, demos_taken`, any of which may be `null`). Mirror the bot's embed column layout (`bot/formatter.py`) but read from dicts.

**Files:**
- Create: `stats_format.py`
- Test: `tests/test_stats_format.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_stats_format.py`:

```python
# tests/test_stats_format.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from stats_format import header_line, team_block, fmt_pct, fmt_or_dash


def _stats():
    return {
        "map_name": "Mannfield_P", "game_mode": "Online",
        "winner": "blue", "team_0_score": 3, "team_1_score": 1,
        "players": [
            {"name": "Withy", "team": "blue", "score": 612, "goals": 2,
             "assists": 1, "saves": 3, "shots": 5, "avg_boost": 41.2,
             "time_zero_boost": 8.0, "time_full_boost": 12.0, "boost_used": 2300.0,
             "wasted_boost": 4.0, "ball_cam": 88.0, "time_on_ground": 61.0,
             "time_in_air": 39.0, "time_supersonic": 11.0,
             "time_defensive_half": 55.0, "time_offensive_half": 45.0,
             "avg_speed": 1430.0, "demos_inflicted": 1, "demos_taken": 0},
            {"name": "Opponent", "team": "orange", "score": 300, "goals": 1,
             "assists": 0, "saves": 1, "shots": 2, "avg_boost": None,
             "demos_inflicted": None, "demos_taken": None},
        ],
    }


def test_fmt_helpers():
    assert fmt_or_dash(None) == "—"
    assert fmt_or_dash(5) == "5"
    assert fmt_pct(None) == "—"
    assert fmt_pct(41.2) == "41%"


def test_header_line_includes_map_score_result():
    line = header_line(_stats())
    assert "Mannfield_P" in line
    assert "3–1" in line
    assert "BLUE WIN" in line


def test_team_block_blue_has_scoreboard_and_boost():
    block = team_block(_stats(), "blue")
    assert "Withy" in block
    assert "Scoreboard" in block
    assert "Boost" in block          # blue player has boost data
    assert "612" in block


def test_team_block_omits_boost_when_all_none():
    block = team_block(_stats(), "orange")
    assert "Opponent" in block
    assert "Scoreboard" in block
    assert "Boost" not in block      # orange player has no boost data


def test_team_block_empty_team_returns_placeholder():
    s = _stats()
    s["players"] = [p for p in s["players"] if p["team"] == "blue"]
    assert team_block(s, "orange") == "(no players)"
```

- [ ] **Step 2: Run → fail** (ModuleNotFoundError)

- [ ] **Step 3: Implement `stats_format.py`**

Port the bot's column widths/labels exactly so the app matches Discord. Players are filtered by team from the payload. (`header_line` intentionally omits `duration_seconds` — the parser always emits it as `null` today, so showing it adds nothing; this is a deliberate deviation from spec §2.2, not a gap.)

```python
# stats_format.py
"""Pure rendering of a stats payload dict into aligned monospaced text.
Mirrors the column layout of the Discord embed (bot/formatter.py)."""

_NAME_W = 12
_DASH = "—"


def fmt_or_dash(val) -> str:
    return _DASH if val is None else str(val)


def fmt_pct(val) -> str:
    return _DASH if val is None else f"{val:.0f}%"


def fmt_round(val) -> str:
    return _DASH if val is None else str(int(round(val)))


def header_line(stats: dict) -> str:
    map_name = stats.get("map_name") or "Unknown Map"
    mode = stats.get("game_mode") or "Unknown Mode"
    t0, t1 = stats.get("team_0_score"), stats.get("team_1_score")
    score = f"  {t0}–{t1}" if t0 is not None and t1 is not None else ""
    winner = stats.get("winner")
    result = "  ·  BLUE WIN" if winner == "blue" else "  ·  ORANGE WIN" if winner == "orange" else ""
    return f"{map_name}  ·  {mode}{score}{result}"


def _name(p: dict) -> str:
    return (p.get("name") or "Unknown")[:_NAME_W].ljust(_NAME_W)


def _scoreboard(players: list[dict]) -> str:
    hdr = f"{'Player':<{_NAME_W}} {'Sc':>5} {'G':>3} {'A':>3} {'Sv':>3} {'Sh':>3}"
    rows = [hdr]
    for p in players:
        rows.append(
            f"{_name(p)} {fmt_or_dash(p.get('score')):>5} {fmt_or_dash(p.get('goals')):>3} "
            f"{fmt_or_dash(p.get('assists')):>3} {fmt_or_dash(p.get('saves')):>3} "
            f"{fmt_or_dash(p.get('shots')):>3}"
        )
    return "Scoreboard\n" + "\n".join(rows)


def _boost(players: list[dict]) -> str:
    hdr = f"{'Player':<{_NAME_W}} {'Avg':>5} {'0%':>4} {'Full':>5} {'Used':>5} {'Wst':>4} {'Cam':>4}"
    rows = [hdr]
    for p in players:
        rows.append(
            f"{_name(p)} {fmt_pct(p.get('avg_boost')):>5} {fmt_pct(p.get('time_zero_boost')):>4} "
            f"{fmt_pct(p.get('time_full_boost')):>5} {fmt_round(p.get('boost_used')):>5} "
            f"{fmt_pct(p.get('wasted_boost')):>4} {fmt_pct(p.get('ball_cam')):>4}"
        )
    return "Boost\n" + "\n".join(rows)


def _positioning(players: list[dict]) -> str:
    hdr = f"{'Player':<{_NAME_W}} {'Gnd':>4} {'Air':>4} {'Supr':>5} {'Def':>5} {'Off':>5} {'Spd':>5}"
    rows = [hdr]
    for p in players:
        rows.append(
            f"{_name(p)} {fmt_pct(p.get('time_on_ground')):>4} {fmt_pct(p.get('time_in_air')):>4} "
            f"{fmt_pct(p.get('time_supersonic')):>5} {fmt_pct(p.get('time_defensive_half')):>5} "
            f"{fmt_pct(p.get('time_offensive_half')):>5} {fmt_round(p.get('avg_speed')):>5}"
        )
    return "Positioning\n" + "\n".join(rows)


def _demos(players: list[dict]) -> str:
    hdr = f"{'Player':<{_NAME_W}} {'Infl':>5} {'Taken':>6}"
    rows = [hdr]
    for p in players:
        rows.append(
            f"{_name(p)} {fmt_or_dash(p.get('demos_inflicted')):>5} "
            f"{fmt_or_dash(p.get('demos_taken')):>6}"
        )
    return "Demos\n" + "\n".join(rows)


def team_block(stats: dict, team: str) -> str:
    players = [p for p in stats.get("players", []) if p.get("team") == team]
    if not players:
        return "(no players)"
    sections = [_scoreboard(players)]
    if any(p.get("avg_boost") is not None for p in players):
        sections.append(_boost(players))
    if any(p.get("time_on_ground") is not None for p in players):
        sections.append(_positioning(players))
    if any(p.get("demos_inflicted") is not None for p in players):
        sections.append(_demos(players))
    return "\n\n".join(sections)
```

- [ ] **Step 4: Run → pass.** Run: `.venv/bin/python -m pytest tests/test_stats_format.py -q`

- [ ] **Step 5: Commit**

```bash
git add stats_format.py tests/test_stats_format.py
git commit -m "feat: stats_format renders stats payload as aligned text"
```

### Task 7: Bridging helpers (`bridge.py`)

Stats payloads identify players by `platform_id`; the config stores the selected `player_id` (a players-table UUID). `bridge` resolves between them via the cached `/players` list and computes win/loss.

**Files:**
- Create: `bridge.py`
- Test: `tests/test_bridge.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_bridge.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from bridge import platform_id_for, result_for_team, result_for_player

PLAYERS = [
    {"id": "u1", "name": "Withy", "platform_id": "steam-1"},
    {"id": "u2", "name": "Mate", "platform_id": "epic-2"},
]


def test_platform_id_for_known_uuid():
    assert platform_id_for(PLAYERS, "u1") == "steam-1"


def test_platform_id_for_unknown_uuid():
    assert platform_id_for(PLAYERS, "nope") is None


def test_result_for_team():
    assert result_for_team("blue", "blue") == "WIN"
    assert result_for_team("orange", "blue") == "LOSS"
    assert result_for_team(None, "blue") == "DRAW"
    assert result_for_team("blue", None) is None      # unknown team → no result


def test_result_for_player_matches_by_platform_id():
    stats = {"winner": "blue", "players": [
        {"platform_id": "steam-1", "team": "blue"},
        {"platform_id": "epic-2", "team": "orange"},
    ]}
    assert result_for_player(stats, "steam-1") == "WIN"
    assert result_for_player(stats, "epic-2") == "LOSS"


def test_result_for_player_unmatched_returns_none():
    stats = {"winner": "blue", "players": [{"platform_id": "x", "team": "blue"}]}
    assert result_for_player(stats, "steam-1") is None
```

- [ ] **Step 2: Run → fail.**

- [ ] **Step 3: Implement `bridge.py`**

```python
# bridge.py
"""Pure helpers bridging player identifiers and computing win/loss.

Stats payloads carry platform_id only; config stores the players-table UUID.
The cached /players list maps between them."""


def platform_id_for(players: list[dict], player_id: str) -> str | None:
    for p in players:
        if p.get("id") == player_id:
            return p.get("platform_id")
    return None


def result_for_team(winner: str | None, team: str | None) -> str | None:
    """WIN/LOSS/DRAW for a player on `team`, or None if team is unknown."""
    if not team:
        return None
    if winner is None:
        return "DRAW"
    return "WIN" if winner == team else "LOSS"


def result_for_player(stats: dict, platform_id: str | None) -> str | None:
    """Find the player in the stats payload by platform_id and compute result.
    None if platform_id is falsy or not present in the payload."""
    if not platform_id:
        return None
    for p in stats.get("players", []):
        if p.get("platform_id") == platform_id:
            return result_for_team(stats.get("winner"), p.get("team"))
    return None
```

- [ ] **Step 4: Run → pass.**

- [ ] **Step 5: Commit**

```bash
git add bridge.py tests/test_bridge.py
git commit -m "feat: bridge helpers for player id resolution and win/loss"
```

---

## Chunk 3: Tkinter UI (thin, manually verified)

> The tab modules below are NOT unit-tested (tkinter needs a display; the spec
> says keep views thin and skip UI automation). All non-trivial logic they call
> is already covered by Chunks 1–2. Verification is: (a) the whole test suite
> stays green, (b) `python -c "import ast; ast.parse(open(f).read())"` parses each
> new module, and (c) manual run on Windows. Each task lists a concrete manual
> check. Keep each tab a single class with a `frame` attribute and methods that
> push network calls to threads and marshal results via `self.app.run_async`.

### Task 8: Notebook restructure + migrate to ApiClient

Convert the single-frame window into a `ttk.Notebook`. Move the existing controls (folder, URL, key, session row, start/stop buttons, log) onto a **Watcher** tab. Replace all direct `httpx`/`uploader` calls in `main.py` with an `ApiClient`. Add a `run_async(fn, on_done)` helper so tabs can share the thread→`root.after` marshalling.

**Files:**
- Modify: `main.py`
- Create: `tabs/__init__.py` (empty)
- Delete: `uploader.py`

- [ ] **Step 1: Restructure `main.py`**

Key changes (preserve all current behavior — watching, catch-up, sessions, close-handler):
- `tabs/__init__.py`: create empty file.
- Delete `uploader.py`; replace `from uploader import upload` with `from api_client import ApiClient`.
- In `App.__init__`, after loading config, build the client lazily (it needs base_url+key which come from the saved/started settings). Keep `self.client: ApiClient | None = None`; construct/refresh it in `_start` and after a successful settings save:
  ```python
  self.client = ApiClient(self._base_url(), self.api_key)
  ```
  (`self.api_url`/`self.api_key`/`_base_url()` already exist.)
- Add the notebook in `_build_ui`:
  ```python
  self.notebook = ttk.Notebook(self.root)
  self.notebook.pack(fill=tk.BOTH, expand=True)
  watcher_tab = tk.Frame(self.notebook)
  self.notebook.add(watcher_tab, text="Watcher")
  # ... build the existing controls into watcher_tab instead of `f` ...
  ```
  Import ttk: `from tkinter import ttk`.
- Add the async helper:
  ```python
  def run_async(self, fn, on_done=None):
      """Run fn() in a daemon thread; deliver its return value to on_done on the UI thread."""
      def worker():
          result = fn()
          if on_done is not None:
              self.root.after(0, on_done, result)
      threading.Thread(target=worker, daemon=True).start()
  ```
- Migrate `_do_start_session`/`_do_stop_session` to use `self.client.start_session(...)`/`end_session(...)` (the client now owns the HTTP + 409 handling). The methods become thin: call client, marshal result to existing `_on_session_started`/`_log`. Also migrate the direct `httpx.post(.../session/end)` call in `_on_close` (`main.py:265`) to `self.client.end_session(self._session_id)` so no raw `httpx` calls remain in `main.py` (guard for `self.client is not None`).
- Migrate `upload_file` to `self.client.upload_replay(path, session_id=self._session_id, alias=...)` (alias wiring lands in Task 9; for now pass `alias=None`). On success it now receives a dict; keep logging `✓ {name}`, and stash the returned stats for the Last Game tab via `self._last_stats = result` + notify that tab (wired in Task 10 — for now just store it).
- Construct the (initially empty) tab objects after the notebook exists; they're fleshed out in later tasks. For this task, only the Watcher tab must be fully functional.

- [ ] **Step 2: Verify the app still works**

Run the test suite (must stay green — no test imports `main`): `.venv/bin/python -m pytest tests/ -q`
Parse-check: `.venv/bin/python -c "import ast; ast.parse(open('main.py').read())"`
**Manual (Windows or any display):** launch `python main.py`; confirm a "Watcher" tab shows the old controls, Save & Start watches a folder, a dropped `.replay` uploads and logs `✓`, Start/Stop session works.

- [ ] **Step 3: Commit**

```bash
git rm uploader.py
git add main.py tabs/__init__.py
git commit -m "refactor: tabbed shell; main.py uses ApiClient; add run_async helper"
```

### Task 9: Player picker + alias-at-upload field

**Files:**
- Modify: `main.py`

- [ ] **Step 1: Add widgets to the Watcher tab**
- A **Player** `ttk.Combobox` (readonly). On settings-save/app-start with a valid client, call `self.run_async(self.client.get_players, self._on_players)`; `_on_players((ok, players))` **stores the raw list as `self.players = players`** (a list of `{id, name, platform_id}` dicts — Tasks 12 and 13 read `self.app.players` for `bridge.platform_id_for` and `heatmap.set_replay`), populates the combobox values with player names, and remembers the `name→id` map. Selecting one stores `player_id`/`player_name` and re-saves config via `cfg.save(...)`. Pre-select from `conf.player_name` on load. (Initialize `self.players = []` in `__init__` so the attribute always exists.)
- A **"Name next replay"** `tk.Entry` bound to `self._alias_var`. In `upload_file`, read `self._alias_var.get().strip() or None`, pass as `alias=`, and clear the entry afterward (`self.root.after(0, self._alias_var.set, "")`) so the name applies to exactly one replay.
- If an upload response contains `alias_error`, log it: `self._log(f"✗ alias: {result['alias_error']}")`.

- [ ] **Step 2: Verify**
- Tests green; parse-check `main.py`.
- **Manual:** the Player dropdown fills after Save & Start; selecting persists across restarts; typing a name in "Name next replay" tags the next upload (and clears), and a duplicate name logs an alias error without losing the upload.

- [ ] **Step 3: Commit**

```bash
git add main.py
git commit -m "feat: player picker and name-next-replay field on Watcher tab"
```

### Task 10: Last Game tab

**Files:**
- Create: `tabs/last_game.py`
- Modify: `main.py` (register the tab, feed it the last upload's stats)

- [ ] **Step 1: Implement `tabs/last_game.py`**

```python
# tabs/last_game.py
import tkinter as tk
from tkinter import scrolledtext

import stats_format


class LastGameTab:
    def __init__(self, notebook, app):
        self.app = app
        self.frame = tk.Frame(notebook)
        self._text = scrolledtext.ScrolledText(
            self.frame, width=72, height=22, state=tk.DISABLED,
            font=("Courier New", 9),
        )
        self._text.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.show_placeholder()

    def show_placeholder(self, msg="No game yet — upload a replay."):
        self._set(msg)

    def show_stats(self, stats: dict):
        if not stats:
            self.show_placeholder("stats unavailable — update the bot.")
            return
        parts = [stats_format.header_line(stats), ""]
        for team, label in (("blue", "🔵 Blue"), ("orange", "🟠 Orange")):
            block = stats_format.team_block(stats, team)
            if block != "(no players)":
                parts += [label, block, ""]
        self._set("\n".join(parts))

    def _set(self, text: str):
        self._text.config(state=tk.NORMAL)
        self._text.delete("1.0", tk.END)
        self._text.insert(tk.END, text)
        self._text.config(state=tk.DISABLED)
```

- [ ] **Step 2: Wire it in `main.py`**
- Construct `self.last_game = LastGameTab(self.notebook, self)`; `self.notebook.add(self.last_game.frame, text="Last Game")`.
- In `upload_file`, on success extract `result.get("stats")` and call on the UI thread: `self.root.after(0, self.last_game.show_stats, result.get("stats"))`.

- [ ] **Step 3: Verify**
- Tests green; parse-check.
- **Manual:** after an upload, the Last Game tab shows the same scoreboard/boost/positioning/demos as the Discord embed; an old-bot response (no `stats`) shows "stats unavailable".

- [ ] **Step 4: Commit**

```bash
git add tabs/last_game.py main.py
git commit -m "feat: Last Game tab renders the most recent upload's stats"
```

### Task 11: Session tab

**Files:**
- Create: `tabs/session.py`
- Modify: `main.py`

- [ ] **Step 1: Implement `tabs/session.py`**

A frame with: a session `ttk.Combobox` (filled from `get_sessions`), a player `ttk.Combobox` (filled from the app's cached players, defaulting to the configured player), a **Refresh** button, and a read-only monospaced text area. Refresh loads sessions; choosing a session+player calls `get_session_stats` and renders the aggregate (`replay_count`, `wins/losses/draws`, and the `stats` dict — show the numeric fields in simple `label: value` lines; reuse `stats_format.fmt_*` helpers for percentages). All network calls via `self.app.run_async`; render failures show an inline "couldn't load — Retry" label, not a popup.

Keep it thin: the only non-trivial logic (formatting numbers) is the already-tested `stats_format` helpers. Display the session-stats `stats` dict as plain `key: value` rows (no porting needed — the bot returns rounded numbers).

- [ ] **Step 2: Wire it in `main.py`** — construct and `notebook.add(..., text="Session")`. When a session is started/stopped, the Session tab's session list may be refreshed (optional; a manual Refresh button is sufficient for v1).

- [ ] **Step 3: Verify**
- Tests green; parse-check.
- **Manual:** Refresh lists sessions; picking a session + yourself shows aggregate W/L and stat averages; an unknown/empty session shows zero/“no stats”.

- [ ] **Step 4: Commit**

```bash
git add tabs/session.py main.py
git commit -m "feat: Session tab shows aggregate stats for a session+player"
```

### Task 12: History tab

**Files:**
- Create: `tabs/history.py`
- Modify: `main.py`

- [ ] **Step 1: Implement `tabs/history.py`**

A `ttk.Treeview` (columns: alias, map, result, date) populated from `get_replays(player_id=<configured>)`. Result is computed client-side via `bridge.result_for_team(row["winner"], row.get("player_team"))`. A **Refresh** button reloads. Row actions (buttons below the tree operating on the selected row, storing each row's `id`):
- **View stats** → `get_replay_stats(id)` then hand the payload to the Last Game tab (`self.app.last_game.show_stats(...)`) and switch to it.
- **Heatmap** → set the Heatmap tab's current replay id and switch to it (Heatmap tab built in Task 13).
- **Rename** → a `simpledialog.askstring` prompt → `set_alias(id, new_name)`; on success update the row, on 409 show an inline error label.

When no player is configured, load all replays (no `player_id`) and leave the result column blank.

- [ ] **Step 2: Wire it in `main.py`** — construct, `notebook.add(..., text="History")`.

- [ ] **Step 3: Verify**
- Tests green; parse-check.
- **Manual:** History lists your replays with W/L; View stats opens Last Game; Rename sets an alias (visible after Refresh and in Discord `/backflip history`); duplicate rename shows an error.

- [ ] **Step 4: Commit**

```bash
git add tabs/history.py main.py
git commit -m "feat: History tab with view-stats/heatmap/rename actions"
```

### Task 13: Heatmap tab + Pillow dependency

**Files:**
- Create: `tabs/heatmap.py`
- Modify: `main.py`, `requirements.txt`, `.github/workflows/build.yml`

- [ ] **Step 1: Add Pillow to deps and CI**
- `requirements.txt`: add `pillow>=10`.
- `.github/workflows/build.yml`: the build step installs deps via a hardcoded line `pip install pyinstaller watchdog httpx` — add `pillow`:
  ```yaml
      - name: Install dependencies
        run: pip install pyinstaller watchdog httpx pillow
  ```

- [ ] **Step 2: Implement `tabs/heatmap.py`**

```python
# tabs/heatmap.py
import io
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk


class HeatmapTab:
    def __init__(self, notebook, app):
        self.app = app
        self.frame = tk.Frame(notebook)
        self._replay_id = None
        self._photo = None  # keep a reference or Tk garbage-collects the image

        top = tk.Frame(self.frame)
        top.pack(fill=tk.X, padx=6, pady=6)
        tk.Label(top, text="Player:").pack(side=tk.LEFT)
        self._player = ttk.Combobox(top, state="readonly", width=24)
        self._player.pack(side=tk.LEFT, padx=4)
        tk.Button(top, text="Generate", command=self._generate).pack(side=tk.LEFT)
        self._status = tk.Label(self.frame, text="Pick a replay from History.")
        self._status.pack()
        self._canvas = tk.Label(self.frame)
        self._canvas.pack(fill=tk.BOTH, expand=True)

    def set_replay(self, replay_id: str, players: list[dict]):
        """Called by History when the user picks a replay for a heatmap."""
        self._replay_id = replay_id
        self._id_by_name = {p["name"]: p["id"] for p in players}
        self._player["values"] = list(self._id_by_name)
        self._status.config(text="Pick a player and click Generate.")

    def _generate(self):
        name = self._player.get()
        if not self._replay_id or not name:
            return
        player_id = self._id_by_name.get(name)
        self._status.config(text="Generating…")
        self.app.run_async(
            lambda: self.app.client.get_heatmap(self._replay_id, player_id),
            self._on_png,
        )

    def _on_png(self, result):
        ok, data = result
        if not ok:
            self._status.config(text=f"couldn't load — {data}")
            return
        img = Image.open(io.BytesIO(data))
        self._photo = ImageTk.PhotoImage(img)
        self._canvas.config(image=self._photo)
        self._status.config(text="")
```

The player dropdown is fed the cached `/players` list (so it maps names→UUIDs); History passes `self.app.players` when calling `set_replay`. Heatmap requires a UUID `player_id`, which the players cache provides directly. (Method name note: spec §2.1 calls this `get_heatmap_png`; the implemented client method is `ApiClient.get_heatmap` — internally consistent across this plan.)

Note: this lists *all* known players, not only those in the selected replay, so picking a player who wasn't in that match yields the bot's 404 "player not in this replay", surfaced as the inline error below. That's safe (no crash) but more permissive than spec §2.2's dropdown-filtering intent — acceptable for v1; revisited in Task 14.

- [ ] **Step 3: Wire it in `main.py`** — construct `self.heatmap = HeatmapTab(self.notebook, self)`; `notebook.add(..., text="Heatmap")`. History's Heatmap action calls `self.app.heatmap.set_replay(rid, self.app.players)` then `self.app.notebook.select(self.app.heatmap.frame)`.

- [ ] **Step 4: Verify**
- Tests green; parse-check all tab modules.
- **Manual:** pick a replay → Heatmap tab → choose a player → Generate renders the PNG; a player with no positioning data shows the inline error.

- [ ] **Step 5: Commit**

```bash
git add tabs/heatmap.py main.py requirements.txt .github/workflows/build.yml
git commit -m "feat: Heatmap tab with Pillow PNG display; add pillow dependency"
```

### Task 14: Error-handling polish + final verification

**Files:**
- Modify: `main.py`, `tabs/*.py` as needed

- [ ] **Step 1: Audit the failure paths** against spec §2.3:
- Every tab fetch failure → a log line and/or an inline "couldn't load — Retry" label, never a popup (`simpledialog` for Rename is the only modal, which is fine).
- Heatmap content-type already checked in `ApiClient.get_heatmap`; the tab surfaces JSON error text.
- Upload with no `stats` → Last Game shows "stats unavailable — update the bot." (already in Task 10).
- `alias_error` on upload is logged (Task 9).
- Confirm no tab calls the network on the UI thread (all go through `run_async`).
- Heatmap dropdown permissiveness (from Task 13): it lists all known players, relying on the bot's 404 for players not in the replay. Confirm that 404 renders as the inline "couldn't load — …" status, not a traceback. (Filtering the dropdown to just the replay's participants is a future enhancement, not required for v1.)

- [ ] **Step 2: Full verification**
- `.venv/bin/python -m pytest tests/ -q` — all green; capture the count.
- Parse-check every module: `for f in main.py api_client.py stats_format.py bridge.py config.py tabs/*.py; do .venv/bin/python -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$f"; done`
- Import-smoke the non-tkinter modules together: `.venv/bin/python -c "import api_client, stats_format, bridge, config, state"`.
- **Manual end-to-end (Windows):** fresh config → Save & Start → upload a replay → Last Game populates → Session Refresh → History lists it → Rename → Heatmap renders. Confirm an invalid API key surfaces friendly errors on every tab, not tracebacks.

- [ ] **Step 3: Commit**

```bash
git add -A
git commit -m "polish: consistent tab error handling; final verification"
```

---

## Out of scope (this plan)

Auto-start watching, the failed-upload retry queue, and the update check are **Plan 3**. This plan leaves the upload/watch flow behaving as today aside from the new alias field and stored stats.
