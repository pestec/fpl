"""`sim_squad(run)` in a decision run linked to a projection run (synthetic silver and gold)."""

from __future__ import annotations

import logging
from datetime import timedelta

import numpy as np
import polars as pl
import pytest

from fpl_intel import paths
from fpl_intel.sim import pipeline
from fpl_intel.sim.summary import captain_multiplier, summarise
from fpl_intel.transform.gold import (
    GoldError,
    cli,
    provenance,
    read_gold,
    read_runs,
    registry,
    start_run,
)
from tests.sim.conftest import proj_row, projections, rates
from tests.sim.test_pipeline import VERSIONS, write_silver_goals
from tests.transform.gold.conftest import NOW, team_strength_frame, write_silver_stub

TEAM = 42
N_SIMS = 400
CLUBS = (1, 2, 3, 4, 5, 6)
# GW13 one game each; GW14 clubs 1 and 5 play twice; GW15 clubs 3 and 6 blank
FIXTURES = [
    (100, 13, 1, 2, 1.6, 1.1),
    (101, 13, 3, 4, 1.3, 1.2),
    (102, 13, 5, 6, 1.4, 1.0),
    (110, 14, 1, 3, 1.5, 1.2),
    (111, 14, 2, 4, 1.3, 1.3),
    (112, 14, 5, 6, 1.2, 1.1),
    (113, 14, 5, 1, 1.1, 1.4),
    (120, 15, 1, 4, 1.7, 0.9),
    (121, 15, 2, 5, 1.2, 1.2),
]
# squad: (player_id, position, club, xpts per fixture, p_available, p60, p1_59)
SQUAD = [
    (1, "GKP", 1, 4.0, 1.0, 1.0, 0.0),
    (2, "GKP", 2, 3.0, 0.9, 1.0, 0.0),
    (3, "DEF", 1, 4.5, 1.0, 0.9, 0.05),
    (4, "DEF", 3, 4.0, 0.8, 0.8, 0.1),
    (5, "DEF", 4, 3.8, 1.0, 0.85, 0.1),
    (6, "DEF", 5, 3.2, 1.0, 0.6, 0.3),
    (7, "DEF", 6, 2.5, 0.5, 0.5, 0.3),
    (8, "MID", 1, 6.0, 1.0, 0.9, 0.08),
    (9, "MID", 2, 5.0, 0.75, 0.8, 0.15),
    (10, "MID", 3, 4.8, 1.0, 0.7, 0.2),
    (11, "MID", 5, 4.0, 1.0, 0.6, 0.3),
    (12, "MID", 6, 2.0, 0.6, 0.4, 0.4),
    (13, "FWD", 2, 5.5, 1.0, 0.9, 0.08),
    (14, "FWD", 4, 4.2, 0.9, 0.7, 0.2),
    (15, "FWD", 6, 2.2, 0.0, 0.0, 0.0),  # injured: no sim, always autosubbed
]
OTHERS = (101, 102, 103)  # projected players outside the squad


def synthetic_inputs() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    rows = []
    people = [*SQUAD, *((p, "MID", 1 + p % 6, 3.0, 1.0, 0.9, 0.05) for p in OTHERS)]
    for pid, pos, club, xpts, p_av, p60, p1_59 in people:
        for fid, gw, home, away, *_ in FIXTURES:
            if club not in (home, away):
                continue
            rows.append(
                proj_row(
                    pid,
                    fid,
                    gw,
                    club,
                    position=pos,
                    p_available=p_av,
                    p60=p60,
                    p1_59=p1_59,
                    xmins=p_av * (p60 * 85 + p1_59 * 30),
                    xg_share=0.15 if pos in ("MID", "FWD") else 0.04,
                    xa_share=0.1,
                    saves_per90=3.0 if pos == "GKP" else 0.0,
                    bonus_per90=0.4,
                    dc_prob=0.3 if pos == "DEF" else 0.1,
                    yellow_prob=0.1,
                    yellow_cards_season=4,
                    xpts=xpts,
                )
            )
    return team_strength_frame(clubs=CLUBS), rates(FIXTURES), projections(rows)


def write_entry_squad(team_id: int = TEAM) -> None:
    n = len(SQUAD)
    pl.DataFrame(
        {
            "team_id": pl.Series([team_id] * n, dtype=pl.Int32),
            "gw": pl.Series([12] * n, dtype=pl.Int32),
            "player_id": pl.Series([s[0] for s in SQUAD], dtype=pl.Int32),
            "position": [s[1] for s in SQUAD],
            "club_id": pl.Series([s[2] for s in SQUAD], dtype=pl.Int32),
        }
    ).write_parquet(paths.silver_dir() / "entry_squad.parquet")


