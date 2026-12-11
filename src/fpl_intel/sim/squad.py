"""Squad simulation for one FPL entry (gold contract phase 2, §8): the `hold` plan.

Given the squad (15 players) and each player's simulated event points, expected bonus and minutes
per GW (from ``montecarlo.simulate_players``, the same keyed streams as ``gold.sim_player``), per
GW:

- **Lineup** (`pick_lineup`): the valid XI with the highest expected points (``projections.xpts``
  summed over the GW's fixtures). Every formation allowed by `rules.yaml squad.formation_min` /
  `formation_max` with `starting_xi` players is enumerated; within a position the best players by
  xpts start (ties: lower player id). Bench = the squad's other players: goalkeepers first (FPL's
  bench slot 12), then outfielders by xpts. Captain = highest xpts in the XI, vice = second.
- **Points per sim** (`xi_weights`, `xi_points`), as FPL scores them:
  *autosubs*: each starter (in XI order) with 0 minutes in all his GW fixtures is replaced by the
  first bench player, in bench order, who played, is not already used, and keeps the formation
  inside [formation_min, formation_max] (so a goalkeeper is only replaced by a goalkeeper and a
  DEF whose exit would leave fewer than the minimum DEF is only replaced by a DEF);
  *captaincy*: the captain's points are multiplied by `squad.captain_multiplier`; if the captain
  did not play, the vice-captain's are (if he played).
- **Event points and expected bonus** (sim 0.2.0, T2f): the same per-sim weights (who is on the
  pitch after autosubs, x the multiplier for whoever holds the armband) are applied to the
  players' whole event points (`SquadGW.points`) and to their expected bonus (`SquadGW.bonus`),
  so a sub's bonus counts when he comes on and the captain's bonus is multiplied too.
- `simulate_squad` returns per GW the XI event points and XI expected bonus per sim, and the
  horizon sums; `summarise_squad` turns them into `gold.sim_squad` rows and the squad rows of
  `gold.sim_hist` (`basis = 'xi'`). As in `sim_player`, ``xi_mean`` = mean(XI event points) +
  mean(XI expected bonus), while the quantiles (``inverted_cdf``) and the histogram use the
  event points only; no horizon row when the horizon is a single GW.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from fpl_intel.sim.montecarlo import MODEL_VERSION, POSITIONS, PlayerSim
from fpl_intel.sim.summary import QUANTILES, SIM_HIST_COLS, histogram, integer_points

HOLD = "hold"
XI_BASIS = "xi"

SIM_SQUAD_COLS: dict[str, pl.DataType] = {
    "team_id": pl.Int32,
    "horizon": pl.Int32,
    "plan_id": pl.Utf8,
    "gw_from": pl.Int32,
    "gw_to": pl.Int32,
    "xi_mean": pl.Float64,
    "xi_p10": pl.Float64,
    "xi_p50": pl.Float64,
    "xi_p90": pl.Float64,
    "delta_vs_hold_mean": pl.Float64,
    "beats_hold_pct": pl.Float64,
    "worse_than_hold_pct": pl.Float64,
    "hit_cost": pl.Int32,
    "net_after_hits_mean": pl.Float64,
    "model_version": pl.Utf8,
}


# --- rules ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Formation:
    """`rules.yaml: squad` XI rules."""

    xi_size: int
    min: Mapping[str, int]
    max: Mapping[str, int]
    captain_multiplier: float

    @classmethod
    def from_rules(cls, rules: Mapping[str, Any]) -> Formation:
        sq = rules["squad"]
        lo = {p: int(sq["formation_min"][p]) for p in POSITIONS}
        hi = {p: int(sq["formation_max"][p]) for p in POSITIONS}
        size = int(sq["starting_xi"])
        if any(lo[p] > hi[p] for p in POSITIONS) or sum(lo.values()) > size:
            raise ValueError(f"inconsistent formation rules: min {lo}, max {hi}, XI {size}")
        return cls(size, lo, hi, float(sq["captain_multiplier"]))

    def valid(self, counts: Mapping[str, int]) -> bool:
        return sum(counts.values()) == self.xi_size and all(
            self.min[p] <= counts.get(p, 0) <= self.max[p] for p in POSITIONS
        )

    def shapes(self) -> list[dict[str, int]]:
        """Every valid {position: count} XI shape, in a fixed order."""
        ranges = [range(self.min[p], self.max[p] + 1) for p in POSITIONS]
        out = []
        for combo in itertools.product(*ranges):
            counts = dict(zip(POSITIONS, combo, strict=True))
            if self.valid(counts):
                out.append(counts)
        return out


# --- lineup ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Lineup:
    """Indices into the squad arrays: XI (by position, then xpts), bench in order, captain, vice."""

    xi: tuple[int, ...]
    bench: tuple[int, ...]
    captain: int
    vice: int


def pick_lineup(
    positions: Sequence[str], xpts: Sequence[float], player_ids: Sequence[int], formation: Formation
) -> Lineup:
    """Best valid XI by expected points; bench GKP first, then outfielders by xpts."""
    k = len(positions)
    if not len(xpts) == len(player_ids) == k:
        raise ValueError("positions, xpts and player_ids must have the same length")
    unknown = sorted({p for p in positions if p not in POSITIONS})
    if unknown:
        raise ValueError(f"unknown positions {unknown}")

    def rank(i: int) -> tuple[float, int]:
        return (-float(xpts[i]), int(player_ids[i]))

    by_pos = {p: sorted((i for i in range(k) if positions[i] == p), key=rank) for p in POSITIONS}
    best: tuple[float, tuple[int, ...]] | None = None
    for shape in formation.shapes():
        if any(len(by_pos[p]) < shape[p] for p in POSITIONS):
            continue
        xi = tuple(i for p in POSITIONS for i in by_pos[p][: shape[p]])
        total = float(sum(float(xpts[i]) for i in xi))
        if best is None or total > best[0] + 1e-12:
            best = (total, xi)
    if best is None:
        raise ValueError(f"no valid XI from positions {sorted(positions)}")
    xi = best[1]
    rest = [i for i in range(k) if i not in xi]
    bench = tuple(
        sorted((i for i in rest if positions[i] == "GKP"), key=rank)
        + sorted((i for i in rest if positions[i] != "GKP"), key=rank)
    )
    ranked = sorted(xi, key=rank)
    if len(ranked) < 2:
        raise ValueError("an XI needs at least two players for a captain and a vice")
    return Lineup(xi=xi, bench=bench, captain=ranked[0], vice=ranked[1])


# --- points per sim -------------------------------------------------------------------------


def xi_weights(
    minutes: np.ndarray,
    positions: Sequence[str],
    lineup: Lineup,
    formation: Formation,
    autosubs: bool = True,
) -> np.ndarray:
    """Per player and sim, how many times his points count for the XI (`minutes`: (squad size,
    n_sims) for one GW): 0 off the pitch, 1 on it, `captain_multiplier` with the armband.

    A player "played" when his minutes over the GW's fixtures are > 0. With `autosubs`, a starter
    who did not play is replaced by the first bench player who played, is unused and keeps the
    formation valid. The captain's weight is `captain_multiplier`, or the vice's if the captain
    did not play (no extra weight when neither played).
    """
    if minutes.ndim != 2 or minutes.shape[0] != len(positions):
        raise ValueError("minutes must be (squad size, n_sims) and match positions")
    n = minutes.shape[1]
    played = minutes > 0
    on = np.zeros(minutes.shape, dtype=bool)
    on[list(lineup.xi)] = True
    if autosubs:
        counts = {p: np.full(n, sum(positions[i] == p for i in lineup.xi)) for p in POSITIONS}
        used = np.zeros(minutes.shape, dtype=bool)
        for s in lineup.xi:
            out = ~played[s]
            ps = positions[s]
            for b in lineup.bench:
                pb = positions[b]
                ok = out & played[b] & ~used[b]
                if pb != ps:
                    ok &= (counts[ps] - 1 >= formation.min[ps]) & (
                        counts[pb] + 1 <= formation.max[pb]
                    )
                if not ok.any():
                    continue
                on[s] &= ~ok
                on[b] |= ok
                used[b] |= ok
                counts[ps] = counts[ps] - ok
                counts[pb] = counts[pb] + ok
                out = out & ~ok
    weights = on.astype(float)
    extra = formation.captain_multiplier - 1.0
    cap, vice = lineup.captain, lineup.vice
    weights[cap] += extra * played[cap]
    weights[vice] += extra * (~played[cap] & played[vice])
    return weights


def xi_points(
    points: np.ndarray,
    minutes: np.ndarray,
    positions: Sequence[str],
    lineup: Lineup,
    formation: Formation,
    autosubs: bool = True,
) -> np.ndarray:
    """XI points per sim (`points`, `minutes`: (squad size, n_sims) for one GW), weighted by
    `xi_weights`. Works the same for event points and for expected bonus."""
    if points.shape != minutes.shape:
        raise ValueError("points / minutes must be (squad size, n_sims) and match positions")
    weights = xi_weights(minutes, positions, lineup, formation, autosubs)
    return (weights * points).sum(axis=0)


# --- the squad ------------------------------------------------------------------------------


@dataclass
class SquadGW:
    gw: int
    player_ids: tuple[int, ...]  # squad order (the index space of `lineup`)
    lineup: Lineup
    xpts: np.ndarray  # per squad player, summed over the GW's fixtures
    points: np.ndarray  # XI event points per sim, with autosubs (whole numbers)
    points_no_autosubs: np.ndarray
    bonus: np.ndarray  # XI expected bonus per sim, with autosubs (captain's multiplied)
    bonus_no_autosubs: np.ndarray

    def ids(self, indices: Iterable[int]) -> list[int]:
        return [self.player_ids[i] for i in indices]

    @property
    def mean(self) -> float:
        """Expected XI points with autosubs: event points' mean + expected bonus' mean."""
        return float(self.points.mean() + self.bonus.mean())

    @property
    def mean_no_autosubs(self) -> float:
        return float(self.points_no_autosubs.mean() + self.bonus_no_autosubs.mean())


@dataclass
class SquadSim:
    gw_from: int
    gw_to: int
    gws: list[SquadGW]

    @property
    def horizon_points(self) -> np.ndarray:
        return np.sum([g.points for g in self.gws], axis=0)

    @property
    def horizon_bonus(self) -> np.ndarray:
        return np.sum([g.bonus for g in self.gws], axis=0)


def simulate_squad(
    squad: pl.DataFrame,
    xpts: pl.DataFrame,
    sims: Iterable[PlayerSim],
    gw_from: int,
    gw_to: int,
    n_sims: int,
    formation: Formation,
) -> SquadSim:
    """Hold plan over GWs `gw_from..gw_to`.

    `squad`: `player_id`, `position` (one row per squad player). `xpts`: `player_id`, `gw`,
    `xpts` projection rows (a double has two rows; a blank or unprojected player has none and
    counts as 0). `sims`: `PlayerSim`s for (a subset of) the squad; a squad player without a sim
    (p_available 0 or no fixture) scores 0 and does not play. Event points (`sim.points`) and
    expected bonus (`sim.bonus`) go through the same XI weights.
    """
    if squad["player_id"].n_unique() != squad.height:
        raise ValueError("squad has duplicate player ids")
    squad = squad.sort("player_id")
    ids = tuple(int(p) for p in squad["player_id"])
    positions = [str(p) for p in squad["position"]]
    index = {pid: i for i, pid in enumerate(ids)}
    k = len(ids)
    gws = list(range(gw_from, gw_to + 1))
    pts = np.zeros((len(gws), k, n_sims))
    bonus = np.zeros((len(gws), k, n_sims))
    mins = np.zeros((len(gws), k, n_sims))
    for sim in sims:
        if sim.player_id not in index:
            raise ValueError(f"player {sim.player_id} is not in the squad")
        if sim.points.shape[1] != n_sims:
            raise ValueError(f"player {sim.player_id}: {sim.points.shape[1]} sims, not {n_sims}")
        for j, gw in enumerate(sim.gws):
            if not gw_from <= gw <= gw_to:
                raise ValueError(f"player {sim.player_id}: GW {gw} outside [{gw_from}, {gw_to}]")
            pts[gw - gw_from, index[sim.player_id]] = sim.points[j]
            bonus[gw - gw_from, index[sim.player_id]] = sim.bonus[j]
            mins[gw - gw_from, index[sim.player_id]] = sim.minutes[j]

    exp = (
        xpts.filter(pl.col("player_id").is_in(list(ids)))
        .group_by("player_id", "gw")
        .agg(pl.col("xpts").sum())
    )
    exp_by = {
        (int(r[0]), int(r[1])): float(r[2]) for r in exp.select("player_id", "gw", "xpts").rows()
    }
    out: list[SquadGW] = []
    for g, gw in enumerate(gws):
        x = np.array([exp_by.get((pid, gw), 0.0) for pid in ids])
        lineup = pick_lineup(positions, x, ids, formation)
        w = xi_weights(mins[g], positions, lineup, formation)
        w0 = xi_weights(mins[g], positions, lineup, formation, autosubs=False)
        out.append(
            SquadGW(
                gw=gw,
                player_ids=ids,
                lineup=lineup,
                xpts=x,
                points=(w * pts[g]).sum(axis=0),
                points_no_autosubs=(w0 * pts[g]).sum(axis=0),
                bonus=(w * bonus[g]).sum(axis=0),
                bonus_no_autosubs=(w0 * bonus[g]).sum(axis=0),
            )
        )
    return SquadSim(gw_from, gw_to, out)


def squad_windows(result: SquadSim) -> list[tuple[int, int, np.ndarray, np.ndarray]]:
    """(gw_from, gw_to, XI event points, XI expected bonus) per GW, then the horizon (omitted
    for a one-GW horizon)."""
    windows = [(g.gw, g.gw, g.points, g.bonus) for g in result.gws]
    if result.gw_from != result.gw_to:
        windows.append((result.gw_from, result.gw_to, result.horizon_points, result.horizon_bonus))
    return windows


def xi_summary(points: np.ndarray, bonus: np.ndarray) -> tuple[float, float, float, float]:
    """(mean, p10, p50, p90) of XI points per sim: mean = mean(event points) + mean(expected
    bonus); the quantiles (``inverted_cdf``) use whole event points only."""
    q = np.quantile(integer_points(points), QUANTILES, method="inverted_cdf")
    return float(points.mean() + bonus.mean()), float(q[0]), float(q[1]), float(q[2])


def sim_squad_row(
    team_id: int,
    horizon: int,
    plan_id: str,
    gw_from: int,
    gw_to: int,
    points: np.ndarray,
    bonus: np.ndarray,
    hit_cost: int = 0,
    paired: tuple[float, float, float] | None = None,
) -> dict[str, Any]:
    """One `gold.sim_squad` row (no run_id / inputs_hash). `paired` = (delta_vs_hold_mean,
    beats_hold_pct, worse_than_hold_pct), None for the hold plan."""
    mean, p10, p50, p90 = xi_summary(points, bonus)
    delta, beats, worse = paired if paired is not None else (None, None, None)
    return {
        "team_id": team_id,
        "horizon": horizon,
        "plan_id": plan_id,
        "gw_from": gw_from,
        "gw_to": gw_to,
        "xi_mean": mean,
        "xi_p10": p10,
        "xi_p50": p50,
        "xi_p90": p90,
        "delta_vs_hold_mean": delta,
        "beats_hold_pct": beats,
        "worse_than_hold_pct": worse,
        "hit_cost": int(hit_cost),
        "net_after_hits_mean": mean - int(hit_cost),
        "model_version": MODEL_VERSION,
    }


def summarise_squad(
    result: SquadSim, team_id: int, n_sims: int, plan_id: str = HOLD
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(`sim_squad` rows, squad rows of `sim_hist`) without run_id / inputs_hash.
    `horizon` = the number of GWs simulated (``gw_to - gw_from + 1``)."""
    rows: list[dict[str, Any]] = []
    hist: list[pl.DataFrame] = []
    subject = f"{team_id}:{plan_id}"
    horizon = result.gw_to - result.gw_from + 1
    for lo_gw, hi_gw, points, bonus in squad_windows(result):
        if points.shape != (n_sims,) or bonus.shape != (n_sims,):
            raise ValueError(f"window {lo_gw}-{hi_gw}: {points.shape} points, not ({n_sims},)")
        rows.append(sim_squad_row(team_id, horizon, plan_id, lo_gw, hi_gw, points, bonus))
        bins, counts = histogram(integer_points(points))
        m = len(bins)
        hist.append(
            pl.DataFrame(
                {
                    "subject_type": ["squad"] * m,
                    "subject_id": [subject] * m,
                    "basis": [XI_BASIS] * m,
                    "gw_from": [lo_gw] * m,
                    "gw_to": [hi_gw] * m,
                    "bin": bins,
                    "lo": bins.astype(np.float64),
                    "hi": bins.astype(np.float64) + 1.0,
                    "count": counts,
                    "model_version": [MODEL_VERSION] * m,
                },
                schema=SIM_HIST_COLS,
            )
        )
    sim_squad = pl.DataFrame(rows, schema=SIM_SQUAD_COLS)
    sim_hist = pl.concat(hist) if hist else pl.DataFrame(schema=SIM_HIST_COLS)
    return sim_squad, sim_hist
