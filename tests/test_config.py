# backflip-watcher/tests/test_config.py
from pathlib import Path
import pytest
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
import config as cfg


def test_load_returns_none_when_no_file(tmp_path):
    assert cfg.load(tmp_path / "config.toml") is None


def test_save_creates_file(tmp_path):
    p = tmp_path / "config.toml"
    c = cfg.Config(watch_dir="C:\\Demos", api_url="http://x.com", api_key="abc")
    cfg.save(c, p)
    assert p.exists()


def test_save_and_load_roundtrip(tmp_path):
    p = tmp_path / "config.toml"
    c = cfg.Config(watch_dir="C:\\Demos", api_url="http://x.com/replay", api_key="secret")
    cfg.save(c, p)
    loaded = cfg.load(p)
    assert loaded.watch_dir == "C:\\Demos"
    assert loaded.api_url == "http://x.com/replay"
    assert loaded.api_key == "secret"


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
    assert loaded.player_name == ""


def test_is_complete_true_when_core_fields_present():
    c = cfg.Config(watch_dir="d", api_url="u", api_key="k")
    assert cfg.is_complete(c) is True


def test_is_complete_false_when_any_core_field_blank():
    assert cfg.is_complete(cfg.Config(watch_dir="", api_url="u", api_key="k")) is False
    assert cfg.is_complete(cfg.Config(watch_dir="d", api_url="", api_key="k")) is False
    assert cfg.is_complete(cfg.Config(watch_dir="d", api_url="u", api_key="")) is False
    assert cfg.is_complete(None) is False
