"""Simulate every transfer plan with paired deltas vs hold (contract `gold-phase3.md` §5, v0.5).

`simulate_plans(plans, lineup, sims, positions, n_sims, formation, team_id)` is the pure core;
`sim_plans(run, plans, lineup, ...)` regenerates the player draws of a decision run's projection
run and calls it. Neither writes gold (the decision-run wiring is T6).

**Inputs.** `plans`: `gold.plans` rows (`plan_id`, `gw`, `hit_cost`, and `horizon` once T3c
lands). `lineup`: `gold.lineup` rows (`plan_id`, `gw`, `player_id`, `role`, `bench_order`,
`is_captain`, `is_vice`, `xpts`, and `horizon`). Both frames may hold several horizons; a frame
without `horizon` is one horizon of as many GWs as it covers. The squad, XI, bench order, captain
and vice of every (horizon, plan, GW) are read from `lineup`, never re-picked: the squad changes
between GWs and the armband may follow `risk_appetite` rather than xpts.

**Per sim** (as phase-2 §8 and `fpl_intel.sim.squad`): the XI weights with autosubs and the vice
fallback (`squad.xi_weights`) are applied to the players' event points and expected bonus. The
XI order inside a position follows `pick_lineup` (xpts descending, then player id), so a hold
lineup that matches `pick_lineup` reproduces the phase-2 hold path exactly.

**Common random numbers.** Every player's draws come from the phase-2 §9 keyed streams, so the
same player in the same fixture has the same draw in every plan and every horizon, and the
comparison with hold is paired per sim. For each plan other than `hold`, per window:
``delta = (plan XI points + bonus − plan hits) − (hold XI points + bonus − hold hits)`` per sim;
``delta_vs_hold_mean`` is its mean, ``beats_hold_pct`` / ``worse_than_hold_pct`` the share of sims
with ``delta > TIE_TOL`` / ``delta < −TIE_TOL`` (ties count in neither). Each plan is paired with
the hold of **its own horizon**.

**Windows** per (horizon, plan): each single GW, plus the whole horizon when it has more than
one GW. ``hit_cost`` = Σ of the plan's `hit_cost` over the window's GWs and
``net_after_hits_mean = xi_mean − hit_cost``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
import polars as pl

from fpl_intel.sim import pipeline
from fpl_intel.sim.montecarlo import POSITIONS, PlayerSim
from fpl_intel.sim.squad import (
    HOLD,
    SIM_SQUAD_COLS,
    Formation,
    Lineup,
    sim_squad_row,
    xi_weights,
)
from fpl_intel.transform.gold import provenance
from fpl_intel.transform.gold.runs import GoldError, RunContext

# |delta| at or below this is a tie: a numerical tolerance for float sums, not a tunable.
TIE_TOL = 1e-9

PLAN_COLS = ("plan_id", "gw", "hit_cost")
LINEUP_COLS = ("plan_id", "gw", "player_id", "role", "bench_order", "is_captain", "is_vice", "xpts")
XI_ROLE, BENCH_ROLE = "xi", "bench"


def _with_horizon(plans: pl.DataFrame, lineup: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Both frames with an Int32 `horizon`; a pair without one is a single horizon."""
    has = ("horizon" in plans.columns, "horizon" in lineup.columns)
    if has[0] != has[1]:
        raise ValueError("plans and lineup must both carry `horizon` or both omit it")
    if not has[0]:
        n = plans["gw"].n_unique()
        plans = plans.with_columns(pl.lit(n, dtype=pl.Int32).alias("horizon"))
        lineup = lineup.with_columns(pl.lit(n, dtype=pl.Int32).alias("horizon"))
    return plans, lineup


def _check_columns(df: pl.DataFrame, cols: Iterable[str], name: str) -> None:
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError(f"{name} is missing columns {missing}")
    if (
        df.select(pl.any_horizontal(pl.col(c).is_null() for c in cols if c != "bench_order"))
        .sum()
        .item()
    ):
        raise ValueError(f"{name} has nulls")


