"""Hold-out backtest of projected points against actual points (T6a, docs/tasks/phase-2.md).

For every target GW ``k`` in a window (default 6..12), the projection runs in memory with
``as_of_gw = k - 1`` on silver **cut at as_of** (`cut_silver`, checked by `check_cut`), and each
player's ``xpts`` for GW k (summed over a double GW) is compared with his actual FPL
``total_points`` (silver `player_gw`, summed likewise). Nothing is written: no gold, no params.

Evaluation set
--------------
- ``all``: player-GWs where the player appeared (actual minutes > 0) and has a projection;
- ``60+``: the subset with actual minutes >= `rules.yaml scoring_thresholds.long_play_minutes`.
Appearances without a projection (players with no `player_gw` row up to as_of, i.e. new
signings) are counted and reported, not scored. The decision metric (`top_k`) is taken over
**every** projected player (actual 0 for a non-appearance), since that is what a pick faces.

Leakage guard (`cut_silver` + `check_cut`)
------------------------------------------
- `player_gw` / `team_gw`: rows with ``gw <= as_of`` only (unscheduled ``gw`` null dropped);
- `fixtures`: identity and schedule columns only (no scores, no finished flags);
- `players`: identity and position only (silver `players` carries season-to-date totals, and its
  current ``team_id``; the projection reads only ``player_id`` and ``position``, and takes each
  player's club from the availability snapshot below);
- `gameweeks`: ``gw`` and ``deadline_time`` only;
- availability: silver `prices_daily` holds no snapshot taken before the GW6..12 deadlines (the
  first one is 2026-12-02), and the model's as-of rule would fall back to that later snapshot,
  which is look-ahead. The cut therefore replaces `prices_daily` with a **neutral snapshot** built
  from `player_gw` up to as_of: every player with a row there, at his club of the last such row,
  status ``a`` and no chance (p_available = 1), stamped just before the target deadline. Every
  variant gets the same snapshot, so the paired comparison is unaffected; absolute errors include
  no injury information.
`check_cut` raises `LeakageError` on any input that breaks these rules; `holdout` calls it
before each projection.

Residual leaks and biases (not removed by the cut)
--------------------------------------------------
- The fixture schedule (``gw``, ``kickoff_time``, ``team_h`` / ``team_a``) and silver `players`
  are the **current** ones, not as at the target deadline: a fixture postponed or moved into a
  double GW after that deadline is projected where it was finally played, and `players` (identity
  and position) is today's list. Silver keeps no history of either, so the cut cannot undo it.
  ``team_id`` is not read from `players` (the club is the one of the last `player_gw` row).
- Both evaluation subsets condition on the outcome (actual minutes > 0, or >= 60). A player who
  was projected to play and then did not is dropped, while the points of those who did play
  include the appearance points the projection discounts by p(play) < 1. Bias is therefore partly
  negative and the calibration slope partly below 1 **by construction**; compare variants on the
  paired differences, which share this selection, rather than read either in absolute terms.

Metrics (per variant, overall and per GW)
-----------------------------------------
MAE, RMSE, bias (mean pred - actual), calibration slope and intercept (OLS actual ~ predicted),
and ``top{k}_actual``: mean actual points of the k highest-xpts projected players per GW. Paired
bootstrap vs the baseline (``champion`` unless ``--baseline``; seeded, `n_boot` resamples,
90 % CI): per player-GW absolute and squared error differences, variant - baseline (negative =
variant better), resampled by player-GW and by
GW block; and the per-GW ``top{k}_actual`` difference (positive = variant better) by GW block.
MAE is minimised by the median, and points are right-skewed, so a uniformly lower prediction can
lower MAE while raising |bias| and RMSE: read ``abs_err`` together with ``sq_err`` and bias.

CLI::

    python -m fpl_intel.learn.holdout [--silver PATH] [--from 6] [--to 12] [--seed S]
        [--boot N] [--sims N] [--out FILE] [--variants a,b,...] [--baseline NAME]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from fpl_intel.models import player_points
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.console import utf8_stdout
from fpl_intel.models.reference_check import (
    DEFAULT_N_SIMS,
    apply_override,
    load_silver_dir,
    reference_check,
)
from fpl_intel.models.scoring import load_scoring
from fpl_intel.paths import REPO_ROOT

DEFAULT_SILVER = REPO_ROOT / "data" / "silver"
DEFAULT_FROM, DEFAULT_TO = 6, 12
DEFAULT_SEED = 13
DEFAULT_BOOT = 2000
DEFAULT_TOP_K = 20
CI_LEVEL = 0.90
CHAMPION = "champion"

# name -> (existing-key params override, share denominator or None for the params value)
# The champion is `config/params.yaml` as it stands (params version 2 since P0: bonus.scale 1,
# share_denominator team_strength); `v0` (version 0) and `v1` (version 1: bonus.scale 0, the
# T6a `bonus0`) are the previous champions, kept for comparison. The `bonus*` arms fix
# `bonus.scale` explicitly, so RB-002 compares them against any champion (`--baseline bonus1`)
# whatever the params value is.
VARIANTS: dict[str, tuple[dict[str, Any], str | None]] = {
    "champion": ({}, None),
    "v0": ({"bonus.scale": 1.0}, "player_attack"),
    "v1": ({"bonus.scale": 0}, None),
    "bonus1": ({"bonus.scale": 1.0}, None),
    "bonus05": ({"bonus.scale": 0.5}, None),  # RB-002 step 1 arm
    "bonus025": ({"bonus.scale": 0.25}, None),
    "bonus0": ({"bonus.scale": 0.0}, None),  # RB-002 step 1 arm
    "denom_pa": ({}, "player_attack"),
    # RB-001 part 1 (C1-C3): player xG/xA per-90 window, all with bonus scale 1 (ADR 0002).
    "base": ({"bonus.scale": 1.0}, None),
    "C1_season": ({"bonus.scale": 1.0}, None),
    "C2_recent": ({"bonus.scale": 1.0}, None),
    "C3_decay4": ({"bonus.scale": 1.0}, None),
    "C3_decay8": ({"bonus.scale": 1.0}, None),
}

# name -> {section: {key: value}} set directly, after the override: options that have an in-code
# default and are not keys of `config/params.yaml` (so `apply_override` would reject them), e.g.
# `player_attack.window` (RB-001). Later arms (shrinkage, finishing term) add their keys here.
VARIANT_KEYS: dict[str, dict[str, dict[str, Any]]] = {
    "base": {"player_attack": {"window": "blend"}},
    "C1_season": {"player_attack": {"window": "season"}},
    "C2_recent": {"player_attack": {"window": "recent"}},
    "C3_decay4": {"player_attack": {"window": "decay", "half_life_gws": 4}},
    "C3_decay8": {"player_attack": {"window": "decay", "half_life_gws": 8}},
}

PLAYER_COLS = ("player_id", "code", "web_name", "first_name", "second_name", "position")
FIXTURE_COLS = ("fixture_id", "code", "gw", "kickoff_time", "team_h", "team_a")
GAMEWEEK_COLS = ("gw", "deadline_time")
SNAPSHOT_GAP = timedelta(seconds=1)
METRIC_COLS = ("n", "mae", "rmse", "bias", "cal_slope", "cal_intercept")
ROW_COLS = (
    "variant",
    "player_id",
    "gw",
    "pred",
    "actual",
    "minutes",
    "pred_bonus",
    "actual_bonus",
    "pred_attack",
    "actual_attack",
    "selected",
)


class LeakageError(RuntimeError):
    """An input to a hold-out projection carries information from after as_of."""


# --- variants --------------------------------------------------------------------------------


def variant_params(params: Mapping[str, Any], variant: str) -> dict[str, Any]:
    """In-memory params for `variant` (never written). The denominator key is set directly
    (`player_attack.share_denominator`, in `config/params.yaml` since T6b)."""
    override, denominator = VARIANTS[variant]
    out = apply_override(params, override)
    if denominator is not None:
        out["player_attack"] = {**out["player_attack"], "share_denominator": denominator}
    for name, keys in VARIANT_KEYS.get(variant, {}).items():
        if name not in out:
            raise KeyError(f"params has no section '{name}' (variant {variant})")
        out[name] = {**out[name], **keys}
    return out


# --- leakage guard ---------------------------------------------------------------------------


def _deadline(gameweeks: pl.DataFrame, gw: int):
    d = gameweeks.filter(pl.col("gw") == gw)["deadline_time"]
    if d.len() != 1 or d[0] is None:
        raise ValueError(f"no deadline_time for GW{gw} in gameweeks")
    return d[0]


def neutral_snapshot(
    player_gw: pl.DataFrame, prices_daily: pl.DataFrame, as_of_gw: int, deadline
) -> pl.DataFrame:
    """A `prices_daily`-shaped snapshot from `player_gw` up to as_of: club of the last row,
    status ``a``, no chance, ``now_cost`` = that row's ``value``, stamped before `deadline`."""
    ts = deadline - SNAPSHOT_GAP
    cols = player_gw.columns
    last = (
        player_gw.filter(pl.col("gw").is_not_null() & (pl.col("gw") <= as_of_gw))
        .sort(["player_id", "gw", *[c for c in ("kickoff_time", "fixture_id") if c in cols]])
        .group_by("player_id", maintain_order=True)
        .last()
    )
    snap = last.select(
        pl.lit(ts.date()).alias("snapshot_date"),
        pl.lit(ts).alias("snapshot_ts"),
        "player_id",
        "team_id",
        (pl.col("value") if "value" in cols else pl.lit(None)).alias("now_cost"),
        pl.lit("a").alias("status"),
        pl.lit(None).alias("chance_of_playing_next_round"),
    )
    schema = prices_daily.schema
    return snap.select(
        [pl.col(c).cast(schema[c]) if c in schema else pl.col(c) for c in snap.columns]
    )


