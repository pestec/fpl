"""Chip values and the chip call (`optimise/chips.py`, contract gold-phase3 §6, §10 v0.3/v0.4).

Offline synthetic markets. Owned squad: ids 1-2 GKP, 3-7 DEF, 8-12 MID, 13-15 FWD on distinct
clubs (club = id); candidates have ids >= 101. p1 comes from the real `plan_transfers`.
"""

from __future__ import annotations

import copy
import json
import time

import numpy as np
import polars as pl
import pytest

from fpl_intel.analysis.entry_state import chips_state
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.optimise._constraints import SquadRules
from fpl_intel.optimise.chips import (
    BBOOST,
    CHIP_COLS,
    FREEHIT,
    TRIPLE,
    WILDCARD,
    _market,
    chip_values,
    expiry_warnings,
    free_hit,
    recommend,
)
from fpl_intel.optimise.transfers import horizon_xpts, plan_transfers
from fpl_intel.transform.gold.schemas import CHIP_VALUES, CHIPS, validate

RULES = load_rules()
PARAMS = load_params()
SR = SquadRules.from_rules(RULES)
NAMES = list(RULES["chips"]["names"])
SPLIT = int(RULES["chips"]["first_set_expires_after_gw"])
POS15 = ["GKP"] * 2 + ["DEF"] * 5 + ["MID"] * 5 + ["FWD"] * 3
# Owned xpts per GW: bench = 2, 7, 12, 15 (1.0); XI 4-4-2 with captain 13 (6.0).
BASE_XP = {1: 4, 2: 1, 3: 4, 4: 4, 5: 4, 6: 4, 7: 1, 8: 4, 9: 4, 10: 4, 11: 4, 12: 1}
BASE_XP |= {13: 6, 14: 4, 15: 1}


def params(**opt) -> dict:
    p = copy.deepcopy(PARAMS)
    p["optimise"].update(opt)
    return p


def squad_df(sell: dict[int, int] | None = None) -> pl.DataFrame:
    ids = list(range(1, 16))
    return pl.DataFrame(
        {"player_id": ids, "position": POS15, "club_id": ids,
         "sell_price": [(sell or {}).get(i, 50) for i in ids]},
        schema={"player_id": pl.Int32, "position": pl.Utf8, "club_id": pl.Int32,
                "sell_price": pl.Int32},
    )  # fmt: skip


def prices_df(cands: list[tuple[int, str, int, int]]) -> pl.DataFrame:
    rows = [(i, POS15[i - 1], i, 50) for i in range(1, 16)] + list(cands)
    return pl.DataFrame(
        rows,
        schema={"player_id": pl.Int32, "position": pl.Utf8, "club_id": pl.Int32,
                "now_cost": pl.Int32},
        orient="row",
    )  # fmt: skip


def xp_df(rows) -> pl.DataFrame:
    return pl.DataFrame(
        rows, schema={"player_id": pl.Int32, "gw": pl.Int32, "xpts": pl.Float64}, orient="row"
    )


def base_rows(gws) -> list[tuple[int, int, float]]:
    return [(i, g, float(x)) for g in gws for i, x in BASE_XP.items()]


def chips_json(available=None, expiry: int | None = SPLIT) -> str:
    available = available or {c: True for c in NAMES}
    state = {c: {"available": available[c], "expires_after_gw": expiry, "used_gw": None}
             for c in NAMES}  # fmt: skip
    return json.dumps(state, sort_keys=True, separators=(",", ":"))


def entry(target_gw: int, squad: pl.DataFrame, bank: int = 0, ft: int = 1, chips=None):
    return pl.DataFrame(
        {"team_id": [1], "target_gw": [target_gw], "bank": [bank],
         "squad_sell_value": [int(squad["sell_price"].sum())], "free_transfers": [ft],
         "ft_source": ["derived"], "picks_gw": [target_gw - 1],
         "chips_json": [chips if chips is not None else chips_json()]},
        schema={"team_id": pl.Int32, "target_gw": pl.Int32, "bank": pl.Int32,
                "squad_sell_value": pl.Int32, "free_transfers": pl.Int32, "ft_source": pl.Utf8,
                "picks_gw": pl.Int32, "chips_json": pl.Utf8},
    )  # fmt: skip


