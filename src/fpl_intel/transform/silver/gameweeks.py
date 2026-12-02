"""silver.gameweeks from bootstrap-static `events` plus per-GW fixture counts from fixtures.json."""

from __future__ import annotations

from collections import Counter

import polars as pl

from fpl_intel.transform.context import BuildContext, extract
from fpl_intel.transform.schemas import SilverValidationError


def build(ctx: BuildContext) -> pl.DataFrame:
    run, boot = ctx.latest_json("gameweeks", "bootstrap-static.json")
    if "events" not in boot:
        raise SilverValidationError("gameweeks", "missing required API field", "'events'")
    _, fixtures = ctx.latest_json("gameweeks", "fixtures.json")
    counts = Counter(f.get("event") for f in fixtures if f.get("event") is not None)
    return extract(
        "gameweeks",
        boot["events"],
        {
            "n_fixtures": lambda rec: counts.get(rec["id"], 0),
            "bronze_run_ts": lambda _: run.run_ts,
        },
    )
