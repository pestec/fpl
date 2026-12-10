"""Multi-week transfer IP (`optimise/transfers.py`, contract gold-phase3 §1, §3 v0.3/v0.4).

Offline, small synthetic markets with hand-checkable answers; one slow test times the top-5
paths of a ~700-player, 6-GW plan on the whole market. `check_invariants` runs on every result
and checks every §3 invariant for every plan (hold, p1..pK) plus the T3b cut rules.
Owned squad: ids 1-2 GKP, 3-7 DEF, 8-12 MID, 13-15 FWD; candidates have ids >= 101.
"""

from __future__ import annotations

import copy
import time

import numpy as np
import polars as pl
import pytest

from fpl_intel.models.config import load_params, load_rules
from fpl_intel.optimise._constraints import TIE_BREAK, OptimiseError, SquadRules
from fpl_intel.optimise.transfers import (
    DEFAULT_TOP_PATHS,
    MAX_PERTURBATION,
    TransferPlans,
    _Path,
    _players,
    _solve_paths,
    _tie_ranks,
    plan_transfers,
    tie_break_step,
    top_paths,
)
from fpl_intel.transform.gold.schemas import LINEUP, PLAN_MOVES, PLANS

RULES = load_rules()
PARAMS = load_params()
SR = SquadRules.from_rules(RULES)
HIT = int(RULES["transfers"]["hit_cost"])
CAP_FT = int(RULES["transfers"]["max_banked_free"])
POS15 = ["GKP"] * 2 + ["DEF"] * 5 + ["MID"] * 5 + ["FWD"] * 3
# Owned xpts per GW: bench = 2, 7, 12, 15 (1.0); XI 4-4-2 with captain 13 (6.0).
BASE_XP = {1: 4, 2: 1, 3: 4, 4: 4, 5: 4, 6: 4, 7: 1, 8: 4, 9: 4, 10: 4, 11: 4, 12: 1}
BASE_XP |= {13: 6, 14: 4, 15: 1}
# T3b columns on `plans`, pending in the gold schema (proposed contract change, see the report)
HORIZON_COLS = {"horizon_net_xpts", "horizon_hits"}


def params(**opt) -> dict:
    p = copy.deepcopy(PARAMS)
    p["optimise"].update(opt)
    return p


def squad_df(clubs: dict[int, int] | None = None, sell: dict[int, int] | None = None):
    ids = list(range(1, 16))
    return pl.DataFrame(
        {
            "player_id": ids,
            "position": POS15,
            "club_id": [(clubs or {}).get(i, i) for i in ids],
            "sell_price": [(sell or {}).get(i, 50) for i in ids],
        },
        schema={"player_id": pl.Int32, "position": pl.Utf8, "club_id": pl.Int32,
                "sell_price": pl.Int32},
    )  # fmt: skip


def prices_df(cands: list[tuple[int, str, int, int]], owned_cost: dict[int, int] | None = None):
    """Candidates (player_id, position, club_id, now_cost) plus the owned players."""
    sq = squad_df()
    rows = [
        (int(p), str(pos), int(c), (owned_cost or {}).get(int(p), 50))
        for p, pos, c in sq.select("player_id", "position", "club_id").rows()
    ] + list(cands)
    return pl.DataFrame(
        rows,
        schema={"player_id": pl.Int32, "position": pl.Utf8, "club_id": pl.Int32,
                "now_cost": pl.Int32},
        orient="row",
    )  # fmt: skip


def xp_df(rows: list[tuple[int, int, float]]) -> pl.DataFrame:
    return pl.DataFrame(
        rows, schema={"player_id": pl.Int32, "gw": pl.Int32, "xpts": pl.Float64}, orient="row"
    )


def base_rows(gws, override: dict[tuple[int, int], float] | None = None):
    out = []
    for g in gws:
        for pid, x in BASE_XP.items():
            out.append((pid, g, (override or {}).get((pid, g), float(x))))
    return out


def entry(bank: int = 0, ft: int = 1) -> pl.DataFrame:
    return pl.DataFrame({"bank": [bank], "free_transfers": [ft]})


def p1_moves(res: TransferPlans, gw: int | None = None) -> tuple[list[int], list[int]]:
    m = res.plan_moves.filter(pl.col("plan_id") == "p1")
    if gw is not None:
        m = m.filter(pl.col("gw") == gw)
    return (
        sorted(m.filter(pl.col("direction") == "in")["player_id"].to_list()),
        sorted(m.filter(pl.col("direction") == "out")["player_id"].to_list()),
    )