def parse_lineup(
    rows: pl.DataFrame, positions: Mapping[int, str], formation: Formation
) -> tuple[tuple[int, ...], list[str], Lineup, np.ndarray]:
    """(squad ids ascending, their positions, `Lineup` indices, xpts) of one plan-GW's rows.

    XI order: by position (rules order), then xpts descending, then player id (as
    `pick_lineup`); bench in `bench_order`. `positions` must cover every starter; a bench player
    missing from it (no sim, so he never plays) is left off the bench and gets position "".
    Raises `ValueError` on an inconsistent lineup.
    """
    rows = rows.sort("player_id")
    ids = tuple(int(p) for p in rows["player_id"])
    if len(set(ids)) != len(ids):
        raise ValueError("lineup has duplicate players")
    xpts = rows["xpts"].cast(pl.Float64).to_numpy().copy()
    roles = rows["role"].to_list()
    if set(roles) - {XI_ROLE, BENCH_ROLE}:
        raise ValueError(f"unknown lineup roles {sorted(set(roles) - {XI_ROLE, BENCH_ROLE})}")
    unknown = [p for p, r in zip(ids, roles, strict=True) if p not in positions and r == XI_ROLE]
    if unknown:
        raise ValueError(f"no position for starters {unknown}")
    pos = [positions.get(p, "") for p in ids]
    order = {p: i for i, p in enumerate(POSITIONS)}
    xi = sorted(
        (i for i in range(len(ids)) if roles[i] == XI_ROLE),
        key=lambda i: (order[pos[i]], -float(xpts[i]), ids[i]),
    )
    counts = {p: sum(pos[i] == p for i in xi) for p in POSITIONS}
    if not formation.valid(counts):
        raise ValueError(f"lineup XI {counts} is not a valid formation")
    bench_rows = [(rows["bench_order"][i], i) for i in range(len(ids)) if roles[i] == BENCH_ROLE]
    slots = [b for b, _ in bench_rows]
    if any(b is None for b in slots) or len(set(slots)) != len(slots):
        raise ValueError("bench players need distinct bench_order values")
    # a bench player with no known position has no sim (callers merge every sim's position), so he
    # never plays and never comes on: leaving him off the bench changes no weight
    bench = tuple(i for _, i in sorted(bench_rows) if pos[i])
    caps = [i for i in range(len(ids)) if rows["is_captain"][i]]
    vices = [i for i in range(len(ids)) if rows["is_vice"][i]]
    if len(caps) != 1 or len(vices) != 1 or caps[0] == vices[0]:
        raise ValueError("a lineup needs exactly one captain and one other vice-captain")
    if caps[0] not in xi or vices[0] not in xi:
        raise ValueError("captain and vice must be in the XI")
    return ids, pos, Lineup(tuple(xi), bench, caps[0], vices[0]), xpts


