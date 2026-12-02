"""silver.player_gw from the latest element-summary/{id}.json per player (`history`).

One row per player per match (double gameweeks give two rows with the same gw). `team_id` is
derived from the fixture (team_h if was_home else team_a), so it is the club at that match.
Template notes for the other table modules live in docs/tasks/phase-1.md and `transform/schemas.py`.
"""

from __future__ import annotations

import polars as pl

from fpl_intel.ingest.bronze import latest_files_glob
from fpl_intel.transform.context import BuildContext, extract, read_json
from fpl_intel.transform.schemas import BOOL, F64, I32, TS, UTF8, col, fail

COLS = {
    "player_id": col(I32, src="element"),
    "fixture_id": col(I32, src="fixture"),
    "gw": col(I32, src="round"),
    "kickoff_time": col(TS),
    "team_id": col(I32, src=None),
    "opponent_team_id": col(I32, src="opponent_team"),
    "was_home": col(BOOL),
    "fixture_finished": col(BOOL, src=None),
    "minutes": col(I32),
    "starts": col(I32),
    "total_points": col(I32),
    "goals_scored": col(I32),
    "assists": col(I32),
    "clean_sheets": col(I32),
    "goals_conceded": col(I32),
    "own_goals": col(I32),
    "penalties_saved": col(I32),
    "penalties_missed": col(I32),
    "yellow_cards": col(I32),
    "red_cards": col(I32),
    "saves": col(I32),
    "bonus": col(I32),
    "bps": col(I32),
    "defensive_contribution": col(I32),
    "clearances_blocks_interceptions": col(I32),
    "recoveries": col(I32),
    "tackles": col(I32),
    "expected_goals": col(F64),
    "expected_assists": col(F64),
    "expected_goal_involvements": col(F64),
    "expected_goals_conceded": col(F64),
    "influence": col(F64),
    "creativity": col(F64),
    "threat": col(F64),
    "ict_index": col(F64),
    "value": col(I32),
    "selected": col(I32),
    "transfers_in": col(I32),
    "transfers_out": col(I32),
    "transfers_balance": col(I32),
    "bronze_run_ts": col(UTF8, src=None),
}
PK = ["player_id", "fixture_id"]

XG_COLS = [
    "expected_goals",
    "expected_assists",
    "expected_goal_involvements",
    "expected_goals_conceded",
]


def _check_player_gw(df: pl.DataFrame, tables: dict) -> None:
    if df.height == 0:
        fail("player_gw", "must not be empty")
    for c in ("player_id", "fixture_id"):
        if df[c].null_count():
            fail("player_gw", f"{c} must not be null")
    fx = tables["fixtures"].select(
        "fixture_id", pl.col("team_h").alias("_h"), pl.col("team_a").alias("_a")
    )
    joined = df.join(fx, on="fixture_id", how="left")
    unknown = joined.filter(pl.col("_h").is_null())
    if unknown.height:
        ids = sorted(unknown["fixture_id"].unique().to_list())[:10]
        fail("player_gw", "fixture_id must be in fixtures", f"unknown {ids}")
    other = pl.when(pl.col("was_home")).then(pl.col("_a")).otherwise(pl.col("_h"))
    own = pl.when(pl.col("was_home")).then(pl.col("_h")).otherwise(pl.col("_a"))
    bad = joined.filter((pl.col("opponent_team_id") != other) | (pl.col("team_id") != own))
    if bad.height:
        fail(
            "player_gw",
            "team_id/opponent_team_id must be the two sides of the fixture",
            f"{bad.select('player_id', 'fixture_id').head(5).rows()}",
        )
    if df.filter((pl.col("minutes") < 0) | (pl.col("minutes") > 130)).height:
        fail("player_gw", "minutes must be in [0, 130]")
    for c in XG_COLS:
        if df.filter(pl.col(c) < 0).height:
            fail("player_gw", f"{c} must be >= 0")


CHECKS = [_check_player_gw]


def build(ctx: BuildContext) -> pl.DataFrame:
    if "fixtures" not in ctx.tables:
        raise NotImplementedError("silver.player_gw needs fixtures")
    sides = {
        r["fixture_id"]: r
        for r in ctx.tables["fixtures"]
        .select("fixture_id", "team_h", "team_a", "finished")
        .to_dicts()
    }
    files = latest_files_glob("element-summary/*.json")  # newest copy per player, by file only
    if not files:
        fail("player_gw", "bronze input missing", "element-summary/*.json")
    records = []
    for _rel, (run, path) in files.items():
        payload = read_json(path)
        if not isinstance(payload, dict) or "history" not in payload:
            fail("player_gw", "missing required API field", f"'history' in {path.name}")
        for rec in payload["history"]:
            records.append({**rec, "_run_ts": run.run_ts})

    def _fixture(rec: dict) -> dict:
        fid = rec.get("fixture")
        if fid not in sides:
            fail("player_gw", "fixture_id must be in fixtures", f"{fid}")
        return sides[fid]

    def _team(rec: dict) -> int:
        f = _fixture(rec)
        return f["team_h"] if rec["was_home"] else f["team_a"]

    return extract(
        "player_gw",
        COLS,
        records,
        {
            "team_id": _team,
            "fixture_finished": lambda r: _fixture(r)["finished"],
            "bronze_run_ts": lambda r: r["_run_ts"],
        },
    )
