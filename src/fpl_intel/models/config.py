"""Model configuration: `config/params.yaml` (tunables) as a plain dict.

Model functions take `params` explicitly (tests pass synthetic dicts); `None` means "load the
versioned file". Nothing here has defaults for tunables: a missing key fails loudly where it is
read.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from fpl_intel.paths import CONFIG_DIR

PARAMS_PATH = CONFIG_DIR / "params.yaml"
RULES_PATH = CONFIG_DIR / "rules.yaml"


def load_params(path: Path | None = None) -> dict[str, Any]:
    """Parsed `config/params.yaml` (or `path`)."""
    return yaml.safe_load((path or PARAMS_PATH).read_text(encoding="utf-8"))


def load_rules(path: Path | None = None) -> dict[str, Any]:
    """Parsed `config/rules.yaml` (or `path`): game rules and scoring."""
    return yaml.safe_load((path or RULES_PATH).read_text(encoding="utf-8"))


def section(params: Mapping[str, Any] | None, name: str) -> Mapping[str, Any]:
    """`params[name]`, loading the versioned file when `params` is None; raises if missing."""
    p = load_params() if params is None else params
    if name not in p:
        raise KeyError(f"params has no '{name}' section")
    return p[name]