def plan_rows(res: TransferPlans, plan_id: str) -> pl.DataFrame:
    return res.plans.filter(pl.col("plan_id") == plan_id).sort("gw")


def path_ids(res: TransferPlans) -> list[str]:
    """p1..pK in rank order (hold excluded)."""
    ranked = res.plans.filter(pl.col("plan_id") != "hold").unique("plan_id").sort("plan_rank")
    return ranked["plan_id"].to_list()


def first_gw_set(res: TransferPlans, plan_id: str) -> frozenset[tuple[str, int]]:
    """The plan's GW+1 (first horizon GW) transfer set as (direction, player_id)."""
    g0 = int(res.plans["gw"].min())
    m = res.plan_moves.filter((pl.col("plan_id") == plan_id) & (pl.col("gw") == g0))
    return frozenset(m.select("direction", "player_id").rows())


def objectives(res: TransferPlans) -> list[float]:
    return [plan_rows(res, p)["objective"][0] for p in path_ids(res)]


def check_invariants(res, squad, prices, es, gws, opt_params) -> None:
    """Every contract §3 invariant for every plan and GW."""
    cols = {c.name for c in PLANS.cols} | HORIZON_COLS
    assert set(res.plans.columns) >= HORIZON_COLS
    assert set(res.plans.columns) <= cols and set(res.plan_moves.columns) <= {
        c.name for c in PLAN_MOVES.cols
    }
    assert set(res.lineup.columns) <= {c.name for c in LINEUP.cols}
    assert res.plan_moves.filter(pl.col("plan_id") == "hold").height == 0
    clubs = dict(zip(prices["player_id"], prices["club_id"], strict=True))
    clubs |= dict(zip(squad["player_id"], squad["club_id"], strict=True))
    pos = dict(zip(prices["player_id"], prices["position"], strict=True))
    pos |= dict(zip(squad["player_id"], squad["position"], strict=True))
    owned_sell = dict(zip(squad["player_id"], squad["sell_price"], strict=True))
    cost = dict(zip(prices["player_id"], prices["now_cost"], strict=True))
    tr_max = int(opt_params["optimise"]["max_transfers_per_gw"])
    for plan_id in res.plans["plan_id"].unique().sort():
        rows = plan_rows(res, plan_id)
        assert rows["gw"].to_list() == sorted(gws)
        assert rows["objective"].n_unique() == 1
        held = set(squad["player_id"].to_list())
        bank, ft, paid_price = int(es["bank"][0]), int(es["free_transfers"][0]), {}
        for r in rows.iter_rows(named=True):
            g = r["gw"]
            m = res.plan_moves.filter((pl.col("plan_id") == plan_id) & (pl.col("gw") == g))
            ins = m.filter(pl.col("direction") == "in")
            outs = m.filter(pl.col("direction") == "out")
            assert not set(ins["player_id"]) & set(outs["player_id"])
            assert sorted(ins["position"]) == sorted(outs["position"])
            assert set(outs["player_id"]) <= held and not set(ins["player_id"]) & held
            for pid, price in outs.select("player_id", "price").rows():
                expect = paid_price.pop(pid) if pid in paid_price else owned_sell[pid]
                assert price == expect
                bank += price
            for pid, price in ins.select("player_id", "price").rows():
                assert price == cost[pid]
                paid_price[pid] = price
                bank -= price
            held = (held - set(outs["player_id"])) | set(ins["player_id"])
            lu = res.lineup.filter((pl.col("plan_id") == plan_id) & (pl.col("gw") == g))
            assert set(lu["player_id"]) == held and len(held) == SR.size
            assert {p: sum(pos[i] == p for i in held) for p in SR.positions} == dict(SR.positions)
            assert max(sum(clubs[i] == c for i in held) for c in {clubs[i] for i in held}) <= (
                SR.max_per_club
            )
            n = ins.height
            assert n <= tr_max and r["n_transfers"] == n
            free = min(n, ft)
            assert (r["ft_before"], r["free_used"], r["paid_transfers"]) == (ft, free, n - free)
            ft = min(CAP_FT, ft - free + 1)
            assert r["ft_after"] == ft and 1 <= ft <= CAP_FT
            assert r["hit_cost"] == HIT * (n - free)
            assert r["bank_after"] == bank and bank >= 0
            xi = lu.filter(pl.col("role") == "xi")
            capt = xi.filter(pl.col("is_captain"))["xpts"].sum()
            want = xi["xpts"].sum() + (SR.captain_multiplier - 1) * capt
            assert r["xi_xpts"] == pytest.approx(want)
            assert r["net_xpts"] == pytest.approx(r["xi_xpts"] - r["hit_cost"])
        assert rows["horizon_net_xpts"].to_list() == pytest.approx(
            [rows["net_xpts"].sum()] * rows.height
        )
        assert rows["horizon_hits"].to_list() == [rows["hit_cost"].sum()] * rows.height
        assert rows["plan_rank"].n_unique() == 1
    hold_obj = plan_rows(res, "hold")["objective"][0]
    assert plan_rows(res, "p1")["objective"][0] >= hold_obj - MAX_PERTURBATION
    # T3b cuts: ranks 1..K, p_k's GW+1 set differs from every earlier plan's, objectives
    # non-increasing (up to the tie-break perturbation), at most top_paths plans
    ids = path_ids(res)
    assert ids == [f"p{k}" for k in range(1, len(ids) + 1)]
    assert 1 <= len(ids) <= top_paths(opt_params["optimise"])
    for k, pid in enumerate(ids):
        assert plan_rows(res, pid)["plan_rank"][0] == k + 1
        assert all(first_gw_set(res, pid) != first_gw_set(res, q) for q in ids[:k])
    objs = objectives(res)
    assert all(a >= b - MAX_PERTURBATION for a, b in zip(objs, objs[1:], strict=False))


