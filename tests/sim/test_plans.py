"""Every plan simulated with paired deltas vs hold (`fpl_intel.sim.plans`, contract phase-3 §5)."""

from __future__ import annotations

import io
from collections.abc import Sequence

import numpy as np
import polars as pl
import pytest

from fpl_intel import paths
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.optimise.lineup import best_lineup
from fpl_intel.sim import montecarlo as mc
from fpl_intel.sim.plans import TIE_TOL, parse_lineup, sim_plans, simulate_plans
from fpl_intel.sim.squad import Formation, pick_lineup, simulate_squad, summarise_squad
from fpl_intel.transform.gold import GoldError, read_gold
from fpl_intel.transform.gold.schemas import ALL_TABLES, validate
from tests.sim.conftest import config, proj_row, projections, rates
from tests.sim.test_pipeline import write_silver_goals
from tests.sim.test_squad_pipeline import (
    FIXTURES,
    SQUAD,
    decision_run,
    projection_run,
    write_entry_squad,
)
from tests.transform.gold.conftest import write_silver_stub

RULES = load_rules()
FORMATION = Formation.from_rules(RULES)
N_SIMS = 2000
GWS = (13, 14, 15)
TEAM = paths.team_id()
OTHER_TEAM = 99000001
# outside the hold squad: (player_id, position, club, xpts per fixture, p_available, p60, p1_59)
MARKET = [
    (201, "FWD", 3, 6.5, 1.0, 0.95, 0.03),  # a strong forward to replace injured FWD 15
    (202, "MID", 4, 7.0, 1.0, 0.95, 0.03),
    (203, "DEF", 2, 5.0, 1.0, 0.95, 0.03),
    (204, "FWD", 4, 0.5, 0.5, 0.2, 0.3),  # a fringe forward: last on the bench
]
PEOPLE = [*SQUAD, *MARKET]
POSITION = {p[0]: p[1] for p in PEOPLE}
HOLD_IDS = [s[0] for s in SQUAD]


def _proj() -> pl.DataFrame:
    rows = []
    for pid, pos, club, xpts, p_av, p60, p1_59 in PEOPLE:
        for fid, gw, home, away, *_ in FIXTURES:
            if club not in (home, away):
                continue
            rows.append(
                proj_row(
                    pid,
                    fid,
                    gw,
                    club,
                    position=pos,
                    p_available=p_av,
                    p60=p60,
                    p1_59=p1_59,
                    xmins=p_av * (p60 * 85 + p1_59 * 30),
                    xg_share=0.15 if pos in ("MID", "FWD") else 0.04,
                    xa_share=0.1,
                    saves_per90=3.0 if pos == "GKP" else 0.0,
                    bonus_per90=0.4,
                    dc_prob=0.3 if pos == "DEF" else 0.1,
                    yellow_prob=0.1,
                    yellow_cards_season=4,
                    xpts=xpts,
                )
            )
    return projections(rows)


PROJ = _proj()
XPTS = PROJ.select("player_id", "gw", "xpts")


def _sims(seed: int = 13, n_sims: int = N_SIMS) -> list[mc.PlayerSim]:
    played = dict.fromkeys(range(1, 7), 12)
    return list(mc.simulate_players(PROJ, rates(FIXTURES), played, config(n_sims, seed)))


SIMS = _sims()


def gw_xpts(ids: Sequence[int], gw: int) -> list[float]:
    got = dict(
        XPTS.filter(pl.col("gw") == gw).group_by("player_id").agg(pl.col("xpts").sum()).rows()
    )
    return [float(got.get(p, 0.0)) for p in ids]


def lineup_rows(plan_id: str, gw: int, squad: Sequence[int], captain: int | None = None) -> list:
    """`gold.lineup`-style rows for one plan-GW from `pick_lineup` (optionally another captain)."""
    ids = sorted(squad)
    x = gw_xpts(ids, gw)
    lu = pick_lineup([POSITION[p] for p in ids], x, ids, FORMATION)
    cap, vice = ids[lu.captain], ids[lu.vice]
    if captain is not None and captain != cap:
        cap, vice = captain, cap
    bench = {ids[i]: n for n, i in enumerate(lu.bench, start=1)}
    return [
        {
            "plan_id": plan_id,
            "gw": gw,
            "player_id": p,
            "role": "bench" if p in bench else "xi",
            "bench_order": bench.get(p),
            "is_captain": p == cap,
            "is_vice": p == vice,
            "xpts": x[i],
        }
        for i, p in enumerate(ids)
    ]


