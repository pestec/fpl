"""Gold test helpers: a stub silver (manifest + teams) in the temp data dir; valid sample frames."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import polars as pl
import pytest

from fpl_intel import paths

NOW = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
BOOTSTRAP_TS = "20261203T070000Z"


def write_silver_stub(sha: str = "a" * 64, built_at: str = "2026-12-03T07:05:00Z") -> None:
    silver = paths.silver_dir()
    silver.mkdir(parents=True, exist_ok=True)
    manifest = {
        "built_at": built_at,
        "tables": {
            "teams": {"rows": 1, "sha256": sha, "columns": ["team_id", "bronze_run_ts"]},
            "player_gw": {"rows": 1, "sha256": "b" * 64, "columns": ["player_id"]},
        },
    }
    (silver / "_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    pl.DataFrame({"team_id": [1], "bronze_run_ts": [BOOTSTRAP_TS]}).write_parquet(
        silver / "teams.parquet"
    )
    pl.DataFrame({"gw": [12, 13, 14], "is_next": [False, True, False]}).write_parquet(
        silver / "gameweeks.parquet"
    )


@pytest.fixture
def silver_stub(data_dir):
    write_silver_stub()
    return data_dir


def team_strength_frame(clubs=(1, 2, 3)) -> pl.DataFrame:
    n = len(clubs)
    f = [1.0 + i / 10 for i in range(n)]
    i32 = pl.Int32
    return pl.DataFrame(
        {
            "club_id": pl.Series(list(clubs), dtype=i32),
            "as_of_gw": pl.Series([12] * n, dtype=i32),
            "xg_for_season": f,
            "xg_against_season": f,
            "xg_for_recent": f,
            "xg_against_recent": f,
            "attack_index": f,
            "defence_index": f,
            "league_avg_goals": [1.4] * n,
            "matches_season": pl.Series([12] * n, dtype=i32),
            "matches_recent": pl.Series([5] * n, dtype=i32),
        }
    )


def fixture_rates_frame() -> pl.DataFrame:
    i32 = pl.Int32
    return pl.DataFrame(
        {
            "fixture_id": pl.Series([1, 1], dtype=i32),
            "gw": pl.Series([13, 13], dtype=i32),
            "club_id": pl.Series([2, 1], dtype=i32),
            "opponent_id": pl.Series([1, 2], dtype=i32),
            "is_home": [False, True],
            "goals_for_rate": [1.1, 1.4],
            "goals_against_rate": [1.4, 1.1],
            "cs_prob": [0.25, 0.33],
        }
    )


def projections_frame() -> pl.DataFrame:
    from fpl_intel.transform.gold.schemas import PROJECTIONS

    skip = ("run_id", "model_version", "inputs_hash")
    cols = [c for c in PROJECTIONS.cols if c.name not in skip]
    row = {c.name: 0.0 for c in cols if c.dtype == pl.Float64}
    row.update(
        {
            "player_id": 1,
            "fixture_id": 1,
            "gw": 13,
            "club_id": 1,
            "opponent_id": 2,
            "position": "MID",
            "is_home": True,
            "yellow_cards_season": 0,
        }
    )
    return pl.DataFrame([row], schema={c.name: c.dtype for c in cols})
