"""Per-player-per-fixture frame for the horizon: the T2a subset of `gold.projections` (§5).

One row per player (in the as-of availability snapshot) per fixture of his as-of club with
`gw_from <= gw <= gw_to`: a double GW gives two rows, a blank GW none. The club is the one in the
`prices_daily` snapshot (= silver `players.team_id` for a live run; for a reproduction run it is
the club at the snapshot, so a later transfer does not leak in). History uses the club at each
match (silver `player_gw` / `team_gw`). Players added to FPL after the snapshot are not projected.
T2b adds the defensive, saves, DC, bonus, cards and points columns.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import polars as pl

from fpl_intel.models import team_strength as ts
from fpl_intel.models.player_points import MODEL_VERSION
from fpl_intel.models.player_points._common import SilverSource, check_as_of, table
from fpl_intel.models.player_points.attack import (
    assist_rate,
    club_attack_rates,
    expected_assists,
    expected_goals,
    player_attack_rates,
    share,
)
from fpl_intel.models.player_points.availability import (
    AvailabilitySnapshot,
    availability_snapshot,
    p_available,
)
from fpl_intel.models.player_points.minutes import expected_minutes, minutes_profile

FRAME_COLS: dict[str, pl.DataType] = {
    "player_id": pl.Int32,
    "fixture_id": pl.Int32,
    "gw": pl.Int32,
    "club_id": pl.Int32,
    "opponent_id": pl.Int32,
    "position": pl.Utf8,
    "is_home": pl.Boolean,
    "p_available": pl.Float64,
    "p60": pl.Float64,
    "p1_59": pl.Float64,
    "xmins": pl.Float64,
    "xg_per90": pl.Float64,
    "xa_per90": pl.Float64,
    "xg_share": pl.Float64,
    "xa_share": pl.Float64,
    "exp_goals": pl.Float64,
    "exp_assists": pl.Float64,
    "set_piece_mult": pl.Float64,
    "model_version": pl.Utf8,
}
FRAME_PK = ["player_id", "fixture_id"]


@dataclass(frozen=True)
class PlayerFixtureFrame:
    """The frame plus the inputs T2b and the run record need."""

    frame: pl.DataFrame  # FRAME_COLS, sorted by FRAME_PK
    availability: AvailabilitySnapshot
    assist_rate: float
    strength: pl.DataFrame  # gold.team_strength columns
    rates: pl.DataFrame  # gold.fixture_rates columns for gw_from..gw_to


def player_fixture_frame(
    silver: SilverSource,
    as_of_gw: int,
    gw_from: int,
    gw_to: int,
    params: Mapping[str, Any] | None = None,
    rules: Mapping[str, Any] | None = None,
) -> PlayerFixtureFrame:
    """Assemble availability, minutes and attack per player per fixture in `gw_from..gw_to`.

    `silver` needs `teams`, `team_gw`, `fixtures`, `players`, `player_gw`, `prices_daily`,
    `gameweeks`. `gw_from` is the target (next) GW and must be after `as_of_gw`. `rules` (the
    60-minute boundary) loads `config/rules.yaml` when None.
    """
    check_as_of(as_of_gw)
    if not as_of_gw < gw_from <= gw_to:
        raise ValueError(f"need as_of_gw < gw_from <= gw_to, got {as_of_gw}, {gw_from}, {gw_to}")

    strength = ts.team_strength(silver, as_of_gw, params)
    rates = ts.fixture_rates(strength, table(silver, "fixtures"), gw_from, gw_to, params)
    snap = availability_snapshot(table(silver, "prices_daily"), table(silver, "gameweeks"), gw_from)
    player_gw = table(silver, "player_gw")
    team_gw = table(silver, "team_gw")

    positions = table(silver, "players").select(pl.col("player_id").cast(pl.Int32), "position")
    roster = snap.players.select("player_id", pl.col("team_id").alias("club_id")).join(
        positions, on="player_id", how="left"
    )
    missing = roster.filter(pl.col("position").is_null())["player_id"].to_list()
    if missing:
        raise ValueError(f"snapshot player(s) not in silver players: {missing[:10]}")

    avail = pl.concat(
        [p_available(snap.players, gw, gw_from, params) for gw in range(gw_from, gw_to + 1)]
    )
    minutes = minutes_profile(player_gw, as_of_gw, params, rules).drop("matches_window")
    attack = player_attack_rates(player_gw, as_of_gw, params).drop(
        "minutes_season", "minutes_recent"
    )
    club = club_attack_rates(team_gw, as_of_gw, params)
    a_rate = assist_rate(player_gw, team_gw, as_of_gw)

    fx = rates.select("fixture_id", "gw", "club_id", "opponent_id", "is_home", "goals_for_rate")
    j = (
        roster.join(fx, on="club_id", how="inner")
        .join(avail, on=["player_id", "gw"], how="left")
        .join(minutes, on="player_id", how="left")
        .join(attack, on="player_id", how="left")
        .join(club, on="club_id", how="left")
        .with_columns(
            pl.col(c).fill_null(0.0) for c in ("p60", "p1_59", "mins_mean", "xg_per90", "xa_per90")
        )
    )
    no_club = j.filter(pl.col("club_xg_per_match").is_null())["club_id"].unique().to_list()
    if no_club:
        raise ValueError(f"no team_gw history for club(s) {sorted(no_club)}")

    j = j.with_columns(
        expected_minutes(pl.col("p_available"), pl.col("mins_mean")).alias("xmins")
    ).with_columns(
        share(pl.col("xg_per90"), pl.col("xmins"), pl.col("club_xg_per_match")).alias("xg_share"),
        share(pl.col("xa_per90"), pl.col("xmins"), pl.col("club_xa_per_match")).alias("xa_share"),
    )
    undefined = j.filter(pl.col("xg_share").is_null() | pl.col("xa_share").is_null())
    if undefined.height:
        raise ValueError(
            "player xG/xA > 0 at a club with 0 per match: "
            f"{undefined.select('player_id', 'club_id').unique().rows()[:10]}"
        )
    j = j.with_columns(
        expected_goals(pl.col("xg_share"), pl.col("goals_for_rate")).alias("exp_goals"),
        expected_assists(pl.col("xa_share"), pl.col("goals_for_rate"), a_rate).alias("exp_assists"),
        pl.lit(1.0).alias("set_piece_mult"),
        pl.lit(MODEL_VERSION, dtype=pl.Utf8).alias("model_version"),
    )
    frame = j.select([pl.col(c).cast(t) for c, t in FRAME_COLS.items()]).sort(FRAME_PK)
    return PlayerFixtureFrame(
        frame=frame, availability=snap, assist_rate=a_rate, strength=strength, rates=rates
    )
