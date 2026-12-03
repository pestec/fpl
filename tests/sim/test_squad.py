"""Squad lineup, autosubs, captaincy and summaries (`fpl_intel.sim.squad`), hand-checkable."""

from __future__ import annotations

import itertools

import numpy as np
import polars as pl
import pytest

from fpl_intel.models.config import load_rules
from fpl_intel.sim.montecarlo import PlayerSim
from fpl_intel.sim.squad import (
    Formation,
    Lineup,
    pick_lineup,
    simulate_squad,
    summarise_squad,
    xi_points,
    xi_weights,
)
from fpl_intel.sim.summary import hist_totals_ok

FORMATION = Formation.from_rules(load_rules())

# ids 1-15: GKP 1-2, DEF 3-7, MID 8-12, FWD 13-15 (the rules.yaml squad shape)
IDS = list(range(1, 16))
POS = ["GKP"] * 2 + ["DEF"] * 5 + ["MID"] * 5 + ["FWD"] * 3


def idx(pid: int) -> int:
    return pid - 1


def test_formation_comes_from_rules_yaml() -> None:
    rules = load_rules()["squad"]
    assert FORMATION.xi_size == rules["starting_xi"]
    assert dict(FORMATION.min) == rules["formation_min"]
    assert dict(FORMATION.max) == rules["formation_max"]
    assert FORMATION.captain_multiplier == rules["captain_multiplier"]
    shapes = {(s["DEF"], s["MID"], s["FWD"]) for s in FORMATION.shapes()}
    # 1 GKP + 10 outfield with DEF 3-5, MID 2-5, FWD 1-3
    assert shapes == {
        (3, 5, 2),
        (3, 4, 3),
        (4, 5, 1),
        (4, 4, 2),
        (4, 3, 3),
        (5, 4, 1),
        (5, 3, 2),
        (5, 2, 3),
    }
    assert all(s["GKP"] == 1 for s in FORMATION.shapes())


def test_inconsistent_formation_rules_fail() -> None:
    rules = load_rules()
    rules["squad"]["formation_min"]["DEF"] = 9
    with pytest.raises(ValueError, match="inconsistent"):
        Formation.from_rules(rules)


def _brute_force_best(xpts: np.ndarray) -> float:
    best = -np.inf
    for xi in itertools.combinations(range(15), 11):
        counts = {p: sum(POS[i] == p for i in xi) for p in ("GKP", "DEF", "MID", "FWD")}
        if FORMATION.valid(counts):
            best = max(best, float(xpts[list(xi)].sum()))
    return best


@pytest.mark.parametrize("seed", range(5))
def test_lineup_is_the_best_valid_xi(seed: int) -> None:
    xpts = np.random.default_rng(seed).gamma(2.0, 2.0, size=15)
    lineup = pick_lineup(POS, xpts, IDS, FORMATION)
    counts = {p: sum(POS[i] == p for i in lineup.xi) for p in ("GKP", "DEF", "MID", "FWD")}
    assert FORMATION.valid(counts)
    assert xpts[list(lineup.xi)].sum() == pytest.approx(_brute_force_best(xpts))
    assert sorted(lineup.xi + lineup.bench) == list(range(15))


def test_lineup_edge_shapes_and_bench_order_and_armband() -> None:
    # strong forwards and defenders, weak midfielders: 5-2-3 must win
    xpts = np.array([4, 9] + [6, 6.5, 7, 5, 5.5] + [1, 1.5, 2, 0.5, 3] + [8, 7.5, 10], float)
    lineup = pick_lineup(POS, xpts, IDS, FORMATION)
    xi_ids = sorted(IDS[i] for i in lineup.xi)
    assert xi_ids == [2, 3, 4, 5, 6, 7, 10, 12, 13, 14, 15]
    # bench: the other goalkeeper first, then outfielders by xpts
    assert [IDS[i] for i in lineup.bench] == [1, 9, 8, 11]
    assert (IDS[lineup.captain], IDS[lineup.vice]) == (15, 2)


