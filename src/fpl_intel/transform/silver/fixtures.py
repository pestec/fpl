"""silver.fixtures from the latest fixtures.json (the per-fixture `stats` array is dropped)."""

from __future__ import annotations

import polars as pl

from fpl_intel.transform.context import BuildContext, extract


def build(ctx: BuildContext) -> pl.DataFrame:
    run, fixtures = ctx.latest_json("fixtures", "fixtures.json")
    return extract("fixtures", fixtures, {"bronze_run_ts": lambda _: run.run_ts})
