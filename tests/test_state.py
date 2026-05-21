# backflip-watcher/tests/test_state.py
from pathlib import Path
import pytest
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
import state


def test_load_returns_empty_set_when_no_file(tmp_path):
    result = state.load(tmp_path / "uploaded.json")
    assert result == set()


def test_mark_uploaded_adds_and_saves(tmp_path):
    p = tmp_path / "uploaded.json"
    uploaded = state.load(p)
    state.mark_uploaded("game.replay", uploaded, p)
    assert "game.replay" in uploaded
    reloaded = state.load(p)
    assert "game.replay" in reloaded


def test_mark_uploaded_multiple_files(tmp_path):
    p = tmp_path / "uploaded.json"
    uploaded = state.load(p)
    state.mark_uploaded("a.replay", uploaded, p)
    state.mark_uploaded("b.replay", uploaded, p)
    reloaded = state.load(p)
    assert reloaded == {"a.replay", "b.replay"}
