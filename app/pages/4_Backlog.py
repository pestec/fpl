"""Backlog: what has been built, what is left, and a place to add ideas (contract: backlog.md)."""

import polars as pl
import streamlit as st

from fpl_intel.backlog import (
    AGENT_ROLES,
    BacklogConflictError,
    BacklogFormatError,
    ItemStatus,
    ItemType,
    PhaseStatus,
    Priority,
    TaskStatus,
    add_item,
    items_df,
    load_board,
    phase_summary_df,
    progress_df,
    tasks_df,
)
from fpl_intel.backlog.items import backlog_path
from fpl_intel.backlog.summary import apply_item_edits
from fpl_intel.paths import docs_root

st.set_page_config(page_title="Backlog", layout="wide")
st.title("Backlog")
st.caption(
    "Items you add land in `docs/backlog.md` as `proposed`. tech-lead triages them into a phase "
    "task plan; nothing here changes code or your FPL account."
)

ROOT = docs_root()
BADGE = {
    PhaseStatus.DONE: "done",
    PhaseStatus.GATE_REACHED: "gate reached",
    PhaseStatus.IN_PROGRESS: "in progress",
    PhaseStatus.NOT_STARTED: "not started",
}

if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

board = load_board(ROOT)
sha = board.backlog_sha256
tasks = tasks_df(board)
items = items_df(board)
phases = phase_summary_df(board)

# 1. Header metrics
open_items = items.filter(
    ~pl.col("status").is_in([ItemStatus.DONE.value, ItemStatus.DROPPED.value])
)
phases_done = sum(p.status == PhaseStatus.DONE for p in board.phases)
tasks_done = sum(t.status == TaskStatus.DONE for t in board.tasks)
c1, c2, c3, c4 = st.columns(4)
c1.metric("Phases done", f"{phases_done} / {len(board.phases)}")
c2.metric("Tasks done", f"{tasks_done} / {len(board.tasks)}")
c3.metric("Open backlog items", open_items.height)
if board.progress:
    last = max(board.progress, key=lambda e: e.date)  # newest; ties keep file order
    c4.metric("Last progress entry", str(last.date))
    c4.caption(f"{last.scope}: {last.title}")
else:
    c4.metric("Last progress entry", "none")

# 2. Phases
st.header("Phases")
for p in board.phases:
    row = phases.filter(pl.col("phase") == p.number).row(0, named=True)
    total, done = row["tasks_total"], row["tasks_done"]
    left, right = st.columns([1, 2])
    weeks = f" ({p.weeks})" if p.weeks else ""
    left.markdown(f"**Phase {p.number}: {p.title}**{weeks}  \n`{BADGE[p.status]}`")
    right.progress(done / total if total else 0.0, text=f"{done}/{total} tasks done")
    with st.expander(f"Phase {p.number} scope and gate"):
        st.markdown("**Scope**\n" + "\n".join(f"- {s}" for s in p.scope))
        st.markdown("**Gate**\n" + "\n".join(f"- {g}" for g in p.gate))
        if p.owners:
            st.markdown(f"**Owners:** {p.owners}")

# 3. Tasks
st.header("Tasks")
f1, f2 = st.columns(2)
phase_pick = f1.multiselect("Phase", sorted(tasks["phase"].unique().to_list()), key="task_phases")
status_pick = f2.multiselect("Status", [s.value for s in TaskStatus], key="task_statuses")
shown = tasks
if phase_pick:
    shown = shown.filter(pl.col("phase").is_in(phase_pick))
if status_pick:
    shown = shown.filter(pl.col("status").is_in(status_pick))
st.dataframe(shown, hide_index=True, width="stretch", key="tasks_table")

# 4. Backlog items
st.header("Backlog items")
st.caption(f"Source: `{backlog_path(ROOT)}`. Edit status, priority, phase or owner, then save.")
if not backlog_path(ROOT).exists():
    st.info("`docs/backlog.md` does not exist yet; adding the first item creates it.")
