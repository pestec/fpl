# Contract — Gold, phase 3 (entry state, decisions, analysis, report)

Owner: tech-lead · quant-researcher (optimiser sign-off) · backend-engineer (schemas, wiring,
analysis) · frontend-engineer (report, app).
Status: **v0.1 (2026-12-10)**, draft. The first quant task (T2) reviews it and records changes in §10.
Builds on `docs/contracts/gold-phase2.md` v0.2.2: every rule in its §0 (naming `club_id` vs `team_id`,
units, provenance, storage, as-of, determinism, no literals) applies here unchanged.

## 0. Run model
- **Projection run** (team-agnostic): phase 2 tables plus the analysis tables in §7. `make sim` creates it.
- **Decision run** (one per team, `run_kind = 'decision'`): it points at a complete projection run
  **with sims** for the same `target_gw`. Phase 3 adds the steps below to it, in this order:
  1. `entry_state`: §2 (backend, T1)
  2. `plans` + `plan_moves`: §3 (quant, T3a/T3b)
  3. `lineup` + `captain`: §4 (quant, T2 functions called per plan)
  4. `sim_squad` for **every** plan, not just `hold`: phase-2 §8 columns unchanged (quant, T5)
  5. `chip_values`: §6 (quant, T4)
- `make sim` keeps its phase-2 behaviour (a decision run with `hold` only).
- `make report [GW=N] [TEAM=a,b]` runs a full decision run (steps 1–5) per team against the latest
  complete projection run with sims for that GW. If there is none, it fails with "run `make sim` first".
  It then renders the report (§8).
- **Expected points source:** optimisers use `gold.projections.xpts` summed per (player, gw) (a double
  GW sums both fixtures; a blank GW is 0). Risk metrics (haul/blank, P10/P90) come from `sim_player` /
  `sim_squad`. The optimisers never re-project.
- **Prices over the horizon:** constant at `now_cost` from the as-of `prices_daily` snapshot (no
  price forecast in the IP for v1). Owned players sell at `my_squad.sell_price`. A player bought and
  then sold inside the plan sells at the price paid.

## 1. Solver and determinism
- PuLP with the bundled CBC (`uv add pulp`, T2). `threads=1`, a fixed time limit from params, and
  the msg off. Any MIP gap must be logged in `plans.solver_gap`.
- Ties are broken deterministically: an objective term of `−1e-6 × rank(player_id)` (or an
  equivalent), so the same inputs give byte-identical outputs. A test asserts it.
- If the solver hits its time limit with a feasible solution, it writes `solver_status = 'time_limit'`.
  If it has no feasible solution, it raises (the run fails); it never writes a partial plan.

## 2. `gold.entry_state` — PK `(run_id, team_id)` — producer: T1 (backend)
| column | dtype | note |
|---|---|---|
| team_id, target_gw | Int32 | |
| bank | Int32 | tenths of £m, from the latest `my_entry_gw` row (bank before the target deadline) |
| squad_sell_value | Int32 | Σ `my_squad.sell_price` |
| free_transfers | Int32 | FTs available for `target_gw`, in [1, `rules.transfers.max_banked_free`] |
| ft_source | Utf8 | `derived` or `override` |
| picks_gw | Int32 | GW of the picks behind `my_squad` (`entries.last_picks_gw`) |
| chips_json | Utf8 | canonical JSON `{chip: {"available": bool, "expires_after_gw": int|null, "used_gw": int|null}}` for the **current half** |
**Free-transfer derivation** (rules interpretation, see the owner question in `docs/tasks/phase-3.md`):
GW1 has no FT count (pre-season changes are unlimited). From the start of GW2, `ft = 1`. After each
finished GW g ≥ 2: if `chip ∈ rules.transfers.chips_keep_banked` (wildcard, freehit), `ft` is unchanged;
otherwise `paid = event_transfers_cost / hit_cost`, `free_used = event_transfers − paid`,
`ft = clamp(ft − free_used + 1, 1, max_banked_free)`. Override: `config/team.yaml`
`free_transfers_override: {<team_id>: {gw: <target_gw>, ft: <n>}}`. It applies only when `gw` equals
the target GW, so a stale override does nothing and the log warns about it.
**Chip halves:** `rules.chips.first_set_expires_after_gw` (19) splits the season into GW1–19 and
GW20–38. Each chip in `rules.chips.names` is available once per half. It counts as used if a
`my_entry_gw.chip` row in that half names it.

