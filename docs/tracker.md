# Tracker: every activity, who owns it, and your notes

One list of everything built and still to build, in order. Shown on the dashboard (`make app` →
Plan). **Write your notes in the `notes:` line of any item** (on the dashboard or here). tech-lead
reads every non-empty note before each step, changes the item or its task spec to match, and replies
in the same line after `→ tech-lead:`.

- status: `done` · `in-progress` · `waiting-owner` (needs your decision) · `next` (runs after the
  current item) · `planned`
- agent: who does the work. `owner` means you. Every code item is also reviewed by qa-reviewer.
- Order: items are listed in the order they will run. Plan and dates: `docs/tasks/roadmap.md`.

## Done

### TR-001 — Data foundations: FPL API to bronze, validated silver tables
- status: done
- phase: 1
- agent: backend-engineer
- ref: phase 1 gate (progress.md)
- notes:

### TR-002 — Team ratings, player projections, Monte Carlo sims, GW13 reproduction
- status: done
- phase: 2
- agent: quant-researcher
- ref: phase 2 gate accepted 2026-12-10 (ADR 0001)
- notes:

### TR-003 — Backlog dashboard page
- status: done
- phase: 3
- agent: backend-engineer
- ref: BL-001, BL-fix baae66c
- notes:

### TR-004 — Live data refresh to GW14
- status: done
- phase: 3
- agent: ops-runner
- ref: O1
- notes:

### TR-005 — Free transfers, chip state, gold table schemas
- status: done
- phase: 3
- agent: backend-engineer
- ref: T1
- notes:

### TR-006 — Best XI, bench order, captain (safe / balanced / bold)
- status: done
- phase: 3
- agent: quant-researcher
- ref: T2
- notes:

### TR-007 — Top-100 ownership, card-ban risk, price watch
- status: done
- phase: 3
- agent: backend-engineer
- ref: T7
- notes:

### TR-008 — Weekly Markdown report renderer
- status: done
- phase: 3
- agent: frontend-engineer
- ref: T8a
- notes:

### TR-009 — Multi-week transfer plan (whole market, optimal)
- status: done
- phase: 3
- agent: quant-researcher
- ref: T3a 03432e7
- notes:

### TR-010 — Chip values and chip call (FH, WC, BB, TC, expiry warning)
- status: done
- phase: 3
- agent: quant-researcher
- ref: T4 62c2125
- notes:

### TR-011 — Rename tables to entry_gw / entry_squad
- status: done
- phase: 3
- agent: backend-engineer
- ref: M3 7ca12fd
- notes:

### TR-012 — CLAUDE.md updated for the public platform
- status: done
- phase: 3
- agent: backend-engineer
- ref: CM1 88077ef (table names and `make scoreboard` added later)
- notes:

### TR-013 — Research: bonus scale (keep full bonus) and attack-rate windows (keep blend)
- status: done
- phase: 5
- agent: quant-researcher
- ref: RB-002 step 1, RB-001 part 1
- notes:

### TR-014 — GW15 predictions logged before the deadline
- status: done
- phase: 4
- agent: ops-runner
- ref: run 20261210T185143Z-projection-gw15 (params v1)
- notes:

### TR-015 — Top 5 alternative transfer paths
- status: done
- phase: 3
- agent: quant-researcher
- ref: T3b 6e5a91e
- notes:

## In progress and waiting

### TR-016 — Params v2: full bonus in live projections
- status: done
- phase: 3
- agent: quant-researcher
- ref: P0 4c3a743 (owner approved 2026-12-10)
- notes:

### TR-017 — Launch scoreboard: model vs simple baselines (`make scoreboard`)
- status: done
- phase: 5
- agent: quant-researcher
- ref: RB-004 merged; passes 10 of 17 launch checks, fails calibration (docs/research/results/RB-004.md)
- notes:

### TR-018 — Plan dashboard with your notes per activity
- status: done
- phase: 3
- agent: frontend-engineer
- ref: d2ff11f; `make app` → Plan
- notes:

## Remaining: engine (phase 3)

### TR-019 — Second-half chip set from GW20; Triple Captain multiplier in rules
- status: planned
- phase: 3
- agent: quant-researcher
- ref: T4b
- notes:

### TR-020 — Plans over 3, 6 and 9 GWs, with the hold rule (−4 needs +6 and 65 %)
- status: planned
- phase: 3
- agent: quant-researcher
- ref: T3c, ADR 0003
- notes:

### TR-021 — Simulate every plan against hold (beats-hold %, P10/P90)
- status: planned
- phase: 3
- agent: quant-researcher
- ref: T5
- notes:

### TR-022 — What-if: score your own transfers and captain against hold
- status: planned
- phase: 3
- agent: quant-researcher
- ref: T11
- notes:

### TR-023 — Wire it all together: `make report` for any team id
- status: planned
- phase: 3
- agent: backend-engineer
- ref: T6
- notes:

### TR-024 — `recommend(team_id)`: one call returns verdict, plans, XI, captain, chips; speed check
- status: planned
- phase: 3
- agent: quant-researcher
- ref: T12
- notes:

### TR-025 — Full weekly report end to end
- status: planned
- phase: 3
- agent: frontend-engineer
- ref: T8b
- notes:

### TR-026 — Streamlit decision page
- status: planned
- phase: 3
- agent: frontend-engineer
- ref: T9
- notes:

### TR-027 — Old beam search as the comparison baseline
- status: planned
- phase: 3
- agent: quant-researcher
- ref: T10
- notes:

### TR-028 — Phase 3 gate checks
- status: planned
- phase: 3
- agent: qa-reviewer
- ref: phases.md phase 3 gate
- notes:

## Remaining: local platform (phase 4)

### TR-029 — Log predictions before every deadline (GW16 onwards)
- status: planned
- phase: 4
- agent: ops-runner
- ref: one run per GW
- notes:

### TR-030 — API contract the web app builds against
- status: planned
- phase: 4
- agent: tech-lead
- ref: W0
- notes:

### TR-031 — FastAPI skeleton, cloud-ready settings and storage layer
- status: planned
- phase: 4
- agent: backend-engineer
- ref: W1
- notes:

### TR-032 — Paused D2 design work: resume or park
- status: waiting-owner
- phase: 4
- agent: owner
- ref: worktree agent-ac33ff574b150c91c
- notes:

### TR-033 — Web app skeleton on the agreed designs
- status: planned
- phase: 4
- agent: frontend-engineer
- ref: W2
- notes:

### TR-034 — Team import by id, FPL throttle, per-team cache
- status: planned
- phase: 4
- agent: backend-engineer
- ref: W3
- notes:

### TR-035 — Scheduler: daily and pre-deadline refresh
- status: planned
- phase: 4
- agent: backend-engineer
- ref: W4
- notes:

### TR-036 — Prediction table and grading after each GW
- status: planned
- phase: 4
- agent: quant-researcher
- ref: W5
- notes:

### TR-037 — Web pages: verdict, 3/6/9-GW plans, XI and captain, chips, sandbox
- status: planned
- phase: 4
- agent: frontend-engineer
- ref: W6
- notes:

### TR-038 — Optional accounts, saved plans, privacy notice and deletion
- status: planned
- phase: 4
- agent: backend-engineer
- ref: W7, ADR 0004 (pages by frontend-engineer)
- notes:

### TR-039 — Trust page: graded track record
- status: planned
- phase: 4
- agent: frontend-engineer
- ref: W8
- notes:

### TR-040 — Phase 4 gate: 20+ real teams end to end, speed, throttle, privacy
- status: planned
- phase: 4
- agent: qa-reviewer
- ref: phases.md phase 4 gate
- notes:

## Remaining: accuracy bar and research (phase 5)

### TR-041 — Minutes and availability challenger (largest gap in RB-004)
- status: planned
- phase: 5
- agent: quant-researcher
- ref: RB-004 gap 1
- notes:

### TR-042 — Attack-rate challengers: shrinkage, finishing term
- status: planned
- phase: 5
- agent: quant-researcher
- ref: RB-001 part 2
- notes:

### TR-043 — BPS-based bonus challenger
- status: planned
- phase: 5
- agent: quant-researcher
- ref: RB-002 step 2
- notes:

### TR-044 — Error by lead time (1–9 GWs); horizon, decay and hit-rule replay
- status: planned
- phase: 5
- agent: quant-researcher
- ref: RB-003 parts A and B
- notes:

### TR-045 — Expected points per player for the next 9 GWs, with components
- status: planned
- phase: 5
- agent: quant-researcher
- ref: ADR 0005 part 1
- notes:

### TR-046 — Locked 4-GW final test against the accuracy bar
- status: planned
- phase: 5
- agent: qa-reviewer
- ref: ADR 0005 part 5
- notes:

## Remaining: move to Azure and open beta (phase 6)

### TR-047 — Choose the domain
- status: waiting-owner
- phase: 6
- agent: owner
- ref: needed by about 2027-01-15
- notes:

### TR-048 — Terms review: done, or risk accepted for a free beta
- status: waiting-owner
- phase: 6
- agent: owner
- ref: needed by about 2027-01-15; facts from data-scout
- notes:

### TR-049 — Azure cost estimate (≤ £30/month) and budget alert
- status: planned
- phase: 6
- agent: backend-engineer
- ref: roadmap track F
- notes:

### TR-050 — Deploy to Azure UK South and re-run the phase 4 checks
- status: planned
- phase: 6
- agent: backend-engineer
- ref: est. 2027-01-26
- notes:

## Remaining: next season (phase 7)

### TR-051 — Automatic tuning, rollback, ML models
- status: planned
- phase: 7
- agent: quant-researcher
- ref: phase 7
- notes:

### TR-052 — Lawyer review before paid subscriptions
- status: planned
- phase: 7
- agent: owner
- ref: start by 2027-03; facts from data-scout
- notes:
