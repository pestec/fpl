"""Beam-search baseline (`optimise/beam.py`, task T10a): the old method vs the transfer IP.

Same synthetic markets as `test_transfers.py` (owned squad ids 1-15, candidates from 101), and
the IP's own §3 invariant checker runs on every beam result. Hand-checkable cases run both
methods and expect the same `p1`; seeded random markets check beam <= IP (the gate's claim);
one slow test times the beam on ~700 players x 6 GWs against the IP.
"""

from __future__ import annotations

import time

import numpy as np
import polars as pl
import pytest

from fpl_intel.optimise._constraints import OptimiseError
from fpl_intel.optimise.beam import (
    BEAM,
    BeamSettings,
    beam_plans,
    compare,
    xi_values,
)
from fpl_intel.optimise.lineup import best_lineup
from fpl_intel.optimise.transfers import plan_transfers
from tests.optimise.test_transfers import (
    HIT,
    PARAMS,
    POS15,
    RULES,
    SR,
    base_rows,
    check_invariants,
    entry,
    p1_moves,
    params,
    path_ids,
    plan_rows,
    prices_df,
    random_world,
    squad_df,
    xp_df,
)

TOL = 1e-6  # beam objective <= IP objective + TOL (task T10a)


def run_both(cands=(), xp_rows=None, gws=(1,), bank=0, ft=1, clubs=None, sell=None,
             owned_cost=None, **opt):  # fmt: skip
    """IP and beam on the same inputs (`p1` only unless `top_paths` is given); both pass the §3
    invariants. Returns (ip, beam)."""
    squad, prices = squad_df(clubs, sell), prices_df(list(cands), owned_cost)
    es, p = entry(bank, ft), params(**({"top_paths": 1} | opt))
    xp = xp_df(xp_rows if xp_rows is not None else base_rows(gws))
    ip = plan_transfers(squad, es, xp, prices, list(gws), RULES, p)
    beam = beam_plans(squad, es, xp, prices, list(gws), RULES, p)
    for res in (ip, beam):
        check_invariants(res, squad, prices, es, gws, p)
    return ip, beam


def obj(res, plan_id: str = "p1") -> float:
    return plan_rows(res, plan_id)["objective"][0]


def assert_same_p1(ip, beam) -> None:
    assert obj(beam) == pytest.approx(obj(ip), abs=TOL)
    assert (
        beam.plan_moves.filter(pl.col("plan_id") == "p1")
        .drop("plan_id")
        .equals(ip.plan_moves.filter(pl.col("plan_id") == "p1").drop("plan_id"))
    )


# ---------------------------------------------------------------- XI evaluation


def segments() -> list[tuple[int, int, int]]:
    out, start = [], 0
    for code, quota in enumerate(SR.positions.values()):
        out.append((code, start, start + quota))
        start += quota
    return out


@pytest.mark.parametrize("bench_weight", [0.0, 0.3])
def test_xi_values_match_best_lineup(bench_weight):
    """The beam's greedy XI + captain value equals `best_lineup`'s IP on random squads."""
    rng = np.random.default_rng(42)
    ids = list(range(1, 16))
    squad = pl.DataFrame({"player_id": ids, "position": POS15},
                         schema={"player_id": pl.Int32, "position": pl.Utf8})  # fmt: skip
    x = np.round(rng.gamma(1.5, 2.0, size=(6, 15)), 3)
    x[0, 7:12] = [9.0, 8.0, 7.0, 6.0, 5.0]  # five strong MIDs: 3-5-2 or 4-5-1
    x[1, 2:7] = 0.0  # zero DEFs: the minimum 3 still start
    got = xi_values(x, segments(), SR, bench_weight)
    for row in range(x.shape[0]):
        rows = [(i, 1, float(x[row, i - 1])) for i in ids]
        lu = best_lineup(squad, xp_df(rows), 1, RULES, PARAMS)
        xi = lu.filter(pl.col("role") == "xi")
        want = (
            xi["xpts"].sum()
            + (SR.captain_multiplier - 1) * xi.filter(pl.col("is_captain"))["xpts"].sum()
            + bench_weight * lu.filter(pl.col("role") == "bench")["xpts"].sum()
        )
        assert got[row] == pytest.approx(want, abs=1e-9)


# ---------------------------------------------------------------- beam = IP, hand-checkable