def test_lineup_ties_break_on_lower_player_id() -> None:
    xpts = np.ones(15)
    a = pick_lineup(POS, xpts, IDS, FORMATION)
    b = pick_lineup(POS, xpts, IDS, FORMATION)
    assert a == b
    assert (IDS[a.captain], IDS[a.vice]) == (1, 3)


# --- xi_points: one sim per column, hand-made scenarios ---------------------------------------

# XI: GKP 1, DEF 3,4,5, MID 8,9,10,11, FWD 13,14,15 (3-4-3); bench: GKP 2, then 12 (MID), 6, 7 (DEF)
LINEUP = Lineup(
    xi=tuple(idx(p) for p in (1, 3, 4, 5, 8, 9, 10, 11, 13, 14, 15)),
    bench=tuple(idx(p) for p in (2, 12, 6, 7)),
    captain=idx(13),
    vice=idx(8),
)


def scenario(
    points: dict[int, float] | None = None,
    benched_out: set[int] = frozenset(),
    blank: set[int] = frozenset(),
) -> tuple[np.ndarray, np.ndarray]:
    """One sim: every player plays 90 and scores `points` (default 2); `blank` ids play 0."""
    pts = np.full((15, 1), 2.0)
    mins = np.full((15, 1), 90.0)
    for pid, value in (points or {}).items():
        pts[idx(pid), 0] = value
    for pid in set(blank) | set(benched_out):
        pts[idx(pid), 0] = 0.0
        mins[idx(pid), 0] = 0.0
    return pts, mins


def score(pts, mins, autosubs: bool = True) -> float:
    return float(xi_points(pts, mins, POS, LINEUP, FORMATION, autosubs=autosubs)[0])


def test_everyone_plays_captain_doubles() -> None:
    pts, mins = scenario({13: 9.0})
    # 10 starters x 2 + captain 9 x 2; bench ignored
    assert score(pts, mins) == 10 * 2 + 18


def test_vice_takes_the_armband_when_the_captain_does_not_play() -> None:
    pts, mins = scenario({8: 7.0, 2: 0.0}, blank={13})
    # captain 13 out; first outfield bench who played and keeps the formation is MID 12 (2 pts)
    # starters: 9 x 2 + vice 7 x 2 + sub 2
    assert score(pts, mins) == 9 * 2 + 14 + 2
    # no armband when neither plays
    pts, mins = scenario(blank={13, 8, 12, 6, 7})
    assert score(pts, mins) == 9 * 2


def test_autosub_takes_the_first_bench_player_who_played() -> None:
    pts, mins = scenario({12: 5.0, 6: 3.0, 7: 4.0}, blank={9})
    assert score(pts, mins) == 10 * 2 + 2 + 5  # MID 12 first on the bench
    pts, mins = scenario({12: 5.0, 6: 3.0, 7: 4.0}, blank={9, 12})
    assert score(pts, mins) == 10 * 2 + 2 + 3  # 12 did not play: DEF 6 next
    # two starters out use two different bench players, in order
    pts, mins = scenario({12: 5.0, 6: 3.0, 7: 4.0}, blank={9, 10})
    assert score(pts, mins) == 9 * 2 + 2 + 5 + 3


def test_def_sub_that_would_break_the_minimum_is_skipped() -> None:
    # 3 DEF start; DEF 3 out: MID 12 on the bench played but 2 DEF would be invalid -> DEF 6
    pts, mins = scenario({12: 5.0, 6: 3.0, 7: 4.0}, blank={3})
    assert score(pts, mins) == 10 * 2 + 2 + 3
    # no bench DEF played: no sub at all (MID 12 is still skipped)
    pts, mins = scenario({12: 5.0}, blank={3, 6, 7})
    assert score(pts, mins) == 10 * 2 + 2


def test_goalkeeper_only_replaced_by_goalkeeper() -> None:
    pts, mins = scenario({2: 6.0, 12: 5.0}, blank={1})
    assert score(pts, mins) == 10 * 2 + 2 + 6
    # bench GKP did not play: no outfielder goes in goal
    pts, mins = scenario({12: 5.0}, blank={1, 2})
    assert score(pts, mins) == 10 * 2 + 2
    # an outfield starter out with only the bench GKP having played: no sub
    pts, mins = scenario({2: 6.0}, blank={9, 12, 6, 7})
    assert score(pts, mins) == 10 * 2 + 2


