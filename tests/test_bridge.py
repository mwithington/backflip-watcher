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
    assert result_for_team("blue", None) is None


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
