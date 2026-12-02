"""silver.top100_picks from the recorded standings and picks. Offline."""

from __future__ import annotations

import copy

import polars as pl
import pytest

from fpl_intel.ingest.bronze import BronzeRun
from fpl_intel.transform.build import build_silver
from fpl_intel.transform.context import BuildContext
from fpl_intel.transform.schemas import SilverValidationError, table_spec, validate
from fpl_intel.transform.silver import players, top100_picks

from .bronze_entry import BASE, resp
from .bronze_top100 import load

ENTRIES = [5333454, 54837, 54864]
SPEC = table_spec("top100_picks", top100_picks)
RUN1 = "20261202T070000Z"  # the run written by the `bronze` fixture


def picks_for(eid: int, gw: int = 13) -> dict:
    body = copy.deepcopy(load(f"entry/{eid}/event/13/picks.json"))
    body["entry_history"]["event"] = gw
    return body


def standings(entries: list[int], page: int = 1, has_next: bool = False) -> dict:
    body = copy.deepcopy(load("leagues-classic/314/standings/page-1.json"))
    template = body["standings"]["results"][0]
    results = []
    for i, eid in enumerate(entries):
        rec = copy.deepcopy(template)
        rec.update(entry=eid, rank=i + 1)
        results.append(rec)
    body["standings"].update(results=results, page=page, has_next=has_next)
    return body


def write_top100_run(
    run_ts: str,
    *,
    pages: list[list[int]] | None = None,
    gw: int = 13,
    patch=None,
    skip_picks: tuple[int, ...] = (),
    fail_run: bool = False,
) -> None:
    pages = pages if pages is not None else [ENTRIES]
    with BronzeRun("fpl", gw, run_ts, "full", 312597) as run:
        for n, entries in enumerate(pages, start=1):
            body = standings(entries, n, has_next=n < len(pages))
            run.write(f"top100/standings/{n}.json", resp(f"{BASE}/standings/{n}", body))
        for eid in {e for page in pages for e in page}:
            if eid in skip_picks:
                continue
            body = picks_for(eid, gw)
            if patch:
                patch(eid, body)
            run.write(f"top100/picks/{eid}.json", resp(f"{BASE}/picks/{eid}", body))
        if fail_run:
            run.record_error(f"{BASE}/x", "boom", 5)


def built() -> pl.DataFrame:
    ctx = BuildContext()
    ctx.tables["players"] = players.build(ctx)
    return top100_picks.build(ctx)


def checked(df: pl.DataFrame | None = None) -> pl.DataFrame:
    ctx = BuildContext()
    ctx.tables["players"] = players.build(ctx)
    return validate(SPEC, (built() if df is None else df).sort(SPEC.pk), ctx.tables)


def test_recorded_rows_and_shape(bronze) -> None:
    df = checked()
    assert df.height == 45 and df.columns == list(top100_picks.COLS)
    assert df.group_by("gw", "entry_id").len()["len"].to_list() == [15, 15, 15]
    assert set(df["gw"]) == {13} and set(df["entry_id"]) == set(ENTRIES)
    assert df.schema["entry_id"] == pl.Int32 and df.schema["is_captain"] == pl.Boolean
    assert df.schema["active_chip"] == pl.Utf8
    assert df.filter(pl.col("is_captain")).group_by("entry_id").len()["len"].to_list() == [1, 1, 1]


def test_overall_rank_from_standings_and_no_names(bronze) -> None:
    df = built()
    ranks = dict(df.select("entry_id", "overall_rank").unique().iter_rows())
    assert ranks == {5333454: 1, 54837: 2, 54864: 3}
    assert not [c for c in df.columns if "name" in c]
    assert df.select(pl.col(pl.Utf8)).unique().height > 0
    assert "REDACTED" not in "".join(df.write_csv())


def test_full_build_includes_table(bronze) -> None:
    prints = build_silver()
    assert prints["top100_picks"].rows == 45


def test_fewer_entries_than_top_n_passes_when_equal_to_standings(bronze) -> None:
    assert top100_picks.top_n() == 100 and checked().height == 45


def test_deduplicated_standings_count(bronze) -> None:
    # page 2 repeats an entry: 3 distinct entries, so exactly 3 entries per gw
    write_top100_run("20261203T070000Z", pages=[ENTRIES[:2], [ENTRIES[1], ENTRIES[2]]])
    df = checked()
    assert df.select("entry_id").unique().height == 3 and df.height == 45


