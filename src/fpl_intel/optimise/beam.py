"""Beam-search transfer baseline (task T10a): the old method, kept as the comparison baseline for
the phase-3 gate "IP >= beam" (`docs/phases.md`, `docs/PLAN.md` "Transfers: single, double (-4)
and multi-week beam search over transfer paths"). Pure functions, no gold I/O, not a champion.

`beam_plans(squad, entry_state, xpts_by_gw, prices, gws, rules, params)` takes the inputs of
`transfers.plan_transfers` and returns the same `TransferPlans` frames (`hold`, `p1`..`pK`), built
by the same `transfers._frames` (so FTs, hits, bank and `objective` are recomputed from the moves
and every lineup comes from `lineup.best_lineup`). `compare(...)` runs both methods on the same
inputs and returns both objectives, both GW+1 move sets and the difference.

**Search.** A path is a squad, bank, FT count, the owned players already sold and the moves so
far. For each horizon GW k every kept path is expanded by hold, every single transfer and every
double transfer (up to `min(2, optimise.max_transfers_per_gw)` moves). A child is legal under the
same rules as the IP (contract §3): equal positions in and out, at most `rules.squad.max_per_club`
per club, `bank + Σ sell - Σ buy >= 0` (owned players sell at `entry_squad.sell_price`, everyone
else at the price paid = `now_cost`, constant over the horizon), and an owned player sold inside
the plan is not bought back. Free transfers: `free = min(n, ft)`, `paid = n - free`, `ft' =
min(max_banked_free, ft - free + free_per_gw)`. A child's score is its parent's plus

    gw_decay^(gw_k - gw_from) * (XI + (captain_multiplier - 1) * captain + bench_weight * bench)
    - hit_cost * paid    (+ ft_value * ft' after the last GW),

i.e. the IP objective without the tie-break. The XI is the greedy best formation and the captain
the highest-xpts XI player (see `xi_values`; a test checks it against `best_lineup`). Children
of all paths are pooled; the best `optimise.beam.beam_width` distinct states (same squad, bank,
FTs and sold-owned set = same state; the best path to it is kept) survive. The all-hold path is
protected: it is always carried, on top of the beam, so the best beam plan is never below hold.

**Buy candidates.** Per GW k and position, the top `optimise.beam.candidates_per_position`
buyable players not in the path's squad and not sold-owned, ranked by remaining-horizon xpts
`Σ_{j >= k} gw_decay^(gw_j - gw_from) xpts_j` (ties: lower id). This is the tractability limit;
the IP sees the whole market and every path, so the beam can only be <= the IP (up to the tie-break
perturbation, < `transfers.MAX_PERTURBATION`).

**Output.** `p1`..`pK` (K = `optimise.top_paths`) are the best final paths with pairwise distinct
GW+1 transfer sets, ranked by score (as the IP's cuts). `solver_status` is `beam`, `solver_gap`
null. The search checks its own score against the recomputed `objective` of every plan.

**Ties and determinism.** Equal scores are broken as the IP's tie-break (contract §1 v0.4): the
lower Σ over GWs of the squad's `transfers._tie_ranks` wins (owned players first, then by id),
then the fixed enumeration order (paths in beam order; hold, singles, doubles; slots and
candidates in order). Players are indexed in id order, so the same inputs in any row order give
identical frames.

**Not the old method's exact code.** The XI value inside the search is the closed-form greedy
`xi_values` (a CBC solve per candidate squad would take hours); `best_lineup` builds the output.
The protected hold path and the dedup of equal states are additions: neither can lower a plan.
"""

from __future__ import annotations

import copy
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Any

import numpy as np
import polars as pl

from fpl_intel.models.config import load_params, section
from fpl_intel.optimise._constraints import OptimiseError, SquadRules
from fpl_intel.optimise.transfers import (
    BEST,
    HOLD,
    IN,
    MAX_PERTURBATION,
    MOVES_COLS,
    OUT,
    PLAN_LINEUP_COLS,
    PLANS_COLS,
    TransferPlans,
    _frames,
    _hold_path,
    _Path,
    _Player,
    _players,
    _tie_ranks,
    horizon_xpts,
    plan_transfers,
    top_paths,
)

