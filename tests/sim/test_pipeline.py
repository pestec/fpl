"""`sim_players(run)` inside a projection run: reads the run's staged tables, writes gold."""

from __future__ import annotations

import shutil

import polars as pl
import pytest
import yaml

from fpl_intel import paths
from fpl_intel.sim import pipeline
from fpl_intel.transform.gold import GoldError, read_gold, start_run
from fpl_intel.transform.gold import registry as gold_registry
from tests.sim.conftest import SCORING, proj_row, projections, rates
from tests.transform.gold.conftest import NOW, team_strength_frame, write_silver_stub

N_SIMS = 300
VERSIONS = {"team_strength": "t-test", "player_points": "p-test", **pipeline.MODEL_VERSIONS}


@pytest.fixture
def config_with_scoring(tmp_path, monkeypatch):
    """A copy of config/ whose rules.yaml has the test scoring table (rules has none yet)."""
    cfg = tmp_path / "config"
    shutil.copytree(paths.CONFIG_DIR, cfg)
    rules = yaml.safe_load((cfg / "rules.yaml").read_text(encoding="utf-8"))
    rules["scoring"] = SCORING
    (cfg / "rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    monkeypatch.setattr(paths, "CONFIG_DIR", cfg)
    return cfg


def write_silver_goals(assists_per_gw: int = 3, goals_per_gw: int = 4) -> None:
    """Silver `player_gw` / `team_gw` for GW1-12: the measured assist rate is assists / goals."""
    gws = list(range(1, 13))
    pl.DataFrame(
        {
            "gw": pl.Series(gws, dtype=pl.Int32),
            "fixture_finished": [True] * len(gws),
            "assists": pl.Series([assists_per_gw] * len(gws), dtype=pl.Int32),
        }
    ).write_parquet(paths.silver_dir() / "player_gw.parquet")
    pl.DataFrame(
        {
            "gw": pl.Series(gws, dtype=pl.Int32),
            "goals_for": pl.Series([goals_per_gw] * len(gws), dtype=pl.Int32),
        }
    ).write_parquet(paths.silver_dir() / "team_gw.parquet")


@pytest.fixture
def gold_env(data_dir, config_with_scoring):
    write_silver_stub()
    write_silver_goals()
    return data_dir


FIXTURES = [
    (100, 13, 1, 2, 1.6, 1.1),
    (110, 14, 3, 1, 1.2, 1.4),
    (111, 14, 2, 3, 1.3, 1.2),
    (120, 15, 1, 3, 1.5, 1.0),
]


def inputs(players=(1, 2, 3, 4)) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    fx = rates(FIXTURES)
    club_of = {p: (p % 3) + 1 for p in players}
    rows = []
    for p in players:
        club = club_of[p]
        for fid, gw, home, away, *_ in FIXTURES:
            if club in (home, away):
                rows.append(
                    proj_row(
                        p,
                        fid,
                        gw,
                        club,
                        xg_share=0.1,
                        xa_share=0.08,
                        bonus_per90=0.3,
                        dc_prob=0.25,
                        yellow_prob=0.12,
                        yellow_cards_season=4,
                    )
                )
    return team_strength_frame(clubs=(1, 2, 3)), fx, projections(rows)


def project_run(players=(1, 2, 3, 4), n_sims=N_SIMS, now=NOW, sim=True):
    strength, fx, proj = inputs(players)
    run = start_run("projection", 13, 12, model_versions=VERSIONS, n_sims=n_sims, seed=13, now=now)
    with run:
        run.write("team_strength", strength)
        run.write("fixture_rates", fx)
        run.write("projections", proj)
        if sim:
            pipeline.sim_players(run)
    return run


def test_sim_players_writes_sim_player_and_hist(gold_env) -> None:
    run = project_run()
    assert run.status == "complete"
    sp = read_gold("sim_player", run_id=run.run_id)
    sh = read_gold("sim_hist", run_id=run.run_id)
    assert set(sp["player_id"]) == {1, 2, 3, 4}
    assert set(sp["n_sims"]) == {N_SIMS}
    assert set(sp["model_version"]) == {pipeline.MODEL_VERSIONS["sim"]}
    assert (sp["run_id"] == run.run_id).all() and (sp["inputs_hash"] == run.inputs_hash).all()
    horizon = sp.filter(pl.col("gw_from") == run.gw_from, pl.col("gw_to") == run.gw_to)
    assert horizon.height == 4
    # club 2 (players 1, 4) blanks in GW15; club 3 (player 2) has a double in GW14
    single = sp.filter(pl.col("gw_from") == pl.col("gw_to"))
    assert single.filter(pl.col("player_id") == 1)["gw_from"].to_list() == [13, 14]
    assert single.filter(pl.col("player_id") == 2)["gw_from"].to_list() == [14, 15]
    p2 = single.filter(pl.col("player_id") == 2).sort("gw_from")["mean"].to_list()
    assert p2[0] > 1.5 * p2[1]  # two fixtures' worth of points
    totals = sh.group_by("subject_id", "basis", "gw_from", "gw_to").agg(pl.col("count").sum())
    assert (totals["count"] == N_SIMS).all()
    assert set(sh["subject_type"]) == {"player"}


def test_same_seed_gives_identical_tables_and_added_players_change_nothing(gold_env) -> None:
    from datetime import timedelta

    a = project_run()
    b = project_run(now=NOW + timedelta(seconds=1))
    c = project_run(players=(1, 2, 3, 4, 5, 6, 7), now=NOW + timedelta(seconds=2))
    drop = ["run_id", "inputs_hash"]
    for table in ("sim_player", "sim_hist"):
        fa = read_gold(table, run_id=a.run_id).drop(drop)
        fb = read_gold(table, run_id=b.run_id).drop(drop)
        fc = read_gold(table, run_id=c.run_id).drop(drop)
        assert fa.equals(fb)
        key = "player_id" if table == "sim_player" else "subject_id"
        keep = [1, 2, 3, 4] if table == "sim_player" else ["1", "2", "3", "4"]
        assert fc.filter(pl.col(key).is_in(keep)).equals(fa)


def test_sim_players_needs_the_projection_tables_first(gold_env) -> None:
    run = start_run("projection", 13, 12, model_versions=VERSIONS, n_sims=10, now=NOW)
    with pytest.raises(GoldError, match="projections"), run:
        pipeline.sim_players(run)
    assert run.status == "failed"


def test_sim_players_refuses_a_run_without_sims(gold_env) -> None:
    run = start_run("projection", 13, 12, n_sims=0, now=NOW)
    with pytest.raises(GoldError, match="n_sims"), run:
        pipeline.sim_players(run)


def test_rules_without_scoring_fail_loudly(data_dir, monkeypatch) -> None:
    real = pipeline.provenance.load_rules
    monkeypatch.setattr(
        pipeline.provenance,
        "load_rules",
        lambda *a, **k: {key: v for key, v in real(*a, **k).items() if key != "scoring"},
    )
    write_silver_stub()
    write_silver_goals()
    strength, fx, proj = inputs()
    run = start_run("projection", 13, 12, model_versions=VERSIONS, n_sims=10, now=NOW)
    with pytest.raises(KeyError, match="scoring"), run:
        run.write("team_strength", strength)
        run.write("fixture_rates", fx)
        run.write("projections", proj)
        pipeline.sim_players(run)


def test_sim_squad_is_t4b() -> None:
    with pytest.raises(NotImplementedError, match="T4b"):
        pipeline.sim_squad(None)


def test_registry_resolves_the_sim_steps() -> None:
    step = gold_registry.resolve("sim_players")
    assert step is not None and step.fn is pipeline.sim_players
    assert step.model_versions == pipeline.MODEL_VERSIONS


def test_assist_rate_is_measured_from_silver_with_the_projection_function(gold_env) -> None:
    from datetime import timedelta

    assert pipeline.silver_assist_rate(12) == pytest.approx(3 / 4)
    with_assists = project_run()
    write_silver_goals(assists_per_gw=0)
    assert pipeline.silver_assist_rate(12) == 0.0
    without = project_run(now=NOW + timedelta(seconds=1))
    key = ["player_id", "gw_from", "gw_to"]
    a = read_gold("sim_player", run_id=with_assists.run_id).sort(key)
    b = read_gold("sim_player", run_id=without.run_id).sort(key)
    # same keyed streams; a zero rate only removes assist points, pathwise
    assert (b["mean"] <= a["mean"]).all() and (b["mean"] < a["mean"]).any()


def test_missing_silver_goals_fail_loudly(data_dir, config_with_scoring) -> None:
    write_silver_stub()
    with pytest.raises(GoldError, match="player_gw"):
        pipeline.silver_assist_rate(12)
