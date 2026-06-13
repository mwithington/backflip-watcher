# config.py
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

CONFIG_PATH = Path(sys.executable).parent / "config.toml"


@dataclass
class Config:
    watch_dir: str
    api_url: str
    api_key: str
    player_id: str = ""
    player_name: str = ""


def load(path: Path = CONFIG_PATH) -> "Config | None":
    if not path.exists():
        return None
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
        return Config(**data)
    except (tomllib.TOMLDecodeError, TypeError, KeyError):
        return None


def save(config: Config, path: Path = CONFIG_PATH) -> None:
    path.write_text(
        f"watch_dir   = {_toml_str(config.watch_dir)}\n"
        f"api_url     = {_toml_str(config.api_url)}\n"
        f"api_key     = {_toml_str(config.api_key)}\n"
        f"player_id   = {_toml_str(config.player_id)}\n"
        f"player_name = {_toml_str(config.player_name)}\n",
        encoding="utf-8",
    )


def is_complete(config: "Config | None") -> bool:
    """True when all three core fields are non-empty (player fields optional).
    Used to decide whether to auto-start watching on launch."""
    if config is None:
        return False
    return bool(config.watch_dir and config.api_url and config.api_key)


def _toml_str(value: str) -> str:
    escaped = (
        value
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\b", "\\b")
        .replace("\f", "\\f")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'
