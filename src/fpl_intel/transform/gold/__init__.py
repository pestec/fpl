"""Gold layer infrastructure (phase 2): run ids, inputs hash, validated run-partitioned tables."""

from fpl_intel.transform.gold.provenance import git_commit, inputs_hash, new_run_id
from fpl_intel.transform.gold.runs import (
    GoldError,
    GoldNotFound,
    RunContext,
    read_gold,
    read_runs,
    refresh_views,
    start_run,
)
from fpl_intel.transform.gold.schemas import GoldValidationError

__all__ = [
    "GoldError",
    "GoldNotFound",
    "GoldValidationError",
    "RunContext",
    "git_commit",
    "inputs_hash",
    "new_run_id",
    "read_gold",
    "read_runs",
    "refresh_views",
    "start_run",
]