def test_without_autosubs_nobody_comes_on() -> None:
    pts, mins = scenario({12: 5.0, 8: 7.0}, blank={9, 13})
    assert score(pts, mins, autosubs=False) == 8 * 2 + 14  # vice still takes the armband
    assert score(pts, mins) == score(pts, mins, autosubs=False) + 5 + 2  # MID 12, DEF 6


def test_xi_weights_hand_checked() -> None:
    mult = FORMATION.captain_multiplier
    # everyone plays: XI 1, bench 0, captain x multiplier
    _, mins = scenario()
    w = xi_weights(mins, POS, LINEUP, FORMATION)[:, 0]
    expected = np.zeros(15)
    expected[list(LINEUP.xi)] = 1.0
    expected[idx(13)] = mult
    assert w.tolist() == expected.tolist()
    # captain 13 and MID 9 out: MID 12 and DEF 6 come on, vice 8 takes the armband
    _, mins = scenario(blank={13, 9})
    w = xi_weights(mins, POS, LINEUP, FORMATION)[:, 0]
    assert w[idx(13)] == 0 and w[idx(9)] == 0
    assert w[idx(12)] == 1 and w[idx(6)] == 1 and w[idx(7)] == 0 and w[idx(2)] == 0
    assert w[idx(8)] == mult
    assert w.sum() == 10 + mult  # 11 on the pitch, one of them with the armband
    # without autosubs the starters keep their slot (0 minutes) and nobody comes on
    w0 = xi_weights(mins, POS, LINEUP, FORMATION, autosubs=False)[:, 0]
    assert w0[idx(12)] == 0 and w0[idx(6)] == 0 and w0[idx(9)] == 1
    # xi_points is the weighted sum
    pts, mins = scenario({8: 7.0, 12: 5.0}, blank={13, 9})
    w = xi_weights(mins, POS, LINEUP, FORMATION)
    assert score(pts, mins) == float((w * pts).sum())


def test_vectorised_columns_are_independent_scenarios() -> None:
    cases = [scenario({13: 9.0}), scenario({12: 5.0, 6: 3.0}, blank={3}), scenario(blank={1, 2})]
    pts = np.hstack([c[0] for c in cases])
    mins = np.hstack([c[1] for c in cases])
    together = xi_points(pts, mins, POS, LINEUP, FORMATION)
    alone = [score(*c) for c in cases]
    assert together.tolist() == alone


# --- simulate_squad / summarise_squad --------------------------------------------------------


def squad_frame() -> pl.DataFrame:
    return pl.DataFrame({"player_id": pl.Series(IDS, dtype=pl.Int32), "position": POS})


def player_sim(
    pid: int, gws: tuple[int, ...], points: np.ndarray, minutes: np.ndarray, bonus=None
) -> PlayerSim:
    return PlayerSim(pid, POS[idx(pid)], gws, points, minutes, events={}, bonus=bonus)


def test_double_gameweek_sums_fixtures_and_a_blank_player_is_subbed() -> None:
    n = 4
    rows, sims = [], []
    for pid in IDS:
        if pid == 15:
            continue  # FWD 15 has no fixture (blank): no projection, no sim
        double = pid == 14
        for _fixture in (1, 2) if double else (1,):
            rows.append({"player_id": pid, "gw": 13, "xpts": 6.0 if double else 1.0 + pid / 100})
        # FWD 14 scores 6 over his two fixtures
        pts = np.full((1, n), 6.0 if double else 1.0)
        sims.append(player_sim(pid, (13,), pts, np.full((1, n), 90.0)))
    xpts = pl.DataFrame(rows)
    result = simulate_squad(squad_frame(), xpts, sims, 13, 13, n, FORMATION)
    (gw,) = result.gws
    assert gw.xpts[idx(14)] == 12.0  # two fixture rows summed
    assert gw.player_ids[gw.lineup.captain] == 14
    # FWD 15 (xpts 0) is benched, so the XI plays: 10 x 1 + captain 6 x 2
    assert 15 not in gw.ids(gw.lineup.xi)
    assert gw.points.tolist() == [10 * 1 + 12.0] * n


