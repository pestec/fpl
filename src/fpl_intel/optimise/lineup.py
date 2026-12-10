"""Lineup and captain (contract `gold-phase3.md` §4): pure functions on Polars frames, no gold I/O.

- `best_lineup(squad, xpts_by_gw, gw, rules, params)`: one plan-GW's `gold.lineup` rows. The XI is
  the integer program max Σ xpts·xi + (captain_multiplier − 1)·xpts·captain over a valid formation
  (`rules.yaml squad.formation_min/max`, `starting_xi`), with the §1 tie-break (lower player id wins
  a tie). Expected points per player are `projections.xpts` summed over the GW's fixtures (a double
  GW sums both; a player with no row, e.g. a blank GW, has 0). Bench: `bench_order` 1 is the bench
  goalkeeper (FPL slot 12), then outfielders by xpts descending (ties: lower player id). Captain =
  the IP's captain (highest xpts in the XI); vice = the next XI player by xpts. For the target GW
  the caller replaces both with the `captain_table` pick (`set_captain`).
- `captain_table(xi, sim_player, target_gw, params, risk_appetite)`: `gold.captain` rows. The XI
  players with a single-GW `sim_player` row for the target GW, ranked by `mean` (ties: lower id),
  top `optimise.captain_candidates`. `pick_balanced` = max mean, `pick_safe` = min blank_pct,
  `pick_bold` = max haul_pct; ties → higher mean → lower player id. `is_captain` marks the pick of
  `risk_appetite` (`config/team.yaml`); `is_vice` the highest-mean other candidate.
- `set_captain(lineup, captain)`: copies `is_captain` / `is_vice` from a captain table into the
  lineup rows (the XI must contain both).

Rows carry no `run_id` / `team_id` / `plan_id`: the decision-run step adds them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import polars as pl
import pulp

from fpl_intel.models.config import section
from fpl_intel.optimise._constraints import (
    GKP,
    SquadRules,
    add_captaincy,
    add_xi,
    binaries,
    chosen,
    solve,
    tie_break,
)

XI = "xi"
BENCH = "bench"
RISK_PICKS: dict[str, str] = {"safe": "pick_safe", "balanced": "pick_balanced", "bold": "pick_bold"}

LINEUP_COLS: dict[str, pl.DataType] = {
    "gw": pl.Int32,
    "player_id": pl.Int32,
    "role": pl.Utf8,
    "bench_order": pl.Int32,
    "is_captain": pl.Boolean,
    "is_vice": pl.Boolean,
    "xpts": pl.Float64,
    "formation": pl.Utf8,
}
CAPTAIN_COLS: dict[str, pl.DataType] = {
    "player_id": pl.Int32,
    "rank": pl.Int32,
    "mean": pl.Float64,
    "haul_pct": pl.Float64,
    "blank_pct": pl.Float64,
    "p10": pl.Float64,
    "p90": pl.Float64,
    "pick_safe": pl.Boolean,
    "pick_balanced": pl.Boolean,
    "pick_bold": pl.Boolean,
    "is_captain": pl.Boolean,
    "is_vice": pl.Boolean,
}


def gw_xpts(squad: pl.DataFrame, xpts_by_gw: pl.DataFrame, gw: int) -> dict[int, float]:
    """Per squad player, `xpts` summed over his rows for `gw` (0 when he has none)."""
    ids = [int(p) for p in squad["player_id"]]
    rows = (
        xpts_by_gw.filter((pl.col("gw") == gw) & pl.col("player_id").is_in(ids))
        .group_by("player_id")
        .agg(pl.col("xpts").sum())
    )
    got = {int(p): float(x) for p, x in rows.select("player_id", "xpts").rows()}
    return {pid: got.get(pid, 0.0) for pid in ids}


def _check_squad(squad: pl.DataFrame, rules: SquadRules) -> dict[int, str]:
    missing = {"player_id", "position"} - set(squad.columns)
    if missing:
        raise ValueError(f"squad is missing columns {sorted(missing)}")
    if squad["player_id"].null_count() or squad["player_id"].n_unique() != squad.height:
        raise ValueError("squad has null or duplicate player ids")
    positions = {int(p): str(q) for p, q in squad.select("player_id", "position").rows()}
    counts = {p: sum(q == p for q in positions.values()) for p in rules.positions}
    if squad.height != rules.size or counts != dict(rules.positions):
        raise ValueError(
            f"squad is not {rules.size} players with quotas {dict(rules.positions)}: {counts}"
        )
    return positions


def _rank_key(xpts: Mapping[int, float]):
    return lambda pid: (-xpts[pid], pid)


def best_lineup(
    squad: pl.DataFrame,
    xpts_by_gw: pl.DataFrame,
    gw: int,
    rules: Mapping[str, Any],
    params: Mapping[str, Any] | None,
) -> pl.DataFrame:
    """`gold.lineup` rows (one per squad player) for `gw`, sorted by player id.

    `squad`: `player_id`, `position` (exactly `rules.squad.size` players with the position
    quotas). `xpts_by_gw`: `player_id`, `gw`, `xpts` (projection rows; doubles have two). Raises
    `OptimiseError` if the solver finds no feasible XI.
    """
    sr = SquadRules.from_rules(rules)
    time_limit = float(section(params, "optimise")["time_limit_s"])
    positions = _check_squad(squad, sr)
    xpts = gw_xpts(squad, xpts_by_gw, gw)
    ids = sorted(positions)
    eps = tie_break(ids)
    extra = sr.captain_multiplier - 1.0

    prob = pulp.LpProblem(f"lineup_gw{gw}", pulp.LpMaximize)
    xi = binaries(prob, "xi", ids)
    cap = binaries(prob, "cap", ids)
    prob += pulp.lpSum(
        (xpts[i] - eps[i]) * xi[i] + extra * (xpts[i] - eps[i]) * cap[i] for i in ids
    )
    add_xi(prob, xi, positions, sr, "lineup")
    add_captaincy(prob, cap, xi, "lineup")
    solve(prob, time_limit)

    starters = chosen(xi)
    captain = chosen(cap)
    if len(starters) != sr.xi_size or len(captain) != 1:  # defensive: the IP forbids this
        raise RuntimeError(f"solver returned {len(starters)} starters, {len(captain)} captains")
    key = _rank_key(xpts)
    vice = sorted((i for i in starters if i != captain[0]), key=key)[0]
    rest = [i for i in ids if i not in set(starters)]
    bench = sorted((i for i in rest if positions[i] == GKP), key=key) + sorted(
        (i for i in rest if positions[i] != GKP), key=key
    )
    order = {pid: n for n, pid in enumerate(bench, start=1)}
    label = sr.formation({p: sum(positions[i] == p for i in starters) for p in sr.positions})
    rows = [
        {
            "gw": gw,
            "player_id": pid,
            "role": BENCH if pid in order else XI,
            "bench_order": order.get(pid),
            "is_captain": pid == captain[0],
            "is_vice": pid == vice,
            "xpts": xpts[pid],
            "formation": label,
        }
        for pid in ids
    ]
    return pl.DataFrame(rows, schema=LINEUP_COLS)


def captain_table(
    xi: pl.DataFrame,
    sim_player: pl.DataFrame,
    target_gw: int,
    params: Mapping[str, Any] | None,
    risk_appetite: str,
) -> pl.DataFrame:
    """`gold.captain` rows (contract §4) plus `is_captain` / `is_vice`, sorted by rank.

    `xi`: the plan's target-GW lineup rows (only `role == 'xi'` rows are used when a `role`
    column is present) or just `player_id`s. `sim_player`: `gold.sim_player` rows; the single-GW
    window `gw_from = gw_to = target_gw` is used. XI players without that row (not simulated:
    unavailable or no fixture) are not candidates.
    """
    if risk_appetite not in RISK_PICKS:
        raise ValueError(
            f"risk_appetite must be one of {sorted(RISK_PICKS)}, not {risk_appetite!r}"
        )
    n_cand = int(section(params, "optimise")["captain_candidates"])
    if n_cand < 1:
        raise ValueError("optimise.captain_candidates must be >= 1")
    if "role" in xi.columns:
        xi = xi.filter(pl.col("role") == XI)
    ids = [int(p) for p in xi["player_id"].unique()]
    stats = ("mean", "haul_pct", "blank_pct", "p10", "p90")
    cand = (
        sim_player.filter(
            (pl.col("gw_from") == target_gw)
            & (pl.col("gw_to") == target_gw)
            & pl.col("player_id").is_in(ids)
        )
        .select(pl.col("player_id").cast(pl.Int32), *(pl.col(c).cast(pl.Float64) for c in stats))
        .sort(["mean", "player_id"], descending=[True, False])
        .head(n_cand)
    )
    if cand["player_id"].n_unique() != cand.height:
        raise ValueError(f"sim_player has duplicate GW{target_gw} rows for an XI player")
    if cand.height == 0:
        raise ValueError(f"no XI player has a GW{target_gw} sim_player row")
    recs = cand.rows(named=True)

    def best(metric: str, sign: float) -> int:
        # sign +1: max metric; -1: min metric. Ties: higher mean, then lower player id.
        return min(recs, key=lambda r: (-sign * r[metric], -r["mean"], r["player_id"]))["player_id"]

    picks = {
        "pick_balanced": best("mean", 1.0),
        "pick_safe": best("blank_pct", -1.0),
        "pick_bold": best("haul_pct", 1.0),
    }
    captain = picks[RISK_PICKS[risk_appetite]]
    others = [r["player_id"] for r in recs if r["player_id"] != captain]  # already by mean, id
    vice = others[0] if others else None
    out = cand.with_columns(
        pl.int_range(1, cand.height + 1, dtype=pl.Int32).alias("rank"),
        *(pl.col("player_id").eq(pid).alias(name) for name, pid in picks.items()),
        pl.col("player_id").eq(captain).alias("is_captain"),
        pl.col("player_id").eq(vice if vice is not None else -1).alias("is_vice"),
    )
    return out.select(list(CAPTAIN_COLS)).cast(CAPTAIN_COLS)


def set_captain(lineup: pl.DataFrame, captain: pl.DataFrame) -> pl.DataFrame:
    """Lineup rows (one GW) with the armbands of a `captain_table`. With a single candidate (no
    vice in the table) the lineup's own vice is kept unless he is the new captain, in which case
    the next XI player by xpts takes it."""
    cap = captain.filter(pl.col("is_captain"))["player_id"].to_list()
    vice = captain.filter(pl.col("is_vice"))["player_id"].to_list()
    if len(cap) != 1 or len(vice) > 1:
        raise ValueError("captain table must mark exactly one captain and at most one vice")
    starters = lineup.filter(pl.col("role") == XI)
    xi_ids = set(starters["player_id"].to_list())
    if cap[0] not in xi_ids or (vice and vice[0] not in xi_ids):
        raise ValueError("captain and vice must be in the XI")
    if vice:
        new_vice = vice[0]
    else:
        old = lineup.filter(pl.col("is_vice"))["player_id"].to_list()
        if old and old[0] != cap[0]:
            new_vice = old[0]
        else:
            xp = dict(zip(starters["player_id"], starters["xpts"], strict=True))
            new_vice = sorted((p for p in xi_ids if p != cap[0]), key=_rank_key(xp))[0]
    return lineup.with_columns(
        (pl.col("player_id") == cap[0]).alias("is_captain"),
        (pl.col("player_id") == new_vice).alias("is_vice"),
    )
