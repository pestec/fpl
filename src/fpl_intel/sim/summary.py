"""Summaries of player sims: `gold.sim_player` (§6) and the player rows of `gold.sim_hist` (§7).

A ``PlayerSim`` carries whole **event points** per sim (``points``) and the **expected bonus** for
the simulated minutes (``bonus``) separately (sim 0.2.0, T2f).

- ``mean`` = mean(event points) + mean(expected bonus): the expected points, unchanged by keeping
  the bonus apart.
- Every distribution statistic uses the event points only: P10/P50/P90 (``inverted_cdf``, so they
  are sample values, i.e. integers), ``haul_pct = P(points >= haul_min_pts)``,
  ``blank_pct = P(points <= blank_max_pts)`` and the histogram's unit bins ``[bin, bin + 1)``.
  Bonus is an expected value, not a simulated event, so it never shifts a sim's points (adding it
  and flooring made a ``bonus_per90 >= 1`` player unable to blank).

Windows: one row per GW in which the player has a fixture (a double sums both, a blank GW has no
row) plus one horizon row ``(gw_from, gw_to)`` summing every GW (omitted when the horizon is a
single GW: it would be the same row). Captain rows (``basis = 'captain'``, event points x
``rules.yaml squad.captain_multiplier``) are written for single-GW windows only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
import polars as pl

from fpl_intel.sim.montecarlo import MODEL_VERSION, PlayerSim

_EPS = 1e-9  # guards floor() against float error in float-typed whole points
QUANTILES = (0.10, 0.50, 0.90)

SIM_PLAYER_COLS: dict[str, pl.DataType] = {
    "player_id": pl.Int32,
    "gw_from": pl.Int32,
    "gw_to": pl.Int32,
    "mean": pl.Float64,
    "p10": pl.Float64,
    "p50": pl.Float64,
    "p90": pl.Float64,
    "haul_pct": pl.Float64,
    "blank_pct": pl.Float64,
    "p_appear": pl.Float64,
    "n_sims": pl.Int32,
    "model_version": pl.Utf8,
}
SIM_HIST_COLS: dict[str, pl.DataType] = {
    "subject_type": pl.Utf8,
    "subject_id": pl.Utf8,
    "basis": pl.Utf8,
    "gw_from": pl.Int32,
    "gw_to": pl.Int32,
    "bin": pl.Int32,
    "lo": pl.Float64,
    "hi": pl.Float64,
    "count": pl.Int32,
    "model_version": pl.Utf8,
}


def captain_multiplier(rules: Mapping[str, Any]) -> float:
    """`rules.yaml: squad.captain_multiplier`."""
    return float(rules["squad"]["captain_multiplier"])


def integer_points(points: np.ndarray) -> np.ndarray:
    """Event points as int64 (as they are when already integer; ``floor`` of float input)."""
    if np.issubdtype(np.asarray(points).dtype, np.integer):
        return np.asarray(points, dtype=np.int64)
    return np.floor(points + _EPS).astype(np.int64)


def window_stats(
    points: np.ndarray,
    bonus: np.ndarray,
    minutes: np.ndarray,
    haul_min_pts: int,
    blank_max_pts: int,
) -> dict[str, float]:
    """mean, p10/p50/p90, haul_pct, blank_pct, p_appear for one window (1-D arrays per sim).

    `points`: event points; `bonus`: expected bonus. Only `mean` includes the bonus.
    """
    ints = integer_points(points)
    q = np.quantile(ints, QUANTILES, method="inverted_cdf")
    return {
        "mean": float(np.mean(points) + np.mean(bonus)),
        "p10": float(q[0]),
        "p50": float(q[1]),
        "p90": float(q[2]),
        "haul_pct": float((ints >= haul_min_pts).mean()),
        "blank_pct": float((ints <= blank_max_pts).mean()),
        "p_appear": float((minutes > 0).mean()),
    }


def histogram(ints: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(bins, counts) of the non-empty unit bins, ascending; counts sum to len(ints)."""
    bins, counts = np.unique(ints, return_counts=True)
    return bins, counts