@pytest.fixture
def env(data_dir):
    write_silver_stub()
    write_silver_goals()
    write_entry_squad()
    return data_dir


def synthetic_project(run) -> None:
    strength, fx, proj = synthetic_inputs()
    run.write("team_strength", strength)
    run.write("fixture_rates", fx)
    run.write("projections", proj)


def projection_run(now=NOW, n_sims=N_SIMS):
    run = start_run("projection", 13, 12, model_versions=VERSIONS, n_sims=n_sims, seed=13, now=now)
    with run:
        synthetic_project(run)
        pipeline.sim_players(run)
    return run


def decision_run(proj, now=NOW, n_sims=N_SIMS, seed=13):
    run = start_run(
        "decision",
        13,
        12,
        team_id=TEAM,
        projection_run_id=proj.run_id,
        model_versions=pipeline.MODEL_VERSIONS,
        n_sims=n_sims,
        seed=seed,
        now=now,
    )
    with run:
        result = pipeline.sim_squad(run)
    return run, result


def test_sim_squad_writes_hold_rows_and_squad_hist(env) -> None:
    proj = projection_run()
    run, _ = decision_run(proj)
    assert run.status == "complete"
    sq = read_gold("sim_squad", run_id=run.run_id)
    gws = list(range(run.gw_from, run.gw_to + 1))
    singles = sq.filter(pl.col("gw_from") == pl.col("gw_to")).sort("gw_from")
    assert singles["gw_from"].to_list() == gws
    assert sq.filter(pl.col("gw_from") != pl.col("gw_to")).rows() and sq.height == len(gws) + 1
    assert set(sq["plan_id"]) == {"hold"} and set(sq["team_id"]) == {TEAM}
    assert sq["delta_vs_hold_mean"].null_count() == sq.height
    assert sq["beats_hold_pct"].null_count() == sq["worse_than_hold_pct"].null_count() == sq.height
    assert set(sq["hit_cost"]) == {0}
    assert (sq["net_after_hits_mean"] == sq["xi_mean"]).all()
    assert set(sq["model_version"]) == {pipeline.MODEL_VERSIONS["sim"]}
    assert (sq["run_id"] == run.run_id).all() and (sq["inputs_hash"] == run.inputs_hash).all()
    horizon = sq.filter(pl.col("gw_from") != pl.col("gw_to"))["xi_mean"][0]
    assert horizon == pytest.approx(singles["xi_mean"].sum())
    gw13 = singles["xi_mean"][0]
    assert 30 < gw13 < 90  # 11 starters + captain of a synthetic squad
    assert singles["xi_mean"][-1] == 0.0  # GW18: no fixtures projected

    hist = read_gold("sim_hist", run_id=run.run_id)
    assert set(hist["subject_type"]) == {"squad"} and set(hist["basis"]) == {"xi"}
    assert set(hist["subject_id"]) == {f"{TEAM}:hold"}
    totals = hist.group_by("gw_from", "gw_to").agg(pl.col("count").sum())
    assert totals.height == sq.height and set(totals["count"]) == {N_SIMS}
    # the decision run is linked to its projection run, and read_gold finds it by team
    row = read_runs().filter(pl.col("run_id") == run.run_id).row(0, named=True)
    assert (row["run_kind"], row["team_id"], row["projection_run_id"]) == (
        "decision",
        TEAM,
        proj.run_id,
    )
    assert read_gold("sim_squad", team_id=TEAM).equals(sq)


def test_squad_draws_equal_the_projection_runs_player_draws(env) -> None:
    proj = projection_run()
    ids = [s[0] for s in SQUAD]
    sims, _ = pipeline.squad_player_sims(proj.run_id, ids, proj.gw_from, proj.gw_to, N_SIMS, 13)
    assert sorted(s.player_id for s in sims) == [p for p in ids if p != 15]  # 15: p_available 0
    assert all(s.bonus.sum() > 0 for s in sims)  # the means compared below include the bonus
    mine, mine_hist = summarise(
        sims,
        proj.gw_from,
        proj.gw_to,
        N_SIMS,
        10,
        2,
        captain_mult=captain_multiplier(provenance.load_rules()),
    )
    theirs = read_gold("sim_player", run_id=proj.run_id).filter(pl.col("player_id").is_in(ids))
    drop = ["run_id", "inputs_hash"]
    key = ["player_id", "gw_from", "gw_to"]
    assert theirs.drop(drop).sort(key).equals(mine.sort(key))
    hist = read_gold("sim_hist", run_id=proj.run_id).filter(
        pl.col("subject_id").is_in([str(p) for p in ids])
    )
    hkey = ["subject_id", "basis", "gw_from", "gw_to", "bin"]
    assert hist.drop(drop).sort(hkey).equals(mine_hist.sort(hkey))


