"""Gold step `project(run)` (registry: `transform/gold/registry.py`; contract gold-phase2 §2-§5).

Inside a projection run:

1. load the silver tables the model reads, read-only, from `paths.silver_dir()`;
2. check the scoring rules **before** projecting (contract §0, `models.scoring`): the bootstrap
   silver was built from (silver `teams.bronze_run_ts`, found through the bronze reader) must
   carry `game_config.scoring` equal to `config/rules.yaml: scoring`, and every finished
   player-match up to `as_of_gw` must rebuild to FPL's `total_points`. A mismatch raises, so the
   run is marked failed and writes no partition;
3. `player_points.projections` for `run.as_of_gw`, `run.gw_from..run.gw_to`;
4. record the availability snapshot on the run (`set_availability`) and write
   `team_strength`, `fixture_rates` and `projections`.

Params and rules come from `transform.gold.provenance` (the files the run's inputs hash covers).
"""

from __future__ import annotations

import logging
from pathlib import Path

import polars as pl

from fpl_intel.ingest.bronze import list_runs
from fpl_intel.models import player_points
from fpl_intel.models import team_strength as ts
from fpl_intel.models.scoring import (
    bootstrap_scoring,
    check_game_config,
    check_history,
    load_scoring,
)
from fpl_intel.paths import silver_dir
from fpl_intel.sim import montecarlo
from fpl_intel.transform.gold import provenance
from fpl_intel.transform.gold.runs import GoldError, RunContext

log = logging.getLogger("fpl_intel.models")

MODEL_VERSIONS = {
    "team_strength": ts.MODEL_VERSION,
    "player_points": player_points.MODEL_VERSION,
    "sim": montecarlo.MODEL_VERSION,
}

SILVER_TABLES = (
    "teams",
    "team_gw",
    "fixtures",
    "players",
    "player_gw",
    "prices_daily",
    "gameweeks",
)
BOOTSTRAP_FILE = "bootstrap-static.json"


def load_silver(tables: tuple[str, ...] = SILVER_TABLES) -> dict[str, pl.DataFrame]:
    """The silver tables the model reads (read-only); a missing table raises `GoldError`."""
    out: dict[str, pl.DataFrame] = {}
    for name in tables:
        path = silver_dir() / f"{name}.parquet"
        if not path.is_file():
            raise GoldError(f"silver {name} not found: {path} (run `make build` first)")
        out[name] = pl.read_parquet(path)
    return out


def silver_bootstrap_path(teams: pl.DataFrame, source: str = "fpl") -> Path:
    """The stored `bootstrap-static.json` silver was built from (`teams.bronze_run_ts`)."""
    stamps = teams["bronze_run_ts"].drop_nulls().unique().to_list()
    if len(stamps) != 1:
        raise GoldError(f"silver teams must name one bootstrap run, got bronze_run_ts {stamps}")
    run_ts = str(stamps[0])
    for run in list_runs(source):
        if run.run_ts == run_ts and BOOTSTRAP_FILE in run.files:
            path = run.path / BOOTSTRAP_FILE
            if path.is_file():
                return path
    raise GoldError(f"bronze has no {BOOTSTRAP_FILE} for run {run_ts} (silver teams source)")


def check_rules(silver: dict[str, pl.DataFrame], as_of_gw: int, params, rules) -> int:
    """Both scoring checks; raises `ScoringMismatch` / `GoldError`. Returns matches checked."""
    check_game_config(bootstrap_scoring(silver_bootstrap_path(silver["teams"])), rules)
    scoring = load_scoring(rules, params)
    history = silver["player_gw"].filter(pl.col("gw") <= as_of_gw)
    return check_history(history, silver["players"], scoring)


def unprojected_players(
    players: pl.DataFrame, projections: pl.DataFrame, snapshot: pl.DataFrame
) -> dict[str, list[int]]:
    """Silver players with no projection row, by reason.

    - `not_in_snapshot`: absent from the availability snapshot (added to FPL after it);
    - `no_fixture`: their snapshot club has no fixture in the horizon (blank GWs);
    - `other`: anything else (should be empty).
    """
    ids = players.select(pl.col("player_id").cast(pl.Int32))
    projected = projections.select("player_id").unique()
    missing = ids.join(projected, on="player_id", how="anti")
    in_snap = snapshot.select(pl.col("player_id").cast(pl.Int32), pl.col("team_id").cast(pl.Int32))
    clubs_with_fixture = projections.select(pl.col("club_id").alias("team_id")).unique()
    not_in_snap = missing.join(in_snap, on="player_id", how="anti")
    no_fixture = missing.join(in_snap, on="player_id", how="inner").join(
        clubs_with_fixture, on="team_id", how="anti"
    )
    explained = pl.concat([not_in_snap["player_id"], no_fixture["player_id"]])
    other = missing.filter(~pl.col("player_id").is_in(explained.implode()))
    return {
        "not_in_snapshot": sorted(not_in_snap["player_id"].to_list()),
        "no_fixture": sorted(no_fixture["player_id"].to_list()),
        "other": sorted(other["player_id"].to_list()),
    }


def project(run: RunContext) -> None:
    """Project every player for the run's horizon and write the three projection tables."""
    if run.kind != "projection":
        raise GoldError(f"project runs in a projection run, not a {run.kind} run")
    params, rules = provenance.load_params(), provenance.load_rules()
    silver = load_silver()
    checked = check_rules(silver, run.as_of_gw, params, rules)
    log.info("scoring rules match the bootstrap and %d finished player-matches", checked)

    res = player_points.projections(
        silver, run.as_of_gw, run.gw_from, run.gw_to, params=params, rules=rules
    )
    run.set_availability(res.availability.snapshot_date, res.availability.note)

    gaps = unprojected_players(silver["players"], res.frame, res.availability.players)
    n_projected = res.frame["player_id"].n_unique()
    log.info(
        "projected %d of %d silver players (GW%d-%d, availability %s%s); without rows: "
        "%d not in the availability snapshot %s, %d with no fixture in the horizon %s, "
        "%d other %s",
        n_projected,
        silver["players"].height,
        run.gw_from,
        run.gw_to,
        res.availability.snapshot_date,
        f", {res.availability.note}" if res.availability.note else "",
        len(gaps["not_in_snapshot"]),
        gaps["not_in_snapshot"][:10],
        len(gaps["no_fixture"]),
        gaps["no_fixture"][:10],
        len(gaps["other"]),
        gaps["other"][:10],
    )
    run.write("team_strength", res.strength)
    run.write("fixture_rates", res.fixture_rates)
    run.write("projections", res.frame)
