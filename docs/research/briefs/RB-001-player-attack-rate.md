# RB-001 — Player attack rate: xG/xA window, shrinkage and a finishing term

- **Question:** Which per-player attack-rate method best predicts actual attacking points
  (goals and assists) one GW ahead?
- **Why now:** Phase 2 gate misses on Barnes and Rogers (ADR 0001) point at the per-player attack
  rate. That rate drives transfer and captain ranks. Expected gain is unknown. The gap on the two
  misses is about 0.6 pts/GW per player.
- **Hypothesis:** A 50/50 season/last-6 blend is noisy for players with few minutes or a recent role
  change (Rogers: last-6 xA/90 0.058 vs season 0.143, `docs/progress.md` T6b). Shrinkage toward
  position/team priors, weighted by minutes, should beat a fixed window. A finishing term (goals − xG)
  is expected to add little once shrunk, because finishing over-performance mostly does not persist
  (a published-analytics view; treat it as a hypothesis).
- **Data:** live silver `player_gw`, `team_gw`, `fixtures`, `players` via `learn/holdout.py`. Target GWs
  6–12 (and every newly finished GW before the run). As of k−1 for target k. Same leakage guard
  (`check_cut`).
- **Method:** baseline is the champion (params v1, or v1 + Q-S1 outcome, stated in the result).
  Change only `player_attack`:
  - C1 season only; C2 recent only (last 6); C3 exponential decay by GW (half-life 4, 8);
  - C4 empirical-Bayes shrinkage of xG/90 and xA/90 toward the position × team-attack prior, with
    weight = minutes / (minutes + k), k ∈ {450, 900};
  - C5 champion + finishing term: (goals − xG) per 90 shrunk with k = 1800.
  Stop at 6 variants.
- **Validation:** walk-forward over ≥ 6 finished GWs; same seeds; paired bootstrap 2,000, 90 %;
  player-GW and GW-block resampling.
- **Metrics:** attacking-points component (goal + assist pts) and total xpts. Report squared error,
  bias and calibration slope on all players and on 60+ min, plus MAE for reference. Decision level:
  top-20 actual points (existing metric) and a captain metric: actual points of the top-1 projected
  player in the manager's XI. Report the GW13 repro numbers for information only, never as a target.
- **Success threshold:** squared error on 60+ min better (CI below 0), bias no worse, and top-20 not
  worse (CI includes or exceeds 0), across ≥ 6 GWs.
- **Stop rule:** 6 variants or 2 working days. If nothing wins, keep the champion and close.
- **Output:** `docs/research/results/RB-001.md` and a challenger params override. No champion change.
