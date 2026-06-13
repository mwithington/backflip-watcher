# Watcher QOL Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add three quality-of-life behaviors to the backflip-watcher app — auto-start watching on launch, a failed-upload retry queue (max 3 attempts with manual Retry/Dismiss), and a GitHub-Releases update check — plus the CI change to publish versioned, non-prerelease releases.

**Architecture:** All decision logic lives in tkinter-free pure modules that are unit-tested (`update_check.py` for version parsing/compare/fetch, `retry_queue.py` for the retry state machine, a `config.is_complete` predicate for auto-start). The `ApiClient.upload_replay` failure return becomes a structured `{"error", "permanent"}` dict so the queue can tell transient from permanent failures. `main.py` wires these into the tkinter UI (banner, Treeview, timers) — thin glue, verified manually. CI stamps `version.py` and cuts a versioned release each build.

**Tech Stack:** Python 3.11+ (Windows PyInstaller one-file EXE), tkinter/ttk, httpx (incl. unauthenticated GitHub API + MockTransport for tests), webbrowser (stdlib), pytest, GitHub Actions.

**Spec:** `/home/manny/projects/backflip-watcher/docs/superpowers/specs/2026-06-12-in-app-stats-and-qol-design.md` (Part 3)

**Working directory:** `/home/manny/projects/backflip-watcher` (all paths relative to it)

**Running tests:** No committed venv; CI only builds. Implementers create a throwaway venv in the worktree: `python -m venv .venv && .venv/bin/pip install pytest httpx pillow watchdog`, then `.venv/bin/python -m pytest tests/ -q`. Tests must import only tkinter-free modules (`api_client`, `update_check`, `retry_queue`, `version`, `config`, `state`, `stats_format`, `bridge`) — never `main` or `tabs/*` (tkinter needs a display the test env lacks). Test files start with `sys.path.insert(0, str(Path(__file__).parent.parent))` then `import <module>` (existing convention).

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `version.py` | Create | `__version__ = "0.0"` — overwritten by CI at build time; read for the title bar and update check |
| `update_check.py` | Create | Pure: parse/compare version tags; fetch the latest GitHub release (httpx, injectable client). No tkinter |
| `retry_queue.py` | Create | Pure: the failed-upload retry state machine (enqueue, record result, reset, dismiss, max-3 cap, permanent short-circuit). No tkinter |
| `api_client.py` | Modify | `upload_replay` failure return becomes `{"error": str, "permanent": bool}` |
| `main.py` | Modify | Wire auto-start, the update banner, and the retry-queue Treeview + 60s retry timer |
| `.github/workflows/build.yml` | Modify | Stamp `version.py`; publish versioned non-prerelease releases |
| `config.py` | Modify | Add `is_complete(conf)` predicate for auto-start |
| `tests/test_update_check.py` | Create | Version compare + fetch tests |
| `tests/test_retry_queue.py` | Create | State-machine tests |
| `tests/test_api_client.py` | Modify | Updated upload-failure assertions |
| `tests/test_config.py` | Modify | `is_complete` tests |

**Conventions (from existing code):**
- `(ok, data_or_error)` tuple returns from every `ApiClient` method. After this plan, `upload_replay`'s failure `data_or_error` is a dict (success stays the response JSON dict).
- UI updates from threads marshal through `self.root.after(0, ...)`; network/IO runs in `self.run_async(fn, on_done)` daemon threads.
- `state.mark_uploaded` is called only on a successful upload, so failed files stay out of `uploaded.json` and the catch-up scan re-finds them after a restart (the retry queue is in-memory only — no persistence needed).

---

## Chunk 1: Update check + CI versioning

### Task 1: `version.py` + title bar

**Files:**
- Create: `version.py`
- Modify: `main.py`
- Test: none (the constant is trivial; the title set is tkinter glue)

- [ ] **Step 1: Create `version.py`**

```python
# version.py
# Overwritten by CI at build time with "1.<run_number>". The committed default
# means dev runs (and the update check) always compare as older than any
# published release, which is harmless.
__version__ = "0.0"
```

- [ ] **Step 2: Show it in the title bar.** In `main.py`, add `from version import __version__` near the other imports, and change the title line in `App.__init__`:

