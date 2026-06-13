# update_check.py
"""Pure version handling + GitHub-release fetch for the update check.
No tkinter. All failures are soft (None / False) — the update check must
never interrupt the app."""


def parse_version(tag) -> tuple[int, ...] | None:
    """'v1.42' or '1.42' -> (1, 42). None on anything non-numeric."""
    if not tag or not isinstance(tag, str):
        return None
    raw = tag[1:] if tag.startswith("v") else tag
    parts = raw.split(".")
    try:
        return tuple(int(p) for p in parts)
    except ValueError:
        return None


def is_newer(latest_tag: str, current: str) -> bool:
    """True iff latest_tag parses to a strictly greater version than current.
    False if either side is unparseable."""
    a = parse_version(latest_tag)
    b = parse_version(current)
    if a is None or b is None:
        return False
    return a > b
