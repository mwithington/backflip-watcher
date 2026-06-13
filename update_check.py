# update_check.py
"""Pure version handling + GitHub-release fetch for the update check.
No tkinter. All failures are soft (None / False) — the update check must
never interrupt the app."""
import httpx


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


RELEASES_URL = "https://api.github.com/repos/mwithington/backflip-watcher/releases/latest"


def fetch_latest_release(*, client: httpx.Client | None = None) -> tuple[str | None, str | None]:
    """GET the latest non-prerelease release. Returns (tag_name, html_url),
    or (None, None) on any failure (offline, rate-limited, 404, bad JSON)."""
    try:
        if client is not None:
            resp = client.get(RELEASES_URL)
        else:
            resp = httpx.get(RELEASES_URL, timeout=10)
        if resp.status_code != 200:
            return None, None
        body = resp.json()
        return body.get("tag_name"), body.get("html_url")
    except Exception:
        return None, None
