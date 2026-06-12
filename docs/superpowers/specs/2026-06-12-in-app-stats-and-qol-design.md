# In-App Stats & QOL Features — Design

**Date:** 2026-06-12
**Repos affected:** `backflip-bot` (API), `backflip-watcher` (app)
**Status:** Approved design, pending implementation plans

## Overview

The watcher currently uploads Rocket League replays to the backflip-bot API and
gets back only `{"ok": true}`. All parsed stats live server-side and are only
visible through Discord. This design brings full stat parity into the watcher
app — post-game stats, session aggregates, player history, and heatmaps — plus
several quality-of-life improvements: replay aliases, auto-start watching, a
failed-upload retry queue, and an update check.

Architecture decision: the bot remains the single source of truth for replay
parsing and stat computation. The upload response is enriched with the stats
the handler already computes, and a small set of read-only GET endpoints
exposes historical data. The watcher is a pure API client. (Alternatives
rejected: a generic `POST /query` endpoint — harder to test, no benefit at this
scale; client-side parsing via bundled rrrocket — duplicates stat logic, bloats
the EXE, and risks drift from what Discord shows.)

Delivery is three sequential plans/PRs:

1. **backflip-bot** — serializer, enriched upload response, alias column,
   read endpoints, cog refactor.
2. **backflip-watcher** — API client, tabbed UI restructure, stats views,
   heatmap display, player picker, alias-at-upload field.
3. **backflip-watcher** — auto-start, retry queue, update check.

Rollout is order-independent: an old watcher ignores the new response fields;
a new watcher against an old bot shows "stats unavailable — update the bot."

---

## Part 1: Bot API (backflip-bot)

### 1.1 Stats serializer

New serialization functions (in `bot/stats.py` or alongside the dataclasses)
converting replay data to a JSON-safe dict. Input is `ReplayData`-level
metadata plus the `FilteredReplay` players — `FilteredReplay` alone lacks the
match metadata. Note: `parse_replay` currently always yields
`duration_seconds=None` (never computed), so that field is `null` in practice
today; the serializer passes it through rather than fixing the parser. Shape:

```json
{
  "replay_id": "<uuid>",
  "alias": "<string|null>",
  "map_name": "...", "game_mode": "...", "match_date": "<iso8601|null>",
  "duration_seconds": 312, "winner": "blue|orange|null",
  "team_0_score": 3, "team_1_score": 2,
  "players": [
    {
      "name": "...", "platform_id": "...", "team": "blue", "is_bot": false,
      "score": 410, "goals": 1, "assists": 0, "saves": 2, "shots": 3,
      "avg_boost": 41.2, "time_zero_boost": 8.1, "time_full_boost": 12.0,
      "boost_used": 2310.0, "wasted_boost": 4.2,
      "time_on_ground": 61.0, "time_in_air": 39.0, "time_supersonic": 11.5,
      "time_defensive_half": 55.0, "time_offensive_half": 45.0,
      "avg_speed": 1430.0, "demos_inflicted": 1, "demos_taken": 0,
      "ball_cam": 88.0
    }
  ]
}
```

All player stat fields are nullable (parser produces `None` when network data
is unavailable); the serializer passes `None` through as JSON `null`.

