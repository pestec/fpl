"""Launch scoreboard: champion vs naive baselines on past GWs (RB-004, ADR 0005).

For every target GW ``k`` the champion projects with ``as_of = k-1`` on silver cut by the
`learn/holdout.py` leakage guard (`cut_silver` + `check_cut`, neutral availability snapshot), and
the baselines (`learn/baselines.py`) are computed from the same cut silver. Nothing is written
except the optional ``--out`` JSON; data/ is read only.

Champion
--------
`config/params.yaml` with ``bonus.scale = 1`` set in memory (`CHAMPION_OVERRIDE`): params v2
semantics (ADR 0002), whatever the file says before P0 merges.

Sets (fixed before the deadline, ADR 0005)
------------------------------------------
- ``all``: every projected player, actual 0 if he did not play;
- ``starters``: the champion's P(60+) >= `BAR["starter_p60"]`. P(60+) of a player-GW is
  ``1 - prod(1 - p_available * p60)`` over his fixtures (at least one 60+ match).
Every arm is scored on the same rows; B3 only on the GWs with a pre-deadline ``ep_next``.

Metrics (per arm, set and position)
-----------------------------------
Squared error (MSE, the bar), MAE (reference), bias (pred - actual), OLS calibration slope of
actual on predicted, and a decile table (equal-count bins of predicted, mean actual vs mean
predicted). Brier of P(60+) (player-GW, both sets) and of the clean-sheet probability (club-fixture)
vs the rate baselines. Top-k: mean actual points of the k highest-predicted players per GW.
Captain: per team-GW, the actual points of the highest-predicted player in the XI (slots 1-11,
ties to the lower id), for the own team and the public teams. Paired bootstraps (seeded, 90 %)
of champion - baseline by player-GW (or team-GW) and by GW block. Error by lead time is left to
RB-003 part A.

CLI::

    python -m fpl_intel.learn.scoreboard [--silver DIR] [--bronze DIR] [--from 6] [--to LATEST]
        [--seed S] [--boot N] [--top-k K] [--team ID] [--locked 4] [--eval all|iterate|locked]
        [--out FILE]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from fpl_intel.learn import baselines as bl
from fpl_intel.learn.holdout import (
    CI_LEVEL,
    DEFAULT_BOOT,
    DEFAULT_SEED,
    DEFAULT_TOP_K,
    actual_points,
    check_cut,
    cut_silver,
    metrics,
    paired_bootstrap,
)
from fpl_intel.models import player_points
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.console import utf8_stdout
from fpl_intel.models.reference_check import apply_override, load_silver_dir
from fpl_intel.paths import REPO_ROOT
from fpl_intel.paths import team_id as resolve_team_id

DEFAULT_SILVER = REPO_ROOT / "data" / "silver"
DEFAULT_FROM = 6
SCOREBOARD_VERSION = "rb004-1"
# Champion = params v2 semantics (ADR 0002: full bonus), set in memory, never written.
CHAMPION_OVERRIDE: dict[str, Any] = {"bonus.scale": 1.0}

# The launch bar, ADR 0005 (owner approved 2026-12-10). A decision record, not a model parameter:
# change it only with a new ADR.
BAR: dict[str, Any] = {
    "starter_p60": 0.7,
    "baseline_window_gws": 6,
    "bias_max": {"all": 0.15, "starters": 0.30},
    "slope_range": (0.85, 1.15),
    "decile_tol": 0.5,
    "n_deciles": 10,
    "b3_min_gws": 4,
    "locked_gws": 4,
}
SETS = ("all", "starters")
BASELINES = ("b1", "b2", "b3")
ERROR_COLS = ("n", "mse", "mae", "rmse", "bias", "cal_slope", "cal_intercept")


# --- rows ----------------------------------------------------------------------------------------


def deadline(gameweeks: pl.DataFrame, gw: int):
    d = gameweeks.filter(pl.col("gw") == gw)["deadline_time"]
    if d.len() != 1 or d[0] is None:
        raise ValueError(f"no deadline_time for GW{gw} in gameweeks")
    return d[0]


def p60_any(p_available: pl.Expr, p60: pl.Expr) -> pl.Expr:
    """P(at least one 60+ minute match) over a player's fixtures in a GW (aggregation)."""
    return 1.0 - (1.0 - p_available * p60).product()