BEAM = "beam"  # `solver_status` of a beam plan (a search, not a solver: no gap)
MAX_MOVES = 2  # the old method: hold, single and double transfers per GW
NONE = -1  # "no move" in a move row


@dataclass(frozen=True)
class BeamSettings:
    """`params.yaml: optimise.beam`."""

    beam_width: int
    candidates_per_position: int

    @classmethod
    def from_params(cls, params: Mapping[str, Any] | None) -> BeamSettings:
        b = section(params, "optimise")["beam"]
        out = cls(int(b["beam_width"]), int(b["candidates_per_position"]))
        if out.beam_width < 1 or out.candidates_per_position < 1:
            raise ValueError(f"optimise.beam values must be >= 1: {out}")
        return out


@dataclass(frozen=True)
class _Market:
    """The players as arrays indexed in player-id order."""

    ids: np.ndarray  # index -> player_id
    pos: np.ndarray  # position code (index into the rules' position order)
    club: np.ndarray  # club code (0..n_clubs-1)
    sell: np.ndarray  # sell value (owned: sell_price; others: now_cost)
    buy: np.ndarray  # now_cost, NONE if not buyable (owned players are never bought)
    owned: np.ndarray  # owned at the start (sold -> cannot be bought back)
    xp: np.ndarray  # (n_players, n_gws) xpts
    tie: np.ndarray  # the IP's tie-break rank (`transfers._tie_ranks`: owned first, then id)
    order: list[list[np.ndarray]]  # [k][pos]: buyable indices by remaining xpts desc, id asc


@dataclass(frozen=True)
class _State:
    """A beam path after some GWs."""

    slots: tuple[int, ...]  # market indices, grouped by position (rules order), sorted within
    bank: int
    ft: int
    banned: frozenset[int]  # owned players sold inside the plan (cannot be bought back)
    score: float
    tie: int = 0  # Σ over GWs of the squad's tie ranks (lower wins an exact score tie, as the IP)
    buys: tuple[tuple[int, ...], ...] = ()  # per GW so far, market indices
    sells: tuple[tuple[int, ...], ...] = ()

    def key(self) -> tuple:
        return (self.slots, self.bank, self.ft, self.banned)


@dataclass(frozen=True)
class _Ctx:
    """Everything an expansion needs (rules and params read once)."""

    mk: _Market
    sr: SquadRules
    segments: tuple[tuple[int, int, int], ...]  # (pos code, first slot, end slot)
    slot_pos: np.ndarray  # position code per slot
    weights: tuple[float, ...]  # gw_decay^(gw_k - gw_from)
    beam_width: int
    n_cand: int
    max_moves: int
    cap_ft: int
    free_per_gw: int
    hit: float
    bench_weight: float
    ft_value: float


def xi_values(
    x: np.ndarray,
    segments: Sequence[tuple[int, int, int]],
    sr: SquadRules,
    bench_weight: float,
) -> np.ndarray:
    """Per squad row of `x` (n_squads, squad size; columns grouped by position as `segments`
    (pos code, start, end) in `sr.positions` order): XI + (captain_multiplier - 1) x captain +
    bench_weight x bench, for the best valid XI and its highest-xpts player as captain.

    Greedy and exact for formation bounds: each position's top `formation_min` start, then the
    best `starting_xi - Σ min` of the next `formation_max - formation_min` per position. The
    best player of the squad always starts, so the captain term is maximal too (for
    `bench_weight <= 1`, the transfer objective's XI is this XI)."""
    names = list(sr.positions)
    mandatory, extras = [], []
    for code, a, b in segments:
        pos = names[code]
        srt = -np.sort(-x[:, a:b], axis=1)
        lo, hi = sr.formation_min[pos], sr.formation_max[pos]
        mandatory.append(srt[:, :lo])
        extras.append(srt[:, lo:hi])
    must = np.concatenate(mandatory, axis=1)
    rest = sr.xi_size - must.shape[1]
    top = -np.sort(-np.concatenate(extras, axis=1), axis=1)[:, :rest]
    xi = must.sum(axis=1) + top.sum(axis=1)
    best = must.max(axis=1, initial=-np.inf)
    if rest > 0:
        best = np.maximum(best, top.max(axis=1))
    bench = x.sum(axis=1) - xi
    return xi + (sr.captain_multiplier - 1.0) * best + bench_weight * bench


