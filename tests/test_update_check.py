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
    assert parse_version("v1.") is None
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


def test_fetch_latest_release_missing_keys_returns_none():
    def handler(request):
        return httpx.Response(200, json={})
    assert fetch_latest_release(client=_client(handler)) == (None, None)
