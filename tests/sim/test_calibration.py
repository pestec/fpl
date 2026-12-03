"""League assist rate measured from silver player_gw."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.sim.calibration import measure_assist_rate


def player_gw() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "gw": [1, 1, 2, 3, None],
            "fixture_finished": [True, True, True, False, True],
            "goals_scored": [2, 2, 4, 5, 9],
            "assists": [1, 2, 3, 5, 9],
            "own_goals": [1, 0, 0, 0, 0],
        }
    )


def test_assists_over_goals_on_finished_fixtures_excluding_own_goals() -> None:
    assert measure_assist_rate(player_gw()) == pytest.approx(6 / 8)


def test_as_of_cutoff() -> None:
    assert measure_assist_rate(player_gw(), as_of_gw=1) == pytest.approx(3 / 4)


def test_no_goals_raises() -> None:
    with pytest.raises(ValueError, match="no goals"):
        measure_assist_rate(player_gw(), as_of_gw=0)
