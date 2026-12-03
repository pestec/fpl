"""`gold.sim_player` / `gold.sim_hist` summaries of player sims."""

from __future__ import annotations

import numpy as np
import polars as pl
import pytest

from fpl_intel.models.config import load_rules
from fpl_intel.sim import montecarlo as mc
from fpl_intel.sim import summary
from fpl_intel.transform.gold.schemas import SIM_HIST, SIM_PLAYER, validate
from tests.sim.conftest import config, proj_row, projections, rates


CAPTAIN = summary.captain_multiplier(load_rules())


def fake_sim(
    player_id: int, gws: tuple[int, ...], points: np.ndarray, minutes=None, bonus=None
) -> mc.PlayerSim:
    points = np.asarray(points, dtype=np.int64)
    minutes = np.full(points.shape, 90.0) if minutes is None else np.asarray(minutes, dtype=float)
    bonus = None if bonus is None else np.asarray(bonus, dtype=float)
    events = {k: np.zeros(points.shape, dtype=np.int64) for k in mc.EVENTS}
    return mc.PlayerSim(player_id, "MID", gws, points, minutes, events, bonus)


def summarise(sims, gw_from, gw_to, n_sims, haul=10, blank=2):
    return summary.summarise(sims, gw_from, gw_to, n_sims, haul, blank, captain_mult=CAPTAIN)