def test_unsimulated_starter_counts_as_not_playing() -> None:
    n = 2
    xpts = pl.DataFrame(
        {"player_id": IDS, "gw": [13] * 15, "xpts": [float(15 - i) for i in range(15)]}
    )
    # every player simulated except GKP 1 (p_available 0 -> no sim): bench GKP 2 comes on
    sims = [
        player_sim(p, (13,), np.full((1, n), 2.0), np.full((1, n), 90.0)) for p in IDS if p != 1
    ]
    result = simulate_squad(squad_frame(), xpts, sims, 13, 13, n, FORMATION)
    (gw,) = result.gws
    assert gw.player_ids[gw.lineup.xi[0]] == 1
    assert gw.points.tolist() == [11 * 2 + 2.0] * n
    assert gw.points_no_autosubs.tolist() == [10 * 2 + 2.0] * n


def test_summary_rows_hist_and_horizon() -> None:
    n = 5
    xpts = pl.DataFrame({"player_id": IDS * 2, "gw": [13] * 15 + [14] * 15, "xpts": [1.0] * 30})
    base = np.array([0, 1, 2, 3, 4])  # whole event points
    bonus = np.array([0.0, 1.0, 2.0, 3.0, 4.0]) / 11  # fractional expected bonus
    sims = [
        player_sim(
            p,
            (13, 14),
            np.vstack([base + 1, base + 2]),
            np.full((2, n), 90.0),
            np.vstack([bonus, bonus]),
        )
        for p in IDS
    ]
    result = simulate_squad(squad_frame(), xpts, sims, 13, 14, n, FORMATION)
    sim_squad, sim_hist = summarise_squad(result, 42, n)
    assert sim_squad["gw_from"].to_list() == [13, 14, 13]
    assert sim_squad["gw_to"].to_list() == [13, 14, 14]
    assert set(sim_squad["plan_id"]) == {"hold"}
    for row in sim_squad.iter_rows(named=True):
        assert row["delta_vs_hold_mean"] is None and row["beats_hold_pct"] is None
        assert row["worse_than_hold_pct"] is None and row["hit_cost"] == 0
        assert row["net_after_hits_mean"] == row["xi_mean"]
    gw13 = result.gws[0]
    assert sim_squad["xi_mean"][0] == pytest.approx(gw13.points.mean() + gw13.bonus.mean())
    assert sim_squad["xi_mean"][0] == pytest.approx(gw13.mean)
    # quantiles from the XI event points only: 12 shares (11 + captain) of base + 1
    mult = FORMATION.captain_multiplier
    assert np.allclose(gw13.points, (10 + mult) * (base + 1))
    assert np.allclose(gw13.bonus, (10 + mult) * bonus)
    assert sim_squad["xi_p50"][0] == np.quantile(gw13.points, 0.5, method="inverted_cdf")
    assert sim_squad["xi_p50"][0] == (10 + mult) * 3
    horizon = sim_squad["xi_mean"][2]
    assert horizon == pytest.approx(sim_squad["xi_mean"][0] + sim_squad["xi_mean"][1])
    h13 = sim_hist.filter(pl.col("gw_from") == 13, pl.col("gw_to") == 13).sort("bin")
    assert h13["bin"].to_list() == ((10 + mult) * (base + 1)).astype(int).tolist()
    assert sim_squad["xi_p10"][2] <= sim_squad["xi_p50"][2] <= sim_squad["xi_p90"][2]
    assert set(sim_hist["subject_id"]) == {"42:hold"}
    assert set(sim_hist["basis"]) == {"xi"} and set(sim_hist["subject_type"]) == {"squad"}
    assert hist_totals_ok(sim_hist, n)
    assert (sim_hist["lo"] == sim_hist["bin"].cast(pl.Float64)).all()
    # a one-GW horizon has no horizon row
    one = simulate_squad(
        squad_frame(),
        xpts,
        [player_sim(p, (13,), s.points[:1], s.minutes[:1]) for p, s in zip(IDS, sims, strict=True)],
        13,
        13,
        n,
        FORMATION,
    )
    assert summarise_squad(one, 42, n)[0].height == 1