def run(cands=(), xp_rows=None, gws=(1,), bank=0, ft=1, sell=None, chips=None, **opt):
    gws = list(gws)
    squad, prices = squad_df(sell), prices_df(list(cands))
    xp = xp_df(xp_rows if xp_rows is not None else base_rows(gws))
    es = entry(gws[0], squad, bank=bank, ft=ft, chips=chips)
    p = params(**opt)
    p1 = plan_transfers(squad, es, xp, prices, gws, RULES, p)
    return chip_values(squad, es, xp, prices, gws, p1, RULES, p), p1


def rows(values: pl.DataFrame, chip: str) -> pl.DataFrame:
    return values.filter(pl.col("chip") == chip).sort("gw")


def as_gold(values: pl.DataFrame) -> pl.DataFrame:
    """Add the decision-run columns so the frame can be checked against the gold schema."""
    return values.with_columns(
        pl.lit("r1").alias("run_id"), pl.lit(1, dtype=pl.Int32).alias("team_id"),
        pl.lit("v").alias("model_version"), pl.lit("h").alias("inputs_hash"),
    )  # fmt: skip


def random_world(seed: int, n_per_pos: dict[str, int], gws, n_clubs: int = 20):
    """Seeded market: owned 1..15, candidates from id 101 (as test_transfers)."""
    rng = np.random.default_rng(seed)
    cands, xrows, pid = [], [], 101
    for pos, n in n_per_pos.items():
        for _ in range(n):
            cands.append((pid, pos, int(rng.integers(1, n_clubs + 1)), int(rng.integers(40, 131))))
            pid += 1
    sell = {i: int(rng.integers(40, 90)) for i in range(1, 16)}
    for g in gws:
        for p in list(range(1, 16)) + [c[0] for c in cands]:
            xrows.append((p, g, float(rng.gamma(2.0, 1.5))))
            if rng.random() < 0.05:  # a double
                xrows.append((p, g, float(rng.gamma(2.0, 1.5))))
    xrows = [r for r in xrows if rng.random() > 0.03]  # some blanks
    return cands, xrows, sell


SMALL = {"GKP": 5, "DEF": 12, "MID": 12, "FWD": 8}

# ---------------------------------------------------------------- shape, schema, determinism


@pytest.mark.slow
def test_one_row_per_chip_per_gw_and_schema_holds():
    gws = [3, 4, 5]
    cands, xrows, sell = random_world(1, SMALL, gws)
    values, _ = run(cands, xrows, gws, bank=12, sell=sell)
    assert values.schema == pl.Schema(CHIP_COLS)
    assert values.height == len(NAMES) * len(gws)
    assert values["chip"].unique(maintain_order=True).to_list() == NAMES
    assert set(NAMES) == set(CHIPS)
    validate(CHIP_VALUES, as_gold(values))  # the gold schema, decision-run columns added
    assert set(values["recommend"]) <= {"play", "hold"}  # everything available here
    assert (
        values.filter(pl.col("recommend") == "play")["chip"].n_unique()
        == values.filter(pl.col("recommend") == "play").height
    )  # at most one play GW per chip


@pytest.mark.slow
def test_deterministic_and_input_order_free():
    gws = [1, 2]
    cands, xrows, sell = random_world(2, SMALL, gws)
    a, p1 = run(cands, xrows, gws, bank=5, sell=sell)
    b, _ = run(cands, xrows, gws, bank=5, sell=sell)
    rng = np.random.default_rng(3)
    shuffle = lambda df: df[rng.permutation(df.height).tolist()]  # noqa: E731
    squad, prices = squad_df(sell), prices_df(cands)
    c = chip_values(
        shuffle(squad), entry(1, squad, bank=5), shuffle(xp_df(xrows)), shuffle(prices),
        [2, 1], p1, RULES, params(),
    )  # fmt: skip
    assert a.equals(b) and a.equals(c)


# ---------------------------------------------------------------- free hit


