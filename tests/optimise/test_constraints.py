"""Shared IP pieces (`optimise/_constraints.py`): every constraint on small hand-checkable cases."""

from __future__ import annotations

import copy

import pulp
import pytest

from fpl_intel.models.config import load_rules
from fpl_intel.optimise import _constraints as C

RULES = load_rules()
SR = C.SquadRules.from_rules(RULES)
LIMIT = 30


def pool() -> tuple[dict[int, str], dict[int, int], dict[int, float]]:
    """19 players: one spare per position. Club 1 owns the four best MIDs (ids 8-11)."""
    positions: dict[int, str] = {}
    clubs: dict[int, int] = {}
    value: dict[int, float] = {}
    pid = 0
    for pos, n in SR.positions.items():
        for k in range(n + 1):
            pid += 1
            positions[pid] = pos
            clubs[pid] = 100 + pid  # everyone on his own club ...
            value[pid] = 1.0 + 0.1 * k
    mids = [p for p, q in positions.items() if q == "MID"]
    for p in mids[:4]:
        clubs[p] = 1  # ... except four MIDs on club 1
        value[p] = 10.0
    return positions, clubs, value


def test_squad_rules_come_from_rules_yaml():
    sq = RULES["squad"]
    assert SR.size == sq["size"] and dict(SR.positions) == sq["positions"]
    assert SR.max_per_club == sq["max_per_club"] and SR.xi_size == sq["starting_xi"]
    assert SR.outfield == ("DEF", "MID", "FWD")
    assert SR.formation({"GKP": 1, "DEF": 3, "MID": 4, "FWD": 3}) == "3-4-3"


@pytest.mark.parametrize(
    "edit",
    [
        lambda s: s["positions"].update(FWD=4),  # quotas no longer sum to 15
        lambda s: s["formation_min"].update(DEF=6),  # min > max
        lambda s: s.update(starting_xi=20),  # XI larger than the max formation
    ],
)
def test_inconsistent_rules_are_rejected(edit):
    bad = copy.deepcopy(RULES)
    edit(bad["squad"])
    with pytest.raises(ValueError):
        C.SquadRules.from_rules(bad)


def test_squad_quotas_and_three_per_club():
    positions, clubs, value = pool()
    prob = pulp.LpProblem("squad", pulp.LpMaximize)
    pick = C.binaries(prob, "pick", positions)
    prob += pulp.lpSum(value[i] * pick[i] for i in positions)
    C.add_squad(prob, pick, positions, clubs, SR, "t")
    res = C.solve(prob, LIMIT)
    got = C.chosen(pick)
    assert res.status == C.OPTIMAL and res.gap == 0.0
    assert len(got) == SR.size
    assert {p: sum(positions[i] == p for i in got) for p in SR.positions} == dict(SR.positions)
    # four 10-point MIDs on club 1, but only max_per_club of them fit
    assert sum(clubs[i] == 1 for i in got) == SR.max_per_club
    # hand-check: best 2 GK (1.2 + 1.1), 5 DEF (5 of 6), 3 club-1 MIDs + 2 others, 3 FWD
    expected = (1.2 + 1.1) + (1.5 + 1.4 + 1.3 + 1.2 + 1.1) + (30 + 1.5 + 1.4) + (1.3 + 1.2 + 1.1)
    assert res.objective == pytest.approx(expected)


def test_xi_is_inside_the_squad_and_the_formation_bounds():
    positions, clubs, value = pool()
    prob = pulp.LpProblem("xi", pulp.LpMaximize)
    pick = C.binaries(prob, "pick", positions)
    xi = C.binaries(prob, "xi", positions)
    # only the XI scores: the squad is free except for its own rules
    prob += pulp.lpSum(value[i] * xi[i] for i in positions)
    C.add_squad(prob, pick, positions, clubs, SR, "t")
    C.add_xi(prob, xi, positions, SR, "t", pick=pick)
    C.solve(prob, LIMIT)
    squad, starters = set(C.chosen(pick)), C.chosen(xi)
    assert set(starters) <= squad and len(starters) == SR.xi_size
    for pos in SR.positions:
        n = sum(positions[i] == pos for i in starters)
        assert SR.formation_min[pos] <= n <= SR.formation_max[pos]
    # the three club-1 MIDs (10 each) start; only one GK can
    assert sum(clubs[i] == 1 for i in starters) == SR.max_per_club
    assert sum(positions[i] == "GKP" for i in starters) == 1