def test_sim_squad_is_deterministic(env) -> None:
    proj = projection_run()
    a, ra = decision_run(proj)
    b, rb = decision_run(proj, now=NOW + timedelta(seconds=1))
    drop = ["run_id", "inputs_hash"]
    for table in ("sim_squad", "sim_hist"):
        assert (
            read_gold(table, run_id=a.run_id)
            .drop(drop)
            .equals(read_gold(table, run_id=b.run_id).drop(drop))
        )
    for ga, gb in zip(ra.gws, rb.gws, strict=True):
        assert np.array_equal(ga.points, gb.points)
        assert np.array_equal(ga.bonus, gb.bonus)


def test_lineup_autosubs_and_armband_in_the_run(env) -> None:
    proj = projection_run()
    _, result = decision_run(proj)
    gw13 = result.gws[0]
    lu = gw13.lineup
    xi = set(gw13.ids(lu.xi))
    # injured FWD 15 (p_available 0, xpts 2.2) is outscored and benched
    assert 15 not in xi and len(xi) == 11
    assert (gw13.player_ids[lu.captain], gw13.player_ids[lu.vice]) == (8, 13)
    # autosubs can only add points from players who played; some sims must use them
    gain = gw13.points - gw13.points_no_autosubs
    assert (gain != 0).any()
    # GW14 double: club 1 and 5 players' xpts are summed over two fixtures
    gw14 = result.gws[1]
    assert gw14.xpts[gw14.player_ids.index(8)] == pytest.approx(12.0)
    assert gw14.player_ids[gw14.lineup.captain] == 8


def test_decision_run_must_match_the_projection_runs_sims(env) -> None:
    proj = projection_run()
    with pytest.raises(GoldError, match="n_sims/seed"):
        decision_run(proj, n_sims=N_SIMS + 1)
    assert read_runs().filter(pl.col("run_kind") == "decision")["status"].to_list() == ["failed"]


def test_missing_squad_fails_loudly(env) -> None:
    proj = projection_run()
    write_entry_squad(team_id=7)
    with pytest.raises(GoldError, match="team 42"):
        decision_run(proj)


def test_projection_run_without_sims_is_refused(env) -> None:
    run = start_run("projection", 13, 12, model_versions=VERSIONS, n_sims=0, seed=13, now=NOW)
    with run:
        synthetic_project(run)
    with pytest.raises(GoldError, match="no sims"):
        decision_run(run, n_sims=0)


@pytest.fixture
def synthetic_project_step():
    registry.register("project", synthetic_project, VERSIONS)
    # the analysis step needs the full silver (tests/analysis/test_pipeline.py covers it)
    registry.register("analysis", lambda run: None, {"analysis": "stub"})
    yield
    registry.unregister("project")
    registry.unregister("analysis")


def test_make_sim_end_to_end(env, synthetic_project_step, caplog) -> None:
    """`make sim --gw 13 --team 42`: projection run with sims, then the linked decision run."""
    with caplog.at_level(logging.INFO, logger="fpl_intel.sim"):
        assert cli.main(["sim", "--gw", "13", "--team", str(TEAM)]) == 0
    runs = read_runs()
    assert runs["status"].to_list() == ["complete", "complete"]
    proj = runs.filter(pl.col("run_kind") == "projection").row(0, named=True)
    dec = runs.filter(pl.col("run_kind") == "decision").row(0, named=True)
    assert dec["projection_run_id"] == proj["run_id"] and dec["team_id"] == TEAM
    n = proj["n_sims"]
    assert n == dec["n_sims"] == paths.load_team_config()["sim"]["n_sims"]
    sq = read_gold("sim_squad", run_id=dec["run_id"])
    assert sq.height == dec["gw_to"] - dec["gw_from"] + 2
    hist = read_gold("sim_hist", team_id=TEAM)
    assert set(hist.group_by("gw_from", "gw_to").agg(pl.col("count").sum())["count"]) == {n}
    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "GW13 XI" in messages and "without" in messages
