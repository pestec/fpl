# RB-002 — Bonus: scale 0 vs per-player rate vs BPS-based estimate

- **Question:** Which bonus estimate gives the most accurate expected points and the best decisions?
- **Why now:** Phase 3 ranks captains and transfers. Hold-out GW6–12 shows `bonus.scale: 0` biases
  projections low (−0.616) and loses top-20 decision quality (ADR 0002). Step 1 below gives the
  evidence the owner needs for Q-S1.
- **Hypothesis:** A per-player bonus/90 (scale 1) beats none. A BPS model, which ranks the
  simulated players on BPS within each simulated match, beats a flat rate for defenders in
  clean-sheet games and for attackers in high-scoring games.
- **Data:** silver `player_gw` (bonus, bps and the BPS input stats available in the FPL API), fixtures,
  `learn/holdout.py` walk-forward GW6–12 plus newer finished GWs. Scoring and BPS rules from the
  official FPL rules for the current season (fetch them, and check `config/rules.yaml`).
- **Method:** change only the bonus component.
  - Step 1 (quick, before Phase 3 gate): champion v2 (scale 1, owner decision 2026-12-10, ADR 0002)
    vs scale 0.5 vs scale 0, re-run on all finished GWs. This confirms the owner's call on more GWs.
  - Step 2: BPS challenger. Expected BPS per player from the same simulated match (goals, assists,
    clean sheet, saves, DC) plus a per-player baseline BPS/90; bonus 3/2/1 by rank inside each
    simulated match, with official tie rules.
- **Validation:** walk-forward ≥ 6 GWs, same seeds, paired bootstrap 2,000 at 90 %.
- **Metrics:** bonus component calibration (predicted v actual bonus by decile), squared error and
  bias on total xpts (all and 60+), MAE for reference, top-20 and captain decision metrics as in RB-001.
- **Success threshold:** Step 1: the winner must be better on squared error and bias and not worse
  on top-20. Step 2: the BPS model beats the Step 1 winner on bonus calibration and squared error,
  with top-20 not worse.
- **Stop rule:** Step 1 is half a day. Step 2 gets 3 days or 3 variants.
- **Output:** `docs/research/results/RB-002.md` and challenger params/config. No champion change.
