# 0005 — Launch accuracy bar for expected points

- Date: 2026-12-10
- Status: **Decided** by fpl-strategist, from the owner's direction (Q-S9, 2026-12-10). **Owner approved
  the thresholds on 2026-12-10.**
- Affects: projection (every model change before launch), the move to Azure, the trust page.

## Context
The owner (Q-S9): the learning loop is continuous and is not a launch blocker. For launch, the quant
research must:
- give every player expected points per GW, at least matching what competitors offer;
- verify them on past GWs: project each past GW as of its deadline, compare with the points actually
  scored, and iterate until accuracy is good.

"Good accuracy" needs a testable definition.

**Where we are**: champion, walk-forward GW6–14, `docs/research/results/RB-002.md`, `bonus1` arm.

| set | MAE | RMSE | bias | calibration slope | top-20 actual |
|---|---|---|---|---|---|
| all projected players | 1.160 | 2.109 | +0.012 | 0.813 | 4.422 |
| appearances (minutes > 0) | 2.054 | 2.940 | −0.434 | 0.500 | |
| 60+ minutes | 2.446 | 3.335 | −0.839 | 0.231 | |

The 60+ set is chosen on the outcome (a player who played 60 minutes scored more), so part of that bias
comes from how the set is chosen. A fair test must use sets defined **before** the deadline.

**Competitors publish no error or calibration** (`docs/PRODUCT.md` §4, data-scout 2026-12-10). We
cannot compare with their numbers. We can match their features, and we can beat baselines anyone could
build.

## Options
1. **An absolute MAE target** (e.g. MAE < 1.0). Simple, but MAE rewards predicting the median, which is
   too low for skewed FPL points (ADR 0002). It also depends on which players are in the set. Rejected.
2. **Beat baselines and be calibrated, on pre-deadline sets, with a locked final test.** Relative bars
   (beat naive and official baselines), absolute calibration bars, and a decision bar. The final check is
   on weeks never used while iterating.
3. **"Iterate until it looks good."** Not testable, and it overfits the past weeks. Rejected.

## Decision
**Option 2.** The launch bar has five parts. All are measured walk-forward (as of the deadline before each
GW, `learn/holdout.py` leakage guard), on every projected player. Each part is reported for two sets
fixed before the deadline:
- **All**: every projected player.
- **Expected starters**: players the model gave P(60+) ≥ 0.7 before the deadline. These are the players
  users pick.

1. **Feature parity** (competitors, `docs/PRODUCT.md` §4): expected points for every player, for each
   of the next 9 GWs, with the components (minutes, goals, assists, clean sheet, bonus, DC, saves,
   cards), P10/P90 and haul/blank %. Our 9 GWs is about the same as fplcopilot's 8–10.
2. **Beats baselines on squared error** (paired bootstrap 90 %, GW block, CI < 0), on both sets:
   - **B1 form:** mean FPL points per GW over the last 6 GWs (zeros included).
   - **B2 points per game × minutes:** season points per appearance × the share of last-6 GWs played.
   - **B3 FPL's own `ep_next`**, only for GWs where we stored a bootstrap snapshot before the deadline
     (daily snapshots exist from 2026-12-02, so GW15 onwards). Reported as soon as ≥ 4 GWs exist.
3. **Calibrated**:
   - |bias| ≤ 0.15 pts per player-GW on **all**, ≤ 0.30 on **expected starters**.
   - Calibration slope between 0.85 and 1.15 on both sets.
   - In each decile of predicted xPts, mean actual within ±0.5 pts of mean predicted.
   - P(60+) and clean-sheet probabilities: Brier score reported and better than the B1-style rate
     (share of the last 6 GWs with 60+ minutes; club clean-sheet share over the last 6).
4. **Better decisions than baselines**, by GW block:
   - **Top-20:** the mean actual points of the 20 highest-xPts players per GW is ≥ the same metric for
     B1 and B2.
   - **Captain:** for 312597 and ≥ 4 other public teams, the actual points of the top projected
     captain is ≥ B1's choice.
   - **Transfers:** once RB-003 part B runs, the suggested transfer's realised points are ≥ hold on
     average.
5. **Locked final test.** Iterate on GW6–14 (and later finished GWs as they arrive) **except** the last
   4 finished GWs before the launch check. Those 4 are touched once, at the end, by the candidate
   model. Parts 2–4 must hold there as well (point estimates; CIs reported, given only 4 GWs). If it
   fails, iterate again and choose the next 4 GWs as the new locked set. Never re-use the same
   locked weeks.

Error and calibration are also reported by lead time (1–9 GWs, RB-003 part A), so each plan's
reliability is known. No pass/fail by lead for now.

## Evidence
- Current numbers above: `docs/research/results/RB-002.md` (GW6–14, `bonus1` = champion v2).
- MAE favours under-prediction: ADR 0002.
- No competitor accuracy published: `docs/PRODUCT.md` §4.
- The thresholds (0.15 / 0.30 bias, 0.85–1.15 slope, ±0.5 deciles) are **strategist choices, not
  measured facts**. They are tight enough that a user can trust "6.0 xPts" to mean about 6 on average,
  and loose enough to be reachable with 9–15 GWs of data. They can be revisited.

## Consequences
- The launch gate (handoff doc §2.3a item 3) is this bar, not the full Phase 5 tuning loop. The learning
  loop (grading every GW, champion/challenger) keeps running after launch.
- The trust page publishes exactly these metrics, so users see the same numbers we launched on.
- Research order changes: RB-004 (the scoreboard and baselines) first, then the challengers that close
  the biggest gap it shows. Today's numbers point at the slope (0.813 on all) and starter
  under-prediction: minutes (backlog row 3) and attack rate (RB-001).
- Any model change made while iterating still goes through champion/challenger and an owner-approved PR.

## How to revisit
- If the bar is met with a wide margin, tighten it before launch. If it is still unmet after 3 rounds of
  challengers, bring the gap and options to the owner. Do not lower it silently.
- After launch: re-check on the live logged GWs every 6 GWs. If live bias or slope falls outside the
  bar for 2 GWs running, the auto-rollback rule applies.