class _Draws:
    """Per (player, GW) event points, expected bonus and minutes; zeros for a player without a
    sim (not available / no fixture) or a GW he has no fixture in."""

    def __init__(self, sims: Iterable[PlayerSim], n_sims: int) -> None:
        self.n = n_sims
        self.by: dict[tuple[int, int], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        self.positions: dict[int, str] = {}
        for sim in sims:
            if sim.points.shape[1] != n_sims:
                raise ValueError(
                    f"player {sim.player_id}: {sim.points.shape[1]} sims, not {n_sims}"
                )
            self.positions[sim.player_id] = sim.position
            for j, gw in enumerate(sim.gws):
                self.by[(sim.player_id, gw)] = (sim.points[j], sim.bonus[j], sim.minutes[j])

    def stack(self, ids: tuple[int, ...], gw: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        pts = np.zeros((len(ids), self.n))
        bonus = np.zeros((len(ids), self.n))
        mins = np.zeros((len(ids), self.n))
        for i, pid in enumerate(ids):
            got = self.by.get((pid, gw))
            if got is not None:
                pts[i], bonus[i], mins[i] = got
        return pts, bonus, mins


def _plan_gws(plans: pl.DataFrame) -> dict[tuple[int, str], list[int]]:
    out: dict[tuple[int, str], list[int]] = {}
    for h, plan_id, gw in plans.select("horizon", "plan_id", "gw").sort("gw").rows():
        out.setdefault((int(h), str(plan_id)), []).append(int(gw))
    return out


def _check_plans(plans: pl.DataFrame, lineup: pl.DataFrame) -> dict[tuple[int, str], list[int]]:
    if plans.select("horizon", "plan_id", "gw").is_duplicated().any():
        raise ValueError("plans has duplicate (horizon, plan_id, gw) rows")
    gws = _plan_gws(plans)
    for (h, plan_id), g in gws.items():
        if g != list(range(g[0], g[0] + len(g))):
            raise ValueError(f"plan {plan_id} (horizon {h}) GWs {g} are not consecutive")
        if (h, HOLD) not in gws:
            raise ValueError(f"horizon {h} has no hold plan")
        if g != gws[(h, HOLD)]:
            raise ValueError(
                f"plan {plan_id} (horizon {h}) covers {g}, hold covers {gws[(h, HOLD)]}"
            )
    have = {
        (int(h), str(p), int(gw))
        for h, p, gw in lineup.select("horizon", "plan_id", "gw").unique().rows()
    }
    need = {(h, p, gw) for (h, p), g in gws.items() for gw in g}
    if have != need:
        raise ValueError(
            f"lineup and plans cover different (horizon, plan, GW)s: "
            f"missing {sorted(need - have)[:5]}, extra {sorted(have - need)[:5]}"
        )
    return gws


def simulate_plans(
    plans: pl.DataFrame,
    lineup: pl.DataFrame,
    sims: Iterable[PlayerSim],
    n_sims: int,
    formation: Formation,
    team_id: int,
    positions: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """`gold.sim_squad` rows (no run_id / inputs_hash) for every (horizon, plan, window).

    `sims`: `PlayerSim`s covering (at least) every simulated lineup player over the plans' GWs,
    all from one keyed-stream simulation (same seed, same first GW). `positions`
    (`player_id`, `position`) adds positions for lineup players without a sim; a sim's own
    position is used otherwise. Sorted by (team_id, horizon, plan_id, gw_from, gw_to).
    """
    plans, lineup = _with_horizon(plans, lineup)
    _check_columns(plans, (*PLAN_COLS, "horizon"), "plans")
    _check_columns(lineup, (*LINEUP_COLS, "horizon"), "lineup")
    gws = _check_plans(plans, lineup)
    draws = _Draws(sims, n_sims)
    pos: dict[int, str] = {}
    if positions is not None:
        pos.update(
            {int(p): str(q) for p, q in positions.select("player_id", "position").unique().rows()}
        )
    pos.update(draws.positions)
    hits = {
        (int(h), str(p), int(gw)): int(c)
        for h, p, gw, c in plans.select("horizon", "plan_id", "gw", "hit_cost").rows()
    }
    if any(c < 0 for c in hits.values()):
        raise ValueError("hit_cost must be >= 0")

    per_gw: dict[tuple[int, str, int], tuple[np.ndarray, np.ndarray]] = {}
    for (h, plan_id, gw), rows in lineup.group_by(
        ["horizon", "plan_id", "gw"], maintain_order=True
    ):
        ids, p, lu, _ = parse_lineup(rows, pos, formation)
        pts, bonus, mins = draws.stack(ids, int(gw))
        w = xi_weights(mins, p, lu, formation)
        per_gw[(int(h), str(plan_id), int(gw))] = (
            (w * pts).sum(axis=0),
            (w * bonus).sum(axis=0),
        )

    def windows(h: int, plan_id: str) -> list[tuple[int, int, np.ndarray, np.ndarray, int]]:
        g = gws[(h, plan_id)]
        singles = [(gw, gw, *per_gw[(h, plan_id, gw)], hits[(h, plan_id, gw)]) for gw in g]
        out = list(singles)
        if len(g) > 1:
            out.append(
                (
                    g[0],
                    g[-1],
                    np.sum([s[2] for s in singles], axis=0),
                    np.sum([s[3] for s in singles], axis=0),
                    sum(s[4] for s in singles),
                )
            )
        return out

    hold_net = {
        (h, lo, hi): p + b - c
        for h in sorted({h for h, _ in gws})
        for lo, hi, p, b, c in windows(h, HOLD)
    }
    rows: list[dict[str, Any]] = []
    for h, plan_id in sorted(gws):
        for lo, hi, points, bonus, hit in windows(h, plan_id):
            paired = None
            if plan_id != HOLD:
                delta = (points + bonus - hit) - hold_net[(h, lo, hi)]
                paired = (
                    float(delta.mean()),
                    float(np.mean(delta > TIE_TOL)),
                    float(np.mean(delta < -TIE_TOL)),
                )
            rows.append(sim_squad_row(team_id, h, plan_id, lo, hi, points, bonus, hit, paired))
    key = ["team_id", "horizon", "plan_id", "gw_from", "gw_to"]
    return pl.DataFrame(rows, schema=SIM_SQUAD_COLS).sort(key)


def sim_plans(
    run: RunContext,
    plans: pl.DataFrame,
    lineup: pl.DataFrame,
    positions: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """`gold.sim_squad` rows for every plan of a decision run (`run`: a decision `RunContext`).

    The lineup players' draws are regenerated from the run's projection run with the run's
    n_sims and seed (`pipeline.squad_player_sims`, the keyed streams behind `gold.sim_player`)
    over GW `run.gw_from` .. the plans' last GW. Positions of players without a sim come from
    `positions`, else from the projection rows. Returns the frame; it does not write it.
    """
    if run.kind != "decision":
        raise GoldError(f"sim_plans runs in a decision run, not a {run.kind} run")
    proj_row = pipeline.projection_run_row(run)
    first, last = int(plans["gw"].min()), int(plans["gw"].max())
    if first != run.gw_from:
        raise GoldError(f"plans start at GW{first}, the run at GW{run.gw_from}")
    if last > proj_row["gw_to"]:
        raise GoldError(
            f"plans reach GW{last}, beyond projection run {run.projection_run_id} "
            f"(GW{proj_row['gw_to']})"
        )
    ids = sorted({int(p) for p in lineup["player_id"]})
    sims, proj = pipeline.squad_player_sims(
        run.projection_run_id, ids, run.gw_from, last, run.n_sims, run.seed
    )
    known = proj.select("player_id", "position").unique(
        subset="player_id", keep="first", maintain_order=True
    )
    if positions is not None:
        known = pl.concat(
            [positions.select("player_id", "position").cast({"player_id": pl.Int32}), known]
        ).unique(subset="player_id", keep="first", maintain_order=True)
    return simulate_plans(
        plans,
        lineup,
        sims,
        run.n_sims,
        Formation.from_rules(provenance.load_rules()),
        run.team_id,
        positions=known,
    )