def _market(
    players: Mapping[int, _Player], xp: Mapping[tuple[int, int], float], gws: Sequence[int],
    sr: SquadRules, weights: Sequence[float],
) -> _Market:  # fmt: skip
    ids = np.array(sorted(players), dtype=np.int64)
    codes = {p: c for c, p in enumerate(sr.positions)}
    pos = np.array([codes[players[int(i)].position] for i in ids], dtype=np.int64)
    club_codes = {c: n for n, c in enumerate(sorted({p.club for p in players.values()}))}
    club = np.array([club_codes[players[int(i)].club] for i in ids], dtype=np.int64)
    sell = np.array([players[int(i)].sell for i in ids], dtype=np.int64)
    buy = np.array(
        [NONE if players[int(i)].owned or players[int(i)].buy is None else players[int(i)].buy
         for i in ids],
        dtype=np.int64,
    )  # fmt: skip
    xpm = np.array([[xp.get((int(i), g), 0.0) for g in gws] for i in ids], dtype=np.float64)
    xpm = xpm.reshape(len(ids), len(gws))
    remaining = np.cumsum((xpm * np.asarray(weights))[:, ::-1], axis=1)[:, ::-1]
    order = []
    for k in range(len(gws)):
        by_rank = np.lexsort((ids, -remaining[:, k]))  # remaining xpts desc, then id asc
        by_rank = by_rank[buy[by_rank] != NONE]
        order.append([by_rank[pos[by_rank] == c] for c in range(len(codes))])
    owned = np.array([players[int(i)].owned for i in ids], dtype=bool)
    ranks = _tie_ranks([int(i) for i in ids], players)
    tie = np.array([ranks[int(i)] for i in ids], dtype=np.int64)
    return _Market(ids, pos, club, sell, buy, owned, xpm, tie, order)


def _candidates(ctx: _Ctx, state: _State, k: int) -> list[np.ndarray]:
    """Per position code, the top-N buyable players outside the squad and not sold-owned."""
    taken = set(state.slots) | state.banned
    out = []
    for ranked in ctx.mk.order[k]:
        pick: list[int] = []
        for i in ranked:
            if int(i) not in taken:
                pick.append(int(i))
                if len(pick) == ctx.n_cand:
                    break
        out.append(np.array(pick, dtype=np.int64))
    return out


def _move_rows(ctx: _Ctx, cand: Sequence[np.ndarray]) -> np.ndarray:
    """(n_moves, 4) rows `out_slot1, in1, out_slot2, in2` (NONE = no move): hold, then every
    single, then every double, in a fixed order. A double into two slots of one position takes
    each unordered pair of candidates once."""
    rows = [np.full((1, 4), NONE, dtype=np.int64)]
    n_slots = len(ctx.slot_pos)
    if ctx.max_moves >= 1:
        for s in range(n_slots):
            c = cand[ctx.slot_pos[s]]
            block = np.full((len(c), 4), NONE, dtype=np.int64)
            block[:, 0], block[:, 1] = s, c
            rows.append(block)
    if ctx.max_moves >= 2:
        for s1, s2 in combinations(range(n_slots), 2):
            c1, c2 = cand[ctx.slot_pos[s1]], cand[ctx.slot_pos[s2]]
            if ctx.slot_pos[s1] == ctx.slot_pos[s2]:
                a, b = np.triu_indices(len(c1), 1)
            else:
                a, b = (g.ravel() for g in np.meshgrid(
                    np.arange(len(c1)), np.arange(len(c2)), indexing="ij"))  # fmt: skip
            block = np.empty((len(a), 4), dtype=np.int64)
            block[:, 0], block[:, 1], block[:, 2], block[:, 3] = s1, c1[a], s2, c2[b]
            rows.append(block)
    return np.concatenate(rows)