@pytest.mark.slow
def test_free_hit_gain_is_non_negative_on_random_markets():
    for seed in (4, 5):
        gws = [1, 2, 3]
        cands, xrows, sell = random_world(seed, SMALL, gws)
        values, p1 = run(cands, xrows, gws, bank=seed, sell=sell)
        fh = rows(values, FREEHIT)
        assert (fh["gain_xpts"] >= 0).all()
        assert (
            fh["baseline_xpts"].to_list()
            == p1.plans.filter(pl.col("plan_id") == "p1").sort("gw")["net_xpts"].to_list()
        )
        assert (fh["gain_xpts"] > 0).any()  # a random market has something to gain


def test_free_hit_respects_three_per_club_and_budget():
    # five 10-xpt MIDs from club 30 at the owned price: only three fit (max_per_club).
    cands = [(100 + k, "MID", 30, 50) for k in range(1, 6)]
    # a 30-xpt FWD at £100.0m: unaffordable with £75.0m of squad and no bank
    cands += [(200, "FWD", 31, 1000)]
    xrows = base_rows([1]) + [(c, 1, 10.0) for c in range(101, 106)] + [(200, 1, 30.0)]
    squad, prices = squad_df(), prices_df(cands)
    m = _market(squad, prices, SR)
    xp = horizon_xpts(xp_df(xrows), [1])
    budget = int(squad["sell_price"].sum())
    value, picked = free_hit(m, xp, 1, budget, SR, 60.0)
    assert len(picked) == SR.size
    assert sum(1 for i in picked if m.players[i].club == 30) == SR.max_per_club
    assert 200 not in picked
    assert sum(m.players[i].cost for i in picked) <= budget
    # XI by hand: GK 4, four DEF of 4, three club-30 MIDs of 10 (one captained, +10) and the
    # best of MID 4/4 and FWD 6/4: 1-4-5-1 = 4 + 16 + 38 + 6 = 64 and 1-4-4-2 = 4 + 16 + 34 + 10
    # = 64, + captain 10 = 74 either way
    assert value == pytest.approx(74.0)
    # with £100.0m more he is affordable (£100.0m + 14 x £5.0m <= £175.0m)
    value2, picked2 = free_hit(m, xp, 1, budget + 1000, SR, 60.0)
    assert 200 in picked2 and value2 > value


def test_free_hit_never_below_p1_when_p1_pays_a_hit():
    # p1 takes a -4 to bring in two 20-xpt MIDs; the FH baseline is p1's net (after the hit).
    cands = [(101, "MID", 30, 50), (102, "MID", 31, 50)]
    xrows = base_rows([1]) + [(101, 1, 20.0), (102, 1, 20.0)]
    values, p1 = run(cands, xrows, [1], ft=1)
    pr = p1.plans.filter(pl.col("plan_id") == "p1").row(0, named=True)
    assert pr["hit_cost"] == 4
    fh = rows(values, FREEHIT).row(0, named=True)
    assert fh["baseline_xpts"] == pytest.approx(pr["net_xpts"])
    assert fh["gain_xpts"] == pytest.approx(4.0)  # same squad, no hit


# ---------------------------------------------------------------- wildcard


@pytest.mark.slow
def test_wildcard_gain_non_negative_on_random_markets():
    gws = [1, 2, 3]
    cands, xrows, sell = random_world(6, SMALL, gws)
    values, p1 = run(cands, xrows, gws, bank=8, sell=sell)
    wc = rows(values, WILDCARD)
    assert (wc["gain_xpts"] >= -1e-6).all()
    net = p1.plans.filter(pl.col("plan_id") == "p1").sort("gw")["net_xpts"].to_list()
    assert wc["baseline_xpts"].to_list() == pytest.approx([sum(net[j:]) for j in range(3)])
    # the last GW's wildcard is a one-GW rebuild: the Free Hit's value that GW
    fh = rows(values, FREEHIT)
    assert wc["chip_xpts"][-1] == pytest.approx(fh["chip_xpts"][-1], abs=1e-3)


def test_wildcard_can_be_worth_less_than_the_free_hit_in_its_gw():
    """Five 30-xpt players in GW1 who blank in GW2 (cost 50, own clubs). A Free Hit takes them
    for GW1 only; a wildcard keeps them into GW2 (1 FT to undo), so its horizon gain is lower."""
    stars = ["DEF", "DEF", "MID", "MID", "FWD"]
    cands = [(101 + k, pos, 40 + k, 50) for k, pos in enumerate(stars)]
    xrows = base_rows([1, 2]) + [(c[0], 1, 30.0) for c in cands] + [(c[0], 2, 0.0) for c in cands]
    values, _ = run(cands, xrows, [1, 2], max_transfers_per_gw=1)
    fh = rows(values, FREEHIT).filter(pl.col("gw") == 1)["gain_xpts"][0]
    wc = rows(values, WILDCARD).filter(pl.col("gw") == 1)["gain_xpts"][0]
    assert 0 < wc < fh