def _keep(frame: pl.DataFrame, allowed: Sequence[str]) -> pl.DataFrame:
    """The `allowed` columns `frame` has (an extract may carry fewer)."""
    return frame.select([c for c in allowed if c in frame.columns])


def cut_silver(silver: Mapping[str, pl.DataFrame], as_of_gw: int) -> dict[str, pl.DataFrame]:
    """The silver tables a projection for GW as_of+1 may see (module docstring)."""
    target = as_of_gw + 1
    gameweeks = _keep(silver["gameweeks"], GAMEWEEK_COLS)

    def upto(name: str) -> pl.DataFrame:
        return silver[name].filter(pl.col("gw").is_not_null() & (pl.col("gw") <= as_of_gw))

    player_gw = upto("player_gw")
    return {
        "teams": silver["teams"],
        "team_gw": upto("team_gw"),
        "player_gw": player_gw,
        "fixtures": _keep(silver["fixtures"], FIXTURE_COLS),
        "players": _keep(silver["players"], PLAYER_COLS),
        "gameweeks": gameweeks,
        "prices_daily": neutral_snapshot(
            player_gw, silver["prices_daily"], as_of_gw, _deadline(gameweeks, target)
        ),
    }


def check_cut(silver: Mapping[str, pl.DataFrame], as_of_gw: int) -> None:
    """Raise `LeakageError` unless every input respects the as-of cut (module docstring)."""
    problems: list[str] = []
    for name in ("player_gw", "team_gw"):
        gw = silver[name]["gw"]
        if gw.null_count() or (gw.len() and gw.max() > as_of_gw):
            problems.append(f"{name} has rows after GW{as_of_gw} (max {gw.max()})")
    for name, allowed in (
        ("players", PLAYER_COLS),
        ("fixtures", FIXTURE_COLS),
        ("gameweeks", GAMEWEEK_COLS),
    ):
        extra = sorted(set(silver[name].columns) - set(allowed))
        if extra:
            problems.append(f"{name} carries post-as-of columns {extra}")
    deadline = _deadline(silver["gameweeks"], as_of_gw + 1)
    snaps = silver["prices_daily"]["snapshot_ts"]
    if snaps.len() == 0 or snaps.max() >= deadline:
        problems.append(
            f"prices_daily snapshot at/after the GW{as_of_gw + 1} deadline {deadline} "
            f"(latest {snaps.max()})"
        )
    if problems:
        raise LeakageError(f"hold-out inputs for as_of GW{as_of_gw}: " + "; ".join(problems))