def test_one_obvious_transfer_beam_equals_ip():
    """MID 101 (9.0 every GW, £5.0m) for bench MID 12 (1.0); the four starting MIDs score 4.5,
    so selling one of them instead costs 0.5 (selling 12 only benches FWD 14, 4.0). Decoys:
    MID 102 scores more but costs £20.0m (unaffordable), DEF 103 never beats a starter. Both
    methods buy 101 for 12 in GW1, then bank. Per GW: GK 4 + DEF 4 x 4 + MID 4.5 x 4 + 101 9
    + FWD 13 6 + captain 9 = 62, so 186 over 3 GWs (hold: 54 per GW)."""
    cands = [(101, "MID", 30, 50), (102, "MID", 31, 200), (103, "DEF", 32, 50)]
    gws = (1, 2, 3)
    over = {(i, g): 4.5 for i in (8, 9, 10, 11) for g in gws}
    rows = base_rows(gws, over) + [(c, g, x) for g in gws for c, x in ((101, 9.0), (102, 15.0),
                                                                          (103, 2.0))]  # fmt: skip
    ip, beam = run_both(cands=cands, xp_rows=rows, gws=gws)
    assert_same_p1(ip, beam)
    assert p1_moves(beam, 1) == ([101], [12]) and p1_moves(beam, 2) == ([], [])
    assert obj(beam) == pytest.approx(186.0) and obj(beam, "hold") == pytest.approx(162.0)
    assert plan_rows(beam, "p1")["solver_status"].to_list() == [BEAM] * 3
    assert plan_rows(beam, "p1")["solver_gap"].to_list() == [None] * 3


def test_hold_banks_free_transfers_to_the_cap():
    _, beam = run_both(gws=tuple(range(1, 7)))
    rows = plan_rows(beam, "p1")
    assert rows["ft_before"].to_list() == [1, 2, 3, 4, 5, 5]
    assert rows["ft_after"].to_list() == [2, 3, 4, 5, 5, 5]
    assert beam.plan_moves.height == 0 and obj(beam) == pytest.approx(obj(beam, "hold"))


@pytest.mark.parametrize(("gain", "n_expected"), [(3.9, 1), (4.0, 1), (4.1, 2)])
def test_hit_taken_only_when_gain_exceeds_hit_cost(gain, n_expected):
    # as the IP test: a free MID upgrade (+8) and a FWD upgrade of `gain` that needs a -4 hit
    cands = [(101, "MID", 30, 50), (102, "FWD", 31, 50)]
    rows = base_rows([1]) + [(101, 1, 9.0), (102, 1, 4.0 + gain)]
    ip, beam = run_both(cands=cands, xp_rows=rows)
    assert_same_p1(ip, beam)
    r = plan_rows(beam, "p1").row(0, named=True)
    assert r["n_transfers"] == n_expected and r["hit_cost"] == HIT * (n_expected - 1)


@pytest.mark.parametrize("max_tr", [0, 1, 2])
def test_max_transfers_per_gw_bounds_the_beam(max_tr):
    cands = [(101, "MID", 30, 50), (102, "FWD", 31, 50), (103, "DEF", 32, 50)]
    rows = base_rows([1]) + [(101, 1, 20.0), (102, 1, 20.0), (103, 1, 20.0)]
    ip, beam = run_both(cands=cands, xp_rows=rows, ft=3, max_transfers_per_gw=max_tr)
    assert plan_rows(beam, "p1")["n_transfers"].to_list() == [max_tr]
    assert obj(beam) == pytest.approx(obj(ip), abs=TOL)


def test_budget_binds_only_because_sell_price_is_below_now_cost():
    # MID 12: now_cost 60, sell price 55; MID 101 costs 58
    cands, rows = [(101, "MID", 30, 58)], base_rows([1]) + [(101, 1, 10.0)]
    kw = {"cands": cands, "xp_rows": rows, "sell": {12: 55}, "owned_cost": {12: 60}}
    ip, beam = run_both(bank=2, **kw)  # 55 + 2 < 58
    assert p1_moves(beam) == ([], []) and obj(beam) == pytest.approx(obj(ip), abs=TOL)
    ip, beam = run_both(bank=3, **kw)  # exactly affordable
    assert_same_p1(ip, beam)
    assert p1_moves(beam) == ([101], [12]) and plan_rows(beam, "p1")["bank_after"][0] == 0


def test_player_bought_in_plan_sells_at_price_paid():
    cands = [(101, "MID", 30, 70), (102, "MID", 31, 70)]
    rows = base_rows([1, 2]) + [(101, 1, 12.0), (101, 2, 0.0), (102, 2, 12.0)]
    ip, beam = run_both(cands=cands, xp_rows=rows, gws=(1, 2), bank=20)
    assert_same_p1(ip, beam)
    assert p1_moves(beam, 1) == ([101], [12]) and p1_moves(beam, 2) == ([102], [101])


@pytest.mark.parametrize(("club", "expected_out"), [(20, {3, 4, 5}), (21, {7})])
def test_fourth_player_from_one_club_is_rejected(club, expected_out):
    clubs = {3: 20, 4: 20, 5: 20}
    rows = base_rows([1], {(i, 1): 8.0 for i in (3, 4, 5)}) + [(101, 1, 10.0)]
    ip, beam = run_both(cands=[(101, "DEF", club, 50)], xp_rows=rows, clubs=clubs)
    ins, outs = p1_moves(beam)
    assert ins == [101] and len(outs) == 1 and outs[0] in expected_out
    assert obj(beam) == pytest.approx(obj(ip), abs=TOL)


