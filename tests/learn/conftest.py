"""Shared fixtures for the hold-out tests: the checked-in GW13 extract (`tests/fixtures/gw13/`,
silver up to GW12). The extract has fixtures and a deadline for GW13 only, so `silver12` adds
GW12's fixtures (from its `team_gw` rows) and a GW12 deadline, letting a projection with as_of 11
be scored against GW12's actual points."""

from __future__ import annotations

from datetime import UTC, datetime

import polars as pl
import pytest

from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.reference_check import DEFAULT_SILVER, load_silver_dir

GW12_DEADLINE = datetime(2026, 11, 27, 18, 30, tzinfo=UTC)  # test input, as in silver gameweeks


@pytest.fixture(scope="module")
def extract() -> dict[str, pl.DataFrame]:
    return load_silver_dir(DEFAULT_SILVER)


@pytest.fixture(scope="module")
def silver12(extract) -> dict[str, pl.DataFrame]:
    """The extract plus GW12 fixtures and deadline, so GW12 can be a hold-out target."""
    s = dict(extract)
    fx12 = (
        s["team_gw"]
        .filter(pl.col("gw") == 12)
        .group_by("fixture_id", "gw")
        .agg(pl.col("team_id").min().alias("team_h"), pl.col("team_id").max().alias("team_a"))
        .select(s["fixtures"].columns)
    )
    s["fixtures"] = pl.concat([s["fixtures"], fx12.cast(s["fixtures"].schema)])
    gw = pl.DataFrame({"gw": [12], "deadline_time": [GW12_DEADLINE]})
    s["gameweeks"] = pl.concat([s["gameweeks"], gw.cast(s["gameweeks"].schema)])
    return s


@pytest.fixture(scope="module")
def params() -> dict:
    return load_params()


@pytest.fixture(scope="module")
def rules() -> dict:
    return load_rules()