def test_formation_minimum_forces_a_weak_position():
    # every DEF scores 0, everyone else 5: the XI still has formation_min DEF and no more
    positions = {i: p for i, p in enumerate(["GKP"] * 2 + ["DEF"] * 5 + ["MID"] * 5 + ["FWD"] * 3)}
    value = {i: (0.0 if p == "DEF" else 5.0) for i, p in positions.items()}
    prob = pulp.LpProblem("min", pulp.LpMaximize)
    xi = C.binaries(prob, "xi", positions)
    prob += pulp.lpSum(value[i] * xi[i] for i in positions)
    C.add_xi(prob, xi, positions, SR, "t")
    C.solve(prob, LIMIT)
    got = C.chosen(xi)
    assert sum(positions[i] == "DEF" for i in got) == SR.formation_min["DEF"]


def test_captain_and_vice_come_from_the_xi_and_differ():
    ids = [1, 2, 3, 4]
    prob = pulp.LpProblem("cap", pulp.LpMaximize)
    xi = C.binaries(prob, "xi", ids)
    cap = C.binaries(prob, "cap", ids)
    vice = C.binaries(prob, "vice", ids)
    # the XI is fixed to {1, 2, 3}; player 4 would be the best captain but does not start
    for i in ids:
        prob += xi[i] == (1 if i != 4 else 0), f"fix_{i}"
    weight = {1: 1.0, 2: 3.0, 3: 2.0, 4: 9.0}
    prob += pulp.lpSum(weight[i] * cap[i] + weight[i] * vice[i] for i in ids)
    C.add_captaincy(prob, cap, xi, "t", vice=vice)
    C.solve(prob, LIMIT)
    assert C.chosen(cap) in ([2], [3]) and C.chosen(vice) in ([2], [3])
    assert C.chosen(cap) != C.chosen(vice)


def test_tie_break_is_one_epsilon_per_id_rank():
    eps = C.tie_break([30, 10, 20])
    assert eps[10] < eps[20] < eps[30]
    assert eps[10] == C.TIE_BREAK and max(eps.values()) == 3 * C.TIE_BREAK
    assert C.tie_break([10, 20, 30]) == eps  # order of the input does not matter


@pytest.mark.parametrize(
    ("status", "sol_status", "expected"),
    [
        (pulp.LpStatusOptimal, pulp.LpSolutionOptimal, C.OPTIMAL),
        (pulp.LpStatusOptimal, pulp.LpSolutionIntegerFeasible, C.TIME_LIMIT),
        (pulp.LpStatusNotSolved, pulp.LpSolutionIntegerFeasible, C.TIME_LIMIT),
    ],
)
def test_classify_feasible_outcomes(status, sol_status, expected):
    assert C.classify(status, sol_status) == expected


@pytest.mark.parametrize(
    ("status", "sol_status"),
    [
        (pulp.LpStatusNotSolved, pulp.LpSolutionNoSolutionFound),  # time limit, nothing found
        (pulp.LpStatusInfeasible, pulp.LpSolutionInfeasible),
        (pulp.LpStatusUnbounded, pulp.LpSolutionUnbounded),
        (pulp.LpStatusUndefined, pulp.LpSolutionNoSolutionFound),
    ],
)
def test_classify_raises_without_a_feasible_solution(status, sol_status):
    with pytest.raises(C.OptimiseError):
        C.classify(status, sol_status)


def test_infeasible_problem_raises():
    prob = pulp.LpProblem("bad", pulp.LpMaximize)
    x = C.binaries(prob, "x", [1])
    prob += x[1]
    prob += x[1] >= 2, "impossible"
    with pytest.raises(C.OptimiseError, match="no feasible solution"):
        C.solve(prob, LIMIT)


def test_solver_settings_follow_contract():
    s = C.solver(7)
    assert isinstance(s, pulp.PULP_CBC_CMD)
    assert s.msg is False and s.timeLimit == 7.0
    assert s.optionsDict.get("threads") is None  # serial default; -threads 1 crashes CBC (T3a)
