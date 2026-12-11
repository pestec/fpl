"""Gold run lifecycle: partitions, gold.runs, read_gold, failure, determinism, DuckDB views."""

from __future__ import annotations

import json
import shutil
import threading
from datetime import date, timedelta

import duckdb
import polars as pl
import pytest

from fpl_intel import paths
from fpl_intel.models.config import load_params
from fpl_intel.paths import duckdb_path
from fpl_intel.transform.gold import (
    GoldError,
    GoldNotFound,
    GoldValidationError,
    read_gold,
    read_runs,
    refresh_views,
    start_run,
)
from fpl_intel.transform.gold.runs import gold_dir, partition_path, sweep_stale_tmp
from fpl_intel.transform.gold.schemas import ALL_TABLES
from tests.transform.gold.conftest import (
    BOOTSTRAP_TS,
    NOW,
    fixture_rates_frame,
    team_strength_frame,
    write_silver_stub,
)

VERSIONS = {"team_strength": "ts-0", "player_points": "pp-0", "sim": "sim-0"}


def projection_run(now=NOW, **kw):
    kw.setdefault("model_versions", VERSIONS)
    kw.setdefault("n_sims", 0)
    return start_run("projection", 13, 12, now=now, **kw)


def do_run(now=NOW, **kw) -> str:
    with projection_run(now, **kw) as run:
        run.write("team_strength", team_strength_frame())
        run.write("fixture_rates", fixture_rates_frame())
    return run.run_id


def test_run_writes_partitions_and_one_runs_row(silver_stub) -> None:
    run_id = do_run()
    assert run_id == "20261203T120000Z-projection-gw13"
    for table in ("team_strength", "fixture_rates", "runs"):
        assert partition_path(table, run_id).is_file()
    assert not (gold_dir() / "_tmp").exists()
    runs = read_runs()
    assert runs.height == 1
    row = runs.row(0, named=True)
    assert row["status"] == "complete"
    assert row["run_kind"] == "projection"
    assert row["team_id"] is None and row["projection_run_id"] is None
    assert (row["as_of_gw"], row["target_gw"], row["gw_from"], row["gw_to"]) == (12, 13, 13, 18)
    assert json.loads(row["model_versions"]) == VERSIONS
    assert row["model_role"] == "champion"
    assert row["params_version"] == str(load_params()["version"])  # the champion file
    assert row["rules_season"] == "2026-27"
    assert row["silver_bootstrap_run_ts"] == BOOTSTRAP_TS
    assert row["silver_built_at"].isoformat().startswith("2026-12-03T07:05:00")
    assert (row["n_sims"], row["seed"]) == (0, 13)
    assert (row["haul_min_pts"], row["blank_max_pts"]) == (10, 2)
    assert row["captain_threshold_basis"] == "player"
    assert row["logged_at"] is None
    assert row["inputs_hash"] == read_gold("team_strength")["inputs_hash"][0]
    assert read_runs().schema == pl.DataFrame(schema=read_runs().schema).schema


def test_rows_carry_provenance_and_are_sorted_by_pk(silver_stub) -> None:
    run_id = do_run()
    df = read_gold("team_strength", run_id)
    assert set(df["run_id"]) == {run_id}
    assert set(df["model_version"]) == {"ts-0"}
    assert df["club_id"].to_list() == sorted(df["club_id"].to_list())
    rates = read_gold("fixture_rates", run_id)
    assert rates["club_id"].to_list() == [1, 2]  # input order was [2, 1]
    assert set(rates["model_version"]) == {"ts-0"}


def test_gw_to_capped_at_38(silver_stub) -> None:
    with start_run("projection", 36, 35, model_versions=VERSIONS, now=NOW) as run:
        pass
    assert read_runs().filter(pl.col("run_id") == run.run_id)["gw_to"][0] == 38


