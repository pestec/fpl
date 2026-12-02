"""silver.players from the latest bootstrap-static `elements`."""

from __future__ import annotations

import polars as pl

from fpl_intel.transform.context import BuildContext, extract
from fpl_intel.transform.schemas import SilverValidationError


def build(ctx: BuildContext) -> pl.DataFrame:
    run, boot = ctx.latest_json("players", "bootstrap-static.json")
    for key in ("elements", "element_types"):
        if key not in boot:
            raise SilverValidationError("players", "missing required API field", repr(key))
    try:
        positions = {t["id"]: t["singular_name_short"] for t in boot["element_types"]}
    except KeyError as exc:
        raise SilverValidationError("players", "missing required API field", str(exc)) from exc
    return extract(
        "players",
        boot["elements"],
        {
            "position": lambda rec: positions.get(rec["element_type"]),
            "bronze_run_ts": lambda _: run.run_ts,
        },
    )
