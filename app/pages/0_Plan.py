"""Plan: every activity in docs/tracker.md, its agent, and your notes."""

import polars as pl
import streamlit as st

from fpl_intel.backlog.items import BacklogConflictError
from fpl_intel.backlog.tracker import file_hash, parse_tracker, save_notes, tracker_df
from fpl_intel.paths import docs_root

st.set_page_config(page_title="Plan", layout="wide")
st.title("Plan")
st.caption(
    "Notes are saved to docs/tracker.md; tech-lead reads them before each step and replies "
    "after '→ tech-lead:'."
)

ROOT = docs_root()
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

items, warnings = parse_tracker(ROOT)
sha = file_hash(ROOT)
for w in warnings:
    st.warning(w)
df = tracker_df(items)
if df.is_empty():
    st.info("No activities found in docs/tracker.md.")
    st.stop()

agents = sorted(df["agent"].unique().to_list())
pick = st.selectbox("Agent", ["All", *agents], key="agent_filter")
if pick != "All":
    df = df.filter(pl.col("agent") == pick)

n = lambda *s: df.filter(pl.col("status").is_in(s)).height  # noqa: E731
c1, c2, c3, c4 = st.columns(4)
c1.metric("Done", n("done"))
c2.metric("In progress", n("in-progress"))
c3.metric("Waiting on you", n("waiting-owner"))
c4.metric("Remaining", n("next", "planned"))

waiting = df.filter(pl.col("status") == "waiting-owner")
with st.container(border=True):
    st.subheader("Waiting on you")
    if waiting.is_empty():
        st.write("Nothing needs your decision.")
    for r in waiting.iter_rows(named=True):
        st.markdown(f"**{r['id']}** {r['title']}" + (f" ({r['ref']})" if r["ref"] else ""))


def section(key: str, heading: str, sub: pl.DataFrame) -> None:
    st.header(heading)
    if sub.is_empty():
        st.write("None.")
        return
    view = sub.select(
        pl.col("id").alias("ID"), pl.col("title").alias("Activity"),
        pl.col("agent").alias("Agent"), pl.col("status").alias("Status"),
        pl.col("ref").alias("Ref"), pl.col("notes").alias("Your notes"),
    ).to_pandas()
    edited = st.data_editor(
        view, key=f"ed_{key}", hide_index=True, use_container_width=True,
        disabled=["ID", "Activity", "Agent", "Status", "Ref"],
    )
    if st.button("Save notes", key=f"save_{key}"):
        orig = dict(zip(view["ID"], view["Your notes"], strict=True))
        new = dict(zip(edited["ID"], edited["Your notes"].fillna(""), strict=True))
        changes = {k: v for k, v in new.items() if v != orig[k]}
        try:
            count = save_notes(ROOT, changes, sha)
            st.session_state["flash"] = f"Saved {count} note(s) to docs/tracker.md."
            st.rerun()
        except BacklogConflictError:
            st.error("docs/tracker.md changed on disk since this page loaded. Reload, then save.")


section("done", "Done", df.filter(pl.col("status") == "done"))
section(
    "active", "In progress and waiting",
    df.filter(pl.col("status").is_in(["in-progress", "waiting-owner"])),
)
st.title("Remaining")
rem = df.filter(pl.col("status").is_in(["next", "planned"]))
for sec in rem["section"].unique(maintain_order=True).to_list():
    sub = rem.filter(pl.col("section") == sec)
    section("rem_" + sec, sec.replace("Remaining: ", "").capitalize(), sub)
