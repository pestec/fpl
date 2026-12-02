"""FPL Intel dashboard: entry page."""

import streamlit as st

from fpl_intel.report import data_access as da

st.set_page_config(page_title="FPL Intel", layout="wide")
st.title("FPL Intel")
st.caption(
    "Read-only view of stored data. It never acts on your FPL account; "
    "any transfer or lineup change is made by you on the official site."
)
st.write("Pages: My squad, Player explorer, Fixtures (sidebar).")
st.subheader("Data sources")
for t in da.TABLES:
    st.write(f"- `{t}`: {da.source(t)}")
