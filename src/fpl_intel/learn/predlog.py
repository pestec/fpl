"""The prediction log `gold.predictions` (contract `docs/contracts/predictions.md` v0.1).

`log_predictions(run_id)` fixes one complete projection run (with sims) as a track record: one row
per player per GW, derived only from that run's own `projections` + `sim_player` partitions, its
`runs` row and the silver `gameweeks.deadline_time`. It writes
`data/gold/predictions/run_id={run_id}/part.parquet` once; a second call does nothing. It never
touches `runs`, `projections` or `sim_player`.

CLI (`make log-predictions [RUN=<id>]`)::

    python -m fpl_intel.learn.predlog [--run ID] [--gw N]

Default run: the latest eligible projection run for the next GW.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

import polars as pl

from fpl_intel.learn.scoreboard import p60_any
from fpl_intel.paths import silver_dir
from fpl_intel.transform.gold.runs import (
    GoldError,
    _write_parquet_atomic,
    gold_dir,
    partition_path,
    read_runs,
    refresh_views,
)
from fpl_intel.transform.gold.schemas import PREDICTIONS, TS, validate

log = logging.getLogger("fpl_intel.learn")

TABLE = "predictions"
COMPONENTS = (
    "pts_appearance",
    "pts_goals",
    "pts_assists",
    "pts_clean_sheet",
    "pts_goals_conceded",
    "pts_saves",
    "pts_dc",
    "pts_bonus",
    "pts_cards",
)
SIM_COLUMNS = {
    "mean": "sim_mean",
    "p10": "sim_p10",
    "p50": "sim_p50",
    "p90": "sim_p90",
    "haul_pct": "haul_pct",
    "blank_pct": "blank_pct",
    "p_appear": "p_appear",
}


class NotEligible(GoldError):
    """The run cannot be logged (not a complete projection run with sims, or created too late)."""


def _run_row(run_id: str) -> dict:
    rows = read_runs().filter(pl.col("run_id") == run_id)
    if rows.height == 0:
        raise NotEligible(f"run {run_id} not found")
    return rows.row(0, named=True)


def deadline_of(gw: int) -> datetime:
    """`deadline_time` of `gw` from silver `gameweeks` (UTC)."""
    path = silver_dir() / "gameweeks.parquet"
    if not path.is_file():
        raise NotEligible(f"silver gameweeks not found: {path}")
    gws = pl.read_parquet(path)
    if "deadline_time" not in gws.columns:
        raise NotEligible("silver gameweeks has no deadline_time column")
    d = gws.filter(pl.col("gw") == gw)["deadline_time"]
    if d.len() != 1 or d[0] is None:
        raise NotEligible(f"no deadline_time for GW{gw} in silver gameweeks")
    return d.cast(TS)[0]


def check_eligible(row: dict) -> datetime:
    """Raise `NotEligible` unless the run can be logged (contract s1); return the deadline."""
    run_id = row["run_id"]
    if row["run_kind"] != "projection":
        raise NotEligible(f"run {run_id} is a {row['run_kind']} run, not a projection run")
    if row["status"] != "complete":
        raise NotEligible(f"run {run_id} is {row['status']}, not complete")
    if row["n_sims"] <= 0:
        raise NotEligible(f"run {run_id} has no sims (n_sims = {row['n_sims']})")
    for table in ("projections", "sim_player"):
        if not partition_path(table, run_id).is_file():
            raise NotEligible(f"run {run_id} has no {table} partition")
    deadline = deadline_of(row["target_gw"])
    if not row["created_at"] < deadline:
        raise NotEligible(
            f"run {run_id} was created at {row['created_at']:%Y-%m-%d %H:%M} UTC, "
            f"after the GW{row['target_gw']} deadline {deadline:%Y-%m-%d %H:%M} UTC"
        )
    return deadline


def build_frame(row: dict, deadline: datetime) -> pl.DataFrame:
    """The contract s2 frame for one eligible run (pure: reads only the run's own partitions)."""
    run_id = row["run_id"]
    proj = pl.read_parquet(partition_path("projections", run_id)).sort("player_id", "fixture_id")
    i32 = pl.Int32
    grouped = proj.group_by("player_id", "gw", maintain_order=True).agg(
        pl.col("club_id").first(),
        pl.col("position").first(),
        pl.len().cast(i32).alias("n_fixtures"),
        pl.col("xpts").sum(),
        *(pl.col(c).sum() for c in COMPONENTS),
        pl.col("xmins").sum(),
        pl.col("p_available").first(),
        p60_any(pl.col("p_available"), pl.col("p60")).clip(0.0, 1.0).alias("p60_any"),
        pl.col("model_version").first(),
    )
    sim = (
        pl.read_parquet(partition_path("sim_player", run_id))
        .filter(pl.col("gw_from") == pl.col("gw_to"))
        .select(
            "player_id",
            pl.col("gw_from").alias("gw"),
            *(pl.col(src).alias(dst) for src, dst in SIM_COLUMNS.items()),
        )
    )
    target = row["target_gw"]
    df = (
        grouped.join(sim, on=["player_id", "gw"], how="left")
        .with_columns(
            pl.lit(run_id, dtype=pl.Utf8).alias("run_id"),
            pl.lit(target, dtype=i32).alias("target_gw"),
            (pl.col("gw") - target).cast(i32).alias("lead"),
            pl.lit(row["created_at"], dtype=TS).alias("logged_at"),
            pl.lit(deadline, dtype=TS).alias("deadline_time"),
            pl.lit(row["inputs_hash"], dtype=pl.Utf8).alias("inputs_hash"),
            pl.lit(row["params_version"], dtype=pl.Utf8).alias("params_version"),
        )
        .select(PREDICTIONS.names)
    )
    return validate(PREDICTIONS, df).sort(PREDICTIONS.sort_key)


def log_predictions(projection_run_id: str) -> Path:
    """Write `gold.predictions` for a complete projection run (idempotent, never overwrites)."""
    path = partition_path(TABLE, projection_run_id)
    if path.is_file():
        return path
    row = _run_row(projection_run_id)
    deadline = check_eligible(row)
    df = build_frame(row, deadline)
    _write_parquet_atomic(df, path)
    refresh_views()
    log.info("logged %d predictions for %s", df.height, projection_run_id)
    return path


# --- which run counts ---------------------------------------------------------------------------


def logged_run_ids() -> list[str]:
    root = gold_dir() / TABLE
    return sorted(p.parent.name.removeprefix("run_id=") for p in root.glob("run_id=*/part.parquet"))


def official_run(target_gw: int) -> str | None:
    """Official run for `target_gw` (contract s3): the latest-created logged champion run."""
    logged = set(logged_run_ids())
    runs = read_runs().filter(
        pl.col("run_id").is_in(sorted(logged))
        & (pl.col("run_kind") == "projection")
        & (pl.col("status") == "complete")
        & (pl.col("target_gw") == target_gw)
        & (pl.col("model_role") == "champion")
    )
    if runs.height == 0:
        return None
    return runs.sort("created_at", "run_id")["run_id"][-1]


def latest_eligible_run(target_gw: int) -> str | None:
    """Newest complete projection run with sims for `target_gw` that can be logged, or None."""
    runs = read_runs().filter(
        (pl.col("run_kind") == "projection")
        & (pl.col("status") == "complete")
        & (pl.col("target_gw") == target_gw)
        & (pl.col("n_sims") > 0)
    )
    for run_id in reversed(runs.sort("created_at", "run_id")["run_id"].to_list()):
        try:
            check_eligible(_run_row(run_id))
        except NotEligible:
            continue
        return run_id
    return None


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="fpl_intel.learn.predlog")
    parser.add_argument("--run", default=None, help="projection run id (default: latest eligible)")
    parser.add_argument("--gw", type=int, default=None, help="target GW (default: next GW)")
    args = parser.parse_args(argv)
    try:
        run_id = args.run
        if run_id is None:
            from fpl_intel.transform.gold.cli import next_gw

            gw = args.gw if args.gw is not None else next_gw()
            run_id = latest_eligible_run(gw)
            if run_id is None:
                print(f"no eligible projection run with sims for GW{gw}", file=sys.stderr)
                return 1
        path = log_predictions(run_id)
    except GoldError as exc:
        print(f"log-predictions: {exc}", file=sys.stderr)
        return 1
    n = pl.scan_parquet(path).select(pl.len()).collect().item()
    official = official_run(_run_row(run_id)["target_gw"])
    print(f"{run_id}: {n} rows at {path.as_posix()} (official for its GW: {official})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
