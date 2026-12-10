"""RB-002 step 1: bonus scale sweep on the hold-out (`docs/research/briefs/RB-002-bonus-model.md`).

Three arms from `holdout.VARIANTS`, each with an explicit ``bonus.scale`` (independent of the value
in `config/params.yaml`): ``bonus1`` (scale 1, the baseline: the owner's live champion, ADR 0002),
``bonus05`` and ``bonus0``. For each window (e.g. GW6-14 and the T6a window GW6-12) it runs
`holdout.holdout` (same seed for every arm; paired bootstrap of abs/squared error and the top-k
decision metric against ``bonus1``) and adds what the brief asks for and the harness lacks:

- **bonus calibration**: predicted vs actual bonus by decile of the scale-1 predicted bonus (one
  ordering for every arm; the arms' bonus predictions are proportional, so the deciles hold the
  same player-GWs);
- **paired bootstrap of |bias| and of the calibration slope** (variant - baseline), resampled by
  player-GW and by GW block, on three evaluation sets: ``projected`` (every projected player,
  actual 0 if he did not play: the unconditional set, the one an expected-points mean is meant to
  match), ``all`` (appearances) and ``60+``; on ``projected`` also the abs and squared error
  differences, which `holdout` gives for ``all`` and ``60+`` only;
- **the squared-error-optimal scale** ``s* = sum(b (y - x0)) / sum(b^2)``, with ``b`` the scale-1
  predicted bonus, ``x0`` the xpts without bonus and ``y`` the actual points: an in-sample
  diagnostic of where the best scale lies (not a fitted challenger), with a bootstrap CI.

Nothing is written except the optional ``--out`` JSON. CLI::

    python -m fpl_intel.learn.bonus_sweep [--silver PATH] [--from 6] [--to 14] [--window 6-12]
        [--seed S] [--boot N] [--top-k K] [--out FILE]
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

from fpl_intel.learn import holdout as ho
from fpl_intel.models.config import load_params, load_rules
from fpl_intel.models.console import utf8_stdout
from fpl_intel.models.reference_check import load_silver_dir

ARMS = ("bonus1", "bonus05", "bonus0")
BASELINE = "bonus1"
N_BINS = 10
PROJECTED = "projected"


# --- evaluation sets ---------------------------------------------------------------------------


def eval_sets(rows: pl.DataFrame, long_play: int) -> dict[str, pl.DataFrame]:
    """``projected`` (every projected player) plus `holdout.subsets` (``all``, ``{long_play}+``)."""
    return {PROJECTED: rows, **ho.subsets(rows, long_play)}


def paired(rows: pl.DataFrame, baseline: str, variant: str) -> pl.DataFrame:
    """One row per player-GW: ``gw, actual, minutes, pred_c, pred_v, bonus_c`` (c = baseline,
    v = variant)."""
    keys = ["player_id", "gw"]
    c = rows.filter(pl.col("variant") == baseline).select(
        *keys, "actual", "minutes", pl.col("pred").alias("pred_c"), "pred_bonus"
    )
    v = rows.filter(pl.col("variant") == variant).select(*keys, pl.col("pred").alias("pred_v"))
    return (
        c.join(v, on=keys, how="inner")
        .rename({"pred_bonus": "bonus_c"})
        .sort(keys)
        .select("gw", "player_id", "actual", "minutes", "pred_c", "pred_v", "bonus_c")
    )


# --- weighted bootstrap ------------------------------------------------------------------------


def boot_weights(n: int, seed: int, n_boot: int, blocks: np.ndarray | None = None) -> np.ndarray:
    """`(n_boot, n)` resampling weights: multinomial counts per row (player-GW resampling), or
    the number of times each row's block was drawn (block resampling). Seeded."""
    rng = np.random.default_rng(seed)
    if blocks is None:
        return rng.multinomial(n, np.full(n, 1.0 / n), size=n_boot).astype(float)
    labels, inv = np.unique(np.asarray(blocks), return_inverse=True)
    pick = rng.integers(0, labels.size, size=(n_boot, labels.size))
    drawn = np.stack([np.bincount(p, minlength=labels.size) for p in pick]).astype(float)
    return drawn[:, inv]


def _wmean(w: np.ndarray, x: np.ndarray) -> np.ndarray:
    return (w @ x) / w.sum(axis=-1)


