# Open questions for the owner

Written by fpl-strategist. Each question has a recommendation. Only the named part waits for the
answer; other work continues. Answered questions stay here with the answer and date.

## Open

None.

## Answered

| ID | Asked | Question | Recommendation | Owner answer |
|---|---|---|---|---|
| Q-S1 | 2026-12-10 | Live projections: keep `bonus.scale: 0` (your GW13 reproduction choice) or go back to scale 1 and keep 0 only for the GW13 repro test? See ADR 0002. | Scale 1 for live, 0 only for `make repro`. Hold-out GW6–12: scale 0 is worse on squared error, bias and top-20 decisions. | **2026-12-10: yes.** Full bonus (scale 1) for live recommendations; scale 0 only for the GW13 repro test. |
| Q-S2 | 2026-12-10 | Accept the Phase 2 gate with the Barnes/Rogers misses documented? See ADR 0001. | Accept. The reference is chat-model output, not truth. Test the attack rate against actual points in RB-001. | **2026-12-10: yes.** Gate accepted with Barnes/Rogers documented; Phase 3 may start. |