def run(cands=(), xp_rows=None, gws=(1,), bank=0, ft=1, clubs=None, sell=None, owned_cost=None,
        **opt):  # fmt: skip
    squad, prices = squad_df(clubs, sell), prices_df(list(cands), owned_cost)
    es, p = entry(bank, ft), params(**opt)
    xp = xp_df(xp_rows if xp_rows is not None else base_rows(gws))
    res = plan_transfers(squad, es, xp, prices, list(gws), RULES, p)
    check_invariants(res, squad, prices, es, gws, p)
    return res


# ---------------------------------------------------------------- hold and FT banking


def test_hold_banks_free_transfers_to_the_cap_over_six_gws():
    gws = list(range(1, 7))
    res = run(gws=gws)  # no candidates: nothing to buy
    for plan_id in ("hold", "p1"):
        rows = plan_rows(res, plan_id)
        assert rows["ft_before"].to_list() == [1, 2, 3, 4, 5, 5]
        assert rows["ft_after"].to_list() == [2, 3, 4, 5, 5, 5]
        assert rows["n_transfers"].sum() == 0 and rows["hit_cost"].sum() == 0
    assert res.plan_moves.height == 0
    assert plan_rows(res, "hold")["plan_rank"].to_list() == [0] * 6
    assert plan_rows(res, "p1")["plan_rank"].to_list() == [1] * 6
    # hold xi: GK 4 + 4-4-2 (13: 6, nine 4.0) + captain 6 = 52 per GW
    assert plan_rows(res, "hold")["xi_xpts"].to_list() == pytest.approx([52.0] * 6)


def test_hold_has_zero_moves_even_when_upgrades_exist():
    res = run(cands=[(101, "MID", 30, 50)], xp_rows=base_rows([1]) + [(101, 1, 12.0)])
    assert res.plan_moves.filter(pl.col("plan_id") == "hold").height == 0
    assert plan_rows(res, "hold")["n_transfers"].to_list() == [0]
    assert p1_moves(res) == ([101], [12])


def test_ft_value_rewards_banking_at_horizon_end():
    # a 0.5-point upgrade: taken with ft_value 0, banked when a spare FT is worth more
    rows = base_rows([1]) + [(101, 1, 4.5)]
    assert p1_moves(run(cands=[(101, "MID", 30, 50)], xp_rows=rows)) == ([101], [12])
    banked = run(cands=[(101, "MID", 30, 50)], xp_rows=rows, ft_value=1.0)
    assert p1_moves(banked) == ([], [])
    assert plan_rows(banked, "p1")["objective"][0] == pytest.approx(52.0 + 2.0)


# ---------------------------------------------------------------- budget and club cap


def test_budget_binds_only_because_sell_price_is_below_now_cost():
    # MID 12: now_cost 60 but sell price 55 (bought at 50, +1.0 rise, half kept).
    cands, rows = [(101, "MID", 30, 58)], base_rows([1]) + [(101, 1, 10.0)]
    kw = {"cands": cands, "xp_rows": rows, "sell": {12: 55}, "owned_cost": {12: 60}}
    assert p1_moves(run(bank=2, **kw)) == ([], [])  # 55 + 2 < 58 (60 + 2 would do)
    res = run(bank=3, **kw)  # 55 + 3 = 58: exactly affordable
    assert p1_moves(res) == ([101], [12])
    assert plan_rows(res, "p1")["bank_after"].to_list() == [0]
    out = res.plan_moves.filter((pl.col("plan_id") == "p1") & (pl.col("direction") == "out"))
    assert out["price"].to_list() == [55]


