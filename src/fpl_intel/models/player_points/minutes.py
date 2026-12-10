"""Minutes: P(60+), P(1-59) and expected minutes from the last `minutes.window_gws` GWs.

docs/PLAN.md "Minutes" row (last 6 GWs: P(60+ mins), P(1-59 mins), expected minutes); contract
`docs/contracts/gold-phase2.md` §5 (`p60`, `p1_59` conditional on being available;
`xmins = p_available * E[minutes | available]`).

Definitions
-----------
Matches = the player's silver `player_gw` rows of **finished** fixtures with
``as_of_gw - window_gws < gw <= as_of_gw`` (a window of GWs, so a double adds two matches and a
blank none; the player's club at the match does not matter)::

    p60       = #(minutes >= 60) / #matches
    p1_59     = #(1 <= minutes <= 59) / #matches
    mins_mean = mean(minutes)                 # E[minutes | available]
    xmins     = p_available * mins_mean       # per fixture

FPL has no historical availability flags in silver, so a match the player missed injured counts
as 0 minutes: p60/p1_59 are "conditional on being available" only to the extent the window is
clean. A player back from a long injury is understated until he plays again (the chat model had
the same data and the same limitation). A player with no match in the window gets 0 for all three.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import polars as pl

from fpl_intel.models.config import load_rules
from fpl_intel.models.player_points._common import (
    finished_matches,
    in_window,
    positive_int,
    section,
)

MINUTES_COLS: dict[str, pl.DataType] = {
    "player_id": pl.Int32,
    "matches_window": pl.Int32,
    "p60": pl.Float64,
    "p1_59": pl.Float64,
    "mins_mean": pl.Float64,
}


def minutes_params(params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    p = section(params, "minutes")
    return {"window_gws": positive_int(p["window_gws"], "minutes.window_gws")}


def long_play_minutes(rules: Mapping[str, Any] | None = None) -> int:
    """The 60-minute boundary: `rules.yaml scoring_thresholds.long_play_minutes`."""
    r = load_rules() if rules is None else rules
    return positive_int(
        r["scoring_thresholds"]["long_play_minutes"], "scoring_thresholds.long_play_minutes"
    )


def window_matches(
    player_gw: pl.DataFrame, as_of_gw: int, params: Mapping[str, Any] | None = None
) -> pl.DataFrame:
    """The player's finished matches in the minutes window (as-of cutoff applied)."""
    p = minutes_params(params)
    return finished_matches(player_gw, as_of_gw).filter(in_window(as_of_gw, p["window_gws"]))


def minutes_profile(
    player_gw: pl.DataFrame,
    as_of_gw: int,
    params: Mapping[str, Any] | None = None,
    rules: Mapping[str, Any] | None = None,
) -> pl.DataFrame:
    """Per player with at least one match in the window: `MINUTES_COLS`, sorted by player_id.

    The 60 / 1-59 boundary is `long_play_minutes` from `rules` (loads `config/rules.yaml` when
    None).
    """
    m = window_matches(player_gw, as_of_gw, params)
    long_play = long_play_minutes(rules)
    mins = pl.col("minutes")
    out = m.group_by("player_id").agg(
        pl.len().alias("matches_window"),
        (mins >= long_play).mean().alias("p60"),
        ((mins >= 1) & (mins < long_play)).mean().alias("p1_59"),
        mins.cast(pl.Float64).mean().alias("mins_mean"),
    )
    return out.select([pl.col(c).cast(t) for c, t in MINUTES_COLS.items()]).sort("player_id")


def expected_minutes(p_available: pl.Expr, mins_mean: pl.Expr) -> pl.Expr:
    """`xmins = p_available * E[minutes | available]`."""
    return p_available * mins_mean
