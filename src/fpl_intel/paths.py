"""Filesystem locations. Every reader and writer resolves data paths through `data_dir()`."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"


def data_dir() -> Path:
    """Data root: `$FPL_DATA_DIR` if set, else `<repo>/data`. Read on every call."""
    env = os.environ.get("FPL_DATA_DIR")
    return Path(env) if env else REPO_ROOT / "data"


def bronze_dir() -> Path:
    return data_dir() / "bronze"


def silver_dir() -> Path:
    return data_dir() / "silver"


def duckdb_path() -> Path:
    return data_dir() / "fpl.duckdb"


TEAM_ENV = "FPL_TEAM_ID"


def load_team_config() -> dict:
    """`config/team.yaml` as a dict."""
    return yaml.safe_load((CONFIG_DIR / "team.yaml").read_text(encoding="utf-8"))


def _validate_team_id(value: object, source: str) -> int:
    """A positive int no larger than `config/team.yaml: team_id_max`; anything else raises."""
    cap = load_team_config()["team_id_max"]
    if isinstance(value, bool):
        raise ValueError(f"team id from {source} must be an integer, got {value!r}")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        number = int(value.strip())
    else:
        raise ValueError(f"team id from {source} must be a positive integer, got {value!r}")
    if not 1 <= number <= int(cap):
        raise ValueError(f"team id from {source} must be between 1 and {cap}, got {number}")
    return number


def team_id(arg: int | str | None = None) -> int:
    """The one team-id resolver: `arg` (CLI `--team`) > env `FPL_TEAM_ID` > `config/team.yaml`.

    A blank `arg` or env value counts as unset. The winning value is validated (positive integer,
    at most `team_id_max`); an invalid one raises `ValueError` naming where it came from, it never
    falls through to the next source.
    """
    if arg is not None and str(arg).strip() != "":
        return _validate_team_id(arg, "--team")
    env = os.environ.get(TEAM_ENV)
    if env is not None and env.strip() != "":
        return _validate_team_id(env, f"environment variable {TEAM_ENV}")
    return _validate_team_id(load_team_config()["team_id"], "config/team.yaml")


def parse_team_ids(text: str | None) -> list[int]:
    """`"312597, 123"` -> `[312597, 123]` (validated, de-duplicated, order kept). Blank -> `[]`."""
    if text is None or not text.strip():
        return []
    ids: list[int] = []
    for part in text.split(","):
        number = _validate_team_id(part, "--team")
        if number not in ids:
            ids.append(number)
    return ids


def load_source_settings(source: str = "fpl") -> dict:
    """Settings for one source from `config/sources.yaml`. Fails loudly on a missing section."""
    cfg = yaml.safe_load((CONFIG_DIR / "sources.yaml").read_text(encoding="utf-8"))
    if source not in cfg:
        raise KeyError(f"config/sources.yaml has no section {source!r}")
    return cfg[source]


def docs_root() -> Path:
    """Docs root: `$FPL_DOCS_ROOT` if set, else `<repo>/docs`. Read on every call."""
    env = os.environ.get("FPL_DOCS_ROOT")
    return Path(env) if env else REPO_ROOT / "docs"
