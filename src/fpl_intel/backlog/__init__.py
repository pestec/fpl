"""Project backlog dashboard: read-only doc parsers and the lossless `docs/backlog.md` writer."""

from fpl_intel.backlog.items import (
    PREAMBLE,
    BacklogConflictError,
    BacklogFormatError,
    add_item,
    read_items,
    render_item,
    update_item,
)
from fpl_intel.backlog.model import (
    AGENT_ROLES,
    BacklogItem,
    Board,
    ItemStatus,
    ItemType,
    Phase,
    PhaseStatus,
    Priority,
    ProgressEntry,
    ResearchItem,
    Task,
    TaskStatus,
)
from fpl_intel.backlog.sources import (
    parse_phases,
    parse_progress,
    parse_research,
    parse_tasks,
)
from fpl_intel.backlog.summary import (
    items_df,
    load_board,
    phase_summary_df,
    progress_df,
    tasks_df,
)

__all__ = [
    "AGENT_ROLES",
    "PREAMBLE",
    "BacklogConflictError",
    "BacklogFormatError",
    "BacklogItem",
    "Board",
    "ItemStatus",
    "ItemType",
    "Phase",
    "PhaseStatus",
    "Priority",
    "ProgressEntry",
    "ResearchItem",
    "Task",
    "TaskStatus",
    "add_item",
    "items_df",
    "load_board",
    "parse_phases",
    "parse_progress",
    "parse_research",
    "parse_tasks",
    "phase_summary_df",
    "progress_df",
    "read_items",
    "render_item",
    "tasks_df",
    "update_item",
]