def _expand(ctx: _Ctx, state: _State, k: int, last: bool) -> list[tuple[float, int, _State]]:
    """The best `beam_width` legal children of `state` at horizon GW index k, as
    (score, enumeration index, child), best first (ties: lower `tie`, then enumeration order)."""
    mk, sr = ctx.mk, ctx.sr
    slots = np.array(state.slots, dtype=np.int64)
    moves = _move_rows(ctx, _candidates(ctx, state, k))
    o1, i1, o2, i2 = moves.T
    has1, has2 = o1 != NONE, o2 != NONE
    out1 = np.where(has1, slots[np.where(has1, o1, 0)], NONE)
    out2 = np.where(has2, slots[np.where(has2, o2, 0)], NONE)

    def val(arr: np.ndarray, idx: np.ndarray, mask: np.ndarray) -> np.ndarray:
        return np.where(mask, arr[np.where(mask, idx, 0)], 0)

    bank = (
        state.bank + val(mk.sell, out1, has1) + val(mk.sell, out2, has2)
        - val(mk.buy, i1, has1) - val(mk.buy, i2, has2)
    )  # fmt: skip
    ok = bank >= 0
    counts = np.bincount(mk.club[slots], minlength=int(mk.club.max()) + 1)
    club_o1, club_o2 = val(mk.club, out1, has1), val(mk.club, out2, has2)
    club_i1, club_i2 = val(mk.club, i1, has1), val(mk.club, i2, has2)
    for club_in, has_in, club_other, has_other in (
        (club_i1, has1, club_i2, has2),
        (club_i2, has2, club_i1, has1),
    ):
        after = (
            counts[club_in] + 1
            - (has1 & (club_o1 == club_in)) - (has2 & (club_o2 == club_in))
            + (has_other & (club_other == club_in))
        )  # fmt: skip
        ok &= ~has_in | (after <= sr.max_per_club)
    idx = np.flatnonzero(ok)
    o1, i1, o2, i2, has1, has2, bank = (a[idx] for a in (o1, i1, o2, i2, has1, has2, bank))

    x = np.repeat(mk.xp[slots, k][None, :], len(idx), axis=0)
    rows = np.arange(len(idx))
    x[rows[has1], o1[has1]] = mk.xp[i1[has1], k]
    x[rows[has2], o2[has2]] = mk.xp[i2[has2], k]
    value = xi_values(x, ctx.segments, sr, ctx.bench_weight)
    n = has1.astype(np.int64) + has2.astype(np.int64)
    free = np.minimum(n, state.ft)
    paid = n - free
    ft_after = np.minimum(ctx.cap_ft, state.ft - free + ctx.free_per_gw)
    score = state.score + ctx.weights[k] * value - ctx.hit * paid
    if last:
        score = score + ctx.ft_value * ft_after
    tie = (
        state.tie + int(mk.tie[slots].sum())
        - val(mk.tie, out1[idx], has1) - val(mk.tie, out2[idx], has2)
        + val(mk.tie, i1, has1) + val(mk.tie, i2, has2)
    )  # fmt: skip
    best = np.lexsort((rows, tie, -score))[: ctx.beam_width]

    children = []
    for r in best:
        new = list(state.slots)
        buys, sells = [], []
        for has, o, i in ((has1[r], o1[r], i1[r]), (has2[r], o2[r], i2[r])):
            if has:
                sells.append(int(new[o]))
                buys.append(int(i))
                new[o] = int(i)
        sold_owned = {s for s in sells if mk.owned[s]}
        child = _State(
            slots=_canonical(new, ctx.segments),
            bank=int(bank[r]),
            ft=int(ft_after[r]),
            banned=state.banned | sold_owned,
            score=float(score[r]),
            tie=int(tie[r]),
            buys=(*state.buys, tuple(sorted(buys))),
            sells=(*state.sells, tuple(sorted(sells))),
        )
        children.append((float(score[r]), int(idx[r]), child))
    return children


def _canonical(slots: Sequence[int], segments: Sequence[tuple[int, int, int]]) -> tuple[int, ...]:
    out: list[int] = []
    for _, a, b in segments:
        out += sorted(slots[a:b])
    return tuple(out)


def _start(
    mk: _Market, sr: SquadRules, bank: int, ft0: int
) -> tuple[_State, tuple[tuple[int, int, int], ...], np.ndarray]:
    """The owned squad as the root state, the slot segments per position and slot positions."""
    owned = [int(i) for i in np.flatnonzero(mk.owned)]
    segments, slots, start = [], [], 0
    for code, (_, quota) in enumerate(sr.positions.items()):
        group = sorted(i for i in owned if mk.pos[i] == code)
        segments.append((code, start, start + quota))
        slots += group
        start += quota
    counts = np.bincount(mk.club[owned])
    if counts.max() > sr.max_per_club:
        raise OptimiseError(f"owned squad has more than {sr.max_per_club} players from one club")
    slot_pos = np.array([code for code, a, b in segments for _ in range(a, b)], dtype=np.int64)
    root = _State(tuple(slots), bank, ft0, frozenset(), 0.0)
    return root, tuple(segments), slot_pos


