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

# Pinned from main at T3b (gameweeks re-pinned in T7-fix: new total_players column).
# Update only when a contract change intentionally changes silver output,
# and say so in the commit message.
CORE_FINGERPRINTS = {
    "teams": (20, "05e73b19108024d1befcafa4aa3847009564c57319a6f4814fb046dcb1021f44"),
    "gameweeks": (38, "a533a1555e5072eea2f18f01ad40243cb553463246aab0ed17f38e1a0d775f8e"),
    "players": (50, "d4e124bb075fa44fa168b76043ebc7929c2c97dc4e01431ddf2d5b4ba6c4fb89"),
    "fixtures": (380, "6a9a5b800b1560dfb8d20830ace53e52159fc885a61fbe6c7f26d456188c389a"),
    "prices_daily": (50, "648e79c764e0f0a6624bc4ab91184e707a2d9a5af96fc4367b3f169f85ccb0b5"),
}


def _stub_names() -> list[str]:
    """Registered modules that have not declared columns yet (placeholders awaiting T4/T5)."""
    return [n for n, m in SILVER_TABLES.items() if not m.COLS]


def _record_skips(monkeypatch) -> set[str]:
    """Wrap every registered builder so the tables that raise NotImplementedError are recorded.

    A table is "skipped" by behaviour (its builder raised NotImplementedError), not by an empty
    COLS: a real table is also skipped while a dependency is still a stub.
    """
    skipped: set[str] = set()
    for name, module in list(SILVER_TABLES.items()):
        proxy = ModuleType(module.__name__)
        for attr in ("COLS", "PK", "CHECKS"):
            if hasattr(module, attr):
                setattr(proxy, attr, getattr(module, attr))

        def build(ctx, _name=name, _module=module):
            try:
                return _module.build(ctx)
            except NotImplementedError:
                skipped.add(_name)
                raise

        proxy.build = build
        monkeypatch.setitem(SILVER_TABLES, name, proxy)
    return skipped


def _assert_skips_exactly_the_not_implemented(monkeypatch) -> set[str]:
    skipped = _record_skips(monkeypatch)
    built = set(build_silver())
    assert not skipped & built
    assert built == set(SILVER_TABLES) - skipped
    assert set(_stub_names()) <= skipped  # a placeholder (empty COLS) is always skipped
    return skipped


def test_core_fingerprints_unchanged_by_refactor(bronze) -> None:
    prints = build_silver()
    core = {k: (v.rows, v.sha256) for k, v in prints.items() if k in CORE_FINGERPRINTS}
    assert core == CORE_FINGERPRINTS


def test_every_registered_module_declares_cols_and_pk() -> None:
    for name, module in SILVER_TABLES.items():
        spec = schemas.table_spec(name, module)
        if not spec.cols:
            assert spec.pk == []  # stub placeholders until T4/T5
        else:
            assert spec.pk and set(spec.pk) <= set(spec.cols)


def test_core_tables_are_not_stubs() -> None:
    assert not set(CORE_FINGERPRINTS) & set(_stub_names())


def test_shared_files_have_no_per_table_entries() -> None:
    for banned in ("TABLE_COLS", "PRIMARY_KEYS", "TABLE_CHECKS"):
        assert not hasattr(schemas, banned)


def _stub_module() -> ModuleType:
    mod = ModuleType("fake_stub")
    mod.COLS, mod.PK = {}, []

    def build(ctx):
        raise NotImplementedError("silver.fake_stub")

    mod.build = build
    return mod


def test_unimplemented_tables_stay_skipped(bronze, monkeypatch) -> None:
    monkeypatch.setitem(SILVER_TABLES, "fake_stub", _stub_module())  # nothing depends on it
    assert "fake_stub" in _stub_names()
    skipped = _assert_skips_exactly_the_not_implemented(monkeypatch)
    assert "fake_stub" in skipped


def test_stub_checks_survive_a_stub_becoming_implemented(bronze, monkeypatch) -> None:
    monkeypatch.setitem(SILVER_TABLES, "fake_stub", _stub_module())
    monkeypatch.setitem(SILVER_TABLES, "fake_stub", _fake_module())  # the stub is filled in
    assert "fake_stub" not in _stub_names()
    assert build_silver()["fake_stub"].rows == 20
    test_every_registered_module_declares_cols_and_pk()
    skipped = _assert_skips_exactly_the_not_implemented(monkeypatch)
    assert "fake_stub" not in skipped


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


# --- guards and extension points ---------------------------------------------
def test_built_module_with_empty_cols_or_pk_fails_naming_module(bronze, monkeypatch) -> None:
    mod = _fake_module(COLS={}, PK=[], build=lambda ctx: pl.DataFrame())
    mod.__name__ = "fake_table"
    monkeypatch.setitem(SILVER_TABLES, "fake_table", mod)
    with pytest.raises(SilverValidationError, match="fake_table.*COLS or PK is empty"):
        build_silver()


def test_dependent_table_is_skipped_while_its_dependency_is_a_stub(bronze, monkeypatch) -> None:
    def _stub_build(ctx):
        raise NotImplementedError("silver.fake_stub")

    def _dependent_build(ctx):
        if "fake_stub" not in ctx.tables:
            raise NotImplementedError("silver.fake_dep needs fake_stub")
        raise AssertionError("must not run")

    stub = _fake_module(COLS={}, PK=[], build=_stub_build)
    dep = _fake_module(build=_dependent_build)
    monkeypatch.setitem(SILVER_TABLES, "fake_stub", stub)
    monkeypatch.setitem(SILVER_TABLES, "fake_dep", dep)
    built = build_silver()
    assert "fake_stub" not in built and "fake_dep" not in built
    assert set(CORE_FINGERPRINTS) <= set(built)


def test_bronze_helpers_are_discovered(data_dir, tmp_path, monkeypatch) -> None:
    from fpl_intel.ingest.bronze import list_runs

    from . import conftest

    code = "\n".join(
        [
            "from tests.transform.conftest import BASE, _resp",
            "def write(run):",
            "    run.write('extra.json', _resp(BASE + '/extra/', {'ok': 1}))",
            "",
        ]
    )
    (tmp_path / "bronze_extra.py").write_text(code, encoding="utf-8")
    monkeypatch.setattr(conftest, "BRONZE_HELPER_DIR", tmp_path)
    write_run()
    (run,) = list_runs()
    assert any("extra.json" in str(f) for f in run.files)
