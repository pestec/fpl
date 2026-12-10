"""RB-001 part 1: player attack-rate window variants C1-C3 on the hold-out
(`docs/research/briefs/RB-001-player-attack-rate.md`).

Arms from `holdout.VARIANTS` (each with ``bonus.scale`` 1 set explicitly, the owner's live
champion per ADR 0002, and ``player_attack.window`` set through `holdout.VARIANT_KEYS`):
``base`` (``blend``, the champion's 50/50 season / last-6 per 90), ``C1_season``, ``C2_recent``
(last 6), ``C3_decay4`` and ``C3_decay8`` (exponential decay by GW, half-life 4 or 8). Only the
player side of the xG/xA share changes between arms. `holdout.holdout` runs them (same seed,
as of k-1, leakage guard) and this module adds what the brief asks for:

- two **targets**: ``attack`` (goal + assist points: the projection's ``pts_goals + pts_assists``
  v the actual goals and assists scored with `rules.yaml`) and ``total`` (xpts v total points);
- per arm, target and evaluation set (``all`` appearances, ``60+``): MAE, RMSE, MSE, bias and the
  OLS calibration slope;
- **paired bootstraps** (variant - baseline) of squared error, absolute error, |bias| and the
  calibration slope, resampled by player-GW and by GW block (weighted bootstrap of
  `bonus_sweep`; errors and |bias|: negative = variant better);
- **decision metrics** per GW, each with a GW-block bootstrap of the difference (positive =
  variant better): ``top{k}`` (mean actual of the k highest-xpts projected players), ``captain``
  (actual points of the highest-xpts player in a fixed pool: the `CAPTAIN_POOL` most-owned
  projected players by FPL ``selected`` as of k-1; the pool is the same for every arm, so only
  the pick differs; the brief's "manager's XI" has no history in silver, and the most-owned 15
  stand in for a template squad) and ``top1`` (the highest-xpts player overall);
- the GW13 reference repro (offline extract) for `REF_NAMES`: model mean v reference, and the
  arm's xG/90 and xA/90, for information only, never a target.

Nothing is written except the optional ``--out`` JSON. CLI::

    python -m fpl_intel.learn.attack_sweep [--silver PATH] [--from 6] [--to 14] [--seed S]
        [--boot N] [--top-k K] [--sims N] [--out FILE]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from fpl_intel.learn import bonus_sweep as bs
from fpl_intel.learn import holdout as ho
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.console import utf8_stdout
from fpl_intel.models.player_points.attack import player_attack_rates
from fpl_intel.models.reference_check import (
    DEFAULT_N_SIMS,
    load_silver_dir,
    reference_check,
)
from fpl_intel.models.reference_check import DEFAULT_SILVER as REF_SILVER

ARMS = ("base", "C1_season", "C2_recent", "C3_decay4", "C3_decay8")
BASELINE = "base"
TARGETS: dict[str, tuple[str, str]] = {
    "attack": ("pred_attack", "actual_attack"),
    "total": ("pred", "actual"),
}
CAPTAIN_POOL = 15
REF_NAMES = ("Barnes", "Rogers")
STATS = ("sq_err", "abs_err", "abs_bias", "cal_slope")


# --- per-target rows ---------------------------------------------------------------------------


def target_rows(rows: pl.DataFrame, target: str) -> pl.DataFrame:
    """`rows` with ``pred`` / ``actual`` taken from `target`'s columns."""
    pred, actual = TARGETS[target]
    return rows.with_columns(pl.col(pred).alias("pred"), pl.col(actual).alias("actual"))


def overall(rows: pl.DataFrame, long_play: int) -> pl.DataFrame:
    """Per arm, target and evaluation set: `holdout.metrics` plus MSE."""
    out = []
    for name in rows["variant"].unique(maintain_order=True):
        vrows = rows.filter(pl.col("variant") == name)
        for target in TARGETS:
            for subset, s in ho.subsets(target_rows(vrows, target), long_play).items():
                m = ho.metrics(s["pred"].to_numpy(), s["actual"].to_numpy())
                mse = m["rmse"] ** 2 if m["n"] else float("nan")
                out.append({"variant": name, "target": target, "subset": subset, **m, "mse": mse})
    return pl.DataFrame(out)