# ---------------------------------------------------------------- bench boost, triple captain


def test_bench_boost_and_triple_captain_match_p1_lineup():
    gws = [1, 2]
    cands, xrows, sell = random_world(7, SMALL, gws)
    values, p1 = run(cands, xrows, gws, sell=sell)
    lu = p1.lineup.filter(pl.col("plan_id") == "p1")
    for g in gws:
        lg = lu.filter(pl.col("gw") == g)
        bench = float(lg.filter(pl.col("role") == "bench")["xpts"].sum())
        cap = float(lg.filter(pl.col("is_captain"))["xpts"][0])
        bb = rows(values, BBOOST).filter(pl.col("gw") == g).row(0, named=True)
        tc = rows(values, TRIPLE).filter(pl.col("gw") == g).row(0, named=True)
        assert bb["gain_xpts"] == pytest.approx(bench)
        assert tc["gain_xpts"] == pytest.approx(cap)
    # base squad by hand: bench 2, 7, 12, 15 = 4.0; captain 13 = 6.0
    v, _ = run(gws=[1])
    assert rows(v, BBOOST)["gain_xpts"][0] == pytest.approx(4.0)
    assert rows(v, TRIPLE)["gain_xpts"][0] == pytest.approx(6.0)


# ---------------------------------------------------------------- availability, expiry, recommend


def test_unavailable_chips_are_flagged_312597_first_half():
    # 312597 this half: wildcard, bench boost and triple captain used; only the Free Hit left
    avail = {c: c == FREEHIT for c in NAMES}
    values, _ = run(gws=[14, 15], xp_rows=base_rows([14, 15]), chips=chips_json(avail))
    gone = values.filter(pl.col("chip") != FREEHIT)
    assert not gone["available"].any()
    assert set(gone["recommend"]) == {"unavailable"}
    assert (gone["gain_xpts"] == 0).all()
    assert rows(values, FREEHIT)["available"].all()
    validate(CHIP_VALUES, as_gold(values))


def test_expiry_inside_horizon_plays_best_gw_before_expiry_and_warns():
    gws = list(range(17, 23))
    # a 40-xpt FWD in GW21 (after expiry) and a 15-xpt FWD in GW18 (before it): the FH value
    # peaks in GW21, but the chip is gone after GW19, so it plays GW18.
    cands = [(101, "FWD", 40, 50), (102, "FWD", 41, 50)]
    xrows = base_rows(gws) + [(101, 21, 40.0), (102, 18, 15.0)]
    values, _ = run(cands, xrows, gws, max_transfers_per_gw=0)
    fh = rows(values, FREEHIT)
    assert fh.filter(pl.col("gw") > SPLIT)["available"].to_list() == [False] * 3
    assert fh.filter(pl.col("gw") <= SPLIT)["available"].all()
    assert fh.filter(pl.col("recommend") == "play")["gw"].to_list() == [18]
    assert (fh.filter(pl.col("gw") > SPLIT)["gain_xpts"] == 0).all()  # not valued: unavailable
    warn = expiry_warnings(values)
    assert warn["chip"].to_list() == NAMES
    assert set(warn["message"]) == {f"use or lose by GW{SPLIT}"}
    assert warn.filter(pl.col("chip") == FREEHIT)["play_gw"].to_list() == [18]
    validate(CHIP_VALUES, as_gold(values))


def test_no_warning_when_expiry_is_beyond_the_horizon():
    values, _ = run(gws=[10, 11], xp_rows=base_rows([10, 11]))
    assert expiry_warnings(values).height == 0


