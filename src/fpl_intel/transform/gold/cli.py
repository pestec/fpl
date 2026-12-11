"""`make project` / `make sim`: `python -m fpl_intel.transform.gold.cli project|sim [options]`.

Options: `--gw N`, `--team ID[,ID...]` (sim only).

`--gw N` is the target GW (first GW projected); the run is as-of GW N-1. Default: the silver
`gameweeks` row with `is_next`.

- `project`: one team-agnostic `projection` run with no simulation (`n_sims = 0`).
- `sim`: one `projection` run **with** player sims (`n_sims` from `config/team.yaml`; steps
  `project` then `sim_players`), then one `decision` run per team (`sim_squad`) linked to it.
  Teams: `--team a,b` (CLI) > `FPL_TEAM_ID` > `config/team.yaml`. A decision run that raises is
  marked failed, the remaining teams still run, and the exit code is 1.
"""

from __future__ import annotations

import argparse
import logging
import sys

import polars as pl

from fpl_intel.paths import parse_team_ids, silver_dir
from fpl_intel.paths import team_id as resolve_team_id
from fpl_intel.transform.gold import registry
from fpl_intel.transform.gold.runs import GoldError, start_run

log = logging.getLogger("fpl_intel.gold")

NOT_IMPLEMENTED = "not implemented yet - phase 2 (T2/T4)"
COMMANDS = ("project", "sim")
STEPS_NEEDED = {
    "project": ("project",),
    "sim": ("project", "sim_players", "analysis", "sim_squad"),
}


def next_gw() -> int:
    path = silver_dir() / "gameweeks.parquet"
    if not path.is_file():
        raise GoldError(f"silver gameweeks not found: {path} (run `make build` first)")
    rows = pl.read_parquet(path).filter(pl.col("is_next"))
    if rows.height != 1:
        raise GoldError("cannot infer the target GW (no single is_next gameweek); pass --gw N")
    return int(rows["gw"][0])


def _team_ids(team: str | None) -> list[int]:
    return parse_team_ids(team) or [resolve_team_id(None)]


def _log_predictions(run_id: str) -> int:
    """Log the new projection run into `gold.predictions`; 1 on a real failure, else 0.

    An ineligible run (for example created after the deadline) is only a warning.
    """
    from fpl_intel.learn.predlog import NotEligible, log_predictions

    try:
        path = log_predictions(run_id)
    except NotEligible as exc:
        log.warning("predictions not logged: %s", exc)
        return 0
    except Exception:
        log.exception("logging predictions for %s failed", run_id)
        return 1
    print(f"predictions logged: {path.as_posix()}")
    return 0


def run_step(command: str, gw: int | None, team: str | None) -> int:
    steps = {name: registry.resolve(name) for name in STEPS_NEEDED[command]}
    if any(step is None for step in steps.values()):  # nothing written: no run, no failed row
        print(f"make {command}: {NOT_IMPLEMENTED}", file=sys.stderr)
        return 2
    teams = _team_ids(team) if command == "sim" else []
    target_gw = gw if gw is not None else next_gw()

    versions: dict[str, str] = {}
    for name in ("project", "sim_players", "analysis"):
        if name in steps:
            versions.update(steps[name].model_versions)
    run = start_run(
        "projection",
        target_gw,
        target_gw - 1,
        model_versions=versions,
        n_sims=0 if command == "project" else None,
    )
    with run:
        steps["project"].fn(run)
        if command == "sim":
            steps["sim_players"].fn(run)
            steps["analysis"].fn(run)
    print(f"gold run {run.run_id}: {run.status}")
    if command == "project":
        return 0

    failed = _log_predictions(run.run_id)
    for team_id in teams:
        decision = start_run(
            "decision",
            target_gw,
            target_gw - 1,
            team_id=team_id,
            projection_run_id=run.run_id,
            model_versions=steps["sim_squad"].model_versions,
        )
        try:
            with decision:
                steps["sim_squad"].fn(decision)
        except Exception:  # the run is already marked failed by the context manager
            log.exception("decision run for team %s failed", team_id)
            failed += 1
            continue
        print(f"gold run {decision.run_id}: {decision.status}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="fpl_intel.transform.gold.cli")
    parser.add_argument("step", choices=COMMANDS)
    parser.add_argument("--gw", type=int, default=None, help="target GW (default: next GW)")
    parser.add_argument("--team", default=None, help="FPL team id(s), comma separated (sim only)")
    args = parser.parse_args(argv)
    try:
        return run_step(args.step, args.gw, args.team)
    except (GoldError, ValueError) as exc:
        log.error("%s failed: %s", args.step, exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
