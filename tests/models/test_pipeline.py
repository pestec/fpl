"""`project(run)`: silver (built offline from the recorded bronze) -> three gold tables.

Silver is built once per module from the recorded fixtures (`tests/fixtures/fpl/api`) and copied
into each test's temp `FPL_DATA_DIR`, so the bootstrap check reads a real stored
`bootstrap-static.json` through the bronze reader.
"""

from __future__ import annotations

import logging
import shutil
from datetime import date

import polars as pl
import pytest
import yaml

from fpl_intel import paths
from fpl_intel.models import pipeline
from fpl_intel.models.scoring import ScoringMismatch
from fpl_intel.transform.build import build_silver
from fpl_intel.transform.gold import GoldError, cli, read_gold, read_runs, registry, start_run
from fpl_intel.transform.gold.runs import gold_dir
from tests.conftest import bronze_from_fixtures

TARGET_GW = 13


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("recorded")
    with pytest.MonkeyPatch.context() as mp:
        bronze_from_fixtures(root, mp)
        build_silver()
    return root


@pytest.fixture
def data(built, tmp_path, monkeypatch):
    root = tmp_path / "data"
    shutil.copytree(built, root)
    monkeypatch.setenv("FPL_DATA_DIR", str(root))
    return root


@pytest.fixture
def rules_edit(tmp_path, monkeypatch):
    """Copy config/ to a temp dir, apply `edit(rules)` to its rules.yaml, point CONFIG_DIR at it."""

    def apply(edit) -> None:
        cfg = tmp_path / "config"
        shutil.copytree(paths.CONFIG_DIR, cfg)
        rules = yaml.safe_load((cfg / "rules.yaml").read_text(encoding="utf-8"))
        edit(rules)
        (cfg / "rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
        monkeypatch.setattr(paths, "CONFIG_DIR", cfg)

    return apply


def run_project(gw: int = TARGET_GW):
    run = start_run(
        "projection", gw, gw - 1, model_versions=pipeline.MODEL_VERSIONS, n_sims=0, seed=13
    )
    with run:
        pipeline.project(run)
    return run


def partitions() -> list[str]:
    return sorted(
        p.parent.parent.name
        for p in gold_dir().glob("*/run_id=*/part.parquet")
        if p.parent.parent.name != "runs"
    )


def test_project_writes_the_three_tables(data, caplog) -> None:
    with caplog.at_level(logging.INFO, logger="fpl_intel.models"):
        run = run_project()
    assert run.status == "complete"
    assert partitions() == ["fixture_rates", "projections", "team_strength"]
    strength = read_gold("team_strength", run_id=run.run_id)
    rates = read_gold("fixture_rates", run_id=run.run_id)
    proj = read_gold("projections", run_id=run.run_id)
    assert strength.height == 20
    assert set(strength["as_of_gw"]) == {TARGET_GW - 1}
    assert rates["gw"].min() == run.gw_from and rates["gw"].max() <= run.gw_to
    assert proj.height > 0 and set(proj["gw"]) <= set(range(run.gw_from, run.gw_to + 1))
    assert set(proj["model_version"]) == {pipeline.MODEL_VERSIONS["player_points"]}
    assert set(strength["model_version"]) == {pipeline.MODEL_VERSIONS["team_strength"]}
    for df in (strength, rates, proj):
        assert (df["run_id"] == run.run_id).all() and (df["inputs_hash"] == run.inputs_hash).all()
    total = proj.select(pl.sum_horizontal(pl.col("^pts_.*$")))
    assert (proj["xpts"] - total.to_series()).abs().max() < 1e-9
    # the log says how many silver players got no rows, and why
    assert any(
        "projected" in r.message and "not in the availability" in r.message for r in caplog.records
    )


def test_availability_is_recorded_on_gold_runs(data) -> None:
    run = run_project()
    row = read_runs().filter(pl.col("run_id") == run.run_id).row(0, named=True)
    assert isinstance(row["availability_snapshot"], date)
    assert row["availability_note"] in (None, "after_deadline")
    prices = pl.read_parquet(paths.silver_dir() / "prices_daily.parquet")
    assert row["availability_snapshot"] in prices["snapshot_date"].to_list()


def test_live_run_uses_params_v2_with_full_bonus(data) -> None:
    """ADR 0002 (P0): a live projection reads the champion params as they stand, version 2 with
    bonus.scale 1; the GW13 scale-0 profile lives only in `reference_check`. Pinned: the next
    params version bump updates this test with its evidence."""
    from fpl_intel.models.config import load_params

    params = load_params()
    assert (str(params["version"]), params["bonus"]["scale"]) == ("2", 1)
    run = run_project()
    row = read_runs().filter(pl.col("run_id") == run.run_id).row(0, named=True)
    assert row["params_version"] == "2"
    proj = read_gold("projections", run_id=run.run_id)
    assert (proj["pts_bonus"] > 0).any()
    played = proj.filter(pl.col("bonus_per90") > 0)
    assert played.height > 0 and (played["pts_bonus"] > 0).any()


def test_model_versions_come_from_the_modules() -> None:
    from fpl_intel.models import player_points
    from fpl_intel.models import team_strength as ts
    from fpl_intel.sim import montecarlo

    assert pipeline.MODEL_VERSIONS == {
        "team_strength": ts.MODEL_VERSION,
        "player_points": player_points.MODEL_VERSION,
        "sim": montecarlo.MODEL_VERSION,
    }
    step = registry.resolve("project")
    assert step is not None and step.fn is pipeline.project
    assert step.model_versions == pipeline.MODEL_VERSIONS


def test_cli_project_runs_end_to_end(data) -> None:
    assert cli.main(["project", "--gw", str(TARGET_GW)]) == 0
    runs = read_runs()
    assert runs.height == 1
    row = runs.row(0, named=True)
    assert (row["status"], row["n_sims"], row["target_gw"]) == ("complete", 0, TARGET_GW)
    assert '"player_points"' in row["model_versions"]
    assert row["availability_snapshot"] is not None


def _bump_assists(rules: dict) -> None:
    rules["scoring"]["assists"] = rules["scoring"]["assists"] + 1


def _drop_a_key(rules: dict) -> None:
    del rules["scoring"]["bps"]


@pytest.mark.parametrize("edit", [_bump_assists, _drop_a_key])
def test_game_config_mismatch_fails_the_run_with_no_partitions(data, rules_edit, edit) -> None:
    rules_edit(edit)
    with pytest.raises(ScoringMismatch, match="game_config"):
        run_project()
    row = read_runs().row(0, named=True)
    assert row["status"] == "failed"
    assert partitions() == []
    assert row["availability_snapshot"] is None  # failed before projecting


def test_history_mismatch_fails_the_run(data, rules_edit) -> None:
    # game_config still matches; a wrong threshold only shows in the rebuilt match history
    rules_edit(lambda r: r["scoring_thresholds"].update(saves_per_point=2))
    with pytest.raises(ScoringMismatch, match="total_points"):
        run_project()
    assert read_runs()["status"].to_list() == ["failed"]
    assert partitions() == []


def test_missing_bootstrap_fails_the_run(data) -> None:
    teams = paths.silver_dir() / "teams.parquet"
    df = pl.read_parquet(teams).with_columns(pl.lit("19990101T000000Z").alias("bronze_run_ts"))
    df.write_parquet(teams)
    with pytest.raises(GoldError, match="bootstrap-static"):
        run_project()
    assert read_runs()["status"].to_list() == ["failed"]


def test_missing_silver_table_fails_loudly(data) -> None:
    (paths.silver_dir() / "prices_daily.parquet").unlink()
    with pytest.raises(GoldError, match="prices_daily"):
        run_project()


def test_project_refuses_a_decision_run() -> None:
    class Fake:
        kind = "decision"

    with pytest.raises(GoldError, match="projection run"):
        pipeline.project(Fake())


def test_unprojected_players_are_classified() -> None:
    i32 = pl.Int32
    players = pl.DataFrame({"player_id": pl.Series([1, 2, 3, 4], dtype=i32)})
    proj = pl.DataFrame(
        {"player_id": pl.Series([1], dtype=i32), "club_id": pl.Series([10], dtype=i32)}
    )
    snap = pl.DataFrame(
        {
            "player_id": pl.Series([1, 2, 4], dtype=i32),
            "team_id": pl.Series([10, 20, 10], dtype=i32),
        }
    )
    out = pipeline.unprojected_players(players, proj, snap)
    assert out == {"not_in_snapshot": [3], "no_fixture": [2], "other": [4]}