# --- predictions vs actuals ------------------------------------------------------------------


def actual_points(player_gw: pl.DataFrame, gw: int) -> pl.DataFrame:
    """Actual `total_points` and minutes per player in GW `gw` (doubles summed)."""
    return (
        player_gw.filter((pl.col("gw") == gw) & pl.col("fixture_finished"))
        .group_by(pl.col("player_id").cast(pl.Int32))
        .agg(
            pl.col("total_points").sum().cast(pl.Float64).alias("actual"),
            pl.col("minutes").sum().cast(pl.Int32).alias("minutes"),
        )
    )


def predicted_points(frame: pl.DataFrame, gw: int) -> pl.DataFrame:
    """Projected `xpts` per player in GW `gw` (doubles summed)."""
    return (
        frame.filter(pl.col("gw") == gw)
        .group_by(pl.col("player_id").cast(pl.Int32))
        .agg(pl.col("xpts").sum().alias("pred"))
    )


def bonus_points(frame: pl.DataFrame, player_gw: pl.DataFrame, gw: int) -> pl.DataFrame:
    """`player_id, pred_bonus, actual_bonus` in GW `gw` (doubles summed): the projection's
    `pts_bonus` and silver `player_gw.bonus` of finished matches (null if he has no such row)."""
    pred = (
        frame.filter(pl.col("gw") == gw)
        .group_by(pl.col("player_id").cast(pl.Int32))
        .agg(pl.col("pts_bonus").sum().alias("pred_bonus"))
    )
    act = (
        player_gw.filter((pl.col("gw") == gw) & pl.col("fixture_finished"))
        .group_by(pl.col("player_id").cast(pl.Int32))
        .agg(pl.col("bonus").sum().cast(pl.Float64).alias("actual_bonus"))
    )
    return pred.join(act, on="player_id", how="left")


