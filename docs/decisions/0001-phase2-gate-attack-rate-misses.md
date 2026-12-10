# 0001 — Phase 2 gate: Barnes/Rogers attack-rate misses are not tuned away

- Date: 2026-12-10
- Status: **Decided.** Logic decided by fpl-strategist. The owner accepted the Phase 2 gate with
  Barnes/Rogers documented on 2026-12-10 (`docs/decisions/open-questions.md`, Q-S2).
- Affects: projection (player attack rate), and through it transfer and captain decisions.

## Context
Phase 2 gate (`docs/progress.md`, "2026-12-03 — Phase 2 — GATE reached"): determinism and timing pass.
On GW13, fixture rates are 2.08 % mean, player MAPE 4.01 % and the XI 56.96 v 57.7. Two players fail
the per-player cap: Barnes 5.53 v 6.15 (−10.0 %, cap 7.6 %) and Rogers 4.91 v 5.46 (−10.0 %, cap 7.7 %),
the same on 5 seeds. Club rates, minutes and clean sheets match. The gap is in each player's own
attack rate. Season-only or recent-only xG/xA windows fix one player and break the other
(`docs/progress.md`, "T6b merged").

The reference (`docs/reference/gw13.md`) is the output of the planning **chat model**. Its xG/xA
source, window and any finishing term are not recorded. It is not ground truth.

## Options
1. **Accept the miss, document it, test the attack rate as a challenger.** Keep the strict xfail.
   No code cost now. Risk: if the reference method was better, we lose some accuracy until the
   challenger runs.
2. **Investigate before Phase 3.** Try to rebuild the chat model's attack-rate method. Cost: about a
   week of quant time with the GW19 chip deadline close. Risk: we fit 2 players to an unlogged
   method, which is overfitting to an LLM output (CLAUDE.md: "The LLM's memory is never a data source").
3. **Change the window or add a finishing term until both pass.** Cheap. Risk: tuning without
   held-out evidence breaks the champion/challenger rule.

## Decision
**Option 1.** Matching the reference is only a sanity check. Accuracy is judged on held-out actual
points. The model already passes the parts of the gate that test the build (fixtures, average error,
XI total, determinism). The attack-rate question goes to **RB-001** as a challenger against actual
points, not against the reference.

## Evidence
- `docs/progress.md` gate entry and the T6b entry (numbers above, 5 seeds, ~11 se).
- `docs/reference/gw13.md` header: "from the chat model".
- Hold-out GW6–12 harness already exists (`learn/holdout.py`, `make holdout`), so RB-001 can run
  without waiting for the Phase 4 tuning code.

## Consequences
- Phase 3 can start: the owner accepted the gate on 2026-12-10.
- `test_reference_run_passes_the_gate` stays a strict xfail. If a promoted challenger makes it pass,
  the strict xfail will flag it and the test is updated in that PR.
- The Barnes/Rogers gap is listed as a known limitation in the first Phase 3 reports. A strong
  over-performer of xG may be under-projected.

## How to revisit
- Trigger: RB-001 finds a window or finishing term that beats the champion on held-out squared
  error and bias, without worse decision quality (paired bootstrap, 90 %).
- Trigger: live grading (Phase 4) shows player-level attack points biased by more than 0.3 pts/GW
  for players with 60+ minutes over 6 GWs.