def gw_rows(
    silver: Mapping[str, pl.DataFrame],
    params: Mapping[str, Any],
    rules: Mapping[str, Any],
    gw: int,
    n_window: int,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """`(players, clubs)` for target `gw` (as_of = gw-1, cut silver).

    players: player_id, gw, position, champion, p60, b1, b2, p60_rate, actual, minutes, played60
    clubs: club_id, fixture_id, gw, cs_prob, cs_rate, cs_actual (finished fixtures only)"""
    as_of = gw - 1
    cut = cut_silver(silver, as_of)
    check_cut(cut, as_of)
    res = player_points.projections(cut, as_of, gw, gw, params=params, rules=rules)
    long_play = int(rules["scoring_thresholds"]["long_play_minutes"])
    frame = res.frame.filter(pl.col("gw") == gw)
    pid = pl.col("player_id").cast(pl.Int32)
    champ = frame.group_by(pid).agg(
        pl.col("position").first(),
        pl.col("xpts").sum().alias("champion"),
        p60_any(pl.col("p_available"), pl.col("p60")).alias("p60"),
    )
    pg = silver["player_gw"]
    played = (
        pg.filter((pl.col("gw") == gw) & pl.col("fixture_finished"))
        .group_by(pid)
        .agg((pl.col("minutes").max() >= long_play).alias("played60"))
    )
    hist = cut["player_gw"]
    players = (
        champ.join(bl.b1_form(hist, gw, n_window), on="player_id", how="left")
        .join(bl.b2_ppg_minutes(hist, gw, n_window), on="player_id", how="left")
        .join(bl.p60_rate(hist, gw, n_window, long_play), on="player_id", how="left")
        .join(actual_points(pg, gw), on="player_id", how="left")
        .join(played, on="player_id", how="left")
        .with_columns(
            pl.col("b1", "b2", "p60_rate", "actual").fill_null(0.0),
            pl.col("minutes").fill_null(0),
            pl.col("played60").fill_null(False),
            pl.lit(gw, dtype=pl.Int32).alias("gw"),
        )
        .select(
            "player_id",
            "gw",
            "position",
            "champion",
            "p60",
            "b1",
            "b2",
            "p60_rate",
            "actual",
            "minutes",
            "played60",
        )
        .sort("player_id")
    )
    keys = frame.select(pl.col("fixture_id").cast(pl.Int32), pl.col("club_id").cast(pl.Int32))
    rates = res.fixture_rates.select(
        pl.col("fixture_id").cast(pl.Int32), pl.col("club_id").cast(pl.Int32), "cs_prob"
    )
    outcome = bl.with_goals_against(silver["team_gw"]).filter(
        (pl.col("gw") == gw) & pl.col("goals_against").is_not_null()
    )
    outcome = outcome.select(
        pl.col("team_id").cast(pl.Int32).alias("club_id"),
        pl.col("fixture_id").cast(pl.Int32),
        (pl.col("goals_against") == 0).alias("cs_actual"),
    )
    clubs = (
        keys.unique()
        .join(rates.unique(subset=["fixture_id", "club_id"]), on=["fixture_id", "club_id"])
        .join(bl.cs_rate(cut["team_gw"], gw, n_window), on="club_id", how="left")
        .join(outcome, on=["club_id", "fixture_id"], how="inner")
        .with_columns(pl.lit(gw, dtype=pl.Int32).alias("gw"))
        .select("club_id", "fixture_id", "gw", "cs_prob", "cs_rate", "cs_actual")
        .sort("fixture_id", "club_id")
    )
    return players, clubs


def build_rows(
    silver: Mapping[str, pl.DataFrame],
    gws: Sequence[int],
    params: Mapping[str, Any],
    rules: Mapping[str, Any],
    snapshots: Sequence[tuple[Any, Any]] = (),
    n_window: int = BAR["baseline_window_gws"],
) -> tuple[pl.DataFrame, pl.DataFrame, list[int]]:
    """Player rows (with ``b3`` null where no pre-deadline snapshot), club rows, and the GWs
    that have B3."""
    players, clubs, b3_gws = [], [], []
    for gw in gws:
        p, c = gw_rows(silver, params, rules, gw, n_window)
        b3 = bl.b3_ep_next(snapshots, gw, deadline(silver["gameweeks"], gw))
        if b3 is None:
            p = p.with_columns(pl.lit(None, dtype=pl.Float64).alias("b3"))
        else:
            b3_gws.append(gw)
            p = p.join(b3, on="player_id", how="left")
        players.append(p)
        clubs.append(c)
    return pl.concat(players), pl.concat(clubs), b3_gws


# --- metrics -------------------------------------------------------------------------------------


def error_metrics(pred: np.ndarray, actual: np.ndarray) -> dict[str, float]:
    """`ERROR_COLS`: squared error (mse) first, then the `holdout.metrics` set."""
    m = metrics(pred, actual)
    mse = m["rmse"] ** 2 if m["n"] else float("nan")
    return {c: (mse if c == "mse" else m[c]) for c in ERROR_COLS}


def decile_table(
    pred: np.ndarray, actual: np.ndarray, n_bins: int, tol: float
) -> list[dict[str, Any]]:
    """Equal-count bins of `pred` (ascending, ties in row order): n, mean pred/actual, diff
    (actual - pred) and whether |diff| <= `tol`."""
    pred, actual = np.asarray(pred, float), np.asarray(actual, float)
    order = np.argsort(pred, kind="stable")
    out = []
    for i, idx in enumerate(np.array_split(order, n_bins), start=1):
        if idx.size == 0:
            continue
        mp, ma = float(pred[idx].mean()), float(actual[idx].mean())
        out.append(
            {
                "decile": i,
                "n": int(idx.size),
                "mean_pred": mp,
                "mean_actual": ma,
                "diff": ma - mp,
                "within": abs(ma - mp) <= tol,
            }
        )
    return out


def brier(p: np.ndarray, y: np.ndarray) -> float:
    p, y = np.asarray(p, float), np.asarray(y, float)
    return float(np.mean((p - y) ** 2)) if p.size else float("nan")


def top_k_by_gw(rows: pl.DataFrame, col: str, k: int) -> pl.DataFrame:
    """`gw, top_k`: mean actual of the k highest-`col` players per GW (ties to lower id)."""
    return (
        rows.filter(pl.col(col).is_not_null())
        .sort(["gw", col, "player_id"], descending=[False, True, False])
        .group_by("gw", maintain_order=True)
        .agg(pl.col("actual").head(k).mean().alias("top_k"))
        .sort("gw")
    )


def captain_choices(
    picks: pl.DataFrame, rows: pl.DataFrame, actuals: pl.DataFrame, arms: Sequence[str]
) -> pl.DataFrame:
    """`group, entry_id, gw, arm, player_id, actual`: per team-GW and arm, the XI player
    (slot <= 11) with the highest arm prediction (0 if unprojected; ties to the lower id), plus
    arm ``manager`` (the captain the team chose). `actuals`: player_id, gw, actual (all players)."""
    xi = (
        picks.filter(pl.col("slot") <= 11)
        .join(rows.select("player_id", "gw", *arms), on=["player_id", "gw"], how="left")
        .join(actuals, on=["player_id", "gw"], how="left")
        .with_columns(pl.col(*arms, "actual").fill_null(0.0))
    )
    keys = ["group", "entry_id", "gw"]
    out = []
    for arm in arms:
        out.append(
            xi.sort([*keys, arm, "player_id"], descending=[False, False, False, True, False])
            .group_by(keys, maintain_order=True)
            .first()
            .select(*keys, pl.lit(arm).alias("arm"), "player_id", "actual")
        )
    out.append(
        xi.filter(pl.col("is_captain"))
        .sort([*keys, "player_id"])
        .group_by(keys, maintain_order=True)
        .first()
        .select(*keys, pl.lit("manager").alias("arm"), "player_id", "actual")
    )
    return pl.concat(out).sort("group", "entry_id", "gw", "arm")


def _ci(diff, seed: int, n_boot: int, blocks=None) -> dict[str, float]:
    diff = np.asarray(diff, float)
    if diff.size == 0:
        return {"mean": float("nan"), "lo": float("nan"), "hi": float("nan")}
    return paired_bootstrap(diff, seed, n_boot, blocks=blocks)


def _boot_rows(
    comparison: str, subset: str, metric: str, diff, gw, seed: int, n_boot: int, row_label: str
) -> list[dict[str, Any]]:
    gw = np.asarray(gw)
    return [
        {"comparison": comparison, "set": subset, "metric": metric, "method": method, "n": len(gw)}
        | _ci(diff, seed, n_boot, blocks=blocks)
        for method, blocks in ((row_label, None), ("gw_block", gw))
    ]


# --- the scoreboard ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Scoreboard:
    gws: list[int]
    eval_gws: list[int]
    locked_gws: list[int]
    b3_gws: list[int]
    errors: pl.DataFrame  # arm, set, position, ERROR_COLS
    per_gw: pl.DataFrame  # arm, set, gw, locked, ERROR_COLS
    deciles: pl.DataFrame  # arm, set, decile, n, mean_pred, mean_actual, diff, within
    brier: pl.DataFrame  # target, set, model, n, brier
    top_k: pl.DataFrame  # arm, gw, top_k
    captain: pl.DataFrame  # group, arm, n_team_gws, mean_actual
    bootstrap: pl.DataFrame  # comparison, set, metric, method, n, mean, lo, hi
    bar: pl.DataFrame  # part, check, set, value, bar, result
    rows: pl.DataFrame = field(repr=False)
    clubs: pl.DataFrame = field(repr=False)


def _sets(rows: pl.DataFrame) -> dict[str, pl.DataFrame]:
    return {"all": rows, "starters": rows.filter(pl.col("p60") >= BAR["starter_p60"])}


def _arm_rows(s: pl.DataFrame, arm: str) -> pl.DataFrame:
    return s.filter(pl.col(arm).is_not_null()) if arm == "b3" else s


def score(
    rows: pl.DataFrame,
    clubs: pl.DataFrame,
    picks: pl.DataFrame,
    actuals: pl.DataFrame,
    gws: Sequence[int],
    locked_gws: Sequence[int],
    b3_gws: Sequence[int],
    seed: int = DEFAULT_SEED,
    n_boot: int = DEFAULT_BOOT,
    top_k: int = DEFAULT_TOP_K,
) -> Scoreboard:
    """Every ADR 0005 metric on `rows` / `clubs` / `picks` already filtered to the eval GWs."""
    arms = ("champion", *BASELINES)
    positions = sorted(rows["position"].unique().to_list())
    errors, per_gw, deciles, boot = [], [], [], []
    for subset, s in _sets(rows).items():
        for arm in arms:
            a = _arm_rows(s, arm)
            if a.height == 0:
                continue
            for pos in ("all", *positions):
                p = a if pos == "all" else a.filter(pl.col("position") == pos)
                m = error_metrics(p[arm].to_numpy(), p["actual"].to_numpy())
                errors.append({"arm": arm, "set": subset, "position": pos, **m})
            for (gw,), g in a.group_by("gw", maintain_order=True):
                m = error_metrics(g[arm].to_numpy(), g["actual"].to_numpy())
                per_gw.append(
                    {"arm": arm, "set": subset, "gw": gw, "locked": gw in locked_gws, **m}
                )
            for d in decile_table(
                a[arm].to_numpy(), a["actual"].to_numpy(), BAR["n_deciles"], BAR["decile_tol"]
            ):
                deciles.append({"arm": arm, "set": subset, **d})
        for base in BASELINES:
            a = _arm_rows(s, base)
            ec, eb = a["champion"] - a["actual"], a[base] - a["actual"]
            for metric, d in (("sq_err", ec**2 - eb**2), ("abs_err", ec.abs() - eb.abs())):
                boot += _boot_rows(
                    f"champion-{base}", subset, metric, d, a["gw"], seed, n_boot, "player_gw"
                )

    briers = []
    for subset, s in _sets(rows).items():
        y = s["played60"].cast(pl.Float64).to_numpy()
        for model, col in (("champion", "p60"), ("rate", "p60_rate")):
            briers.append(
                {
                    "target": "p60",
                    "set": subset,
                    "model": model,
                    "n": s.height,
                    "brier": brier(s[col].to_numpy(), y),
                }
            )
        d = (s["p60"] - s["played60"].cast(pl.Float64)) ** 2 - (
            s["p60_rate"] - s["played60"].cast(pl.Float64)
        ) ** 2
        boot += _boot_rows("champion-rate", subset, "brier_p60", d, s["gw"], seed, n_boot, "row")
    y = clubs["cs_actual"].cast(pl.Float64)
    for model, col in (("champion", "cs_prob"), ("rate", "cs_rate")):
        briers.append(
            {
                "target": "clean_sheet",
                "set": "clubs",
                "model": model,
                "n": clubs.height,
                "brier": brier(clubs[col].to_numpy(), y.to_numpy()),
            }
        )
    d = (clubs["cs_prob"] - y) ** 2 - (clubs["cs_rate"] - y) ** 2
    boot += _boot_rows("champion-rate", "clubs", "brier_cs", d, clubs["gw"], seed, n_boot, "row")

    tops = []
    for arm in arms:
        for r in top_k_by_gw(_arm_rows(rows, arm), arm, top_k).iter_rows(named=True):
            tops.append({"arm": arm, **r})
    top = pl.DataFrame(tops, schema={"arm": pl.Utf8, "gw": pl.Int32, "top_k": pl.Float64})
    champ_top = top.filter(pl.col("arm") == "champion")
    for base in BASELINES:
        tk = champ_top.join(top.filter(pl.col("arm") == base), on="gw", suffix="_b")
        boot += _boot_rows(
            f"champion-{base}",
            "all",
            f"top{top_k}_actual",
            tk["top_k"] - tk["top_k_b"],
            tk["gw"],
            seed,
            n_boot,
            "gw",
        )

    choices = captain_choices(picks, rows, actuals, ("champion", "b1", "b2"))
    captain = (
        choices.group_by("group", "arm")
        .agg(pl.len().alias("n_team_gws"), pl.col("actual").mean().alias("mean_actual"))
        .sort("group", "arm")
    )
    for (grp,), g in choices.group_by("group", maintain_order=True):
        w = g.pivot(on="arm", index=["entry_id", "gw"], values="actual").sort("entry_id", "gw")
        if "champion" in w.columns and "b1" in w.columns:
            boot += _boot_rows(
                "champion-b1",
                str(grp),
                "captain_actual",
                w["champion"] - w["b1"],
                w["gw"],
                seed,
                n_boot,
                "team_gw",
            )

    bs = pl.DataFrame(boot)
    err = pl.DataFrame(errors)
    br = pl.DataFrame(briers)
    dec = pl.DataFrame(deciles)
    return Scoreboard(
        gws=list(gws),
        eval_gws=sorted(rows["gw"].unique().to_list()),
        locked_gws=list(locked_gws),
        b3_gws=list(b3_gws),
        errors=err,
        per_gw=pl.DataFrame(per_gw).sort("arm", "set", "gw"),
        deciles=dec,
        brier=br,
        top_k=top,
        captain=captain,
        bootstrap=bs,
        bar=bar_table(err, dec, br, top, captain, bs, b3_gws, locked_gws, top_k),
        rows=rows,
        clubs=clubs,
    )


# --- pass / fail vs ADR 0005 ---------------------------------------------------------------------


def _verdict(ok: bool | None) -> str:
    return "n/a" if ok is None else ("PASS" if ok else "FAIL")


def bar_table(
    errors: pl.DataFrame,
    deciles: pl.DataFrame,
    briers: pl.DataFrame,
    top: pl.DataFrame,
    captain: pl.DataFrame,
    boot: pl.DataFrame,
    b3_gws: Sequence[int],
    locked_gws: Sequence[int],
    top_k: int = DEFAULT_TOP_K,
) -> pl.DataFrame:
    """One line per ADR 0005 check: part, check, set, value, bar, result (PASS/FAIL/n/a)."""
    out: list[dict[str, Any]] = []

    def add(part, check, subset, value, bar, ok):
        out.append(
            {
                "part": part,
                "check": check,
                "set": subset,
                "value": value,
                "bar": bar,
                "result": _verdict(ok),
            }
        )

    def ci(comparison, subset, metric, method="gw_block"):
        r = boot.filter(
            (pl.col("comparison") == comparison)
            & (pl.col("set") == subset)
            & (pl.col("metric") == metric)
            & (pl.col("method") == method)
        )
        return r.row(0, named=True) if r.height else None

    def em(arm, subset, col):
        r = errors.filter(
            (pl.col("arm") == arm) & (pl.col("set") == subset) & (pl.col("position") == "all")
        )
        return float(r[col][0]) if r.height else float("nan")

    add(
        1, "feature parity (9 GWs, components, P10/P90, haul/blank)", "-", "not measured", "-", None
    )
    for base in BASELINES:
        for subset in SETS:
            c = ci(f"champion-{base}", subset, "sq_err")
            if base == "b3" and len(b3_gws) < BAR["b3_min_gws"]:
                val = f"{len(b3_gws)} GW(s) with a pre-deadline ep_next"
                if c is not None:
                    val += f"; {c['mean']:+.3f} [{c['lo']:+.3f}, {c['hi']:+.3f}]"
                add(2, f"sq err < {base.upper()}", subset, val, f">= {BAR['b3_min_gws']} GWs", None)
                continue
            if c is None:
                add(2, f"sq err < {base.upper()}", subset, "no rows", "GW-block CI < 0", None)
                continue
            val = f"{c['mean']:+.3f} [{c['lo']:+.3f}, {c['hi']:+.3f}]"
            add(2, f"sq err < {base.upper()}", subset, val, "GW-block CI < 0", c["hi"] < 0)
    lo, hi = BAR["slope_range"]
    for subset in SETS:
        b = em("champion", subset, "bias")
        lim = BAR["bias_max"][subset]
        add(3, "|bias|", subset, f"{b:+.3f}", f"<= {lim}", abs(b) <= lim)
    for subset in SETS:
        sl = em("champion", subset, "cal_slope")
        add(3, "calibration slope", subset, f"{sl:.3f}", f"{lo}-{hi}", lo <= sl <= hi)
    for subset in SETS:
        d = deciles.filter((pl.col("arm") == "champion") & (pl.col("set") == subset))
        k, n = int(d["within"].sum()), d.height
        worst = float(d["diff"].abs().max()) if n else float("nan")
        add(
            3,
            f"deciles within +/-{BAR['decile_tol']}",
            subset,
            f"{k}/{n} (worst {worst:.2f})",
            f"{n}/{n}",
            n > 0 and k == n,
        )
    for target, subset in (("p60", "all"), ("p60", "starters"), ("clean_sheet", "clubs")):
        r = briers.filter((pl.col("target") == target) & (pl.col("set") == subset))
        if r.height < 2:
            continue
        bc = float(r.filter(pl.col("model") == "champion")["brier"][0])
        brt = float(r.filter(pl.col("model") == "rate")["brier"][0])
        add(3, f"Brier {target} < rate", subset, f"{bc:.4f} vs {brt:.4f}", "lower", bc < brt)
    ct = top.filter(pl.col("arm") == "champion")["top_k"].mean()
    for base in ("b1", "b2"):
        bt = top.filter(pl.col("arm") == base)["top_k"].mean()
        if ct is None or bt is None:
            continue
        add(
            4,
            f"top-{top_k} actual >= {base.upper()}",
            "all",
            f"{ct:.3f} vs {bt:.3f}",
            ">=",
            ct >= bt,
        )
    for grp in captain["group"].unique(maintain_order=True).to_list():
        g = captain.filter(pl.col("group") == grp)
        c = g.filter(pl.col("arm") == "champion")
        b = g.filter(pl.col("arm") == "b1")
        if not (c.height and b.height):
            continue
        cv, bv, n = float(c["mean_actual"][0]), float(b["mean_actual"][0]), int(c["n_team_gws"][0])
        add(4, f"captain actual >= B1 ({n} team-GWs)", grp, f"{cv:.3f} vs {bv:.3f}", ">=", cv >= bv)
    add(4, "transfers >= hold", "-", "needs RB-003 part B", ">=", None)
    lk = f"GW{min(locked_gws)}-{max(locked_gws)}" if locked_gws else "none"
    add(5, "locked final test", "-", f"locked at a launch check: {lk}", "parts 2-4 hold", None)
    return pl.DataFrame(out)


# --- the run -------------------------------------------------------------------------------------


def champion_params(params: Mapping[str, Any]) -> dict[str, Any]:
    return apply_override(params, CHAMPION_OVERRIDE)


def locked(gws: Sequence[int], n: int) -> list[int]:
    """The last `n` finished GWs of the window (ADR 0005 §5)."""
    return list(gws)[-n:] if n > 0 else []


def eval_gws(gws: Sequence[int], locked_gws: Sequence[int], which: str) -> list[int]:
    if which == "all":
        return list(gws)
    if which == "locked":
        return list(locked_gws)
    if which == "iterate":
        return [g for g in gws if g not in locked_gws]
    raise ValueError(f"--eval must be all, iterate or locked, got {which!r}")


def run(
    silver: Mapping[str, pl.DataFrame],
    gws: Sequence[int],
    params: Mapping[str, Any] | None = None,
    rules: Mapping[str, Any] | None = None,
    bronze: Path | None = None,
    team: int | None = None,
    seed: int = DEFAULT_SEED,
    n_boot: int = DEFAULT_BOOT,
    top_k: int = DEFAULT_TOP_K,
    n_locked: int = BAR["locked_gws"],
    which: str = "all",
) -> Scoreboard:
    """Build every arm's rows for `gws` and score the `which` subset (all / iterate / locked)."""
    params = champion_params(load_params() if params is None else params)
    rules = load_rules() if rules is None else rules
    lk = locked(gws, n_locked)
    use = eval_gws(gws, lk, which)
    if not use:
        raise ValueError(f"no GWs to evaluate ({which}) in {list(gws)}")
    snaps = bl.bootstrap_snapshots(bronze)
    rows, clubs, b3_gws = build_rows(silver, use, params, rules, snaps)
    team = resolve_team_id(team)
    picks = bl.team_picks(silver, bronze, team).filter(pl.col("gw").is_in(use))
    actuals = pl.concat(
        [
            actual_points(silver["player_gw"], gw).with_columns(
                pl.lit(gw, dtype=pl.Int32).alias("gw")
            )
            for gw in use
        ]
    ).select("player_id", "gw", "actual")
    sb = score(rows, clubs, picks, actuals, use, lk, b3_gws, seed, n_boot, top_k)
    return Scoreboard(**{**sb.__dict__, "gws": list(gws)})


def inputs_hash(silver_dir: Path, params: Mapping[str, Any], extra: Mapping[str, Any]) -> str:
    """sha256 of the silver parquet bytes, the champion params and the run arguments."""
    h = hashlib.sha256()
    for p in sorted(Path(silver_dir).glob("*.parquet")):
        h.update(p.name.encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    h.update(json.dumps(params, sort_keys=True, default=str).encode())
    h.update(json.dumps(extra, sort_keys=True, default=str).encode())
    return h.hexdigest()


def format_scoreboard(sb: Scoreboard, header: Mapping[str, Any]) -> str:
    out = [f"{k}: {v}" for k, v in header.items()]
    lk = ", ".join(f"GW{g}" for g in sb.locked_gws) or "none"
    out += [
        f"Window GW{sb.gws[0]}-{sb.gws[-1]}; evaluated {sb.eval_gws}; locked at a launch check: "
        f"{lk}; B3 GWs: {sb.b3_gws or 'none'}",
        "",
    ]
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_width_chars=220, float_precision=3):
        for title, t in (
            ("Pass/fail vs ADR 0005", sb.bar),
            ("Errors (pred - actual; slope = OLS actual ~ pred)", sb.errors),
            ("Decile calibration (champion)", sb.deciles.filter(pl.col("arm") == "champion")),
            ("Brier", sb.brier),
            ("Top-k per GW", sb.top_k.pivot(on="arm", index="gw", values="top_k")),
            ("Captain (mean actual points per team-GW)", sb.captain),
            (
                f"Paired bootstrap, champion - baseline ({int(100 * CI_LEVEL)} %; errors/Brier: "
                "negative = champion better; top-k/captain: positive = champion better)",
                sb.bootstrap,
            ),
            ("Per GW", sb.per_gw),
        ):
            out += [f"{title}:", str(t), ""]
    return "\n".join(out)


def to_json(sb: Scoreboard, header: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **header,
        "gws": sb.gws,
        "eval_gws": sb.eval_gws,
        "locked_gws": sb.locked_gws,
        "b3_gws": sb.b3_gws,
        **{
            k: getattr(sb, k).to_dicts()
            for k in (
                "bar",
                "errors",
                "per_gw",
                "deciles",
                "brier",
                "top_k",
                "captain",
                "bootstrap",
            )
        },
    }


def latest_finished(silver: Mapping[str, pl.DataFrame]) -> int:
    g = silver["gameweeks"]
    if "finished" not in g.columns or not g["finished"].any():
        raise SystemExit("gameweeks has no finished GW; pass --to")
    return int(g.filter(pl.col("finished"))["gw"].max())


def main(argv: Sequence[str] | None = None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(
        prog="python -m fpl_intel.learn.scoreboard",
        description="Launch scoreboard (RB-004, ADR 0005): champion vs baselines, read-only.",
    )
    ap.add_argument("--silver", type=Path, default=DEFAULT_SILVER, help="silver dir (read only)")
    ap.add_argument("--bronze", type=Path, default=None, help="bronze dir (default: ../bronze)")
    ap.add_argument("--from", dest="gw_from", type=int, default=DEFAULT_FROM)
    ap.add_argument("--to", dest="gw_to", type=int, default=None, help="default: latest finished")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--boot", type=int, default=DEFAULT_BOOT)
    ap.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    ap.add_argument("--team", default=None, help="own team id (default: config/team.yaml)")
    ap.add_argument("--locked", type=int, default=BAR["locked_gws"])
    ap.add_argument("--eval", dest="which", default="all", choices=("all", "iterate", "locked"))
    ap.add_argument("--out", type=Path, default=None, help="optional JSON copy of the results")
    args = ap.parse_args(argv)
    started = time.perf_counter()
    silver = load_silver_dir(args.silver)
    bronze = args.bronze if args.bronze is not None else Path(args.silver).parent / "bronze"
    gw_to = args.gw_to if args.gw_to is not None else latest_finished(silver)
    gws = list(range(args.gw_from, gw_to + 1))
    if not gws or gws[0] < 2:
        raise SystemExit("need 2 <= --from <= --to")
    base = load_params()
    champ = champion_params(base)
    sb = run(
        silver,
        gws,
        params=base,
        bronze=bronze,
        team=args.team,
        seed=args.seed,
        n_boot=args.boot,
        top_k=args.top_k,
        n_locked=args.locked,
        which=args.which,
    )
    run_args = {
        "gws": gws,
        "eval": args.which,
        "seed": args.seed,
        "boot": args.boot,
        "top_k": args.top_k,
        "locked": args.locked,
        "b3_gws": sb.b3_gws,
        "team": resolve_team_id(args.team),
    }
    digest = inputs_hash(args.silver, champ, run_args)
    header = {
        "scoreboard": SCOREBOARD_VERSION,
        "model_version": f"params v{base.get('version')} + bonus.scale=1 (champion v2)",
        "run_id": f"{SCOREBOARD_VERSION}-{digest[:12]}",
        "inputs_hash": digest,
        "seed": args.seed,
        "n_boot": args.boot,
    }
    print(format_scoreboard(sb, header))
    print(f"({time.perf_counter() - started:.1f} s)", file=sys.stderr)
    if args.out is not None:
        args.out.write_text(
            json.dumps(to_json(sb, header), indent=2, default=str), encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
