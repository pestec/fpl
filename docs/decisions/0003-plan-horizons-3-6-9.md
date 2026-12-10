# 0003 — Plans over 3, 6 and 9 gameweeks

- Date: 2026-12-10
- Status: **Decided.** The owner chose the horizons (open-questions Q-S3, 2026-12-10). The strategist
  decided the logic below. The owner can veto any part.
- Affects: transfer plan, verdict (hold or move), chips, UI display.

## Context
The owner wants every user to see three plans, over 3, 6 and 9 GWs. The owner expects the 3-GW plan to be
the most accurate. Today the transfer IP plans one horizon, `config/team.yaml` `horizon_gws: 6`, with
`optimise.gw_decay: 1.0`, meaning no discount for later GWs (`docs/contracts/gold-phase3.md` §3, §9).
Nobody has tested the horizon or the decay yet (backlog row 5).

## Options
1. **Three independent plan runs (H = 3, 6, 9) on the same projection run and the same sims; one
   headline from the 6-GW plan.** Each plan keeps its own hold baseline and hold rule. Cost: 3 IP solves
   per team, or 2 if the 3-GW plan stays in the fast path. Risk: latency, and plans that disagree.
2. **One 9-GW plan; show its first 3 and 6 GWs as the shorter plans.** One solve. Risk: a prefix of a
   9-GW plan is not the best 3-GW plan. Moves made for GW20+ would show up in the "3-GW" plan. Wrong
   answer.
3. **Three runs, the user picks which one drives the headline.** Same cost as 1, plus a UI choice, and
   users get no single answer.

## Decision
**Option 1.**
- **Same inputs.** All three plans use one projection run and the same simulations (common random
  numbers), so their gains vs hold can be compared fairly.
- **Headline = 6-GW plan** (the default in `config/team.yaml`, Q-S3). The 3- and 9-GW plans sit beside it.
  If they disagree with the headline (for example the 3-GW plan says hold and the 9-GW plan says
  transfer), the page says so in one line and does not pick a winner.
- **Hold rule per plan** (Q-S3 d): a move must beat that plan's own hold. A −4 needs ≥ +6 expected
  points over that plan's horizon **and** must beat hold in ≥ 65 % of sims. The rule is the same for all
  three, so a hit is harder to justify over 3 GWs (fewer GWs to earn it back). That is intended.
- **Decay stays at the champion value** (`optimise.gw_decay: 1.0`) for all three until RB-003 reports.
  No parameter moves without a backtest. Because of this, the 9-GW plan treats GW+9 as surely as GW+1.
  It is labelled "long range: least certain" and must show P10/P90 and the beats-hold %.
- **No accuracy claims yet.** The owner expects the 3-GW plan to be the most accurate. That is likely
  (later GWs carry more injury, rotation and price uncertainty), but it is not yet measured. The UI may
  say "nearer GWs are less uncertain" now. It must not show an accuracy number per horizon until RB-003
  and graded predictions supply one.
- **Chips across the horizon.** A 9-GW plan from GW15 runs to GW23 and crosses the first-set expiry
  (`config/rules.yaml` `first_set_expires_after_gw: 19`). `rules.yaml` lists no second chip set. The
  chip logic must handle both halves of the season, from the official rules checked for 2026-27, before
  a 9-GW plan is shown.

## Evidence
- Contract `docs/contracts/gold-phase3.md` §3 objective and §9 params (`gw_decay: 1.0`, neutral, untuned).
- Phase 3 latency: a 700 × 6 GW IP solves in 17.9–18.2 s (`docs/progress.md`, T3a). A 9-GW solve is
  larger. Not measured.
- No backtest yet of horizon or decay → RB-003.

## Consequences (acceptance criteria for the tech-lead)
- The horizon becomes a run input (`H ∈ {3, 6, 9}`), not only a `team.yaml` value. `recommend()`
  returns all three plans, each with hold, p1..p5, gain vs hold, beats-hold %, P10/P90, from one
  projection `run_id`.
- A test: the three plans of one call share `run_id` and sim seed. The verdict field comes from H = 6.
- A test: the hold rule is applied per plan (a −4 path at +5.9 or 64 % is not recommended).
- Latency: measure the 9-GW full mode for the 20-team gate. If p95 > 30 s, run the 9-GW plan as an async
  job and show the 3- and 6-GW plans first.
- Chips: the second-half chip set is modelled and tested before the 9-GW plan goes live.

## How to revisit
- RB-003 reports realised points vs hold by horizon and decay, and error by lead time. Promote a decay
  or a different headline horizon only if it wins on decision quality (paired bootstrap 90 %, ≥ 6 GWs).
- From live grading: if the 9-GW plan's recommended moves lose to hold in realised points over 6
  graded GWs, mark it "experimental" or remove it.
