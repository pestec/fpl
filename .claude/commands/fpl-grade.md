---
description: After a gameweek. Pull actuals, grade logged predictions, update docs/scorecard.md and propose (not apply) re-tuning.
argument-hint: "[gw]"
---

Grade the finished gameweek (`$ARGUMENTS`, defaulting to the last finished GW).

1. `make ingest` (actual points and live data), then `make build`.
2. `make grade`. If it says "not implemented yet - phase N", stop and report that.
3. Summarise from `docs/scorecard.md` and the grade output:
   - points MAE, minutes MAE and goals MAE by position and component, this GW and rolling 6 GWs
   - calibration: Brier for clean sheets, P60 and goal involvement, plus reliability bins
   - decision quality: recommended transfers and captain vs alternatives at the time, and vs what the
     owner actually did (`decisions` table)
4. Check the rollback rule: if rolling error rose two GWs running, flag it and name the previous champion version.
5. **Propose** re-tuning only: which parameters, why, and the backtest that would test it (suggest
   `/fpl-experiment`). Don't edit `config/params.yaml` here.

Numbers come from the tables only. Don't judge the model on a single week.
