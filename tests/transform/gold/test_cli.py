"""`make project` / `make sim` entry points and the step registry."""

from __future__ import annotations

import polars as pl
import pytest

from fpl_intel.transform.gold import GoldError, cli, read_gold, read_runs, registry
from tests.transform.gold.conftest import projections_frame, team_strength_frame

STEPS = ("project", "sim_players", "analysis", "sim_squad")


@pytest.fixture(autouse=True)
def _clean_registry():
    yield
    for step in STEPS:
        registry.unregister(step)


def register_all(log: list | None = None) -> None:
    log = log if log is not None else []

    def project(run) -> None:
        log.append(("project", run.run_id, run.n_sims))
        run.write("projections", projections_frame())

    def sim_players(run) -> None:
        log.append(("sim_players", run.run_id, run.n_sims))

    def sim_squad(run) -> None:
        log.append(("sim_squad", run.run_id, run.team_id, run.projection_run_id))

    registry.register("project", project, {"player_points": "p-1"})
    registry.register("sim_players", sim_players, {"sim": "s-1"})
    registry.register("sim_squad", sim_squad, {"sim": "s-2"})

    def analysis(run) -> None:
        log.append(("analysis", run.run_id))

    registry.register("analysis", analysis, {"analysis": "a-1"})


def test_registry_targets_are_the_contract_steps() -> None:
    assert registry.STEP_TARGETS == {
        "project": ("fpl_intel.models.pipeline", "project"),
        "sim_players": ("fpl_intel.sim.pipeline", "sim_players"),
        "analysis": ("fpl_intel.analysis.pipeline", "analysis"),
        "sim_squad": ("fpl_intel.sim.pipeline", "sim_squad"),
    }


@pytest.fixture
def no_project_module(monkeypatch):
    """`fpl_intel.models.pipeline` exists since T2d: point `project` at a module that does not."""
    monkeypatch.setitem(registry.STEP_TARGETS, "project", ("fpl_intel.models.not_a_module", "x"))


@pytest.mark.parametrize("command", ["project", "sim"])
def test_stub_exits_nonzero_with_message_and_writes_nothing(
    command, silver_stub, capsys, no_project_module
) -> None:
    assert cli.main([command]) == 2
    err = capsys.readouterr().err
    assert f"make {command}: not implemented yet - phase 2 (T2/T4)" in err
    assert read_runs().height == 0


def test_sim_with_only_some_steps_writes_nothing(silver_stub, capsys, monkeypatch) -> None:
    registry.register("project", lambda run: None, {})
    # fpl_intel.sim.pipeline exists since T4a: point one step at a module that does not
    monkeypatch.setitem(registry.STEP_TARGETS, "sim_squad", ("fpl_intel.sim.not_a_module", "x"))
    assert cli.main(["sim"]) == 2
    assert "not implemented yet" in capsys.readouterr().err
    assert read_runs().height == 0


def test_stub_message_without_silver(data_dir, capsys, no_project_module) -> None:
    assert cli.main(["project"]) == 2
    assert "not implemented yet - phase 2" in capsys.readouterr().err


def test_project_is_one_projection_run_without_sims(silver_stub) -> None:
    def project(run) -> None:
        run.write("team_strength", team_strength_frame())

    registry.register("project", project, {"team_strength": "t-1"})
    assert cli.main(["project"]) == 0  # default next GW from silver
    runs = read_runs()
    assert runs.height == 1
    row = runs.row(0, named=True)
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


def test_sim_makes_a_projection_run_with_sims_then_one_decision_run_per_team(silver_stub) -> None:
    log: list = []
    register_all(log)
    assert cli.main(["sim", "--team", "42,43"]) == 0
    runs = read_runs()
    proj = runs.filter(pl.col("run_kind") == "projection").row(0, named=True)
    dec = runs.filter(pl.col("run_kind") == "decision").sort("team_id")
    assert runs.height == 3 and (runs["status"] == "complete").all()
    assert proj["n_sims"] == 5000 and proj["team_id"] is None
    assert dec["team_id"].to_list() == [42, 43]
    assert set(dec["projection_run_id"]) == {proj["run_id"]}
    assert set(dec["n_sims"]) == {5000}
    assert [e[0] for e in log] == [
        "project",
        "sim_players",
        "analysis",
        "sim_squad",
        "sim_squad",
    ]
    assert log[0][1] == log[1][1] == log[2][1] == proj["run_id"]
    assert log[0][2] == 5000
    assert [e[2:] for e in log[3:]] == [(42, proj["run_id"]), (43, proj["run_id"])]
    # model versions of the steps that ran in each run are recorded
    assert '"player_points":"p-1"' in proj["model_versions"]
    assert '"sim":"s-1"' in proj["model_versions"]
    assert '"sim":"s-2"' in dec["model_versions"][0]


def test_sim_default_team_from_config(silver_stub, monkeypatch) -> None:
    monkeypatch.delenv("FPL_TEAM_ID", raising=False)
    register_all()
    assert cli.main(["sim"]) == 0
    dec = read_runs().filter(pl.col("run_kind") == "decision")
    assert dec["team_id"].to_list() == [312597]


def test_sim_gw_option_sets_both_run_kinds(silver_stub) -> None:
    register_all()
    assert cli.main(["sim", "--gw", "20", "--team", "7"]) == 0
    assert set(read_runs()["target_gw"]) == {20}


def test_sim_continues_with_other_teams_when_one_decision_run_fails(silver_stub) -> None:
    register_all()

    def sim_squad(run) -> None:
        if run.team_id == 42:
            raise RuntimeError("bad squad")

    registry.register("sim_squad", sim_squad, {"sim": "s-2"})
    assert cli.main(["sim", "--team", "42,43"]) == 1
    dec = read_runs().filter(pl.col("run_kind") == "decision").sort("team_id")
    assert dec["status"].to_list() == ["failed", "complete"]


def test_failing_projection_stage_of_sim_starts_no_decision_runs(silver_stub) -> None:
    register_all()

    def sim_players(run) -> None:
        raise RuntimeError("sim blew up")

    registry.register("sim_players", sim_players, {})
    with pytest.raises(RuntimeError):
        cli.main(["sim", "--team", "42"])
    assert read_runs()["run_kind"].to_list() == ["projection"]
    assert read_runs()["status"].to_list() == ["failed"]


def test_sim_rejects_bad_team(silver_stub) -> None:
    register_all()
    assert cli.main(["sim", "--team", "abc"]) == 1
    assert read_runs().height == 0


def test_cli_errors_are_goldrrors_not_tracebacks(data_dir) -> None:
    register_all()
    assert cli.main(["project"]) == 1  # no silver: GoldError turned into exit 1
    with pytest.raises(GoldError):
        cli.next_gw()


def test_registry_rejects_unknown_step() -> None:
    with pytest.raises(KeyError):
        registry.register("nope", lambda run: None)
    with pytest.raises(KeyError):
        registry.register("sim", lambda run: None)  # split into sim_players / sim_squad
