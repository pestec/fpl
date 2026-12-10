"""The `analysis` projection-run step on the recorded fixtures: all three tables validate."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.analysis import pipeline
from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import build_silver
from fpl_intel.transform.gold import GoldError, read_gold, start_run
from fpl_intel.transform.gold import registry as gold_registry
from tests.sim.conftest import proj_row, projections

VERSIONS = {"team_strength": "t", "player_points": "p", **pipeline.MODEL_VERSIONS}


def project_run(as_of: int, kind: str = "projection"):
    silver = pl.read_parquet(silver_dir() / "players.parquet")
    fx = pl.read_parquet(silver_dir() / "fixtures.parquet").filter(pl.col("gw") == as_of + 1)
    club_fx = {}
    for r in fx.iter_rows(named=True):
        club_fx.setdefault(r["team_h"], r["fixture_id"])
        club_fx.setdefault(r["team_a"], r["fixture_id"])
    rows = [
        proj_row(p["player_id"], club_fx[p["team_id"]], as_of + 1, p["team_id"], yellow_prob=0.1)
        for p in silver.iter_rows(named=True)
        if p["team_id"] in club_fx
    ]
    run = start_run("projection", as_of + 1, as_of, model_versions=VERSIONS, n_sims=0)
    with run:
        run.write("projections", projections(rows))
        pipeline.analysis(run)
    return run, silver


def test_step_is_registered() -> None:
    step = gold_registry.resolve("analysis")
    assert step is not None and step.fn is pipeline.analysis
    assert step.model_versions == {"analysis": pipeline.MODEL_VERSION}


def test_writes_all_three_tables_on_recorded_fixtures(bronze) -> None:
    build_silver()
    run, players = project_run(13)
    assert run.status == "complete"
    for table in ("template", "card_risk", "price_watch"):
        df = read_gold(table, run_id=run.run_id)
        assert (df["run_id"] == run.run_id).all()
        assert set(df["model_version"]) == {pipeline.MODEL_VERSION}
        assert (df["inputs_hash"] == run.inputs_hash).all()
    cards = read_gold("card_risk", run_id=run.run_id)
    prices = read_gold("price_watch", run_id=run.run_id)
    assert cards.height == prices.height == players.height
    assert sorted(prices["rank_rise"]) == list(range(1, players.height + 1))
    tpl = read_gold("template", run_id=run.run_id)
    assert set(tpl["n_entries"]) == {3} and tpl["eo"].max() > 0


def test_any_as_of_gw_runs(bronze) -> None:
    build_silver()
    run, _ = project_run(12)  # top-100 picks exist only for GW13: template is empty, not an error
    assert run.status == "complete"
    assert read_gold("template", run_id=run.run_id).height == 0
    assert read_gold("card_risk", run_id=run.run_id).height > 0


def test_total_players_comes_from_silver(bronze) -> None:
    build_silver()
    gws = pl.read_parquet(silver_dir() / "gameweeks.parquet")
    assert gws["total_players"].n_unique() == 1 and gws["total_players"].null_count() == 0
    assert pipeline.total_players() == gws["total_players"][0] > 1_000


def test_missing_silver_fails_loudly(bronze) -> None:
    with pytest.raises(GoldError, match="silver"):
        pipeline.read_silver("top100_picks")
