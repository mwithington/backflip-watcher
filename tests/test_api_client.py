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
