"""Per-player history rates for the "other points" components and the simulator.

docs/PLAN.md "Other points" row (bonus/90, saves/90, defensive-contribution hit rate DEF 10+,
MID/FWD 12+, added per expected minute) and "Yellow cards" row (cards per appearance); contract
`docs/contracts/gold-phase2.md` §5 (`saves_per90`, `bonus_per90`, `dc_prob`, `yellow_prob`,
`red_prob`, `yellow_cards_season`).

Matches = the player's finished silver `player_gw` rows with ``gw <= as_of_gw`` (any club).

- ``saves_per90``, ``bonus_per90``, ``dc_prob``: per 90 minutes, ``90 * sum / minutes`` over the
  season and over the last ``player_rates.recent_window_gws`` GWs, blended ``season_weight`` /
  ``recent_weight`` (the chat model's 50/50 season / last-6 blend, as for xG/xA). No minutes in
  the recent window -> the season value; no minutes at all -> 0.
  ``dc_prob`` counts matches where ``defensive_contribution >= threshold`` for the player's
  position (params `defensive_contribution`: DEF 10, MID/FWD 12; GKP score no DC points -> 0) and
  is P(threshold hit) per 90, capped at 1 (a short recent window can push the raw rate above 1).
  ``bonus_per90`` is multiplied by params ``bonus.scale``, so the simulator sees the same rate.
- ``yellow_prob``, ``red_prob``: cards per appearance (``minutes > 0``) over the season (PLAN:
  "cards per appearance"; red cards are too rare for a 6-GW window). No appearance -> 0.
- ``yellow_cards_season``: yellow cards in matches with ``gw <= as_of_gw`` (for the 5-yellow ban;
  counted from silver so a reproduction run does not see later bookings).
- ``mins_60``, ``mins_1_59``: mean minutes of the window's 60+ and 1-59 appearances (same window
  and boundary as `minutes.minutes_profile`, so ``p60 * mins_60 + p1_59 * mins_1_59 = mins_mean``).
  The saves and goals-conceded components need minutes on the pitch per appearance type. 0 when
  the player had no such appearance (then its probability is 0 as well).

Players with no match get no row; the projection fills 0.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import polars as pl

from fpl_intel.models.player_points._common import (
    blend_weights,
    finished_matches,
    in_window,
    positive_int,
    section,
)
from fpl_intel.models.player_points.minutes import long_play_minutes, window_matches
from fpl_intel.models.scoring import Scoring

RATES_COLS: dict[str, pl.DataType] = {
    "player_id": pl.Int32,
    "saves_per90": pl.Float64,
    "bonus_per90": pl.Float64,
    "dc_prob": pl.Float64,
    "yellow_prob": pl.Float64,
    "red_prob": pl.Float64,
    "yellow_cards_season": pl.Int32,
}
BUCKET_COLS: dict[str, pl.DataType] = {
    "player_id": pl.Int32,
    "mins_60": pl.Float64,
    "mins_1_59": pl.Float64,
}


def rates_params(params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    p = section(params, "player_rates")
    sw, rw = blend_weights(p, "player_rates")
    window = positive_int(p["recent_window_gws"], "player_rates.recent_window_gws")
    scale = float(section(params, "bonus")["scale"])
    if scale < 0:
        raise ValueError(f"bonus.scale must be >= 0, got {scale}")
    return {
        "season_weight": sw,
        "recent_weight": rw,
        "recent_window_gws": window,
        "bonus_scale": scale,
    }


def dc_hit(scoring: Scoring) -> pl.Expr:
    """Match-level: did the player reach his position's DC threshold? (needs `position`)."""
    threshold = pl.col("position").replace_strict(
        scoring.dc_threshold, default=None, return_dtype=pl.Int64
    )
    return (threshold.is_not_null() & (pl.col("defensive_contribution") >= threshold)).cast(
        pl.Int64
    )


