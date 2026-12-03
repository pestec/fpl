"""`gold.sim_player` / `gold.sim_hist` summaries of player sims."""

from __future__ import annotations

import numpy as np
import polars as pl
import pytest

from fpl_intel.sim import montecarlo as mc
from fpl_intel.sim import summary
from fpl_intel.transform.gold.schemas import SIM_HIST, SIM_PLAYER, validate
from tests.sim.conftest import config, proj_row, projections, rates


def fake_sim(
    player_id: int, gws: tuple[int, ...], points: np.ndarray, minutes=None
) -> mc.PlayerSim:
    points = np.asarray(points, dtype=float)
    minutes = np.full_like(points, 90.0) if minutes is None else np.asarray(minutes, dtype=float)
    events = {k: np.zeros(points.shape, dtype=np.int64) for k in mc.EVENTS}
    return mc.PlayerSim(player_id, "MID", gws, points, minutes, events)


def with_provenance(df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(run_id=pl.lit("r"), inputs_hash=pl.lit("h"))


def test_integer_points_floor_including_negative_with_bonus() -> None:
    pts = np.array([2.0, 2.99, 3.0, -1.0 + 0.3, 9.9999999999])
    assert summary.integer_points(pts).tolist() == [2, 2, 3, -1, 10]


def test_window_stats_on_known_values() -> None:
    pts = np.arange(10, dtype=float) + 0.5  # integer points 0..9
    minutes = np.array([0.0] * 3 + [90.0] * 7)
    s = summary.window_stats(pts, minutes, haul_min_pts=8, blank_max_pts=2)
    assert s["mean"] == pytest.approx(5.0)
    assert (s["p10"], s["p50"], s["p90"]) == (0.0, 4.0, 8.0)  # inverted_cdf: sample values
    assert s["haul_pct"] == pytest.approx(0.2)  # 8, 9
    assert s["blank_pct"] == pytest.approx(0.3)  # 0, 1, 2 (2.5 floors to 2)
    assert s["p_appear"] == pytest.approx(0.7)


def test_summarise_rows_windows_and_histograms() -> None:
    a = fake_sim(
        7,
        (11, 13),
        [[1.0, 2.5, 12.0, 2.0], [0.0, 3.0, 4.0, -1.0]],
        minutes=[[90, 90, 90, 90], [0, 90, 90, 30]],
    )
    sp, sh = summary.summarise(
        [a], gw_from=11, gw_to=13, n_sims=4, haul_min_pts=10, blank_max_pts=2
    )
    assert sp.select("gw_from", "gw_to").rows() == [(11, 11), (13, 13), (11, 13)]  # no GW12
    horizon = sp.filter(pl.col("gw_from") == 11, pl.col("gw_to") == 13).row(0, named=True)
    assert horizon["mean"] == pytest.approx((1 + 5.5 + 16 + 1) / 4)
    assert horizon["p_appear"] == 1.0 and horizon["n_sims"] == 4
    gw13 = sp.filter(pl.col("gw_from") == 13).row(0, named=True)
    assert gw13["p_appear"] == 0.75 and gw13["blank_pct"] == 0.5
    gw11 = sp.filter(pl.col("gw_to") == 11).row(0, named=True)
    assert gw11["haul_pct"] == 0.25

    sums = sh.group_by("basis", "gw_from", "gw_to").agg(pl.col("count").sum())
    assert (sums["count"] == 4).all()
    assert set(sh.filter(pl.col("basis") == "captain")["gw_to"].to_list()) == {11, 13}
    assert sh.filter(pl.col("basis") == "captain", pl.col("gw_from") != pl.col("gw_to")).height == 0
    cap11 = sh.filter(pl.col("basis") == "captain", pl.col("gw_to") == 11)
    assert dict(cap11.select("bin", "count").rows()) == {2: 1, 5: 1, 24: 1, 4: 1}
    neg = sh.filter(pl.col("basis") == "player", pl.col("gw_to") == 13, pl.col("bin") < 0)
    assert neg.select("bin", "lo", "hi", "count").rows() == [(-1, -1.0, 0.0, 1)]
    assert summary.hist_totals_ok(sh, 4) and not summary.hist_totals_ok(sh, 5)
    validate(SIM_PLAYER, with_provenance(sp))
    validate(SIM_HIST, with_provenance(sh))


def test_single_gameweek_horizon_has_no_duplicate_row() -> None:
    sp, _ = summary.summarise([fake_sim(1, (38,), [[2.0, 3.0]])], 38, 38, 2, 10, 2)
    assert sp.select("gw_from", "gw_to").rows() == [(38, 38)]


def test_summarise_rejects_gws_outside_the_window_and_wrong_sim_count() -> None:
    with pytest.raises(ValueError, match="outside"):
        summary.summarise([fake_sim(1, (20,), [[1.0]])], 11, 16, 1, 10, 2)
    with pytest.raises(ValueError, match="sims"):
        summary.summarise([fake_sim(1, (11,), [[1.0, 2.0]])], 11, 16, 3, 10, 2)


def test_empty_input_gives_empty_frames_with_the_schema() -> None:
    sp, sh = summary.summarise([], 11, 16, 10, 10, 2)
    assert sp.height == 0 and sh.height == 0
    validate(SIM_PLAYER, with_provenance(sp))


def test_end_to_end_summary_of_simulated_players_validates() -> None:
    fx = rates([(100, 11, 1, 2, 1.5, 1.1), (110, 12, 2, 1, 1.3, 1.2), (111, 12, 1, 3, 1.4, 1.0)])
    rows = [
        proj_row(p, f, gw, 1, xg_share=0.1 * p, xa_share=0.05, bonus_per90=0.4, dc_prob=0.2)
        for p in (1, 2, 3)
        for f, gw in ((100, 11), (110, 12), (111, 12))
    ]
    sims = mc.simulate_players(projections(rows), fx, {1: 10, 2: 10, 3: 10}, config(800))
    sp, sh = summary.summarise(sims, 11, 16, 800, 10, 2)
    assert sp.height == 3 * 3  # GW11, GW12 (double), horizon 11-16
    assert summary.hist_totals_ok(sh, 800)
    # more expected goals -> higher mean
    means = sp.filter(pl.col("gw_from") == 11, pl.col("gw_to") == 11).sort("player_id")["mean"]
    assert means.is_sorted()
    validate(SIM_PLAYER, with_provenance(sp))
    validate(SIM_HIST, with_provenance(sh))
