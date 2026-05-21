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