def test_second_run_leaves_first_readable_and_default_is_latest(silver_stub) -> None:
    first = do_run()
    first_bytes = partition_path("team_strength", first).read_bytes()
    second = do_run(NOW + timedelta(minutes=5))
    assert first != second
    assert partition_path("team_strength", first).read_bytes() == first_bytes
    assert set(read_gold("team_strength", run_id=first)["run_id"]) == {first}
    assert set(read_gold("team_strength")["run_id"]) == {second}
    assert read_runs()["run_id"].to_list() == [first, second]
    assert read_gold("runs")["run_id"].to_list() == [second]


def test_default_read_skips_runs_without_the_table(silver_stub) -> None:
    first = do_run()
    with projection_run(NOW + timedelta(minutes=1)) as run:
        run.write("team_strength", team_strength_frame())
    assert set(read_gold("fixture_rates")["run_id"]) == {first}
    assert set(read_gold("team_strength")["run_id"]) == {run.run_id}


def test_failed_run_is_marked_failed_and_leaves_no_partition(silver_stub) -> None:
    good = do_run()
    with (
        pytest.raises(RuntimeError, match="boom"),
        projection_run(NOW + timedelta(minutes=1)) as run,
    ):
        run.write("team_strength", team_strength_frame())
        raise RuntimeError("boom")
    status = read_runs().filter(pl.col("run_id") == run.run_id)["status"].to_list()
    assert status == ["failed"]
    assert not partition_path("team_strength", run.run_id).parent.exists()
    assert not (gold_dir() / "_tmp").exists()
    assert set(read_gold("team_strength")["run_id"]) == {good}  # failed run is never "latest"
    with pytest.raises(GoldNotFound):
        read_gold("team_strength", run_id=run.run_id)


def test_validation_failure_in_write_fails_the_run(silver_stub) -> None:
    bad = team_strength_frame().with_columns(attack_index=pl.col("attack_index").cast(pl.Float32))
    with pytest.raises(GoldValidationError, match="wrong dtype"), projection_run() as run:
        run.write("team_strength", bad)
    assert read_runs()["status"].to_list() == ["failed"]
    assert not partition_path("team_strength", run.run_id).exists()


def test_running_row_exists_while_open_and_is_not_readable(silver_stub) -> None:
    with projection_run() as run:
        assert read_runs()["status"].to_list() == ["running"]
        assert run.status == "running"
        with pytest.raises(GoldNotFound):
            read_gold("team_strength")
    assert run.status == "complete"
    assert read_runs()["status"].to_list() == ["complete"]


def test_same_second_collision_fails_loudly(silver_stub) -> None:
    do_run()
    with pytest.raises(GoldError, match="collision"):
        projection_run()


def test_table_written_twice_and_use_after_finish(silver_stub) -> None:
    with projection_run() as run:
        run.write("team_strength", team_strength_frame())
        with pytest.raises(GoldError, match="already written"):
            run.write("team_strength", team_strength_frame())
    with pytest.raises(GoldError):
        run.write("fixture_rates", fixture_rates_frame())
    with pytest.raises(GoldError):
        run.finish()


def test_complete_partition_is_never_rewritten(silver_stub) -> None:
    run_id = do_run()
    path = partition_path("team_strength", run_id)
    before = path.read_bytes()
    # a second run that somehow got the same id (id reuse) must not clobber the partition
    run = projection_run(NOW + timedelta(seconds=30))
    run._row["run_id"] = run_id
    run.write("team_strength", team_strength_frame((1, 2, 3, 4)))
    with pytest.raises(GoldError, match="never rewritten"):
        run.finish()
    run.fail()
    assert path.read_bytes() == before


def test_wrong_table_name_and_runs_not_writable(silver_stub) -> None:
    expected = "not a table a run can write"
    with pytest.raises(GoldValidationError, match=expected), projection_run() as run:
        run.write("runs", pl.DataFrame())
    with pytest.raises(GoldValidationError), projection_run(NOW + timedelta(seconds=1)) as run2:
        run2.write("nonsense", pl.DataFrame())


def test_missing_model_version_fails(silver_stub) -> None:
    with (
        pytest.raises(GoldValidationError, match="model_version missing"),
        projection_run(model_versions={}) as run,
    ):
        run.write("team_strength", team_strength_frame())