def test_player_bought_in_plan_sells_at_price_paid():
    # 101 is good in GW1 only, 102 in GW2 only: buy 101 (cost 70) then swap him for 102
    cands = [(101, "MID", 30, 70), (102, "MID", 31, 70)]
    rows = base_rows([1, 2]) + [(101, 1, 12.0), (101, 2, 0.0), (102, 2, 12.0)]
    res = run(cands=cands, xp_rows=rows, gws=(1, 2), bank=20)
    assert p1_moves(res, 1) == ([101], [12]) and p1_moves(res, 2) == ([102], [101])
    p1m = res.plan_moves.filter(pl.col("plan_id") == "p1")
    out2 = p1m.filter((pl.col("gw") == 2) & (pl.col("direction") == "out"))
    assert out2["price"].to_list() == [70]
    assert plan_rows(res, "p1")["bank_after"].to_list() == [0, 0]


@pytest.mark.parametrize(("club", "expected_out"), [(20, {3, 4, 5}), (21, {7})])
def test_fourth_player_from_one_club_is_rejected(club, expected_out):
    # DEF 3, 4, 5 are club 20 and score 8; DEF 101 scores 10. Selling bench DEF 7 for him
    # is best unless he is club 20 (a 4th): then he can only replace one of 3/4/5.
    clubs = {3: 20, 4: 20, 5: 20}
    over = {(i, 1): 8.0 for i in (3, 4, 5)}
    rows = base_rows([1], over) + [(101, 1, 10.0)]
    res = run(cands=[(101, "DEF", club, 50)], xp_rows=rows, clubs=clubs)
    ins, outs = p1_moves(res)
    assert ins == [101] and len(outs) == 1 and outs[0] in expected_out


# ---------------------------------------------------------------- hits


@pytest.mark.parametrize(("gain", "n_expected"), [(3.9, 1), (4.0, 1), (4.1, 2)])
def test_hit_taken_only_when_gain_exceeds_hit_cost(gain, n_expected):
    # Free transfer: MID 12 (bench 1.0) -> 101 (9.0). Second move FWD 15 -> 102 gains `gain`
    # over the weakest starter (4.0) and needs a -4 hit.
    cands = [(101, "MID", 30, 50), (102, "FWD", 31, 50)]
    rows = base_rows([1]) + [(101, 1, 9.0), (102, 1, 4.0 + gain)]
    res = run(cands=cands, xp_rows=rows)
    r = plan_rows(res, "p1").row(0, named=True)
    assert r["n_transfers"] == n_expected
    assert r["paid_transfers"] == n_expected - 1 and r["hit_cost"] == HIT * (n_expected - 1)
    assert p1_moves(res)[0] == [101, 102][:n_expected]


def test_max_transfers_per_gw_bounds_the_plan():
    cands = [(101, "MID", 30, 50), (102, "FWD", 31, 50), (103, "DEF", 32, 50)]
    rows = base_rows([1]) + [(101, 1, 20.0), (102, 1, 20.0), (103, 1, 20.0)]
    res = run(cands=cands, xp_rows=rows, ft=3, max_transfers_per_gw=2)
    assert plan_rows(res, "p1")["n_transfers"].to_list() == [2]


# ---------------------------------------------------------------- hand-solved case


def test_hand_solved_bank_then_double_free_transfer():
    """MID 12 and FWD 15 start in GW1 (5.0 each) and blank in GW2; MID 101 / FWD 102 blank in
    GW1 and score 8.0 in GW2. Best: roll the FT in GW1, two free transfers in GW2 (+10).
    Buying early costs 1.0 in GW1 and still needs a GW2 move (9 < 10); a hit is worse (6)."""
    over = {(12, 1): 5.0, (15, 1): 5.0, (12, 2): 0.0, (15, 2): 0.0}
    rows = base_rows([1, 2], over) + [(101, 1, 0.0), (102, 1, 0.0), (101, 2, 8.0), (102, 2, 8.0)]
    res = run(cands=[(101, "MID", 30, 50), (102, "FWD", 31, 50)], xp_rows=rows, gws=(1, 2))
    assert p1_moves(res, 1) == ([], [])
    assert p1_moves(res, 2) == ([101, 102], [12, 15])
    p1 = plan_rows(res, "p1")
    assert p1["ft_before"].to_list() == [1, 2] and p1["free_used"].to_list() == [0, 2]
    assert p1["ft_after"].to_list() == [2, 1] and p1["hit_cost"].to_list() == [0, 0]
    # GW1: GK 4 + 13 (6) + 12, 15 (5) + seven 4.0 + captain 6 = 54
    # GW2 p1: GK 4 + 101, 102 (8) + 13 (6) + seven 4.0 + captain 8 = 62
    # GW2 hold: GK 4 + 13 (6) + nine 4.0 + captain 6 = 52
    assert p1["xi_xpts"].to_list() == pytest.approx([54.0, 62.0])
    assert plan_rows(res, "hold")["xi_xpts"].to_list() == pytest.approx([54.0, 52.0])
    assert p1["objective"][0] == pytest.approx(116.0)
    assert plan_rows(res, "hold")["objective"][0] == pytest.approx(106.0)
    assert p1["solver_status"].to_list() == ["optimal"] * 2