def attack_points(
    frame: pl.DataFrame,
    player_gw: pl.DataFrame,
    players: pl.DataFrame,
    rules: Mapping[str, Any],
    params: Mapping[str, Any],
    gw: int,
) -> pl.DataFrame:
    """`player_id, pred_attack, actual_attack` in GW `gw` (doubles summed): the projection's
    ``pts_goals + pts_assists`` and the goal + assist points of finished matches, scored with
    `rules.yaml` by the player's silver position (null if he has no such row)."""
    s = load_scoring(rules, params)
    pred = (
        frame.filter(pl.col("gw") == gw)
        .group_by(pl.col("player_id").cast(pl.Int32))
        .agg((pl.col("pts_goals") + pl.col("pts_assists")).sum().alias("pred_attack"))
    )
    pos = players.select(pl.col("player_id").cast(pl.Int32), "position")
    act = (
        player_gw.filter((pl.col("gw") == gw) & pl.col("fixture_finished"))
        .with_columns(pl.col("player_id").cast(pl.Int32))
        .join(pos, on="player_id", how="left")
        .group_by("player_id")
        .agg(
            (
                pl.col("goals_scored") * s.by_position("goals_scored", pl.col("position"))
                + pl.col("assists") * s.assists
            )
            .sum()
            .cast(pl.Float64)
            .alias("actual_attack")
        )
    )
    return pred.join(act, on="player_id", how="left")


def selected_as_of(player_gw: pl.DataFrame) -> pl.DataFrame:
    """`player_id, selected`: FPL ownership count of each player's last `player_gw` row (the
    cut silver, so as of k-1); null when the column is absent."""
    cols = player_gw.columns
    last = (
        player_gw.sort(
            ["player_id", "gw", *[c for c in ("kickoff_time", "fixture_id") if c in cols]]
        )
        .group_by(pl.col("player_id").cast(pl.Int32), maintain_order=True)
        .last()
    )
    sel = pl.col("selected") if "selected" in cols else pl.lit(None)
    return last.select("player_id", sel.cast(pl.Float64).alias("selected"))


def gw_rows(
    silver: Mapping[str, pl.DataFrame],
    params: Mapping[str, Any],
    rules: Mapping[str, Any],
    gw: int,
) -> pl.DataFrame:
    """`ROW_COLS` (bar `variant`) for every projected
    player in GW `gw`, from a projection with as_of = gw - 1 on the cut silver (actuals 0 /
    minutes 0 if he did not play)."""
    as_of = gw - 1
    cut = cut_silver(silver, as_of)
    check_cut(cut, as_of)
    res = player_points.projections(cut, as_of, gw, gw, params=params, rules=rules)
    pred = predicted_points(res.frame, gw)
    act = actual_points(silver["player_gw"], gw)
    bonus = bonus_points(res.frame, silver["player_gw"], gw)
    attack = attack_points(res.frame, silver["player_gw"], cut["players"], rules, params, gw)
    return (
        pred.join(act, on="player_id", how="left")
        .join(bonus, on="player_id", how="left")
        .join(attack, on="player_id", how="left")
        .join(selected_as_of(cut["player_gw"]), on="player_id", how="left")
        .with_columns(
            pl.col("actual").fill_null(0.0),
            pl.col("minutes").fill_null(0),
            pl.col("actual_bonus").fill_null(0.0),
            pl.col("actual_attack").fill_null(0.0),
        )
        .with_columns(pl.lit(gw, dtype=pl.Int32).alias("gw"))
        .select(ROW_COLS[1:])
        .sort("player_id")
    )


