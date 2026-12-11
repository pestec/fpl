"""T5 runtime: 6 plans x 6 GWs x 5,000 sims on the ~700-player synthetic league (target <= 10 s).

About 0.4 s on the laptop, so not marked slow."""

from __future__ import annotations

import time

import polars as pl

from fpl_intel.models.config import load_rules
from fpl_intel.sim import montecarlo as mc
from fpl_intel.sim.plans import simulate_plans
from fpl_intel.sim.squad import Formation, pick_lineup
from tests.sim.conftest import config, projections, rates
from tests.sim.test_performance import (
    GWS,
    N_CLUBS,
    N_SIMS,
    league_fixtures,
    league_projections,
)

FORMATION = Formation.from_rules(load_rules())
# club * 100 + j; position = ("GKP", "DEF", "DEF", "MID", "MID", "FWD")[j % 6]; starters j < 14
HOLD = [100, 200, 301, 402, 501, 602, 701, 803, 904, 1003, 1104, 1203, 1305, 1405, 1505]
# plan -> [(out, in, from_gw)]
SWAPS = {
    "p1": [(1505, 1611, 13)],
    "p2": [(701, 1707, 13), (1203, 1809, 15)],
    "p3": [(1104, 1909, 14)],
    "p4": [(100, 2006, 13), (1405, 1711, 16)],
    "p5": [(301, 1601, 17)],
}


def squads() -> dict[str, dict[int, list[int]]]:
    out = {"hold": dict.fromkeys(GWS, HOLD)}
    for plan, swaps in SWAPS.items():
        by_gw = {}
        for gw in GWS:
            squad = list(HOLD)
            for old, new, start in swaps:
                if gw >= start:
                    squad[squad.index(old)] = new
            by_gw[gw] = squad
        out[plan] = by_gw
    return out


def frames(sims: list[mc.PlayerSim], positions: dict[int, str]):
    mean = {(s.player_id, gw): float(s.mean_points[j]) for s in sims for j, gw in enumerate(s.gws)}
    plan_rows, lu_rows = [], []
    for plan, by_gw in squads().items():
        for gw, squad in by_gw.items():
            plan_rows.append({"plan_id": plan, "gw": gw, "hit_cost": 4 if plan == "p2" else 0})
            ids = sorted(squad)
            x = [mean.get((p, gw), 0.0) for p in ids]
            lu = pick_lineup([positions[p] for p in ids], x, ids, FORMATION)
            bench = {ids[i]: n for n, i in enumerate(lu.bench, start=1)}
            lu_rows += [
                {
                    "plan_id": plan,
                    "gw": gw,
                    "player_id": p,
                    "role": "bench" if p in bench else "xi",
                    "bench_order": bench.get(p),
                    "is_captain": i == lu.captain,
                    "is_vice": i == lu.vice,
                    "xpts": x[i],
                }
                for i, p in enumerate(ids)
            ]
    plans = pl.DataFrame(
        plan_rows, schema={"plan_id": pl.Utf8, "gw": pl.Int32, "hit_cost": pl.Int32}
    )
    lineup = pl.DataFrame(
        lu_rows,
        schema={
            "plan_id": pl.Utf8,
            "gw": pl.Int32,
            "player_id": pl.Int32,
            "role": pl.Utf8,
            "bench_order": pl.Int32,
            "is_captain": pl.Boolean,
            "is_vice": pl.Boolean,
            "xpts": pl.Float64,
        },
    )
    return plans, lineup


def test_six_plans_six_gws_5000_sims_within_target() -> None:
    fixtures = league_fixtures()
    proj = projections(league_projections(fixtures))
    fx = rates(fixtures)
    played = dict.fromkeys(range(1, N_CLUBS + 1), 12)
    ids = sorted({p for by_gw in squads().values() for s in by_gw.values() for p in s})
    positions = dict(proj.select("player_id", "position").unique().rows())

    start = time.perf_counter()
    # what `sim_plans` does: regenerate only the lineup players' keyed draws from the league
    sims = list(mc.simulate_players(proj, fx, played, config(n_sims=N_SIMS, seed=13), ids))
    drawn = time.perf_counter() - start
    plans, lineup = frames(sims, positions)
    t0 = time.perf_counter()
    out = simulate_plans(plans, lineup, sims, N_SIMS, FORMATION, 312597)
    simulated = time.perf_counter() - t0
    total = drawn + simulated
    print(
        f"\nplans: {len(ids)} players' draws {drawn:.2f}s, 6 plans x 6 GWs x {N_SIMS} sims "
        f"{simulated:.2f}s, total {total:.2f}s"
    )
    assert out.height == 6 * 7
    assert out.filter(pl.col("plan_id") != "hold")["delta_vs_hold_mean"].null_count() == 0
    assert total < 10.0