def test_gw_decay_and_bench_weight_enter_the_objective():
    res = run(gws=(1, 2), gw_decay=0.5, bench_weight=0.25)
    # per GW: XI 52, bench 4 x 1.0 -> 52 + 1 = 53; GW2 discounted by 0.5
    assert plan_rows(res, "hold")["objective"][0] == pytest.approx(53.0 * 1.5)


# ---------------------------------------------------------------- double and blank GWs


def test_double_gw_sums_fixtures_and_blank_player_is_benched():
    # MID 12 blanks (no rows). MID 101 has a double (4 + 4 = 8) and beats single 103 (7).
    rows = [r for r in base_rows([1]) if r[0] != 12]
    rows += [(101, 1, 4.0), (101, 1, 4.0), (103, 1, 7.0)]
    res = run(cands=[(101, "MID", 30, 50), (103, "MID", 31, 50)], xp_rows=rows)
    assert p1_moves(res) == ([101], [12])
    lu = res.lineup.filter(pl.col("plan_id") == "p1")
    r101 = lu.filter(pl.col("player_id") == 101).row(0, named=True)
    assert r101["xpts"] == pytest.approx(8.0) and r101["role"] == "xi" and r101["is_captain"]
    h12 = res.lineup.filter((pl.col("plan_id") == "hold") & (pl.col("player_id") == 12))
    assert h12["xpts"].to_list() == [0.0] and h12["role"].to_list() == ["bench"]


def test_blank_gw_for_a_candidate_delays_the_move():
    # 101 blanks in GW1 and scores 9 in GW2-3; MID 12 scores 1.0 throughout (bench).
    rows = base_rows([1, 2, 3]) + [(101, 2, 9.0), (101, 3, 9.0)]
    res = run(cands=[(101, "MID", 30, 50)], xp_rows=rows, gws=(1, 2, 3))
    ins, _ = p1_moves(res)
    assert ins == [101]
    p1m = res.plan_moves.filter(pl.col("plan_id") == "p1")
    assert p1m.filter(pl.col("direction") == "in")["gw"].to_list() in ([1], [2])


# ---------------------------------------------------------------- determinism and inputs


def test_deterministic_and_input_order_free():
    cands = [(101, "MID", 30, 50), (102, "MID", 31, 50), (103, "FWD", 32, 50)]
    rows = base_rows([1, 2]) + [(c, g, 7.0) for c in (101, 102, 103) for g in (1, 2)]
    a = run(cands=cands, xp_rows=rows, gws=(1, 2))
    b = run(cands=cands, xp_rows=rows, gws=(1, 2))
    rng = np.random.default_rng(7)
    squad, prices = squad_df(), prices_df(cands)
    shuffle = lambda df: df[rng.permutation(df.height).tolist()]  # noqa: E731
    c = plan_transfers(
        shuffle(squad), entry(), shuffle(xp_df(rows)), shuffle(prices), [2, 1], RULES, params()
    )
    assert path_ids(a) == ["p1", "p2", "p3", "p4", "p5"]
    for other in (b, c):
        assert a.plans.equals(other.plans)
        assert a.plan_moves.equals(other.plan_moves)
        assert a.lineup.equals(other.lineup)
    assert 101 in p1_moves(a, 1)[0]  # 101 and 102 tie: the lower id goes first


def test_nan_xpts_raise():
    rows = base_rows([1]) + [(101, 1, float("nan"))]
    with pytest.raises(ValueError, match="NaN"):
        run(cands=[(101, "MID", 30, 50)], xp_rows=rows)


def test_bad_squad_raises():
    squad = squad_df().head(14)
    with pytest.raises(ValueError, match="squad"):
        plan_transfers(squad, entry(), xp_df(base_rows([1])), prices_df([]), [1], RULES, params())


