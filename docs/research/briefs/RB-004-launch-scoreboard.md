# RB-004 — Launch scoreboard: champion vs baselines on past GWs

- **Question:** How far is the champion from the launch accuracy bar (ADR 0005), on every finished GW,
  against simple baselines?
- **Why now:** The owner's launch condition is "verify expected points on past weeks until accuracy is
  good". This brief builds the scoreboard that measures that and shows which gap to close first. Every
  later challenger is judged on it.
- **Hypothesis:** The champion beats the naive baselines on squared error over all players. It is not
  yet calibrated: slope 0.813 on all players (`results/RB-002.md`), and under-prediction for expected
  starters.
- **Data:** live silver (`player_gw`, `team_gw`, `fixtures`, `players`), finished GW6 → latest. Walk-forward
  as of k−1 with the `learn/holdout.py` leakage guard. For B3, stored `bootstrap-static` snapshots taken
  before each deadline (`players.ep_next`), from GW15.
  **Locked set:** the last 4 finished GWs at the time of the launch check are not used for iterating
  (ADR 0005 §5). For this first run, report every GW, and mark which ones will be locked.
- **Method:** no model change.
  - Champion (params v2, full bonus) vs baselines B1 (last-6 mean points), B2 (season points per
    appearance × last-6 play share), B3 (`ep_next`, when available).
  - Sets: **all** projected players; **expected starters** (champion P(60+) ≥ 0.7 before the
    deadline). Also report position × set.
  - Same rows for every arm, with 0 for players who did not play.
- **Validation:** paired bootstrap 2,000 at 90 %, by player-GW and by GW block. Report CIs.
- **Metrics** (exactly the ADR 0005 list):
  - Squared error, and MAE for reference.
  - Bias, calibration slope, decile calibration table.
  - Brier score for P(60+) and clean sheets vs the rate baselines.
  - Top-20 actual points; captain actual points (312597 + ≥ 4 public team ids).
  - Error by lead 1–9 if cheap; otherwise leave it to RB-003 part A.
  - Per part, a pass/fail line against the bar.
- **Success threshold:** none. This is a measurement brief. Success = the scoreboard is reproducible
  (same numbers twice) and runs with one command (e.g. `make scoreboard`), so every challenger and the
  trust page reuse it.
- **Stop rule:** 2 days.
- **Output:** `docs/research/results/RB-004.md`: the pass/fail table and the 3 largest gaps, ranked by
  how much they would move squared error and calibration. The strategist re-ranks the backlog from it.
