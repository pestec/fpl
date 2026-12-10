"""Lineup IP and captain rule (`optimise/lineup.py`, contract gold-phase3 §4). Offline, seeded."""

from __future__ import annotations

import copy

import numpy as np
import polars as pl
import pytest

from fpl_intel.models import player_points
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.reference_check import DEFAULT_SILVER, load_silver_dir
from fpl_intel.optimise import _constraints
from fpl_intel.optimise._constraints import OptimiseError, SquadRules
from fpl_intel.optimise.lineup import (
    CAPTAIN_COLS,
    LINEUP_COLS,
    best_lineup,
    captain_table,
    set_captain,
)
from fpl_intel.sim.squad import Formation, pick_lineup

RULES = load_rules()
PARAMS = load_params()
SR = SquadRules.from_rules(RULES)
GW = 14

# ids 1-2 GKP, 3-7 DEF, 8-12 MID, 13-15 FWD
POSITIONS = {
    i: p for i, p in enumerate(["GKP"] * 2 + ["DEF"] * 5 + ["MID"] * 5 + ["FWD"] * 3, start=1)
}


def squad_frame(order: list[int] | None = None) -> pl.DataFrame:
    ids = order or sorted(POSITIONS)
    return pl.DataFrame(
        {"player_id": ids, "position": [POSITIONS[i] for i in ids]},
        schema={"player_id": pl.Int32, "position": pl.Utf8},
    )


def xpts_frame(rows: list[tuple[int, int, float]]) -> pl.DataFrame:
    """(player_id, gw, xpts) projection rows; repeat a (player, gw) for a double."""
    return pl.DataFrame(
        rows, schema={"player_id": pl.Int32, "gw": pl.Int32, "xpts": pl.Float64}, orient="row"
    )


def single_gw(xpts: dict[int, float], gw: int = GW) -> pl.DataFrame:
    return xpts_frame([(p, gw, x) for p, x in xpts.items()])


def assert_valid(lu: pl.DataFrame) -> None:
    """Every §4 lineup invariant for one plan-GW."""
    assert lu.schema == pl.Schema(LINEUP_COLS)
    assert lu.height == SR.size and lu["player_id"].is_sorted()
    xi = lu.filter(pl.col("role") == "xi")
    bench = lu.filter(pl.col("role") == "bench").sort("bench_order")
    assert xi.height == SR.xi_size and xi["bench_order"].null_count() == xi.height
    assert bench["bench_order"].to_list() == list(range(1, SR.size - SR.xi_size + 1))
    counts = {p: sum(POSITIONS[i] == p for i in xi["player_id"]) for p in SR.positions}
    for p in SR.positions:
        assert SR.formation_min[p] <= counts[p] <= SR.formation_max[p], counts
    assert lu["formation"].n_unique() == 1 and lu["formation"][0] == SR.formation(counts)
    # bench slot 1 is the bench GK, outfield subs by xpts descending
    assert POSITIONS[bench["player_id"][0]] == "GKP"
    out = bench.slice(1)
    assert all(POSITIONS[i] != "GKP" for i in out["player_id"])
    assert out["xpts"].to_list() == sorted(out["xpts"].to_list(), reverse=True)
    # one captain, one vice, both starting, different players
    assert xi["is_captain"].sum() == 1 and lu["is_captain"].sum() == 1
    assert xi["is_vice"].sum() == 1 and lu["is_vice"].sum() == 1
    assert not (lu["is_captain"] & lu["is_vice"]).any()


def ids_where(lu: pl.DataFrame, expr: pl.Expr) -> list[int]:
    return sorted(lu.filter(expr)["player_id"].to_list())


# --- best_lineup ------------------------------------------------------------------------------


