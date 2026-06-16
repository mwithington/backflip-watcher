# tests/test_stats_format.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from stats_format import header_line, team_block, fmt_pct, fmt_or_dash


def _stats():
    return {
        "map_name": "Mannfield_P", "game_mode": "Online",
        "winner": "blue", "team_0_score": 3, "team_1_score": 1,
        "players": [
            {"name": "Withy", "team": "blue", "score": 612, "goals": 2,
             "assists": 1, "saves": 3, "shots": 5, "avg_boost": 41.2,
             "time_zero_boost": 8.0, "time_full_boost": 12.0, "boost_used": 2300.0,
             "wasted_boost": 4.0, "ball_cam": 88.0, "time_on_ground": 61.0,
             "time_in_air": 39.0, "time_supersonic": 11.0,
             "time_defensive_half": 55.0, "time_offensive_half": 45.0,
             "avg_speed": 1430.0, "demos_inflicted": 1, "demos_taken": 0},
            {"name": "Opponent", "team": "orange", "score": 300, "goals": 1,
             "assists": 0, "saves": 1, "shots": 2, "avg_boost": None,
             "demos_inflicted": None, "demos_taken": None},
        ],
    }


def test_fmt_helpers():
    assert fmt_or_dash(None) == "—"
    assert fmt_or_dash(5) == "5"
    assert fmt_pct(None) == "—"
    assert fmt_pct(41.2) == "41%"


def test_header_line_includes_map_score_result():
    line = header_line(_stats())
    assert "Mannfield_P" in line
    assert "3–1" in line
    assert "BLUE WIN" in line


def test_team_block_blue_has_scoreboard_and_boost():
    block = team_block(_stats(), "blue")
    assert "Withy" in block
    assert "Scoreboard" in block
    assert "Boost" in block
    assert "612" in block


def test_team_block_omits_boost_when_all_none():
    block = team_block(_stats(), "orange")
    assert "Opponent" in block
    assert "Scoreboard" in block
    assert "Boost" not in block


def test_team_block_empty_team_returns_placeholder():
    s = _stats()
    s["players"] = [p for p in s["players"] if p["team"] == "blue"]
    assert team_block(s, "orange") == "(no players)"


# --- format_duration ---

def test_format_duration_minutes_seconds():
    from stats_format import format_duration
    assert format_duration(312) == "5:12"
    assert format_duration(60) == "1:00"
    assert format_duration(5) == "0:05"
    assert format_duration(0) == "0:00"


def test_format_duration_none_is_dash():
    from stats_format import format_duration
    assert format_duration(None) == "—"