LINEUP_SCHEMA = {
    "plan_id": pl.Utf8,
    "gw": pl.Int32,
    "player_id": pl.Int32,
    "role": pl.Utf8,
    "bench_order": pl.Int32,
    "is_captain": pl.Boolean,
    "is_vice": pl.Boolean,
    "xpts": pl.Float64,
}
PLAN_SCHEMA = {"plan_id": pl.Utf8, "gw": pl.Int32, "hit_cost": pl.Int32}


def make_plans(
    squads: dict[str, dict[int, Sequence[int]]],
    hits: dict[tuple[str, int], int] | None = None,
    captains: dict[tuple[str, int], int] | None = None,
    horizon: int | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(plans, lineup) frames from {plan_id: {gw: squad ids}}."""
    hits, captains = hits or {}, captains or {}
    plan_rows, lu_rows = [], []
    for plan_id, by_gw in squads.items():
        for gw, squad in by_gw.items():
            plan_rows.append({"plan_id": plan_id, "gw": gw, "hit_cost": hits.get((plan_id, gw), 0)})
            lu_rows += lineup_rows(plan_id, gw, squad, captains.get((plan_id, gw)))
    plans = pl.DataFrame(plan_rows, schema=PLAN_SCHEMA)
    lineup = pl.DataFrame(lu_rows, schema=LINEUP_SCHEMA)
    if horizon is not None:
        plans = plans.with_columns(pl.lit(horizon, dtype=pl.Int32).alias("horizon"))
        lineup = lineup.with_columns(pl.lit(horizon, dtype=pl.Int32).alias("horizon"))
    return plans, lineup


def hold_only(gws: Sequence[int] = GWS) -> dict[int, list[int]]:
    return dict.fromkeys(gws, HOLD_IDS)


def swap(out_id: int, in_id: int, from_gw: int, gws: Sequence[int] = GWS) -> dict[int, list[int]]:
    """Hold squad with `out_id` replaced by `in_id` from `from_gw` on."""
    replaced = [in_id if p == out_id else p for p in HOLD_IDS]
    return {gw: replaced if gw >= from_gw else HOLD_IDS for gw in gws}


POSITIONS_FRAME = pl.DataFrame(
    {"player_id": list(POSITION), "position": list(POSITION.values())},
    schema={"player_id": pl.Int32, "position": pl.Utf8},
)


def run_plans(plans, lineup, sims=SIMS, team_id=TEAM, n_sims=N_SIMS) -> pl.DataFrame:
    return simulate_plans(plans, lineup, sims, n_sims, FORMATION, team_id, POSITIONS_FRAME)


def row(df: pl.DataFrame, plan_id: str, lo: int, hi: int, horizon: int | None = None) -> dict:
    f = (pl.col("plan_id") == plan_id) & (pl.col("gw_from") == lo) & (pl.col("gw_to") == hi)
    if horizon is not None:
        f &= pl.col("horizon") == horizon
    got = df.filter(f)
    assert got.height == 1
    return got.row(0, named=True)


def parquet_bytes(df: pl.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.write_parquet(buf)
    return buf.getvalue()


# --- the hold row reproduces the phase-2 hold path ----------------------------------------------


def phase2_hold(team_id: int = TEAM) -> pl.DataFrame:
    squad = pl.DataFrame(
        {"player_id": HOLD_IDS, "position": [POSITION[p] for p in HOLD_IDS]},
        schema={"player_id": pl.Int32, "position": pl.Utf8},
    )
    hold_sims = [s for s in SIMS if s.player_id in HOLD_IDS]
    result = simulate_squad(squad, XPTS, hold_sims, GWS[0], GWS[-1], N_SIMS, FORMATION)
    rows, _ = summarise_squad(result, team_id, N_SIMS)
    return rows


def assert_frames_close(a: pl.DataFrame, b: pl.DataFrame, tol: float = 1e-9) -> None:
    assert a.columns == b.columns and a.height == b.height
    assert a.schema == b.schema
    for col in a.columns:
        if a.schema[col] == pl.Float64:
            x, y = a[col].to_numpy(), b[col].to_numpy()
            assert np.allclose(x, y, rtol=0, atol=tol, equal_nan=True), col
        else:
            assert a[col].to_list() == b[col].to_list(), col


@pytest.mark.parametrize("team_id", [TEAM, OTHER_TEAM])
def test_hold_row_matches_the_phase2_hold_path(team_id) -> None:
    plans, lineup = make_plans({"hold": hold_only()})
    got = run_plans(plans, lineup, team_id=team_id)
    want = phase2_hold(team_id)
    assert_frames_close(got, want.sort(got.columns[:5]))
    assert got["horizon"].to_list() == [3, 3, 3, 3]
    assert got.filter(pl.col("gw_from") != pl.col("gw_to"))["gw_to"].to_list() == [15]


def test_hold_from_the_lineup_optimiser_matches_too() -> None:
    """`optimise.lineup.best_lineup` (the producer of `gold.lineup`) gives the same hold rows."""
    squad = pl.DataFrame(
        {"player_id": HOLD_IDS, "position": [POSITION[p] for p in HOLD_IDS]},
        schema={"player_id": pl.Int32, "position": pl.Utf8},
    )
    frames = [
        best_lineup(squad, XPTS, gw, RULES, load_params()).with_columns(
            pl.lit("hold").alias("plan_id")
        )
        for gw in GWS
    ]
    lineup = pl.concat(frames)
    plans = pl.DataFrame(
        [{"plan_id": "hold", "gw": gw, "hit_cost": 0} for gw in GWS], schema=PLAN_SCHEMA
    )
    assert_frames_close(run_plans(plans, lineup), phase2_hold().sort("gw_from", "gw_to"))


def test_hold_has_null_comparisons_and_no_hits() -> None:
    plans, lineup = make_plans({"hold": hold_only()})
    got = run_plans(plans, lineup)
    for c in ("delta_vs_hold_mean", "beats_hold_pct", "worse_than_hold_pct"):
        assert got[c].null_count() == got.height
    assert set(got["hit_cost"]) == {0}
    assert (got["net_after_hits_mean"] == got["xi_mean"]).all()


# --- pairing ------------------------------------------------------------------------------------


def test_a_plan_equal_to_hold_has_zero_delta() -> None:
    plans, lineup = make_plans({"hold": hold_only(), "p1": hold_only()})
    got = run_plans(plans, lineup)
    p1 = got.filter(pl.col("plan_id") == "p1")
    assert p1.height == 4
    assert set(p1["delta_vs_hold_mean"]) == {0.0}
    assert set(p1["beats_hold_pct"]) == {0.0}
    assert set(p1["worse_than_hold_pct"]) == {0.0}
    hold = got.filter(pl.col("plan_id") == "hold")
    assert p1["xi_mean"].to_list() == hold["xi_mean"].to_list()


def test_swapping_a_zero_bench_player_for_a_better_one_beats_hold() -> None:
    """FWD 15 (p_available 0, 0 points, benched) -> FWD 201 (6.5 xpts) from GW13."""
    plans, lineup = make_plans({"hold": hold_only(), "p1": swap(15, 201, 13)})
    got = run_plans(plans, lineup)
    for lo, hi in [(13, 13), (14, 14), (13, 15)]:
        r = row(got, "p1", lo, hi)
        assert r["beats_hold_pct"] >= r["worse_than_hold_pct"]
        assert r["delta_vs_hold_mean"] > 0
        assert r["beats_hold_pct"] + r["worse_than_hold_pct"] <= 1.0
        h = row(got, "hold", lo, hi)
        assert r["delta_vs_hold_mean"] == pytest.approx(r["xi_mean"] - h["xi_mean"], abs=1e-9)
    # club 3 blanks in GW15: the swap changes nothing that GW (both score 0 there)
    gw15 = row(got, "p1", 15, 15)
    assert (gw15["delta_vs_hold_mean"], gw15["beats_hold_pct"]) == (0.0, 0.0)


def test_hits_are_subtracted_per_sim_before_pairing() -> None:
    squads = {"hold": hold_only(), "p1": swap(15, 201, 14)}
    free = run_plans(*make_plans(squads))
    hit = run_plans(*make_plans(squads, hits={("p1", 14): 4}))
    for lo, hi, cost in [(13, 13, 0), (14, 14, 4), (15, 15, 0), (13, 15, 4)]:
        a, b = row(free, "p1", lo, hi), row(hit, "p1", lo, hi)
        assert b["hit_cost"] == cost
        assert b["xi_mean"] == a["xi_mean"]
        assert b["net_after_hits_mean"] == pytest.approx(b["xi_mean"] - cost, abs=1e-12)
        assert b["delta_vs_hold_mean"] == pytest.approx(a["delta_vs_hold_mean"] - cost, abs=1e-9)
    # a 4-point hit flips sims that the swap won by less than 4 into losses
    a, b = row(free, "p1", 14, 14), row(hit, "p1", 14, 14)
    assert b["beats_hold_pct"] < a["beats_hold_pct"]
    assert b["worse_than_hold_pct"] > a["worse_than_hold_pct"]


def test_paired_deltas_use_common_random_numbers() -> None:
    """FWD 15 (never plays) -> FWD 204, last on the bench: the other 14 players' draws are shared,
    so the plans differ only in sims where 204 comes on. With independent draws for each plan
    two squads of ~50 points would almost never tie."""
    plans, lineup = make_plans({"hold": hold_only(), "p1": swap(15, 204, 13)})
    got = run_plans(plans, lineup)
    assert lineup.filter((pl.col("player_id") == 204) & (pl.col("gw") == 13))["role"][0] == "bench"
    for lo, hi in [(13, 13), (14, 14), (13, 15)]:
        p1 = row(got, "p1", lo, hi)
        assert 0 < p1["beats_hold_pct"] + p1["worse_than_hold_pct"] < 0.5
        assert p1["beats_hold_pct"] >= p1["worse_than_hold_pct"]
    # a plan identical to hold until GW14 ties exactly in GW13, and its GW14 row equals the
    # GW14 row of the plan that swapped a week earlier (same draws, same GW14 lineup)
    late = run_plans(*make_plans({"hold": hold_only(), "p1": swap(15, 204, 14)}))
    assert row(late, "p1", 13, 13)["delta_vs_hold_mean"] == 0.0
    assert row(late, "p1", 14, 14) == row(got, "p1", 14, 14)


def test_ties_count_in_neither() -> None:
    assert TIE_TOL < 1e-6
    # GW15: club 3 blanks, so FWD 15 -> FWD 201 is an exact tie in every sim
    plans, lineup = make_plans({"hold": hold_only(), "p1": swap(15, 201, 15)})
    r = row(run_plans(plans, lineup), "p1", 15, 15)
    assert (r["beats_hold_pct"], r["worse_than_hold_pct"]) == (0.0, 0.0)


def test_captain_from_the_lineup_is_simulated() -> None:
    """An armband moved by the lineup frame (e.g. risk_appetite) changes the XI points."""
    base = run_plans(*make_plans({"hold": hold_only(), "p1": hold_only()}))
    moved = run_plans(
        *make_plans({"hold": hold_only(), "p1": hold_only()}, captains={("p1", 13): 3})
    )
    assert row(moved, "p1", 13, 13)["xi_mean"] != row(base, "p1", 13, 13)["xi_mean"]
    assert row(moved, "p1", 14, 14) == row(base, "p1", 14, 14)


# --- horizons -----------------------------------------------------------------------------------


def test_two_horizons_pair_each_plan_with_its_own_hold() -> None:
    p2, l2 = make_plans({"hold": hold_only(GWS[:2]), "p1": swap(15, 201, 13, GWS[:2])}, horizon=2)
    p3, l3 = make_plans(
        {"hold": hold_only(), "p1": swap(11, 202, 14)}, hits={("p1", 14): 4}, horizon=3
    )
    both = run_plans(pl.concat([p3, p2]), pl.concat([l3, l2]))
    alone = pl.concat([run_plans(p2, l2), run_plans(p3, l3)]).sort(both.columns[:5])
    assert both.equals(alone)
    assert both.height == 3 + 4 + 3 + 4
    assert sorted(set(both["horizon"])) == [2, 3]
    # each horizon's p1 against its own hold
    for h, lo, hi in [(2, 13, 14), (3, 13, 15), (3, 14, 14)]:
        p, hold = row(both, "p1", lo, hi, h), row(both, "hold", lo, hi, h)
        want = p["xi_mean"] - p["hit_cost"] - hold["xi_mean"]
        assert p["delta_vs_hold_mean"] == pytest.approx(want, abs=1e-9)
    # common random numbers across horizons: the same hold GW is the same row
    for gw in GWS[:2]:
        a, b = row(both, "hold", gw, gw, 2), row(both, "hold", gw, gw, 3)
        assert {**a, "horizon": 0} == {**b, "horizon": 0}


def test_frames_without_horizon_are_one_horizon() -> None:
    plans, lineup = make_plans({"hold": hold_only()})
    assert run_plans(plans, lineup)["horizon"].to_list() == [3] * 4
    with pytest.raises(ValueError, match="both carry"):
        run_plans(plans.with_columns(pl.lit(3, dtype=pl.Int32).alias("horizon")), lineup)


def test_one_gw_horizon_has_no_horizon_row() -> None:
    plans, lineup = make_plans({"hold": hold_only([13]), "p1": swap(15, 201, 13, [13])})
    got = run_plans(plans, lineup)
    assert got.select("plan_id", "gw_from", "gw_to").rows() == [
        ("hold", 13, 13),
        ("p1", 13, 13),
    ]


# --- determinism --------------------------------------------------------------------------------


def three_plans() -> tuple[pl.DataFrame, pl.DataFrame]:
    return make_plans(
        {
            "hold": hold_only(),
            "p1": swap(15, 201, 13),
            "p2": swap(11, 202, 14),
            "p3": swap(7, 203, 13),
        },
        hits={("p2", 14): 4},
    )


def test_same_seed_gives_a_byte_identical_frame() -> None:
    plans, lineup = three_plans()
    a = run_plans(plans, lineup, sims=_sims(seed=13))
    b = run_plans(plans, lineup, sims=_sims(seed=13))
    assert parquet_bytes(a) == parquet_bytes(b)
    c = run_plans(plans, lineup, sims=_sims(seed=14))
    assert not a.equals(c)


def test_input_order_does_not_change_the_rows() -> None:
    plans, lineup = three_plans()
    a = run_plans(plans, lineup)
    b = run_plans(plans.sample(fraction=1.0, shuffle=True, seed=1), lineup.reverse())
    c = run_plans(
        plans.reverse(), lineup.sample(fraction=1.0, shuffle=True, seed=2), sims=SIMS[::-1]
    )
    assert parquet_bytes(a) == parquet_bytes(b) == parquet_bytes(c)


def test_output_validates_against_the_gold_schema() -> None:
    plans, lineup = three_plans()
    got = run_plans(plans, lineup).with_columns(
        pl.lit("r").alias("run_id"), pl.lit("h").alias("inputs_hash")
    )
    spec = ALL_TABLES["sim_squad"]
    validate(spec, got.select(spec.names))


# --- input checks -------------------------------------------------------------------------------


def test_bad_inputs_fail_loudly() -> None:
    plans, lineup = three_plans()
    with pytest.raises(ValueError, match="no hold plan"):
        run_plans(plans.filter(pl.col("plan_id") != "hold"), lineup)
    with pytest.raises(ValueError, match="covers"):
        run_plans(plans.filter(~((pl.col("plan_id") == "p1") & (pl.col("gw") == 15))), lineup)
    with pytest.raises(ValueError, match="different"):
        run_plans(plans, lineup.filter(~((pl.col("plan_id") == "p1") & (pl.col("gw") == 15))))
    with pytest.raises(ValueError, match="duplicate"):
        run_plans(pl.concat([plans, plans.head(1)]), lineup)
    two_caps = lineup.with_columns(
        pl.when((pl.col("plan_id") == "p1") & (pl.col("gw") == 13) & (pl.col("player_id") == 3))
        .then(True)
        .otherwise(pl.col("is_captain"))
        .alias("is_captain")
    )
    with pytest.raises(ValueError, match="one captain"):
        run_plans(plans, two_caps)
    with pytest.raises(ValueError, match="missing columns"):
        run_plans(plans.drop("hit_cost"), lineup)
    with pytest.raises(ValueError, match=">= 0"):
        run_plans(plans.with_columns(pl.lit(-4, dtype=pl.Int32).alias("hit_cost")), lineup)
    with pytest.raises(ValueError, match="sims"):
        run_plans(plans, lineup, n_sims=N_SIMS + 1)


def test_parse_lineup_orders_the_xi_like_pick_lineup() -> None:
    ids = sorted(HOLD_IDS)
    x = gw_xpts(ids, 13)
    want = pick_lineup([POSITION[p] for p in ids], x, ids, FORMATION)
    rows = pl.DataFrame(lineup_rows("hold", 13, ids), schema=LINEUP_SCHEMA)
    got_ids, got_pos, got, _ = parse_lineup(rows.reverse(), POSITION, FORMATION)
    assert got_ids == tuple(ids) and got_pos == [POSITION[p] for p in ids]
    assert got == want
    # a starter without a known position is refused (formation checks need it)
    with pytest.raises(ValueError, match="no position for starters"):
        parse_lineup(rows, {k: v for k, v in POSITION.items() if k != 8}, FORMATION)
    bad = rows.with_columns(
        pl.when(pl.col("player_id") == 15)
        .then(pl.lit("xi"))
        .otherwise(pl.col("role"))
        .alias("role")
    )
    with pytest.raises(ValueError, match="formation"):
        parse_lineup(bad, POSITION, FORMATION)


# --- run wrapper (decision run against a projection run) ----------------------------------------


@pytest.fixture
def env(data_dir):
    write_silver_stub()
    write_silver_goals()
    write_entry_squad()
    return data_dir


def result_lineup(result, plan_id: str = "hold") -> pl.DataFrame:
    rows = []
    for g in result.gws:
        lu = g.lineup
        bench = {g.player_ids[i]: n for n, i in enumerate(lu.bench, start=1)}
        for i, p in enumerate(g.player_ids):
            rows.append(
                {
                    "plan_id": plan_id,
                    "gw": g.gw,
                    "player_id": p,
                    "role": "bench" if p in bench else "xi",
                    "bench_order": bench.get(p),
                    "is_captain": i == lu.captain,
                    "is_vice": i == lu.vice,
                    "xpts": float(g.xpts[i]),
                }
            )
    return pl.DataFrame(rows, schema=LINEUP_SCHEMA)


def test_sim_plans_reproduces_the_make_sim_hold_rows(env) -> None:
    proj = projection_run()
    run, result = decision_run(proj)
    written = read_gold("sim_squad", run_id=run.run_id)
    assert (written["horizon"] == written["gw_to"].max() - written["gw_from"].min() + 1).all()
    gws = range(run.gw_from, run.gw_to + 1)
    plans = pl.DataFrame(
        [{"plan_id": "hold", "gw": gw, "hit_cost": 0} for gw in gws], schema=PLAN_SCHEMA
    )
    lineup = result_lineup(result)
    got = sim_plans(run, plans, lineup)
    want = written.drop("run_id", "inputs_hash").sort(got.columns[:5])
    assert_frames_close(got, want)

    # a second plan in the same call pairs against that hold; positions come from projections
    lu2 = pl.concat([lineup, result_lineup(result, "p1")])
    plans2 = pl.concat([plans, plans.with_columns(pl.lit("p1").alias("plan_id"))])
    both = sim_plans(run, plans2, lu2)
    assert set(both.filter(pl.col("plan_id") == "p1")["delta_vs_hold_mean"]) == {0.0}


def test_sim_plans_checks_the_run(env) -> None:
    proj = projection_run()
    run, result = decision_run(proj)
    lineup = result_lineup(result)
    plans = pl.DataFrame(
        [{"plan_id": "hold", "gw": gw, "hit_cost": 0} for gw in range(run.gw_from, run.gw_to + 1)],
        schema=PLAN_SCHEMA,
    )
    with pytest.raises(GoldError, match="decision run"):
        sim_plans(proj, plans, lineup)
    late = plans.filter(pl.col("gw") > run.gw_from)
    with pytest.raises(GoldError, match="start at"):
        sim_plans(run, late, lineup.filter(pl.col("gw") > run.gw_from))
