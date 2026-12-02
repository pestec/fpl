---
description: Simulate a given set of transfers (and optional captain) against holding, and report mean, P10/P90 and the difference.
argument-hint: "<out1>-><in1>[, <out2>-><in2>] [captain=<player>] [gws=N]"
---

What-if scenario: `$ARGUMENTS`. If empty, ask for the transfers and stop.

1. Resolve player names to FPL ids from the silver `players` table. If a name is ambiguous, list the
   candidates and stop.
2. Check legality against `config/rules.yaml` and the current squad: budget using **sell prices**,
   3 per club, positions, and hit cost given the banked free transfers.
3. Use the simulator on the latest gold projections (same seed for both scenarios) to compare:
   - **Hold** (current squad, best XI and captain)
   - **Scenario** (transfers applied, best XI, given or best captain)
   over the next `gws` GWs (default: the horizon in `config/team.yaml`).
4. Report a table: expected points per GW and in total, P10/P90, haul %, blank %, the hit cost, and
   **net difference vs hold** with P(scenario beats hold).

If the simulator or optimiser isn't implemented yet, say which phase is missing and stop. All numbers
come from code. This is analysis only: never make transfers.
