"""silver.my_entry_gw: one row per team per gameweek of the entry's history (silver contract)."""

from __future__ import annotations

import polars as pl

from fpl_intel.transform.context import BuildContext, extract
from fpl_intel.transform.schemas import I32, UTF8, col, fail
from fpl_intel.transform.silver._entry import req, rules

T = "my_entry_gw"

COLS = {
    "team_id": col(I32, src=None),
    "gw": col(I32, src="event"),
    "points": col(I32),
    "total_points": col(I32),
    "rank": col(I32, nullable=True),
    "overall_rank": col(I32),
    "bank": col(I32),
    "value": col(I32),
    "event_transfers": col(I32),
    "event_transfers_cost": col(I32),
    "points_on_bench": col(I32),
    "chip": col(UTF8, nullable=True, src=None),
    "bronze_run_ts": col(UTF8, src=None),
}
PK = ["team_id", "gw"]


def _check_contiguous(df: pl.DataFrame, tables: dict) -> None:
    """Per team: gw ascends without gaps (and starts at that team's started_event, in build)."""
    if df.height == 0:
        fail(T, "must not be empty")
    for tid in df["team_id"].unique(maintain_order=True).to_list():
        gws = df.filter(pl.col("team_id") == tid).sort("gw")["gw"].to_list()
        if gws != list(range(gws[0], gws[0] + len(gws))):
            fail(T, "gw must ascend without gaps", f"team {tid}: {gws}")


def _check_chips(df: pl.DataFrame, tables: dict) -> None:
    allowed = set(rules()["chips"]["names"])
    bad = set(df["chip"].drop_nulls().to_list()) - allowed
    if bad:
        fail(T, "unknown chip name", f"{sorted(bad)} not in {sorted(allowed)}")


CHECKS = [_check_contiguous, _check_chips]


def _team_rows(ctx: BuildContext, tid: int) -> pl.DataFrame:
    run, hist = ctx.latest_json(T, f"entry/{tid}/history.json")
    _, entry = ctx.latest_json(T, f"entry/{tid}/entry.json")
    if req(T, entry, "id", "entry.json") != tid:
        fail(T, "entry.json id does not match the team id", f"{entry['id']} != {tid}")
    started = req(T, entry, "started_event", "entry.json")
    current = req(T, hist, "current", "history.json")
    chips: dict[int, str] = {}
    for c in req(T, hist, "chips", "history.json"):
        ev = req(T, c, "event", "history.chips")
        if ev in chips:
            fail(T, "two chips in one gw", f"team {tid}: gw {ev}")
        chips[ev] = req(T, c, "name", "history.chips")
    df = extract(
        T,
        COLS,
        current,
        {
            "team_id": lambda _: tid,
            "chip": lambda rec: chips.get(rec["event"]),
            "bronze_run_ts": lambda _: run.run_ts,
        },
    )
    if df.height and df["gw"].min() != started:
        fail(
            T,
            "history must start at the entry's started_event",
            f"team {tid}: {df['gw'].min()} != {started}",
        )
    return df


def build(ctx: BuildContext) -> pl.DataFrame:
    return pl.concat([_team_rows(ctx, tid) for tid in ctx.team_ids()])
