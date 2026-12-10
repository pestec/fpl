"""Silver per team: two teams, no leakage, entries table, skip rule, --team. Offline."""

from __future__ import annotations

import json
import logging

import polars as pl
import pytest

from fpl_intel.ingest.bronze import BronzeRun
from fpl_intel.paths import silver_dir
from fpl_intel.transform import build as build_mod
from fpl_intel.transform.build import build_silver
from fpl_intel.transform.schemas import SilverValidationError, table_spec
from fpl_intel.transform.silver import entries

from .bronze_entry import API, BASE, resp

DEFAULT, SYN, ABSENT = 312597, 99000001, 99000002
PERSONAL = {
    "player_first_name", "player_last_name", "player_region_id", "player_region_name",
    "player_region_iso_code_short", "player_region_iso_code_long", "joined_time",
    "first_name", "last_name", "region", "email",
}  # fmt: skip


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv("FPL_TEAM_ID", raising=False)


def write_team(run_ts: str, tid: int, *, skip: tuple[str, ...] = (), gw: int = 13) -> None:
    """One bronze run holding team `tid`'s recorded entry files (minus the `skip` names)."""
    base = f"entry/{tid}"
    with BronzeRun("fpl", gw, run_ts, "team", team_ids=[tid]) as run:
        for name in ("entry", "history", "transfers"):
            if name not in skip:
                body = json.loads((API / base / f"{name}.json").read_text(encoding="utf-8"))
                run.write(f"{base}/{name}.json", resp(f"{BASE}/{base}/", body))
        if "picks" in skip:
            return
        for g in range(1, 14):
            path = API / base / "event" / str(g) / "picks.json"
            body = json.loads(path.read_text(encoding="utf-8"))
            run.write(f"{base}/picks/{g}.json", resp(f"{BASE}/{base}/event/{g}/picks/", body))


def read(name: str) -> pl.DataFrame:
    return pl.read_parquet(silver_dir() / f"{name}.parquet")


@pytest.fixture
def single(bronze) -> dict[str, pl.DataFrame]:
    build_silver()
    return {n: read(n) for n in ("entry_squad", "entry_gw", "entries")}


def test_two_teams_no_leakage(single) -> None:
    write_team("20261202T080000Z", SYN)
    build_silver()
    squad, hist, ent = read("entry_squad"), read("entry_gw"), read("entries")
    assert squad.select("team_id", "player_id").is_unique().all()
    assert hist.select("team_id", "gw").is_unique().all()
    assert sorted(squad["team_id"].unique()) == [DEFAULT, SYN]
    assert squad.group_by("team_id").len()["len"].to_list() == [15, 15]
    for name, df in (("entry_squad", squad), ("entry_gw", hist), ("entries", ent)):
        mine = df.filter(pl.col("team_id") == DEFAULT)
        assert mine.equals(single[name]), name
    assert ent.height == 2


def test_entries_columns_and_no_personal_fields(bronze) -> None:
    build_silver()
    df = read("entries")
    spec = table_spec("entries", entries)
    expected = ["team_id", "team_name", "started_event", "last_picks_gw", "bronze_run_ts"]
    assert list(spec.cols) == expected
    assert df.columns == expected
    assert not PERSONAL & set(df.columns)
    assert dict(df.schema) == {
        "team_id": pl.Int32,
        "team_name": pl.Utf8,
        "started_event": pl.Int32,
        "last_picks_gw": pl.Int32,
        "bronze_run_ts": pl.Utf8,
    }
    row = df.row(0, named=True)
    assert row["team_id"] == DEFAULT and row["last_picks_gw"] == 13
    assert spec.pk == ["team_id"]


def test_incomplete_non_default_team_skipped_and_logged(bronze, caplog) -> None:
    write_team("20261202T080000Z", SYN, skip=("history",))
    with caplog.at_level(logging.WARNING, logger="fpl_intel.silver"):
        build_silver()
    assert read("entries")["team_id"].to_list() == [DEFAULT]
    assert any(str(SYN) in r.message and "skipped" in r.message for r in caplog.records)


def test_default_team_missing_raises(bronze, monkeypatch) -> None:
    monkeypatch.setenv("FPL_TEAM_ID", str(ABSENT))  # the resolver's default has no bronze at all
    with pytest.raises(SilverValidationError):
        build_silver()


def test_default_team_incomplete_raises(bronze, monkeypatch) -> None:
    write_team("20261202T080000Z", SYN, skip=("history",))
    monkeypatch.setenv("FPL_TEAM_ID", str(SYN))  # default present but incomplete: not skipped
    with pytest.raises(SilverValidationError):
        build_silver()


def test_team_flag(bronze) -> None:
    write_team("20261202T080000Z", SYN)
    build_silver(teams=[SYN])
    assert read("entries").height == 2
    with pytest.raises(SilverValidationError, match=str(ABSENT)):
        build_silver(teams=[ABSENT])
    assert build_mod.main(["--team", str(SYN)]) == 0
    assert build_mod.main(["--team", str(ABSENT)]) == 1
    assert read("entries").height == 2  # a failed build leaves the previous silver


def test_rebuild_identical_and_gitkeep(bronze) -> None:
    write_team("20261202T080000Z", SYN)
    silver_dir().mkdir(parents=True, exist_ok=True)
    (silver_dir() / ".gitkeep").touch()
    first = build_silver()
    assert (silver_dir() / ".gitkeep").exists()
    second = build_silver()
    assert first == second and "entries" in first
    assert (silver_dir() / ".gitkeep").exists()
