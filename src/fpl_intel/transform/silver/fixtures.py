"""silver.fixtures from the latest fixtures.json (the per-fixture `stats` array is dropped)."""

from __future__ import annotations

import logging
from collections import Counter

import polars as pl

from fpl_intel.transform.context import BuildContext, extract
from fpl_intel.transform.schemas import BOOL, I32, TS, UTF8, check_unique, col, fail

log = logging.getLogger("fpl_intel.silver")

COLS = {
    "fixture_id": col(I32, src="id"),
    "code": col(I32),
    "gw": col(I32, nullable=True, src="event"),
    "kickoff_time": col(TS, nullable=True),
    "team_h": col(I32),
    "team_a": col(I32),
    "team_h_score": col(I32, nullable=True),
    "team_a_score": col(I32, nullable=True),
    "team_h_difficulty": col(I32),
    "team_a_difficulty": col(I32),
    "started": col(BOOL),
    "finished": col(BOOL),
    "finished_provisional": col(BOOL),
    "bronze_run_ts": col(UTF8, src=None),
}
PK = ["fixture_id"]


def _check_fixtures(df: pl.DataFrame, tables: dict) -> None:
    team_ids = set(tables["teams"]["team_id"].to_list())
    n = len(team_ids)
    if df.height != n * (n - 1):
        fail("fixtures", f"exactly {n * (n - 1)} fixtures", f"got {df.height}")
    if (df["team_h"] == df["team_a"]).any():
        fail("fixtures", "team_h must differ from team_a")
    bad = (set(df["team_h"].to_list()) | set(df["team_a"].to_list())) - team_ids
    if bad:
        fail("fixtures", "teams must be in teams", f"unknown team ids {sorted(bad)}")
    check_unique("fixtures", df, ["team_h", "team_a"])
    if df.filter(
        pl.col("finished") & (pl.col("team_h_score").is_null() | pl.col("team_a_score").is_null())
    ).height:
        fail("fixtures", "finished fixtures must have both scores")
    scheduled = df.filter(pl.col("gw").is_not_null())
    for gw in sorted(scheduled["gw"].unique().to_list()):
        rows = scheduled.filter(pl.col("gw") == gw)
        appearances = Counter(rows["team_h"].to_list() + rows["team_a"].to_list())
        most = max(appearances.values())
        if most > 2:
            fail(
                "fixtures",
                "no team may play more than twice in a gameweek",
                f"GW{gw}: {rows.height} fixtures, a team plays {most} times",
            )
        if rows.height != n // 2:
            doubles = sorted(t for t, c in appearances.items() if c == 2)
            blanks = sorted(team_ids - set(appearances))
            log.warning(
                "fixtures: GW%d has %d fixtures - BLANK/DOUBLE (double teams %s, blank teams %s)",
                gw,
                rows.height,
                doubles,
                blanks,
            )


CHECKS = [_check_fixtures]


def build(ctx: BuildContext) -> pl.DataFrame:
    run, fixtures = ctx.latest_json("fixtures", "fixtures.json")
    return extract("fixtures", COLS, fixtures, {"bronze_run_ts": lambda _: run.run_ts})