## 3. `gold.plans` — PK `(run_id, team_id, plan_id, gw)` · `gold.plan_moves` — PK `(run_id, team_id, plan_id, gw, direction, player_id)`
- `plan_id Utf8`: `hold` (no transfers, every GW in the horizon) plus `p1`…`p5` in rank order. A plan
  is the IP optimum subject to **differing from every earlier plan in its GW+1 transfer set** (a cut on
  the in/out set of the first GW). `p1` is the unconstrained optimum. If `p1` is identical to hold
  (no GW+1 moves), `p1` still exists and the report says "roll the transfer". Fewer than 5 plans
  is fine if the model runs out of alternatives.
- Horizon `gw_from..gw_to` = phase-2 rule (`config/team.yaml horizon_gws`). No chips inside a plan in v1
  (chips are valued separately, §6).
- `plans` columns: `team_id, gw Int32`; `plan_id Utf8`; `plan_rank Int32` (0 = hold); `n_transfers,
  free_used, paid_transfers, hit_cost Int32` (hit_cost = paid × `rules.transfers.hit_cost`, points ≥ 0);
  `ft_before, ft_after Int32`; `bank_after Int32`; `xi_xpts Float64` (incl. captain ×2, from §4);
  `net_xpts Float64` (= xi_xpts − hit_cost); `objective Float64` (the IP's horizon objective, the same on
  every row of a plan); `solver_status Utf8` (`optimal`/`time_limit`); `solver_gap Float64 nullable`.