def test_top_n_caps_entries(bronze, monkeypatch) -> None:
    monkeypatch.setattr(top100_picks, "top_n", lambda: 2)
    write_top100_run("20261203T070000Z")
    df = built()
    assert sorted(df["entry_id"].unique()) == sorted(ENTRIES[:2])
    checked(df)


def test_more_than_top_n_entries_fails(bronze, monkeypatch) -> None:
    df = built()
    monkeypatch.setattr(top100_picks, "top_n", lambda: 2)
    with pytest.raises(SilverValidationError, match="more than top_n"):
        checked(df)


def test_complete_run_missing_picks_fails(bronze) -> None:
    write_top100_run("20261203T070000Z", skip_picks=(54837,))
    with pytest.raises(SilverValidationError, match="without a picks file"):
        built()


def test_incomplete_run_missing_picks_is_skipped(bronze) -> None:
    write_top100_run("20261203T070000Z", skip_picks=(54837,), fail_run=True)
    df = built()
    assert set(df["bronze_run_ts"]) == {RUN1}


def test_not_fifteen_picks_fails(bronze) -> None:
    def drop(eid: int, body: dict) -> None:
        if eid == 54837:
            body["picks"].pop()

    write_top100_run("20261203T070000Z", patch=drop)
    with pytest.raises(SilverValidationError, match="needs 15 rows"):
        checked()


def test_two_captains_fails(bronze) -> None:
    def two(eid: int, body: dict) -> None:
        for p in body["picks"][:2]:
            p["is_captain"] = True

    write_top100_run("20261203T070000Z", patch=two)
    with pytest.raises(SilverValidationError, match="one captain"):
        checked()


def test_unknown_player_fails(bronze) -> None:
    def alien(eid: int, body: dict) -> None:
        body["picks"][0]["element"] = 99999

    write_top100_run("20261203T070000Z", patch=alien)
    with pytest.raises(SilverValidationError, match="not in players"):
        checked()


def test_missing_key_fails_loudly(bronze) -> None:
    def drop(eid: int, body: dict) -> None:
        del body["entry_history"]["event_transfers_cost"]

    write_top100_run("20261203T070000Z", patch=drop)
    with pytest.raises(SilverValidationError, match="missing required API field"):
        built()


def test_run_with_two_gws_fails(bronze) -> None:
    def other(eid: int, body: dict) -> None:
        if eid == 54837:
            body["entry_history"]["event"] = 12

    write_top100_run("20261203T070000Z", patch=other)
    with pytest.raises(SilverValidationError, match="one gw"):
        built()


def test_no_top100_bronze_fails_loudly(data_dir) -> None:
    with BronzeRun("fpl", 13, "20261202T070000Z", "daily", 312597):
        pass
    with pytest.raises(SilverValidationError, match="bronze input missing"):
        built()


def test_union_across_runs_later_run_wins_per_gw(bronze) -> None:
    write_top100_run("20261203T070000Z", gw=14)

    def changed(eid: int, body: dict) -> None:
        body["picks"][0]["multiplier"] = 3

    write_top100_run("20261204T070000Z", gw=13, patch=changed)
    df = built()
    assert sorted(df["gw"].unique()) == [13, 14] and df.height == 90
    gw13 = df.filter(pl.col("gw") == 13)
    assert set(gw13["bronze_run_ts"]) == {"20261204T070000Z"}  # replaced, not merged with run 1
    assert (gw13.filter(pl.col("slot") == 1)["multiplier"] == 3).all()
    assert set(df.filter(pl.col("gw") == 14)["bronze_run_ts"]) == {"20261203T070000Z"}
    checked(df)


def test_later_run_with_fewer_entries_replaces_the_gw(bronze) -> None:
    write_top100_run("20261203T070000Z", pages=[ENTRIES[:2]])
    df = built()
    assert df.height == 30 and set(df["bronze_run_ts"]) == {"20261203T070000Z"}


def test_deterministic(bronze) -> None:
    write_top100_run("20261203T070000Z", gw=14)
    a, b = build_silver(), build_silver()
    assert a["top100_picks"] == b["top100_picks"]
    assert a["top100_picks"].rows == 90
