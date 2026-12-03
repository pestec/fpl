"""Private helpers shared by my_entry_gw, my_squad, entries, top100_picks (rules + strict keys).

Which teams to build comes from `BuildContext.team_ids()`; the id resolver is `paths.team_id`.
"""

from __future__ import annotations

from typing import Any

import yaml

from fpl_intel.paths import CONFIG_DIR
from fpl_intel.paths import team_id as team_id  # the one resolver (re-exported)
from fpl_intel.transform.schemas import SilverValidationError


def _yaml(name: str) -> dict:
    return yaml.safe_load((CONFIG_DIR / name).read_text(encoding="utf-8"))


def rules() -> dict:
    return _yaml("rules.yaml")


def req(table: str, rec: Any, key: str, where: str = "") -> Any:
    """`rec[key]`, or a `missing required API field` SilverValidationError (schema drift)."""
    if not isinstance(rec, dict) or key not in rec:
        raise SilverValidationError(
            table, "missing required API field", f"{key!r}" + (f" ({where})" if where else "")
        )
    return rec[key]