def player_windows(
    sim: PlayerSim, gw_from: int, gw_to: int
) -> list[tuple[int, int, np.ndarray, np.ndarray, np.ndarray]]:
    """(gw_from, gw_to, event points, expected bonus, minutes) per window: each GW with a
    fixture, then the horizon."""
    outside = [gw for gw in sim.gws if not gw_from <= gw <= gw_to]
    if outside:
        raise ValueError(f"player {sim.player_id}: GWs {outside} outside [{gw_from}, {gw_to}]")
    windows = [
        (gw, gw, sim.points[i], sim.bonus[i], sim.minutes[i]) for i, gw in enumerate(sim.gws)
    ]
    if gw_from != gw_to:
        windows.append(
            (
                gw_from,
                gw_to,
                sim.points.sum(axis=0),
                sim.bonus.sum(axis=0),
                sim.minutes.sum(axis=0),
            )
        )
    return windows


def summarise(
    sims: Iterable[PlayerSim],
    gw_from: int,
    gw_to: int,
    n_sims: int,
    haul_min_pts: int,
    blank_max_pts: int,
    *,
    captain_mult: float,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(`sim_player` frame, `sim_hist` player/captain frame), without run_id / inputs_hash.

    `captain_mult` = `captain_multiplier(rules)` (rules.yaml `squad.captain_multiplier`).
    """
    rows: list[dict] = []
    hist: dict[str, list] = {k: [] for k in ("subject_id", "basis", "gw_from", "gw_to", "bin", "n")}

    def add_hist(pid: str, basis: str, lo_gw: int, hi_gw: int, ints: np.ndarray) -> None:
        bins, counts = histogram(ints)
        k = len(bins)
        hist["subject_id"].append(np.full(k, pid, dtype=object))
        hist["basis"].append(np.full(k, basis, dtype=object))
        hist["gw_from"].append(np.full(k, lo_gw, dtype=np.int64))
        hist["gw_to"].append(np.full(k, hi_gw, dtype=np.int64))
        hist["bin"].append(bins)
        hist["n"].append(counts)

    for sim in sims:
        if sim.points.shape[1] != n_sims:
            raise ValueError(f"player {sim.player_id}: {sim.points.shape[1]} sims, not {n_sims}")
        pid = str(sim.player_id)
        for lo_gw, hi_gw, points, bonus, minutes in player_windows(sim, gw_from, gw_to):
            stats = window_stats(points, bonus, minutes, haul_min_pts, blank_max_pts)
            rows.append(
                {"player_id": sim.player_id, "gw_from": lo_gw, "gw_to": hi_gw, **stats}
                | {"n_sims": n_sims, "model_version": MODEL_VERSION}
            )
            add_hist(pid, "player", lo_gw, hi_gw, integer_points(points))
            if lo_gw == hi_gw:
                add_hist(pid, "captain", lo_gw, hi_gw, integer_points(captain_mult * points))

    sim_player = pl.DataFrame(rows, schema=SIM_PLAYER_COLS) if rows else _empty(SIM_PLAYER_COLS)
    if not hist["bin"]:
        return sim_player, _empty(SIM_HIST_COLS)
    bins = np.concatenate(hist["bin"])
    sim_hist = pl.DataFrame(
        {
            "subject_type": pl.Series(["player"] * len(bins), dtype=pl.Utf8),
            "subject_id": pl.Series(np.concatenate(hist["subject_id"]).tolist(), dtype=pl.Utf8),
            "basis": pl.Series(np.concatenate(hist["basis"]).tolist(), dtype=pl.Utf8),
            "gw_from": pl.Series(np.concatenate(hist["gw_from"]), dtype=pl.Int32),
            "gw_to": pl.Series(np.concatenate(hist["gw_to"]), dtype=pl.Int32),
            "bin": pl.Series(bins, dtype=pl.Int32),
            "lo": pl.Series(bins.astype(np.float64), dtype=pl.Float64),
            "hi": pl.Series(bins.astype(np.float64) + 1.0, dtype=pl.Float64),
            "count": pl.Series(np.concatenate(hist["n"]), dtype=pl.Int32),
            "model_version": pl.Series([MODEL_VERSION] * len(bins), dtype=pl.Utf8),
        }
    )
    return sim_player, sim_hist


def hist_totals_ok(sim_hist: pl.DataFrame, n_sims: int) -> bool:
    """True when every (subject, basis, window) histogram holds exactly `n_sims` sims."""
    if sim_hist.height == 0:
        return True
    sums = sim_hist.group_by("subject_type", "subject_id", "basis", "gw_from", "gw_to").agg(
        pl.col("count").sum()
    )
    return bool((sums["count"] == n_sims).all())


def _empty(cols: dict[str, pl.DataType]) -> pl.DataFrame:
    return pl.DataFrame(schema=cols)
