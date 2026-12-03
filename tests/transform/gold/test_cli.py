"""`make project` / `make sim` entry points and the step registry."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.transform.gold import cli, read_gold, read_runs, registry
from tests.transform.gold.conftest import projections_frame, team_strength_frame


@pytest.fixture(autouse=True)
def _clean_registry():
    yield
    registry.unregister("project")
    registry.unregister("sim")


@pytest.mark.parametrize("step", ["project", "sim"])
def test_stub_exits_nonzero_with_message_and_writes_nothing(step, silver_stub, capsys) -> None:
    assert registry.resolve(step) is None
    assert cli.main([step]) != 0
    err = capsys.readouterr().err
    assert f"make {step}: not implemented yet - phase 2 (T2/T4)" in err
    assert read_runs().height == 0


def test_stub_message_without_silver(data_dir, capsys) -> None:
    assert cli.main(["project"]) == 2
    assert "not implemented yet - phase 2" in capsys.readouterr().err


def test_registered_project_step_runs_with_default_next_gw(silver_stub) -> None:
    def project(run) -> None:
        run.write("team_strength", team_strength_frame())

    registry.register("project", project, {"team_strength": "t-1"})
    assert cli.main(["project"]) == 0
    row = read_runs().row(0, named=True)
    assert (row["run_kind"], row["target_gw"], row["as_of_gw"], row["n_sims"]) == (
        "projection",
        13,
        12,
        0,
    )
    assert read_gold("team_strength")["model_version"][0] == "t-1"


def test_gw_option_and_failing_step_marks_run_failed(silver_stub) -> None:
    def project(run) -> None:
        raise RuntimeError("model blew up")

    registry.register("project", project, {})
    with pytest.raises(RuntimeError):
        cli.main(["project", "--gw", "20"])
    row = read_runs().row(0, named=True)
    assert (row["status"], row["target_gw"]) == ("failed", 20)


def test_sim_needs_a_projection_run_then_links_it(silver_stub, capsys) -> None:
    seen = {}

    def project(run) -> None:
        run.write("projections", projections_frame())

    def sim(run) -> None:
        seen["team"], seen["proj"] = run.team_id, run.projection_run_id

    registry.register("project", project, {"player_points": "p-1"})
    registry.register("sim", sim, {"sim": "s-1"})
    assert cli.main(["sim"]) == 1  # no projection yet
    assert "make project" in capsys.readouterr().err
    assert cli.main(["project"]) == 0
    assert cli.main(["sim", "--team", "42"]) == 0
    runs = read_runs()
    assert runs.height == 2
    decision = runs.filter(pl.col("run_kind") == "decision").row(0, named=True)
    assert decision["team_id"] == 42 and decision["n_sims"] == 5000
    assert seen == {"team": 42, "proj": decision["projection_run_id"]}
    assert decision["projection_run_id"] in runs["run_id"].to_list()


def test_registry_rejects_unknown_step() -> None:
    with pytest.raises(KeyError):
        registry.register("nope", lambda run: None)