def test_infeasible_raises_optimise_error():
    # four owned players in one club already violate the cap: no feasible squad
    with pytest.raises(OptimiseError):
        run(clubs={3: 20, 4: 20, 5: 20, 6: 20})


# ---------------------------------------------------------------- market and tie-break


def random_world(seed: int, n_per_pos: dict[str, int], gws, n_clubs: int = 20):
    """Seeded market: owned 1..15 on distinct clubs, candidates from id 101."""
    rng = np.random.default_rng(seed)
    cands, rows, pid = [], [], 101
    for pos, n in n_per_pos.items():
        for _ in range(n):
            cands.append((pid, pos, int(rng.integers(1, n_clubs + 1)), int(rng.integers(40, 131))))
            pid += 1
    sell = {i: int(rng.integers(40, 90)) for i in range(1, 16)}
    for g in gws:
        for p in list(range(1, 16)) + [c[0] for c in cands]:
            x = float(rng.gamma(2.0, 1.5))
            rows.append((p, g, x))
            if rng.random() < 0.05:  # a double
                rows.append((p, g, float(rng.gamma(2.0, 1.5))))
    rows = [r for r in rows if rng.random() > 0.03]  # some blanks
    return cands, rows, sell


def test_tie_break_step_bounds_the_total_perturbation_on_the_full_market():
    cands, _, sell = random_world(3, {"GKP": 80, "DEF": 250, "MID": 250, "FWD": 120}, [1])
    players = _players(squad_df(sell=sell), prices_df(cands), SR)
    ids = sorted(players)
    assert len(ids) == 700 + 15
    step = tie_break_step(ids, players, SR)
    n_pos = {pos: sum(players[i].position == pos for i in ids) for pos in SR.positions}
    bound = sum(q * n_pos[pos] for pos, q in SR.positions.items())
    assert 0 < step < TIE_BREAK and step == pytest.approx(MAX_PERTURBATION / (bound + 1))
    ranks = _tie_ranks(ids, players)
    worst = 0.0  # the worst squad: the highest ranks of every position, held every GW
    for pos, quota in SR.positions.items():
        group = [i for i in ids if players[i].position == pos]
        assert sorted(ranks[i] for i in group) == list(range(1, len(group) + 1))
        worst += step * sum(sorted((ranks[i] for i in group), reverse=True)[:quota])
    assert worst < MAX_PERTURBATION
    # owned players rank first in their position, the rest by id
    assert all(ranks[i] <= SR.positions[players[i].position] for i in range(1, 16))
    mids = [i for i in ids if players[i].position == "MID" and not players[i].owned]
    assert [ranks[i] for i in mids] == sorted(ranks[i] for i in mids)
    # a small market keeps the full step
    small = _players(squad_df(), prices_df([(101, "MID", 30, 50)]), SR)
    assert tie_break_step(sorted(small), small, SR) == TIE_BREAK


def test_three_tied_cheap_defenders_fund_the_upgrade():
    """Hand-solved: MID 500 (£8.0m, 20 xpts) is affordable only by selling MID 12 (£5.0m) and
    three £5.0m DEFs for three of six identical £4.0m DEFs (0 xpts; 101-104 club 30, 105-106
    club 31). 70 DEFs at £4.5m score 3.5 but free only 5 each: with 4 transfers they cannot
    fund him. XI after: GK 4 + DEF 4, 4, 0 + MID 4 x 4 + 20 + FWD 6, 4 + captain 20 = 78."""
    cands = [(100 + k, "DEF", 30 if k <= 4 else 31, 40) for k in range(1, 7)]
    cands += [(200 + k, "DEF", 40 + k, 45) for k in range(70)] + [(500, "MID", 32, 80)]
    rows = base_rows([1]) + [(c[0], 1, 0.0) for c in cands[:6]]
    rows += [(200 + k, 1, 3.5) for k in range(70)] + [(500, 1, 20.0)]
    res = run(cands=cands, xp_rows=rows, ft=4, max_transfers_per_gw=4)
    assert p1_moves(res) == ([101, 102, 103, 500], [5, 6, 7, 12])
    r = plan_rows(res, "p1").row(0, named=True)
    assert r["xi_xpts"] == pytest.approx(78.0) and r["bank_after"] == 0 and r["hit_cost"] == 0


@pytest.mark.slow
def test_invariants_on_a_random_market():
    gws = [1, 2, 3]
    cands, rows, sell = random_world(11, {"GKP": 6, "DEF": 15, "MID": 15, "FWD": 10}, gws)
    res = run(cands=cands, xp_rows=rows, gws=gws, bank=15, sell=sell)
    assert plan_rows(res, "p1")["n_transfers"].sum() >= 1


