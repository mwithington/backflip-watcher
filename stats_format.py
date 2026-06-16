# stats_format.py
"""Pure rendering of a stats payload dict into aligned monospaced text.
Mirrors the column layout of the Discord embed (bot/formatter.py)."""

_NAME_W = 12
_DASH = "—"


def fmt_or_dash(val) -> str:
    return _DASH if val is None else str(val)


def fmt_pct(val) -> str:
    return _DASH if val is None else f"{val:.0f}%"


def fmt_round(val) -> str:
    return _DASH if val is None else str(int(round(val)))


def format_duration(seconds) -> str:
    """Whole seconds -> 'M:SS'. '—' when unknown."""
    if seconds is None:
        return _DASH
    total = int(seconds)
    return f"{total // 60}:{total % 60:02d}"


def header_line(stats: dict) -> str:
    map_name = stats.get("map_name") or "Unknown Map"
    mode = stats.get("game_mode") or "Unknown Mode"
    t0, t1 = stats.get("team_0_score"), stats.get("team_1_score")
    score = f"  {t0}–{t1}" if t0 is not None and t1 is not None else ""
    winner = stats.get("winner")
    result = "  ·  BLUE WIN" if winner == "blue" else "  ·  ORANGE WIN" if winner == "orange" else ""
    return f"{map_name}  ·  {mode}{score}{result}"


def _name(p: dict) -> str:
    return (p.get("name") or "Unknown")[:_NAME_W].ljust(_NAME_W)


def _scoreboard(players: list[dict]) -> str:
    hdr = f"{'Player':<{_NAME_W}} {'Sc':>5} {'G':>3} {'A':>3} {'Sv':>3} {'Sh':>3}"
    rows = [hdr]
    for p in players:
        rows.append(
            f"{_name(p)} {fmt_or_dash(p.get('score')):>5} {fmt_or_dash(p.get('goals')):>3} "
            f"{fmt_or_dash(p.get('assists')):>3} {fmt_or_dash(p.get('saves')):>3} "
            f"{fmt_or_dash(p.get('shots')):>3}"
        )
    return "Scoreboard\n" + "\n".join(rows)


def _boost(players: list[dict]) -> str:
    hdr = f"{'Player':<{_NAME_W}} {'Avg':>5} {'0%':>4} {'Full':>5} {'Used':>5} {'Wst':>4} {'Cam':>4}"
    rows = [hdr]
    for p in players:
        rows.append(
            f"{_name(p)} {fmt_pct(p.get('avg_boost')):>5} {fmt_pct(p.get('time_zero_boost')):>4} "
            f"{fmt_pct(p.get('time_full_boost')):>5} {fmt_round(p.get('boost_used')):>5} "
            f"{fmt_pct(p.get('wasted_boost')):>4} {fmt_pct(p.get('ball_cam')):>4}"
        )
    return "Boost\n" + "\n".join(rows)


def _positioning(players: list[dict]) -> str:
    hdr = f"{'Player':<{_NAME_W}} {'Gnd':>4} {'Air':>4} {'Supr':>5} {'Def':>5} {'Off':>5} {'Spd':>5}"
    rows = [hdr]
    for p in players:
        rows.append(
            f"{_name(p)} {fmt_pct(p.get('time_on_ground')):>4} {fmt_pct(p.get('time_in_air')):>4} "
            f"{fmt_pct(p.get('time_supersonic')):>5} {fmt_pct(p.get('time_defensive_half')):>5} "
            f"{fmt_pct(p.get('time_offensive_half')):>5} {fmt_round(p.get('avg_speed')):>5}"
        )
    return "Positioning\n" + "\n".join(rows)


def _demos(players: list[dict]) -> str:
    hdr = f"{'Player':<{_NAME_W}} {'Infl':>5} {'Taken':>6}"
    rows = [hdr]
    for p in players:
        rows.append(
            f"{_name(p)} {fmt_or_dash(p.get('demos_inflicted')):>5} "
            f"{fmt_or_dash(p.get('demos_taken')):>6}"
        )
    return "Demos\n" + "\n".join(rows)


def team_block(stats: dict, team: str) -> str:
    players = [p for p in stats.get("players", []) if p.get("team") == team]
    if not players:
        return "(no players)"
    sections = [_scoreboard(players)]
    if any(p.get("avg_boost") is not None for p in players):
        sections.append(_boost(players))
    if any(p.get("time_on_ground") is not None for p in players):
        sections.append(_positioning(players))
    if any(p.get("demos_inflicted") is not None for p in players):
        sections.append(_demos(players))
    return "\n\n".join(sections)
