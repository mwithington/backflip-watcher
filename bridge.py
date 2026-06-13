# bridge.py
"""Pure helpers bridging player identifiers and computing win/loss.

Stats payloads carry platform_id only; config stores the players-table UUID.
The cached /players list maps between them."""


def platform_id_for(players: list[dict], player_id: str) -> str | None:
    for p in players:
        if p.get("id") == player_id:
            return p.get("platform_id")
    return None


def result_for_team(winner: str | None, team: str | None) -> str | None:
    """WIN/LOSS/DRAW for a player on `team`, or None if team is unknown.

    The API uses winner=None to mean a true draw (regulation tie with no OT
    winner), so None maps to DRAW, not "undetermined"."""
    if not team:
        return None
    if winner is None:
        return "DRAW"
    return "WIN" if winner == team else "LOSS"


def result_for_player(stats: dict, platform_id: str | None) -> str | None:
    """Find the player in the stats payload by platform_id and compute result.
    None if platform_id is falsy or not present in the payload."""
    if not platform_id:
        return None
    for p in stats.get("players", []):
        if p.get("platform_id") == platform_id:
            return result_for_team(stats.get("winner"), p.get("team"))
    return None
