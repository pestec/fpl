"""Team strength + GW13 fixture rates on silver built from the recorded fixtures (offline).

The recorded bronze has element-summary for only 50 players, so `team_gw.xg` is a partial sum and
the numbers are not comparable with docs/reference/gw13.md (the GW13 comparison is a T1 report /
T5 gate item on full silver). This test checks the pipeline shape and invariants end to end.
"""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.models import team_strength as ts
from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import build_silver
from tests.conftest import bronze_from_fixtures

AS_OF_GW = 12


@pytest.fixture
def recorded_silver(data_dir, monkeypatch) -> dict[str, pl.DataFrame]:
    bronze_from_fixtures(data_dir, monkeypatch)
    build_silver()
    return {
        name: pl.read_parquet(silver_dir() / f"{name}.parquet")
        for name in ("teams", "team_gw", "fixtures")
    }


def test_gw13_rates_from_recorded_silver(recorded_silver) -> None:
    strength = ts.team_strength(recorded_silver, as_of_gw=AS_OF_GW)
    assert strength.height == 20
    assert strength["matches_season"].to_list() == [AS_OF_GW] * 20
    assert strength["matches_recent"].min() >= 1
    assert strength["attack_index"].mean() == pytest.approx(1.0)
    assert strength["defence_index"].mean() == pytest.approx(1.0)

    gw = AS_OF_GW + 1
    rates = ts.fixture_rates(strength, recorded_silver["fixtures"], gw_from=gw, gw_to=gw)
    n_fixtures = recorded_silver["fixtures"].filter(pl.col("gw") == gw).height
    assert rates.height == 2 * n_fixtures
    assert rates["club_id"].n_unique() == 20
    assert rates.select(ts.RATES_PK).n_unique() == rates.height
    assert rates["goals_for_rate"].is_finite().all()
    assert (rates["goals_for_rate"] >= 0).all()
    assert rates["cs_prob"].is_between(0.0, 1.0).all()
