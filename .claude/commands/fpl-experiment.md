---
description: Run a champion/challenger experiment. The quant-researcher builds a challenger on its own branch, it is backtested on unseen GWs, and the qa-reviewer gives PASS or BLOCK.
argument-hint: "<hypothesis, e.g. 'home factor 1.10' or 'add FBref shots feature'>"
---

Hypothesis: `$ARGUMENTS`. If it is empty, ask for one and stop.

1. Write `docs/experiments/<yyyy-mm-dd>-<slug>.md` with the hypothesis, the change, the metrics
   (points MAE, Brier/calibration, decision quality) and the held-out window (the last 6–8 GWs the
   challenger has never seen, plus the season so far).
2. Delegate to **quant-researcher**: implement the challenger on its own worktree branch without
   touching the champion's live config, run `make backtest`, and report champion vs challenger with
   paired-bootstrap 90% intervals.
3. Delegate to **qa-reviewer**: review the branch and re-run the backtest. PASS only if the
   challenger wins on all three metrics by more than noise.
4. Record the results and verdict in the experiment file.
5. If PASS, prepare the branch for a PR (bump `config/params.yaml` `version` on the branch) and tell the
   owner. **Never merge into the champion yourself, and never push.**

If `make backtest` is not implemented yet, stop and report the phase that's missing.