def _search(ctx: _Ctx, root: _State, n_gws: int) -> list[_State]:
    """Beam over the horizon; the final beam plus the protected all-hold path, best first."""
    beam, hold = [root], root
    for k in range(n_gws):
        last = k == n_gws - 1
        parents = beam + ([] if any(s.key() == hold.key() for s in beam) else [hold])
        pool = []
        for rank, parent in enumerate(parents):
            pool += [(-sc, c.tie, rank, e, c) for sc, e, c in _expand(ctx, parent, k, last)]
        pool.sort(key=lambda t: t[:4])
        beam, seen = [], set()
        for *_, child in pool:
            if child.key() not in seen:
                seen.add(child.key())
                beam.append(child)
                if len(beam) == ctx.beam_width:
                    break
        hold = _expand(replace(ctx, max_moves=0, beam_width=1), hold, k, last)[0][2]
    final = beam + ([] if any(s.key() == hold.key() for s in beam) else [hold])
    return sorted(final, key=lambda s: (-s.score, s.tie))  # stable: then beam order


def _to_path(state: _State, root: _State, mk: _Market, n_gws: int) -> _Path:
    """A final beam state as the IP's `_Path` (player ids, squads per GW)."""
    held = {int(mk.ids[i]) for i in root.slots}
    squads, buys, sells = [], [], []
    for k in range(n_gws):
        b = sorted(int(mk.ids[i]) for i in state.buys[k])
        s = sorted(int(mk.ids[i]) for i in state.sells[k])
        held = (held - set(s)) | set(b)
        squads.append(sorted(held))
        buys.append(b)
        sells.append(s)
    return _Path(squads, buys, sells, BEAM, None, state.score)


def _distinct_first_gw(final: Sequence[_State], n_paths: int) -> list[_State]:
    """The best final paths with pairwise distinct GW+1 transfer sets (as the IP's cuts)."""
    out, seen = [], set()
    for state in final:
        first = (state.buys[0], state.sells[0])
        if first not in seen:
            seen.add(first)
            out.append(state)
            if len(out) == n_paths:
                break
    return out


def beam_plans(
    squad: pl.DataFrame,
    entry_state: pl.DataFrame,
    xpts_by_gw: pl.DataFrame,
    prices: pl.DataFrame,
    gws: Sequence[int],
    rules: Mapping[str, Any],
    params: Mapping[str, Any] | None,
) -> TransferPlans:
    """`hold` and the best beam paths `p1`..`pK` for the horizon `gws` (module doc). Inputs as
    `transfers.plan_transfers`. Raises `ValueError` on bad inputs and `OptimiseError` if the
    owned squad breaks `max_per_club`."""
    gws = sorted({int(g) for g in gws})
    if not gws:
        raise ValueError("empty horizon")
    if entry_state.height != 1:
        raise ValueError("entry_state must have exactly one row")
    bank, ft0 = int(entry_state["bank"][0]), int(entry_state["free_transfers"][0])
    tr, opt = rules["transfers"], section(params, "optimise")
    if not 1 <= ft0 <= int(tr["max_banked_free"]):
        raise ValueError(f"free_transfers {ft0} outside [1, max_banked_free]")
    if bank < 0:
        raise ValueError(f"bank {bank} < 0")
    sr = SquadRules.from_rules(rules)
    settings = BeamSettings.from_params(params)
    players = _players(squad, prices, sr)
    decay = float(opt["gw_decay"])
    weights = tuple(decay ** (g - gws[0]) for g in gws)
    mk = _market(players, horizon_xpts(xpts_by_gw, gws), gws, sr, weights)
    root, segments, slot_pos = _start(mk, sr, bank, ft0)
    ctx = _Ctx(
        mk=mk,
        sr=sr,
        segments=segments,
        slot_pos=slot_pos,
        weights=weights,
        beam_width=settings.beam_width,
        n_cand=settings.candidates_per_position,
        max_moves=min(MAX_MOVES, int(opt["max_transfers_per_gw"])),
        cap_ft=int(tr["max_banked_free"]),
        free_per_gw=int(tr["free_per_gw"]),
        hit=float(tr["hit_cost"]),
        bench_weight=float(opt["bench_weight"]),
        ft_value=float(opt["ft_value"]),
    )
    best = _distinct_first_gw(_search(ctx, root, len(gws)), top_paths(opt))
    owned = [i for i, p in players.items() if p.owned]
    ranked = [(HOLD, 0, _hold_path(owned, len(gws)))]
    ranked += [(f"p{k}", k, _to_path(s, root, mk, len(gws))) for k, s in enumerate(best, 1)]
    plans, moves, lineups = [], [], []
    for plan_id, rank, path in ranked:
        p, m, lu = _frames(plan_id, rank, path, players, xpts_by_gw, gws, bank, ft0, rules, params)
        if plan_id != HOLD and abs(p[0]["objective"] - path.objective) > MAX_PERTURBATION:
            # the search scored this path with `xi_values`; `_frames` rescored it with
            # `best_lineup`: they must agree (up to best_lineup's tie-break)
            raise RuntimeError(
                f"{plan_id}: beam score {path.objective} != objective {p[0]['objective']}"
            )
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