def test_decision_run_needs_team_and_projection_run_has_none(silver_stub) -> None:
    with pytest.raises(ValueError):
        start_run("decision", 13, 12, model_versions=VERSIONS, now=NOW)
    with pytest.raises(ValueError):
        start_run("projection", 13, 12, team_id=1, model_versions=VERSIONS, now=NOW)
    proj = do_run()
    with start_run(
        "decision", 13, 12, team_id=312597, projection_run_id=proj, model_versions=VERSIONS, now=NOW
    ) as run:
        pass
    assert run.run_id == "20261203T120000Z-decision-gw13-t312597"
    row = read_runs().filter(pl.col("run_id") == run.run_id).row(0, named=True)
    assert (row["team_id"], row["projection_run_id"], row["n_sims"]) == (312597, proj, 5000)


def test_missing_silver_manifest_fails_loudly(data_dir) -> None:
    with pytest.raises(GoldError, match="silver manifest"):
        projection_run()


# --- inputs hash through start_run ---------------------------------------------------------


def _hash(**kw) -> str:
    run = start_run("projection", 13, 12, model_versions=VERSIONS, now=NOW, **kw)
    run.fail()
    shutil.rmtree(gold_dir())  # let the same run id be used again
    return run.inputs_hash


@pytest.fixture
def config_copy(tmp_path_factory, monkeypatch):
    dest = tmp_path_factory.mktemp("config")
    shutil.copytree(paths.CONFIG_DIR, dest, dirs_exist_ok=True)
    monkeypatch.setattr(paths, "CONFIG_DIR", dest)
    return dest


def _edit(path, old, new) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_start_run_hash_stable_and_sensitive(silver_stub, config_copy) -> None:
    base = _hash()
    assert _hash() == base
    assert _hash(n_sims=100) != base
    assert _hash(seed=99) != base
    assert len({base, _hash(n_sims=100), _hash(seed=99)}) == 3

    # team.yaml team_id / team_id_max do not matter; other team keys do
    _edit(config_copy / "team.yaml", "team_id: 312597", "team_id: 111")
    _edit(config_copy / "team.yaml", "team_id_max: 100000000", "team_id_max: 200000000")
    assert _hash() == base
    _edit(config_copy / "team.yaml", "horizon_gws: 6", "horizon_gws: 5")
    assert _hash() != base
    _edit(config_copy / "team.yaml", "horizon_gws: 5", "horizon_gws: 6")
    assert _hash() == base

    _edit(config_copy / "params.yaml", "recent_window_gws: 5", "recent_window_gws: 4")
    assert _hash() != base
    _edit(config_copy / "params.yaml", "recent_window_gws: 4", "recent_window_gws: 5")
    _edit(config_copy / "rules.yaml", "max_per_club: 3", "max_per_club: 4")
    assert _hash() != base
    _edit(config_copy / "rules.yaml", "max_per_club: 4", "max_per_club: 3")
    assert _hash() == base

    write_silver_stub(sha="c" * 64)  # a silver fingerprint changes
    assert _hash() != base


def test_start_run_hash_depends_on_as_of_gw_and_team_id(silver_stub) -> None:
    proj = do_run(NOW - timedelta(minutes=1))

    def hh(as_of, team_id=None, kind="projection"):
        extra = {"projection_run_id": proj} if team_id else {}
        run = start_run(kind, 13, as_of, team_id=team_id, model_versions=VERSIONS, now=NOW, **extra)
        run.fail()
        shutil.rmtree(partition_path("runs", run.run_id).parent)  # free the id again
        return run.inputs_hash

    assert hh(12) != hh(11)
    assert hh(12) != hh(12, 312597, "decision")
    assert hh(12, 312597, "decision") != hh(12, 5, "decision")


# --- determinism ---------------------------------------------------------------------------


def test_identical_inputs_give_byte_identical_partitions(tmp_path, monkeypatch) -> None:
    out = {}
    for name in ("a", "b"):
        monkeypatch.setenv("FPL_DATA_DIR", str(tmp_path / name))
        write_silver_stub()
        run_id = do_run()
        out[name] = {
            t: partition_path(t, run_id).read_bytes() for t in ("team_strength", "fixture_rates")
        }
        out[name]["runs"] = (
            read_gold("runs", run_id).drop("created_at", "git_commit").write_csv().encode()
        )
    assert out["a"] == out["b"]


