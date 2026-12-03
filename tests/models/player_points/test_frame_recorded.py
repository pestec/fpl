"""Player-fixture frame on silver built from the recorded fixtures (offline, shape + invariants).

The recorded bronze has element-summary for only 50 players, so values are not comparable with
docs/reference/gw13.md; this checks the pipeline end to end with config/params.yaml.
"""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.models.player_points import frame as fr
from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import build_silver
from tests.conftest import bronze_from_fixtures

TABLES = ("teams", "team_gw", "fixtures", "players", "player_gw", "prices_daily", "gameweeks")


@pytest.fixture
def recorded_silver(data_dir, monkeypatch) -> dict[str, pl.DataFrame]:
    bronze_from_fixtures(data_dir, monkeypatch)
    build_silver()
    return {name: pl.read_parquet(silver_dir() / f"{name}.parquet") for name in TABLES}


def test_frame_from_recorded_silver(recorded_silver) -> None:
    res = fr.player_fixture_frame(recorded_silver, as_of_gw=12, gw_from=13, gw_to=18)
    out = res.frame
    assert out.columns == list(fr.FRAME_COLS)
    assert out.select(fr.FRAME_PK).n_unique() == out.height > 0
    assert set(out["gw"].unique().to_list()) <= set(range(13, 19))
    for col in ("p_available", "p60", "p1_59"):
        assert out[col].is_between(0.0, 1.0).all(), col
    assert (out["p60"] + out["p1_59"] <= 1.0 + 1e-12).all()
    assert out["xmins"].is_between(0.0, 130.0).all()
    for col in ("xg_share", "xa_share", "exp_goals", "exp_assists"):
        assert out[col].is_finite().all() and (out[col] >= 0).all(), col
    assert 0.0 < res.assist_rate < 2.0
    # every player's rows follow his snapshot club's fixtures
    clubs = res.availability.players.select("player_id", pl.col("team_id").alias("snap_club"))
    j = out.join(clubs, on="player_id")
    assert (j["club_id"] == j["snap_club"]).all()