def unprojected_appearances(
    silver: Mapping[str, pl.DataFrame], rows: pl.DataFrame, gws: Sequence[int]
) -> int:
    """Player-GWs with minutes > 0 that have no projection row (not scored)."""
    n = 0
    for gw in gws:
        act = actual_points(silver["player_gw"], gw).filter(pl.col("minutes") > 0)
        have = rows.filter(pl.col("gw") == gw).select("player_id")
        n += act.join(have, on="player_id", how="anti").height
    return n


# --- metrics ---------------------------------------------------------------------------------


def metrics(pred: np.ndarray, actual: np.ndarray) -> dict[str, float]:
    """n, MAE, RMSE, bias (pred - actual) and OLS calibration of actual on predicted."""
    pred, actual = np.asarray(pred, float), np.asarray(actual, float)
    n = pred.size
    if n == 0:
        return dict.fromkeys(METRIC_COLS, float("nan")) | {"n": 0}
    err = pred - actual
    var = float(np.var(pred))
    slope = float(np.cov(pred, actual, bias=True)[0, 1] / var) if var > 0 else float("nan")
    return {
        "n": n,
        "mae": float(np.mean(np.abs(err))),
        "rmse": float(np.sqrt(np.mean(err**2))),
        "bias": float(np.mean(err)),
        "cal_slope": slope,
        "cal_intercept": float(actual.mean() - slope * pred.mean()),
    }


def top_k_by_gw(rows: pl.DataFrame, k: int) -> pl.DataFrame:
    """`gw, top_k`: mean actual points of the k highest-xpts players in each GW (ties by id)."""
    return (
        rows.sort(["gw", "pred", "player_id"], descending=[False, True, False])
        .group_by("gw", maintain_order=True)
        .agg(pl.col("actual").head(k).mean().alias("top_k"))
    )


def top_k_actual(rows: pl.DataFrame, k: int) -> float:
    """`top_k_by_gw` averaged over GWs (decision quality: what picking by xpts returned)."""
    per_gw = top_k_by_gw(rows, k)["top_k"]
    return float(per_gw.mean()) if per_gw.len() else float("nan")


def paired_bootstrap(
    diff: np.ndarray,
    seed: int,
    n_boot: int = DEFAULT_BOOT,
    level: float = CI_LEVEL,
    blocks: np.ndarray | None = None,
) -> dict[str, float]:
    """Mean of `diff` and its bootstrap CI: resampling rows, or whole blocks when `blocks`
    (one label per row) is given (block means weighted by block size). Seeded."""
    diff = np.asarray(diff, float)
    rng = np.random.default_rng(seed)
    if blocks is None:
        idx = rng.integers(0, diff.size, size=(n_boot, diff.size))
        boot = diff[idx].mean(axis=1)
    else:
        labels, inv = np.unique(np.asarray(blocks), return_inverse=True)
        sums = np.bincount(inv, weights=diff, minlength=labels.size)
        counts = np.bincount(inv, minlength=labels.size).astype(float)
        pick = rng.integers(0, labels.size, size=(n_boot, labels.size))
        boot = sums[pick].sum(axis=1) / counts[pick].sum(axis=1)
    alpha = (1.0 - level) / 2.0
    lo, hi = np.quantile(boot, [alpha, 1.0 - alpha])
    return {"mean": float(diff.mean()), "lo": float(lo), "hi": float(hi)}


# --- the backtest ----------------------------------------------------------------------------


@dataclass(frozen=True)
class HoldoutResult:
    rows: pl.DataFrame  # ROW_COLS (every projected player)
    overall: pl.DataFrame  # variant, subset, METRIC_COLS, top_k_actual
    per_gw: pl.DataFrame  # variant, subset, gw, METRIC_COLS
    bootstrap: pl.DataFrame  # variant, subset, metric, method, mean, lo, hi (variant - baseline)
    reference: pl.DataFrame  # variant, ref_player_mae_pct, within_5pct, n_players
    unprojected: int  # appearances with no projection (not scored)
    seconds: float


