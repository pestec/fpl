"""Shared integer-programming pieces for the optimisers (contract `gold-phase3.md` §1, §3, §4).

Every optimiser (lineup T2, transfers T3a, chips T4) builds a PuLP problem from the same parts:

- `SquadRules.from_rules(rules)`: `config/rules.yaml: squad` (squad composition, max per club,
  XI size, formation bounds, captain multiplier). Nothing here is a literal FPL rule.
- `binaries(prob_tag, ids)`: one binary variable per player id, named `{tag}_{id}`.
- `add_squad(...)`: a 15-man squad with the position quotas and at most `max_per_club` per club.
- `add_xi(...)`: an XI of `starting_xi` players inside `formation_min..formation_max`, optionally
  drawn from a squad (`xi <= pick`).
- `add_captaincy(...)`: exactly one captain (and optionally one vice, distinct) from the XI.
- `tie_break(ids)`: the deterministic objective perturbation of §1 (lower id wins a tie).
- `solve(prob, time_limit_s)`: CBC with `threads=1`, msg off and the time limit; returns
  `SolveResult(status, gap)` with status `optimal` / `time_limit`, and raises `OptimiseError`
  when there is no feasible solution (callers never write partial output).

Variables are keyed by `player_id`; `positions` / `clubs` map player id to `GKP/DEF/MID/FWD` and
club id. Constraint names carry the caller's `tag`, so one problem can hold several GWs
(`tag = f"g{gw}"`).
"""

from __future__ import annotations

import warnings
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pulp

GKP = "GKP"  # the goalkeeper position label (silver `players.position`)

# Contract §1: ties are broken by an objective term of -TIE_BREAK x rank(player_id), rank 1 = the
# lowest id. The step must stay above CLP's reduced-cost tolerance (1e-7): a step of 1e-6 / n was
# tried and CBC ignored it. One player's perturbation is at most n x TIE_BREAK (1.5e-5 for a
# 15-man squad), far below any xpts difference the model resolves.
TIE_BREAK = 1e-6

OPTIMAL = "optimal"
TIME_LIMIT = "time_limit"


class OptimiseError(RuntimeError):
    """The solver found no feasible solution (infeasible, unbounded, or none within the limit)."""


@dataclass(frozen=True)
class SquadRules:
    """`rules.yaml: squad`, the part every optimiser needs."""

    size: int
    positions: Mapping[str, int]  # squad quota per position, e.g. {GKP: 2, DEF: 5, ...}
    max_per_club: int
    xi_size: int
    formation_min: Mapping[str, int]
    formation_max: Mapping[str, int]
    captain_multiplier: float

    @classmethod
    def from_rules(cls, rules: Mapping[str, Any]) -> SquadRules:
        sq = rules["squad"]
        quota = {str(p): int(n) for p, n in sq["positions"].items()}
        lo = {p: int(sq["formation_min"][p]) for p in quota}
        hi = {p: int(sq["formation_max"][p]) for p in quota}
        out = cls(
            size=int(sq["size"]),
            positions=quota,
            max_per_club=int(sq["max_per_club"]),
            xi_size=int(sq["starting_xi"]),
            formation_min=lo,
            formation_max=hi,
            captain_multiplier=float(sq["captain_multiplier"]),
        )
        if sum(quota.values()) != out.size:
            raise ValueError(f"squad quotas {quota} do not add up to size {out.size}")
        if any(lo[p] > hi[p] for p in quota) or not (
            sum(lo.values()) <= out.xi_size <= sum(hi.values())
        ):
            raise ValueError(f"inconsistent formation rules: min {lo}, max {hi}, XI {out.xi_size}")
        if GKP not in quota:
            raise ValueError(f"rules.yaml squad.positions has no {GKP}")
        return out

    @property
    def outfield(self) -> tuple[str, ...]:
        """Outfield positions in rules order (the formation string's order)."""
        return tuple(p for p in self.positions if p != GKP)

    def formation(self, counts: Mapping[str, int]) -> str:
        """`3-4-3` style label from XI counts per position (outfield, rules order)."""
        return "-".join(str(int(counts.get(p, 0))) for p in self.outfield)


@dataclass(frozen=True)
class SolveResult:
    status: str  # OPTIMAL or TIME_LIMIT
    gap: float | None  # 0.0 when optimal; None when CBC stopped on time (gap not reported)
    objective: float


def binaries(prob: pulp.LpProblem, tag: str, ids: Iterable[int]) -> dict[int, pulp.LpVariable]:
    """One binary per player id on `prob`, named `{tag}_{id}` (created in sorted-id order).

    Uses `LpProblem.add_variable`, the variable API PuLP 4 keeps."""
    return {int(i): prob.add_variable(f"{tag}_{int(i)}", cat="Binary") for i in sorted(ids)}


