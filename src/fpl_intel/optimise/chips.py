"""Chip values and the chip call (contract `gold-phase3.md` §6, §10 v0.3/v0.4): pure functions on
Polars frames, no gold I/O. Chips are valued one at a time against the `p1` plan and are never
stacked inside a transfer plan (owner Q-P3-2).

`chip_values(squad, entry_state, xpts_by_gw, prices, gws, p1_frames, rules, params)` returns one
row per chip in `rules.chips.names` per horizon GW:

- **freehit** (GW g): the best one-GW squad from the whole market (`_constraints.add_squad`: quotas
  and `max_per_club`, a valid XI and a captain), budget = `squad_sell_value + bank`. An owned
  player costs his `sell_price`, anyone else `now_cost`. `chip_xpts` = that XI's xpts incl. the
  captain bonus; `baseline_xpts` = p1's `net_xpts` in g. p1's GW-g squad costs at most the same
  budget (prices are held, contract §0) and obeys the same rules, so it is a feasible Free Hit:
  the gain is >= 0 up to the tie-break (< 1e-3 pts), and `chip_xpts` is floored at the baseline to
  make it exact. A Free Hit below p1's own XI by more than that tolerance raises (a bug).
- **wildcard** (GW g): the transfer IP of `transfers.py` re-built here from the `_constraints`
  helpers (transfers.py is not changed) over GWs g..gw_to. In GW g any squad within
  `squad_sell_value + bank` (no hits, no `max_transfers_per_gw` bound); the FTs in hand are p1's
  `ft_before` for g and stay unchanged through the WC week (`rules.transfers.chips_keep_banked`,
  as `entry_state` derives FTs). From g+1 on the normal rules apply (FT banking, hits,
  `max_transfers_per_gw`), as in p1. GWs before g are p1's in both paths and cancel. Row g:
  `chip_xpts` = Σ_{gw>=g} (XI xpts + captain bonus − hits) of the WC path, `baseline_xpts` =
  Σ_{gw>=g} p1 `net_xpts`. The gain is a horizon gain on the row of the WC GW.
- **bboost** (GW g): `chip_xpts` = p1's net_xpts + p1's bench xpts in g (the gain is the bench).
- **3xc** (GW g): `chip_xpts` = p1's net_xpts + p1's captain xpts in g (the extra ×1, §6).

**Availability:** a chip is available in GW g when `entry_state.chips_json` marks it available,
g is in the same half as `target_gw` (`rules.chips.first_set_expires_after_gw` splits GW1..19 and
GW20..) and g <= `expires_after_gw` (null = the end of the season). Values are computed **only for
available rows**: an unavailable row has `chip_xpts = baseline_xpts` and gain 0 (this also skips
the wildcard IP, the costly one, for GWs where the chip cannot be played).

**Recommend:** `play` on the available row with the largest gain when that gain is > 0 (ties: the
earliest GW); other available rows `hold`; unavailable rows `unavailable`. Nothing is ever played.

**Expiry warning:** `expiry_warnings(values)` lists each available chip whose `expires_after_gw`
lies inside the horizon: "use or lose by GW{expiry}", with the `play` GW if there is one.

Why the wildcard gain is not bounded below by 0 or by the Free Hit gain:
- p1 may roll its FT in g and use two in g+1. The WC week keeps the banked FTs unchanged (no +1),
  so the WC path has one FT fewer in g+1 and may need a hit to copy p1. On most inputs the WC
  gain is >= 0, but it is not guaranteed.
- The Free Hit optimises GW g alone and reverts; the wildcard keeps its GW-g squad (bar FTs), so a
  squad built for one double GW can be worth less over the horizon than the FH gain in that GW.

Rows carry no `run_id` / `team_id` / provenance; the decision-run step adds them.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import polars as pl
import pulp

from fpl_intel.models.config import section
from fpl_intel.optimise._constraints import (
    TIE_BREAK,
    SquadRules,
    add_captaincy,
    add_squad,
    add_xi,
    binaries,
    chosen,
    solve,
)
from fpl_intel.optimise.lineup import BENCH, XI
from fpl_intel.optimise.transfers import BEST, horizon_xpts

FREEHIT, WILDCARD, BBOOST, TRIPLE = "freehit", "wildcard", "bboost", "3xc"
PLAY, HOLD_CHIP, UNAVAILABLE = "play", "hold", "unavailable"
# Contract §6: Triple Captain adds the captain's xpts once more (×3 instead of ×2). rules.yaml has
# no triple-captain multiplier yet (proposed in the T4 report); this is the contract's "extra ×1".
TRIPLE_EXTRA = 1.0
MAX_PERTURBATION = 1e-3  # total tie-break perturbation per IP, in points (contract §1 v0.3)

CHIP_COLS: dict[str, pl.DataType] = {
    "chip": pl.Utf8,
    "gw": pl.Int32,
    "available": pl.Boolean,
    "expires_after_gw": pl.Int32,
    "baseline_xpts": pl.Float64,
    "chip_xpts": pl.Float64,
    "gain_xpts": pl.Float64,
    "recommend": pl.Utf8,
}
WARN_COLS: dict[str, pl.DataType] = {
    "chip": pl.Utf8,
    "expires_after_gw": pl.Int32,
    "play_gw": pl.Int32,
    "message": pl.Utf8,
}


@dataclass(frozen=True)
class _Player:
    position: str
    club: int
    cost: int  # owned: sell_price (keeping or selling him); others: now_cost (price paid)
    owned: bool


@dataclass(frozen=True)
class _Market:
    players: dict[int, _Player]
    pool: list[int]  # sorted ids
    ranks: dict[int, int]  # tie-break rank within position: owned first, then by id
    step: float  # tie-break per rank and pick (before dividing by the number of GWs)


def _market(squad: pl.DataFrame, prices: pl.DataFrame, sr: SquadRules) -> _Market:
    need_s = {"player_id", "position", "club_id", "sell_price"} - set(squad.columns)
    need_p = {"player_id", "position", "club_id", "now_cost"} - set(prices.columns)
    if need_s or need_p:
        raise ValueError(f"missing columns: squad {sorted(need_s)}, prices {sorted(need_p)}")
    for name, frame in (("squad", squad), ("prices", prices)):
        if frame["player_id"].null_count() or frame["player_id"].n_unique() != frame.height:
            raise ValueError(f"{name} has null or duplicate player ids")
    if prices["now_cost"].null_count() or squad["sell_price"].null_count():
        raise ValueError("null now_cost or sell_price")
    players: dict[int, _Player] = {}
    for pid, pos, club, cost in prices.select(
        "player_id", "position", "club_id", "now_cost"
    ).rows():
        players[int(pid)] = _Player(str(pos), int(club), int(cost), False)
    for pid, pos, club, sell in squad.select(
        "player_id", "position", "club_id", "sell_price"
    ).rows():
        players[int(pid)] = _Player(str(pos), int(club), int(sell), True)
    owned = [p for p in players.values() if p.owned]
    counts = {pos: sum(p.position == pos for p in owned) for pos in sr.positions}
    if len(owned) != sr.size or counts != dict(sr.positions):
        raise ValueError(f"squad is not {sr.size} players with quotas {dict(sr.positions)}")
    pool = sorted(players)
    ranks: dict[int, int] = {}
    for pos in sorted({p.position for p in players.values()}):
        group = sorted((i for i in pool if players[i].position == pos),
                       key=lambda i: (not players[i].owned, i))  # fmt: skip
        ranks.update({i: r for r, i in enumerate(group, start=1)})
    bound = sum(q * sum(players[i].position == pos for i in pool) for pos, q in sr.positions.items())
    step = min(TIE_BREAK, MAX_PERTURBATION / (bound + 1))
    return _Market(players, pool, ranks, step)


def _lineup_value(xp: Mapping[tuple[int, int], float], gw: int, xi: list[int], cap: list[int],
                  extra: float) -> float:  # fmt: skip
    return sum(xp.get((i, gw), 0.0) for i in xi) + extra * sum(xp.get((i, gw), 0.0) for i in cap)


def free_hit(
    m: _Market,
    xp: Mapping[tuple[int, int], float],
    gw: int,
    budget: int,
    sr: SquadRules,
    time_limit_s: float,
) -> tuple[float, list[int]]:
    """Best one-GW squad (XI + captain) within `budget`: (XI xpts incl. captain bonus, squad ids)."""
    extra = sr.captain_multiplier - 1.0
    positions = {i: m.players[i].position for i in m.pool}
    clubs = {i: m.players[i].club for i in m.pool}
    prob = pulp.LpProblem(f"freehit_gw{gw}", pulp.LpMaximize)
    pick = binaries(prob, "pick", m.pool)
    xi = binaries(prob, "xi", m.pool)
    cap = binaries(prob, "cap", m.pool)
    add_squad(prob, pick, positions, clubs, sr, "fh")
    add_xi(prob, xi, positions, sr, "fh", pick=pick)
    add_captaincy(prob, cap, xi, "fh")
    prob += pulp.lpSum(m.players[i].cost * pick[i] for i in m.pool) <= budget, "fh_budget"
    prob += pulp.lpSum(
        xp.get((i, gw), 0.0) * (xi[i] + extra * cap[i]) - m.step * m.ranks[i] * pick[i]
        for i in m.pool
    )
    solve(prob, time_limit_s)
    return _lineup_value(xp, gw, chosen(xi), chosen(cap), extra), chosen(pick)


def wildcard(
    m: _Market,
    xp: Mapping[tuple[int, int], float],
    gws: Sequence[int],
    budget: int,
    ft0: int,
    rules: Mapping[str, Any],
    opt: Mapping[str, Any],
) -> tuple[float, list[list[int]]]:
    """Wildcard in `gws[0]`, normal transfers after (module doc). Returns (Σ XI xpts incl. captain
    bonus − hits over `gws`, squads per GW). `ft0`: FTs in hand in the WC week (kept through it)."""
    sr = SquadRules.from_rules(rules)
    tr = rules["transfers"]
    cap_ft, hit = int(tr["max_banked_free"]), float(tr["hit_cost"])
    bench_w, decay = float(opt["bench_weight"]), float(opt["gw_decay"])
    ft_value, max_tr = float(opt["ft_value"]), int(opt["max_transfers_per_gw"])
    extra = sr.captain_multiplier - 1.0
    pool, pl_ = m.pool, m.players
    positions = {i: pl_[i].position for i in pool}
    clubs = {i: pl_[i].club for i in pool}
    buyable = [i for i in pool if not pl_[i].owned]
    step = m.step / len(gws)

    prob = pulp.LpProblem("wildcard", pulp.LpMaximize)
    obj: list[Any] = []
    ft: Any = ft0
    spent: list[Any] = []
    picks, xis, caps, buys = [], [], [], []
    prev: dict[int, Any] = {}
    for k, gw in enumerate(gws):
        tag = f"g{k}"
        pick = binaries(prob, f"pick{k}", pool)
        xi = binaries(prob, f"xi{k}", pool)
        cap = binaries(prob, f"cap{k}", pool)
        add_squad(prob, pick, positions, clubs, sr, tag)
        add_xi(prob, xi, positions, sr, tag, pick=pick)
        add_captaincy(prob, cap, xi, tag)
        if k == 0:  # the wildcard: any squad within the budget, FTs kept
            spent += [-pl_[i].cost * pick[i] for i in pool]
            buy: dict[int, Any] = {}
        else:
            buy = binaries(prob, f"buy{k}", buyable)
            sell = binaries(prob, f"sell{k}", pool)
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
            spent += [pl_[i].cost * sell[i] for i in pool]
            spent += [-pl_[i].cost * buy[i] for i in buyable]
            obj.append(-hit * paid)
            ft = nxt
        prob += budget + pulp.lpSum(spent) >= 0, f"{tag}_budget"
        w = decay ** (gw - gws[0])
        obj += [
            w * xp.get((i, gw), 0.0) * (xi[i] + extra * cap[i] + bench_w * (pick[i] - xi[i]))
            - step * m.ranks[i] * pick[i]
            for i in pool
        ]
        prev = dict(pick)
        picks.append(pick)
        xis.append(xi)
        caps.append(cap)
        buys.append(buy)
    obj.append(ft_value * ft)
    prob += pulp.lpSum(obj)
    solve(prob, float(opt["time_limit_s"]))

    # Recompute the value from the moves (FTs and hits exactly as plans._frames does).
    total, ft_n = 0.0, ft0
    for k, gw in enumerate(gws):
        total += _lineup_value(xp, gw, chosen(xis[k]), chosen(caps[k]), extra)
        if k > 0:
            n = len(chosen(buys[k]))
            free = min(n, ft_n)
            total -= hit * (n - free)
            ft_n = min(cap_ft, ft_n - free + 1)
    return total, [chosen(p) for p in picks]


def _chip_state(entry_state: pl.DataFrame, names: Sequence[str]) -> dict[str, dict]:
    chips = json.loads(entry_state["chips_json"][0])
    missing = set(names) - set(chips)
    if missing:
        raise ValueError(f"entry_state.chips_json has no state for {sorted(missing)}")
    return {c: chips[c] for c in names}


def is_available(state: Mapping[str, Any], gw: int, target_gw: int, split: int) -> bool:
    """Contract §6: available in entry_state, `gw` in the same half as `target_gw`, gw <= expiry."""
    expiry = state.get("expires_after_gw")
    return (
        bool(state["available"])
        and (gw <= split) == (target_gw <= split)
        and (expiry is None or gw <= int(expiry))
    )


def _p1(p1_frames: Any, gws: Sequence[int]) -> tuple[dict[int, dict], pl.DataFrame]:
    plans = p1_frames.plans.filter(pl.col("plan_id") == BEST)
    lineup = p1_frames.lineup.filter(pl.col("plan_id") == BEST)
    rows = {int(r["gw"]): r for r in plans.iter_rows(named=True)}
    if sorted(rows) != list(gws) or plans.height != len(gws):
        raise ValueError(f"p1 plans do not cover the horizon {list(gws)} once per GW")
    return rows, lineup


def recommend(values: pl.DataFrame) -> pl.DataFrame:
    """Fill `recommend` per contract §6 (play / hold / unavailable), chip by chip."""
    out = []
    for chip in values["chip"].unique(maintain_order=True).to_list():
        rows = values.filter(pl.col("chip") == chip).sort("gw")
        avail = rows.filter(pl.col("available"))
        play_gw = None
        if avail.height:
            best = float(avail["gain_xpts"].max())
            if best > 0:
                play_gw = int(avail.filter(pl.col("gain_xpts") == best)["gw"].min())
        out.append(
            rows.with_columns(
                pl.when(~pl.col("available"))
                .then(pl.lit(UNAVAILABLE))
                .when(pl.col("gw") == (play_gw if play_gw is not None else -1))
                .then(pl.lit(PLAY))
                .otherwise(pl.lit(HOLD_CHIP))
                .alias("recommend")
            )
        )
    return pl.concat(out) if out else values


def chip_values(
    squad: pl.DataFrame,
    entry_state: pl.DataFrame,
    xpts_by_gw: pl.DataFrame,
    prices: pl.DataFrame,
    gws: Sequence[int],
    p1_frames: Any,
    rules: Mapping[str, Any],
    params: Mapping[str, Any] | None,
) -> pl.DataFrame:
    """`gold.chip_values` rows (contract §6) without run_id / team_id / provenance.

    `squad`: `my_squad` rows (`player_id`, `position`, `club_id`, `sell_price`). `entry_state`: one
    row (`target_gw`, `bank`, `squad_sell_value`, `chips_json`). `xpts_by_gw`: projection rows
    (`player_id`, `gw`, `xpts`). `prices`: the buyable market (`player_id`, `position`, `club_id`,
    `now_cost`). `p1_frames`: `transfers.plan_transfers(...)` output (its `plans` and `lineup`;
    only `plan_id == 'p1'` rows are read). Sorted by chip (rules order) then GW.
    """
    gws = sorted({int(g) for g in gws})
    if not gws:
        raise ValueError("empty horizon")
    if entry_state.height != 1:
        raise ValueError("entry_state must have exactly one row")
    es = entry_state.row(0, named=True)
    target_gw, bank, sell_value = int(es["target_gw"]), int(es["bank"]), int(es["squad_sell_value"])
    if bank < 0:
        raise ValueError(f"bank {bank} < 0")
    if sell_value != int(squad["sell_price"].sum()):
        raise ValueError(
            f"entry_state.squad_sell_value {sell_value} != Σ squad sell_price "
            f"{int(squad['sell_price'].sum())}"
        )
    budget = sell_value + bank
    sr = SquadRules.from_rules(rules)
    opt = section(params, "optimise")
    time_limit = float(opt["time_limit_s"])
    names = [str(c) for c in rules["chips"]["names"]]
    split = int(rules["chips"]["first_set_expires_after_gw"])
    state = _chip_state(entry_state, names)
    m = _market(squad, prices, sr)
    xp = horizon_xpts(xpts_by_gw, gws)
    p1, p1_lineup = _p1(p1_frames, gws)
    net = {g: float(p1[g]["net_xpts"]) for g in gws}

    rows = []
    for chip in names:
        expiry = state[chip].get("expires_after_gw")
        for j, g in enumerate(gws):
            avail = is_available(state[chip], g, target_gw, split)
            if chip == WILDCARD:
                base = sum(net[h] for h in gws[j:])
            else:
                base = net[g]
            value = base
            if avail and chip == FREEHIT:
                fh, _ = free_hit(m, xp, g, budget, sr, time_limit)
                if fh < float(p1[g]["xi_xpts"]) - MAX_PERTURBATION:
                    raise RuntimeError(f"Free Hit GW{g} {fh:.4f} below p1's XI: solver bug")
                value = max(fh, base)
            elif avail and chip == WILDCARD:
                value, _ = wildcard(m, xp, gws[j:], budget, int(p1[g]["ft_before"]), rules, opt)
            elif avail and chip in (BBOOST, TRIPLE):
                lu = p1_lineup.filter(pl.col("gw") == g)
                if chip == BBOOST:
                    extra = float(lu.filter(pl.col("role") == BENCH)["xpts"].sum())
                else:
                    cap = lu.filter((pl.col("role") == XI) & pl.col("is_captain"))
                    if cap.height != 1:
                        raise ValueError(f"p1 GW{g} lineup has {cap.height} captains")
                    extra = TRIPLE_EXTRA * float(cap["xpts"][0])
                value = base + extra
            elif avail:
                raise ValueError(f"no valuation for chip {chip!r}")
            rows.append(
                {
                    "chip": chip,
                    "gw": g,
                    "available": avail,
                    "expires_after_gw": None if expiry is None else int(expiry),
                    "baseline_xpts": base,
                    "chip_xpts": value,
                    "gain_xpts": value - base,
                    "recommend": HOLD_CHIP,
                }
            )
    return recommend(pl.DataFrame(rows, schema=CHIP_COLS))


def expiry_warnings(values: pl.DataFrame) -> pl.DataFrame:
    """Chips available in the horizon whose `expires_after_gw` falls inside it (contract §6): one
    row each with "use or lose by GW{expiry}" and the `play` GW (null when none is recommended;
    the contract's warning case). Rules order of `values` is kept."""
    if values.height == 0:
        return pl.DataFrame(schema=WARN_COLS)
    lo, hi = int(values["gw"].min()), int(values["gw"].max())
    out = []
    for chip in values["chip"].unique(maintain_order=True).to_list():
        rows = values.filter(pl.col("chip") == chip)
        expiry = rows["expires_after_gw"][0]
        if expiry is None or not rows["available"].any() or not lo <= int(expiry) <= hi:
            continue
        play = rows.filter(pl.col("recommend") == PLAY)["gw"]
        out.append(
            {
                "chip": chip,
                "expires_after_gw": int(expiry),
                "play_gw": int(play[0]) if play.len() else None,
                "message": f"use or lose by GW{int(expiry)}",
            }
        )
    return pl.DataFrame(out, schema=WARN_COLS)