def test_double_transfer_into_one_club_counts_both_buys():
    # DEF 3 and 4 are club 20; two DEFs of club 20 (101, 102) score 10. Buying both for bench
    # DEF 7 and a 4.0 DEF would make four from club 20, so one of them must replace 3 or 4.
    clubs = {3: 20, 4: 20}
    rows = base_rows([1]) + [(101, 1, 10.0), (102, 1, 10.0)]
    ip, beam = run_both(cands=[(101, "DEF", 20, 50), (102, "DEF", 20, 50)], xp_rows=rows,
                        clubs=clubs, ft=2)  # fmt: skip
    ins, outs = p1_moves(beam)
    assert ins == [101, 102] and len(set(outs) & {3, 4}) >= 1
    assert obj(beam) == pytest.approx(obj(ip), abs=TOL)


def test_hand_solved_bank_then_double_free_transfer():
    """As the IP test: roll in GW1, two free transfers in GW2; p1 116, hold 106."""
    over = {(12, 1): 5.0, (15, 1): 5.0, (12, 2): 0.0, (15, 2): 0.0}
    rows = base_rows([1, 2], over) + [(101, 1, 0.0), (102, 1, 0.0), (101, 2, 8.0), (102, 2, 8.0)]
    ip, beam = run_both(cands=[(101, "MID", 30, 50), (102, "FWD", 31, 50)], xp_rows=rows,
                        gws=(1, 2))  # fmt: skip
    assert_same_p1(ip, beam)
    assert obj(beam) == pytest.approx(116.0) and obj(beam, "hold") == pytest.approx(106.0)
    assert plan_rows(beam, "p1")["free_used"].to_list() == [0, 2]


def test_objective_terms_follow_params():
    """gw_decay, bench_weight and ft_value enter the beam's objective as the IP's."""
    _, beam = run_both(gws=(1, 2), gw_decay=0.5, bench_weight=0.25)
    assert obj(beam) == pytest.approx(53.0 * 1.5)
    rows = base_rows([1]) + [(101, 1, 4.5)]  # a 0.5-point upgrade
    ip, beam = run_both(cands=[(101, "MID", 30, 50)], xp_rows=rows, ft_value=1.0)
    assert p1_moves(beam) == ([], []) and obj(beam) == pytest.approx(54.0)
    assert_same_p1(ip, beam)


def test_owned_player_sold_is_not_bought_back_and_hold_is_protected():
    """MID 12 blanks in GW1 (0) and scores 20 in GW2; MID 101 scores 5 in GW1, 0 in GW2.
    GW1: 101 for any MID makes 53 (hold 52); GW2 with 12 in the squad makes 82 (52 without).
    beam_width 1 keeps one GW1 child: of the tied 53s it takes 'sell 12' (the IP's tie-break
    order: owned players with higher ids go first), and 12 cannot be bought back in GW2
    (that would make 53 + 82 = 135), so the path ends at 53 + 52 = 105. The protected all-hold
    path (52 + 82 = 134), carried as an extra parent, is the beam's p1 (without it the beam
    would end at 105, below hold). The IP finds 135 (101 for a 4.0 MID, keep 12): a
    hand-checkable case where the myopic beam loses to the IP."""
    over = {(12, 1): 0.0, (12, 2): 20.0}
    rows = base_rows([1, 2], over) + [(101, 1, 5.0), (101, 2, 0.0)]
    beam_cfg = {"beam_width": 1, "candidates_per_position": 10}
    ip, beam = run_both(cands=[(101, "MID", 30, 50)], xp_rows=rows, gws=(1, 2), beam=beam_cfg)
    ins = beam.plan_moves.filter(pl.col("direction") == "in")["player_id"].to_list()
    assert 12 not in ins
    assert p1_moves(beam, 1) == ([], []) and p1_moves(beam, 2) == ([], [])
    assert obj(beam) == pytest.approx(134.0) and obj(beam, "hold") == pytest.approx(134.0)
    assert path_ids(beam) == ["p1"]  # the myopic path (105) fell out of the width-1 beam
    assert obj(ip) == pytest.approx(135.0)
    ip_in, ip_out = p1_moves(ip, 1)
    assert ip_in == [101] and ip_out[0] in {8, 9, 10, 11}


# ---------------------------------------------------------------- seeded markets: beam <= IP


