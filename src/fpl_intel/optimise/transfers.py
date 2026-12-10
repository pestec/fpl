"""Multi-week transfer plan (contract `gold-phase3.md` §1, §3, v0.3): pure functions on Polars
frames, no gold I/O.

`plan_transfers(squad, entry_state, xpts_by_gw, prices, gws, rules, params)` returns the `hold`
plan (no moves, best lineup per GW, free transfers banking) and the top paths `p1`..`pK`
(K = `optimise.top_paths`, default `DEFAULT_TOP_PATHS`) of one integer program over the horizon
GWs:

- **Variables** per horizon GW k and player i: `pick` (in the squad), `buy`, `sell`, `xi`,
  `cap` (binaries); per GW the integers `free_k`, `paid_k` and the FT count `ft_k`.
- **Squad** per GW: `rules.squad` quotas, size and `max_per_club` (`_constraints.add_squad`), a
  valid XI from the squad and one captain from the XI (`add_xi`, `add_captaincy`).
- **Flow:** `pick_{i,k} = pick_{i,k-1} + buy_{i,k} - sell_{i,k}` (k = 0 starts from the owned
  squad), `buy + sell <= 1` (no player in and out in one GW). A player owned at the start is not
  bought back inside the plan once sold (his sell price would change; see the report notes).
- **Budget** per GW, cumulative: `bank + Σ sells × sell price - Σ buys × now_cost >= 0`. Owned
  players sell at `entry_squad.sell_price`; everyone else is bought at `now_cost` (constant over the
  horizon, contract §0) and a player bought inside the plan sells at the price paid.
- **Free transfers:** `n_k = free_k + paid_k`, `free_k <= ft_k`,
  `ft_{k+1} <= min(max_banked_free, ft_k - free_k + 1)` (`rules.transfers`), `n_k <=
  optimise.max_transfers_per_gw`. The solver takes as many FTs as the rule allows whenever they
  pay, so the reported FT counts are recomputed exactly from the moves.
- **Objective:** Σ_k gw_decay^(gw_k - gw_from) × (XI xpts + (captain_multiplier - 1) × captain xpts
  + bench_weight × bench xpts) - hit_cost × Σ paid + ft_value × FT after the last GW, minus the
  tie-break below.

**Market:** the IP sees every player in `prices` plus the owned squad (owned players missing
from `prices` can be held or sold, not bought). No candidate pool: the plan is optimal against the
whole buyable market by construction. (A dominance-pruned pool was tried in T3a-fix; it was
lossless only for a one-GW horizon and kept 567-673 of ~700 players on FPL-like markets.)

**Tie-break (contract §1, v0.3):** one id set serves every GW. Within a position the rank is
owned players first, then the rest, each by player id; `pick_{i,k}` costs `step × rank / T`
with `step = tie_break_step(...) = min(TIE_BREAK, MAX_PERTURBATION / (Σ_pos quota × n_pos + 1))`,
so a squad held over the whole horizon costs at most Σ_pos quota × n_pos × step <
`MAX_PERTURBATION` (1e-3 pts). Determinism comes from building the model in sorted-id order: the
same inputs give the same model file and so the same answer, whatever the input row order.
Preferring the lower id among exact clones is best-effort: on a ~700-player market over 6 GWs the
per-variable step (~6e-8) is below CBC's 1e-7 tolerance, so CBC may return either of two exactly
tied plans (still deterministically). While the step is resolved, owned players ranking first
means a transfer with zero xpts gain is not made for the tie-break alone.

**Top paths (contract §3 v0.3/v0.4, T3b):** the IP is built once. `p1` is its unconstrained
optimum. After each solve a no-good cut on the first GW's transfer set is added and the same
problem is re-solved: with `S_j` the GW+1 buy/sell binaries at 1 in plan `p_j` and `V` all GW+1
buy/sell binaries, `Σ_{v in S_j} v - Σ_{v in V minus S_j} v <= |S_j| - 1` removes exactly that
set (for an empty `S_j`, a rolled FT, it reads `Σ v >= 1`: every later plan moves in GW+1). So
`p_k` differs from `p1..p_{k-1}` in its GW+1 in/out set; later GWs may share moves. `hold` is not
in the cut set. Objectives are non-increasing in k (each solve adds a constraint) up to the
tie-break perturbation. Plans are ranked by the solver's objective, descending (stable on the
order found): with every solve optimal this is the order found; after a `time_limit` solve it
keeps a weaker incumbent from outranking a better later plan. The GW+1 sets are pairwise
distinct, so the re-ranked plans still each differ from every earlier one. The search stops
early, with fewer plans, when the cut problem is infeasible or a solve stops on time without a
feasible solution (`OptimiseError` after `p1`); `p1` itself still raises. `p1` gets
`optimise.time_limit_s`; each later plan gets `optimise.top_paths_time_limit_s` (default:
`optimise.time_limit_s`). A solve stopped by a wall clock limit is labelled `time_limit` and,
being timed, may differ between machines.

**Horizon totals (T3b, for the report):** every `plans` row of a plan repeats
`horizon_net_xpts` (Σ `net_xpts` over the horizon, undiscounted) and `horizon_hits` (Σ
`hit_cost`, points >= 0).

Output rows carry no `run_id` / `team_id` / provenance; the decision-run step adds them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import polars as pl
import pulp

from fpl_intel.models.config import section
from fpl_intel.optimise._constraints import (
    OPTIMAL,
    TIE_BREAK,
    OptimiseError,
    SquadRules,
    add_captaincy,
    add_squad,
    add_xi,
    binaries,
    chosen,
    solve,
)
from fpl_intel.optimise.lineup import BENCH, LINEUP_COLS, XI, best_lineup

HOLD = "hold"
BEST = "p1"
IN, OUT = "in", "out"
DEFAULT_TOP_PATHS = 5  # used when params has no `optimise.top_paths` (contract §3: p1..p5)
MAX_PERTURBATION = 1e-3  # contract §1 v0.3: total tie-break perturbation per plan, in points

PLANS_COLS: dict[str, pl.DataType] = {
    "gw": pl.Int32,
    "plan_id": pl.Utf8,
    "plan_rank": pl.Int32,
    "n_transfers": pl.Int32,
    "free_used": pl.Int32,
    "paid_transfers": pl.Int32,
    "hit_cost": pl.Int32,
    "ft_before": pl.Int32,
    "ft_after": pl.Int32,
    "bank_after": pl.Int32,
    "xi_xpts": pl.Float64,
    "net_xpts": pl.Float64,
    "objective": pl.Float64,
    "horizon_net_xpts": pl.Float64,
    "horizon_hits": pl.Int32,
    "solver_status": pl.Utf8,
    "solver_gap": pl.Float64,
}
MOVES_COLS: dict[str, pl.DataType] = {
    "gw": pl.Int32,
    "plan_id": pl.Utf8,
    "direction": pl.Utf8,
    "player_id": pl.Int32,
    "position": pl.Utf8,
    "club_id": pl.Int32,
    "price": pl.Int32,
}
PLAN_LINEUP_COLS: dict[str, pl.DataType] = {"plan_id": pl.Utf8, **LINEUP_COLS}


@dataclass(frozen=True)
class TransferPlans:
    """Frames for `gold.plans`, `gold.plan_moves`, `gold.lineup` (hold, p1..pK; no provenance)."""

    plans: pl.DataFrame
    plan_moves: pl.DataFrame
    lineup: pl.DataFrame


@dataclass(frozen=True)
class _Player:
    position: str
    club: int
    sell: int  # sell price if sold (owned: entry_squad.sell_price; others: now_cost)
    buy: int | None  # now_cost (None: owned and not in `prices`, cannot be bought)
    owned: bool


@dataclass(frozen=True)
class _Path:
    """A plan as squads + moves per horizon GW (index k)."""

    squads: list[list[int]]
    buys: list[list[int]]
    sells: list[list[int]]
    status: str
    gap: float | None
    objective: float = 0.0  # the solver's objective (tie-break included); ranks p2..pK


def tie_break_step(ids: Sequence[int], players: Mapping[int, _Player], sr: SquadRules) -> float:
    """Per-rank tie-break step: `TIE_BREAK`, or less so the worst squad's total perturbation
    Σ_pos quota × n_pos × step stays below `MAX_PERTURBATION` (contract §1 v0.3)."""
    bound = sum(
        quota * sum(players[i].position == pos for i in ids) for pos, quota in sr.positions.items()
    )
    return min(TIE_BREAK, MAX_PERTURBATION / (bound + 1))


def horizon_xpts(xpts_by_gw: pl.DataFrame, gws: Sequence[int]) -> dict[tuple[int, int], float]:
    """(player_id, gw) -> xpts summed over that GW's rows (doubles sum; a missing pair is 0).
    NaN or null xpts raise `ValueError` (contract §10 v0.3)."""
    missing = {"player_id", "gw", "xpts"} - set(xpts_by_gw.columns)
    if missing:
        raise ValueError(f"xpts_by_gw is missing columns {sorted(missing)}")
    rows = xpts_by_gw.filter(pl.col("gw").is_in(list(gws)))
    if rows["xpts"].null_count() or rows["xpts"].cast(pl.Float64).is_nan().any():
        raise ValueError("xpts_by_gw has null or NaN xpts in the horizon")
    agg = rows.group_by("player_id", "gw").agg(pl.col("xpts").cast(pl.Float64).sum())
    return {(int(p), int(g)): float(x) for p, g, x in agg.select("player_id", "gw", "xpts").rows()}


def _players(squad: pl.DataFrame, prices: pl.DataFrame, sr: SquadRules) -> dict[int, _Player]:
    need_s = {"player_id", "position", "club_id", "sell_price"} - set(squad.columns)
    need_p = {"player_id", "position", "club_id", "now_cost"} - set(prices.columns)
    if need_s or need_p:
        raise ValueError(f"missing columns: squad {sorted(need_s)}, prices {sorted(need_p)}")
    for name, frame in (("squad", squad), ("prices", prices)):
        if frame["player_id"].null_count() or frame["player_id"].n_unique() != frame.height:
            raise ValueError(f"{name} has null or duplicate player ids")
    if prices["now_cost"].null_count():
        raise ValueError("prices has null now_cost")
    out: dict[int, _Player] = {}
    for pid, pos, club, cost in prices.select(
        "player_id", "position", "club_id", "now_cost"
    ).rows():
        out[int(pid)] = _Player(str(pos), int(club), int(cost), int(cost), False)
    for pid, pos, club, sell in squad.select(
        "player_id", "position", "club_id", "sell_price"
    ).rows():
        out[int(pid)] = _Player(str(pos), int(club), int(sell), None, True)
    owned = [p for p in out.values() if p.owned]
    counts = {pos: sum(p.position == pos for p in owned) for pos in sr.positions}
    if len(owned) != sr.size or counts != dict(sr.positions):
        raise ValueError(f"squad is not {sr.size} players with quotas {dict(sr.positions)}")
    return out


def _tie_ranks(ids: Sequence[int], players: Mapping[int, _Player]) -> dict[int, int]:
    """Rank within position: owned players first, then the rest, each by player id (1-based)."""
    ranks: dict[int, int] = {}
    for pos in sorted({players[i].position for i in ids}):
        group = sorted((i for i in ids if players[i].position == pos),
                     key=lambda i: (not players[i].owned, i))  # fmt: skip
        ranks.update({i: r for r, i in enumerate(group, start=1)})
    return ranks


@dataclass
class _Model:
    """The horizon IP and its per-GW variables (built once, re-solved with cuts)."""

    prob: pulp.LpProblem
    pick: list[dict[int, Any]]
    buy: list[dict[int, Any]]
    sell: list[dict[int, Any]]
    time_limit_s: float  # p1
    extra_time_limit_s: float  # p2..pK

    def first_gw_moves(self) -> dict[tuple[str, int], Any]:
        """The GW+1 transfer binaries keyed (direction, player_id), in a fixed order."""
        out: dict[tuple[str, int], Any] = {(IN, i): v for i, v in self.buy[0].items()}
        out |= {(OUT, i): v for i, v in self.sell[0].items()}
        return out

    def solve(self, time_limit_s: float) -> _Path:
        res = solve(self.prob, time_limit_s)
        return _Path(
            squads=[chosen(p) for p in self.pick],
            buys=[chosen(b) for b in self.buy],
            sells=[chosen(s) for s in self.sell],
            status=res.status,
            gap=res.gap,
            objective=res.objective,
        )

    def cut(self, path: _Path, name: str) -> None:
        """No-good cut: the next solution's GW+1 in/out set differs from `path`'s."""
        used = {(IN, i) for i in path.buys[0]} | {(OUT, i) for i in path.sells[0]}
        terms = [v if key in used else -v for key, v in self.first_gw_moves().items()]
        self.prob += pulp.lpSum(terms) <= len(used) - 1, name


def _build(
    players: Mapping[int, _Player],
    xp: Mapping[tuple[int, int], float],
    gws: Sequence[int],
    bank: int,
    ft0: int,
    rules: Mapping[str, Any],
    opt: Mapping[str, Any],
) -> _Model:
    sr = SquadRules.from_rules(rules)
    tr = rules["transfers"]
    cap_ft, hit = int(tr["max_banked_free"]), float(tr["hit_cost"])
    bench_w, decay = float(opt["bench_weight"]), float(opt["gw_decay"])
    ft_value, max_tr = float(opt["ft_value"]), int(opt["max_transfers_per_gw"])
    extra = sr.captain_multiplier - 1.0
    pool = sorted(players)  # the whole market, in id order (determinism, module doc)
    positions = {i: players[i].position for i in pool}
    clubs = {i: players[i].club for i in pool}
    buyable = [i for i in pool if not players[i].owned]
    ranks = _tie_ranks(pool, players)
    step = tie_break_step(pool, players, sr) / len(gws)

    prob = pulp.LpProblem("transfers", pulp.LpMaximize)
    obj: list[Any] = []
    ft = prob.add_variable("ft_0", lowBound=ft0, upBound=ft0, cat="Integer")
    prev: dict[int, Any] = {i: (1 if players[i].owned else 0) for i in pool}
    spent: list[Any] = []  # running budget terms
    pick_by_gw, buy_by_gw, sell_by_gw = [], [], []
    for k, gw in enumerate(gws):
        tag = f"g{k}"
        pick = binaries(prob, f"pick{k}", pool)
        buy = binaries(prob, f"buy{k}", buyable)
        sell = binaries(prob, f"sell{k}", pool)
        xi = binaries(prob, f"xi{k}", pool)
        cap = binaries(prob, f"cap{k}", pool)
        add_squad(prob, pick, positions, clubs, sr, tag)
        add_xi(prob, xi, positions, sr, tag, pick=pick)
        add_captaincy(prob, cap, xi, tag)
        for i in pool:
            b = buy.get(i, 0)
            prob += pick[i] == prev[i] + b - sell[i], f"{tag}_flow_{i}"
            prob += b + sell[i] <= 1, f"{tag}_inout_{i}"
        n = pulp.lpSum(buy.values())
        free = prob.add_variable(f"free_{k}", lowBound=0, upBound=cap_ft, cat="Integer")
        paid = prob.add_variable(f"paid_{k}", lowBound=0, upBound=max_tr, cat="Integer")
        nxt = prob.add_variable(f"ft_{k + 1}", lowBound=0, upBound=cap_ft, cat="Integer")
        prob += n <= max_tr, f"{tag}_max_transfers"
        prob += n == free + paid, f"{tag}_free_plus_paid"
        prob += free <= ft, f"{tag}_free_le_ft"
        prob += nxt <= ft - free + 1, f"{tag}_ft_bank"
        spent += [players[i].sell * sell[i] for i in pool]
        spent += [-(players[i].buy or 0) * buy[i] for i in buyable]
        prob += bank + pulp.lpSum(spent) >= 0, f"{tag}_budget"
        w = decay ** (gw - gws[0])
        obj += [
            w * xp.get((i, gw), 0.0) * (xi[i] + extra * cap[i] + bench_w * (pick[i] - xi[i]))
            - step * ranks[i] * pick[i]
            for i in pool
        ]
        obj.append(-hit * paid)
        prev, ft = dict(pick), nxt
        pick_by_gw.append(pick)
        buy_by_gw.append(buy)
        sell_by_gw.append(sell)
    obj.append(ft_value * ft)
    prob += pulp.lpSum(obj)
    limit = float(opt["time_limit_s"])
    extra = float(opt.get("top_paths_time_limit_s", limit))
    return _Model(prob, pick_by_gw, buy_by_gw, sell_by_gw, limit, extra)


def top_paths(opt: Mapping[str, Any]) -> int:
    """`optimise.top_paths` (`DEFAULT_TOP_PATHS` when the key is absent), at least 1."""
    n = int(opt.get("top_paths", DEFAULT_TOP_PATHS))
    if n < 1:
        raise ValueError(f"optimise.top_paths {n} < 1")
    return n


def _solve_paths(model: _Model, n_paths: int) -> list[_Path]:
    """p1 (raises `OptimiseError` if infeasible), then up to `n_paths - 1` cut re-solves; stops
    at the first cut problem without a feasible solution. Returned in rank order (module doc)."""
    paths = [model.solve(model.time_limit_s)]
    while len(paths) < n_paths:
        model.cut(paths[-1], f"cut_p{len(paths)}")
        try:
            paths.append(model.solve(model.extra_time_limit_s))
        except OptimiseError:
            break
    return paths[:1] + sorted(paths[1:], key=lambda p: -p.objective)


def _hold_path(owned: Sequence[int], n_gw: int) -> _Path:
    squad = sorted(owned)
    return _Path([squad] * n_gw, [[]] * n_gw, [[]] * n_gw, OPTIMAL, 0.0)


def _frames(
    plan_id: str,
    rank: int,
    path: _Path,
    players: Mapping[int, _Player],
    xpts_by_gw: pl.DataFrame,
    gws: Sequence[int],
    bank: int,
    ft0: int,
    rules: Mapping[str, Any],
    params: Mapping[str, Any] | None,
) -> tuple[list[dict], list[dict], list[pl.DataFrame]]:
    """Plans rows (FTs, hits and bank recomputed from the moves), moves rows and lineups."""
    tr, opt = rules["transfers"], section(params, "optimise")
    cap_ft, hit = int(tr["max_banked_free"]), int(tr["hit_cost"])
    extra = SquadRules.from_rules(rules).captain_multiplier - 1.0
    decay, bench_w = float(opt["gw_decay"]), float(opt["bench_weight"])
    paid_price: dict[int, int] = {}  # price paid for players bought inside the plan
    plans, moves, lineups = [], [], []
    ft, objective = ft0, 0.0
    for k, gw in enumerate(gws):
        buys, sells = path.buys[k], path.sells[k]
        if len(buys) != len(sells) or set(buys) & set(sells):
            raise RuntimeError(f"{plan_id} GW{gw}: unbalanced or in-and-out moves")
        for i in sells:
            price = paid_price.pop(i, players[i].sell if players[i].owned else players[i].buy)
            bank += int(price)
            moves.append(_move(gw, plan_id, OUT, i, players[i], int(price)))
        for i in buys:
            paid_price[i] = int(players[i].buy)
            bank -= paid_price[i]
            moves.append(_move(gw, plan_id, IN, i, players[i], paid_price[i]))
        n = len(buys)
        free = min(n, ft)
        paid = n - free
        ft_after = min(cap_ft, ft - free + 1)
        squad = pl.DataFrame(
            {
                "player_id": path.squads[k],
                "position": [players[i].position for i in path.squads[k]],
            },
            schema={"player_id": pl.Int32, "position": pl.Utf8},
        )
        lu = best_lineup(squad, xpts_by_gw, gw, rules, params)
        lineups.append(lu.with_columns(pl.lit(plan_id).alias("plan_id")))
        xi = lu.filter(pl.col("role") == XI)
        xi_xpts = float(xi["xpts"].sum()) + extra * float(
            xi.filter(pl.col("is_captain"))["xpts"].sum()
        )
        bench = float(lu.filter(pl.col("role") == BENCH)["xpts"].sum())
        objective += decay ** (gw - gws[0]) * (xi_xpts + bench_w * bench) - hit * paid
        plans.append(
            {
                "gw": gw,
                "plan_id": plan_id,
                "plan_rank": rank,
                "n_transfers": n,
                "free_used": free,
                "paid_transfers": paid,
                "hit_cost": hit * paid,
                "ft_before": ft,
                "ft_after": ft_after,
                "bank_after": bank,
                "xi_xpts": xi_xpts,
                "net_xpts": xi_xpts - hit * paid,
                "solver_status": path.status,
                "solver_gap": path.gap,
            }
        )
        ft = ft_after
        if bank < 0:
            raise RuntimeError(f"{plan_id} GW{gw}: bank {bank} < 0")
    objective += float(opt["ft_value"]) * ft
    horizon_net = sum(row["net_xpts"] for row in plans)
    horizon_hits = sum(row["hit_cost"] for row in plans)
    for row in plans:
        row["objective"] = objective
        row["horizon_net_xpts"] = horizon_net
        row["horizon_hits"] = horizon_hits
    return plans, moves, lineups


def _move(gw: int, plan_id: str, direction: str, pid: int, p: _Player, price: int) -> dict:
    return {
        "gw": gw,
        "plan_id": plan_id,
        "direction": direction,
        "player_id": pid,
        "position": p.position,
        "club_id": p.club,
        "price": price,
    }


def plan_transfers(
    squad: pl.DataFrame,
    entry_state: pl.DataFrame,
    xpts_by_gw: pl.DataFrame,
    prices: pl.DataFrame,
    gws: Sequence[int],
    rules: Mapping[str, Any],
    params: Mapping[str, Any] | None,
) -> TransferPlans:
    """`hold` and the top paths `p1`..`pK` for the horizon `gws` (contract §3, module doc).

    `squad`: `entry_squad` rows (`player_id`, `position`, `club_id`, `sell_price`). `entry_state`:
    one row with `bank` and `free_transfers`. `xpts_by_gw`: `player_id`, `gw`, `xpts` projection
    rows (a double GW has two rows, a blank none). `prices`: the buyable players (`player_id`,
    `position`, `club_id`, `now_cost`); the IP considers all of them. Raises `OptimiseError` if
    the IP is infeasible and `ValueError` on bad inputs.

    `plan_rank` is 0 for hold and k for `p{k}`; K = `optimise.top_paths` (default 5), or fewer
    when the cut problem runs out of alternatives.

    `solver_status` is `optimal` or `time_limit`. `solver_gap` is 0.0 when optimal and None on
    `time_limit`: PuLP's CBC command interface returns the incumbent but not CBC's best bound,
    so the gap is unknown and left null rather than guessed.
    """
    gws = sorted({int(g) for g in gws})
    if not gws:
        raise ValueError("empty horizon")
    if entry_state.height != 1:
        raise ValueError("entry_state must have exactly one row")
    bank, ft0 = int(entry_state["bank"][0]), int(entry_state["free_transfers"][0])
    sr = SquadRules.from_rules(rules)
    opt = section(params, "optimise")
    if not 1 <= ft0 <= int(rules["transfers"]["max_banked_free"]):
        raise ValueError(f"free_transfers {ft0} outside [1, max_banked_free]")
    if bank < 0:
        raise ValueError(f"bank {bank} < 0")
    players = _players(squad, prices, sr)
    xp = horizon_xpts(xpts_by_gw, gws)
    owned = [i for i, p in players.items() if p.owned]
    n_paths = top_paths(opt)

    model = _build(players, xp, gws, bank, ft0, rules, opt)
    ranked = [(HOLD, 0, _hold_path(owned, len(gws)))]
    ranked += [(f"p{k}", k, path) for k, path in enumerate(_solve_paths(model, n_paths), start=1)]
    plans, moves, lineups = [], [], []
    for plan_id, rank, path in ranked:
        p, m, lu = _frames(plan_id, rank, path, players, xpts_by_gw, gws, bank, ft0, rules, params)
        plans += p
        moves += m
        lineups += lu
    return TransferPlans(
        plans=pl.DataFrame(plans, schema=PLANS_COLS).sort("plan_rank", "gw"),
        plan_moves=pl.DataFrame(moves, schema=MOVES_COLS).sort(
            "plan_id", "gw", "direction", "player_id"
        ),
        lineup=pl.concat(lineups)
        .select(list(PLAN_LINEUP_COLS))
        .cast(PLAN_LINEUP_COLS)
        .sort("plan_id", "gw", "player_id"),
    )
