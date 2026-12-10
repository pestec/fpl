"""Registry of pipeline steps so the make targets need no imports of model modules that may not
exist yet. Steps: `project`, `sim_players`, `analysis` run in a projection run, `sim_squad` in a
decision run.

A step is `fn(run: RunContext) -> None`: it reads silver / earlier gold, computes with
`run.as_of_gw`, `run.target_gw`, `run.gw_from..gw_to`, `run.n_sims`, `run.seed`, and calls
`run.write(table, df)` for each table it produces. The module named below may also expose
`MODEL_VERSIONS: dict[str, str]` (module -> version) which becomes `gold.runs.model_versions`.
"""

from __future__ import annotations

import importlib
import importlib.util
from collections.abc import Callable
from dataclasses import dataclass

# step -> (module, function). Modules are looked up lazily; absent = "not implemented yet".
STEP_TARGETS: dict[str, tuple[str, str]] = {
    "project": ("fpl_intel.models.pipeline", "project"),
    "sim_players": ("fpl_intel.sim.pipeline", "sim_players"),  # projection run, after project
    "analysis": ("fpl_intel.analysis.pipeline", "analysis"),  # projection run, after project
    "sim_squad": ("fpl_intel.sim.pipeline", "sim_squad"),  # decision run, one per team
}


@dataclass(frozen=True)
class Step:
    name: str
    fn: Callable
    model_versions: dict[str, str]


_registered: dict[str, Step] = {}


def register(step: str, fn: Callable, model_versions: dict[str, str] | None = None) -> None:
    """Register (or replace) a step implementation; used by tests and by modules at import."""
    if step not in STEP_TARGETS:
        raise KeyError(f"unknown step {step!r}; known: {sorted(STEP_TARGETS)}")
    _registered[step] = Step(step, fn, dict(model_versions or {}))


def unregister(step: str) -> None:
    _registered.pop(step, None)


def resolve(step: str) -> Step | None:
    """The implementation of `step`, or None when no module provides it yet."""
    if step not in STEP_TARGETS:
        raise KeyError(f"unknown step {step!r}; known: {sorted(STEP_TARGETS)}")
    if step in _registered:
        return _registered[step]
    module_name, func_name = STEP_TARGETS[step]
    try:
        spec = importlib.util.find_spec(module_name)
    except ModuleNotFoundError:
        return None
    if spec is None:
        return None
    module = importlib.import_module(module_name)
    fn = getattr(module, func_name, None)
    if fn is None:
        return None
    return Step(step, fn, dict(getattr(module, "MODEL_VERSIONS", {})))
