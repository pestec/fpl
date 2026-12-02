"""silver.top100_picks: the top-N managers' picks, unioned across full runs (silver contract v1.1).

Each bronze run holds one gw of picks for the entries of its own standings pages (bronze section 3).
Per gw the later run wins. No manager or team names are kept.
"""

from __future__ import annotations

import logging
import re

import polars as pl

from fpl_intel.ingest.bronze import RunInfo, list_runs
from fpl_intel.paths import load_source_settings
from fpl_intel.transform.context import BuildContext, extract, read_json
from fpl_intel.transform.schemas import BOOL, I32, UTF8, col, fail
from fpl_intel.transform.silver._entry import req, rules

T = "top100_picks"
log = logging.getLogger("fpl_intel.silver")

COLS = {
    "gw": col(I32, src="gw"),
    "entry_id": col(I32, src="entry_id"),
    "overall_rank": col(I32, src="overall_rank"),
    "slot": col(I32, src="slot"),
    "player_id": col(I32, src="player_id"),
    "multiplier": col(I32, src="multiplier"),
    "is_captain": col(BOOL, src="is_captain"),
    "is_vice_captain": col(BOOL, src="is_vice_captain"),
    "active_chip": col(UTF8, nullable=True, src="active_chip"),
    "event_transfers": col(I32, src="event_transfers"),
    "event_transfers_cost": col(I32, src="event_transfers_cost"),
    "bronze_run_ts": col(UTF8, src="bronze_run_ts"),
}
PK = ["gw", "entry_id", "player_id"]

_PAGE = re.compile(r"^top100/standings/(\d+)\.json$")


def top_n() -> int:
    return int(load_source_settings("fpl")["top_n"])


def _check_top100(df: pl.DataFrame, tables: dict) -> None:
    if df.height == 0:
        fail(T, "must not be empty")
    size = rules()["squad"]["size"]
    per_entry = df.group_by("gw", "entry_id").agg(
        pl.len().alias("n"), pl.col("is_captain").sum().alias("captains")
    )
    bad = per_entry.filter(pl.col("n") != size)
    if bad.height:
        fail(T, f"every (gw, entry_id) needs {size} rows", f"{bad.head(5).rows()}")
    bad = per_entry.filter(pl.col("captains") != 1)
    if bad.height:
        fail(T, "exactly one captain per entry", f"{bad.head(5).rows()}")
    cap = top_n()
    per_gw = per_entry.group_by("gw").agg(pl.len().alias("entries"))
    bad = per_gw.filter(pl.col("entries") > cap)
    if bad.height:
        fail(T, f"more than top_n={cap} entries in a gw", f"{bad.rows()}")
    if "players" in tables:
        unknown = set(df["player_id"].to_list()) - set(tables["players"]["player_id"].to_list())
        if unknown:
            fail(T, "player_id not in players", f"{sorted(unknown)[:10]}")


CHECKS = [_check_top100]


def _standings_entries(run: RunInfo) -> list[tuple[int, int]]:
    """(entry_id, rank) in page order, de-duplicated by entry id, capped at top_n."""
    pages = sorted(
        (int(m.group(1)), rel) for rel in run.files if (m := _PAGE.match(rel)) is not None
    )
    seen: dict[int, int] = {}
    for _, rel in pages:
        body = read_json(run.path / rel)
        results = req(T, req(T, body, "standings", rel), "results", rel)
        for rec in results:
            eid = int(req(T, rec, "entry", rel))
            if eid not in seen:
                seen[eid] = int(req(T, rec, "rank", rel))
    return list(seen.items())[: top_n()]


def _run_records(run: RunInfo, entries: list[tuple[int, int]]) -> list[dict] | None:
    """Flat records for one run, or None when an incomplete run lacks picks files."""
    missing = [eid for eid, _ in entries if f"top100/picks/{eid}.json" not in run.files]
    if missing:
        if run.complete:
            fail(T, "standings entry without a picks file in a complete run", f"{missing[:5]}")
        log.warning(
            "silver.%s: run %s is incomplete (no picks for %d), skipped",
            T,
            run.run_ts,
            len(missing),
        )
        return None
    records: list[dict] = []
    gws: set[int] = set()
    for eid, rank in entries:
        rel = f"top100/picks/{eid}.json"
        body = read_json(run.path / rel)
        hist = req(T, body, "entry_history", rel)
        gw = req(T, hist, "event", rel)
        gws.add(gw)
        common = {
            "gw": gw,
            "entry_id": eid,
            "overall_rank": rank,
            "active_chip": req(T, body, "active_chip", rel),
            "event_transfers": req(T, hist, "event_transfers", rel),
            "event_transfers_cost": req(T, hist, "event_transfers_cost", rel),
            "bronze_run_ts": run.run_ts,
        }
        for pick in req(T, body, "picks", rel):
            records.append(
                {
                    **common,
                    "slot": req(T, pick, "position", rel),
                    "player_id": req(T, pick, "element", rel),
                    "multiplier": req(T, pick, "multiplier", rel),
                    "is_captain": req(T, pick, "is_captain", rel),
                    "is_vice_captain": req(T, pick, "is_vice_captain", rel),
                }
            )
    if len(gws) > 1:
        fail(T, "one run must hold one gw", f"run {run.run_ts}: {sorted(gws)}")
    return records


def build(ctx: BuildContext) -> pl.DataFrame:
    by_gw: dict[int, list[dict]] = {}
    found = False
    for run in list_runs():  # ascending run_ts: a later run replaces the same gw
        entries = _standings_entries(run)
        if not entries:
            continue
        found = True
        records = _run_records(run, entries)
        if records:
            by_gw[records[0]["gw"]] = records
    if not found:
        fail(T, "bronze input missing", "top100/standings/*.json")
    records = [r for gw in sorted(by_gw) for r in by_gw[gw]]
    return extract(T, COLS, records)
