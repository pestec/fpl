"""Silver is reproducible from bronze alone: two builds give identical fingerprints."""

from __future__ import annotations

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