def test_only_3_5_2_is_optimal():
    # 5 strong MIDs, 2 strong FWDs, a weak third FWD, weak DEFs: 3-5-2 is the unique optimum
    x = {1: 5.0, 2: 1.0, 3: 2.3, 4: 2.2, 5: 2.1, 6: 1.0, 7: 0.9}
    x |= {8: 6.0, 9: 6.1, 10: 6.2, 11: 6.3, 12: 6.4, 13: 5.0, 14: 5.1, 15: 0.5}
    lu = best_lineup(squad_frame(), single_gw(x), GW, RULES, PARAMS)
    assert_valid(lu)
    assert lu["formation"][0] == "3-5-2"
    assert ids_where(lu, pl.col("role") == "xi") == [1, 3, 4, 5, 8, 9, 10, 11, 12, 13, 14]
    # captain = highest xpts in the XI, vice = second
    assert ids_where(lu, pl.col("is_captain")) == [12]
    assert ids_where(lu, pl.col("is_vice")) == [11]


def test_double_gw_sums_both_fixtures():
    x = {i: 4.0 for i in POSITIONS}
    rows = [(p, GW, v) for p, v in x.items() if p != 15]
    rows += [(15, GW, 3.0), (15, GW, 2.5)]  # FWD 15 plays twice: 5.5
    rows += [(15, GW + 1, 50.0), (3, GW - 1, 50.0)]  # other GWs are ignored
    lu = best_lineup(squad_frame(), xpts_frame(rows), GW, RULES, PARAMS)
    assert_valid(lu)
    row = lu.filter(pl.col("player_id") == 15).row(0, named=True)
    assert row["xpts"] == pytest.approx(5.5)
    assert row["role"] == "xi" and row["is_captain"]


def test_blank_gw_players_go_to_the_bench():
    # DEF 6, DEF 7, MID 12 and GK 2 have no fixture: 0 xpts, the four bench spots
    blank = {2, 6, 7, 12}
    x = {i: 3.0 + 0.1 * i for i in POSITIONS if i not in blank}
    lu = best_lineup(squad_frame(), single_gw(x), GW, RULES, PARAMS)
    assert_valid(lu)
    assert ids_where(lu, pl.col("role") == "bench") == sorted(blank)
    assert (lu.filter(pl.col("player_id").is_in(list(blank)))["xpts"] == 0.0).all()
    assert lu.filter(pl.col("bench_order") == 1)["player_id"][0] == 2


def test_more_blanks_than_bench_spots_still_gives_a_valid_xi():
    # all five DEFs blank: formation_min DEF still start (with 0 xpts)
    x = {i: 5.0 + 0.1 * i for i in POSITIONS if POSITIONS[i] != "DEF"}
    lu = best_lineup(squad_frame(), single_gw(x), GW, RULES, PARAMS)
    assert_valid(lu)
    # 3 DEF + the best 7 of 5 MID (5.8-6.2) and 3 FWD (6.3-6.5): MID 8 drops out
    assert lu["formation"][0] == "3-4-3"
    starters = lu.filter(pl.col("role") == "xi")
    assert (starters.filter(pl.col("player_id").is_between(3, 7))["xpts"] == 0).all()
    # among equal (zero) DEFs the lower ids start
    assert ids_where(lu, pl.col("player_id").is_between(3, 7) & (pl.col("role") == "xi")) == [
        3,
        4,
        5,
    ]


def test_bench_gk_first_even_when_an_outfielder_scores_less():
    x = {i: 4.0 for i in POSITIONS} | {1: 6.0, 2: 5.9, 6: 1.0, 7: 1.0, 15: 0.5}
    lu = best_lineup(squad_frame(), single_gw(x), GW, RULES, PARAMS)
    assert_valid(lu)
    bench = lu.filter(pl.col("role") == "bench").sort("bench_order")
    # GK 2 first despite 5.9 xpts; then xpts descending, the tie (DEF 6, DEF 7) by lower id
    assert bench["player_id"].to_list()[0] == 2
    assert bench["player_id"].to_list()[1:3] == [6, 7]


def test_ties_break_to_the_lower_player_id():
    # every outfielder 3.0: the tie-break term picks the lowest ids the formation allows
    x = {i: 3.0 for i in POSITIONS}
    lu = best_lineup(squad_frame(), single_gw(x), GW, RULES, PARAMS)
    assert_valid(lu)
    assert ids_where(lu, pl.col("role") == "xi") == [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13]
    assert ids_where(lu, pl.col("is_captain")) == [1]  # equal xpts: lowest id wears the armband
    assert ids_where(lu, pl.col("is_vice")) == [3]