# --- DuckDB views --------------------------------------------------------------------------


def test_duckdb_views_list_every_run(silver_stub) -> None:
    first = do_run()
    second = do_run(NOW + timedelta(minutes=5))
    con = duckdb.connect(str(duckdb_path()), read_only=True)
    try:
        ids = con.execute(
            "SELECT DISTINCT run_id FROM gold.team_strength ORDER BY run_id"
        ).fetchall()
        assert ids == [(first,), (second,)]
        n = con.execute("SELECT count(*) FROM gold.fixture_rates").fetchone()[0]
        assert n == 4
        runs = con.execute("SELECT run_id, status FROM gold.runs ORDER BY run_id").fetchall()
        assert runs == [(first, "complete"), (second, "complete")]
        views = {
            r[0]
            for r in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='gold'"
            ).fetchall()
        }
        assert views == {"runs", "team_strength", "fixture_rates"}  # no empty-glob views
    finally:
        con.close()


def test_views_coexist_with_silver_tables(silver_stub) -> None:
    con = duckdb.connect(str(duckdb_path()))
    con.execute("CREATE SCHEMA silver; CREATE TABLE silver.t AS SELECT 1 AS x")
    con.close()
    do_run()
    con = duckdb.connect(str(duckdb_path()), read_only=True)
    try:
        assert con.execute("SELECT x FROM silver.t").fetchone() == (1,)
        assert con.execute("SELECT count(*) FROM gold.team_strength").fetchone() == (3,)
    finally:
        con.close()


# --- v0.2 follow-ups ------------------------------------------------------------------------


def decision_run(proj: str, team_id: int = 312597, now=NOW, target_gw: int = 13):
    return start_run(
        "decision",
        target_gw,
        target_gw - 1,
        team_id=team_id,
        projection_run_id=proj,
        model_versions=VERSIONS,
        now=now,
    )


def squad_frame(team_id: int) -> pl.DataFrame:
    spec = ALL_TABLES["sim_squad"]
    row = {c.name: 1.0 for c in spec.cols if c.dtype == pl.Float64}
    row.update(team_id=team_id, horizon=6, plan_id="hold", gw_from=13, gw_to=18, hit_cost=0)
    row.update(delta_vs_hold_mean=None, beats_hold_pct=None, worse_than_hold_pct=None)
    cols = [c for c in spec.cols if c.name not in ("run_id", "model_version", "inputs_hash")]
    return pl.DataFrame([row], schema={c.name: c.dtype for c in cols})


def _simulate_killed_during_finish(run) -> None:
    """Partitions moved into place, `gold.runs` row still `running` (process died)."""
    for table, staged in run._tables.items():
        final = partition_path(table, run.run_id)
        final.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(staged, final)


def test_availability_columns_default_null_and_can_be_set(silver_stub) -> None:
    with projection_run():
        pass
    row = read_runs().row(0, named=True)
    assert row["availability_snapshot"] is None and row["availability_note"] is None
    with projection_run(
        NOW + timedelta(minutes=1),
        availability_snapshot=date(2026, 12, 3),
        availability_note="after_deadline",
    ) as run2:
        pass
    row = read_gold("runs", run2.run_id).row(0, named=True)
    assert row["availability_snapshot"] == date(2026, 12, 3)
    assert row["availability_note"] == "after_deadline"
    with projection_run(NOW + timedelta(minutes=2)) as run3:
        run3.set_availability(date(2026, 12, 2))
    row = read_gold("runs", run3.run_id).row(0, named=True)
    assert (row["availability_snapshot"], row["availability_note"]) == (date(2026, 12, 2), None)
    with pytest.raises(ValueError, match="availability_note"):
        projection_run(NOW + timedelta(minutes=3), availability_note="whenever")
    assert read_runs().height == 3  # the rejected call opened no run


