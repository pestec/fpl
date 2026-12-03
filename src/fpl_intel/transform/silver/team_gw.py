"""silver.team_gw: per team per finished fixture, from silver fixtures + player_gw.

Rows are driven by the fixtures (both sides of every finished fixture) and the player sums are
left-joined, so a team with no player rows still gets its two rows (xg/xa 0.0, n_players 0).
"""

from __future__ import annotations

import logging

import polars as pl

from fpl_intel.transform.context import BuildContext
from fpl_intel.transform.schemas import BOOL, F64, I32, TS, check_unique, col, fail

log = logging.getLogger("fpl_intel.silver")

MIN_PLAYERS = 11  # a full side: fewer players with minutes means the xG sums are understated
MAX_LISTED = 10

COLS = {
    "team_id": col(I32),
    "fixture_id": col(I32),
    "gw": col(I32, nullable=True),  # fixtures.gw is nullable (unscheduled)
    "kickoff_time": col(TS, nullable=True),
    "opponent_team_id": col(I32),
    "was_home": col(BOOL),
    "goals_for": col(I32),
    "goals_against": col(I32),
    "xg": col(F64),
    "xgc": col(F64),
    "xa": col(F64),
    "n_players": col(I32),
}
PK = ["team_id", "fixture_id"]


def _check_team_gw(df: pl.DataFrame, tables: dict) -> None:
    fx = tables["fixtures"].filter(pl.col("finished"))
    check_unique("team_gw", df, PK)
    counts = df.group_by("fixture_id").len()
    if counts.filter(pl.col("len") != 2).height or counts.height != fx.height:
        fail("team_gw", "exactly 2 rows per finished fixture", f"{counts.height} vs {fx.height}")
    opp = df.select(
        "fixture_id", pl.col("team_id").alias("opponent_team_id"), pl.col("xg").alias("_opp_xg")
    )
    j = df.join(opp, on=["fixture_id", "opponent_team_id"], how="left")
    if j.filter(pl.col("_opp_xg").is_null() | (pl.col("xgc") != pl.col("_opp_xg"))).height:
        fail("team_gw", "xgc must equal the opponent's xg in the same fixture")
    h = df.filter(pl.col("was_home")).join(
        fx.select("fixture_id", "team_h", "team_h_score", "team_a_score"), on="fixture_id"
    )
    a = df.filter(~pl.col("was_home")).join(
        fx.select("fixture_id", "team_a", "team_a_score", "team_h_score"), on="fixture_id"
    )
    bad_h = h.filter(
        (pl.col("team_id") != pl.col("team_h"))
        | (pl.col("goals_for") != pl.col("team_h_score"))
        | (pl.col("goals_against") != pl.col("team_a_score"))
    )
    bad_a = a.filter(
        (pl.col("team_id") != pl.col("team_a"))
        | (pl.col("goals_for") != pl.col("team_a_score"))
        | (pl.col("goals_against") != pl.col("team_h_score"))
    )
    if bad_h.height or bad_a.height or h.height != a.height:
        fail("team_gw", "goals and sides must match fixtures")


CHECKS = [_check_team_gw]


def warn_incomplete(df: pl.DataFrame) -> int:
    """Warn (not fail) about team-matches built from fewer than 11 players with minutes > 0.

    Returns how many there are. Partial player data (e.g. the 50-player recorded fixtures)
    deflates `xg`/`xa`, so downstream team strength would be biased low.
    """
    short = df.filter(pl.col("n_players") < MIN_PLAYERS).sort("gw", "fixture_id", "team_id")
    if short.height:
        listed = "; ".join(
            f"team {r['team_id']} fixture {r['fixture_id']} (GW{r['gw']}, {r['n_players']} players)"
            for r in short.head(MAX_LISTED).iter_rows(named=True)
        )
        more = f"; ... {short.height - MAX_LISTED} more" if short.height > MAX_LISTED else ""
        log.warning(
            "silver.team_gw: %d of %d team-matches built from fewer than %d players with "
            "minutes > 0, xg/xa understated: %s%s",
            short.height,
            df.height,
            MIN_PLAYERS,
            listed,
            more,
        )
    return short.height


def build(ctx: BuildContext) -> pl.DataFrame:
    if "player_gw" not in ctx.tables:
        raise NotImplementedError("silver.team_gw needs player_gw")
    if "fixtures" not in ctx.tables:
        raise NotImplementedError("silver.team_gw needs fixtures")
    fx = ctx.tables["fixtures"].filter(pl.col("finished"))
    common = ["fixture_id", "gw", "kickoff_time"]
    home = fx.select(
        pl.col("team_h").alias("team_id"),
        *common,
        pl.col("team_a").alias("opponent_team_id"),
        pl.lit(True).alias("was_home"),
        pl.col("team_h_score").alias("goals_for"),
        pl.col("team_a_score").alias("goals_against"),
    )
    away = fx.select(
        pl.col("team_a").alias("team_id"),
        *common,
        pl.col("team_h").alias("opponent_team_id"),
        pl.lit(False).alias("was_home"),
        pl.col("team_a_score").alias("goals_for"),
        pl.col("team_h_score").alias("goals_against"),
    )
    rows = pl.concat([home, away])
    sums = (
        ctx.tables["player_gw"]
        .group_by("team_id", "fixture_id")
        .agg(
            pl.col("expected_goals").sum().alias("xg"),
            pl.col("expected_assists").sum().alias("xa"),
            (pl.col("minutes") > 0).sum().cast(pl.Int32).alias("n_players"),
        )
    )
    out = rows.join(sums, on=["team_id", "fixture_id"], how="left").with_columns(
        pl.col("xg").fill_null(0.0),
        pl.col("xa").fill_null(0.0),
        pl.col("n_players").fill_null(0).cast(pl.Int32),
    )
    xgc = out.select(
        "fixture_id", pl.col("team_id").alias("opponent_team_id"), pl.col("xg").alias("xgc")
    )
    out = out.join(xgc, on=["fixture_id", "opponent_team_id"], how="left")
    out = out.select(list(COLS)).sort(PK)
    warn_incomplete(out)
    return out
