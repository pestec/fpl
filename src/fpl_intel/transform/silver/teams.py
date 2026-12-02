"""silver.teams from the latest bootstrap-static `teams`."""

from __future__ import annotations

import polars as pl

from fpl_intel.transform.context import BuildContext, extract
from fpl_intel.transform.schemas import SilverValidationError


def build(ctx: BuildContext) -> pl.DataFrame:
    run, boot = ctx.latest_json("teams", "bootstrap-static.json")
    if "teams" not in boot:
        raise SilverValidationError("teams", "missing required API field", "'teams'")
    return extract("teams", boot["teams"], {"bronze_run_ts": lambda _: run.run_ts})
