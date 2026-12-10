# 0004 — Saved transfer plans: how they are stored and re-scored

- Date: 2026-12-10
- Status: **Decided** by fpl-strategist. The feature itself is the owner's decision (2026-12-10): users can
  create an account this season to save transfer plans. The owner can veto any part.
- Affects: transfer plan, verdict, UI display, data (what is stored).

## Context
From this season, users can create an account and save transfer plans. Projections change every
refresh: news, prices, minutes. If a plan is saved with its expected gain, that gain goes stale.
A user could act on a number that is no longer true, or the platform could change a plan the user has
already acted on.

## Options
1. **Store the moves and the run they came from; re-score on every view against the latest run.**
   Show both numbers ("+4.2 when saved, +1.1 now") and re-check the hold rule. Never change the moves.
   Cost: one what-if evaluation per view, using T11 `whatif`. Risk: small compute cost.
2. **Store the plan as a snapshot only.** Cheap. Risk: stale gains shown as current. Rejected.
3. **Re-optimise saved plans automatically.** It changes what the user chose, against "the user owns the
   decision". Rejected.

## Decision
**Option 1.**
- **What is stored:** the team id; the moves per GW (out, in, GW, hit); captain/vice and chip if set;
  the horizon (3/6/9); the projection `run_id`, `params_version` and expected gain vs hold **at save
  time**; the save time. No player numbers are copied into the plan beyond that gain.
- **On every view:** re-score the same moves with T11 `whatif` against the **latest** projection run,
  from the team's **current** public state (squad, bank, FTs, sell prices).
- **Show:** gain vs hold now and at save time; beats-hold % now; whether it still passes the hold rule
  (−4 needs ≥ +6 and ≥ 65 %); and the plan's status:
  - **valid**;
  - **weaker** (gain fell by ≥ 2 pts, or it fails the hold rule now);
  - **invalid**: a move can no longer be made (player already sold or bought, budget or 3-per-club now
    broken, GW deadline passed). Name the move that broke it.
- **Never change a saved plan.** Offer "Re-plan from here" as a separate action that creates a new plan.
- **GWs already played:** the plan's past GWs become read-only. Show what the plan said vs what happened.
  This feeds the decision-quality record.

## Evidence
No backtest is needed: this is display and storage logic, not a model change. It follows the objective
("every recommendation must beat hold by a stated margin") and the rule that the user owns the decision.

## Consequences (acceptance criteria)
- Saved-plan schema has the fields above. A test: a saved plan re-scored after a new projection run
  shows both gains, and the stored moves are unchanged.
- A test: a plan whose incoming player is already owned, or that breaks budget or 3-per-club, shows
  **invalid** with the move named.
- A test: a −4 plan at +6.5 when saved and +5.0 now shows **weaker** (fails the hold rule).
- The account stores no FPL credentials. Team import uses the public FPL API and a team id only.

## How to revisit
- If users hit "invalid" or "weaker" most of the time within one GW, review the refresh frequency and
  the 2-pt threshold.
- Once saved plans hold ≥ 6 graded GWs, report realised points of saved plans vs hold on the trust page.
