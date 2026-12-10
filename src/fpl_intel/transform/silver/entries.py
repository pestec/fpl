"""silver.entries: one row per team in silver (silver contract v1.2).

Only what the platform needs to list and label a team. No manager names, region or any other
personal field from `entry.json` is copied here: they stay in bronze only (privacy).
"""

from __future__ import annotations

import re

import polars as pl

from fpl_intel.ingest.bronze import latest_files_glob
from fpl_intel.transform.context import BuildContext, extract
from fpl_intel.transform.schemas import I32, UTF8, col, fail
from fpl_intel.transform.silver._entry import req

T = "entries"

COLS = {
    "team_id": col(I32, src=None),
    "team_name": col(UTF8, src="name"),  # the FPL team name only
    "started_event": col(I32),
    "last_picks_gw": col(I32, src=None),
    "bronze_run_ts": col(UTF8, src=None),
}
PK = ["team_id"]


def _check_entries(df: pl.DataFrame, tables: dict) -> None:
    if df.height == 0:
        fail(T, "must not be empty")
    if (df["team_id"] <= 0).any():
        fail(T, "team_id must be positive")
    for other in ("my_entry_gw", "my_squad"):  # the same teams in every per-team table
        if other in tables:
            extra = set(df["team_id"].to_list()) ^ set(tables[other]["team_id"].to_list())
            if extra:
                fail(T, f"teams differ from silver.{other}", f"{sorted(extra)}")


CHECKS = [_check_entries]


def _last_picks_gw(tid: int) -> int:
    """Highest gw with a stored picks file (a Free Hit gw counts: this is what bronze holds)."""
    pattern = re.compile(rf"entry/{tid}/picks/(\d+)\.json")
    gws = [
        int(m.group(1))
        for rel in latest_files_glob(f"entry/{tid}/picks/*.json")
        if (m := pattern.fullmatch(rel))
    ]
    if not gws:
        fail(T, "bronze input missing", f"entry/{tid}/picks/*.json")
    return max(gws)


def build(ctx: BuildContext) -> pl.DataFrame:
    records, runs = [], {}
    for tid in ctx.team_ids():
        run, entry = ctx.latest_json(T, f"entry/{tid}/entry.json")
        if req(T, entry, "id", "entry.json") != tid:
            fail(T, "entry.json id does not match the team id", f"{entry['id']} != {tid}")
        records.append(entry)
        runs[tid] = run.run_ts
    computed = {
        "team_id": lambda rec: rec["id"],
        "last_picks_gw": lambda rec: _last_picks_gw(rec["id"]),
        "bronze_run_ts": lambda rec: runs[rec["id"]],
    }
    return extract(T, COLS, records, computed)
