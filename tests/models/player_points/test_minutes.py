"""Minutes profile: P(60+), P(1-59), E[minutes] over a GW window with an as-of cutoff."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.models.config import load_params
from fpl_intel.models.player_points import minutes as mn
from tests.models.player_points.synth import params, player_gw

# window_gws = 2 (synthetic params), as_of_gw = 4 -> GWs 3 and 4 count.
ROWS = [
    # (player, fixture, gw, club, finished, minutes, xg, xa)
    (1, 20, 2, 1, True, 90, 0.0, 0.0),  # before the window
    (1, 30, 3, 1, True, 90, 0.0, 0.0),
    (1, 40, 4, 1, True, 59, 0.0, 0.0),  # GW4 double: two matches
    (1, 41, 4, 1, True, 0, 0.0, 0.0),
    (1, 50, 5, 1, True, 90, 0.0, 0.0),  # after as_of_gw: excluded
    (2, 30, 3, 2, True, 60, 0.0, 0.0),  # boundaries: 60 -> p60, 1 -> p1_59
    (2, 40, 4, 2, True, 1, 0.0, 0.0),
    (2, 42, 4, 2, False, 90, 0.0, 0.0),  # unfinished: excluded
    (3, 20, 2, 1, True, 90, 0.0, 0.0),  # no match in the window -> no row
]


def profile(as_of_gw=4, p=None) -> dict[int, tuple]:
    out = mn.minutes_profile(player_gw(ROWS), as_of_gw, p or params())
    assert out.columns == list(mn.MINUTES_COLS)
    assert dict(out.schema) == mn.MINUTES_COLS
    return {r[0]: r[1:] for r in out.rows()}


def test_window_cutoff_and_double_gw() -> None:
    prof = profile()
    assert set(prof) == {1, 2}
    n, p60, p1_59, mean = prof[1]
    assert n == 3
    assert p60 == pytest.approx(1 / 3)
    assert p1_59 == pytest.approx(1 / 3)
    assert mean == pytest.approx((90 + 59 + 0) / 3)


def test_boundaries_and_unfinished_matches() -> None:
    n, p60, p1_59, mean = profile()[2]
    assert (n, p60, p1_59, mean) == (2, 0.5, 0.5, pytest.approx(30.5))


def test_window_length_comes_from_params() -> None:
    wide = profile(p=params(minutes={"window_gws": 3}))
    assert wide[1][0] == 4  # GW2..4
    assert wide[3] == (1, 1.0, 0.0, 90.0)
    with pytest.raises(ValueError, match="window_gws"):
        profile(p=params(minutes={"window_gws": 0}))


def test_later_as_of_sees_later_matches() -> None:
    later = profile(as_of_gw=5)
    assert later[1][0] == 3  # GW4 double + GW5
    assert later[1][3] == pytest.approx((59 + 0 + 90) / 3)
    with pytest.raises(ValueError, match="as_of_gw"):
        profile(as_of_gw=0)


def test_expected_minutes_is_p_available_times_mean() -> None:
    df = pl.DataFrame({"p": [1.0, 0.75, 0.0], "m": [80.0, 80.0, 90.0]})
    out = df.select(mn.expected_minutes(pl.col("p"), pl.col("m")).alias("x"))["x"].to_list()
    assert out == pytest.approx([80.0, 60.0, 0.0])


def test_default_params_come_from_config_file() -> None:
    pg = player_gw(ROWS)
    assert mn.minutes_profile(pg, 4).equals(mn.minutes_profile(pg, 4, load_params()))
