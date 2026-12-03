"""Measured simulator constants (contract `docs/contracts/gold-phase2.md` §9-§10).

`sim.assist_rate` in `config/params.yaml` is the value this helper returned on the live silver
when it was added; re-measuring is a challenger (backtest before changing the param).
"""

from __future__ import annotations

import polars as pl


def measure_assist_rate(player_gw: pl.DataFrame, as_of_gw: int | None = None) -> float:
    """League assists / goals from silver `player_gw` rows (finished fixtures, `gw <= as_of_gw`).

    Goals are `goals_scored` (own goals excluded: the simulator's team goals come from xG, which
    has no own goals). Raises `ValueError` when no goal has been scored in the selection.
    """
    rows = player_gw.filter(pl.col("gw").is_not_null())
    if "fixture_finished" in rows.columns:
        rows = rows.filter(pl.col("fixture_finished"))
    if as_of_gw is not None:
        rows = rows.filter(pl.col("gw") <= as_of_gw)
    goals = int(rows["goals_scored"].sum())
    assists = int(rows["assists"].sum())
    if goals <= 0:
        raise ValueError("no goals in player_gw for the selection; cannot measure assist rate")
    return assists / goals
