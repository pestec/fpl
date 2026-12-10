"""The full `gold.projections` frame (contract `docs/contracts/gold-phase2.md` §5).

`projections` joins the T2a per-player-per-fixture frame (availability, minutes, attack) with the
per-player history rates (`rates.player_rates`, `rates.minutes_buckets`) and the fixture's
`goals_against_rate` / `cs_prob` (`gold.fixture_rates`), then adds the nine expected-points
components (`points`) and ``xpts`` = their sum. One row per player per fixture in the horizon:
a double GW gives two rows, a blank GW none.

The frame has every §5 column except ``run_id`` and ``inputs_hash``, which the run context adds
when it writes the table. The rule checks (`scoring.check_game_config` against the bootstrap the
run was built from, `scoring.check_history` against silver `player_gw`) are run by the pipeline,
which knows the bootstrap path; this function only reads `rules` to score.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

import polars as pl

from fpl_intel.models.config import load_rules
from fpl_intel.models.player_points import points as pts
from fpl_intel.models.player_points._common import SilverSource, table
from fpl_intel.models.player_points.availability import AvailabilitySnapshot
from fpl_intel.models.player_points.frame import FRAME_PK, player_fixture_frame
from fpl_intel.models.player_points.rates import (
    BUCKET_COLS,
    RATES_COLS,
    minutes_buckets,
    player_rates,
)
from fpl_intel.models.scoring import load_scoring
from fpl_intel.transform.gold.schemas import PROJECTIONS

# §5 columns this module produces, in spec order (run_id / inputs_hash come from the run).
PROJECTION_COLS: dict[str, pl.DataType] = {
    c.name: c.dtype for c in PROJECTIONS.cols if c.name not in ("run_id", "inputs_hash")
}


class Projections(NamedTuple):
    """`projections` output; unpacks as ``frame, availability, *_``."""

    frame: pl.DataFrame  # PROJECTION_COLS, sorted by (player_id, fixture_id)
    availability: AvailabilitySnapshot  # as-of snapshot (gold.runs availability note)
    strength: pl.DataFrame  # gold.team_strength columns (no run_id / inputs_hash)
    fixture_rates: pl.DataFrame  # gold.fixture_rates columns for gw_from..gw_to
    assist_rate: float  # league assists per goal used for exp_assists


def projections(
    silver: SilverSource,
    as_of_gw: int,
    gw_from: int,
    gw_to: int,
    params: Mapping[str, Any] | None = None,
    rules: Mapping[str, Any] | None = None,
) -> Projections:
    """Expected points per player per fixture in `gw_from..gw_to`, from silver up to `as_of_gw`.

    `silver` needs `teams`, `team_gw`, `fixtures`, `players`, `player_gw`, `prices_daily`,
    `gameweeks`. `params` / `rules` load `config/params.yaml` / `config/rules.yaml` when None.
    """
    rules = load_rules() if rules is None else rules
    scoring = load_scoring(rules, params)
    base = player_fixture_frame(silver, as_of_gw, gw_from, gw_to, params, rules)
    player_gw = table(silver, "player_gw")
    rates = player_rates(player_gw, table(silver, "players"), as_of_gw, scoring, params)
    buckets = minutes_buckets(player_gw, as_of_gw, params, rules)
    fixture = base.rates.select("fixture_id", "club_id", "goals_against_rate", "cs_prob")

    rate_cols = [c for c in RATES_COLS if c != "player_id"]
    bucket_cols = [c for c in BUCKET_COLS if c != "player_id"]
    j = (
        base.frame.join(rates, on="player_id", how="left")
        .join(buckets, on="player_id", how="left")
        .join(fixture, on=["fixture_id", "club_id"], how="left")
        .with_columns(pl.col(c).fill_null(0) for c in (*rate_cols, *bucket_cols))
    )
    if j["goals_against_rate"].null_count():
        raise ValueError("projection rows without a fixture_rates row")

    pa, p60, p1_59 = pl.col("p_available"), pl.col("p60"), pl.col("p1_59")
    m60, m1_59, pos = pl.col("mins_60"), pl.col("mins_1_59"), pl.col("position")
    xmins = pl.col("xmins")
    j = j.with_columns(
        pts.pts_appearance(pa, p60, p1_59, scoring).alias("pts_appearance"),
        pts.pts_goals(pl.col("exp_goals"), pos, scoring).alias("pts_goals"),
        pts.pts_assists(pl.col("exp_assists"), scoring).alias("pts_assists"),
        pts.pts_clean_sheet(pa, p60, pl.col("cs_prob"), pos, scoring).alias("pts_clean_sheet"),
        pts.pts_goals_conceded(
            pa, p60, p1_59, m60, m1_59, pl.col("goals_against_rate"), pos, scoring
        ).alias("pts_goals_conceded"),
        pts.pts_saves(pa, p60, p1_59, m60, m1_59, pl.col("saves_per90"), scoring).alias(
            "pts_saves"
        ),
        pts.pts_dc(xmins, pl.col("dc_prob"), pos, scoring).alias("pts_dc"),
        pts.pts_bonus(xmins, pl.col("bonus_per90"), scoring).alias("pts_bonus"),
        pts.pts_cards(pa, p60, p1_59, pl.col("yellow_prob"), pl.col("red_prob"), scoring).alias(
            "pts_cards"
        ),
    ).with_columns(pts.xpts().alias("xpts"))
    frame = j.select([pl.col(c).cast(t) for c, t in PROJECTION_COLS.items()]).sort(FRAME_PK)
    return Projections(
        frame=frame,
        availability=base.availability,
        strength=base.strength,
        fixture_rates=base.rates,
        assist_rate=base.assist_rate,
    )
