"""Phase 1 gate: offline end-to-end ingest -> silver, rebuild determinism, gate checks.

No network: the mock transport serves recorded fixtures; FPL_DATA_DIR is a tmp dir.
Datetimes are never pulled into Python objects (no tzdata on the Windows venv); checks use
Polars expressions and DuckDB queries.
"""

from __future__ import annotations

import json
import shutil

import duckdb
import polars as pl

from fpl_intel.paths import duckdb_path, silver_dir
from fpl_intel.transform.build import MANIFEST_NAME, build_silver
from tests.conftest import bronze_from_fixtures

EXPECTED_ROWS = {
    "teams": 20,
    "gameweeks": 38,
    "players": 50,
    "fixtures": 380,
    "prices_daily": 50,
    "player_gw": 649,
    "team_gw": 240,
    "entry_gw": 13,
    "entry_squad": 15,
    "entries": 1,
    "top100_picks": 45,
}


def _prints(result) -> dict[str, tuple[int, str]]:
    return {name: (fp.rows, fp.sha256) for name, fp in result.items()}


def _read(name: str) -> pl.DataFrame:
    return pl.read_parquet(silver_dir() / f"{name}.parquet")


def test_phase1_end_to_end(data_dir, monkeypatch) -> None:
    # 1. ingest full over recorded fixtures
    run_dir = bronze_from_fixtures(data_dir, monkeypatch)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["complete"] is True
    assert manifest["errors"] == []
    assert manifest["mode"] == "full"
    paths = {f["path"] for f in manifest["files"]}
    assert {"bootstrap-static.json", "fixtures.json"} <= paths
    for group in (
        "entry/",
        "picks/",
        "event-live/",
        "top100/picks/",
        "top100/transfers/",
        "element-summary/",
    ):
        assert any(p.startswith(group) or f"/{group}" in p for p in paths), group
    assert len([p for p in paths if p.startswith("top100/picks/")]) == 3
    assert len([p for p in paths if p.startswith("element-summary/")]) == 50

    # 2. build silver
    first = build_silver()
    assert set(first) == set(EXPECTED_ROWS)
    out = silver_dir()
    assert (out / MANIFEST_NAME).is_file()
    con = duckdb.connect(str(duckdb_path()), read_only=True)
    try:
        for name, fp in first.items():
            assert (out / f"{name}.parquet").is_file(), name
            (n,) = con.execute(f"SELECT count(*) FROM silver.{name}").fetchone()
            assert n == fp.rows == _read(name).height, name
    finally:
        con.close()
    silver_manifest = json.loads((out / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert set(silver_manifest["tables"]) == set(EXPECTED_ROWS)

    # 3. gate checks on built output
    teams = _read("teams")
    assert teams.height == 20
    assert teams["team_id"].n_unique() == 20

    fixtures = _read("fixtures")
    gw_col = "gw"
    per_gw = fixtures.group_by(gw_col).len()
    assert per_gw.height == 38
    assert (per_gw["len"] == 10).all(), per_gw.filter(pl.col("len") != 10)
    home, away = ("team_h", "team_a")
    appearances = (
        pl.concat(
            [
                fixtures.select(gw_col, pl.col(home).alias("t")),
                fixtures.select(gw_col, pl.col(away).alias("t")),
            ]
        )
        .group_by(gw_col, "t")
        .len()
    )
    assert appearances["len"].max() <= 2

    players = _read("players")
    player_gw = _read("player_gw")
    entry_squad = _read("entry_squad")
    top100 = _read("top100_picks")
    pid = "player_id"
    for name, df in (
        ("players", players),
        ("player_gw", player_gw),
        ("entry_squad", entry_squad),
        ("top100_picks", top100),
    ):
        assert df[pid].null_count() == 0, name

    pk = ["player_id", "fixture_id"]
    assert all(c in player_gw.columns for c in pk)
    assert player_gw.select(pk).n_unique() == player_gw.height
    assert entry_squad.height == 15

    # 6. recorded row counts
    assert {name: fp.rows for name, fp in first.items()} == EXPECTED_ROWS

    # 4. second build on same bronze is identical
    second = build_silver()
    assert _prints(second) == _prints(first)

    # 5. rebuild from scratch
    shutil.rmtree(silver_dir())
    duckdb_path().unlink()
    third = build_silver()
    assert _prints(third) == _prints(first)
    assert (silver_dir() / MANIFEST_NAME).is_file()
    con = duckdb.connect(str(duckdb_path()), read_only=True)
    try:
        for name, rows in EXPECTED_ROWS.items():
            assert con.execute(f"SELECT count(*) FROM silver.{name}").fetchone()[0] == rows
    finally:
        con.close()
