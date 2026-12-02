"""Silver is reproducible from bronze alone: two builds give identical fingerprints."""

from __future__ import annotations

from fpl_intel.paths import silver_dir
from fpl_intel.transform.build import build_silver


def test_build_twice_identical(bronze) -> None:
    first = build_silver()
    second = build_silver()
    assert first == second
    assert all(fp.rows > 0 and len(fp.sha256) == 64 for fp in first.values())


def test_rebuild_from_scratch_identical(bronze, data_dir) -> None:
    import shutil

    first = build_silver()
    shutil.rmtree(data_dir / "silver")
    (data_dir / "fpl.duckdb").unlink()
    assert build_silver() == first


def test_data_dir_argument(bronze, data_dir, tmp_path_factory, monkeypatch) -> None:
    first = build_silver()
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    monkeypatch.setenv("FPL_DATA_DIR", str(elsewhere))  # env points elsewhere, argument wins
    assert build_silver(data_dir) == first


def test_aborted_later_run_changes_nothing(bronze) -> None:
    import json

    from fpl_intel.ingest.bronze import BronzeRun, list_runs

    first = build_silver()
    with BronzeRun("fpl", 0, "20261203T070000Z", "full", 312597) as run:
        run.record_error("https://fantasy.premierleague.com/api/bootstrap-static/", "boom", 5)
    runs = list_runs()
    assert runs[-1].gw == 0 and not runs[-1].complete and not runs[-1].files
    assert build_silver() == first
    manifest = json.loads((silver_dir() / "_manifest.json").read_text(encoding="utf-8"))
    assert manifest["tables"]["gameweeks"]["sha256"] == first["gameweeks"].sha256
