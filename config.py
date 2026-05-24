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
        f"watch_dir = {_toml_str(config.watch_dir)}\n"
        f"api_url   = {_toml_str(config.api_url)}\n"
        f"api_key   = {_toml_str(config.api_key)}\n",
        encoding="utf-8",
    )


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
