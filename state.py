# state.py
import json
from pathlib import Path

STATE_PATH = Path(__file__).parent / "uploaded.json"


def load(path: Path = STATE_PATH) -> set[str]:
    if not path.exists():
        return set()
    return set(json.loads(path.read_text(encoding="utf-8")))


def save(uploaded: set[str], path: Path = STATE_PATH) -> None:
    path.write_text(json.dumps(sorted(uploaded)), encoding="utf-8")


def mark_uploaded(filename: str, uploaded: set[str], path: Path = STATE_PATH) -> None:
    uploaded.add(filename)
    save(uploaded, path)
