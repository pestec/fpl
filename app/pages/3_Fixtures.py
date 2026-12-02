"""Fixtures: list by gw with difficulty and results."""

import polars as pl
import streamlit as st

from fpl_intel.report import data_access as da

st.set_page_config(page_title="Fixtures", layout="wide")
st.title("Fixtures")
st.caption(
    "Read-only view of stored data. It never acts on your FPL account; "
    "any transfer or lineup change is made by you on the official site."
)
st.caption(f"Data source: fixtures: {da.source('fixtures')}; teams: {da.source('teams')}")

teams = da.teams()
short = dict(zip(teams["team_id"], teams["short_name"], strict=True))
fx = da.fixtures().filter(pl.col("gw").is_not_null())
gw_min, gw_max = int(fx["gw"].min()), int(fx["gw"].max())

with st.sidebar:
    club = st.multiselect("Club", sorted(short.values()), key="clubs")
    gw_range = st.slider("Gameweeks", gw_min, gw_max, (gw_min, gw_max), key="gws")

f = fx.filter(pl.col("gw").is_between(*gw_range))
if club:
    ids = [i for i, s in short.items() if s in club]
    f = f.filter(pl.col("team_h").is_in(ids) | pl.col("team_a").is_in(ids))
f = f.sort("gw", "kickoff_time", "fixture_id")

st.write(f"{f.height} fixtures")

rows = f.to_dicts()
table = pl.DataFrame(
    {
        "gw": [r["gw"] for r in rows],
        "kickoff": [r["kickoff_time"] for r in rows],
        "home": [short[r["team_h"]] for r in rows],
        "away": [short[r["team_a"]] for r in rows],
        "result": [
            f"{r['team_h_score']} - {r['team_a_score']}"
            if r["finished"] and r["team_h_score"] is not None
            else ""
            for r in rows
        ],
        "home difficulty": [r["team_h_difficulty"] for r in rows],
        "away difficulty": [r["team_a_difficulty"] for r in rows],
    },
    schema_overrides={"gw": pl.Int32, "kickoff": pl.Datetime("us", "UTC")},
)
st.dataframe(table, hide_index=True, width="stretch")