def test_project_run_has_no_sims_and_decision_run_links_a_complete_projection(silver_stub) -> None:
    proj = do_run()
    run = decision_run(proj)
    run.fail()
    row = read_runs().filter(pl.col("run_id") == run.run_id).row(0, named=True)
    assert (row["run_kind"], row["projection_run_id"]) == ("decision", proj)
    assert read_runs().filter(pl.col("run_id") == proj)["n_sims"][0] == 0


def test_decision_run_needs_a_projection_run_id(silver_stub) -> None:
    with pytest.raises(ValueError, match="projection_run_id"):
        start_run("decision", 13, 12, team_id=1, model_versions=VERSIONS, now=NOW)


def test_decision_run_rejects_gw_mismatch(silver_stub) -> None:
    proj = do_run()  # target GW13
    with pytest.raises(GoldError, match=r"targets GW13.*GW14"):
        decision_run(proj, target_gw=14)
    assert read_runs().height == 1  # nothing was opened


def test_decision_run_rejects_unfinished_missing_and_wrong_kind_projection(silver_stub) -> None:
    with pytest.raises(GoldError, match="not found"):
        decision_run("20261203T000000Z-projection-gw13")
    running = projection_run(NOW)
    with pytest.raises(GoldError, match="running projection"):
        decision_run(running.run_id, now=NOW + timedelta(minutes=1))
    running.fail()
    with pytest.raises(GoldError, match="failed projection"):
        decision_run(running.run_id, now=NOW + timedelta(minutes=1))
    proj = do_run(NOW + timedelta(minutes=2))
    dec = decision_run(proj, now=NOW + timedelta(minutes=3))
    with dec:
        pass
    with pytest.raises(GoldError, match="complete decision run"):
        decision_run(dec.run_id, now=NOW + timedelta(minutes=4))


def test_read_gold_per_team_tables_need_a_team(silver_stub) -> None:
    proj = do_run()
    for team, now in ((1, NOW + timedelta(minutes=1)), (2, NOW + timedelta(minutes=2))):
        with decision_run(proj, team_id=team, now=now) as run:
            run.write("sim_squad", squad_frame(team))
    with pytest.raises(GoldError, match="per team"):
        read_gold("sim_squad")
    assert read_gold("sim_squad", team_id=1)["team_id"].to_list() == [1]
    assert read_gold("sim_squad", team_id=2)["team_id"].to_list() == [2]
    with pytest.raises(GoldNotFound):
        read_gold("sim_squad", team_id=3)
    # an explicit run id is fine without a team, and a mismatching team is rejected
    first = read_runs().filter(pl.col("team_id") == 1)["run_id"][0]
    assert read_gold("sim_squad", first)["team_id"].to_list() == [1]
    with pytest.raises(GoldNotFound):
        read_gold("sim_squad", first, team_id=2)


def test_read_gold_kind_and_team_filter_runs_and_mixed_tables(silver_stub) -> None:
    proj = do_run()
    with decision_run(proj, team_id=1, now=NOW + timedelta(minutes=1)):
        pass
    assert read_gold("runs", kind="projection")["run_id"].to_list() == [proj]
    assert read_gold("runs", team_id=1)["run_kind"].to_list() == ["decision"]
    assert read_gold("team_strength", kind="projection")["run_id"][0] == proj
    with pytest.raises(GoldError, match="mixes run kinds"):
        read_gold("sim_hist")
    with pytest.raises(GoldNotFound, match="kind=decision"):
        read_gold("team_strength", kind="decision")
    with pytest.raises(ValueError):
        read_gold("runs", kind="nope")


def test_read_gold_ignores_a_running_run_even_with_partitions(silver_stub) -> None:
    good = do_run()
    run = projection_run(NOW + timedelta(minutes=1))
    run.write("team_strength", team_strength_frame())
    _simulate_killed_during_finish(run)
    assert set(read_gold("team_strength")["run_id"]) == {good}
    with pytest.raises(GoldNotFound, match="not a complete run"):
        read_gold("team_strength", run.run_id)
    run.fail()