def test_xi_mean_includes_expected_bonus_with_the_captains_multiplied() -> None:
    n = 3
    mult = FORMATION.captain_multiplier
    xpts = pl.DataFrame(
        {
            "player_id": IDS,
            "gw": [13] * 15,
            "xpts": [30.0 if pid == 13 else float(20 - pid) for pid in IDS],
        }
    )
    # everyone plays 90 and scores 2 event points; expected bonus = player id / 10
    sims = [
        player_sim(p, (13,), np.full((1, n), 2), np.full((1, n), 90.0), np.full((1, n), p / 10))
        for p in IDS
    ]
    result = simulate_squad(squad_frame(), xpts, sims, 13, 13, n, FORMATION)
    (gw,) = result.gws
    xi_ids = gw.ids(gw.lineup.xi)
    captain = gw.player_ids[gw.lineup.captain]
    # 5-4-1: GKP 1, DEF 3-7, MID 8-11, FWD 13 (captain); bench GKP 2, MID 12, FWD 14, 15
    assert sorted(xi_ids) == [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13] and captain == 13
    exp_bonus = sum(p / 10 for p in xi_ids) + (mult - 1) * captain / 10
    assert gw.bonus == pytest.approx(np.full(n, exp_bonus))
    assert gw.points.tolist() == [(10 + mult) * 2] * n  # whole event points, no bonus
    sim_squad, sim_hist = summarise_squad(result, 42, n)
    assert sim_squad["xi_mean"][0] == pytest.approx((10 + mult) * 2 + exp_bonus)
    assert sim_squad["xi_p10"][0] == sim_squad["xi_p90"][0] == (10 + mult) * 2
    assert sim_hist["bin"].to_list() == [int((10 + mult) * 2)]

    # captain out: the vice's bonus is multiplied, the sub's bonus counts
    sims = [
        player_sim(
            p,
            (13,),
            np.full((1, n), 0 if p == captain else 2),
            np.full((1, n), 0.0 if p == captain else 90.0),
            np.full((1, n), 0.0 if p == captain else p / 10),
        )
        for p in IDS
    ]
    (gw,) = simulate_squad(squad_frame(), xpts, sims, 13, 13, n, FORMATION).gws
    vice = gw.player_ids[gw.lineup.vice]
    sub = 14  # MID 12 would leave no FWD, so the first valid bench player is FWD 14
    assert vice == 1 and gw.ids(gw.lineup.bench) == [2, 12, 14, 15]
    exp_bonus = sum(p / 10 for p in xi_ids if p != captain) + sub / 10 + (mult - 1) * vice / 10
    assert gw.bonus == pytest.approx(np.full(n, exp_bonus))
    assert gw.mean == pytest.approx((10 + mult) * 2 + exp_bonus)
    assert gw.mean_no_autosubs == pytest.approx((9 + mult) * 2 + exp_bonus - sub / 10)


def test_simulate_squad_rejects_outsiders() -> None:
    sims = [player_sim(1, (13,), np.zeros((1, 2)), np.zeros((1, 2)))]
    bad = PlayerSim(99, "MID", (13,), np.zeros((1, 2)), np.zeros((1, 2)), {})
    xpts = pl.DataFrame({"player_id": [1], "gw": [13], "xpts": [1.0]})
    with pytest.raises(ValueError, match="not in the squad"):
        simulate_squad(squad_frame(), xpts, [*sims, bad], 13, 13, 2, FORMATION)
    with pytest.raises(ValueError, match="sims"):
        simulate_squad(squad_frame(), xpts, sims, 13, 13, 3, FORMATION)
