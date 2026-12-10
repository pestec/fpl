"""Projection-run step `analysis`: writes gold `template`, `card_risk`, `price_watch`.

Team-agnostic; runs after `project` (it reads the run's staged `projections`) in the projection
run that `make sim` creates. Inputs: silver `top100_picks`, `players`, `fixtures`, `player_gw`
and silver `gameweeks.total_players` (the price-watch owners denominator). Gold reads silver only.
"""

from __future__ import annotations

import polars as pl

from fpl_intel.analysis.cards import card_risk
from fpl_intel.analysis.prices import price_watch
from fpl_intel.analysis.template import template
from fpl_intel.paths import silver_dir
from fpl_intel.sim.pipeline import staged_table
from fpl_intel.transform.gold import provenance
from fpl_intel.transform.gold.runs import GoldError, RunContext

MODEL_VERSION = "analysis-v1"
MODEL_VERSIONS = {"analysis": MODEL_VERSION}


def read_silver(name: str) -> pl.DataFrame:
    path = silver_dir() / f"{name}.parquet"
    if not path.exists():
        raise GoldError(f"silver {name} not found: {path} (run `make build` first)")
    return pl.read_parquet(path)


def total_players() -> int:
    """`total_players` from silver gameweeks (one value, taken from the bootstrap snapshot)."""
    values = read_silver("gameweeks")["total_players"].drop_nulls().unique().to_list()
    if len(values) != 1 or values[0] < 1:
        raise GoldError(f"silver gameweeks total_players must be one positive value: {values!r}")
    return int(values[0])


def analysis(run: RunContext) -> None:
    if run.kind != "projection":
        raise GoldError(f"analysis runs in a projection run, not a {run.kind} run")
    players = read_silver("players")
    run.write("template", template(read_silver("top100_picks"), run.as_of_gw))
    run.write(
        "card_risk",
        card_risk(
            players,
            read_silver("fixtures"),
            staged_table(run, "projections"),
            run.as_of_gw,
            run.target_gw,
            provenance.load_rules(),
            player_gw=read_silver("player_gw"),
        ),
    )
    run.write("price_watch", price_watch(players, total_players()))