def subsets(rows: pl.DataFrame, long_play: int) -> dict[str, pl.DataFrame]:
    return {
        "all": rows.filter(pl.col("minutes") > 0),
        f"{long_play}+": rows.filter(pl.col("minutes") >= long_play),
    }


def reference_mae(
    params: Mapping[str, Any], rules: Mapping[str, Any], seed: int, n_sims: int
) -> dict[str, float]:
    """GW13 reference player-mean abs % error (`reference_check`, offline extract), on the
    variant's own params (no repro profile, so the bonus variants differ)."""
    table, _ = reference_check(params=params, rules=rules, seed=seed, n_sims=n_sims, profile=None)
    err = table.filter((pl.col("kind") == "player") & (pl.col("metric") == "mean"))["pct_error"]
    err = err.drop_nulls().abs()
    return {
        "ref_player_mae_pct": 100 * float(err.mean()),
        "ref_player_max_pct": 100 * float(err.max()),
        "within_5pct": int((err <= 0.05).sum()),
        "n_players": err.len(),
    }


def holdout(
    silver: Mapping[str, pl.DataFrame],
    gws: Sequence[int],
    params: Mapping[str, Any] | None = None,
    rules: Mapping[str, Any] | None = None,
    variants: Sequence[str] = tuple(VARIANTS),
    seed: int = DEFAULT_SEED,
    n_boot: int = DEFAULT_BOOT,
    top_k: int = DEFAULT_TOP_K,
    reference_sims: int | None = DEFAULT_N_SIMS,
    baseline: str = CHAMPION,
) -> HoldoutResult:
    """Run every variant on every GW in `gws` (as_of = gw - 1). The paired bootstrap compares
    each variant with `baseline` (one of `variants`). `reference_sims=None` skips the GW13
    reference check."""
    started = time.perf_counter()
    params = load_params() if params is None else params
    rules = load_rules() if rules is None else rules
    unknown = sorted(set(variants) - set(VARIANTS))
    if unknown:
        raise ValueError(f"unknown variant(s) {unknown}; known: {sorted(VARIANTS)}")
    if baseline not in variants:
        raise ValueError(f"variants must include '{baseline}' (the bootstrap baseline)")
    long_play = int(rules["scoring_thresholds"]["long_play_minutes"])

    frames = []
    for name in variants:
        vp = variant_params(params, name)
        for gw in gws:
            frames.append(
                gw_rows(silver, vp, rules, gw).with_columns(pl.lit(name).alias("variant"))
            )
    rows = pl.concat(frames).select(ROW_COLS)

    overall, per_gw, boot = [], [], []
    for name in variants:
        vrows = rows.filter(pl.col("variant") == name)
        for subset, s in subsets(vrows, long_play).items():
            m = metrics(s["pred"].to_numpy(), s["actual"].to_numpy())
            top = top_k_actual(vrows, top_k) if subset == "all" else float("nan")
            overall.append({"variant": name, "subset": subset, **m, f"top{top_k}_actual": top})
            for (gw,), g in s.group_by("gw", maintain_order=True):
                per_gw.append(
                    {
                        "variant": name,
                        "subset": subset,
                        "gw": gw,
                        **metrics(g["pred"].to_numpy(), g["actual"].to_numpy()),
                    }
                )
    champ = rows.filter(pl.col("variant") == baseline)
    for name in variants:
        if name == baseline:
            continue
        pair = champ.join(
            rows.filter(pl.col("variant") == name).select("player_id", "gw", "pred"),
            on=["player_id", "gw"],
            how="inner",
            suffix="_v",
        )
        for subset, s in subsets(pair, long_play).items():
            ev, ec = s["pred_v"] - s["actual"], s["pred"] - s["actual"]
            for metric, d in (("abs_err", ev.abs() - ec.abs()), ("sq_err", ev**2 - ec**2)):
                for method, blocks in (("player_gw", None), ("gw_block", s["gw"].to_numpy())):
                    ci = paired_bootstrap(d.to_numpy(), seed, n_boot, blocks=blocks)
                    boot.append(
                        {"variant": name, "subset": subset, "metric": metric, "method": method} | ci
                    )
        # decision quality: per-GW top-k actual, variant - baseline (positive = variant better)
        tk = top_k_by_gw(rows.filter(pl.col("variant") == name), top_k).join(
            top_k_by_gw(champ, top_k), on="gw", suffix="_c"
        )
        d = (tk["top_k"] - tk["top_k_c"]).to_numpy()
        ci = paired_bootstrap(d, seed, n_boot, blocks=tk["gw"].to_numpy())
        boot.append(
            {"variant": name, "subset": "all", "metric": f"top{top_k}_actual", "method": "gw_block"}
            | ci
        )

    ref = []
    if reference_sims is not None:
        for name in variants:
            ref.append(
                {
                    "variant": name,
                    **reference_mae(variant_params(params, name), rules, seed, reference_sims),
                }
            )
    return HoldoutResult(
        rows=rows,
        overall=pl.DataFrame(overall).sort("subset", maintain_order=True),
        per_gw=pl.DataFrame(per_gw),
        bootstrap=pl.DataFrame(boot),
        reference=pl.DataFrame(ref),
        unprojected=unprojected_appearances(silver, champ, gws),
        seconds=time.perf_counter() - started,
    )