@pytest.mark.parametrize(
    ("seed", "opt"),
    [
        (11, {}),
        (12, {}),
        (13, {"gw_decay": 0.9, "bench_weight": 0.1}),
        (14, {"ft_value": 1.5}),
    ],
)
def test_beam_never_beats_the_ip_on_seeded_markets(seed, opt):
    gws = [1, 2, 3]
    cands, rows, sell = random_world(seed, {"GKP": 6, "DEF": 15, "MID": 15, "FWD": 10}, gws)
    squad, prices, es = squad_df(sell=sell), prices_df(cands), entry(15, 2)
    p = params(top_paths=1, **opt)
    res = compare(squad, es, xp_df(rows), prices, gws, RULES, p)
    for key in ("ip", "beam"):
        check_invariants(res[key], squad, prices, es, gws, p)
    assert res["beam_objective"] <= res["ip_objective"] + TOL
    assert res["difference"] == pytest.approx(res["ip_objective"] - res["beam_objective"])
    assert res["ip_objective"] == obj(res["ip"]) and res["beam_objective"] == obj(res["beam"])
    assert res["same_moves"] == (res["ip_moves"] == res["beam_moves"])
    assert set(res["beam_moves"]) == {"in", "out"}


def test_deterministic_and_input_order_free():
    gws = [1, 2, 3]
    cands, rows, sell = random_world(21, {"GKP": 5, "DEF": 12, "MID": 12, "FWD": 8}, gws)
    squad, prices, xp = squad_df(sell=sell), prices_df(cands), xp_df(rows)
    p = params()
    a = beam_plans(squad, entry(12, 1), xp, prices, gws, RULES, p)
    b = beam_plans(squad, entry(12, 1), xp, prices, gws, RULES, p)
    rng = np.random.default_rng(3)
    shuffle = lambda df: df[rng.permutation(df.height).tolist()]  # noqa: E731
    c = beam_plans(shuffle(squad), entry(12, 1), shuffle(xp), shuffle(prices), gws[::-1],
                   RULES, p)  # fmt: skip
    check_invariants(a, squad, prices, entry(12, 1), gws, p)
    for other in (b, c):
        assert a.plans.equals(other.plans)
        assert a.plan_moves.equals(other.plan_moves)
        assert a.lineup.equals(other.lineup)


# ---------------------------------------------------------------- inputs and params


def test_beam_settings_read_from_params():
    s = BeamSettings.from_params(PARAMS)
    beam = PARAMS["optimise"]["beam"]
    assert (s.beam_width, s.candidates_per_position) == (
        beam["beam_width"],
        beam["candidates_per_position"],
    )
    with pytest.raises(ValueError, match="optimise.beam"):
        BeamSettings.from_params(params(beam={"beam_width": 0, "candidates_per_position": 5}))
    bare = params()
    del bare["optimise"]["beam"]
    with pytest.raises(KeyError):
        BeamSettings.from_params(bare)


def test_owned_squad_over_the_club_cap_raises():
    squad, prices = squad_df({3: 20, 4: 20, 5: 20, 6: 20}), prices_df([])
    with pytest.raises(OptimiseError):
        beam_plans(squad, entry(), xp_df(base_rows([1])), prices, [1], RULES, params())


@pytest.mark.parametrize(
    ("es", "match"),
    [(entry(ft=0), "free_transfers"), (entry(bank=-1), "bank"),
     (pl.DataFrame({"bank": [0, 0], "free_transfers": [1, 1]}), "one row")],
)  # fmt: skip
def test_bad_entry_state_raises(es, match):
    with pytest.raises(ValueError, match=match):
        beam_plans(squad_df(), es, xp_df(base_rows([1])), prices_df([]), [1], RULES, params())


# ---------------------------------------------------------------- full market (slow)


@pytest.mark.slow
def test_full_market_700_players_six_gws():
    gws = list(range(1, 7))
    cands, rows, sell = random_world(5, {"GKP": 80, "DEF": 245, "MID": 245, "FWD": 115}, gws)
    squad, prices, es, xp = squad_df(sell=sell), prices_df(cands), entry(10, 1), xp_df(rows)
    p = params()
    t0 = time.perf_counter()
    beam = beam_plans(squad, es, xp, prices, gws, RULES, p)
    elapsed = time.perf_counter() - t0
    check_invariants(beam, squad, prices, es, gws, p)
    res = compare(squad, es, xp, prices, gws, RULES, p)
    print(
        f"700 players, 6 GWs: beam_plans {elapsed:.2f} s; compare: IP {res['ip_objective']:.3f}"
        f" ({res['ip_seconds']:.1f} s), beam {res['beam_objective']:.3f}"
        f" ({res['beam_seconds']:.2f} s), difference {res['difference']:.3f}"
    )
    assert res["beam_objective"] <= res["ip_objective"] + TOL
    assert elapsed < float(PARAMS["optimise"]["time_limit_s"])
