"""gold.template: effective ownership of the top-N managers. Offline."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.analysis.template import template
from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import build_silver


def picks(rows: list[tuple]) -> pl.DataFrame:
    """rows: (gw, entry_id, player_id, multiplier, is_captain)."""
    return pl.DataFrame(
        rows,
        schema={
            "gw": pl.Int32,
            "entry_id": pl.Int32,
            "player_id": pl.Int32,
            "multiplier": pl.Int32,
            "is_captain": pl.Boolean,
        },
        orient="row",
    )


def row(df: pl.DataFrame, pid: int) -> dict:
    return df.filter(pl.col("player_id") == pid).to_dicts()[0]


def test_recorded_top100_hand_checked(bronze) -> None:
    """Numbers read by hand from tests/fixtures/fpl/api/entry/*/event/13/picks.json."""
    build_silver()
    out = template(pl.read_parquet(silver_dir() / "top100_picks.parquet"), 13)
    assert set(out["n_entries"]) == {3}
    # 411: entry 5333454 x1, 54837 captain x2, 54864 bench x0 -> owned 3/3, captain 1/3, eo 3/3
    p = row(out, 411)
    assert p["owned_pct"] == pytest.approx(1.0)
    assert p["captain_pct"] == pytest.approx(1 / 3)
    assert p["eo"] == pytest.approx(1.0)
    # 124: bench for 5333454, starts for the other two -> owned 3/3, eo 2/3, never captain
    p = row(out, 124)
    assert (p["owned_pct"], p["captain_pct"]) == (pytest.approx(1.0), 0.0)
    assert p["eo"] == pytest.approx(2 / 3)
    # 366: captain of 5333454 (x2), plain pick of 54864 -> owned 2/3, captain 1/3, eo 3/3
    p = row(out, 366)
    assert p["owned_pct"] == pytest.approx(2 / 3) and p["eo"] == pytest.approx(1.0)
    assert out.height == len(set(out["player_id"]))
    assert (out["moves_in_3gw"] == 0).all() and (out["moves_out_3gw"] == 0).all()  # one GW only


def test_latest_gw_le_as_of_and_future_ignored() -> None:
    df = picks([(10, 1, 7, 1, True), (11, 1, 8, 1, True), (12, 1, 9, 1, True)])
    assert template(df, 11)["player_id"].to_list() == [7, 8]  # window GW10-11
    assert template(df, 9).height == 0
    assert template(df, 11).filter(pl.col("player_id") == 8)["owned_pct"][0] == 1.0


def test_captain_and_triple_captain_multiplier() -> None:
    df = picks(
        [
            (5, 1, 7, 2, True), (5, 1, 8, 1, False),
            (5, 2, 7, 3, True), (5, 2, 8, 1, False),
            (5, 3, 8, 2, True), (5, 3, 7, 0, False),
            (5, 4, 8, 1, False), (5, 4, 7, 1, False),
        ]
    )  # fmt: skip
    out = template(df, 5)
    assert row(out, 7)["eo"] == pytest.approx((2 + 3 + 0 + 1) / 4)
    assert row(out, 7)["captain_pct"] == pytest.approx(2 / 4)
    assert row(out, 8)["eo"] == pytest.approx((1 + 1 + 2 + 1) / 4)
    assert row(out, 7)["owned_pct"] == 1.0


def test_moves_over_last_three_gws_same_entries_only() -> None:
    rows = []
    for gw in (3, 4, 5, 6):
        for e in (1, 2, 3, 4):
            rows.append((gw, e, 100, 1, False))  # held throughout
    rows += [(4, 1, 7, 1, False), (4, 2, 7, 1, False), (4, 3, 7, 1, False)]  # 7: 3 owners GW4
    rows += [(5, 1, 7, 1, False), (6, 1, 7, 1, False)]  # 7: 1 owner GW6 -> out 2
    rows += [(5, 2, 8, 1, False), (6, 2, 8, 1, False), (6, 3, 8, 1, False)]  # 8 in GW6: 2 owners
    rows += [(3, 4, 9, 1, False)]  # 9: owned only in GW3, outside the 4..6 window
    rows += [(6, 99, 8, 1, False), (6, 99, 100, 1, False)]  # entry 99 only in GW6: not a move
    out = template(picks(rows), 6)
    assert out["n_entries"][0] == 5
    p7, p8 = row(out, 7), row(out, 8)
    assert (p7["moves_in_3gw"], p7["moves_out_3gw"]) == (0, 2)
    assert (p8["moves_in_3gw"], p8["moves_out_3gw"]) == (2, 0)
    assert (row(out, 100)["moves_in_3gw"], row(out, 100)["moves_out_3gw"]) == (0, 0)
    assert 9 not in out["player_id"].to_list()
    assert row(out, 7)["owned_pct"] == pytest.approx(1 / 5)  # still owned by entry 1


def test_dropped_player_appears_with_zero_ownership() -> None:
    df = picks([(1, 1, 7, 1, True), (1, 1, 8, 1, False), (2, 1, 8, 2, True)])
    out = template(df, 2)
    p = row(out, 7)
    assert (p["owned_pct"], p["eo"], p["moves_out_3gw"], p["moves_in_3gw"]) == (0.0, 0.0, 1, 0)
    assert row(out, 8)["moves_in_3gw"] == 0