def test_same_inputs_in_any_order_give_identical_output():
    rng = np.random.default_rng(7)
    x = {i: float(v) for i, v in zip(POSITIONS, rng.uniform(0, 8, len(POSITIONS)), strict=True)}
    rows = [(p, GW, v) for p, v in x.items()]
    first = best_lineup(squad_frame(), xpts_frame(rows), GW, RULES, PARAMS)
    again = best_lineup(squad_frame(), xpts_frame(rows), GW, RULES, PARAMS)
    order = [int(i) for i in rng.permutation(sorted(POSITIONS))]
    shuffled = best_lineup(squad_frame(order), xpts_frame(rows[::-1]), GW, RULES, PARAMS)
    assert first.equals(again) and first.equals(shuffled)
    assert first.write_csv() == shuffled.write_csv()  # byte-identical once serialised


def test_agrees_with_pick_lineup_on_random_squads():
    """The IP and `sim/squad.pick_lineup` (formation enumeration) reach the same XI total on
    random squads with blanks. Without ties they pick the same XI, bench order, captain and
    vice. With ties (several 0-xpts blanks) the XI can differ but not its total: within a
    position both prefer the lower id, but across formations `pick_lineup` keeps the first
    shape it enumerates (fewest DEF, then fewest MID) while the IP prefers lower ids."""
    rng = np.random.default_rng(13)
    formation = Formation.from_rules(RULES)
    ids = sorted(POSITIONS)
    positions = [POSITIONS[i] for i in ids]
    ties = same = 0
    for _ in range(25):
        x = rng.gamma(2.0, 2.0, len(ids))
        x[rng.random(len(ids)) < 0.15] = 0.0  # some blanks
        lu = best_lineup(
            squad_frame(), single_gw(dict(zip(ids, x, strict=True))), GW, RULES, PARAMS
        )
        assert_valid(lu)
        ref = pick_lineup(positions, list(x), ids, formation)
        total = lu.filter(pl.col("role") == "xi")["xpts"].sum()
        assert total == pytest.approx(sum(x[i] for i in ref.xi), abs=1e-9)
        if len(set(x.tolist())) < len(ids):
            ties += 1
            continue
        same += 1
        assert ids_where(lu, pl.col("role") == "xi") == sorted(ids[i] for i in ref.xi)
        bench = lu.filter(pl.col("role") == "bench").sort("bench_order")["player_id"].to_list()
        assert bench == [ids[i] for i in ref.bench]
        assert ids_where(lu, pl.col("is_captain")) == [ids[ref.captain]]
        assert ids_where(lu, pl.col("is_vice")) == [ids[ref.vice]]
    assert same >= 5 and ties >= 5  # both branches are exercised (seeded: 9 and 16)


def test_agrees_with_pick_lineup_on_gw13_recorded_squad():
    silver = load_silver_dir(DEFAULT_SILVER)
    proj = player_points.projections(silver, 12, 13, 13, params=PARAMS, rules=RULES).frame
    squad = (
        silver["entry_squad"].filter(pl.col("team_id") == 312597).select("player_id", "position")
    )
    lu = best_lineup(squad, proj.select("player_id", "gw", "xpts"), 13, RULES, PARAMS)
    assert lu.height == squad.height and lu["formation"].n_unique() == 1

    s = squad.sort("player_id")
    ids = s["player_id"].to_list()
    xp = dict(zip(lu["player_id"], lu["xpts"], strict=True))
    ref = pick_lineup(
        s["position"].to_list(), [xp[i] for i in ids], ids, Formation.from_rules(RULES)
    )
    assert ids_where(lu, pl.col("role") == "xi") == sorted(ids[i] for i in ref.xi)
    bench = lu.filter(pl.col("role") == "bench").sort("bench_order")["player_id"].to_list()
    assert bench == [ids[i] for i in ref.bench]
    assert ids_where(lu, pl.col("is_captain")) == [ids[ref.captain]]
    assert ids_where(lu, pl.col("is_vice")) == [ids[ref.vice]]
    # the unprojected squad player (no GW13 row) has 0 xpts and sits on the bench
    zero = lu.filter(pl.col("xpts") == 0)
    assert (zero["role"] == "bench").all()


