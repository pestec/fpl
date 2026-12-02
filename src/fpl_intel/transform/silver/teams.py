"""silver.teams from the latest bootstrap-static `teams`."""

from __future__ import annotations

import polars as pl

from fpl_intel.transform.context import BuildContext, extract
from fpl_intel.transform.schemas import (
    I32,
    UTF8,
    SilverValidationError,
    check_unique,
    col,
    fail,
)

_STRENGTH = [
    "strength_attack_home",
    "strength_attack_away",
    "strength_defence_home",
    "strength_defence_away",
    "strength_overall_home",
    "strength_overall_away",
]

COLS = {
    "team_id": col(I32, src="id"),
    "code": col(I32),
    "name": col(UTF8),
    "short_name": col(UTF8),
    # The recorded API returns strength=null (the field is deprecated), so it is nullable.
    # The key itself is still required: a response without it raises.
    "strength": col(I32, nullable=True),
    **{n: col(I32) for n in _STRENGTH},
    "bronze_run_ts": col(UTF8, src=None),
}
PK = ["team_id"]


def _check_teams(df: pl.DataFrame, tables: dict) -> None:
    if df.height != 20:
        fail("teams", "exactly 20 teams", f"got {df.height}")
    check_unique("teams", df, ["short_name"])


CHECKS = [_check_teams]


def build(ctx: BuildContext) -> pl.DataFrame:
    run, boot = ctx.latest_json("teams", "bootstrap-static.json")
    if "teams" not in boot:
        raise SilverValidationError("teams", "missing required API field", "'teams'")
    return extract("teams", COLS, boot["teams"], {"bronze_run_ts": lambda _: run.run_ts})
