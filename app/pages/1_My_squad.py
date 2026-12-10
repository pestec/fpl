"""My squad: the 15 players of the configured team."""

import polars as pl
import streamlit as st

from fpl_intel.report import data_access as da

st.set_page_config(page_title="My squad", layout="wide")
st.title("My squad")
st.caption(
    "Read-only view of stored data. It never acts on your FPL account; "
    "any transfer or lineup change is made by you on the official site."
)
st.caption(f"Data source: entry_squad: {da.source('entry_squad')}; players: {da.source('players')}")

PENDING = "pending (T5)"
squad = da.entry_squad()
if squad.is_empty():
    st.info("No squad stored yet for this team.")
    st.stop()
players = da.players().select("player_id", "web_name", "status", "news")
clubs = da.teams().select(pl.col("team_id").alias("club_id"), pl.col("short_name").alias("club"))
df = (
    squad.join(players, on="player_id", how="left")
    .join(clubs, on="club_id", how="left")
    .sort("slot")
)

st.write(f"Team {da.team_id()}, GW{squad['gw'][0]} picks")


def money(col: str) -> list[str]:
    return [PENDING if v is None else f"{v / 10:.1f}" for v in df[col]]


role = [
    "captain" if c else "vice" if v else ""
    for c, v in zip(df["is_captain"], df["is_vice_captain"], strict=True)
]
table = pl.DataFrame(
    {
        "slot": df["slot"],
        "lineup": ["XI" if s <= 11 else f"bench {s - 11}" for s in df["slot"]],
        "player": df["web_name"],
        "position": df["position"],
        "club": df["club"],
        "role": role,
        "price (now)": [f"{v / 10:.1f}" for v in df["now_cost"]],
        "purchase price": money("purchase_price"),
        "sell price": money("sell_price"),
        "status": df["status"],
        "news": df["news"],
    }
)
st.dataframe(table, hide_index=True, width="stretch")