Players are identified in this payload by `platform_id` only (the parser
doesn't know players-table UUIDs). Clients needing a UUID — heatmap requests,
matching the configured player — join against `GET /players` on
`platform_id` (see 2.2).

Supporting refactor: recomputing stats from stored `raw_json` (duplicate
uploads, `GET .../stats`) requires splitting `parse_replay` so the
JSON-dict → `ReplayData` conversion is callable without shelling out to
rrrocket on a file. Plan 1 includes this extraction.

### 1.2 Enriched upload response

`POST /replay` returns the serialized stats it already computes:

- Success: `{"ok": true, "replay_id": "...", "stats": {...}}`
- Duplicate: `{"ok": true, "duplicate": true, "replay_id": "<existing>",
  "stats": {...}}` — stats recomputed from the stored `raw_json` so the
  watcher can still display the game.

`POST /replay` also accepts a new optional multipart field `alias` (see 1.3).
Alias failures never fail the upload; the response carries an `alias_error`
string instead:

- Name collision: `"alias_error": "name already taken"`.
- Duplicate replay: the alias is not applied to the existing replay;
  `"alias_error": "duplicate replay — alias not applied"`.

If `_persist_replay` fails (or the cog isn't loaded), the response still
returns the in-memory `stats` but with `"replay_id": null` — the watcher
shows the game in Last Game and disables history-dependent actions for it.
This requires `_persist_replay` to return the new replay id (it currently
returns nothing) and the handler to detect persist failure instead of only
logging it.

### 1.3 Replay aliases

- Schema: `ALTER TABLE replays ADD COLUMN alias TEXT;` plus a per-guild
  case-insensitive unique partial index:
  `CREATE UNIQUE INDEX ... ON replays (guild_id, LOWER(alias)) WHERE alias IS NOT NULL;`
- `PATCH /replays/{id}/alias` with body `{"alias": "name"}` sets/renames;
  `{"alias": null}` clears. 404 unknown replay, 409 collision, 422 invalid
  (empty string, > 64 chars, or a string parseable as a UUID — reserved to
  keep id lookups unambiguous).
- Anywhere the HTTP API accepts `{id_or_alias}`, resolution is: try UUID
  parse → lookup by id; otherwise lookup by `LOWER(alias)`.
- Discord parity: bot commands that take a replay id (`/backflip heatmap
  replay_id`, etc.) also match by alias, and replay listings display the alias
  when set.

### 1.4 Read endpoints

All under the existing aiohttp app, all requiring `X-API-Key` (same check as
current handlers). Where a guild scope applies (replays, sessions), it comes
from the `GUILD_ID` env var, matching how `handle_session_start` resolves it;
the `players` table has no guild column, so `GET /players` is global.
Note: `handle_replay` persists `replays.guild_id` from the auto-post
channel's guild, not from `GUILD_ID` — identical in this single-guild
deployment; reads should scope the same way writes resolve it to keep the
invariant.

Identifier convention: every `player_id` parameter below is the
players-table UUID (`players.id`). Handlers that need a platform id (heatmap)
resolve UUID → `platform_id` internally.

| Endpoint | Returns |
|---|---|
| `GET /players` | `{"players": [{"id", "name", "platform_id"}]}` — all known players, name-sorted |
| `GET /replays?player_id=&session_id=&limit=` | `{"replays": [{"id", "alias", "map_name", "match_date", "team_0_score", "team_1_score", "winner", "session_id"}]}` newest first, default/max limit 50. When `player_id` is given, each row also includes `player_team` ("blue"/"orange", from `replay_players`) so the client can compute win/loss |
| `GET /replays/{id_or_alias}/stats` | Same shape as upload `stats` (recomputed from stored `raw_json`) |
| `GET /replays/{id_or_alias}/heatmap?player_id=` | PNG bytes (`image/png`); resolves the UUID to `platform_id`, then reuses `bot/heatmap.py` on stored `raw_json`. 404 if replay missing or player has no positioning data in it |
| `GET /sessions?limit=` | `{"sessions": [{"id", "name", "started_at", "ended_at", "replay_count"}]}` newest first |
| `GET /sessions/{id}/stats?player_id=` | Aggregates mirroring `/backflip session stats` for that single player: totals/averages across the session's replays plus win/loss record. `player_id` is **required** (422 if missing) — the Discord command's "default to invoker's linked player" has no HTTP equivalent |

Error model for all: 401 bad key, 422 malformed input, 404 missing resource,
409 conflict, 500 logged internal error. The heatmap endpoint returns JSON
errors with appropriate status; success is the only `image/png` response.

### 1.5 Cog refactor

The aggregation logic inside the cog's `session_stats` and the history-listing
logic move into a non-Discord module (extend `bot/stats.py` or new
`bot/queries.py`) shared by the Discord command and the HTTP endpoint. The cog
becomes a thin presenter. This is required, not optional — without it the
HTTP endpoints would fork the computation.

### 1.6 Bot testing

- `tests/test_api.py` pattern (aiohttp test client, fake pool) extended to
  every new endpoint: auth, happy path, 404/409/422.
- Serializer: `FilteredReplay` → dict round-trip against expected JSON,
  including all-`None` stat fields.
- Extracted aggregation functions get direct unit tests in `test_stats.py`.
- Alias resolution: UUID-vs-alias precedence, case-insensitivity, reserved
  UUID-shaped alias rejection.

---

## Part 2: Watcher UI restructure (backflip-watcher)

### 2.1 Module layout

```
main.py          # app shell, Notebook, Watcher tab, threading helpers
api_client.py    # all HTTP calls (absorbs uploader.py), typed wrappers
tabs/last_game.py
tabs/session.py
tabs/history.py
tabs/heatmap.py
config.py        # + player_id, player_name fields
state.py         # unchanged
```

The new `Config` fields get defaults (`player_id: str = ""`, etc.) —
`config.load()` constructs `Config(**data)` and treats `TypeError` as "no
config", so fields without defaults would silently discard every existing
saved config. `config.save()` hardcodes the field list and is updated to
write the new fields too.

`api_client.py` exposes one function per endpoint
(`upload_replay`, `start_session`, `end_session`, `get_players`,
`get_replays`, `get_replay_stats`, `get_heatmap_png`, `get_sessions`,
`get_session_stats`, `set_alias`), each returning `(ok, data_or_error)`
with the existing single-retry-on-transient behavior preserved for uploads.
Existing session/upload httpx calls in `main.py` migrate here.

Threading model unchanged: network calls run in daemon `threading.Thread`s,
UI updates marshalled via `root.after(0, ...)`.

### 2.2 Tabs

Root window becomes a `ttk.Notebook` with five tabs:

- **Watcher** — existing controls (folder, URL, key, session row, start/stop,
  log) plus: player picker dropdown (fed by `GET /players`, persisted to
  config), "Name next replay" entry (consumed by exactly one upload, then
  auto-cleared), the retry queue list (Part 3), and the update banner (Part 3).
- **Last Game** — renders the most recent upload response's `stats`: header
  (map, mode, duration, final score, win/loss) and per-team player tables in
  sub-sections matching the Discord embed (scoreboard, boost, positioning,
  demos). Monospaced text or `ttk.Treeview`; `None` renders as `—`
  (same convention as `bot/formatter.py`).
- **Session** — session dropdown (`GET /sessions`, defaults to the active
  session when one is running) + player dropdown + Refresh button; shows
  `GET /sessions/{id}/stats` aggregates. No polling.
- **History** — list from `GET /replays` filtered to the configured player
  (alias, map, score, result, date); result is computed client-side from
  `winner` + `player_team`. When no player is configured yet, the list shows
  all replays with the result column blank. Row actions: View stats (opens
  the Last Game-style rendering for that replay), Heatmap (switches to
  Heatmap tab with that replay selected), Rename (prompt →
  `PATCH .../alias`).
- **Heatmap** — replay context (set from History or defaulting to the last
  upload), player dropdown for that replay, fetch button; displays the PNG
  via Pillow `ImageTk`. **New dependency: Pillow** — added to
  requirements.txt *and* to the hardcoded `pip install` line in
  `.github/workflows/build.yml`, or the EXE ships without it.

**Bridging platform_id ↔ player UUID.** Stats payloads identify players by
`platform_id`; UUID-taking endpoints (heatmap) and the configured player
(stored as UUID) are bridged by joining against the cached `GET /players`
list on `platform_id`. Players with `platform_id = null` (bots, parse
misses) can't be mapped: they're excluded from the Heatmap tab's player
dropdown (exclusion rule: any player with no match in the cached
`GET /players` list), and Last Game's win/loss header falls back to neutral
wording (final score only) if the configured player can't be matched in the
payload. The top-level `replay_id` in the upload response is the
authoritative one for the watcher; the copy inside `stats` is informational.

### 2.3 Watcher-side error handling

- Every tab fetch has one failure path: a log line plus an inline
  "couldn't load — Retry" label in the tab body. No popups.
- Heatmap responses are checked for `Content-Type: image/png` before being
  handed to Pillow; JSON error bodies render their `error` message.
- If an upload response lacks `stats` (old bot), upload success logs as today
  and Last Game shows "stats unavailable — update the bot."
- If `alias_error` is present in an upload response, log it
  (`✗ alias 'x' already taken — replay uploaded without alias`).

### 2.4 Watcher testing

- `api_client.py`: full coverage via `httpx.MockTransport` — every wrapper,
  auth failure, malformed JSON, the upload retry behavior (port existing
  uploader tests).
- Stats rendering: the row/section formatting is implemented as pure
  string-producing functions, unit-tested without tkinter.
- tkinter views stay thin (layout + event wiring only); no UI automation.

---

## Part 3: QOL behaviors (backflip-watcher)

### 3.1 Auto-start watching

On launch, if saved config exists and the watch dir is a valid directory, the
app immediately runs the existing start path and logs
`▶ Auto-started watching <dir>`. Invalid/missing config falls back to current
manual behavior. No opt-out toggle in v1; Stop still works.

### 3.2 Failed-upload retry queue

- `upload()` keeps its single immediate retry. A final failure enqueues the
  file into a visible queue on the Watcher tab (`ttk.Treeview`: filename,
  attempts, last error, status).
- One queue "attempt" = one `upload()` call (which internally makes up to two
  HTTP requests). Queue entries auto-retry with a 60-second delay between
  attempts, **max 3 total attempts** (the initial `upload()` call counts as
  attempt 1). After attempt 3 fails, status becomes `failed — gave up`; the
  row offers **Retry** (resets the counter) and **Dismiss**.
- Permanent errors (401, 422) skip auto-retry and go straight to `failed`.
- Queue state is a pure-Python state machine (attempt counting,
  permanent-error short-circuit, max-3 cap) tested without tkinter.
- In-memory only: failed files are never written to `state.json` (already
  true), so the existing catch-up scan re-finds them after an app restart.

### 3.3 Update check

The current release process is incompatible with an update check: CI
publishes every master build to a single rolling release with fixed
`tag_name: latest` and `prerelease: true`, and GitHub's `/releases/latest`
endpoint excludes prereleases (it would 404 today). The release process
changes as part of this feature:

- **CI versioning:** the build workflow derives the version
  `1.<github.run_number>`, writes `version.py`
  (`__version__ = "1.<run_number>"`) before PyInstaller runs, and publishes a
  **versioned, non-prerelease** release tagged `v1.<run_number>` instead of
  the rolling `latest` release (the existing `latest` release/tag is
  retired). The release body keeps the current setup instructions. The app
  shows the version in its title bar. A default `version.py` with
  `__version__ = "0.0"` is committed so dev runs outside CI work; `0.0`
  always compares older, which is harmless.
- **Check:** on launch, a background thread calls
  `GET https://api.github.com/repos/mwithington/backflip-watcher/releases/latest`
  (unauthenticated). The tag is compared numerically after stripping the
  leading `v` (`1.<run_number>` components; comparison unit-tested). If
  newer, the Watcher tab shows a non-blocking banner:
  `Update available: v1.N — Download`, where Download opens the release page
  via `webbrowser.open()`.
- No self-updating EXE in v1 (running EXEs can't self-overwrite on Windows).
- All check failures (offline, rate limit, bad JSON, no releases yet) are
  silent.

---

## Out of scope (v1)

- Upload-result desktop notifications (considered, not selected).
- Minimize-to-tray.
- Self-replacing auto-update.
- Any watcher-side replay parsing.
- Multi-guild support in the HTTP API (guild comes from `GUILD_ID`, as today).