```python
        self.root.title(f"Backflip Watcher v{__version__}")
```

- [ ] **Step 3: Verify**

Run: `.venv/bin/python -m pytest tests/ -q` (still green — no behavior change to tested modules).
Parse-check: `.venv/bin/python -c "import ast; ast.parse(open('main.py').read()); import version; print(version.__version__)"`
Expected: `0.0`

- [ ] **Step 4: Commit**

```bash
git add version.py main.py
git commit -m "feat: version.py + version in title bar"
```

### Task 2: Version parsing and comparison

**Files:**
- Create: `update_check.py`
- Test: `tests/test_update_check.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_update_check.py`:

```python
# tests/test_update_check.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from update_check import parse_version, is_newer


def test_parse_version_strips_v_prefix():
    assert parse_version("v1.42") == (1, 42)
    assert parse_version("1.42") == (1, 42)


def test_parse_version_multi_component():
    assert parse_version("v2.0.3") == (2, 0, 3)


def test_parse_version_invalid_returns_none():
    assert parse_version("") is None
    assert parse_version("latest") is None
    assert parse_version("v1.x") is None
    assert parse_version(None) is None


def test_is_newer_true_when_latest_greater():
    assert is_newer("v1.42", "1.41") is True
    assert is_newer("v2.0", "1.99") is True


def test_is_newer_false_when_equal_or_older():
    assert is_newer("v1.41", "1.41") is False
    assert is_newer("v1.40", "1.41") is False


def test_is_newer_false_on_unparseable():
    assert is_newer("latest", "1.41") is False
    assert is_newer("v1.42", "garbage") is False


def test_is_newer_dev_version_always_updates():
    # The committed default "0.0" must compare older than any real release.
    assert is_newer("v1.1", "0.0") is True
```

- [ ] **Step 2: Run to verify failure** (`ModuleNotFoundError: update_check`)

- [ ] **Step 3: Implement (parsing/compare only)**

Create `update_check.py`:

```python
# update_check.py
"""Pure version handling + GitHub-release fetch for the update check.
No tkinter. All failures are soft (None / False) — the update check must
never interrupt the app."""


def parse_version(tag) -> tuple[int, ...] | None:
    """'v1.42' or '1.42' -> (1, 42). None on anything non-numeric."""
    if not tag or not isinstance(tag, str):
        return None
    raw = tag[1:] if tag.startswith("v") else tag
    parts = raw.split(".")
    try:
        return tuple(int(p) for p in parts)
    except ValueError:
        return None


def is_newer(latest_tag: str, current: str) -> bool:
    """True iff latest_tag parses to a strictly greater version than current.
    False if either side is unparseable."""
    a = parse_version(latest_tag)
    b = parse_version(current)
    if a is None or b is None:
        return False
    return a > b
```

- [ ] **Step 4: Run to verify pass.** `.venv/bin/python -m pytest tests/test_update_check.py -q`

- [ ] **Step 5: Commit**

```bash
git add update_check.py tests/test_update_check.py
git commit -m "feat: version parse/compare for update check"
```

### Task 3: Fetch the latest GitHub release

**Files:**
- Modify: `update_check.py`
- Test: `tests/test_update_check.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_update_check.py`:

```python
import httpx

from update_check import fetch_latest_release, RELEASES_URL


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_latest_release_returns_tag_and_url():
    def handler(request):
        assert str(request.url) == RELEASES_URL
        return httpx.Response(200, json={"tag_name": "v1.42",
                                         "html_url": "https://example/releases/v1.42"})
    tag, url = fetch_latest_release(client=_client(handler))
    assert tag == "v1.42"
    assert url == "https://example/releases/v1.42"


def test_fetch_latest_release_404_returns_none():
    def handler(request):
        return httpx.Response(404, json={"message": "Not Found"})
    assert fetch_latest_release(client=_client(handler)) == (None, None)


def test_fetch_latest_release_network_error_returns_none():
    def handler(request):
        raise httpx.ConnectError("offline")
    assert fetch_latest_release(client=_client(handler)) == (None, None)


def test_fetch_latest_release_malformed_json_returns_none():
    def handler(request):
        return httpx.Response(200, content=b"not json",
                              headers={"Content-Type": "application/json"})
    assert fetch_latest_release(client=_client(handler)) == (None, None)
```