# --- paired bootstraps -------------------------------------------------------------------------


def paired(rows: pl.DataFrame, baseline: str, variant: str) -> pl.DataFrame:
    """One row per player-GW with the baseline's (``_c``) and variant's (``_v``) predictions of
    both targets and the actuals, sorted by (gw, player_id)."""
    keys = ["player_id", "gw"]
    preds = [p for p, _ in TARGETS.values()]
    c = rows.filter(pl.col("variant") == baseline).select(
        *keys,
        "minutes",
        *[a for _, a in TARGETS.values()],
        *[pl.col(p).alias(f"{p}_c") for p in preds],
    )
    v = rows.filter(pl.col("variant") == variant).select(
        *keys, *[pl.col(p).alias(f"{p}_v") for p in preds]
    )
    return c.join(v, on=keys, how="inner").sort("gw", "player_id")


def stat_fns(pc: np.ndarray, pv: np.ndarray, y: np.ndarray) -> dict[str, Callable]:
    """`STATS` as functions of bootstrap weights, variant - baseline."""
    ev, ec = pv - y, pc - y
    d_sq, d_abs = ev**2 - ec**2, np.abs(ev) - np.abs(ec)
    return {
        "sq_err": lambda w: bs._wmean(w, d_sq),
        "abs_err": lambda w: bs._wmean(w, d_abs),
        "abs_bias": lambda w: np.abs(bs.w_bias(w, pv, y)) - np.abs(bs.w_bias(w, pc, y)),
        "cal_slope": lambda w: bs.w_slope(w, pv, y) - bs.w_slope(w, pc, y),
    }


def _ci(point: float, boot: np.ndarray, level: float = ho.CI_LEVEL) -> dict[str, float]:
    boot = boot[np.isfinite(boot)]
    alpha = (1.0 - level) / 2.0
    lo, hi = np.quantile(boot, [alpha, 1.0 - alpha]) if boot.size else (np.nan, np.nan)
    return {"mean": point, "lo": float(lo), "hi": float(hi)}


def error_bootstrap(
    rows: pl.DataFrame, long_play: int, seed: int, n_boot: int, baseline: str = BASELINE
) -> pl.DataFrame:
    """Per variant, target, evaluation set, statistic and method: the paired difference (variant -
    baseline) and its percentile CI. One set of weights per (variant, set, method), seeded, so
    every statistic and target of a variant is resampled identically."""
    out = []
    for name in rows["variant"].unique(maintain_order=True):
        if name == baseline:
            continue
        for subset, s in ho.subsets(paired(rows, baseline, name), long_play).items():
            for method, blocks in (("player_gw", None), ("gw_block", s["gw"].to_numpy())):
                w = bs.boot_weights(s.height, seed, n_boot, blocks)
                one = np.ones((1, s.height))
                for target, (pcol, acol) in TARGETS.items():
                    y = s[acol].to_numpy().astype(float)
                    pc = s[f"{pcol}_c"].to_numpy().astype(float)
                    pv = s[f"{pcol}_v"].to_numpy().astype(float)
                    for stat, fn in stat_fns(pc, pv, y).items():
                        ci = _ci(float(fn(one)[0]), fn(w))
                        out.append(
                            {
                                "variant": name,
                                "target": target,
                                "subset": subset,
                                "metric": stat,
                                "method": method,
                            }
                            | ci
                        )
    return pl.DataFrame(out)


# --- decision metrics --------------------------------------------------------------------------


def captain_by_gw(rows: pl.DataFrame, pool: int = CAPTAIN_POOL) -> pl.DataFrame:
    """`gw, captain_id, captain`: per GW, among the `pool` most-selected projected players (as of
    k-1; ties and nulls by player_id), the highest-xpts one (ties by player_id) and his actual
    points."""
    ranked = rows.sort(
        ["gw", "selected", "player_id"], descending=[False, True, False], nulls_last=True
    )
    pooled = ranked.group_by("gw", maintain_order=True).head(pool)
    return (
        pooled.sort(["gw", "pred", "player_id"], descending=[False, True, False])
        .group_by("gw", maintain_order=True)
        .agg(
            pl.col("player_id").first().alias("captain_id"),
            pl.col("actual").first().alias("captain"),
        )
        .sort("gw")
    )