@pytest.mark.slow
def test_full_market_700_players_six_gws():
    gws = list(range(1, 7))
    cands, rows, sell = random_world(5, {"GKP": 80, "DEF": 245, "MID": 245, "FWD": 115}, gws)
    t0 = time.perf_counter()
    res = run(cands=cands, xp_rows=rows, gws=gws, bank=10, ft=1, sell=sell)
    elapsed = time.perf_counter() - t0
    ids = path_ids(res)
    objs = objectives(res)
    print(f"700 players, 6 GWs, top {len(ids)}: {elapsed:.1f} s, objectives {objs}")
    assert ids == [f"p{k}" for k in range(1, DEFAULT_TOP_PATHS + 1)]
    # one time limit per solve is the hard bound; the T3b target is < 60 s in total
    assert elapsed < len(ids) * float(PARAMS["optimise"]["time_limit_s"])
    paths = res.plans.filter(pl.col("plan_id") != "hold")
    assert set(paths["solver_status"]) == {"optimal"}
    assert paths["solver_gap"].to_list() == [0.0] * paths.height


# ---------------------------------------------------------------- top paths (T3b)


def test_hand_solved_second_best_path():
    """1 GW, one transfer (FT 1, max 1), bench_weight 0.5. Owned bench 2, 7, 12, 15 score 0.
    A: MID 101 (9.0) for bench MID 12: XI 4 + 9 + 6 + eight 4.0 + captain 9 = 60, the ninth
       4.0 benched (+0.5 x 4) -> 62.
    B: FWD 102 (8.5) for bench FWD 15: XI 4 + 8.5 + 6 + 32 + captain 8.5 = 59, +2 -> 61.
    A': 101 for a 4.0 MID starter (8-11): XI 60, bench all zero -> 60 (four tied sets).
    B': 102 for FWD 14: 59. Hold: 52. So p1 = A, p2 = B, p3..p5 = three of the four A'."""
    over = {(i, 1): 0.0 for i in (2, 7, 12, 15)}
    rows = base_rows([1], over) + [(101, 1, 9.0), (102, 1, 8.5)]
    cands = [(101, "MID", 30, 50), (102, "FWD", 31, 50)]
    res = run(cands=cands, xp_rows=rows, max_transfers_per_gw=1, bench_weight=0.5)
    assert path_ids(res) == ["p1", "p2", "p3", "p4", "p5"]
    assert first_gw_set(res, "p1") == {("in", 101), ("out", 12)}
    assert first_gw_set(res, "p2") == {("in", 102), ("out", 15)}
    for pid in ("p3", "p4", "p5"):
        s = first_gw_set(res, pid)
        assert (
            ("in", 101) in s
            and len(s) == 2
            and next(i for d, i in s if d == "out") in {8, 9, 10, 11}
        )
    assert objectives(res) == pytest.approx([62.0, 61.0, 60.0, 60.0, 60.0], abs=MAX_PERTURBATION)
    assert [plan_rows(res, p)["xi_xpts"][0] for p in path_ids(res)] == pytest.approx(
        [60.0, 59.0, 60.0, 60.0, 60.0]
    )
    assert plan_rows(res, "hold")["objective"][0] == pytest.approx(52.0)


def test_roll_p1_forces_every_later_plan_to_move_in_gw1():
    # a 0.5-point upgrade is worth less than a banked FT (ft_value 1.0): p1 rolls (54);
    # 101 in for any of the five MIDs: 52.5 + 1.0 (FT after) = 53.5
    rows = base_rows([1]) + [(101, 1, 4.5)]
    res = run(cands=[(101, "MID", 30, 50)], xp_rows=rows, ft_value=1.0)
    ids = path_ids(res)
    assert ids == ["p1", "p2", "p3", "p4", "p5"]
    assert first_gw_set(res, "p1") == frozenset()
    assert plan_rows(res, "p1")["n_transfers"].to_list() == [0]
    for pid in ids[1:]:
        assert ("in", 101) in first_gw_set(res, pid)
        assert plan_rows(res, pid)["n_transfers"].to_list() == [1]
    assert objectives(res) == pytest.approx([54.0] + [53.5] * 4, abs=MAX_PERTURBATION)