def with_provenance(df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(run_id=pl.lit("r"), inputs_hash=pl.lit("h"))


def test_integer_points_keeps_ints_and_floors_float_input() -> None:
    ints = np.array([2, -1, 10], dtype=np.int64)
    assert summary.integer_points(ints).tolist() == [2, -1, 10]
    pts = np.array([2.0, 2.99, 3.0, -1.0 + 0.3, 9.9999999999])
    assert summary.integer_points(pts).tolist() == [2, 2, 3, -1, 10]


def test_captain_multiplier_comes_from_rules_yaml() -> None:
    rules = load_rules()
    assert CAPTAIN == rules["squad"]["captain_multiplier"]
    rules["squad"]["captain_multiplier"] = 3
    assert summary.captain_multiplier(rules) == 3.0


def test_window_stats_on_known_values_bonus_only_in_the_mean() -> None:
    pts = np.arange(10, dtype=np.int64)  # event points 0..9
    bonus = np.full(10, 0.5)
    minutes = np.array([0.0] * 3 + [90.0] * 7)
    s = summary.window_stats(pts, bonus, minutes, haul_min_pts=8, blank_max_pts=2)
    assert s["mean"] == pytest.approx(4.5 + 0.5)
    assert (s["p10"], s["p50"], s["p90"]) == (0.0, 4.0, 8.0)  # inverted_cdf: sample values
    assert s["haul_pct"] == pytest.approx(0.2)  # 8, 9
    assert s["blank_pct"] == pytest.approx(0.3)  # 0, 1, 2
    assert s["p_appear"] == pytest.approx(0.7)
    # the same window without bonus differs only in the mean
    s0 = summary.window_stats(pts, np.zeros(10), minutes, haul_min_pts=8, blank_max_pts=2)
    assert {k: v for k, v in s0.items() if k != "mean"} == {
        k: v for k, v in s.items() if k != "mean"
    }


def test_a_bonus_per90_above_one_does_not_remove_blanks() -> None:
    # appearance points only (2) in every sim, expected bonus 1.2: floor(2 + 1.2) = 3 used to
    # make every sim a non-blank; now the distribution is the event points'
    sim = fake_sim(9, (13,), [[2] * 8], bonus=[[1.2] * 8])
    sp, sh = summarise([sim], 13, 13, 8)
    row = sp.row(0, named=True)
    assert row["mean"] == pytest.approx(3.2)
    assert row["blank_pct"] == 1.0 and row["haul_pct"] == 0.0
    assert (row["p10"], row["p50"], row["p90"]) == (2.0, 2.0, 2.0)
    assert dict(sh.filter(pl.col("basis") == "player").select("bin", "count").rows()) == {2: 8}
    captain = sh.filter(pl.col("basis") == "captain").select("bin", "count").rows()
    assert dict(captain) == {int(2 * CAPTAIN): 8}


def test_summarise_rows_windows_and_histograms() -> None:
    a = fake_sim(
        7,
        (11, 13),
        [[1, 2, 12, 2], [0, 3, 4, -1]],
        minutes=[[90, 90, 90, 90], [0, 90, 90, 30]],
        bonus=[[0.0, 0.5, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0]],
    )
    sp, sh = summarise([a], gw_from=11, gw_to=13, n_sims=4)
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
    # captain x event points 1, 2, 12, 2 (the 0.5 bonus is not in the distribution)
    assert dict(cap11.select("bin", "count").rows()) == {
        int(CAPTAIN * 1): 1,
        int(CAPTAIN * 2): 2,
        int(CAPTAIN * 12): 1,
    }
    neg = sh.filter(pl.col("basis") == "player", pl.col("gw_to") == 13, pl.col("bin") < 0)
    assert neg.select("bin", "lo", "hi", "count").rows() == [(-1, -1.0, 0.0, 1)]
    assert summary.hist_totals_ok(sh, 4) and not summary.hist_totals_ok(sh, 5)
    validate(SIM_PLAYER, with_provenance(sp))
    validate(SIM_HIST, with_provenance(sh))


def test_single_gameweek_horizon_has_no_duplicate_row() -> None:
    sp, _ = summarise([fake_sim(1, (38,), [[2, 3]])], 38, 38, 2)
    assert sp.select("gw_from", "gw_to").rows() == [(38, 38)]


def test_summarise_rejects_gws_outside_the_window_and_wrong_sim_count() -> None:
    with pytest.raises(ValueError, match="outside"):
        summarise([fake_sim(1, (20,), [[1]])], 11, 16, 1)
    with pytest.raises(ValueError, match="sims"):
        summarise([fake_sim(1, (11,), [[1, 2]])], 11, 16, 3)


def test_empty_input_gives_empty_frames_with_the_schema() -> None:
    sp, sh = summarise([], 11, 16, 10)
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
    sp, sh = summarise(sims, 11, 16, 800)
    assert sp.height == 3 * 3  # GW11, GW12 (double), horizon 11-16
    assert summary.hist_totals_ok(sh, 800)
    # more expected goals -> higher mean
    means = sp.filter(pl.col("gw_from") == 11, pl.col("gw_to") == 11).sort("player_id")["mean"]
    assert means.is_sorted()
    validate(SIM_PLAYER, with_provenance(sp))
    validate(SIM_HIST, with_provenance(sh))


def test_mean_is_unchanged_and_quantiles_come_from_event_points() -> None:
    """Pre-T2f a sim's points were event points + expected bonus and `mean` their mean; the mean
    is the same now, while quantiles / blank / haul are read off the whole event points."""
    fx = rates([(100, 11, 1, 2, 1.5, 1.1)])
    rows = [
        proj_row(p, 100, 11, 1, xg_share=0.2, xa_share=0.1, bonus_per90=1.1, dc_prob=0.3)
        for p in (1, 2)
    ]
    sims = list(mc.simulate_players(projections(rows), fx, {1: 10, 2: 10}, config(3000)))
    sp, sh = summarise(sims, 11, 11, 3000)
    for sim in sims:
        row = sp.filter(pl.col("player_id") == sim.player_id).row(0, named=True)
        old_points = sim.points[0] + sim.bonus[0]  # what the simulator summed before T2f
        assert row["mean"] == pytest.approx(old_points.mean(), rel=1e-12)
        assert row["mean"] == pytest.approx(sim.points[0].mean() + sim.bonus[0].mean())
        q = np.quantile(sim.points[0], summary.QUANTILES, method="inverted_cdf")
        assert [row["p10"], row["p50"], row["p90"]] == q.tolist()
        assert all(float(v).is_integer() for v in q)
        assert row["blank_pct"] == pytest.approx((sim.points[0] <= 2).mean())
        # every 90-minute sim had floor(2 + 1.1) >= 3 before: no blanks; now some
        assert row["blank_pct"] > 0
        hist = sh.filter(pl.col("subject_id") == str(sim.player_id), pl.col("basis") == "player")
        bins, counts = np.unique(sim.points[0], return_counts=True)
        assert hist.sort("bin").select("bin", "count").rows() == list(
            zip(bins.tolist(), counts.tolist(), strict=True)
        )