def add_squad(
    prob: pulp.LpProblem,
    pick: Mapping[int, pulp.LpVariable],
    positions: Mapping[int, str],
    clubs: Mapping[int, int],
    rules: SquadRules,
    tag: str,
) -> None:
    """`pick` is a valid squad: `size` players, the quota per position, <= max_per_club per club."""
    prob += pulp.lpSum(pick.values()) == rules.size, f"{tag}_squad_size"
    for pos, n in rules.positions.items():
        prob += (
            pulp.lpSum(v for i, v in pick.items() if positions[i] == pos) == n,
            (f"{tag}_squad_{pos}"),
        )
    for club in sorted({int(clubs[i]) for i in pick}):
        members = [v for i, v in pick.items() if int(clubs[i]) == club]
        if len(members) > rules.max_per_club:
            prob += pulp.lpSum(members) <= rules.max_per_club, f"{tag}_club_{club}"


def add_xi(
    prob: pulp.LpProblem,
    xi: Mapping[int, pulp.LpVariable],
    positions: Mapping[int, str],
    rules: SquadRules,
    tag: str,
    pick: Mapping[int, pulp.LpVariable] | None = None,
) -> None:
    """`xi` is a valid XI: `starting_xi` players, formation_min <= count <= formation_max per
    position; with `pick`, only squad players start (`xi[i] <= pick[i]`)."""
    prob += pulp.lpSum(xi.values()) == rules.xi_size, f"{tag}_xi_size"
    for pos in rules.positions:
        count = pulp.lpSum(v for i, v in xi.items() if positions[i] == pos)
        prob += count >= rules.formation_min[pos], f"{tag}_xi_min_{pos}"
        prob += count <= rules.formation_max[pos], f"{tag}_xi_max_{pos}"
    if pick is not None:
        for i, v in xi.items():
            prob += v <= pick[i], f"{tag}_xi_in_squad_{i}"


def add_captaincy(
    prob: pulp.LpProblem,
    captain: Mapping[int, pulp.LpVariable],
    xi: Mapping[int, pulp.LpVariable],
    tag: str,
    vice: Mapping[int, pulp.LpVariable] | None = None,
) -> None:
    """One captain from the XI; with `vice`, one vice too, in the XI and not the captain."""
    prob += pulp.lpSum(captain.values()) == 1, f"{tag}_one_captain"
    if vice is not None:
        prob += pulp.lpSum(vice.values()) == 1, f"{tag}_one_vice"
    for i, c in captain.items():
        if vice is None:
            prob += c <= xi[i], f"{tag}_captain_in_xi_{i}"
        else:
            prob += c + vice[i] <= xi[i], f"{tag}_armband_in_xi_{i}"


def tie_break(ids: Sequence[int] | Iterable[int]) -> dict[int, float]:
    """Per player id, the cost subtracted from his objective coefficient: TIE_BREAK x rank,
    rank 1 = lowest id. Among equal xpts the lower id is preferred (as `sim/squad.pick_lineup`
    within a position). Pass only the ids of the problem: the bound grows with their number."""
    ordered = sorted({int(i) for i in ids})
    return {pid: TIE_BREAK * (r + 1) for r, pid in enumerate(ordered)}


def classify(status: int, sol_status: int) -> str:
    """PuLP's (status, sol_status) after a CBC run -> OPTIMAL / TIME_LIMIT, or raise."""
    if status == pulp.LpStatusOptimal and sol_status == pulp.LpSolutionOptimal:
        return OPTIMAL
    if sol_status == pulp.LpSolutionIntegerFeasible:
        return TIME_LIMIT
    raise OptimiseError(
        f"solver found no feasible solution: status {pulp.LpStatus.get(status, status)!r}, "
        f"solution {pulp.LpSolution.get(sol_status, sol_status)!r}"
    )


def solver(time_limit_s: float) -> pulp.LpSolver:
    """CBC as contract §1: one thread (deterministic), msg off, the params time limit.

    One thread is CBC's default (serial branch and bound), so no `threads` option is passed: the
    bundled Windows CBC 2.10 crashes ("Error while trying to execute") with `-threads 1` as soon
    as it has to branch (found by T3a on a 3-GW transfer IP; lineup IPs solve at the root and never
    hit it). The test `test_solver_settings_follow_contract` pins this.

    PuLP is pinned to 3.x (`pyproject.toml`), whose wheel bundles CBC (`PULP_CBC_CMD`). PuLP 3.3
    warns that PuLP 4 drops it for `COIN_CMD` + the `pulp[cbc]` extra; the warning is silenced
    here and the switch belongs to the PuLP 4 upgrade."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return pulp.PULP_CBC_CMD(msg=False, timeLimit=float(time_limit_s))


def solve(prob: pulp.LpProblem, time_limit_s: float) -> SolveResult:
    """Solve with `solver(time_limit_s)`; raises `OptimiseError` without a feasible solution."""
    try:
        prob.solve(solver(time_limit_s))
    except pulp.PulpSolverError as exc:  # CBC crashed or wrote no solution file
        raise OptimiseError(f"solver error: {exc}") from exc
    status = classify(prob.status, prob.sol_status)
    value = pulp.value(prob.objective)
    return SolveResult(
        status=status,
        gap=0.0 if status == OPTIMAL else None,
        objective=float(value) if value is not None else 0.0,
    )


def chosen(variables: Mapping[int, pulp.LpVariable]) -> list[int]:
    """Ids whose binary is 1 in the solution (sorted)."""
    return sorted(i for i, v in variables.items() if (v.value() or 0.0) > 0.5)
