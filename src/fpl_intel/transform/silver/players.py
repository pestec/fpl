"""silver.players from the latest bootstrap-static `elements`."""

from __future__ import annotations

import pandera.polars as pa
import polars as pl

from fpl_intel.transform.context import BuildContext, extract
from fpl_intel.transform.schemas import (
    F64,
    I32,
    POSITIONS,
    TS,
    UTF8,
    SilverValidationError,
    col,
    fail,
)

COLS = {
    "player_id": col(I32, src="id"),
    "code": col(I32),
    "web_name": col(UTF8),
    "first_name": col(UTF8),
    "second_name": col(UTF8),
    "team_id": col(I32, src="team"),
    "position": col(UTF8, src=None, checks=[pa.Check.isin(POSITIONS)]),
    "now_cost": col(I32, checks=[pa.Check.gt(0)]),
    "cost_change_start": col(I32),
    "cost_change_event": col(I32),
    "status": col(UTF8),
    "chance_of_playing_this_round": col(I32, nullable=True),
    "chance_of_playing_next_round": col(I32, nullable=True),
    "news": col(UTF8),
    "news_added": col(TS, nullable=True),
    "selected_by_percent": col(F64),
    "form": col(F64),
    "points_per_game": col(F64),
    "ep_this": col(F64, nullable=True),
    "ep_next": col(F64, nullable=True),
    **{
        n: col(I32)
        for n in [
            "total_points",
            "minutes",
            "starts",
            "goals_scored",
            "assists",
            "clean_sheets",
            "goals_conceded",
            "own_goals",
            "penalties_saved",
            "penalties_missed",
            "yellow_cards",
            "red_cards",
            "saves",
            "bonus",
            "bps",
        ]
    },
    **{
        n: col(F64)
        for n in [
            "expected_goals",
            "expected_assists",
            "expected_goal_involvements",
            "expected_goals_conceded",
        ]
    },
    **{
        n: col(I32)
        for n in [
            "defensive_contribution",
            "clearances_blocks_interceptions",
            "recoveries",
            "tackles",
        ]
    },
    **{n: col(F64) for n in ["influence", "creativity", "threat", "ict_index"]},
    **{
        n: col(I32, nullable=True)
        for n in [
            "penalties_order",
            "corners_and_indirect_freekicks_order",
            "direct_freekicks_order",
        ]
    },
    "transfers_in_event": col(I32),
    "transfers_out_event": col(I32),
    "bronze_run_ts": col(UTF8, src=None),
}
PK = ["player_id"]


def _check_players(df: pl.DataFrame, tables: dict) -> None:
    unknown = set(df["team_id"].to_list()) - set(tables["teams"]["team_id"].to_list())
    if unknown:
        fail("players", "team_id must be in teams", f"unknown team ids {sorted(unknown)}")


CHECKS = [_check_players]


def build(ctx: BuildContext) -> pl.DataFrame:
    run, boot = ctx.latest_json("players", "bootstrap-static.json")
    for key in ("elements", "element_types"):
        if key not in boot:
            raise SilverValidationError("players", "missing required API field", repr(key))
    try:
        positions = {t["id"]: t["singular_name_short"] for t in boot["element_types"]}
    except KeyError as exc:
        raise SilverValidationError("players", "missing required API field", str(exc)) from exc
    return extract(
        "players",
        COLS,
        boot["elements"],
        {
            "position": lambda rec: positions.get(rec["element_type"]),
            "bronze_run_ts": lambda _: run.run_ts,
        },
    )
