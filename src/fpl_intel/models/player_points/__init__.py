"""Player points components (docs/PLAN.md "What the current model uses"), one module each.

T2a: `availability`, `minutes`, `attack` and the per-player-per-fixture `frame`. T2b adds the
defensive, saves, DC, bonus, cards and points components. Every function is pure: silver frames
and params in, frames or expressions out; tunables come from `config/params.yaml`.
"""

MODEL_VERSION = "0.1.0"
