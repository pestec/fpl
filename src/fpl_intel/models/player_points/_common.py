"""Shared helpers for the player-points components (silver access, as-of filters, params)."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

import polars as pl

from fpl_intel.models.config import section

SilverSource = Mapping[str, pl.DataFrame] | Callable[[str], pl.DataFrame]

_WEIGHT_TOL = 1e-9


def table(silver: SilverSource, name: str) -> pl.DataFrame:
    """Silver table `name` from a mapping or a loader callable."""
    if callable(silver):
        return silver(name)
    if name not in silver:
        raise KeyError(f"silver input is missing table '{name}'")
    return silver[name]


def check_as_of(as_of_gw: int) -> None:
    if isinstance(as_of_gw, bool) or not isinstance(as_of_gw, int) or as_of_gw < 1:
        raise ValueError(f"as_of_gw must be an int >= 1, got {as_of_gw!r}")


def finished_matches(player_gw: pl.DataFrame, as_of_gw: int) -> pl.DataFrame:
    """Silver `player_gw` rows of finished matches with `gw <= as_of_gw` (no look-ahead)."""
    check_as_of(as_of_gw)
    return player_gw.filter(
        pl.col("gw").is_not_null() & (pl.col("gw") <= as_of_gw) & pl.col("fixture_finished")
    )


def in_window(as_of_gw: int, window_gws: int) -> pl.Expr:
    """Rows in the last `window_gws` **gameweeks** `(as_of_gw - window, as_of_gw]`.

    Counted in GWs, not matches (as team_strength): a double inside the window adds two matches,
    a blank adds none.
    """
    return (pl.col("gw") > as_of_gw - window_gws) & (pl.col("gw") <= as_of_gw)


def positive_int(value: Any, name: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an int >= {minimum}, got {value!r}")
    return value


def blend_weights(p: Mapping[str, Any], name: str) -> tuple[float, float]:
    sw, rw = float(p["season_weight"]), float(p["recent_weight"])
    if sw < 0 or rw < 0 or not math.isclose(sw + rw, 1.0, abs_tol=_WEIGHT_TOL):
        raise ValueError(f"{name} weights must be >= 0 and sum to 1, got {sw} + {rw}")
    return sw, rw


__all__ = [
    "SilverSource",
    "blend_weights",
    "check_as_of",
    "finished_matches",
    "in_window",
    "positive_int",
    "section",
    "table",
]
