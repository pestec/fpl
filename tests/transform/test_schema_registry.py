"""Per-module schema declarations (silver contract v1.1): registry, fake table, teams.strength."""

from __future__ import annotations

from types import ModuleType

import polars as pl
import pytest

from fpl_intel.paths import silver_dir
from fpl_intel.transform import schemas
from fpl_intel.transform.build import SILVER_TABLES, build_silver
from fpl_intel.transform.schemas import I32, UTF8, SilverValidationError, col, fail

from .conftest import load_bootstrap, write_run

# Pinned from main before the T3b refactor, built from the recorded fixtures at DEFAULT_TS.
CORE_FINGERPRINTS = {
    "teams": (20, "05e73b19108024d1befcafa4aa3847009564c57319a6f4814fb046dcb1021f44"),
    "gameweeks": (38, "6a874b9ed63eaaa9b725e0db33be282ff054d1499af2846b1ca7bd7ce55c46e2"),
    "players": (50, "d4e124bb075fa44fa168b76043ebc7929c2c97dc4e01431ddf2d5b4ba6c4fb89"),
    "fixtures": (380, "6a9a5b800b1560dfb8d20830ace53e52159fc885a61fbe6c7f26d456188c389a"),
    "prices_daily": (50, "648e79c764e0f0a6624bc4ab91184e707a2d9a5af96fc4367b3f169f85ccb0b5"),
}
STUBS = ["player_gw", "team_gw", "my_entry_gw", "my_squad", "top100_picks"]


def test_core_fingerprints_unchanged_by_refactor(bronze) -> None:
    prints = build_silver()
    assert {k: (v.rows, v.sha256) for k, v in prints.items()} == CORE_FINGERPRINTS


def test_every_registered_module_declares_cols_and_pk() -> None:
    for name, module in SILVER_TABLES.items():
        spec = schemas.table_spec(name, module)
        if name in STUBS:
            assert spec.cols == {} and spec.pk == []  # placeholders until T4/T5
        else:
            assert spec.cols and spec.pk and set(spec.pk) <= set(spec.cols)


def test_shared_files_have_no_per_table_entries() -> None:
    for banned in ("TABLE_COLS", "PRIMARY_KEYS", "TABLE_CHECKS"):
        assert not hasattr(schemas, banned)


def test_stubs_stay_skipped(bronze) -> None:
    assert not set(STUBS) & set(build_silver())


# --- a new table needs no edits to schemas.py / build.py ---------------------
def _fake_module(**overrides) -> ModuleType:
    mod = ModuleType("fake_table")
    mod.COLS = {"team_id": col(I32), "label": col(UTF8, src=None)}
    mod.PK = ["team_id"]

    def _not_empty(df, tables):
        if df.height == 0:
            fail("fake_table", "must not be empty")

    mod.CHECKS = [_not_empty]
    mod.build = lambda ctx: pl.DataFrame(
        {"team_id": ctx.tables["teams"]["team_id"].reverse(), "label": ["x"] * 20},
        schema={"team_id": I32, "label": UTF8},
    )
    for k, v in overrides.items():
        setattr(mod, k, v)
    return mod


def test_fake_table_is_built_sorted_validated_and_written(bronze, monkeypatch) -> None:
    monkeypatch.setitem(SILVER_TABLES, "fake_table", _fake_module())
    prints = build_silver()
    assert prints["fake_table"].rows == 20
    out = pl.read_parquet(silver_dir() / "fake_table.parquet")
    assert out["team_id"].to_list() == sorted(out["team_id"].to_list())  # sorted by PK


def test_fake_table_check_and_pk_are_enforced(bronze, monkeypatch) -> None:
    empty = _fake_module(build=lambda ctx: pl.DataFrame(schema={"team_id": I32, "label": UTF8}))
    monkeypatch.setitem(SILVER_TABLES, "fake_table", empty)
    with pytest.raises(SilverValidationError, match="must not be empty"):
        build_silver()
    dup = _fake_module(
        build=lambda ctx: pl.DataFrame(
            {"team_id": [1, 1], "label": ["a", "b"]}, schema={"team_id": I32, "label": UTF8}
        )
    )
    monkeypatch.setitem(SILVER_TABLES, "fake_table", dup)
    with pytest.raises(SilverValidationError, match="not unique"):
        build_silver()


def test_fake_table_schema_drift_fails(bronze, monkeypatch) -> None:
    wrong = _fake_module(build=lambda ctx: pl.DataFrame({"team_id": [1], "extra": [1]}))
    monkeypatch.setitem(SILVER_TABLES, "fake_table", wrong)
    with pytest.raises(SilverValidationError, match="silver.fake_table: schema"):
        build_silver()


@pytest.mark.parametrize("missing", ["COLS", "PK"])
def test_module_missing_cols_or_pk_fails_naming_module(bronze, monkeypatch, missing) -> None:
    mod = _fake_module()
    delattr(mod, missing)
    monkeypatch.setitem(SILVER_TABLES, "fake_table", mod)
    with pytest.raises(SilverValidationError, match=rf"fake_table.*must declare {missing}"):
        build_silver()


def test_pk_not_in_cols_fails(bronze, monkeypatch) -> None:
    monkeypatch.setitem(SILVER_TABLES, "fake_table", _fake_module(PK=["nope"]))
    with pytest.raises(SilverValidationError, match="PK columns not in COLS"):
        build_silver()


# --- teams.strength ----------------------------------------------------------
def test_teams_strength_is_null_for_all_20_teams(bronze) -> None:
    build_silver()
    teams = pl.read_parquet(silver_dir() / "teams.parquet")
    assert teams.height == 20
    assert teams["strength"].null_count() == 20
    assert teams["strength"].dtype == pl.Int32


def test_teams_strength_declared_nullable_but_key_required(data_dir) -> None:
    from fpl_intel.transform.silver import teams

    assert teams.COLS["strength"].nullable
    assert teams.COLS["strength"].src == schemas.SAME  # the API key is still read
    boot = load_bootstrap()
    del boot["teams"][0]["strength"]
    write_run(bootstrap=boot)
    with pytest.raises(SilverValidationError, match="missing required API field.*strength"):
        build_silver()