def test_fewer_than_top_paths_when_alternatives_run_out():
    # MIDs 8, 9, 10 and candidate 101 share club 20, one transfer per GW: the only GW1 sets are
    # 101 for 8, 9 or 10 (12 or 11 would make four from club 20) and the roll -> 4 plans
    clubs = {8: 20, 9: 20, 10: 20}
    rows = base_rows([1]) + [(101, 1, 9.0)]
    res = run(cands=[(101, "MID", 20, 50)], xp_rows=rows, clubs=clubs, max_transfers_per_gw=1)
    ids = path_ids(res)
    assert ids == ["p1", "p2", "p3", "p4"]
    outs = {next(i for d, i in first_gw_set(res, p) if d == "out") for p in ids[:3]}
    assert outs == {8, 9, 10}
    assert first_gw_set(res, "p4") == frozenset()
    assert objectives(res) == pytest.approx([60.0, 60.0, 60.0, 52.0], abs=MAX_PERTURBATION)
    assert res.lineup["plan_id"].unique().sort().to_list() == ["hold", *ids]


def test_no_market_gives_p1_only():
    res = run(gws=(1, 2))  # nobody to buy: every cut problem is infeasible
    assert path_ids(res) == ["p1"]


def test_top_paths_param_and_default():
    rows = base_rows([1]) + [(101, 1, 9.0), (102, 1, 8.5)]
    cands = [(101, "MID", 30, 50), (102, "FWD", 31, 50)]
    assert path_ids(run(cands=cands, xp_rows=rows, top_paths=2)) == ["p1", "p2"]
    p = params()
    p["optimise"].pop("top_paths", None)
    assert top_paths(p["optimise"]) == DEFAULT_TOP_PATHS == 5
    assert top_paths({"top_paths": 3}) == 3
    with pytest.raises(ValueError, match="top_paths"):
        top_paths({"top_paths": 0})


def test_later_gw_moves_may_be_shared_between_plans():
    # GW2 has one obvious move (FWD 102 for 15, +4 net); GW1 offers MID 101 for several MIDs.
    # Plans differ in GW1 but all share the GW2 move.
    rows = base_rows([1, 2]) + [(101, 1, 9.0), (101, 2, 9.0), (102, 1, 0.0), (102, 2, 12.0)]
    cands = [(101, "MID", 30, 50), (102, "FWD", 31, 50)]
    res = run(cands=cands, xp_rows=rows, gws=(1, 2), max_transfers_per_gw=1)
    ids = path_ids(res)
    assert len(ids) == 5
    gw2 = [
        frozenset(
            res.plan_moves.filter((pl.col("plan_id") == p) & (pl.col("gw") == 2))
            .select("direction", "player_id")
            .rows()
        )
        for p in ids
    ]
    assert sum(s == {("in", 102), ("out", 15)} for s in gw2) >= 2


def test_time_limits_p1_and_later_plans(monkeypatch):
    import fpl_intel.optimise.transfers as tr

    seen: list[float] = []
    real = tr.solve

    def spy(prob, limit):
        seen.append(limit)
        return real(prob, limit)

    monkeypatch.setattr(tr, "solve", spy)
    rows = base_rows([1]) + [(101, 1, 9.0), (102, 1, 8.5)]
    cands = [(101, "MID", 30, 50), (102, "FWD", 31, 50)]
    limit = float(PARAMS["optimise"]["time_limit_s"])
    run(cands=cands, xp_rows=rows, top_paths=3)
    assert seen == [limit] * 3  # no top_paths_time_limit_s key: every solve gets time_limit_s
    seen.clear()
    run(cands=cands, xp_rows=rows, top_paths=3, top_paths_time_limit_s=7)
    assert seen == [limit, 7.0, 7.0]


class _FakeModel:
    """Stands in for the IP: returns canned paths (objective, or an exception) in turn."""

    time_limit_s, extra_time_limit_s = 60.0, 60.0

    def __init__(self, outcomes):
        self.outcomes, self.cuts = list(outcomes), []

    def solve(self, limit):
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        status = "optimal" if out >= 0 else "time_limit"
        return _Path([[]], [[int(abs(out))]], [[]], status, None, abs(out))

    def cut(self, path, name):
        self.cuts.append(name)


def test_later_plans_ranked_by_objective_and_search_stops_without_a_solution():
    # p1 first whatever; a time-limited weak p2 (7) is ranked below the later 9 and 8
    model = _FakeModel([10.0, -7.0, 9.0, 8.0, 5.0])
    got = [p.objective for p in _solve_paths(model, 5)]
    assert got == [10.0, 9.0, 8.0, 7.0, 5.0]
    assert model.cuts == ["cut_p1", "cut_p2", "cut_p3", "cut_p4"]
    stop = _FakeModel([10.0, 9.0, OptimiseError("infeasible"), 8.0])
    assert [p.objective for p in _solve_paths(stop, 5)] == [10.0, 9.0]
    assert [p.objective for p in _solve_paths(_FakeModel([3.0]), 1)] == [3.0]