# --- report ----------------------------------------------------------------------------------


def format_result(
    res: HoldoutResult, gws: Sequence[int], seed: int, n_boot: int, baseline: str = CHAMPION
) -> str:
    out = [
        f"Hold-out GW{gws[0]}-{gws[-1]} (as_of = GW-1), seed {seed}, {n_boot} bootstrap resamples, "
        f"{int(100 * CI_LEVEL)} % CI; {res.unprojected} appearance(s) without a projection "
        f"(not scored); {res.seconds:.1f} s",
        "",
        "Overall (pred - actual; calibration = OLS actual ~ pred):",
    ]
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_width_chars=200, float_precision=3):
        out.append(str(res.overall))
        out += [
            "",
            f"Paired bootstrap vs {baseline}, variant - {baseline} (errors: negative = "
            "variant better; top-k: positive = variant better):",
        ]
        out.append(str(res.bootstrap))
        out += ["", "Per GW:"]
        out.append(str(res.per_gw.sort("subset", "variant", "gw", maintain_order=True)))
        if res.reference.height:
            out += ["", "GW13 reference players (mean, abs % error):"]
            out.append(str(res.reference))
    return "\n".join(out)


def to_json(res: HoldoutResult) -> dict[str, Any]:
    return {
        "overall": res.overall.to_dicts(),
        "per_gw": res.per_gw.to_dicts(),
        "bootstrap": res.bootstrap.to_dicts(),
        "reference": res.reference.to_dicts(),
        "unprojected": res.unprojected,
        "seconds": res.seconds,
    }


def main(argv: Sequence[str] | None = None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(
        prog="python -m fpl_intel.learn.holdout",
        description="Hold-out backtest of xpts vs actual points (read-only; writes nothing).",
    )
    ap.add_argument("--silver", type=Path, default=DEFAULT_SILVER, help="silver dir (read only)")
    ap.add_argument("--from", dest="gw_from", type=int, default=DEFAULT_FROM)
    ap.add_argument("--to", dest="gw_to", type=int, default=DEFAULT_TO)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--boot", type=int, default=DEFAULT_BOOT, help="bootstrap resamples")
    ap.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    ap.add_argument(
        "--sims", type=int, default=DEFAULT_N_SIMS, help="GW13 reference sims (0: skip)"
    )
    ap.add_argument("--out", type=Path, default=None, help="optional JSON copy of the results")
    ap.add_argument(
        "--variants",
        default=",".join(VARIANTS),
        help=f"comma-separated subset of {', '.join(VARIANTS)} (default: all)",
    )
    ap.add_argument("--baseline", default=CHAMPION, help="bootstrap baseline (one of --variants)")
    args = ap.parse_args(argv)
    variants = tuple(v.strip() for v in args.variants.split(",") if v.strip())
    gws = list(range(args.gw_from, args.gw_to + 1))
    if not gws or gws[0] < 2:
        raise SystemExit("need 2 <= --from <= --to")
    silver = load_silver_dir(args.silver)
    res = holdout(
        silver,
        gws,
        seed=args.seed,
        n_boot=args.boot,
        top_k=args.top_k,
        reference_sims=args.sims or None,
        variants=variants,
        baseline=args.baseline,
    )
    print(format_result(res, gws, args.seed, args.boot, args.baseline))
    if args.out is not None:
        args.out.write_text(json.dumps(to_json(res), indent=2, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