@pytest.mark.parametrize(
    "squad",
    [
        squad_frame().head(14),  # 14 players
        squad_frame().with_columns(pl.lit("MID").alias("position")),  # wrong quotas
        pl.concat([squad_frame().head(14), squad_frame().head(1)]),  # duplicate id
        squad_frame().drop("position"),
    ],
)
def test_invalid_squads_raise(squad):
    with pytest.raises(ValueError):
        best_lineup(squad, single_gw({1: 1.0}), GW, RULES, PARAMS)


def test_infeasible_formation_raises_without_output():
    rules = copy.deepcopy(RULES)
    rules["squad"]["formation_min"]["FWD"] = 4  # the squad only has 3 FWDs
    rules["squad"]["formation_max"]["FWD"] = 4
    with pytest.raises(OptimiseError):
        best_lineup(squad_frame(), single_gw({i: 1.0 for i in POSITIONS}), GW, rules, PARAMS)


def test_time_limit_comes_from_params(monkeypatch):
    seen: list[float] = []
    real = _constraints.solver

    def spy(limit: float):
        seen.append(limit)
        return real(limit)

    monkeypatch.setattr(_constraints, "solver", spy)
    params = copy.deepcopy(PARAMS)
    params["optimise"]["time_limit_s"] = 11
    best_lineup(squad_frame(), single_gw({i: 1.0 for i in POSITIONS}), GW, RULES, params)
    assert seen == [11.0]


def test_missing_optimise_params_fail_loudly():
    params = {k: v for k, v in PARAMS.items() if k != "optimise"}
    with pytest.raises(KeyError, match="optimise"):
        best_lineup(squad_frame(), single_gw({1: 1.0}), GW, RULES, params)


# --- captain_table ----------------------------------------------------------------------------

# (player_id, mean, haul_pct, blank_pct): ids 8, 9, 10 are the balanced / bold / safe picks;
# 13 would be safest and boldest but is 6th by mean, outside the top 5 candidates.
SIMS = [
    (8, 7.0, 0.20, 0.40),
    (9, 6.5, 0.25, 0.45),
    (10, 6.0, 0.10, 0.20),
    (11, 5.5, 0.12, 0.30),
    (12, 5.0, 0.11, 0.35),
    (13, 4.9, 0.50, 0.10),
    (3, 3.0, 0.02, 0.50),
]


def sim_player(rows=SIMS, gw: int = GW) -> pl.DataFrame:
    out = [
        {
            "player_id": p,
            "gw_from": gw,
            "gw_to": gw,
            "mean": m,
            "haul_pct": h,
            "blank_pct": b,
            "p10": 1.0,
            "p90": m * 2,
        }
        for p, m, h, b in rows
    ]
    # noise: a horizon row and another GW's row for the best player, a non-XI player (2)
    out.append(out[0] | {"gw_to": gw + 5, "mean": 99.0})
    out.append(out[0] | {"gw_from": gw + 1, "gw_to": gw + 1, "mean": 99.0})
    out.append(out[0] | {"player_id": 2, "mean": 50.0})
    return pl.DataFrame(out)


def xi_rows() -> pl.DataFrame:
    # 3-5-2: GK 1, DEF 3-5, every MID, FWD 13-14 start; GK 2 (bench) has a sim row (noise)
    x = {1: 5.0, 2: 1.0, 3: 3.0, 4: 3.0, 5: 3.0, 6: 1.0, 7: 1.0, 15: 0.5}
    x |= {i: 5.0 for i in (8, 9, 10, 11, 12, 13, 14)}
    return best_lineup(squad_frame(), single_gw(x), GW, RULES, PARAMS)


