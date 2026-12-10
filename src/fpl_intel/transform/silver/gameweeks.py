"""silver.gameweeks from bootstrap-static `events` plus per-GW fixture counts from fixtures.json."""

from __future__ import annotations

from collections import Counter

import polars as pl

from fpl_intel.transform.context import BuildContext, extract
from fpl_intel.transform.schemas import (
    BOOL,
    I32,
    TS,
    UTF8,
    SilverValidationError,
    col,
    fail,
)

COLS = {
    "gw": col(I32, src="id"),
    "name": col(UTF8),
    "deadline_time": col(TS),
    "finished": col(BOOL),
    "data_checked": col(BOOL),
    "is_previous": col(BOOL),
    "is_current": col(BOOL),
    "is_next": col(BOOL),
    "n_fixtures": col(I32, src=None),
    "total_players": col(I32, src=None),
    "bronze_run_ts": col(UTF8, src=None),
}
PK = ["gw"]


def _check_gameweeks(df: pl.DataFrame, tables: dict) -> None:
    if df["total_players"].min() < 1 or df["total_players"].n_unique() != 1:
        fail("gameweeks", "total_players is one positive value on every row", "")
    if df.height != 38:
        fail("gameweeks", "exactly 38 gameweeks", f"got {df.height}")
    for flag in ("is_current", "is_next"):
        if int(df[flag].sum()) > 1:
            fail("gameweeks", f"at most one {flag}", f"got {int(df[flag].sum())}")


CHECKS = [_check_gameweeks]


def build(ctx: BuildContext) -> pl.DataFrame:
    run, boot = ctx.latest_json("gameweeks", "bootstrap-static.json")
    if "events" not in boot:
        raise SilverValidationError("gameweeks", "missing required API field", "'events'")
    total = boot.get("total_players")
    if not isinstance(total, int) or isinstance(total, bool) or total < 1:
        raise SilverValidationError(
            "gameweeks", "bootstrap total_players must be a positive int", repr(total)
        )
    _, fixtures = ctx.latest_json("gameweeks", "fixtures.json")
    counts = Counter(f.get("event") for f in fixtures if f.get("event") is not None)
    return extract(
        "gameweeks",
        COLS,
        boot["events"],
        {
            "n_fixtures": lambda rec: counts.get(rec["id"], 0),
            "total_players": lambda _: total,
            "bronze_run_ts": lambda _: run.run_ts,
        },
    )
