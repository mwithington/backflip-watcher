# backflip-watcher/tests/test_uploader.py
from pathlib import Path
import pytest
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from unittest.mock import MagicMock, patch, mock_open
import uploader


def _mock_response(status_code: int, body: dict = None):
    r = MagicMock()
    r.status_code = status_code
    r.json.return_value = body or {}
    return r


def test_upload_returns_true_on_200(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    with patch("uploader.httpx.post", return_value=_mock_response(200, {"ok": True})):
        ok, msg = uploader.upload("http://example.com/replay", "secret", replay)
    assert ok is True


def test_upload_returns_false_on_401_no_retry(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    with patch("uploader.httpx.post", return_value=_mock_response(401, {"error": "unauthorized"})) as mock_post:
        ok, msg = uploader.upload("http://example.com/replay", "secret", replay)
    assert ok is False
    assert "unauthorized" in msg.lower()
    assert mock_post.call_count == 1  # no retry on 401


def test_upload_returns_false_on_422_no_retry(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    with patch("uploader.httpx.post", return_value=_mock_response(422, {"error": "corrupt"})) as mock_post:
        ok, msg = uploader.upload("http://example.com/replay", "secret", replay)
    assert ok is False
    assert mock_post.call_count == 1  # no retry on parse error


def test_upload_retries_once_on_500(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    with patch("uploader.httpx.post", return_value=_mock_response(500)) as mock_post:
        with patch("uploader.time.sleep"):
            ok, msg = uploader.upload("http://example.com/replay", "secret", replay)
    assert ok is False
    assert mock_post.call_count == 2  # retried once


def test_upload_succeeds_on_second_attempt(tmp_path):
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    responses = [_mock_response(500), _mock_response(200, {"ok": True})]
    with patch("uploader.httpx.post", side_effect=responses):
        with patch("uploader.time.sleep"):
            ok, msg = uploader.upload("http://example.com/replay", "secret", replay)
    assert ok is True


def test_upload_returns_false_on_timeout(tmp_path):
    import httpx
    replay = tmp_path / "game.replay"
    replay.write_bytes(b"data")
    with patch("uploader.httpx.post", side_effect=httpx.ReadTimeout("timed out")):
        with patch("uploader.time.sleep"):
            ok, msg = uploader.upload("http://example.com/replay", "secret", replay)
    assert ok is False
    assert "timed out" in msg.lower()