@pytest.mark.parametrize(
    ("appetite", "captain", "vice"),
    [("balanced", 8, 9), ("safe", 10, 8), ("bold", 9, 8)],
)
def test_captain_rule_and_risk_appetite(appetite, captain, vice):
    lu = xi_rows()
    assert 2 not in ids_where(lu, pl.col("role") == "xi")  # bench GK: not a candidate
    table = captain_table(lu, sim_player(), GW, PARAMS, appetite)
    assert table.schema == pl.Schema(CAPTAIN_COLS)
    assert table["player_id"].to_list() == [8, 9, 10, 11, 12]
    assert table["rank"].to_list() == [1, 2, 3, 4, 5]
    assert table.height == PARAMS["optimise"]["captain_candidates"]
    assert ids_where(table, pl.col("pick_balanced")) == [8]
    assert ids_where(table, pl.col("pick_bold")) == [9]
    assert ids_where(table, pl.col("pick_safe")) == [10]
    assert ids_where(table, pl.col("is_captain")) == [captain]
    assert ids_where(table, pl.col("is_vice")) == [vice]
    # the lineup's armbands follow the table
    armed = set_captain(lu, table)
    assert ids_where(armed, pl.col("is_captain")) == [captain]
    assert ids_where(armed, pl.col("is_vice")) == [vice]
    assert armed.drop("is_captain", "is_vice").equals(lu.drop("is_captain", "is_vice"))


def test_captain_ties_break_on_mean_then_player_id():
    rows = [
        (11, 6.0, 0.30, 0.20),  # ties 8 on mean, ties everyone on haul
        (8, 6.0, 0.30, 0.20),
        (9, 5.0, 0.30, 0.20),  # same haul/blank, lower mean
        (10, 5.5, 0.10, 0.20),
    ]
    table = captain_table(xi_rows(), sim_player(rows), GW, PARAMS, "bold")
    assert table["player_id"].to_list() == [8, 11, 10, 9]  # mean desc, then lower id
    # balanced, safe and bold all tie on their metric -> higher mean -> lower id = 8
    for col in ("pick_balanced", "pick_safe", "pick_bold"):
        assert ids_where(table, pl.col(col)) == [8], col
    assert ids_where(table, pl.col("is_vice")) == [11]


def test_candidate_count_comes_from_params_and_unsimulated_players_are_skipped():
    params = copy.deepcopy(PARAMS)
    params["optimise"]["captain_candidates"] = 3
    table = captain_table(xi_rows(), sim_player(), GW, params, "balanced")
    assert table["player_id"].to_list() == [8, 9, 10]
    # only two XI players simulated: two candidates, the vice is the other one
    few = captain_table(xi_rows(), sim_player(SIMS[3:5]), GW, PARAMS, "safe")
    assert few["player_id"].to_list() == [11, 12]
    assert ids_where(few, pl.col("is_captain")) == [11]
    assert ids_where(few, pl.col("is_vice")) == [12]


def test_single_candidate_keeps_a_vice_from_the_lineup():
    lu = xi_rows()
    table = captain_table(lu, sim_player(SIMS[:1]), GW, PARAMS, "balanced")
    assert table["is_vice"].sum() == 0
    armed = set_captain(lu, table)
    assert ids_where(armed, pl.col("is_captain")) == [8]
    assert armed["is_vice"].sum() == 1
    assert ids_where(armed, pl.col("is_vice")) != [8]


def test_captain_table_errors():
    lu = xi_rows()
    with pytest.raises(ValueError, match="risk_appetite"):
        captain_table(lu, sim_player(), GW, PARAMS, "reckless")
    with pytest.raises(ValueError, match="no XI player"):
        captain_table(lu, sim_player(), GW + 3, PARAMS, "balanced")
    table = captain_table(lu, sim_player(), GW, PARAMS, "balanced")
    benched = table.with_columns(pl.col("player_id").replace(8, 2))  # GK 2 is on the bench
    with pytest.raises(ValueError, match="in the XI"):
        set_captain(lu, benched)


def test_captain_table_is_deterministic():
    a = captain_table(xi_rows(), sim_player(), GW, PARAMS, "bold")
    b = captain_table(
        xi_rows(), sim_player().sample(fraction=1.0, shuffle=True, seed=3), GW, PARAMS, "bold"
    )
    assert a.equals(b)
