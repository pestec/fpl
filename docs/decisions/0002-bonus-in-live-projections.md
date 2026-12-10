# 0002 — Bonus in live projections (escalated to the owner)

- Date: 2026-12-10
- Status: **Decided by the owner, 2026-12-10** (`docs/decisions/open-questions.md`, Q-S1): option 2.
  This reverses the owner's 2026-12-03 choice for live use only.
- Affects: projection (bonus component), and through it captain, transfer and XI decisions in Phase 3.

## Context
`config/params.yaml` v1 sets `bonus.scale: 0`. The owner chose this on 2026-12-03 so the model would
match the GW13 reference, which has no bonus in its means. The params comment says it is
"NOT a champion/challenger win". Phase 3 will use these projections to rank captains and transfers.

## Evidence (T6a hold-out GW6–12, `docs/progress.md` "T6a merged" and "T6b merged")
- `bonus0` vs champion v0 (scale 1): absolute error −0.044 [−0.056, −0.032] (better), but squared
  error on 60+ min +0.142 [+0.020, +0.263] (worse), bias −0.435 → −0.616 (worse), top-20 decision
  metric −0.243 [−0.486, −0.000] (worse).
- v0 vs v1: top-20 +0.321 [0.079, 0.550] in favour of v0.
- Why MAE points the wrong way: MAE is minimised by the **median** prediction. FPL points are
  right-skewed, so MAE rewards under-prediction. Our objective is **expected** points (the mean),
  so squared error, bias and decision quality are the metrics that matter. On all three, scale 1 is
  better.
- Caveats: 7 GWs only. Subsets condition on minutes > 0. Scale 1 uses a per-player bonus/90 rate,
  not a BPS model.

## Options
1. **Keep scale 0 for live decisions.** No cost. Risk: projections are biased low (about −0.6
   pts/player-GW), and most of all for players who earn bonus (premium attackers, attacking
   defenders). That skews captaincy.
2. **Scale 1 for live decisions; scale 0 only as a `repro` profile for the GW13 test.** Small cost:
   a params override for `make repro`, a params version bump, and a re-run of `make holdout` as
   evidence. Easy to undo.
3. **Wait for a BPS model (RB-002) before changing anything.** It takes longer, and Phase 3 is built
   on biased numbers in the meantime.

## Strategist recommendation
**Option 2**, then RB-002 as the next challenger (BPS model, against scale 1). Apply it through a PR
the owner approves (the promotion rule). Phase 3 can start in parallel: the optimisers do not depend
on the value.

## Decision
**Option 2** (owner, 2026-12-10). Live recommendations use full bonus (`bonus.scale: 1`). Scale 0 is
kept only as the GW13 reproduction profile used by `make repro` and the GW13 reference test.

## Consequences and acceptance criteria (for the tech-lead)
- `config/params.yaml`: `bonus.scale: 1`, `version` bumped to 2, the changelog line links this ADR and
  the T6a hold-out evidence. Through a PR the owner approves.
- `make repro` and the GW13 reference test apply `bonus.scale: 0` through an override in code or a
  separate repro profile, not through the champion params. Their output is unchanged from v1
  (fixtures 2.08 %, player MAPE 4.01 %, XI 56.96; the Barnes/Rogers strict xfail still fails).
- `make project` / `make sim` / Phase 3 reports read `bonus.scale` from params and show
  `params_version` 2.
- `make holdout` re-run on main after the change: results match the T6a v0 numbers for bonus
  (bias about −0.435), recorded in `docs/progress.md`.
- RB-002 step 1 is still run: it confirms scale 1 vs 0.5 on all finished GWs. RB-002 step 2 (BPS
  model) is the next challenger against scale 1.

## Decision
**Option 2** (owner, 2026-12-10). Live recommendations use full bonus (`bonus.scale: 1`). Scale 0 is
kept only as the GW13 reproduction profile used by `make repro` and the GW13 reference test.

## Consequences and acceptance criteria (for the tech-lead)
- `config/params.yaml`: `bonus.scale: 1`, `version` bumped to 2, the changelog line links this ADR and
  the T6a hold-out evidence. Through a PR the owner approves.
- `make repro` and the GW13 reference test apply `bonus.scale: 0` through an override in code or a
  separate repro profile, not through the champion params. Their output is unchanged from v1
  (fixtures 2.08 %, player MAPE 4.01 %, XI 56.96; the Barnes/Rogers strict xfail still fails).
- `make project` / `make sim` / Phase 3 reports read `bonus.scale` from params and show
  `params_version` 2.
- `make holdout` re-run on main after the change: results match the T6a v0 numbers for bonus
  (bias about −0.435), recorded in `docs/progress.md`.
- RB-002 step 1 is still run: it confirms scale 1 vs 0.5 on all finished GWs. RB-002 step 2 (BPS
  model) is the next challenger against scale 1.

## How to revisit
- If RB-002 beats scale 1 on squared error, bias and top-20 (paired bootstrap 90 %, ≥ 6 GWs), promote it.
- If live grading shows bonus bias outside ±0.15 pts/player-GW over 6 GWs, re-open.