- `plan_moves`: `direction Utf8` (`in`/`out`), `player_id Int32`, `position Utf8`, `club_id Int32`,
  `price Int32` (buy = now_cost, sell = sell_price or the plan's price paid).
- **Invariants (tested):** for every plan and GW: 15 players, 2/5/5/3, ≤ `max_per_club` per club,
  `bank_after ≥ 0`, FT banking per `rules.transfers`, `ins` and `outs` equal in count and position,
  no player both in and out in the same GW. `hold` has zero moves.
- **Objective (v1):** Σ over horizon GWs of (XI xpts + captain bonus xpts + `optimise.bench_weight` ×
  bench xpts) × `optimise.gw_decay^(gw − gw_from)` − hit costs. `optimise.ft_value` (the points value of
  a banked FT at the horizon end) is added to stop end-of-horizon dumping. Params block in §9.

## 4. `gold.lineup` — PK `(run_id, team_id, plan_id, gw, player_id)` · `gold.captain` — PK `(run_id, team_id, plan_id, player_id)`
- `lineup`: one row per squad player per plan per GW. `role Utf8` (`xi`/`bench`); `bench_order Int32
  nullable` (1–4; 1 is the bench GK, per FPL slot 12; outfield subs ordered by xpts descending);
  `is_captain, is_vice Boolean`; `xpts Float64` (that GW's sum); `formation Utf8` (e.g. `3-4-3`, same on
  every row of a plan-GW). XI = valid formation per `rules.squad.formation_min/max` maximising xpts.
  Captain and vice per the rule below.
- `captain`: **target GW only**. Candidates = the plan's XI players ranked by `sim_player.mean` for
  `gw_from = gw_to = target_gw`, top `optimise.captain_candidates` of them. Columns: `rank Int32`,
  `mean, haul_pct, blank_pct, p10, p90 Float64` (player basis, owner Q2), `pick_safe, pick_balanced,
  pick_bold Boolean`. Rule: balanced = max mean; safe = min blank_pct; bold = max haul_pct (ties → higher
  mean → lower player_id). The `lineup.is_captain` row follows `config/team.yaml risk_appetite`.
  The vice is the next player by mean.

## 5. `gold.sim_squad` (extended, T5)
Phase-2 §8 columns, now with one row per plan (`hold`, `p1`…). Squads and captains come from
`lineup`. `hit_cost` is the plan's hit cost for the window. `net_after_hits_mean` = `xi_mean − hit_cost`.
`delta_vs_hold_mean`, `beats_hold_pct`, `worse_than_hold_pct` use common random numbers (phase-2 §9
keyed streams), so the deltas are paired.

## 6. `gold.chip_values` — PK `(run_id, team_id, chip, gw)` — producer: T4, T4b (v0.5)
One row per chip in `rules.chips.names` per horizon GW. Halves: GW ≤ `rules.chips.first_set_expires_after_gw`
is the first half, later GWs the second (`last_gw` = `season_last_gw(silver gameweeks)`, the max `gw`;
an input to `chip_values`, required when the horizon crosses the split).
- **Same half as `target_gw`:** `available` and `expires_after_gw` come from `entry_state.chips_json`
  (available, and gw ≤ expiry).
- **Later half:** a fresh set; every chip `available`, `expires_after_gw = last_gw`.
- An earlier half than target, or a GW past `last_gw`, raises.
`baseline_xpts Float64` = the p1 plan's net_xpts that GW. `chip_xpts Float64`, and `gain_xpts = chip_xpts − baseline_xpts`:
- freehit: the best 1-GW squad IP, budget = squad_sell_value + bank, no 3/club relief, XI + captain.
  A time-limited solve keeps its feasible value floored at the baseline; infeasible raises.
- wildcard: the horizon objective of an unlimited-transfer squad IP from that GW (no hits), minus p1's.
  Reported as horizon gain on the row of that GW. Not floored.
- bboost: p1's bench xpts that GW.
- 3xc: (`rules.chips.triple_captain_multiplier` − `rules.squad.captain_multiplier`) × p1 captain's xpts that GW.
`solver_status Utf8 nullable`: `optimal`/`time_limit` on valued freehit and wildcard rows; null on
bboost/3xc rows and on unavailable rows.
`recommend Utf8`: `play` if available, gain > 0 and this GW has the max gain among that chip's available
horizon GWs **in the same half** (tie → earliest GW), so at most one `play` per (chip, half);
`unavailable`; else `hold`. Expiry warnings are per (chip, half): if a half's set expires inside the
horizon and has never been `play`, the report warns "use or lose by GW{expiry}". Consumers key warnings
on (chip, expires_after_gw), never chip alone. No chip is ever played automatically.

## 7. Analysis tables (projection run, team-agnostic) — producer: T7 (backend)
- `gold.template` PK `(run_id, player_id)`: from `silver.top100_picks` at the latest GW ≤ as_of_gw.
  `n_entries Int32`; `owned_pct, captain_pct, eo Float64` (eo = Σ multiplier ÷ n_entries, so the
  captain counts ×2 and TC ×3; a fraction can exceed 1). `moves_in_3gw, moves_out_3gw Int32` (change
  in owners across the last 3 GWs of picks available, net per player).
- `gold.card_risk` PK `(run_id, player_id)`: `yellow_cards_season Int32`, `club_games_played Int32`,
  `threshold Int32`, `deadline_game Int32` (from `rules.cards`), `yellows_to_ban Int32`,
  `p_ban_next_gw Float64` (P(reaching the threshold in the next match before the deadline game), from
  `projections.yellow_prob`; 0 after the deadline game), `banned_next_gw Boolean` (already at the threshold).
- `gold.price_watch` PK `(run_id, player_id)`: `now_cost Int32`, `cost_change_event Int32`, `net_transfers_event
  Int64`, `net_transfer_ratio Float64` (net ÷ owners estimate from `selected_by_percent`), `rank_rise,
  rank_fall Int32`. **No rise/fall call in v1**: the data is too short to validate one (backlog #11).

## 8. Report (T8, frontend)
- File: `data/reports/{season}/gw{target_gw:02d}/t{team_id}/{run_id}.md`, plus a copy at `.../latest.md`.
  Git-ignored like all `data/`.
- Sections, in order: header (team, GW, deadline, `run_id`s, model versions, `params_version`,
  availability snapshot/note); squad flags (availability, card risk, price watch for owned players);
  transfer paths (hold + p1…p5: moves, hits, horizon net xpts, sim mean/P10/P90, beats-hold %); captain
  table (safe/balanced/bold marked, the risk_appetite pick in bold); XI + bench order per p1 and hold;
  chip table (gain by GW, recommend, expiry warning); top-100 EO for owned players and the captain
  candidates; known limitations (ADR 0001: xG over-performers may be under-projected).
- Every number is read from gold/silver; the renderer computes nothing beyond formatting and simple
  joins. A test renders a report from a synthetic decision run and compares it with a golden file.

## 9. Params added in phase 3 (T2/T3a; params version bump at merge, see `docs/tasks/phase-3.md`)
```yaml
optimise:
  bench_weight: 0.0        # weight of bench xpts in the transfer objective (challenger later)
  gw_decay: 1.0            # per-GW discount of future xpts (1.0 = none; challenger later)
  ft_value: 0.0            # value of one banked FT at horizon end (challenger later)
  captain_candidates: 5
  time_limit_s: 60
  max_transfers_per_gw: 2  # search bound per GW for p1..p5 (wildcards are §6, not plans)
```
These are neutral starting values, not tuned results. Tuning them is backlog #5/#6 (challengers).

## 10. Changelog
- **v0.5 (2026-12-11, tech-lead; specs in `docs/tasks/phase-3.md`)**:
  - **§6 second chip set (T4b):** a horizon GW in a later half than `target_gw` has every chip available,
    `expires_after_gw` = the season's last GW. `recommend` = `play` at most once per (chip, half).
    New column `chip_values.solver_status Utf8 nullable` (`optimal`/`time_limit`; null for bboost/3xc).
    `rules.chips.triple_captain_multiplier` (3) replaces the literal; TC extra = (mult − 2) × captain xpts.
  - **§5 sim_squad (T5):** gains `horizon Int32`; PK `(run_id, team_id, horizon, plan_id, gw_from, gw_to)`.
    Squads, captain and vice per GW come from `lineup`. Deltas and beats-hold are paired against the hold
    of the same horizon, after hits; ties count in neither.
  - **§3/§4 horizons (T3c):** `plans`, `plan_moves`, `lineup`, `captain` gain `horizon Int32` after `team_id`
    in their PKs. H ∈ `config/team.yaml plan_horizons` ([3, 6, 9]); headline `headline_horizon` (6).
    Hold rule: params `decision.hold_rule` (ADR 0003).
- **v0.4 (2026-12-10)**: T3a merged (QA PASS after one BLOCK).
  - **§1 solver:** CBC in its **default serial mode, no threads option** (the bundled Windows CBC crashes
    with `-threads 1` once a problem branches; QA reproduced it). Determinism comes from building the
    model in sorted player-id order, so the same inputs in any row order give identical output.
  - **§1/§3 market:** the transfer IP sees the **whole buyable market** (every player in `prices` plus
    the owned squad); there is **no candidate pool** (a pool was tried and removed: it kept 567–673 of
    ~700 players and was provably lossless only within one GW). An owned player missing from `prices` can
    be held or sold but not bought.
  - **Tie-break:** step = min(1e-6, 1e-3 / (Σ quota × n_players + 1)) per plan, spread over the GWs, owned
    players ranked first, then by id. The total perturbation is < 1e-3 pts. Preferring the lower id among
    exact clones is best-effort at ~700 players (the step is below CBC's tolerance).
  - **§3:** a player owned at the start cannot be bought back in the same plan once sold. `solver_gap`
    is 0.0 when optimal and null on `time_limit` (PuLP does not expose CBC's bound).
  - **§3 inputs:** `squad` = `my_squad` rows (player_id, position, club_id, sell_price); `prices` = buyable
    players (player_id, position, club_id, now_cost); `entry_state` (bank, free_transfers).
  - Runtime: 700 players × 6 GWs solves to optimal in about 18 s on the laptop.
- **v0.3.1 (2026-12-10)**: T7 merged (QA PASS after one BLOCK). §7: `card_risk.yellow_cards_season` =
  Σ silver `player_gw.yellow_cards` for gw ≤ as_of_gw (never `players.yellow_cards`); yellows count up to
  and including the club's 19th league game; `p_ban_next_gw` per match = p_available × (p60 + p1_59) ×
  yellow_prob, double GW = Poisson-binomial over matches ≤ game 19 in kickoff order, 1.0 when
  `banned_next_gw`, 0 with no projection or a blank GW. `price_watch` owners = selected_by_percent/100 ×
  silver `gameweeks.total_players`; rank ties → net transfers → player_id. `template.moves_in_3gw /
  moves_out_3gw` are non-negative counts from the net owner change across the last 3 GWs with picks,
  among entries present at both ends. The three tables are written by the `analysis` step in the
  `make sim` projection run (model_versions key `analysis`); `make project` is unchanged.
- **v0.3 (2026-12-10)**: T2 merged (QA PASS); QA's optimiser review folded in, decided by tech-lead.
  - §1 tie-break at pool size: the transfer/FH/WC IPs pass **one** id set for all GWs and keep the
    total perturbation below 1e-3 pts per plan (scale the step by 1/n or pre-filter the pool, which
    must keep every owned player plus the top candidates by horizon xpts per position). A test at
    pool size checks it.
  - §3 cuts: `hold` is not in the cut set. `p1` is unconstrained. Each `p{k}` (k ≥ 2) differs from
    `p1..p{k−1}` in its GW+1 in/out set, so if `p1` rolls (no GW+1 moves), `p2…` all move in GW+1.
    Later-GW moves may be shared between plans (intended). `max_transfers_per_gw` bounds every GW,
    banking included. Hits cost `rules.transfers.hit_cost` points each; `ft_value` is in points per
    banked FT at the horizon end (FTs ≤ `max_banked_free`).
  - §3/§4 captain in plans: `plans.xi_xpts` uses the IP captain (max xpts in the XI) for every GW.
    The target-GW `captain` table and `lineup.is_captain` follow `risk_appetite` (sim-based), and
    `sim_squad` simulates the lineup's captain, so the two can differ by design. The report shows both.
  - §4: `sim_player` always has single-GW rows (phase-2 §6), so each XI player has one for
    target_gw. If fewer XI players are simulated than `captain_candidates`, the table takes all
    of them. With a single candidate the table has no vice (the lineup vice comes from xpts). The
    wiring step drops `captain_table`'s `is_captain`/`is_vice` columns (they are not in the schema)
    and adds run_id, team_id, plan_id and provenance to the lineup and captain frames.
  - §6: the Free Hit still applies 3/club (FPL rule). Its budget is `squad_sell_value + bank`.
    Wildcard: same budget, prices held, no `max_transfers_per_gw` bound, no hits. Bench boost on p1's
    bench is a known simplification.
  - Optimiser inputs: NaN xpts raise `ValueError` (follow-up for lineup.py).
- **v0.2 (2026-12-10)**: T1 merged (QA PASS). §2: `target_gw` 1 raises; `bank` from the
  `my_entry_gw` row at `target_gw − 1` (a missing row raises "run make ingest && make build"); late
  joiners count from `entries.started_event`; in the second half `expires_after_gw` is null (= runs to
  GW38); a chip played in the target GW is not counted as used. Schemas add: `plan_rank` 0 ⇔ `hold`,
  hold has no `plan_moves`; `bench_order` set ⇔ role `bench`; captain ≠ vice, both in the XI;
  `gain_xpts = chip_xpts − baseline_xpts` (1e-6), `available` false ⇔ `recommend = unavailable`,
  `play` ⇒ gain > 0; `template.captain_pct ≤ owned_pct`; `price_watch.rank_rise/rank_fall` non-null ≥ 1.
  The writer requires `model_versions` keys `entry_state`, `optimise`, `analysis`.
- **v0.1 (2026-12-10)**: first draft (tech-lead).
