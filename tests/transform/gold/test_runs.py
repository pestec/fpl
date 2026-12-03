"""Gold run lifecycle: partitions, gold.runs, read_gold, failure, determinism, DuckDB views."""

from __future__ import annotations

import json
import shutil
from datetime import timedelta

import duckdb
import polars as pl
import pytest

from fpl_intel import paths
from fpl_intel.paths import duckdb_path
from fpl_intel.transform.gold import (
    GoldError,
    GoldNotFound,
    GoldValidationError,
    read_gold,
    read_runs,
    start_run,
)
from fpl_intel.transform.gold.runs import gold_dir, partition_path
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
    assert row["params_version"] == "0"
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
    def hh(as_of, team_id=None, kind="projection"):
        extra = {"projection_run_id": "p"} if team_id else {}
        run = start_run(kind, 13, as_of, team_id=team_id, model_versions=VERSIONS, now=NOW, **extra)
        run.fail()
        shutil.rmtree(gold_dir())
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
