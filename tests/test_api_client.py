# tests/test_api_client.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx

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
    assert err["permanent"] is False
    assert calls["n"] == 2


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
    assert "old" in data
    assert "session end" in data  # actionable Discord hint preserved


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


def test_get_heatmap_200_wrong_content_type_is_error():
    def handler(request):
        return httpx.Response(200, content=b"oops", headers={"Content-Type": "text/plain"})
    ok, msg = _client(handler).get_heatmap("r1", "u1")
    assert ok is False
    assert "content type" in msg.lower()
