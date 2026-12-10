# Roadmap: order of work and the Azure move estimate

- Written 2026-12-10 by tech-lead from `docs/strategy/2026-12-10-owner-answers-for-tech-lead.md`.
- Dates are **planning estimates, not measurements**. Re-estimated at every gate. The owner is told
  if the Azure move goes past about GW25 (deadline 2027-02-10).
- Deadlines (from silver): GW15 12-12 · GW16 12-19 · GW17 12-26 · GW18 12-29 · GW19 01-01 (first chip
  set expires) · GW20 01-05 · GW21 01-16 · GW22 01-23 · GW23 01-30 · GW24 02-06 · GW25 02-10.

## Tracks (run in parallel; gates close in order 3 → 4 → 5 → 6)

| # | Track | Owner agents | Tasks, in order | Est. done |
|---|---|---|---|---|
| A | **Prediction logging** (every GW from GW15) | ops-runner | L15 done 12-10 (params v1). Re-run L15b on params v2 before 12-12 13:30 if P0 is approved and merged. Then one logged run before every deadline. | every GW |
| B | **Engine (phase 3)** | quant-researcher | T3b top-5 · T4 chips (merged) · T4b second-half chip set + `triple_captain_multiplier` in rules · T3c horizons 3/6/9 + hold rule · T5 sim every plan · T11 what-if · T6 wiring + `make report` · T12 `recommend()` + latency · T8b report · T9 app page · T10 beam baseline · **gate** | 2026-12-21 (before GW17) |
| C | **Housekeeping** | backend-engineer | P0 params v2 (owner PR) · M3 rename `entry_gw`/`entry_squad` → unblocks T0b | 12-12 |
| D | **Research (phase 5)** | quant-researcher | RB-004 scoreboard (first) · RB-001 rest (shrinkage, finishing) · RB-002 step 2 (BPS bonus) · RB-003 A (error by lead) · B after T5 · then challengers on the largest RB-004 gaps | ongoing; bar target 2027-01-22 |
| E | **Local platform (phase 4)** | backend-engineer, frontend-engineer | W0 API contract + recorded fixtures · W1 FastAPI skeleton (cloud-ready settings, storage layer) · W2 web skeleton on the D1 designs (D2 tokens: owner decides on the paused worktree) · W3 team import + throttle + per-team cache · W4 scheduler process · W5 `gold.predictions` + `learn/grade.py` · W6 verdict/plans/XI/chips pages on `recommend()` · W7 accounts + saved plans (ADR 0004) + privacy/deletion · W8 trust page · **gate** (20+ team ids, latency, throttle) | 2027-01-15 (before GW21) |
| F | **Move to Azure (phase 6)** | backend-engineer, ops-runner, data-scout | Owner: domain + terms-review decision · cost estimate ≤ £30/month · deploy UK South · re-run phase-4 checks · open beta | **est. 2027-01-26, before GW23 (01-30)** |
| G | **Next season** | data-scout, owner | Lawyer review of T&Cs 28(b)/28(d)/29 + PL consent request, started by 2027-03 | before 2027-06 |

## Why 2027-01-26 for Azure
- The engine (B) is about 10 tasks at the recent pace of 3–5 merges a day, with QA round trips: about 1.5 weeks.
- The local platform (E) is about 9 tasks, starting now and finishing on top of `recommend()`: about 5 weeks.
- **The accuracy bar (D) is the critical path.** The champion is far from calibrated today (hold-out slope
  0.500, bias −0.434 against bars of 0.85–1.15 and ≤ 0.15). ADR 0005 also needs 4 locked GWs never
  used while iterating. If GW18–21 are the locked set, GW21 finishes about 01-19. Allowing two or three
  challenger rounds before then gives a launch check about 01-22 and the move the week after.
- **Risks that push it towards GW25:**
  - calibration needs more than about 3 challenger rounds;
  - a failed locked test means 4 new GWs, about 3–4 weeks;
  - the domain or terms decision is late;
  - the cost estimate is over £30.

## Owner decisions on the path
1. P0 PR approval (params v2): now. A GW15 re-log on v2 needs it before 12-12 13:30.
2. CLAUDE.md edits (re-drafted in `docs/PRODUCT.md` appendix): now.
3. D2 paused design work (`.claude/worktrees/agent-ac33ff574b150c91c`): resume or park? Needed before W2.
4. Domain name: before track F, about 01-15.
5. Terms review done, or the risk accepted for a free, non-commercial beta: before track F, about 01-15.