- [ ] **Step 2: Run to verify failure.**

- [ ] **Step 3: Implement** — append to `update_check.py`:

```python
import httpx

RELEASES_URL = "https://api.github.com/repos/mwithington/backflip-watcher/releases/latest"


def fetch_latest_release(*, client: httpx.Client | None = None) -> tuple[str | None, str | None]:
    """GET the latest non-prerelease release. Returns (tag_name, html_url),
    or (None, None) on any failure (offline, rate-limited, 404, bad JSON)."""
    try:
        if client is not None:
            resp = client.get(RELEASES_URL)
        else:
            resp = httpx.get(RELEASES_URL, timeout=10)
        if resp.status_code != 200:
            return None, None
        body = resp.json()
        return body.get("tag_name"), body.get("html_url")
    except Exception:
        return None, None
```

(Put the `import httpx` at the top of the module with the other imports rather than mid-file — shown inline here only to mark where it's used.)

- [ ] **Step 4: Run to verify pass.** `.venv/bin/python -m pytest tests/test_update_check.py -q`

- [ ] **Step 5: Commit**

```bash
git add update_check.py tests/test_update_check.py
git commit -m "feat: fetch latest GitHub release (soft-fail)"
```

### Task 4: Update banner in the UI

**Files:**
- Modify: `main.py`
- Test: none (tkinter glue; logic is the tested `update_check` module)

- [ ] **Step 1: Add a hidden banner to the Watcher tab.** In `_build_ui`, before the log area (so it sits above it), add a banner frame on the watcher frame `f` that is created but NOT gridded (hidden until an update is found):

```python
        self._update_banner = tk.Frame(f)
        self._update_label = tk.Label(self._update_banner, fg="#0a58ca")
        self._update_label.pack(side=tk.LEFT, padx=(0, 8))
        self._update_btn = tk.Button(self._update_banner, text="Download",
                                     command=self._open_release)
        self._update_btn.pack(side=tk.LEFT)
        # gridded later by _show_update_banner; row 8 is below the log (row 7)
```

Initialize `self._release_url = ""` in `__init__`.

- [ ] **Step 2: Add the check + banner methods** (App methods):

(`_on_update_check` references `__version__`, which Task 1 Step 2 imported at the top of `main.py` via `from version import __version__` — that import must be present or this is a `NameError`.)

```python
    def _check_for_update(self) -> None:
        import update_check
        self.run_async(update_check.fetch_latest_release, self._on_update_check)

    def _on_update_check(self, result) -> None:
        import update_check
        tag, url = result
        if tag and url and update_check.is_newer(tag, __version__):
            self._release_url = url
            self._update_label.config(text=f"Update available: {tag}")
            self._update_banner.grid(row=8, column=0, columnspan=3, pady=(6, 0), sticky="w")

    def _open_release(self) -> None:
        import webbrowser
        if self._release_url:
            webbrowser.open(self._release_url)
```

- [ ] **Step 3: Kick off the check on launch.** In `main()`, after `app = App(root)` and before `root.mainloop()`, schedule the check so it runs just after the window is up:

```python
    root.after(500, app._check_for_update)
```

(Using `root.after` keeps the network call off the constructor; `_check_for_update` itself offloads to a thread via `run_async`.)

- [ ] **Step 4: Verify**
- `.venv/bin/python -m pytest tests/ -q` — green.
- Parse-check `main.py`.
- **Manual (Windows/display):** with `version.py` at `0.0` and a real release published, launching shows the "Update available: vX.Y" banner; Download opens the release page. With no newer release (or offline), no banner appears and nothing blocks startup.

- [ ] **Step 5: Commit**

```bash
git add main.py
git commit -m "feat: non-blocking update banner on launch"
```

### Task 5: CI — version stamping + versioned releases

The current workflow publishes every build to a rolling `latest` prerelease, which `/releases/latest` excludes — so the update check would never fire. Switch to versioned, non-prerelease releases and stamp the version into the EXE.

**Files:**
- Modify: `.github/workflows/build.yml`

- [ ] **Step 1: Stamp `version.py` before the build.** Add a step between "Install dependencies" and "Build EXE" (use PowerShell since the runner is `windows-latest`):

```yaml
      - name: Stamp version
        run: |
          "__version__ = `"1.${{ github.run_number }}`"" | Out-File -Encoding utf8 version.py
        shell: pwsh
```

(This overwrites the committed `version.py` with `__version__ = "1.<run_number>"`.)

- [ ] **Step 2: Publish a versioned, non-prerelease release.** Replace the "Publish latest release" step with:

```yaml
      - name: Publish release
        uses: softprops/action-gh-release@v2
        with:
          tag_name: v1.${{ github.run_number }}
          name: v1.${{ github.run_number }}
          prerelease: false
          files: dist/backflip-watcher.exe
          body: |
            Automatically built from the latest commit on `main`/`master`.

            **Download `backflip-watcher.exe` below to get started.**

            ### Setup
            1. Run `backflip-watcher.exe`
            2. Set **Replay folder** to your Rocket League Demos directory
            3. Set **API URL** to `http://backflip-api.withy.home/replay`
            4. Set **API key** to the shared secret configured on the bot
            5. Click **Save & Start**
```

- [ ] **Step 3: Note the one-time cleanup (manual, post-merge).** The old rolling `latest` release/tag still exists in GitHub. After this lands and a versioned release is cut, delete the stale `latest` release and tag from the GitHub UI (or `gh release delete latest --cleanup-tag`) so `/releases/latest` resolves to the newest versioned release. This is a manual step — call it out in the PR/commit body; do not script it here.

- [ ] **Step 4: Verify (static — CI runs on push).**
- YAML lint by eye: confirm indentation matches the existing steps; `tag_name`/`name` use `v1.${{ github.run_number }}`; `prerelease: false`.
- Confirm the stamp step writes a file Python can import: the content is exactly `__version__ = "1.<n>"`.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/build.yml
git commit -m "ci: stamp version and publish versioned non-prerelease releases"
```

---

## Chunk 2: Failed-upload retry queue

### Task 6: Structured upload failure (`{error, permanent}`)

The retry queue must distinguish permanent failures (401/422 — never auto-retry) from transient ones (5xx/network/timeout — retry up to 3×). Today `upload_replay` returns `(False, error_str)` for both, hiding the cause. Change the failure payload to a dict carrying a `permanent` flag.

**Files:**
- Modify: `api_client.py`
- Modify: `main.py` (`upload_file` reads the new shape)
- Test: `tests/test_api_client.py`

- [ ] **Step 1: Update the failing tests**

In `tests/test_api_client.py`, the upload-failure tests currently assert `msg` is a string. Update them to the dict shape:

```python
def test_upload_replay_no_retry_on_401(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(401, json={"error": "unauthorized"})

    ok, err = _client(handler).upload_replay(replay)
    assert ok is False
    assert err["permanent"] is True
    assert "unauthorized" in err["error"].lower()
    assert calls["n"] == 1


def test_upload_replay_no_retry_on_422(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(422, json={"error": "corrupt"})

    ok, err = _client(handler).upload_replay(replay)
    assert ok is False
    assert err["permanent"] is True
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

    ok, err = _client(handler).upload_replay(replay)
    assert ok is False
    assert err["permanent"] is False     # 5xx is transient
    assert calls["n"] == 2
```

Add a timeout-is-transient test:

```python
def test_upload_replay_timeout_is_transient(tmp_path, monkeypatch):
    import api_client
    monkeypatch.setattr(api_client.time, "sleep", lambda *_: None)
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")

    def handler(request):
        raise httpx.ReadTimeout("slow")

    ok, err = _client(handler).upload_replay(replay)
    assert ok is False
    assert err["permanent"] is False
    assert "timed out" in err["error"].lower()
```

(The success test and session/alias test are unchanged — they assert `ok is True` and read the response dict.)

- [ ] **Step 2: Run to verify failure** (the old tests expected a string; new ones expect a dict).

- [ ] **Step 3: Implement.** In `api_client.py`, change `upload_replay`'s failure returns. Replace each `return False, <str>` in the method with a structured dict. The method becomes:

```python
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
```

- [ ] **Step 4: Update `upload_file` in `main.py`** to read the new shape (the failure branch only):

```python
        else:
            err = result.get("error", "upload failed") if isinstance(result, dict) else str(result)
            self.root.after(0, self._log, f"✗  {path.name} — {err}")
```

(The retry-queue enqueue is added in Task 8; for now just log the message field. The success branch is unchanged.)

- [ ] **Step 5: Run tests** → green. `.venv/bin/python -m pytest tests/ -q`. Parse-check `main.py`.

- [ ] **Step 6: Commit**

```bash
git add api_client.py main.py tests/test_api_client.py
git commit -m "feat: structured upload failure with permanent flag"
```

### Task 7: Retry queue state machine (`retry_queue.py`)

Pure, tkinter-free, time-free. The controller drives timing and execution (Task 8); this module owns only the item state and transitions.

**Files:**
- Create: `retry_queue.py`
- Test: `tests/test_retry_queue.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_retry_queue.py`:

```python
# tests/test_retry_queue.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from retry_queue import RetryQueue, MAX_ATTEMPTS


def test_enqueue_transient_is_pending_attempt_1():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)
    assert item.attempts == 1
    assert item.status == "pending"
    assert item.last_error == "boom"
    assert item.name == "a.replay"
    assert q.pending() == [item]


def test_enqueue_permanent_is_failed_immediately():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "corrupt", permanent=True)
    assert item.status == "failed"
    assert q.pending() == []          # never auto-retried


def test_record_success_removes_item():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)
    q.record_result(item, ok=True)
    assert q.items() == []


def test_record_transient_failure_increments_until_cap():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)  # attempt 1
    q.record_result(item, ok=False, error="boom2", permanent=False)  # attempt 2
    assert item.attempts == 2 and item.status == "pending"
    q.record_result(item, ok=False, error="boom3", permanent=False)  # attempt 3
    assert item.attempts == MAX_ATTEMPTS and item.status == "failed"
    assert item.last_error == "boom3"
    assert q.pending() == []          # capped, no longer retried


def test_record_permanent_failure_short_circuits():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)
    q.record_result(item, ok=False, error="unauthorized", permanent=True)
    assert item.status == "failed"    # straight to failed regardless of attempts
    assert q.pending() == []


def test_reset_restarts_a_failed_item():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "corrupt", permanent=True)
    assert item.status == "failed"
    q.reset(item)
    assert item.attempts == 0
    assert item.status == "pending"
    assert q.pending() == [item]


def test_dismiss_removes_item():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)
    q.dismiss(item)
    assert q.items() == []


def test_items_have_stable_ids():
    q = RetryQueue()
    a = q.enqueue(Path("/x/a.replay"), "e", permanent=False)
    b = q.enqueue(Path("/x/b.replay"), "e", permanent=False)
    assert a.id != b.id
    assert q.get(a.id) is a
```

- [ ] **Step 2: Run to verify failure** (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `retry_queue.py`**

```python
# retry_queue.py
"""In-memory state machine for failed replay uploads.

Pure: no tkinter, no timers, no network. The controller schedules retries on a
clock and re-runs the upload, feeding results back via record_result(). An
"attempt" is one upload_replay() call. The initial (failed) upload counts as
attempt 1; auto-retries run until attempt 3 fails (MAX_ATTEMPTS) or a permanent
error short-circuits to "failed". Manual reset() restarts the counter."""
from dataclasses import dataclass, field
from pathlib import Path

MAX_ATTEMPTS = 3


@dataclass
class QueueItem:
    id: int
    path: Path
    attempts: int
    last_error: str
    status: str  # "pending" (awaiting auto-retry) | "failed" (gave up)

    @property
    def name(self) -> str:
        return self.path.name


class RetryQueue:
    def __init__(self):
        self._items: list[QueueItem] = []
        self._next_id = 1

    def enqueue(self, path: Path, error: str, permanent: bool) -> QueueItem:
        """Add a freshly-failed upload. permanent -> straight to 'failed'."""
        item = QueueItem(
            id=self._next_id, path=path, attempts=1, last_error=error,
            status="failed" if permanent else "pending",
        )
        self._next_id += 1
        self._items.append(item)
        return item

    def record_result(self, item: QueueItem, *, ok: bool,
                      error: str = "", permanent: bool = False) -> None:
        """Apply the outcome of one retry attempt."""
        if ok:
            self._remove(item)
            return
        item.attempts += 1
        item.last_error = error
        if permanent or item.attempts >= MAX_ATTEMPTS:
            item.status = "failed"
        else:
            item.status = "pending"

    def reset(self, item: QueueItem) -> None:
        """Manual Retry: clear the counter and re-arm for auto-retry."""
        item.attempts = 0
        item.status = "pending"

    def dismiss(self, item: QueueItem) -> None:
        self._remove(item)

    def items(self) -> list[QueueItem]:
        return list(self._items)

    def pending(self) -> list[QueueItem]:
        return [i for i in self._items if i.status == "pending"]

    def get(self, item_id: int) -> QueueItem | None:
        return next((i for i in self._items if i.id == item_id), None)

    def _remove(self, item: QueueItem) -> None:
        self._items = [i for i in self._items if i.id != item.id]
```

- [ ] **Step 4: Run to verify pass.** `.venv/bin/python -m pytest tests/test_retry_queue.py -q`

- [ ] **Step 5: Commit**

```bash
git add retry_queue.py tests/test_retry_queue.py
git commit -m "feat: retry queue state machine (max-3, permanent short-circuit)"
```

### Task 8: Wire the retry queue into the UI

**Files:**
- Modify: `main.py`
- Test: none (tkinter glue + a 60s timer; the state machine is the tested `retry_queue` module)

- [ ] **Step 1: Construct the queue + Treeview.** In `App.__init__`, add `self.retry_queue = RetryQueue()` and `from retry_queue import RetryQueue` at the top. In `_build_ui`, below the log area on the watcher frame `f`, add a labelled retry section (row 9, leaving row 8 for the update banner):

```python
        tk.Label(f, text="Failed uploads:").grid(row=9, column=0, sticky="w", **pad)
        self._retry_tree = ttk.Treeview(
            f, columns=("file", "attempts", "status", "error"),
            show="headings", height=4,
        )
        for c, w in (("file", 150), ("attempts", 60), ("status", 90), ("error", 180)):
            self._retry_tree.heading(c, text=c.title())
            self._retry_tree.column(c, width=w)
        self._retry_tree.grid(row=10, column=0, columnspan=3, sticky="ew", **pad)
        retry_btns = tk.Frame(f)
        retry_btns.grid(row=11, column=0, columnspan=3, sticky="w")
        tk.Button(retry_btns, text="Retry", command=self._retry_selected).pack(side=tk.LEFT, padx=2)
        tk.Button(retry_btns, text="Dismiss", command=self._dismiss_selected).pack(side=tk.LEFT)
```

- [ ] **Step 2: Render the queue.** Add a method that rebuilds the tree from the queue (Treeview iid = the item id as a string):

```python
    def _refresh_retry_tree(self) -> None:
        self._retry_tree.delete(*self._retry_tree.get_children())
        for it in self.retry_queue.items():
            status = "failed — gave up" if it.status == "failed" else f"retry {it.attempts}/3"
            self._retry_tree.insert("", tk.END, iid=str(it.id),
                                    values=(it.name, it.attempts, status, it.last_error))
```

- [ ] **Step 3: Enqueue on upload failure.** In `upload_file`'s failure branch (updated in Task 6), enqueue and refresh on the UI thread:

```python
        else:
            err = result.get("error", "upload failed") if isinstance(result, dict) else str(result)
            permanent = bool(result.get("permanent")) if isinstance(result, dict) else False
            self.root.after(0, self._log, f"✗  {path.name} — {err}")
            self.root.after(0, self._enqueue_failure, path, err, permanent)

    def _enqueue_failure(self, path, err, permanent) -> None:
        import time
        item = self.retry_queue.enqueue(path, err, permanent)
        if item.status == "pending":
            # Gate the FIRST auto-retry 60s out too (spec: "60-second delay
            # between attempts"); without this seed the next tick would retry
            # almost immediately. Manual Retry clears the gate to fire at once.
            self._retry_next[item.id] = time.monotonic() + 60
        self._refresh_retry_tree()
```

- [ ] **Step 4: Drive auto-retries on a timer.** Add a periodic tick that retries pending items no more often than every 60s per item. Track each item's last-attempt wall-clock with a dict keyed by item id (the controller owns timing, not the pure queue):

```python
    def _start_retry_timer(self) -> None:
        self._retry_next = {}  # item id -> monotonic seconds when it may retry next
        self._retry_tick()

    def _retry_tick(self) -> None:
        import time
        now = time.monotonic()
        for it in self.retry_queue.pending():
            due = self._retry_next.get(it.id, 0)
            if now >= due:
                self._retry_next[it.id] = now + 60
                self._do_retry(it)
        self.root.after(5000, self._retry_tick)  # poll every 5s; per-item gate is 60s

    def _do_retry(self, item) -> None:
        if self.client is None:
            return
        def work():
            # alias=None on retries: the "name next replay" entry was consumed
            # (and cleared) by the original upload; a retry must not re-tag.
            return self.client.upload_replay(item.path, session_id=self._session_id, alias=None)
        self.run_async(work, lambda res: self._on_retry_result(item, res))

    def _on_retry_result(self, item, result) -> None:
        ok, payload = result
        if ok:
            state.mark_uploaded(item.path.name, self.uploaded)
            self.retry_queue.record_result(item, ok=True)
            self._log(f"✓  {item.name} (retried)")
        else:
            err = payload.get("error", "upload failed") if isinstance(payload, dict) else str(payload)
            permanent = bool(payload.get("permanent")) if isinstance(payload, dict) else False
            self.retry_queue.record_result(item, ok=False, error=err, permanent=permanent)
        self._refresh_retry_tree()
```

Call `self._start_retry_timer()` once at the end of `__init__` (after `_load_saved_config`).

- [ ] **Step 5: Manual Retry / Dismiss buttons.**

```python
    def _selected_retry_item(self):
        sel = self._retry_tree.selection()
        if not sel:
            return None
        return self.retry_queue.get(int(sel[0]))

    def _retry_selected(self) -> None:
        item = self._selected_retry_item()
        if item is None:
            return
        self.retry_queue.reset(item)
        self._retry_next.pop(item.id, None)  # eligible immediately
        self._refresh_retry_tree()

    def _dismiss_selected(self) -> None:
        item = self._selected_retry_item()
        if item is None:
            return
        self.retry_queue.dismiss(item)
        self._refresh_retry_tree()
```

- [ ] **Step 6: Verify**
- `.venv/bin/python -m pytest tests/ -q` — green (no test imports main).
- Parse-check `main.py`.
- **Manual (Windows):** point the app at a bad API URL/key; drop a replay → it fails and appears in "Failed uploads" with `retry 1/3`; watch it climb to `retry 3/3` then `failed — gave up` over ~2 minutes; an auth error (401) lands straight at `failed — gave up`; Retry re-arms it (and retries within ~5s); Dismiss removes the row; fixing the URL and clicking Retry uploads it (`✓ … (retried)`) and the row disappears. Restarting the app re-finds any still-failed replay via catch-up (it was never marked uploaded).

- [ ] **Step 7: Commit**

```bash
git add main.py
git commit -m "feat: failed-upload retry queue UI with 60s auto-retry"
```

---

## Chunk 3: Auto-start + final verification

### Task 9: Auto-start watching on launch

**Files:**
- Modify: `config.py` (pure predicate), `main.py` (wiring)
- Test: `tests/test_config.py`

- [ ] **Step 1: Write the failing test** — append to `tests/test_config.py`:

```python
def test_is_complete_true_when_core_fields_present():
    c = cfg.Config(watch_dir="d", api_url="u", api_key="k")
    assert cfg.is_complete(c) is True


def test_is_complete_false_when_any_core_field_blank():
    assert cfg.is_complete(cfg.Config(watch_dir="", api_url="u", api_key="k")) is False
    assert cfg.is_complete(cfg.Config(watch_dir="d", api_url="", api_key="k")) is False
    assert cfg.is_complete(cfg.Config(watch_dir="d", api_url="u", api_key="")) is False
    assert cfg.is_complete(None) is False
```

- [ ] **Step 2: Run to verify failure** (`AttributeError: module 'config' has no attribute 'is_complete'`)

- [ ] **Step 3: Implement** — add to `config.py`:

```python
def is_complete(config: "Config | None") -> bool:
    """True when all three core fields are non-empty (player fields optional).
    Used to decide whether to auto-start watching on launch."""
    if config is None:
        return False
    return bool(config.watch_dir and config.api_url and config.api_key)
```

- [ ] **Step 4: Run to verify pass.** `.venv/bin/python -m pytest tests/test_config.py -q`

- [ ] **Step 5: Wire auto-start in `main.py`.** Add `auto` to `_start` so the log distinguishes the two paths:

```python
    def _start(self, auto: bool = False) -> None:
        ...
        verb = "Auto-started watching" if auto else "Watching"
        self._log(f"▶  {verb} {watch_dir}")
```

(Only the final log line changes; everything else in `_start` is unchanged.)

Add a `_maybe_autostart` method and call it from `main()` after the window is constructed (so the UI exists before watching/uploading logs land):

```python
    def _maybe_autostart(self) -> None:
        if self.observer is not None:   # already watching; self-defensive
            return
        conf = cfg.load()
        if cfg.is_complete(conf) and Path(conf.watch_dir).is_dir():
            self._start(auto=True)
```

(`_start` re-saves config from the entry fields — harmless idempotent I/O on launch, same values that were just loaded.)

In `main()`:

```python
    app = App(root)
    root.protocol("WM_DELETE_WINDOW", app._on_close)
    root.after(0, app._maybe_autostart)
    root.after(500, app._check_for_update)
    root.mainloop()
```

(Auto-start reads the freshly-loaded config; `_load_saved_config` already populated the entry fields in `__init__`, and `_start` reads those same fields — so a valid saved config starts watching immediately. An incomplete/invalid config falls through to today's manual flow.)

- [ ] **Step 6: Verify**
- `.venv/bin/python -m pytest tests/ -q` — green.
- Parse-check `main.py`.
- **Manual (Windows):** with a saved valid config, launching immediately logs `▶ Auto-started watching <dir>` and watches (no need to click Save & Start); Stop still works; with no/invalid config (bad folder), it does not auto-start and the manual flow is unchanged.

- [ ] **Step 7: Commit**

```bash
git add config.py main.py tests/test_config.py
git commit -m "feat: auto-start watching on launch when config is valid"
```

### Task 10: Final error-handling pass + verification

**Files:**
- Modify: `main.py` / modules as needed

- [ ] **Step 1: Audit** the three features against spec Part 3:
- **Update check (§3.3):** all failures silent (no banner, no log spam, no traceback) — confirm `fetch_latest_release` swallows everything and `_on_update_check` only acts on a truthy newer tag. Confirm the title bar shows the version.
- **Retry queue (§3.2):** permanent (401/422) lands directly at `failed — gave up`; transient climbs to 3 then stops; Retry resets; Dismiss removes; failed files are never `mark_uploaded`'d (so catch-up re-finds them); the per-item 60s gate holds; no network call runs on the UI thread (retries go through `run_async`).
- **Auto-start (§3.1):** only fires when config is complete and the dir exists; logs the distinct "Auto-started" message; Stop works.
- Confirm no tab/feature touches a tk widget from a worker thread (all via `root.after`).

- [ ] **Step 2: Full verification**
- `.venv/bin/python -m pytest tests/ -q` — capture the count; all green.
- Parse-check every module: `for f in main.py api_client.py update_check.py retry_queue.py version.py config.py state.py stats_format.py bridge.py tabs/*.py; do .venv/bin/python -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$f" || echo "FAIL $f"; done`
- Import-smoke the tkinter-free modules: `.venv/bin/python -c "import api_client, update_check, retry_queue, version, config, state, stats_format, bridge"`.
- **Manual end-to-end (Windows):** launch with a saved config → auto-starts watching; an update banner appears if a newer release exists; a failing upload enters the retry queue and progresses/retries/dismisses correctly; a recovered upload clears from the queue.

- [ ] **Step 3: Commit**

```bash
git add -A
git commit -m "polish: final QOL error-handling pass and verification"
```

---

## Out of scope (this plan / v1)

Upload-result desktop notifications, minimize-to-tray, and a self-replacing auto-updater are explicitly out of scope per the spec. The update check only links to the release page; the user downloads and replaces the EXE manually.