def decision_by_gw(rows: pl.DataFrame, top_k: int, pool: int = CAPTAIN_POOL) -> pl.DataFrame:
    """`gw, top{k}, captain, top1` for one arm's rows (total points)."""
    top = ho.top_k_by_gw(rows, top_k).rename({"top_k": f"top{top_k}"})
    one = ho.top_k_by_gw(rows, 1).rename({"top_k": "top1"})
    cap = captain_by_gw(rows, pool).select("gw", "captain")
    return top.join(cap, on="gw").join(one, on="gw").sort("gw")


def decision(
    rows: pl.DataFrame,
    top_k: int,
    seed: int,
    n_boot: int,
    pool: int = CAPTAIN_POOL,
    baseline: str = BASELINE,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(levels: variant x metric mean over GWs, bootstrap: variant - baseline by GW block)."""
    per = {
        name: decision_by_gw(rows.filter(pl.col("variant") == name), top_k, pool)
        for name in rows["variant"].unique(maintain_order=True)
    }
    metrics_ = [c for c in per[baseline].columns if c != "gw"]
    levels = pl.DataFrame(
        [{"variant": n, **{m: float(d[m].mean()) for m in metrics_}} for n, d in per.items()]
    )
    boot = []
    for name, d in per.items():
        if name == baseline:
            continue
        j = d.join(per[baseline], on="gw", suffix="_c")
        for m in metrics_:
            diff = (j[m] - j[f"{m}_c"]).to_numpy()
            ci = ho.paired_bootstrap(diff, seed, n_boot, blocks=j["gw"].to_numpy())
            boot.append({"variant": name, "metric": m, "method": "gw_block"} | ci)
    return levels, pl.DataFrame(boot)


# --- GW13 reference (information only) ---------------------------------------------------------


def reference_players(
    params: Mapping[str, Any],
    rules: Mapping[str, Any],
    arms: Sequence[str],
    seed: int,
    n_sims: int,
    names: Sequence[str] = REF_NAMES,
) -> pl.DataFrame:
    """Per arm and reference player in `names`: model mean v reference (GW13 offline extract)
    and the arm's xG/90 and xA/90 as of the extract's as_of GW."""
    extract = load_silver_dir(REF_SILVER)
    ids = extract["players"].select(pl.col("player_id").cast(pl.Int32), "web_name")
    out = []
    for arm in arms:
        vp = ho.variant_params(params, arm)
        # profile=None: each arm runs its own params (bonus 1), not the GW13 repro profile.
        table, _ = reference_check(
            extract, params=vp, rules=rules, seed=seed, n_sims=n_sims, profile=None
        )
        as_of = int(extract["player_gw"]["gw"].max())
        rates = player_attack_rates(extract["player_gw"], as_of, vp).join(ids, on="player_id")
        for name in names:
            row = table.filter(
                (pl.col("kind") == "player")
                & (pl.col("metric") == "mean")
                & (pl.col("item") == name)
            )
            r = rates.filter(pl.col("web_name") == name)
            out.append(
                {
                    "variant": arm,
                    "player": name,
                    "model_mean": row["model"][0] if row.height else None,
                    "reference": row["reference"][0] if row.height else None,
                    "pct_error": 100 * row["pct_error"][0] if row.height else None,
                    "xg_per90": r["xg_per90"][0] if r.height == 1 else None,
                    "xa_per90": r["xa_per90"][0] if r.height == 1 else None,
                }
            )
    return pl.DataFrame(out)


# --- the sweep ---------------------------------------------------------------------------------


def sweep(
    silver: Mapping[str, pl.DataFrame],
    gws: Sequence[int],
    params: Mapping[str, Any],
    rules: Mapping[str, Any],
    arms: Sequence[str] = ARMS,
    seed: int = ho.DEFAULT_SEED,
    n_boot: int = ho.DEFAULT_BOOT,
    top_k: int = ho.DEFAULT_TOP_K,
    pool: int = CAPTAIN_POOL,
    baseline: str = BASELINE,
) -> dict[str, Any]:
    """Every RB-001 part-1 table for one window of target GWs."""
    long_play = int(rules["scoring_thresholds"]["long_play_minutes"])
    res = ho.holdout(
        silver,
        gws,
        params=params,
        rules=rules,
        variants=arms,
        seed=seed,
        n_boot=n_boot,
        top_k=top_k,
        reference_sims=None,
        baseline=baseline,
    )
    levels, dboot = decision(res.rows, top_k, seed, n_boot, pool, baseline)
    return {
        "gws": list(gws),
        "holdout": res,
        "overall": overall(res.rows, long_play),
        "errors": error_bootstrap(res.rows, long_play, seed, n_boot, baseline),
        "decision": levels,
        "decision_boot": dboot,
    }


def format_sweep(w: Mapping[str, Any], seed: int, n_boot: int) -> str:
    res: ho.HoldoutResult = w["holdout"]
    gws = w["gws"]
    arms = ", ".join(res.rows["variant"].unique(maintain_order=True))
    out = [
        f"=== RB-001 part 1, target GW{gws[0]}-{gws[-1]} (as_of = GW-1), arms {arms}, "
        f"seed {seed}, {n_boot} resamples, {int(100 * ho.CI_LEVEL)} % CI; "
        f"{res.unprojected} appearance(s) without a projection; {res.seconds:.1f} s",
    ]
    sections = [
        ("Overall (pred - actual; calibration = OLS actual ~ pred)", w["overall"]),
        ("Paired bootstrap, variant - baseline (errors/|bias|: negative = better)", w["errors"]),
        ("Decision metrics (mean over GWs; actual total points)", w["decision"]),
        (
            "Decision metrics, variant - baseline by GW block (positive = better)",
            w["decision_boot"],
        ),
    ]
    if "reference" in w:
        sections.append(("GW13 reference players (information only)", w["reference"]))
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_width_chars=220, float_precision=3):
        for title, frame in sections:
            out += ["", f"{title}:", str(frame)]
    return "\n".join(out)


def to_json(w: Mapping[str, Any]) -> dict[str, Any]:
    res: ho.HoldoutResult = w["holdout"]
    doc = {"gws": w["gws"], "unprojected": res.unprojected, "seconds": res.seconds}
    for k in ("overall", "errors", "decision", "decision_boot", "reference"):
        if k in w:
            doc[k] = w[k].to_dicts()
    doc["per_gw"] = res.per_gw.to_dicts()
    return doc


def main(argv: Sequence[str] | None = None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(
        prog="python -m fpl_intel.learn.attack_sweep",
        description="RB-001 part 1: attack-rate window arms on the hold-out (read-only).",
    )
    ap.add_argument("--silver", type=Path, default=ho.DEFAULT_SILVER, help="silver dir (read only)")
    ap.add_argument("--from", dest="gw_from", type=int, default=6)
    ap.add_argument("--to", dest="gw_to", type=int, default=14)
    ap.add_argument("--seed", type=int, default=ho.DEFAULT_SEED)
    ap.add_argument("--boot", type=int, default=ho.DEFAULT_BOOT, help="bootstrap resamples")
    ap.add_argument("--top-k", type=int, default=ho.DEFAULT_TOP_K)
    ap.add_argument("--pool", type=int, default=CAPTAIN_POOL, help="captain pool size")
    ap.add_argument(
        "--sims", type=int, default=DEFAULT_N_SIMS, help="GW13 reference sims (0: skip)"
    )
    ap.add_argument("--out", type=Path, default=None, help="optional JSON copy of the results")
    args = ap.parse_args(argv)
    gws = list(range(args.gw_from, args.gw_to + 1))
    if not gws or gws[0] < 2:
        raise SystemExit("need 2 <= --from <= --to")
    silver = load_silver_dir(args.silver)
    params, rules = load_params(), load_rules()
    built_at = bs.manifest_built_at(args.silver)
    print(f"silver {args.silver} built_at {built_at}; player_gw rows {silver['player_gw'].height}")
    w = sweep(silver, gws, params, rules, ARMS, args.seed, args.boot, args.top_k, args.pool)
    if args.sims:
        w["reference"] = reference_players(params, rules, ARMS, args.seed, args.sims)
    print(format_sweep(w, args.seed, args.boot))
    if args.out is not None:
        doc = {"silver_built_at": built_at, "seed": args.seed, "boot": args.boot} | to_json(w)
        args.out.write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
