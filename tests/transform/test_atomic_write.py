"""Atomic silver write (silver contract v1.1 section 1). Offline; no open handles (Windows)."""

from __future__ import annotations

import json

import duckdb
import polars as pl
import pytest

from fpl_intel.paths import duckdb_path, silver_dir
from fpl_intel.transform import build as build_mod
from fpl_intel.transform.build import MANIFEST_NAME, build_silver
from tests.transform.conftest import load_bootstrap, write_run

LATER_TS = "20261203T070000Z"


def _snapshot(directory) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(directory.iterdir())}


def _duckdb_tables() -> dict[str, list]:
    con = duckdb.connect(str(duckdb_path()), read_only=True)
    try:
        names = [
            r[0]
            for r in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='silver'"
            ).fetchall()
        ]
        # row text digest: avoids materialising timestamptz in Python (needs tzdata on Windows)
        return {
            n: con.execute(
                f"SELECT count(*), md5(string_agg(CAST(t AS VARCHAR), '|' "  # noqa: S608
                f"ORDER BY CAST(t AS VARCHAR))) FROM silver.{n} t"
            ).fetchall()
            for n in sorted(names)
        }
    finally:
        con.close()


def _later_bronze_run() -> None:
    """A newer snapshot whose prices differ, so a successful rebuild would change silver."""
    boot = load_bootstrap()
    for el in boot["elements"]:
        el["now_cost"] += 1
    write_run(LATER_TS, bootstrap=boot)


def _leftovers(data_dir) -> list[str]:
    return sorted(p.name for p in data_dir.iterdir() if p.name.startswith("silver."))


def test_write_leaves_only_final_dir_and_matching_manifest(bronze, data_dir) -> None:
    prints = build_silver()
    assert _leftovers(data_dir) == []
    manifest = json.loads((silver_dir() / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert {n: fp["sha256"] for n, fp in manifest["tables"].items()} == {
        n: fp.sha256 for n, fp in prints.items()
    }
    for name, fp in prints.items():
        assert pl.read_parquet(silver_dir() / f"{name}.parquet").height == fp.rows


def test_gitkeep_survives_swap_and_rebuild_is_identical(bronze, data_dir) -> None:
    silver_dir().mkdir(parents=True, exist_ok=True)
    (silver_dir() / ".gitkeep").touch()
    first = build_silver()
    assert (silver_dir() / ".gitkeep").exists()
    assert build_silver() == first
    assert (silver_dir() / ".gitkeep").exists()


def test_fingerprints_unchanged_by_rebuild_over_existing_silver(bronze) -> None:
    first = build_silver()
    assert build_silver() == first


def test_parquet_failure_leaves_previous_silver_and_duckdb_intact(
    bronze, data_dir, monkeypatch
) -> None:
    first = build_silver()
    before_files = _snapshot(silver_dir())
    before_db = _duckdb_tables()
    _later_bronze_run()

    real = pl.DataFrame.write_parquet
    calls = {"n": 0}

    def flaky(self, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError("disk full (injected)")
        return real(self, *args, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(pl.DataFrame, "write_parquet", flaky)
        with pytest.raises(OSError, match="injected"):
            build_silver()

    assert calls["n"] == 3
    assert _snapshot(silver_dir()) == before_files
    assert _duckdb_tables() == before_db
    assert _leftovers(data_dir) == []  # the tmp dir was cleaned up

    # the new bronze run is real: a clean rebuild now picks it up and changes prices_daily
    assert build_silver()["prices_daily"] != first["prices_daily"]


def test_duckdb_failure_rolls_back_whole_transaction(bronze, data_dir) -> None:
    build_silver()
    before_files = _snapshot(silver_dir())
    before_db = _duckdb_tables()
    teams = pl.read_parquet(silver_dir() / "teams.parquet")
    changed = teams.with_columns(pl.col("name").str.to_uppercase())
    # `teams` is replaced first, then the invalid name makes the transaction fail midway
    with pytest.raises(duckdb.Error):
        build_mod._write({"teams": changed, "bad-name": changed})
    assert _duckdb_tables() == before_db
    assert _snapshot(silver_dir()) == before_files
    assert _leftovers(data_dir) == []


def test_stale_duckdb_table_is_dropped_others_kept(bronze, data_dir) -> None:
    build_silver()
    con = duckdb.connect(str(duckdb_path()))
    con.execute("CREATE TABLE silver.retired AS SELECT 1 AS x")
    con.execute("CREATE TABLE main.unrelated AS SELECT 2 AS y")
    con.close()
    prints = build_silver()
    tables = _duckdb_tables()
    assert "retired" not in tables
    assert set(tables) == set(prints)
    con = duckdb.connect(str(duckdb_path()), read_only=True)
    try:
        assert con.execute("SELECT y FROM main.unrelated").fetchall() == [(2,)]
    finally:
        con.close()


def test_leftover_tmp_dirs_are_cleaned(bronze, data_dir) -> None:
    stale = data_dir / "silver.tmp-crashed"
    stale.mkdir()
    (stale / "teams.parquet").write_bytes(b"half written")
    build_silver()
    assert _leftovers(data_dir) == []


def test_leftover_old_dir_removed_when_silver_exists(bronze, data_dir) -> None:
    build_silver()
    old = data_dir / "silver.old-20200101"
    old.mkdir()
    (old / "x").write_text("stale")
    build_silver()
    assert _leftovers(data_dir) == []


def test_missing_silver_restored_from_old_when_build_fails(bronze, data_dir, monkeypatch) -> None:
    build_silver()
    before_files = _snapshot(silver_dir())
    # crash between the two renames: silver/ gone, silver.old-* holds the previous build
    silver_dir().rename(data_dir / "silver.old-20200101")
    assert not silver_dir().exists()

    def boom(self, *args, **kwargs):
        raise OSError("injected")

    with monkeypatch.context() as mp:
        mp.setattr(pl.DataFrame, "write_parquet", boom)
        with pytest.raises(OSError, match="injected"):
            build_silver()

    assert _snapshot(silver_dir()) == before_files
    assert _leftovers(data_dir) == []


def test_newest_old_dir_is_restored_and_older_ones_deleted(data_dir) -> None:
    for stamp in ("20200101", "20200202"):
        d = data_dir / f"silver.old-{stamp}"
        d.mkdir()
        (d / "marker.txt").write_text(stamp)
    build_mod._recover_silver_dirs(data_dir, data_dir / "silver")
    assert (data_dir / "silver" / "marker.txt").read_text() == "20200202"
    assert _leftovers(data_dir) == []


def test_no_open_handles_after_write(bronze, data_dir) -> None:
    """On Windows a directory with an open file cannot be renamed; prove silver/ is free."""
    build_silver()
    moved = data_dir / "moved"
    silver_dir().rename(moved)
    moved.rename(silver_dir())
    assert build_silver()  # and a rebuild over it still works
