"""Player points components (docs/PLAN.md "What the current model uses"), one module each.

T2a: `availability`, `minutes`, `attack` and the per-player-per-fixture `frame`. T2b/T2c: `rates`
(saves, bonus, DC, cards), `points` (expected points per component) and `assemble.projections`,
the full `gold.projections` frame. Every function is pure: silver frames and params in, frames or
expressions out; tunables come from `config/params.yaml`, scoring from `config/rules.yaml`.
"""

# 0.2.0 (T2c): points components and xpts added (0.1.0 was the T2a minutes/attack subset).
MODEL_VERSION = "0.2.0"

from fpl_intel.models.player_points.assemble import Projections, projections  # noqa: E402

__all__ = ["MODEL_VERSION", "Projections", "projections"]
