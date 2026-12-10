# RB-003 — Plan horizon (3/6/9), GW decay and the hit rule

- **Question:** For 3-, 6- and 9-GW plans, which per-GW decay and which hit rule give the most realised
  points vs hold? And how does projection error grow with lead time?
- **Why now:** The owner chose to show 3-, 6- and 9-GW plans (ADR 0003). The champion uses no decay
  (`gw_decay: 1.0`), so the 9-GW plan treats GW+9 as surely as GW+1. The hold rule (−4 needs ≥ +6 and
  ≥ 65 %) is a starting value, not a tested one. Public users see these plans in the open beta.
- **Hypothesis:** (1) Projection error and bias grow with lead time, so a decay < 1 improves realised
  points for 6- and 9-GW plans. (2) The 3-GW plan is the most accurate per GW but leaves points behind
  when fixture swings come after GW+3. (3) The +6 / 65 % hit rule beats both "never hit" and "hit at
  > +4".
- **Data:** live silver, finished GWs 1–14 and later. Walk-forward with `learn/holdout.py` leakage guard
  (as of k−1). Decision replays start each GW from 5 onward with the real squad, bank and FTs of 312597
  plus at least 4 other public team ids. Logged `gold.predictions` from GW15 on, when they exist.
- **Method:**
  - Part A (accuracy by lead time): project as of k−1 for GW k … k+8. Report MAE, squared error, bias
    and calibration slope by lead 1..9. No decision change.
  - Part B (decisions): replay `plan_transfers` for H ∈ {3, 6, 9} × `gw_decay` ∈ {1.0, 0.9, 0.85, 0.8}
    × the hit rule ∈ {never, +4/50 %, +6/65 % (baseline), +8/75 %}. Execute only GW+1 of each plan,
    re-plan every GW (rolling), and score **realised** points (actual points of the chosen XI and captain,
    minus hits) vs hold. Champion = H 6, decay 1.0, +6/65 %.
  - Change only these knobs. Same projection runs and seeds for every arm.
- **Validation:** ≥ 6 rolling GWs per team (more teams make the result less noisy; report per team and
  pooled). Paired bootstrap 2,000 at 90 %, by GW block.
- **Metrics:** Part A error/bias/slope by lead. Part B realised points per GW vs hold and vs champion,
  hits taken, % of GWs where the plan beat hold.
- **Success threshold:** a decay or hit rule is promoted only with ≥ +0.3 realised pts/GW vs the
  champion (CI > 0) and no loss in calibration. A different headline horizon needs ≥ +0.5 pts/GW.
- **Stop rule:** Part A 1 day. Part B 3 days or the grid above, whichever comes first. Part B waits for
  T5 (plan sims) if it needs beats-hold %.
- **Output:** `docs/research/results/RB-003.md` and a challenger params override. No champion change.
