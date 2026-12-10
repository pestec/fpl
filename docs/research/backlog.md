# Research backlog

Owner: fpl-strategist. Ranked by expected gain in decision quality ÷ effort. Re-ranked after each GW.
Last re-rank: 2026-12-10 (launch accuracy bar, ADR 0005). Launch work first: RB-004 measures the gap, then the challengers that close it. Gains are judgements until a result file exists.

| Rank | ID | Hypothesis | Data needed | Method | Metric | Success threshold | Effort | Status |
|---|---|---|---|---|---|---|---|---|
| 0 | RB-004 | Launch scoreboard: champion vs baselines (last-6 form, PPG × minutes, `ep_next`) on past GWs, against the ADR 0005 bar | silver, holdout harness, bootstrap snapshots | Measurement, no model change | sq err, bias, slope, deciles, Brier, top-20, captain | None (reproducible scoreboard) | S–M | Brief written; **first** |
| 1 | RB-002 | Confirm scale 1 (live champion since ADR 0002) on all GWs; BPS model beats scale 1 | silver player_gw (bonus, bps), holdout harness | Step 1 scale sweep; Step 2 BPS in sim | sq err, bias, bonus calibration, top-20 | Better sq err + bias, top-20 not worse, ≥ 6 GWs | S (step 1) / M | Step 1 done 2026-12-10: scale 1 stays (`results/RB-002.md`); step 2 next |
| 2 | RB-001 | Shrunk or decayed xG/xA rate beats the 50/50 season/last-6 blend | silver player_gw, team_gw; holdout harness | 6 variants vs champion | sq err 60+, bias, top-20, captain | sq err CI < 0, others not worse, ≥ 6 GWs | M | Brief written |
| 3 | — | Minutes model (P(start), P(60+)) beats the 6-GW window | player_gw minutes, availability, European fixtures | Classifier vs window | Brier P(60+), xpts sq err | Brier better, ≥ 6 GWs | L | Not briefed; brief after RB-004 if the starter under-prediction is the largest gap (walk-forward is enough, no need to wait for live grading) |
| 4 | — | Market blend of team goals by horizon | odds source (data-scout first) | Blend weight sweep | fixture goal log-loss, CS Brier | Better log-loss, ≥ 6 GWs | M + data | Not briefed (no data source yet) |
| 5 | RB-003 | Horizon 3/6/9, GW decay and hit rule; error by lead time (ADR 0003) | silver, holdout harness, plan_transfers, 5+ team ids | Part A error by lead; Part B rolling replay | realised pts vs hold; error by lead | ≥ +0.3 pts/GW (decay/hit), ≥ +0.5 (headline horizon) | M | Brief written; Part A can start now, Part B after T5 |
| 6 | — | Captain: mean vs upside vs EO | top-100 picks, sims | Replay | pts and rank gain | ≥ +0.3 pts/GW | S | Waits for Phase 3 |
| 7 | — | Chip timing (FH/WC/BB/TC) before GW19 expiry | Phase 3 chips optimiser | Value by GW | gain vs hold | — | M | Waits for Phase 3; time-critical |
| 8 | — | Defensive contributions hit rate by position and opponent | player_gw DC stats | Model vs 50/50 rate | DC calibration | Better Brier | M | Not briefed |
| 9 | — | Set pieces and penalties | penalty/corner order source | Add term | attacking sq err | Better | M | Not briefed |
| 10 | — | Bench order / autosub value | Phase 3 lineup | Replay | pts gained | — | S | Waits for Phase 3 |
| 11 | — | Price change prediction | prices_daily (since 2026-12-02) | Classifier | accuracy | — | M | Data too short |
| 12 | — | Optimiser: beam vs IP | Phase 3 | Replay | expected pts | IP ≥ beam (phase 3 gate) | — | Covered by Phase 3 gate |
| 13 | — | New data sources (Understat, FBref, odds, line-ups) | data-scout | Coverage/terms review | — | — | M | Phase 5 |

Ready for dispatch: RB-004 (first), then RB-001, RB-002 step 2, RB-003 part A.