g1, g2, g3, g4 = st.columns(4)
sel_status = g1.multiselect("Status", [s.value for s in ItemStatus], key="item_status")
sel_type = g2.multiselect("Type", [t.value for t in ItemType], key="item_type")
sel_phase = g3.multiselect("Phase", sorted(set(items["phase"].to_list())), key="item_phase")
sel_prio = g4.multiselect("Priority", [p.value for p in Priority], key="item_priority")
view = items
for col, pick in (
    ("status", sel_status),
    ("type", sel_type),
    ("phase", sel_phase),
    ("priority", sel_prio),
):
    if pick:
        view = view.filter(pl.col(col).is_in(pick))

phase_options = ["unscheduled", *[str(n) for n in range(1, 10)]]
phase_options += [p for p in items["phase"].unique().to_list() if p not in phase_options]
owner_options = list(AGENT_ROLES)
owner_options += [o for o in items["owner"].unique().to_list() if o not in owner_options]
editor_cfg = {
    "status": st.column_config.SelectboxColumn("status", options=[s.value for s in ItemStatus]),
    "priority": st.column_config.SelectboxColumn("priority", options=[p.value for p in Priority]),
    "phase": st.column_config.SelectboxColumn("phase", options=phase_options),
    "owner": st.column_config.SelectboxColumn("owner", options=owner_options),
}
edited = st.data_editor(
    view,
    hide_index=True,
    width="stretch",
    key="items_editor",
    column_config=editor_cfg,
    disabled=["id", "title", "type", "added", "source"],
    num_rows="fixed",
)
if st.button("Save changes", key="save_items"):
    try:
        done_ids = apply_item_edits(ROOT, view, edited, sha)
    except BacklogConflictError:
        st.error(
            "`docs/backlog.md` changed on disk since this page loaded. Reload, nothing written."
        )
    except BacklogFormatError as exc:
        st.error(f"Not saved: {exc}")
    else:
        if done_ids:
            st.session_state["flash"] = f"Updated {', '.join(done_ids)} in `{backlog_path(ROOT)}`."
            st.rerun()
        else:
            st.info("No changes to save.")

with st.form("add_item_form", clear_on_submit=True):
    st.subheader("Add item")
    title = st.text_input("Title", key="new_title")
    a1, a2, a3, a4 = st.columns(4)
    new_type = a1.selectbox("Type", [t.value for t in ItemType], key="new_type")
    new_prio = a2.selectbox("Priority", [p.value for p in Priority], index=1, key="new_priority")
    new_phase = a3.selectbox("Phase", phase_options, key="new_phase")
    new_owner = a4.selectbox("Owner", owner_options, key="new_owner")
    description = st.text_area("Description (Markdown, no headings)", key="new_description")
    source = st.text_input("Source (optional)", key="new_source")
    submitted = st.form_submit_button("Add item")
if submitted:
    try:
        item = add_item(
            ROOT,
            title=title,
            type=new_type,
            priority=new_prio,
            phase=new_phase,
            owner=new_owner,
            description=description,
            source=source or None,
            expected_sha256=sha,
        )
    except BacklogConflictError:
        st.error(
            "`docs/backlog.md` changed on disk since this page loaded. Reload, nothing written."
        )
    except BacklogFormatError as exc:
        st.error(f"Not added: {exc}")
    else:
        st.session_state["flash"] = f"Added {item.id} to `{backlog_path(ROOT)}` as proposed."
        st.rerun()

# 5. Research backlog
st.header("Research backlog")
if board.research:
    st.dataframe(
        pl.DataFrame([r.model_dump() for r in board.research]),
        hide_index=True,
        width="stretch",
        key="research_table",
    )
else:
    st.info("No research table found in `docs/research/backlog.md`.")

# 6. Activity
st.header("Recent activity")
st.dataframe(progress_df(board).head(15), hide_index=True, width="stretch", key="activity_table")

# 7. Parser warnings
with st.expander(f"Parser warnings ({len(board.warnings)})"):
    if board.warnings:
        for w in board.warnings:
            st.write(f"- {w}")
    else:
        st.write("None.")
