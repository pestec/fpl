"""Full projections frame on silver built from the recorded fixtures (offline smoke test).

The recorded bronze has element-summary for only 50 players, so values are not comparable with
docs/reference/gw13.md; this checks that the frame builds with config/params.yaml and
config/rules.yaml, validates against the gold.projections spec, and that the recorded history
passes the scoring check.
"""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.models import player_points
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.player_points.points import PTS_COLS
from fpl_intel.models.scoring import check_history, load_scoring
from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import build_silver
from fpl_intel.transform.gold.schemas import PROJECTIONS, validate
from tests.conftest import bronze_from_fixtures

TABLES = ("teams", "team_gw", "fixtures", "players", "player_gw", "prices_daily", "gameweeks")


@pytest.fixture
def recorded_silver(data_dir, monkeypatch) -> dict[str, pl.DataFrame]:
    bronze_from_fixtures(data_dir, monkeypatch)
    build_silver()
    return {name: pl.read_parquet(silver_dir() / f"{name}.parquet") for name in TABLES}


def test_projections_from_recorded_silver(recorded_silver) -> None:
    res = player_points.projections(recorded_silver, as_of_gw=12, gw_from=13, gw_to=18)
    out = res.frame
    assert out.height > 0
    validate(
        PROJECTIONS,
        out.with_columns(pl.lit("r").alias("run_id"), pl.lit("h").alias("inputs_hash")),
    )
    total = out.select(pl.sum_horizontal(list(PTS_COLS)).alias("s"))["s"]
    assert (out["xpts"] - total).abs().max() < 1e-9
    # sane ranges for a single fixture
    assert out["xpts"].is_between(-3.0, 20.0).all()
    assert (out["pts_appearance"] <= 2.0 + 1e-12).all()
    assert (out["pts_goals_conceded"] <= 0).all()
    assert (out["pts_cards"] <= 0).all()
    for col in ("pts_clean_sheet", "pts_saves", "pts_dc", "pts_bonus", "dc_prob"):
        assert (out[col] >= 0).all(), col
    assert (out.filter(pl.col("position") == "GKP")["pts_dc"] == 0).all()
    assert out["xpts"].max() > 2.0  # someone is projected above a bare appearance


def test_recorded_history_rebuilds_fpl_points(recorded_silver) -> None:
    s = load_scoring(load_rules(), load_params())
    n = check_history(recorded_silver["player_gw"], recorded_silver["players"], s)
    assert n > 0