def per90_blend(
    m: pl.DataFrame, value_cols: Mapping[str, pl.Expr], p: Mapping[str, Any]
) -> pl.DataFrame:
    """Per player: blended per-90 rate of each `value_cols` expression (name -> match value).

    `m` needs `player_id`, `minutes` and a boolean `_recent` column.
    """
    aggs = [
        pl.col("minutes").sum().alias("_min_s"),
        pl.col("minutes").filter(pl.col("_recent")).sum().alias("_min_r"),
    ]
    for name, expr in value_cols.items():
        aggs.append(expr.sum().alias(f"{name}_s"))
        aggs.append(expr.filter(pl.col("_recent")).sum().alias(f"{name}_r"))
    agg = m.group_by("player_id").agg(aggs)

    def per90(x: str, mins: str) -> pl.Expr:
        return pl.when(pl.col(mins) > 0).then(90.0 * pl.col(x) / pl.col(mins)).otherwise(0.0)

    outs = []
    for name in value_cols:
        season = per90(f"{name}_s", "_min_s")
        recent = pl.when(pl.col("_min_r") > 0).then(per90(f"{name}_r", "_min_r")).otherwise(season)
        outs.append((p["season_weight"] * season + p["recent_weight"] * recent).alias(name))
    return agg.select("player_id", *outs)


def player_rates(
    player_gw: pl.DataFrame,
    players: pl.DataFrame,
    as_of_gw: int,
    scoring: Scoring,
    params: Mapping[str, Any] | None = None,
) -> pl.DataFrame:
    """`RATES_COLS` per player with any finished match up to `as_of_gw`, sorted by player_id.

    `players` (silver) gives the position for the DC threshold; a player missing there raises.
    """
    p = rates_params(params)
    pos = players.select(pl.col("player_id").cast(pl.Int32), "position")
    m = (
        finished_matches(player_gw, as_of_gw)
        .with_columns(pl.col("player_id").cast(pl.Int32))
        .join(pos, on="player_id", how="left")
    )
    if m["position"].null_count():
        missing = m.filter(pl.col("position").is_null())["player_id"].unique().to_list()
        raise ValueError(f"player_gw player(s) not in silver players: {sorted(missing)[:10]}")
    m = m.with_columns(
        in_window(as_of_gw, p["recent_window_gws"]).alias("_recent"),
        dc_hit(scoring).alias("_dc_hit"),
    )
    per90 = per90_blend(
        m,
        {
            "saves_per90": pl.col("saves"),
            "bonus_per90": pl.col("bonus"),
            "dc_prob": pl.col("_dc_hit"),
        },
        p,
    ).with_columns(
        pl.col("bonus_per90") * p["bonus_scale"],
        pl.col("dc_prob").clip(upper_bound=1.0),
    )
    played = pl.col("minutes") > 0
    apps = played.sum()
    cards = m.group_by("player_id").agg(
        pl.when(apps > 0)
        .then(pl.col("yellow_cards").filter(played).sum() / apps)
        .otherwise(0.0)
        .alias("yellow_prob"),
        pl.when(apps > 0)
        .then(pl.col("red_cards").filter(played).sum() / apps)
        .otherwise(0.0)
        .alias("red_prob"),
        pl.col("yellow_cards").sum().alias("yellow_cards_season"),
    )
    out = per90.join(cards, on="player_id", how="full", coalesce=True)
    return out.select([pl.col(c).cast(t) for c, t in RATES_COLS.items()]).sort("player_id")


def minutes_buckets(
    player_gw: pl.DataFrame,
    as_of_gw: int,
    params: Mapping[str, Any] | None = None,
    rules: Mapping[str, Any] | None = None,
) -> pl.DataFrame:
    """`BUCKET_COLS`: mean minutes of the window's 60+ and 1-59 appearances, per player."""
    m = window_matches(player_gw, as_of_gw, params)
    long_play = long_play_minutes(rules)
    mins = pl.col("minutes").cast(pl.Float64)
    full = pl.col("minutes") >= long_play
    part = (pl.col("minutes") >= 1) & (pl.col("minutes") < long_play)
    out = m.group_by("player_id").agg(
        mins.filter(full).mean().fill_null(0.0).alias("mins_60"),
        mins.filter(part).mean().fill_null(0.0).alias("mins_1_59"),
    )
    return out.select([pl.col(c).cast(t) for c, t in BUCKET_COLS.items()]).sort("player_id")
