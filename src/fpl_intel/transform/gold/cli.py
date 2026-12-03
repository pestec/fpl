"""`make project` / `make sim`: `python -m fpl_intel.transform.gold.cli project|sim [options]`.

Options: `--gw N`, `--team ID`.

`--gw N` is the target GW (first GW projected); the run is as-of GW N-1. Default: the silver
`gameweeks` row with `is_next`. `project` writes a team-agnostic `projection` run; `sim` writes a
per-team `decision` run for `--team` (resolver: CLI > FPL_TEAM_ID > config/team.yaml) that
points at the latest complete projection run.
"""

from __future__ import annotations

import argparse
import logging
import sys

import polars as pl

from fpl_intel.paths import silver_dir
from fpl_intel.paths import team_id as resolve_team_id
from fpl_intel.transform.gold import registry
from fpl_intel.transform.gold.runs import GoldError, latest_complete_run, start_run

log = logging.getLogger("fpl_intel.gold")

NOT_IMPLEMENTED = "not implemented yet - phase 2 (T2/T4)"


def next_gw() -> int:
    path = silver_dir() / "gameweeks.parquet"
    if not path.is_file():
        raise GoldError(f"silver gameweeks not found: {path} (run `make build` first)")
    rows = pl.read_parquet(path).filter(pl.col("is_next"))
    if rows.height != 1:
        raise GoldError("cannot infer the target GW (no single is_next gameweek); pass --gw N")
    return int(rows["gw"][0])


def run_step(step_name: str, gw: int | None, team: str | None) -> int:
    step = registry.resolve(step_name)
    if step is None:  # nothing written: no run, no failed row
        print(f"make {step_name}: {NOT_IMPLEMENTED}", file=sys.stderr)
        return 2
    target_gw = gw if gw is not None else next_gw()
    if step_name == "project":
        run = start_run(
            "projection",
            target_gw,
            target_gw - 1,
            model_versions=step.model_versions,
            n_sims=0,
        )
    else:
        projection = latest_complete_run("projections", kind="projection")
        if projection is None:
            print("make sim: no complete projection run; run `make project` first", file=sys.stderr)
            return 1
        run = start_run(
            "decision",
            target_gw,
            target_gw - 1,
            team_id=resolve_team_id(team),
            projection_run_id=projection,
            model_versions=step.model_versions,
        )
    with run:
        step.fn(run)
    print(f"gold run {run.run_id}: {run.status}")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="fpl_intel.transform.gold.cli")
    parser.add_argument("step", choices=sorted(registry.STEP_TARGETS))
    parser.add_argument("--gw", type=int, default=None, help="target GW (default: next GW)")
    parser.add_argument("--team", default=None, help="FPL team id (sim only)")
    args = parser.parse_args(argv)
    try:
        return run_step(args.step, args.gw, args.team)
    except (GoldError, ValueError) as exc:
        log.error("%s failed: %s", args.step, exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
