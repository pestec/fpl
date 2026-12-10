"""gold.price_watch: net transfer pressure and deterministic ranks. Offline."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.analysis.prices import price_watch


def players(rows: list[tuple]) -> pl.DataFrame:
    """rows: (player_id, now_cost, cost_change_event, tin, tout, selected_by_percent)."""
    return pl.DataFrame(
        rows,
        schema={
            "player_id": pl.Int32,
            "now_cost": pl.Int32,
            "cost_change_event": pl.Int32,
            "transfers_in_event": pl.Int32,
            "transfers_out_event": pl.Int32,
            "selected_by_percent": pl.Float64,
        },
        orient="row",
    )


ROWS = [
    (1, 100, 0, 50_000, 10_000, 10.0),  # net 40k, owners 100k -> 0.4
    (2, 55, 1, 5_000, 1_000, 1.0),  # net 4k, owners 10k -> 0.4 (ties 1 on ratio, lower net)
    (3, 70, -1, 1_000, 31_000, 30.0),  # net -30k, owners 300k -> -0.1
    (4, 45, 0, 0, 0, 0.0),  # nobody owns him: ratio 0
    (5, 45, 0, 100, 100, 5.0),  # ratio 0, same net as 4: tie broken by player_id
]


def test_net_ratio_and_ranks() -> None:
    out = price_watch(players(ROWS), total_players=1_000_000)
    by = {r["player_id"]: r for r in out.to_dicts()}
    assert by[1]["net_transfers_event"] == 40_000
    assert by[1]["net_transfer_ratio"] == pytest.approx(0.4)
    assert by[3]["net_transfer_ratio"] == pytest.approx(-0.1)
    assert by[4]["net_transfer_ratio"] == 0.0
    # rise: ratio desc, then net desc (1 before 2), then id asc (4 before 5)
    assert {p: by[p]["rank_rise"] for p in by} == {1: 1, 2: 2, 4: 3, 5: 4, 3: 5}
    assert {p: by[p]["rank_fall"] for p in by} == {3: 1, 4: 2, 5: 3, 2: 4, 1: 5}


def test_ranks_complete_deterministic_and_input_order_free() -> None:
    a = price_watch(players(ROWS), 1_000_000)
    b = price_watch(players(ROWS[::-1]), 1_000_000)
    assert a.equals(b)
    assert sorted(a["rank_rise"]) == sorted(a["rank_fall"]) == [1, 2, 3, 4, 5]
    assert a.schema["net_transfers_event"] == pl.Int64 and a.schema["rank_rise"] == pl.Int32
    assert a["player_id"].to_list() == [1, 2, 3, 4, 5]


def test_total_players_must_be_positive() -> None:
    with pytest.raises(ValueError):
        price_watch(players(ROWS), 0)
