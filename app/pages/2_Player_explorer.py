"""Player explorer: filter, sort, and chart a player's per-match history."""

import polars as pl
import streamlit as st

from fpl_intel.report import data_access as da

st.set_page_config(page_title="Player explorer", layout="wide")
st.title("Player explorer")
st.caption(
    "Read-only view of stored data. It never acts on your FPL account; "
    "any transfer or lineup change is made by you on the official site."
)
st.caption(f"Data source: players: {da.source('players')}; player_gw: {da.source('player_gw')}")

players = da.players().join(
    da.teams().select("team_id", pl.col("short_name").alias("club")), on="team_id", how="left"
)
lo_all, hi_all = players["now_cost"].min() / 10, players["now_cost"].max() / 10

with st.sidebar:
    positions = st.multiselect("Position", ["GKP", "DEF", "MID", "FWD"], key="positions")
    clubs = st.multiselect("Club", sorted(players["club"].unique().to_list()), key="clubs")
    price_range = st.slider(
        "Price (m)", float(lo_all), float(hi_all), (float(lo_all), float(hi_all)), 0.1, key="price"
    )

f = players.filter(
    (pl.col("now_cost") >= round(price_range[0] * 10))
    & (pl.col("now_cost") <= round(price_range[1] * 10))
)
if positions:
    f = f.filter(pl.col("position").is_in(positions))
if clubs:
    f = f.filter(pl.col("club").is_in(clubs))

st.write(f"{f.height} players")
show = f.select(
    "web_name", "club", "position",
    (pl.col("now_cost") / 10).alias("price"),
    "total_points", "minutes", "goals_scored", "assists", "expected_goals", "expected_assists",
    "ict_index", "form", "points_per_game", "selected_by_percent", "status",
).sort("total_points", descending=True)  # fmt: skip
st.dataframe(show, hide_index=True, width="stretch")

st.subheader("Match history")
if f.is_empty():
    st.info("No players match the filters.")
else:
    names = {r["player_id"]: f"{r['web_name']} ({r['club']})" for r in f.iter_rows(named=True)}
    pid = st.selectbox("Player", list(names), format_func=names.get, key="player")
    hist = da.player_gw(pid).sort("kickoff_time")
    if hist.is_empty():
        st.info("No match history stored for this player.")
    else:
        st.caption(f"{hist.height} matches")
        st.bar_chart(hist.select("gw", "total_points").to_pandas(), x="gw", y="total_points")
        st.line_chart(
            hist.select("gw", "expected_goals", "expected_assists").to_pandas(),
            x="gw",
            y=["expected_goals", "expected_assists"],
        )
        st.bar_chart(hist.select("gw", "minutes").to_pandas(), x="gw", y="minutes")
        st.dataframe(
            hist.select(
                "gw", "opponent_team_id", "was_home", "minutes", "total_points",
                "expected_goals", "expected_assists", "goals_scored", "assists",
            ),
            hide_index=True,
            width="stretch",
        )  # fmt: skip
