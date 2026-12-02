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


def load_source_settings(source: str = "fpl") -> dict:
    """Settings for one source from `config/sources.yaml`. Fails loudly on a missing section."""
    cfg = yaml.safe_load((CONFIG_DIR / "sources.yaml").read_text(encoding="utf-8"))
    if source not in cfg:
        raise KeyError(f"config/sources.yaml has no section {source!r}")
    return cfg[source]