def test_second_half_reset_all_chips_back_with_no_expiry():
    history = pl.DataFrame(
        {"gw": [3, 8, 12, 16], "chip": ["wildcard", "bboost", "3xc", "freehit"]},
        schema={"gw": pl.Int32, "chip": pl.Utf8},
    )
    state = chips_state(history, 24, RULES)
    assert state[WILDCARD]["available"] and state[WILDCARD]["expires_after_gw"] is None
    gws = [24, 25, 26]
    values, _ = run(gws=gws, xp_rows=base_rows(gws),
                    chips=json.dumps(state, sort_keys=True, separators=(",", ":")))  # fmt: skip
    assert values["available"].all()
    assert values["expires_after_gw"].null_count() == values.height
    assert expiry_warnings(values).height == 0
    # constant xpts: BB and TC gain the same every GW, so the earliest GW is the play
    assert rows(values, BBOOST)["recommend"].to_list() == ["play", "hold", "hold"]


def test_recommend_rule():
    v = pl.DataFrame(
        {"chip": ["freehit"] * 3 + ["wildcard"] * 3, "gw": [1, 2, 3] * 2,
         "available": [True, True, False, True, True, True],
         "expires_after_gw": [19] * 6, "baseline_xpts": [50.0] * 6,
         "chip_xpts": [52.0, 52.0, 90.0, 50.0, 50.0, 50.0],
         "gain_xpts": [2.0, 2.0, 40.0, 0.0, 0.0, 0.0], "recommend": ["hold"] * 6},
        schema=CHIP_COLS,
    )  # fmt: skip
    out = recommend(v)
    # the unavailable GW3 is ignored; the GW1/GW2 tie goes to the earlier GW; zero gain holds
    assert out["recommend"].to_list() == ["play", "hold", "unavailable", "hold", "hold", "hold"]


def test_bad_inputs_raise():
    squad, prices = squad_df(), prices_df([])
    xp = xp_df(base_rows([1]))
    es = entry(1, squad)
    p1 = plan_transfers(squad, es, xp, prices, [1], RULES, PARAMS)
    bad = es.with_columns(pl.lit(1, dtype=pl.Int32).alias("squad_sell_value"))
    with pytest.raises(ValueError, match="squad_sell_value"):
        chip_values(squad, bad, xp, prices, [1], p1, RULES, PARAMS)
    with pytest.raises(ValueError, match="horizon"):
        chip_values(squad, es, xp, prices, [1, 2], p1, RULES, PARAMS)
    no_chip = es.with_columns(pl.lit("{}").alias("chips_json"))
    with pytest.raises(ValueError, match="chips_json"):
        chip_values(squad, no_chip, xp, prices, [1], p1, RULES, PARAMS)


# ---------------------------------------------------------------- runtime


@pytest.mark.slow
def test_full_market_700_players_six_gws_runtime():
    gws = list(range(1, 7))
    cands, xrows, sell = random_world(5, {"GKP": 80, "DEF": 245, "MID": 245, "FWD": 115}, gws)
    squad, prices, xp = squad_df(sell), prices_df(cands), xp_df(xrows)
    es = entry(1, squad, bank=10)
    # chips only read p1; one path keeps this runtime test to the chip solves
    p1_params = copy.deepcopy(PARAMS)
    p1_params["optimise"]["top_paths"] = 1
    p1 = plan_transfers(squad, es, xp, prices, gws, RULES, p1_params)
    t0 = time.perf_counter()
    values = chip_values(squad, es, xp, prices, gws, p1, RULES, PARAMS)
    elapsed = time.perf_counter() - t0
    only_fh = entry(1, squad, bank=10, chips=chips_json({c: c == FREEHIT for c in NAMES}))
    t1 = time.perf_counter()
    chip_values(squad, only_fh, xp, prices, gws, p1, RULES, PARAMS)
    fh_elapsed = time.perf_counter() - t1
    print(f"chips, 700 players x 6 GWs: all available {elapsed:.1f} s; FH only {fh_elapsed:.1f} s")
    for r in values.select("chip", "gw", "gain_xpts", "recommend").rows():
        print(r)
    assert elapsed < float(PARAMS["optimise"]["time_limit_s"])  # all four chips, every GW
    validate(CHIP_VALUES, as_gold(values))
    assert (rows(values, FREEHIT)["gain_xpts"] >= 0).all()
    assert (rows(values, WILDCARD)["gain_xpts"] >= -1e-6).all()
