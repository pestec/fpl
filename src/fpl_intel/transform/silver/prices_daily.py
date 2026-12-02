"""silver.prices_daily: one row per player per UTC date, from the latest bootstrap of each date."""

from __future__ import annotations

import polars as pl

from fpl_intel.ingest.bronze import all_files
from fpl_intel.transform.context import BuildContext, extract, read_json, run_ts_to_datetime
from fpl_intel.transform.schemas import DATE, F64, I32, TS, UTF8, SilverValidationError, col

COLS = {
    "snapshot_date": col(DATE, src=None),
    "snapshot_ts": col(TS, src=None),
    "player_id": col(I32, src="id"),
    "team_id": col(I32, src="team"),
    "now_cost": col(I32),
    "cost_change_event": col(I32),
    "cost_change_start": col(I32),
    "selected_by_percent": col(F64),
    "transfers_in_event": col(I32),
    "transfers_out_event": col(I32),
    "status": col(UTF8),
    "chance_of_playing_next_round": col(I32, nullable=True),
    "bronze_run_ts": col(UTF8, src=None),
}
PK = ["snapshot_date", "player_id"]  # uniqueness is enforced generically, so no CHECKS needed


def build(ctx: BuildContext) -> pl.DataFrame:
    latest_per_date = {}
    for run, path in all_files("bootstrap-static.json"):  # ascending: later run wins its date
        ts = run_ts_to_datetime(run.run_ts)
        latest_per_date[ts.date()] = (run, path, ts)
    if not latest_per_date:
        raise SilverValidationError("prices_daily", "bronze input missing", "bootstrap-static.json")
    frames = []
    for snap_date, (run, path, ts) in sorted(latest_per_date.items()):
        boot = read_json(path)
        if "elements" not in boot:
            raise SilverValidationError("prices_daily", "missing required API field", "'elements'")
        frames.append(
            extract(
                "prices_daily",
                COLS,
                boot["elements"],
                {
                    "snapshot_date": lambda _, d=snap_date: d,
                    "snapshot_ts": lambda _, t=ts: t,
                    "bronze_run_ts": lambda _, r=run: r.run_ts,
                },
            )
        )
    return pl.concat(frames)