def w_bias(w: np.ndarray, pred: np.ndarray, actual: np.ndarray) -> np.ndarray:
    """Weighted mean of pred - actual, one value per weight row."""
    return _wmean(w, pred - actual)


def w_slope(w: np.ndarray, pred: np.ndarray, actual: np.ndarray) -> np.ndarray:
    """Weighted OLS slope of actual on pred, one value per weight row (`holdout.metrics`)."""
    mx, my = _wmean(w, pred), _wmean(w, actual)
    cov = _wmean(w, pred * actual) - mx * my
    var = _wmean(w, pred * pred) - mx * mx
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(var > 0, cov / var, np.nan)


def w_optimal_scale(
    w: np.ndarray, bonus: np.ndarray, pred: np.ndarray, actual: np.ndarray
) -> np.ndarray:
    """Least-squares scale on the bonus term: ``argmin_s sum w (pred - bonus + s bonus - y)^2``
    where `pred` includes `bonus` at scale 1."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return (w @ (bonus * (actual - (pred - bonus)))) / (w @ (bonus * bonus))


def bootstrap_stat(
    stat: Callable[[np.ndarray], np.ndarray],
    n: int,
    seed: int,
    n_boot: int,
    level: float = ho.CI_LEVEL,
    blocks: np.ndarray | None = None,
) -> dict[str, float]:
    """`stat(weights)` on the full sample (all weights 1) and its percentile bootstrap CI."""
    point = float(stat(np.ones((1, n)))[0])
    boot = stat(boot_weights(n, seed, n_boot, blocks))
    boot = boot[np.isfinite(boot)]
    alpha = (1.0 - level) / 2.0
    lo, hi = np.quantile(boot, [alpha, 1.0 - alpha]) if boot.size else (np.nan, np.nan)
    return {"mean": point, "lo": float(lo), "hi": float(hi)}


def bias_slope_bootstrap(
    rows: pl.DataFrame,
    long_play: int,
    seed: int,
    n_boot: int,
    baseline: str = BASELINE,
) -> pl.DataFrame:
    """Per variant, eval set and resampling method: |bias| and calibration-slope differences,
    variant - baseline (|bias|: negative = variant better), and on ``projected`` also the abs
    and squared error differences (negative = variant better)."""
    out = []
    for name in rows["variant"].unique(maintain_order=True):
        if name == baseline:
            continue
        for subset, s in eval_sets(paired(rows, baseline, name), long_play).items():
            y, pc, pv = (s[c].to_numpy().astype(float) for c in ("actual", "pred_c", "pred_v"))
            stats: dict[str, Callable[[np.ndarray], np.ndarray]] = {
                "abs_bias": lambda w, pv=pv, pc=pc, y=y: (
                    np.abs(w_bias(w, pv, y)) - np.abs(w_bias(w, pc, y))
                ),
                "cal_slope": lambda w, pv=pv, pc=pc, y=y: w_slope(w, pv, y) - w_slope(w, pc, y),
            }
            if subset == PROJECTED:  # `holdout` bootstraps the errors on `all` and `60+` only
                ev, ec = pv - y, pc - y
                d_abs, d_sq = np.abs(ev) - np.abs(ec), ev**2 - ec**2
                stats["abs_err"] = lambda w, d=d_abs: _wmean(w, d)
                stats["sq_err"] = lambda w, d=d_sq: _wmean(w, d)
            for metric, fn in stats.items():
                for method, blocks in (("player_gw", None), ("gw_block", s["gw"].to_numpy())):
                    ci = bootstrap_stat(fn, s.height, seed, n_boot, blocks=blocks)
                    out.append(
                        {"variant": name, "subset": subset, "metric": metric, "method": method} | ci
                    )
    return pl.DataFrame(out)


def optimal_scale(
    rows: pl.DataFrame, long_play: int, seed: int, n_boot: int, baseline: str = BASELINE
) -> pl.DataFrame:
    """Squared-error-optimal bonus scale on total xpts per eval set, from the scale-1 `baseline`
    arm (in-sample diagnostic), with player-GW and GW-block CIs."""
    base = rows.filter(pl.col("variant") == baseline)
    out = []
    for subset, s in eval_sets(base, long_play).items():
        b, x, y = (s[c].to_numpy().astype(float) for c in ("pred_bonus", "pred", "actual"))
        for method, blocks in (("player_gw", None), ("gw_block", s["gw"].to_numpy())):

            def fn(w, b=b, x=x, y=y):
                return w_optimal_scale(w, b, x, y)

            ci = bootstrap_stat(fn, s.height, seed, n_boot, blocks=blocks)
            out.append({"subset": subset, "method": method} | ci)
    return pl.DataFrame(out)


# --- bonus calibration -------------------------------------------------------------------------


def bonus_deciles(
    rows: pl.DataFrame, baseline: str = BASELINE, n_bins: int = N_BINS
) -> pl.DataFrame:
    """Mean predicted bonus per arm and mean actual bonus, by `n_bins` equal-count bins of the
    `baseline` arm's predicted bonus (ties broken by gw, player_id). Columns: ``decile, n,
    lo, hi`` (baseline predicted range), ``pred_<arm>`` per arm, ``actual``."""
    keys = ["gw", "player_id"]
    order = (
        rows.filter(pl.col("variant") == baseline)
        .sort(["pred_bonus", *keys])
        .with_columns(
            (pl.int_range(pl.len()) * n_bins // pl.len() + 1).cast(pl.Int32).alias("decile")
        )
        .select(*keys, "decile", pl.col("pred_bonus").alias("_b"), "actual_bonus")
    )
    arms = rows.pivot(on="variant", index=keys, values="pred_bonus")
    j = order.join(arms, on=keys, how="left")
    names = list(rows["variant"].unique(maintain_order=True))
    return (
        j.group_by("decile")
        .agg(
            pl.len().alias("n"),
            pl.col("_b").min().alias("lo"),
            pl.col("_b").max().alias("hi"),
            *[pl.col(a).mean().alias(f"pred_{a}") for a in names],
            pl.col("actual_bonus").mean().alias("actual"),
        )
        .sort("decile")
    )


def bonus_totals(rows: pl.DataFrame, long_play: int) -> pl.DataFrame:
    """Per arm and eval set: mean predicted and actual bonus per player-GW."""
    out = []
    for name in rows["variant"].unique(maintain_order=True):
        for subset, s in eval_sets(rows.filter(pl.col("variant") == name), long_play).items():
            out.append(
                {
                    "variant": name,
                    "subset": subset,
                    "n": s.height,
                    "pred_bonus": float(s["pred_bonus"].mean()),
                    "actual_bonus": float(s["actual_bonus"].mean()),
                }
            )
    return pl.DataFrame(out)


# --- the sweep ---------------------------------------------------------------------------------


def sweep_window(
    silver: Mapping[str, pl.DataFrame],
    gws: Sequence[int],
    params: Mapping[str, Any],
    rules: Mapping[str, Any],
    seed: int = ho.DEFAULT_SEED,
    n_boot: int = ho.DEFAULT_BOOT,
    top_k: int = ho.DEFAULT_TOP_K,
) -> dict[str, Any]:
    """Every RB-002 step-1 table for one window of target GWs."""
    long_play = int(rules["scoring_thresholds"]["long_play_minutes"])
    res = ho.holdout(
        silver,
        gws,
        params=params,
        rules=rules,
        variants=ARMS,
        seed=seed,
        n_boot=n_boot,
        top_k=top_k,
        reference_sims=None,
        baseline=BASELINE,
    )
    projected = []
    for name in ARMS:
        s = res.rows.filter(pl.col("variant") == name)
        projected.append(
            {"variant": name, "subset": PROJECTED}
            | ho.metrics(s["pred"].to_numpy(), s["actual"].to_numpy())
        )
    appearances = res.rows.filter(pl.col("minutes") > 0)
    return {
        "gws": list(gws),
        "holdout": res,
        "overall": pl.concat(
            [pl.DataFrame(projected), res.overall.drop(f"top{top_k}_actual")], how="diagonal"
        ),
        "top_k": res.overall.filter(pl.col("subset") == "all").select(
            "variant", f"top{top_k}_actual"
        ),
        "bias_slope": bias_slope_bootstrap(res.rows, long_play, seed, n_boot),
        "optimal_scale": optimal_scale(res.rows, long_play, seed, n_boot),
        "bonus_deciles": bonus_deciles(appearances),
        "bonus_totals": bonus_totals(res.rows, long_play),
    }


def manifest_built_at(silver_dir: Path) -> str | None:
    """`built_at` from the silver `_manifest.json` (None if absent)."""
    path = Path(silver_dir) / "_manifest.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8")).get("built_at")


def format_window(w: Mapping[str, Any], seed: int, n_boot: int) -> str:
    res: ho.HoldoutResult = w["holdout"]
    gws = w["gws"]
    out = [
        f"=== RB-002 step 1, target GW{gws[0]}-{gws[-1]} (as_of = GW-1), arms {', '.join(ARMS)}, "
        f"baseline {BASELINE}, seed {seed}, {n_boot} resamples, {int(100 * ho.CI_LEVEL)} % CI; "
        f"{res.unprojected} appearance(s) without a projection; {res.seconds:.1f} s",
    ]
    sections = (
        ("Overall (pred - actual; calibration = OLS actual ~ pred)", w["overall"]),
        ("Top-k decision metric (mean actual of the k highest-xpts players per GW)", w["top_k"]),
        ("Paired bootstrap, abs/sq error and top-k (variant - baseline)", res.bootstrap),
        ("Paired bootstrap, |bias| and calibration slope (variant - baseline)", w["bias_slope"]),
        ("Squared-error-optimal bonus scale (in-sample diagnostic)", w["optimal_scale"]),
        ("Bonus per player-GW, predicted v actual", w["bonus_totals"]),
        ("Bonus by decile of scale-1 predicted bonus (appearances)", w["bonus_deciles"]),
        ("Per GW", res.per_gw.sort("subset", "variant", "gw", maintain_order=True)),
    )
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_width_chars=220, float_precision=3):
        for title, frame in sections:
            out += ["", f"{title}:", str(frame)]
    return "\n".join(out)


def to_json(w: Mapping[str, Any]) -> dict[str, Any]:
    res: ho.HoldoutResult = w["holdout"]
    return {
        "gws": w["gws"],
        "unprojected": res.unprojected,
        "bootstrap": res.bootstrap.to_dicts(),
        "per_gw": res.per_gw.to_dicts(),
        **{
            k: w[k].to_dicts()
            for k in ("overall", "top_k", "bias_slope", "optimal_scale", "bonus_deciles")
        },
        "bonus_totals": w["bonus_totals"].to_dicts(),
    }


def _window(text: str) -> list[int]:
    lo, hi = (int(x) for x in text.split("-"))
    if not 2 <= lo <= hi:
        raise argparse.ArgumentTypeError(f"bad window {text!r}; need FROM-TO with 2 <= FROM <= TO")
    return list(range(lo, hi + 1))


def main(argv: Sequence[str] | None = None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(
        prog="python -m fpl_intel.learn.bonus_sweep",
        description="RB-002 step 1: bonus scale 1 v 0.5 v 0 on the hold-out (read-only).",
    )
    ap.add_argument("--silver", type=Path, default=ho.DEFAULT_SILVER, help="silver dir (read only)")
    ap.add_argument("--from", dest="gw_from", type=int, default=6)
    ap.add_argument("--to", dest="gw_to", type=int, default=14)
    ap.add_argument(
        "--window", type=_window, action="append", default=[], help="extra window, e.g. 6-12"
    )
    ap.add_argument("--seed", type=int, default=ho.DEFAULT_SEED)
    ap.add_argument("--boot", type=int, default=ho.DEFAULT_BOOT, help="bootstrap resamples")
    ap.add_argument("--top-k", type=int, default=ho.DEFAULT_TOP_K)
    ap.add_argument("--out", type=Path, default=None, help="optional JSON copy of the results")
    args = ap.parse_args(argv)
    windows = [_window(f"{args.gw_from}-{args.gw_to}"), *args.window]
    silver = load_silver_dir(args.silver)
    params, rules = load_params(), load_rules()
    built_at = manifest_built_at(args.silver)
    print(f"silver {args.silver} built_at {built_at}; player_gw rows {silver['player_gw'].height}")
    results = []
    for gws in windows:
        w = sweep_window(silver, gws, params, rules, args.seed, args.boot, args.top_k)
        print(format_window(w, args.seed, args.boot), end="\n\n")
        results.append(to_json(w))
    if args.out is not None:
        doc = {"silver_built_at": built_at, "seed": args.seed, "boot": args.boot}
        doc["windows"] = results
        args.out.write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
