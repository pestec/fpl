"""Silver table schemas (pandera, polars backend) and table-level checks.

`TABLE_COLS` is the single source of truth for column names, order, dtypes and nullability
(docs/contracts/silver.md section 2). Builders extract data with it; `validate` checks the result.
T4/T5 add their tables to `TABLE_COLS` / `TABLE_CHECKS` without restructuring anything here.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pandera.errors
import pandera.polars as pa
import polars as pl

log = logging.getLogger("fpl_intel.silver")

I32 = pl.Int32
F64 = pl.Float64
UTF8 = pl.Utf8
BOOL = pl.Boolean
TS = pl.Datetime("us", "UTC")
DATE = pl.Date

POSITIONS = ("GKP", "DEF", "MID", "FWD")


class SilverValidationError(Exception):
    """A silver table failed validation, or the API response drifted from the expected shape."""

    def __init__(self, table: str, check: str, detail: str = "") -> None:
        self.table = table
        self.check = check
        self.detail = detail
        super().__init__(f"silver.{table}: {check}" + (f" - {detail}" if detail else ""))


@dataclass(frozen=True)
class Col:
    """One silver column. `src` is the API key (default: `name`); None = computed by the builder."""

    name: str
    dtype: Any
    nullable: bool = False
    src: str | None = "__same__"
    checks: tuple = field(default=())

    @property
    def source_key(self) -> str | None:
        return self.name if self.src == "__same__" else self.src


def _c(name, dtype, nullable=False, src="__same__", checks=()) -> Col:
    return Col(name, dtype, nullable, src, tuple(checks))


_STRENGTH = [
    "strength_attack_home",
    "strength_attack_away",
    "strength_defence_home",
    "strength_defence_away",
    "strength_overall_home",
    "strength_overall_away",
]

TABLE_COLS: dict[str, list[Col]] = {
    "teams": [
        _c("team_id", I32, src="id"),
        _c("code", I32),
        _c("name", UTF8),
        _c("short_name", UTF8),
        # The recorded API returns strength=null (the field is deprecated), so it is nullable.
        _c("strength", I32, nullable=True),
        *[_c(n, I32) for n in _STRENGTH],
        _c("bronze_run_ts", UTF8, src=None),
    ],
    "gameweeks": [
        _c("gw", I32, src="id"),
        _c("name", UTF8),
        _c("deadline_time", TS),
        _c("finished", BOOL),
        _c("data_checked", BOOL),
        _c("is_previous", BOOL),
        _c("is_current", BOOL),
        _c("is_next", BOOL),
        _c("n_fixtures", I32, src=None),
        _c("bronze_run_ts", UTF8, src=None),
    ],
    "players": [
        _c("player_id", I32, src="id"),
        _c("code", I32),
        _c("web_name", UTF8),
        _c("first_name", UTF8),
        _c("second_name", UTF8),
        _c("team_id", I32, src="team"),
        _c("position", UTF8, src=None, checks=[pa.Check.isin(POSITIONS)]),
        _c("now_cost", I32, checks=[pa.Check.gt(0)]),
        _c("cost_change_start", I32),
        _c("cost_change_event", I32),
        _c("status", UTF8),
        _c("chance_of_playing_this_round", I32, nullable=True),
        _c("chance_of_playing_next_round", I32, nullable=True),
        _c("news", UTF8),
        _c("news_added", TS, nullable=True),
        _c("selected_by_percent", F64),
        _c("form", F64),
        _c("points_per_game", F64),
        _c("ep_this", F64, nullable=True),
        _c("ep_next", F64, nullable=True),
        *[
            _c(n, I32)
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
        ],
        *[
            _c(n, F64)
            for n in [
                "expected_goals",
                "expected_assists",
                "expected_goal_involvements",
                "expected_goals_conceded",
            ]
        ],
        *[
            _c(n, I32)
            for n in [
                "defensive_contribution",
                "clearances_blocks_interceptions",
                "recoveries",
                "tackles",
            ]
        ],
        *[_c(n, F64) for n in ["influence", "creativity", "threat", "ict_index"]],
        *[
            _c(n, I32, nullable=True)
            for n in [
                "penalties_order",
                "corners_and_indirect_freekicks_order",
                "direct_freekicks_order",
            ]
        ],
        _c("transfers_in_event", I32),
        _c("transfers_out_event", I32),
        _c("bronze_run_ts", UTF8, src=None),
    ],
    "fixtures": [
        _c("fixture_id", I32, src="id"),
        _c("code", I32),
        _c("gw", I32, nullable=True, src="event"),
        _c("kickoff_time", TS, nullable=True),
        _c("team_h", I32),
        _c("team_a", I32),
        _c("team_h_score", I32, nullable=True),
        _c("team_a_score", I32, nullable=True),
        _c("team_h_difficulty", I32),
        _c("team_a_difficulty", I32),
        _c("started", BOOL),
        _c("finished", BOOL),
        _c("finished_provisional", BOOL),
        _c("bronze_run_ts", UTF8, src=None),
    ],
    "prices_daily": [
        _c("snapshot_date", DATE, src=None),
        _c("snapshot_ts", TS, src=None),
        _c("player_id", I32, src="id"),
        _c("team_id", I32, src="team"),
        _c("now_cost", I32),
        _c("cost_change_event", I32),
        _c("cost_change_start", I32),
        _c("selected_by_percent", F64),
        _c("transfers_in_event", I32),
        _c("transfers_out_event", I32),
        _c("status", UTF8),
        _c("chance_of_playing_next_round", I32, nullable=True),
        _c("bronze_run_ts", UTF8, src=None),
    ],
}

PRIMARY_KEYS: dict[str, list[str]] = {
    "teams": ["team_id"],
    "gameweeks": ["gw"],
    "players": ["player_id"],
    "fixtures": ["fixture_id"],
    "prices_daily": ["snapshot_date", "player_id"],
}


def pandera_schema(table: str) -> pa.DataFrameSchema:
    cols = TABLE_COLS[table]
    return pa.DataFrameSchema(
        {
            c.name: pa.Column(c.dtype, checks=list(c.checks) or None, nullable=c.nullable)
            for c in cols
        },
        strict=True,
        ordered=True,
        name=f"silver.{table}",
    )


# --- table-level checks -----------------------------------------------------
def _fail(table: str, check: str, detail: str = "") -> None:
    raise SilverValidationError(table, check, detail)


def check_unique(table: str, df: pl.DataFrame, cols: list[str]) -> None:
    dups = df.filter(df.select(cols).is_duplicated())
    if dups.height:
        _fail(table, f"primary key {cols} is not unique", f"{dups.select(cols).head(5).rows()}")


def _check_teams(df: pl.DataFrame, tables: dict) -> None:
    if df.height != 20:
        _fail("teams", "exactly 20 teams", f"got {df.height}")
    check_unique("teams", df, ["team_id"])
    check_unique("teams", df, ["short_name"])


def _check_gameweeks(df: pl.DataFrame, tables: dict) -> None:
    if df.height != 38:
        _fail("gameweeks", "exactly 38 gameweeks", f"got {df.height}")
    check_unique("gameweeks", df, ["gw"])
    for flag in ("is_current", "is_next"):
        if int(df[flag].sum()) > 1:
            _fail("gameweeks", f"at most one {flag}", f"got {int(df[flag].sum())}")


def _check_players(df: pl.DataFrame, tables: dict) -> None:
    check_unique("players", df, ["player_id"])
    unknown = set(df["team_id"].to_list()) - set(tables["teams"]["team_id"].to_list())
    if unknown:
        _fail("players", "team_id must be in teams", f"unknown team ids {sorted(unknown)}")


def _check_fixtures(df: pl.DataFrame, tables: dict) -> None:
    team_ids = set(tables["teams"]["team_id"].to_list())
    n = len(team_ids)
    check_unique("fixtures", df, ["fixture_id"])
    if df.height != n * (n - 1):
        _fail("fixtures", f"exactly {n * (n - 1)} fixtures", f"got {df.height}")
    if (df["team_h"] == df["team_a"]).any():
        _fail("fixtures", "team_h must differ from team_a")
    bad = (set(df["team_h"].to_list()) | set(df["team_a"].to_list())) - team_ids
    if bad:
        _fail("fixtures", "teams must be in teams", f"unknown team ids {sorted(bad)}")
    check_unique("fixtures", df, ["team_h", "team_a"])
    if df.filter(
        pl.col("finished") & (pl.col("team_h_score").is_null() | pl.col("team_a_score").is_null())
    ).height:
        _fail("fixtures", "finished fixtures must have both scores")
    scheduled = df.filter(pl.col("gw").is_not_null())
    for gw in sorted(scheduled["gw"].unique().to_list()):
        rows = scheduled.filter(pl.col("gw") == gw)
        appearances = Counter(rows["team_h"].to_list() + rows["team_a"].to_list())
        most = max(appearances.values())
        if most > 2:
            _fail(
                "fixtures",
                "no team may play more than twice in a gameweek",
                f"GW{gw}: {rows.height} fixtures, a team plays {most} times",
            )
        if rows.height != 10:
            doubles = sorted(t for t, c in appearances.items() if c == 2)
            blanks = sorted(team_ids - set(appearances))
            log.warning(
                "fixtures: GW%d has %d fixtures - BLANK/DOUBLE (double teams %s, blank teams %s)",
                gw,
                rows.height,
                doubles,
                blanks,
            )


def _check_prices_daily(df: pl.DataFrame, tables: dict) -> None:
    check_unique("prices_daily", df, PRIMARY_KEYS["prices_daily"])


TABLE_CHECKS: dict[str, Callable[[pl.DataFrame, dict], None]] = {
    "teams": _check_teams,
    "gameweeks": _check_gameweeks,
    "players": _check_players,
    "fixtures": _check_fixtures,
    "prices_daily": _check_prices_daily,
}


def validate(table: str, df: pl.DataFrame, tables: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """Schema + table checks. Raises SilverValidationError; returns the frame unchanged."""
    try:
        pandera_schema(table).validate(df, lazy=True)
    except pandera.errors.SchemaErrors as exc:
        raise SilverValidationError(table, "schema", str(exc.failure_cases)[:800]) from exc
    except pandera.errors.SchemaError as exc:
        raise SilverValidationError(table, "schema", str(exc)[:800]) from exc
    table_check = TABLE_CHECKS.get(table)
    if table_check is not None:
        table_check(df, tables)
    return df
