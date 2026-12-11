# Backlog

Work that is not (yet) in a phase task plan: owner requests, follow-ups carried forward from QA and
gates, and ideas. Planned phase work lives in `docs/phases.md` and `docs/tasks/phase-N.md`; model
research lives in `docs/research/backlog.md`.

How it works:
- Add items from the dashboard (`make app` → Backlog) or by hand, in the format below
  (contract: `docs/contracts/backlog.md` §4). New items start as `proposed`.
- tech-lead triages `proposed` items at each phase plan: `planned` (with a phase), `dropped`, or kept.
  When the task for an item merges, the item becomes `done` and the progress entry names its id.
- Fields: status `proposed|planned|in-progress|done|dropped`; type
  `feature|bug|tech-debt|research|design|ops|decision`; priority `P1|P2|P3`; phase a number or
  `unscheduled`. IDs are never reused.

## Items

### BL-001 — Backlog dashboard page
- status: done
- type: feature
- priority: P2
- phase: unscheduled
- owner: backend-engineer
- added: 2026-12-10
- source: owner request 2026-12-10

Streamlit page showing phases, tasks, progress and this backlog, with add/edit of items written back
to this file. Spec `docs/tasks/BL-dashboard.md`, contract `docs/contracts/backlog.md`.

### BL-002 — Relabel the decision-run XI log line in the simulator
- status: proposed
- type: tech-debt
- priority: P3
- phase: 3
- owner: quant-researcher
- added: 2026-12-10
- source: progress.md 2026-12-03 Phase 2 gate

The log prints xpts beside the sim mean, so the per-player figures look inconsistent. Cosmetic only
(QA): the draws are identical.

### BL-003 — Bring `make test-fast` back under 30 s
- status: proposed
- type: tech-debt
- priority: P3
- phase: 3
- owner: backend-engineer
- added: 2026-12-10
- source: progress.md 2026-12-03 Phase 2 gate

About 28 s at the phase 2 gate, right at the target; it runs after every edit.

### BL-004 — Age-based `_tmp` sweep for gold runs
- status: proposed
- type: tech-debt
- priority: P3
- phase: 4
- owner: backend-engineer
- added: 2026-12-10
- source: progress.md 2026-12-03 T3b merged

The sweep only cleans up after its own process; two concurrent runs could delete each other's staging.

### BL-005 — Check the `my_squad` value (1029 v bank + sell)
- status: proposed
- type: bug
- priority: P2
- phase: 3
- owner: backend-engineer
- added: 2026-12-10
- source: progress.md 2026-12-03 Phase 2 gate

The GW13 squad value from the build log is 1029, against bank + sell prices. Confirm which value the
transfer budget should use (phase 3 budget constraint uses sell prices).

### BL-006 — Players 676 and 677 missing from the availability snapshot
- status: proposed
- type: bug
- priority: P3
- phase: 3
- owner: quant-researcher
- added: 2026-12-10
- source: progress.md 2026-12-03 T2d merged

675 of 677 players projected. Probably players added after the first `prices_daily` snapshot; the
refreshed live data (O1) may close it.

### BL-007 — `make help` breaks under sh
- status: proposed
- type: tech-debt
- priority: P3
- phase: unscheduled
- owner: backend-engineer
- added: 2026-12-10
- source: progress.md 2026-12-03 T5 merged

Echo lines in the Makefile help target fail under sh (scheduled Linux runs).

### BL-008 — Challenger: venue-specific league averages
- status: proposed
- type: research
- priority: P3
- phase: 4
- owner: quant-researcher
- added: 2026-12-10
- source: progress.md 2026-12-03 T3 and T1 merged

GW13 fixture-rate mean error 1.0 % with venue-specific averages v 2.1 % today. Needs the phase 4
backtest harness.

### BL-009 — Challenger: injured players' share reallocation
- status: proposed
- type: research
- priority: P3
- phase: 4
- owner: quant-researcher
- added: 2026-12-10
- source: progress.md 2026-12-03 T2a merged

An injured player's xG/xA share goes to the rest of his club. Test alternatives on held-out GWs.

### BL-010 — Goal allocation: conditional independence revisit
- status: proposed
- type: research
- priority: P3
- phase: 3
- owner: quant-researcher
- added: 2026-12-10
- source: progress.md 2026-12-03 T4a merged (QA medium, gold v0.2.2)

Goals are allocated to players as conditionally independent; accepted for phase 2, revisit in phase 3.

### BL-011 — D2: light theme tokens and font choice for v2
- status: proposed
- type: design
- priority: P3
- phase: 5
- owner: owner
- added: 2026-12-10
- source: progress.md 2026-12-03 Design — v2 open questions decided

Motion-designer work (paused worktree `agent-ac33ff574b150c91c`); fonts bundled locally. Before the
phase 5 build.

### BL-012 — Sign-off on `gold.drivers` and `gold.runs` designs
- status: proposed
- type: design
- priority: P3
- phase: 5
- owner: quant-researcher
- added: 2026-12-10
- source: progress.md 2026-12-02 Design — D1 merged

### BL-013 — Silver `event_live` contract amendment
- status: proposed
- type: feature
- priority: P3
- phase: 5
- owner: backend-engineer
- added: 2026-12-10
- source: progress.md 2026-12-03 Design — v2 open questions decided

Needed before the v2 `/logged` view (live points during the GW).

### BL-014 — Agent ownership for v2 (`web/`, `src/fpl_intel/api/`)
- status: proposed
- type: decision
- priority: P3
- phase: 5
- owner: owner
- added: 2026-12-10
- source: progress.md 2026-12-03 Q-N4

Owner edits `.claude/agents/frontend-engineer` to own `web/` and `backend-engineer` to own
`src/fpl_intel/api/`.

### BL-015 — Multi-team decisions M1/M2/M3
- status: proposed
- type: decision
- priority: P3
- phase: unscheduled
- owner: owner
- added: 2026-12-10
- source: `docs/design/multi-team-plan.md` §13

Open with the owner; phase 3 does not depend on them.

### BL-016 — Delete the stale `.claude/worktrees/qa-f1` copy
- status: proposed
- type: ops
- priority: P3
- phase: unscheduled
- owner: owner
- added: 2026-12-10
- source: progress.md 2026-12-10 Phase 2 gate accepted

Not a registered worktree; 540 MB, mostly `.venv`; no unique work. tech-lead does not touch `.claude/`.

### BL-017 — player faces
- status: proposed
- type: feature
- priority: P2
- phase: unscheduled
- owner: frontend-engineer
- added: 2026-12-10

### BL-018 — teams logo
- status: proposed
- type: feature
- priority: P2
- phase: unscheduled
- owner: frontend-engineer
- added: 2026-12-10

### BL-019 — press conference scrapper to know which players might not be avilable
- status: proposed
- type: feature
- priority: P2
- phase: unscheduled
- owner: quant-researcher
- added: 2026-12-10
