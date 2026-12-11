"""`gold.predictions`: the prediction log (contract docs/contracts/predictions.md v0.1). Offline."""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta

import duckdb
import polars as pl
import pytest

from fpl_intel import paths
from fpl_intel.learn import predlog
from fpl_intel.learn.predlog import NotEligible, log_predictions
from fpl_intel.transform.gold import cli, read_gold, read_runs, registry, start_run
from fpl_intel.transform.gold.runs import partition_path
from fpl_intel.transform.gold.schemas import PROJECTIONS
from tests.sim.conftest import proj_row
from tests.transform.gold.conftest import NOW, write_silver_stub

DEADLINE = datetime(2026, 12, 5, 13, 30, tzinfo=UTC)
VERSIONS = {"player_points": "p-test", "sim": "s-test"}
COMPONENTS = predlog.COMPONENTS
# (player, fixture, gw, club, position, p_available, p60, component base)
ROWS = [
    (1, 101, 13, 1, "MID", 1.0, 0.9, 1.0),
    (1, 102, 14, 1, "MID", 0.9, 0.8, 2.0),  # GW14 double
    (1, 103, 14, 1, "MID", 0.7, 0.5, 3.0),
    (2, 101, 13, 2, "DEF", 0.8, 0.5, 0.5),
    (3, 101, 13, 3, "GKP", 1.0, 1.0, 0.25),  # no sim row
    (2, 104, 16, 2, "DEF", 0.8, 0.5, 0.5),  # GW15 blank for everyone; GW16 single
]


def projections() -> pl.DataFrame:
    rows = []
    for pid, fid, gw, club, pos, p_av, p60, base in ROWS:
        comps = {c: base * (i + 1) / 10 for i, c in enumerate(COMPONENTS)}
        rows.append(
            proj_row(
                pid,
                fid,
                gw,
                club,
                position=pos,
                p_available=p_av,
                p60=p60,
                xmins=p_av * 80,
                xpts=sum(comps.values()),
                **comps,
            )
        )
    schema = {
        c.name: c.dtype
        for c in PROJECTIONS.cols
        if c.name not in ("run_id", "model_version", "inputs_hash")
    }
    return pl.DataFrame(rows, schema=schema)


def sim_player() -> pl.DataFrame:
    i32 = pl.Int32
    # (player, gw_from, gw_to, mean): single-GW rows plus a horizon row that must be ignored
    rows = [
        (1, 13, 13, 5.0),
        (1, 14, 14, 9.0),
        (1, 13, 16, 99.0),
        (2, 13, 13, 3.0),
        (2, 16, 16, 2.5),
    ]
    return pl.DataFrame(
        {
            "player_id": pl.Series([r[0] for r in rows], dtype=i32),
            "gw_from": pl.Series([r[1] for r in rows], dtype=i32),
            "gw_to": pl.Series([r[2] for r in rows], dtype=i32),
            "mean": [r[3] for r in rows],
            "p10": [r[3] - 2 for r in rows],
            "p50": [r[3] for r in rows],
            "p90": [r[3] + 4 for r in rows],
            "haul_pct": [0.1] * len(rows),
            "blank_pct": [0.2] * len(rows),
            "p_appear": [0.9] * len(rows),
            "n_sims": pl.Series([400] * len(rows), dtype=i32),
        }
    )


def write_gameweeks(deadline: datetime = DEADLINE) -> None:
    pl.DataFrame(
        {
            "gw": [12, 13, 14],
            "is_next": [False, True, False],
            "deadline_time": pl.Series(
                [deadline - timedelta(days=7), deadline, deadline + timedelta(days=7)],
                dtype=pl.Datetime("us", "UTC"),
            ),
        }
    ).write_parquet(paths.silver_dir() / "gameweeks.parquet")


@pytest.fixture
def env(data_dir):
    write_silver_stub()
    write_gameweeks()
    return data_dir


def make_run(now=NOW, n_sims=400, role="champion", fail=False, with_sims=True):
    run = start_run(
        "projection",
        13,
        12,
        model_versions=VERSIONS,
        n_sims=n_sims,
        seed=1,
        model_role=role,
        now=now,
    )
    try:
        with run:
            run.write("projections", projections())
            if with_sims:
                run.write("sim_player", sim_player())
            if fail:
                raise RuntimeError("boom")
    except RuntimeError:
        pass
    return run