def test_views_exclude_a_run_left_running_with_partitions_in_place(silver_stub) -> None:
    good = do_run()
    run = projection_run(NOW + timedelta(minutes=1))
    run.write("team_strength", team_strength_frame())
    run.write("fixture_rates", fixture_rates_frame())
    _simulate_killed_during_finish(run)
    assert partition_path("team_strength", run.run_id).is_file()
    refresh_views()
    con = duckdb.connect(str(duckdb_path()), read_only=True)
    try:
        ids = con.execute("SELECT DISTINCT run_id FROM gold.team_strength").fetchall()
        assert ids == [(good,)]
        assert con.execute("SELECT count(*) FROM gold.fixture_rates").fetchone() == (2,)
        statuses = dict(con.execute("SELECT run_id, status FROM gold.runs").fetchall())
        assert statuses == {good: "complete", run.run_id: "running"}  # runs lists every run
    finally:
        con.close()


def test_start_run_sweeps_stale_tmp_dirs_and_logs(silver_stub, caplog) -> None:
    stale = gold_dir() / "_tmp" / "20260101T000000Z-projection-gw01"
    stale.mkdir(parents=True)
    (stale / "team_strength.parquet").write_bytes(b"junk")
    live = projection_run(NOW)  # sweeps `stale`, but not itself
    live.write("team_strength", team_strength_frame())
    live_dir = gold_dir() / "_tmp" / live.run_id
    assert live_dir.is_dir() and not stale.exists()
    assert "20260101T000000Z-projection-gw01" in caplog.text
    other = gold_dir() / "_tmp" / "20260102T000000Z-projection-gw02"
    other.mkdir()
    second = projection_run(NOW + timedelta(minutes=1))  # a second open run keeps the first's dir
    assert live_dir.is_dir() and not other.exists()
    second.fail()
    live.fail()
    assert not (gold_dir() / "_tmp").exists()


def test_sweep_returns_removed_ids(silver_stub) -> None:
    assert sweep_stale_tmp() == []
    (gold_dir() / "_tmp" / "x").mkdir(parents=True)
    (gold_dir() / "_tmp" / "y").mkdir()
    assert sweep_stale_tmp() == ["x", "y"]


def test_run_claim_is_exclusive(silver_stub) -> None:
    # a claimed-but-unwritten run directory (another writer between mkdir and write) collides
    claimed = partition_path("runs", "20261203T120000Z-projection-gw13").parent
    claimed.mkdir(parents=True)
    with pytest.raises(GoldError, match="collision"):
        projection_run()
    assert claimed.is_dir()  # the loser must not delete the winner's claim


def test_concurrent_starts_of_one_run_id_yield_exactly_one_run(silver_stub) -> None:
    results: list[object] = []
    barrier = threading.Barrier(4)

    def go() -> None:
        barrier.wait()
        try:
            results.append(projection_run())
        except GoldError as exc:
            results.append(exc)

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    runs = [r for r in results if not isinstance(r, Exception)]
    assert len(runs) == 1 and len(results) == 4
    runs[0].fail()


def test_failed_row_write_releases_the_claim(silver_stub, monkeypatch) -> None:
    from fpl_intel.transform.gold import runs as runs_mod

    def boom(self, status):
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(runs_mod.RunContext, "_write_row", boom)
        with pytest.raises(OSError):
            projection_run()
    assert do_run() == "20261203T120000Z-projection-gw13"  # the id is usable again


def test_params_come_from_the_one_loader(silver_stub, monkeypatch) -> None:
    from fpl_intel.models import config as model_config
    from fpl_intel.transform.gold import provenance

    assert not hasattr(provenance, "load_yaml_config")
    real = model_config.load_params
    seen: list[object] = []

    def spy(path=None):
        seen.append(path)
        return real(path)

    monkeypatch.setattr(model_config, "load_params", spy)
    with projection_run() as run:
        pass
    assert len(seen) == 1 and seen[0] == paths.CONFIG_DIR / "params.yaml"
    assert read_gold("runs", run.run_id)["params_version"][0] == str(real()["version"])