def first_gw_moves(res: TransferPlans, plan_id: str = BEST) -> dict[str, list[int]]:
    """A plan's GW+1 (first horizon GW) moves: `{"in": [...], "out": [...]}`, sorted ids."""
    g0 = int(res.plans["gw"].min())
    m = res.plan_moves.filter((pl.col("plan_id") == plan_id) & (pl.col("gw") == g0))
    return {d: sorted(m.filter(pl.col("direction") == d)["player_id"].to_list()) for d in (IN, OUT)}


def _p1(res: TransferPlans) -> dict[str, Any]:
    row = res.plans.filter(pl.col("plan_id") == BEST).sort("gw").row(0, named=True)
    return {k: row[k] for k in ("objective", "horizon_net_xpts", "horizon_hits", "solver_status")}


def compare(
    squad: pl.DataFrame,
    entry_state: pl.DataFrame,
    xpts_by_gw: pl.DataFrame,
    prices: pl.DataFrame,
    gws: Sequence[int],
    rules: Mapping[str, Any],
    params: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """IP (`plan_transfers`) vs beam (`beam_plans`) on the same inputs, `p1` only (both are run
    with `optimise.top_paths = 1`; every other param is shared).

    Keys: `ip_objective`, `beam_objective` (the recomputed horizon objective of each `p1`, same
    formula), `difference` (= ip - beam; >= 0 up to the IP's tie-break perturbation),
    `ip_moves`, `beam_moves` (GW+1 `{"in", "out"}`), `same_moves`, `ip_horizon_net_xpts`,
    `beam_horizon_net_xpts`, `ip_horizon_hits`, `beam_horizon_hits`, `ip_status`,
    `ip_seconds`, `beam_seconds` (wall clock, not deterministic), and the frames `ip`, `beam`.
    """
    p = copy.deepcopy(dict(params) if params is not None else load_params())
    p["optimise"] = {**p["optimise"], "top_paths": 1}
    t0 = time.perf_counter()
    ip = plan_transfers(squad, entry_state, xpts_by_gw, prices, gws, rules, p)
    t1 = time.perf_counter()
    beam = beam_plans(squad, entry_state, xpts_by_gw, prices, gws, rules, p)
    t2 = time.perf_counter()
    a, b = _p1(ip), _p1(beam)
    ip_moves, beam_moves = first_gw_moves(ip), first_gw_moves(beam)
    return {
        "ip_objective": a["objective"],
        "beam_objective": b["objective"],
        "difference": a["objective"] - b["objective"],
        "ip_moves": ip_moves,
        "beam_moves": beam_moves,
        "same_moves": ip_moves == beam_moves,
        "ip_horizon_net_xpts": a["horizon_net_xpts"],
        "beam_horizon_net_xpts": b["horizon_net_xpts"],
        "ip_horizon_hits": a["horizon_hits"],
        "beam_horizon_hits": b["horizon_hits"],
        "ip_status": a["solver_status"],
        "ip_seconds": t1 - t0,
        "beam_seconds": t2 - t1,
        "ip": ip,
        "beam": beam,
    }