def digest(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_frame_follows_contract_s2(env) -> None:
    run = make_run()
    path = log_predictions(run.run_id)
    assert path == partition_path("predictions", run.run_id)
    df = read_gold("predictions", run_id=run.run_id)
    assert df.select("player_id", "gw").rows() == [(1, 13), (1, 14), (2, 13), (2, 16), (3, 13)]
    assert 15 not in df["gw"].to_list()  # blank GW: no row
    assert df["lead"].to_list() == [0, 1, 0, 3, 0]
    assert df["target_gw"].unique().to_list() == [13]
    # double GW: sums over both fixtures, club and p_available from the first
    dbl = df.filter((pl.col("player_id") == 1) & (pl.col("gw") == 14)).row(0, named=True)
    assert dbl["n_fixtures"] == 2
    both = [r for r in ROWS if r[0] == 1 and r[2] == 14]
    assert dbl["xmins"] == pytest.approx(sum(r[5] * 80 for r in both))
    assert dbl["p_available"] == pytest.approx(0.9)
    assert dbl["p60_any"] == pytest.approx(1 - (1 - 0.9 * 0.8) * (1 - 0.7 * 0.5))
    assert dbl["pts_goals"] == pytest.approx(sum(r[7] * 0.2 for r in both))
    single = df.filter((pl.col("player_id") == 2) & (pl.col("gw") == 13)).row(0, named=True)
    assert single["n_fixtures"] == 1 and single["p60_any"] == pytest.approx(0.8 * 0.5)
    # components sum to xpts
    total = df.select(pl.sum_horizontal(*COMPONENTS)).to_series()
    assert ((total - df["xpts"]).abs() < 1e-9).all()
    # sim columns come from the single-GW row, never the horizon row
    assert df.filter(pl.col("player_id") == 1)["sim_mean"].to_list() == [5.0, 9.0]
    assert df.filter(pl.col("player_id") == 2)["sim_mean"].to_list() == [3.0, 2.5]
    nosim = df.filter(pl.col("player_id") == 3).row(0, named=True)
    assert nosim["sim_mean"] is None and nosim["haul_pct"] is None and nosim["p_appear"] is None
    # provenance
    row = read_runs().filter(pl.col("run_id") == run.run_id).row(0, named=True)
    assert (df["logged_at"] == row["created_at"]).all() and (df["logged_at"] < DEADLINE).all()
    assert (df["deadline_time"] == DEADLINE).all()
    assert set(df["inputs_hash"]) == {row["inputs_hash"]}
    assert set(df["params_version"]) == {row["params_version"]}
    assert set(df["model_version"]) == {"p-test"}
    assert df.select(pl.struct("player_id", "gw").is_duplicated().any()).item() is False
    assert df.equals(df.sort("player_id", "gw"))
    # the run row stays untouched: logged_at is null on gold.runs
    assert row["logged_at"] is None


def test_view_appears_after_refresh(env) -> None:
    run = make_run()
    log_predictions(run.run_id)
    con = duckdb.connect(str(paths.duckdb_path()))
    try:
        n = con.execute(
            "SELECT count(*) FROM gold.predictions WHERE run_id = ?", [run.run_id]
        ).fetchone()[0]
    finally:
        con.close()
    assert n == 5


def test_late_run_is_not_eligible_and_writes_nothing(env) -> None:
    run = make_run(now=DEADLINE + timedelta(hours=1))
    with pytest.raises(NotEligible, match="after the GW13 deadline"):
        log_predictions(run.run_id)
    assert not partition_path("predictions", run.run_id).parent.exists()


def test_run_created_exactly_at_the_deadline_is_late(env) -> None:
    run = make_run(now=DEADLINE)
    with pytest.raises(NotEligible):
        log_predictions(run.run_id)


@pytest.mark.parametrize(
    "kwargs", [{"fail": True}, {"n_sims": 0, "with_sims": False}], ids=["failed", "no-sims"]
)
def test_incomplete_or_simless_run_raises(env, kwargs) -> None:
    run = make_run(**kwargs)
    with pytest.raises(NotEligible):
        log_predictions(run.run_id)
    assert not partition_path("predictions", run.run_id).parent.exists()


def test_unknown_run_and_missing_deadline_raise(env) -> None:
    with pytest.raises(NotEligible, match="not found"):
        log_predictions("nope")
    run = make_run()
    pl.DataFrame({"gw": [13], "is_next": [True]}).write_parquet(
        paths.silver_dir() / "gameweeks.parquet"
    )
    with pytest.raises(NotEligible, match="deadline_time"):
        log_predictions(run.run_id)


def test_second_call_does_not_touch_the_partition(env) -> None:
    run = make_run()
    path = log_predictions(run.run_id)
    before = (digest(path), path.stat().st_mtime_ns)
    # even when the inputs are no longer eligible, an existing partition is left alone
    write_gameweeks(deadline=NOW - timedelta(days=1))
    assert log_predictions(run.run_id) == path
    assert (digest(path), path.stat().st_mtime_ns) == before


def test_logging_never_rewrites_runs_projections_or_sims(env) -> None:
    run = make_run()
    watched = [partition_path(t, run.run_id) for t in ("runs", "projections", "sim_player")]
    before = [(digest(p), p.stat().st_mtime_ns) for p in watched]
    log_predictions(run.run_id)
    assert [(digest(p), p.stat().st_mtime_ns) for p in watched] == before


def test_rebuild_after_delete_is_byte_identical(env) -> None:
    run = make_run()
    path = log_predictions(run.run_id)
    first = path.read_bytes()
    path.unlink()
    assert log_predictions(run.run_id).read_bytes() == first


def test_official_run_selector(env) -> None:
    a = make_run(now=NOW)
    b = make_run(now=NOW + timedelta(minutes=30))
    c = make_run(now=NOW + timedelta(minutes=60), role="challenger")
    assert predlog.official_run(13) is None  # nothing logged yet
    for run in (a, b, c):
        log_predictions(run.run_id)
    assert predlog.official_run(13) == b.run_id
    assert predlog.official_run(14) is None
    assert predlog.logged_run_ids() == sorted([a.run_id, b.run_id, c.run_id])
    assert predlog.latest_eligible_run(13) == c.run_id


def test_latest_eligible_skips_late_runs(env) -> None:
    a = make_run(now=NOW)
    make_run(now=DEADLINE + timedelta(hours=1))
    assert predlog.latest_eligible_run(13) == a.run_id


def test_cli_logs_the_default_run(env, capsys) -> None:
    run = make_run()
    assert predlog.main([]) == 0  # next GW (13) from silver
    assert run.run_id in capsys.readouterr().out
    assert partition_path("predictions", run.run_id).is_file()
    assert predlog.main(["--run", "nope"]) == 1


# --- make sim ---------------------------------------------------------------------------------


@pytest.fixture
def sim_steps():
    registry.register("project", lambda run: run.write("projections", projections()), VERSIONS)
    registry.register("sim_players", lambda run: run.write("sim_player", sim_player()), VERSIONS)
    registry.register("analysis", lambda run: None, {"analysis": "stub"})
    registry.register("sim_squad", lambda run: None, {"sim": "s-test"})
    yield
    for step in ("project", "sim_players", "analysis", "sim_squad"):
        registry.unregister(step)


def test_make_sim_logs_automatically(env, sim_steps, monkeypatch) -> None:
    monkeypatch.setattr(predlog, "deadline_of", lambda gw: DEADLINE + timedelta(days=365))
    assert cli.main(["sim", "--team", "42"]) == 0
    proj = read_runs().filter(pl.col("run_kind") == "projection").row(0, named=True)
    df = read_gold("predictions", run_id=proj["run_id"])
    assert df.height == 5 and set(df["run_id"]) == {proj["run_id"]}


def test_make_sim_with_an_ineligible_run_warns_and_exits_zero(env, sim_steps, caplog) -> None:
    write_gameweeks(deadline=datetime(2020, 1, 1, tzinfo=UTC))
    with caplog.at_level(logging.WARNING, logger="fpl_intel.gold"):
        assert cli.main(["sim", "--team", "42"]) == 0
    assert "predictions not logged" in caplog.text
    runs = read_runs()
    assert (runs["status"] == "complete").all() and runs.height == 2  # decision run still ran
    assert not (paths.data_dir() / "gold" / "predictions").exists()
