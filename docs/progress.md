# Progress log

Maintained by `tech-lead`. Newest entry first. One entry per task merged and one per gate reached.
For each gate, record the evidence (commands run, numbers, test counts) so the owner can check it
without re-running everything.

Template:

```
## YYYY-MM-DD — Phase N — <task or GATE>
- Branch / commits:
- Agent(s):
- What changed:
- Evidence: `make test` (N passed), backtest / validation numbers
- Open issues / next step:
```

---

## 2026-12-11 — Phase 3 — T10a merged (beam-search baseline)
- `worktree-agent-af190649b10e14719` (d3dad52, 538417f) → 65078f3. quant-researcher (the first agent hit the turn
  limit with uncommitted code; a finisher copied the three files unchanged into its own worktree, then 29 tests
  passed first time); QA PASS (1054 passed on a scratch merge).
- `optimise/beam.py`: hold/single/double per GW, beam 10, 10 candidates per position (new `optimise.beam` keys
  only, no version bump). Its output is built by the IP's own `_frames`, and it raises if its search score drifts from that
  objective. Synthetic markets, IP − beam: 0.011, 0, 4.889, 1.117; 700×6: 14.5 (beam 0.9 s vs IP 37 s).
- **main after merge: 1054 passed, 1 skipped, 1 xfailed.**
- Follow-ups: T10b replay must report the 700×6-style gaps on real GWs (gate evidence); `compare()` is p1 only;
  `transfers._frames` uses a literal `ft − free + 1` (should read `rules.free_per_gw`; same small fix as the
  `LAST_GW` literals). The old worktree `agent-aec26134b6bca8914` holds only the uncommitted copies (already in
  main); removing it needs `--force`, so it is left to the owner.

## 2026-12-11 — Merges: W5a prediction log, T5 plan sims · T4b held for TS2
- **W5a** (`worktree-agent-a493248cc7660f807`, ec22967) → a219639. backend-engineer; QA PASS (1004 passed on a
  scratch merge). `learn/predlog.py`, `gold.predictions` (LOG_TABLES, never written by a run), auto-log in
  `make sim`, `make log-predictions`. **GW15 backfilled live:** `20261210T185143Z` (v1) and
  `20261210T192414Z` (v2), 4,074 rows each (679 players × GW15–20), all `logged_at` < deadline 12-12 13:30 UTC;
  official = 192414Z. Contract notes to fold into predictions v0.2: model_version = player_points version;
  first fixture = lowest fixture_id (club_id, p_available too); xpts = Σ components tested not schema-checked;
  missing deadline → NotEligible; strict `<`.
- **T5** (`worktree-agent-aa917a56c7edc73b5`, 9080a3d) → 61a6f45. quant-researcher (hit the turn limit
  while its background suite ran, then reported); QA PASS (hold path byte-identical to main, 1025 passed).
  `sim/plans.py` (`simulate_plans`, `sim_plans`); `sim_squad.horizon` + new PK. 6 plans × 6 GWs × 5,000 sims
  in 0.32 s. **main after merge: 1025 passed, 1 skipped, 1 xfailed.** Notes for T6/T3c: sim_hist subject_id
  needs the horizon; `position` absent from `gold.lineup` (taken from projections); T6 writes sim_squad
  only via `sim_plans` in full decision runs; `weekly_report.py:323` must filter by horizon.
- **T4b** (`worktree-agent-a78a1e35d315de255`, 3c23d35): QA found no code issue but BLOCKED on
  `test_transfers.py::test_full_market_700_players_six_gws` (asserts `optimal`; 5 × 60 s-limited solves that
  hit `time_limit` under load). It also failed alone on main+W5a without T4b, so this is load, not T4b.
  **TS2** (quant-researcher, tests only) dispatched to make the 700-player tests load-robust; T4b merges after TS2.
  Contract §6 body rewritten to match v0.5 (QA finding). Follow-up: `LAST_GW = 38` literals in
  `analysis/entry_state.py` and `transform/gold/runs.py` → read silver gameweeks.
- T10a hit the turn limit with uncommitted code; a finisher agent is testing and committing it.
- QA left branches `qa-scratch-w5a` (worktree `C:/Users/Cosmin/Desktop/scratch-qa-w5a`) and `qa-t5-merge`;
  they need `-D`/`--force` to delete, so they are left to the owner.

## 2026-12-11 — Phase 3/4 — specs written; T4b, T5, T10a, W5a dispatched
- Owner said go (2026-12-11). Commit c2c0721: `docs/tasks/phase-3.md` specs for T4b, T5 (detail), T10a
  and T3c; contract `gold-phase3.md` v0.5 (second chip set, sim_squad `horizon`, horizons on plan tables,
  hold-rule params); new `docs/contracts/predictions.md` v0.1; new `docs/tasks/phase-4.md` (W5a).
- Dispatched in parallel: T4b, T5, T10a (quant-researcher ×3), W5a (backend-engineer, includes the GW15 backfill).
  Three of them touch `transform/gold/schemas.py`, each on a different table entry. Expect small merge
  conflicts; merge one at a time with `make test` between them.
- **For the owner at the gate:** the T3c hold rule reads "−4 needs ≥ +6" as gain net of the hit, scaling
  per paid transfer (−8 needs +12); free-transfer plans need gain > 0 only.

## 2026-12-10 — Tooling — TS1 merged (cheaper tests)
- Branch `worktree-agent-ab01be54bd294e3dd` (b4b6e18, 669f74f) → 5e15831. backend-engineer; QA PASS (scratch merge,
  989 passed twice, lint green). Owner-authorised hook change: edits run only the mapped test folder/file
  (`-m "not slow" -x`); docs/config run nothing. `pytest-xdist`, `make test`/`test-fast` with `-n auto`;
  5 optimiser tests marked slow (still in `make test`); no test removed, no assertion changed.
- Fast suite 189 s → 33 s (after merge: 979 passed). Full suite 490 s → about 140–170 s; one 700×6 top-5 test
  (~2 min) bounds it.
- Follow-up: the hook no longer maps `/app-web/`; add `web/` → its tests when the web app (W2) lands.

## 2026-12-10 — Merges: RB-004 scoreboard, TR-018 Plan page
- **RB-004** (`worktree-agent-a8d1a1e58d61ef1cd`, 84f5dc3) → 23b6d4d. quant-researcher; QA PASS. `make scoreboard`
  (ADR 0005 bar, B1/B2/B3, deterministic, read-only). Champion GW6–14: 10/17 pass; fails calibration
  (starter bias +0.42, slope 0.81/0.53, deciles). After merge: 981 passed, lint green. QA wording
  fixes applied to RB-004.md (7102376).
- **TR-018** (`worktree-agent-ab66e942ad888125c`, a9c2dd4) → d2ff11f. frontend-engineer; QA PASS (full run on the
  identical scratch merge: 985 passed). Plan page reads/writes `docs/tracker.md` notes only.

## 2026-12-10 — Logging — GW15 re-logged on params v2 (L15b)
- ops-runner. Projection run `20261210T192414Z-projection-gw15` (created 19:24:14 UTC, complete, params v2,
  inputs_hash e091b14f…, 5,000 sims, seed 13) and decision run `20261210T192421Z-decision-gw15-t312597`.
  The v1 runs (18:51) are kept. Old `my_*` tables confirmed gone from silver and DuckDB.
- 312597 GW15: XI mean 62.46 (v1 54.72); captain Barnes 6.36, vice Haaland 6.32. Bentley 0.00 is correct
  (third-choice GK, 0 minutes all season, status a, no news). `runs.logged_at` is null on all runs —
  phase 4 W5 (`gold.predictions`) must set it.

## 2026-12-10 — Merges: M3, T3b, P0 (params v2); tracker; TS1 started
- **M3** (`worktree-agent-a181e13d9f354d38c`, ca3ec1d) → 7ca12fd. backend-engineer; QA PASS (same-bronze hashes
  identical for all 11 tables; stale tables dropped). Live silver rebuilt. Contract docs still say
  `my_*` — tech-lead follow-up.
- **T3b** (`worktree-agent-a9e8573621af0bfd0`, 5f50232) → 6e5a91e. quant-researcher; QA PASS. Top-5 paths via
  no-good cuts on the GW+1 set; `plans.horizon_net_xpts`, `horizon_hits` (gold PLANS schema follow-up);
  700×6 top-5 105–122 s all optimal — alternatives run in full/async mode only (tech-lead decision).
- **P0** (`worktree-agent-af3a5aae074bffcfa`, e550327, containing 8b491d4) → 4c3a743, **owner approved**.
  params v2, `bonus.scale: 1`; repro profile keeps scale 0. After merge: 956 passed, lint green; `make repro`
  unchanged (MAPE 4.01 %, XI 56.96, Barnes/Rogers FAIL as documented); holdout GW6–14 champion bias −0.434.
- CM1 CLAUDE.md edits merged (88077ef, owner approved). `docs/tracker.md` added (all activities, agents,
  owner notes). Owner asked for test cost cuts: TS1 dispatched. L15b (GW15 on v2) dispatched.
  Owner asked tech-lead to push: declined (hard rule); owner pushes.

## 2026-12-10 — Plan — owner answers acted on; roadmap; GW15 logged
- Source: `docs/strategy/2026-12-10-owner-answers-for-tech-lead.md` (Q-S1–Q-S9, ADRs 0001–0005).
- **GW15 logged before the deadline (L15, ops-runner):** projection run `20261210T185143Z-projection-gw15`
  (created 2026-12-10 18:51:43 UTC, complete, 679 players, 5,000 sims, seed 13, inputs_hash 373d6a41…,
  **params_version 1**, i.e. bonus scale 0 because P0 is not merged yet) and decision run
  `20261210T185151Z-decision-gw15-t312597`. No `gold.predictions` table yet (phase 4 W5); the run is
  kept as the record. If P0 is approved and merged before 12-12 13:30 UTC, re-log GW15 on v2 (L15b);
  both runs stay.
- `docs/phases.md` re-sequenced to 7 phases (local first; phases 4–5 in parallel with 3; phase 5 =
  ADR 0005 bar; phase 6 = Azure move + open beta; phase 7 = continuous learning + paid next season).
  Backlog tests 41 passed on it. `docs/PRODUCT.md` §6/§7/§9 and the CLAUDE.md appendix re-drafted.
  `docs/tasks/roadmap.md`: tracks, order, **Azure move estimate 2027-01-26 (before GW23)**.
- Dispatched: P0-finish (reconcile params v2 with R1/R2a), RB-004 scoreboard, M3 rename; T3b running.

## 2026-12-10 — Phase 3 — T4 merged (chip values and chip call)
- Branch `worktree-agent-a12e7a0f2af447979` (fa4d148, 280d241) → main 62c2125; worktree removed.
  quant-researcher; qa-reviewer PASS.
- `optimise/chips.py`: FH 1-GW squad IP (budget = sell value + bank, 3/club, gain ≥ 0), WC horizon IP
  (banked FTs kept through the WC week, normal rules after), BB = p1 bench, TC = p1 captain; play/hold/
  unavailable; `expiry_warnings()`. 700 players: 1.3 s FH-only (312597), 32 s with all chips.
- **main after merge: 945 passed, 1 skipped, 1 xfailed; lint green.**
- Follow-ups (T4b, before any 9-GW plan): value GW20+ with the second-half chip set and pick play per
  (chip, half); add `chips.triple_captain_multiplier` to rules.yaml (replaces the `TRIPLE_EXTRA`
  literal); FH should not raise on a time-limited solve; contract §6 amendments (WC baseline = Σ p1 net
  g..gw_to, unavailable rows unvalued, expiry warnings as a function).

## 2026-12-10 — Tooling — BL-fix merged (main green again)
- Branches `worktree-agent-a954bec6d7a322790` (4a28904) + `…a38c5c4f7d765c92b` (255f6c5) → main baae66c;
  worktrees and branches removed. backend-engineer ×2; qa-reviewer BLOCK (warnings check loosened) → the
  exact fix QA prescribed and validated (strict `warnings == []`, 41 passed on main's docs), plus QA's
  optional numerator check; tech-lead read the 2-file diff and merged.
- Real-docs smoke tests are structural now (phase count derived from `## Phase N` headings; numerator =
  phases DONE). Phase 6 in `docs/phases.md` rewritten as bullets (7f1412e).
- **main after merge: 930 passed, 1 skipped, 1 xfailed; lint green.** Next: T3b and T4 in parallel.

## 2026-12-10 — Phase 3 — T3a merged (transfer IP, hold + p1) · main red from a docs change
- Branches T3a `worktree-agent-a4cf107f7cea5a980` (c1dd8fd, 839a188, 3cefbd6) + T3a-fix
  `…a56e42fc5362ac77b` (3c84b98, f2bc1f8) + T3a-fix2 `…a42e67c35d3d5810d` (fc4c1b8, ccb7741) → main 03432e7.
  Worktrees and branches removed. A directory for a4cf… stays on disk (Windows "Invalid argument"); it is
  deregistered from git and safe to delete by hand.
- Agent(s): quant-researcher ×3; qa-reviewer BLOCK (pool lost 2.49 pts on an adversarial market), then PASS.
- What: `optimise/transfers.py` `plan_transfers` (6-GW IP over the whole market: budget with sell prices,
  2/5/5/3, 3/club, FT banking to 5, hits, max transfers per GW, §3 objective; hold + p1 frames);
  `_constraints.solver` without threads. Contract gold-phase3 v0.4.
- Evidence: QA re-ran the adversarial market (p1 optimal, 222.3141 = full-market optimum by construction);
  700×6 solves optimal in 17.9–18.2 s; the branch had 930 passed, ruff clean.
- **main after merge: 928 passed, 2 failed.** Both failures are BL-001 backlog-dashboard tests that pin the live
  `docs/phases.md` (5 phases); the 60600d3 re-sequencing added phase 6. Not T3a. BL-fix (backend-engineer)
  dispatched: make the real-docs smoke tests structural. **Hold T3b/T4 until main is green.**
- Follow-up: test an owned player missing from `prices` (held/sold, never bought).

## 2026-12-10 — Direction change: public platform for all FPL managers (owner)
- Owner: fpl-intel is "a platform for all FPL players to make informed decisions on their transfers,
  whether to transfer or keep the current team and the best first eleven", "similar but much better
  than fplcopilot.com". Tech-lead updated the plan: `docs/PRODUCT.md` (new), `docs/PLAN.md` goal/scope,
  `docs/phases.md` re-sequenced (3 decision engine + `recommend()` + latency; **4 public web MVP**;
  5 learning loop + better models; 6 accounts/growth after the terms review), `docs/tasks/phase-3.md` T11
  what-if + T12 `recommend()`.
- Overrides earlier decisions (owner to confirm, PRODUCT.md §9): localhost-only (Q-N7), no v2 build before
  phase 5 (Q-N1), M1 (yes: on-demand team fetch), M2 (requested teams only, cached).
- data-scout dispatched: fplcopilot.com + competitors review, FPL/PL terms of use (facts only; lawyer
  before any commercial launch). Results go into PRODUCT.md §4 and §8.
- Proposed CLAUDE.md edits are in the PRODUCT.md appendix (owner applies them).

## 2026-12-10 — Phase 3 — R2a merged (RB-001 part 1: attack-rate windows) · live silver rebuilt
- Branch `worktree-agent-a1366b646c81b497d` (9515c7e, 786d88c) → main 208eb8f; worktree removed.
  quant-researcher; qa-reviewer PASS (all numbers reproduced).
- Result `docs/research/results/RB-001.md`: **champion blend kept**. C2 recent-only worse (attack sq err
  60+ +0.023 [+0.004, +0.042]; top-20 −0.128 [−0.217, −0.050]); C1 season, C3 decay 4/8 span 0.
  More weight on recent form → worse. R2b (C4 shrinkage, C5 finishing) should start from blend/season.
- Evidence: main after merge **907 passed, 1 skipped, 1 xfailed; lint green**. `make build` re-run on
  live bronze after the merge (adds `gameweeks.total_players`).
- **P0 reconcile list (for its finisher):** keep VARIANTS union incl. `bonus1`/`bonus05`/`bonus0` (R1/R2a
  use them) plus P0's `v1`; `attack_sweep.py` must call `reference_check(..., profile=None)`; update
  RB-001.md wording ("base = champion, params v2"); re-run `make test` and both sweeps.
- Minor: RB-001 C2 |bias| on total/all slightly worse, not stated; holdout `gw_rows` docstring wrap.
- Open at stop: T3a with QA (pool-vs-full-market check, CBC threads change); P0 awaiting owner.

## 2026-12-10 — Phase 3 — T3a QA BLOCK → T3a-fix dispatched
- Branch `worktree-agent-a4cf107f7cea5a980` (c1dd8fd, 839a188, 3cefbd6). QA on a temporary merge with
  main: 912 passed, ruff clean; slow 700×6 solve 8.09 s.
- **BLOCK:** `candidate_pool` keeps a strict price/xpts Pareto frontier, so only one of N tied cheapest
  players survives. On QA's adversarial market (12 tied £4.0m DEFs), pool p1 = 188.92 vs full market
  191.41 (−2.49, both optimal). On random 300–700-player markets the pool was lossless (0.0000).
- **Accepted:** removing CBC `threads=1`. QA reproduced the crash on the transfer IP (~99 s then
  "Error while trying to execute"; 0.5 s without it), and determinism holds without it. Contract §1
  to read "CBC default serial mode" when T3a merges.
- T3a-fix (quant-researcher) dispatched: dominance-safe pool (k per price level, per-GW dominance), tie-break step
  scaled to keep < 1e-3, regression tests (adversarial case, tied fodder, seeded pool-vs-full property),
  slow test asserts `optimal`, `solver_gap` on time_limit.
- T3a-fix result (`worktree-agent-a56e42fc5362ac77b`, 3c84b98, f2bc1f8): dominance-safe pool, lossless on
  QA's market and 3 seeded markets, but it keeps 567–673 of ~700 players, is provably lossless only within one GW,
  and adds ~2 min of slow tests. **Tech-lead decision (simplest correct design): drop the pool, solve
  the full market.** T3a-fix2 dispatched. Determinism comes from sorted-id model build; lower-id
  preference among exact clones is best-effort (step below CBC tolerance at ~700 players).

## 2026-12-10 — Phase 3 — T7 merged (analysis tables)
- Branches `worktree-agent-a2be14b31bfe4340d` (31fb897) + fix `worktree-agent-aa9fead2b41050e47`
  (0977057, bb1c738) → main 14ef6bf; both worktrees and branches removed.
- Agent(s): backend-engineer ×2; qa-reviewer BLOCK (A: gold step read bronze `total_players`; B:
  `card_risk` used latest `players.yellow_cards`, look-ahead), then PASS.
- What: `analysis/{template,cards,prices,pipeline}.py`; `analysis` step in the `make sim` projection
  run; silver `gameweeks.total_players` (silver contract v1.3; gameweeks fingerprint re-pinned, the
  other four core hashes unchanged); `rules.yaml` cards comment: "up to and including the club's 19th
  league game". Contract gold-phase3 v0.3.1.
- Evidence: main after merge **890 passed, 1 skipped, 1 xfailed; lint green**. EO hand-check on recorded
  top-100 (3 entries): 411 owned 1.0 / captain 1/3 / eo 1.0; 366 2/3 / 1/3 / 1.0; 124 1.0 / 0 / 2/3.
- Live silver must be rebuilt (`make build`) for `total_players` before the next `make sim`; deferred
  until R2a, which reads live silver, finishes.
- Follow-ups: stale `analysis/prices.py` docstring (still says bronze); **CLAUDE.md says "5 yellows
  before a club's 19th game" → owner to reword "up to and including"**.

## 2026-12-10 — Tooling — BL-001 merged (backlog dashboard)
- Branch / commits: `worktree-agent-a99af6746f19ed1fc` (bd2b70e, e5beee2, a43121e; backend-engineer hit
  the turn limit after committing) + fix-up `worktree-agent-ab6ed77edb3a250af` (38b865f merge, 688fe24)
  → main 037ee5b. Both worktrees and branches removed.
- Agent(s): backend-engineer ×2; qa-reviewer BLOCK (real-docs smoke test froze phase-3 statuses that main
  had already moved past), then PASS.
- What changed: `src/fpl_intel/backlog/` (read-only parsers for phases/tasks/progress/research; lossless
  reader/writer for `docs/backlog.md` with sha256 conflict check and atomic replace; derived task and
  phase status), `paths.docs_root()` (`FPL_DOCS_ROOT`), Streamlit page `app/pages/4_Backlog.py`
  (`make app` → Backlog). Owner request; outside the phase plan. Contract `docs/contracts/backlog.md`
  v0.1.1; seeded `docs/backlog.md` (BL-001…BL-016).
- Evidence: `make test` on main after merge 867 passed, 1 skipped, 1 xfailed; ruff clean on src/tests/app.
  QA served the page headless on a copy of the docs (200). Tests never write the real `docs/`.
- Open: `make lint` fails on main only because of the owner's `.claude/hooks/run_tests_if_code.py`
  (3 ruff errors + format); owner to fix or exclude `.claude/` from ruff. From now on tech-lead triages
  `proposed` items in `docs/backlog.md` at each phase plan.

## 2026-12-10 — Phase 3 — R1 merged (RB-002 step 1: bonus scale sweep)
- Branch `worktree-agent-a1d890aee13d07169` (a5a783d; quant-researcher hit the turn limit right after
  committing) → main ab7c778; worktree and branch removed. qa-reviewer PASS, every headline number
  reproduced on live silver (built 2026-12-10T16:05:25Z).
- Result `docs/research/results/RB-002.md`, GW6–14 (9 GWs): **scale 1 stays the champion** (confirms ADR
  0002). Bias `all`/`60+`: scale 1 −0.434/−0.839, 0.5 −0.525/−0.953, 0 −0.616/−1.067 (|bias| worse,
  significant). 60+ sq err: bonus0 +0.126 [+0.028, +0.229]. Top-20: bonus05 −0.117 [−0.250, +0.006],
  bonus0 −0.167 [−0.383, +0.067] (significant only on GW6–12: −0.293). bonus05 wins sq err on
  `projected`/`all` only. Finding for step 2: the per-player bonus/90 has the right mean but too much
  spread (top decile 0.89 predicted vs 0.42 actual) → challenger: shrink toward a positional prior.
- Evidence: main after merge **826 passed, 1 skipped, 1 xfailed; lint green**.
- Follow-ups (minor): label the "19 % under 450 min" / "1,505 zero-bonus" figures as ad hoc (not
  produced by `bonus_sweep`); `bonus_deciles` ties in deciles 1–5; optional `make bonus-sweep`.
- **P0 reconciliation:** P0 conflicts in `holdout.py` and `Makefile`. Its finisher keeps the union of
  VARIANTS (`champion, v0, v1, bonus1, bonus05, bonus0, bonus025, denom_pa`), P0's `profile=None`,
  P0's repro help text and R1's holdout line.

## 2026-12-10 — Phase 3 — T8a merged (report renderer)
- Branch `worktree-agent-a186e004c339d1387` (1bde289) → main 6d37572; worktree and branch removed.
- Agent(s): frontend-engineer; qa-reviewer PASS.
- What: `report/weekly_report.py` (`ReportInputs`, `render_report`, `load_report_inputs`, `write_report` →
  `data/reports/{season}/gw{NN}/t{team}/{run_id}.md` + `latest.md`, atomic); synthetic decision run
  validated against the T1 schemas + golden file `tests/fixtures/report/weekly_t312597.md`;
  `.claude/commands/fpl-week.md` takes `TEAM=<id>` and runs ingest → build → sim → report.
- Evidence: main after merge **808 passed, 1 skipped, 1 xfailed; lint green**.
- Follow-ups → T8b: one line explaining the two captain bases (Net xPts = IP captain; sim columns
  and captain table = risk_appetite); an unknown risk_appetite must raise; `/fpl-week` step 4 → "phase 4:
  skip if gold.predictions is not implemented"; drop the unused `names`/`fixtures`; pin the golden
  to `eol=lf`; an integration test on a real decision run. Contract v0.4 (with T3b): horizon-total
  columns on `plans`, headline `sim_squad` window, target-GW-only lineup in §8, squad-section silver
  columns, `template.moves_*` are non-negative counts.

## 2026-12-10 — Phase 3 — T2 merged (lineup + captain)
- Branch `worktree-agent-abf0150439785ed09`: quant-researcher hit the 40-turn limit with the work
  uncommitted; tech-lead committed it unchanged as WIP 1a48c9d (42 optimiser tests green, full suite 699,
  ruff clean) → QA PASS → main e257aa3. Worktree and branch removed.
- What: `uv add pulp` (3.3.2, bundled CBC); `optimise/_constraints.py` (SquadRules, add_squad/xi/captaincy,
  tie_break, solve: threads 1, msg off, time limit from params; infeasible raises); `optimise/lineup.py`
  (`best_lineup`, `captain_table`, `set_captain`); params `optimise:` block with the contract §9 values
  (no projection change; the params version moves to 2 together with P0, whose changelog must mention it).
- Evidence: main after merge **776 passed, 1 skipped, 1 xfailed; `make lint` green** (T2's pyproject
  adds `.claude` to ruff `extend-exclude`, which is outside the spec but harmless, so main lint is green again).
  Lineup agrees with `sim/squad.pick_lineup` on 25 seeded random squads and the GW13 recorded squad.
- Contract v0.3 folds QA's optimiser review (tie-break at pool size, cuts, captain basis, FH/WC
  budgets). Follow-ups: NaN xpts guard in lineup.py; wiring drops captain_table's is_captain/is_vice.

## 2026-12-10 — Phase 3 — P0 reviewed (QA PASS), held for the owner
- Branch `worktree-agent-ac93a4573ec690ea9` (8b491d4). quant-researcher hit the 40-turn limit after
  committing; tech-lead ran the evidence. Not merged (champion change: owner approval required).
- `make repro`: identical to main (fixtures 2.08 % / 4.54 %, MAPE 4.01 %, XI 56.963; Barnes/Rogers
  strict xfail unchanged); header "params v2 + repro profile {'bonus.scale': 0}".
- `make holdout` GW6–12 on live silver (built 2026-12-10T16:05:25Z): champion scale 1 bias ≈ −0.434
  (T6a v0 −0.435). v1 (scale 0) − champion: abs err −0.044 [−0.056, −0.032]; 60+ sq err +0.141
  [0.020, 0.261]; top-20 −0.293 [−0.493, −0.079] (now excludes 0; T6a [−0.486, −0.000]).
- QA: 660 passed, 1 skipped, 1 xfailed; ruff clean on src/tests. Caveat for the owner: scale 1 loses on
  MAE (the median metric); changelog should cite the newer top-20 interval. `holdout.VARIANTS`:
  `bonus1` → `v1` (scale 0): possible small conflict with R1.

## 2026-12-10 — Phase 3 — T1 merged (entry state + phase-3 gold schemas)
- Branch `worktree-agent-a7e337081c315270d` (49b8575) → main 5a117e7; worktree and branch removed.
- Agent(s): backend-engineer; qa-reviewer PASS.
- What: `analysis/entry_state.py` (FT derivation, override, chip halves), `rules.transfers.chips_keep_banked`,
  `team.free_transfers_override`, gold schemas for all 9 phase-3 tables, `PER_TEAM_TABLES`.
- Evidence: main after merge 734 passed, 1 skipped, 1 xfailed. QA hand-checked the 312597 FT trace
  (recorded: GW14 ft 1, bank 39) and live silver target GW15: **ft 1, bank 23, sell value 987, only
  freehit available (expires after GW19)**.
- Contract folds (v0.2, tech-lead): target_gw 1 raises; bank from the row target_gw−1; late joiners
  count from `started_event`; second-half `expires_after_gw` null (= runs to GW38); a chip played in
  the target GW is not counted as used; schema extras (plan_rank 0 ⇔ hold, bench_order ⇔ bench,
  captain ≠ vice, chip gain identity, play ⇒ gain > 0); `model_versions` keys `entry_state`,
  `optimise`, `analysis` required by the writer (T6/T7).
- Follow-ups: `LAST_GW = 38` literal in entry_state.py and runs.py; `price_watch.rank_*` non-nullable
  (T7 must fill or relax); `make lint` red on main only from `.claude/hooks/run_tests_if_code.py`
  (owner to fix).

## 2026-12-10 — Phase 3 — O1 done (live ingest + build) · hook fixed · P0, T1, T2 dispatched
- O1 (ops-runner): `make ingest` exit 0, bronze `data/bronze/fpl/14/20261210T155742Z`, 901 files, 0
  errors, 451 s; `make build` exit 0, 7 s, silver built_at 2026-12-10T16:05:25Z. Rows: teams 20,
  gameweeks 38, players 679, fixtures 380, prices_daily 2031, player_gw 9267, team_gw 280,
  my_entry_gw 14, my_squad 15, entries 1, top100_picks 3000. No BLANK/DOUBLE, no validation warnings.
  Finished GWs 1–14; next **GW15, deadline 2026-12-12 13:30 UTC**. 312597 GW14: sum(now_cost) 1010,
  sum(sell) 987, bank 23, FPL value 1031 (price moves since the GW14 snapshot; the known phase-2 item).
  312597 made 1 free transfer (cost 0) in each of GW10–14, so T1 should derive **1 FT for GW15**.
- Hook: the owner added `.claude/hooks/run_tests_if_code.py`; tech-lead tested it (docs path exit 0;
  src path runs the fast suite, exit 0, 100 s while O1 was running) and committed it unchanged
  (04ec2a3) so agent worktrees have it.
- Dispatched in parallel, each in its own worktree: P0 (quant, params v2), T1 (backend, entry state +
  schemas), T2 (quant, lineup + captain).

## 2026-12-10 — Phase 3 — Started: plan + contract v0.1
- `docs/tasks/phase-3.md` (O1, P0, R1, R2, T1–T10, gate) and `docs/contracts/gold-phase3.md` v0.1.
- O1 (live `make ingest && make build`, ops-runner) dispatched; live silver stopped at GW13 (built 2026-12-03).
- **Blocker for code tasks:** the owner's uncommitted `.claude/settings.json` change points the
  PostToolUse Edit/Write hook at `python .claude/hooks/run_tests_if_code.py`, and that file does not exist.
  Every Edit/Write by any agent now gets a blocking hook error (the edit itself lands). Code agents are
  held until the owner adds the script or reverts the hook (tech-lead does not edit `.claude/`).
- Owner questions: Q-P3-1 (FT rule interpretation), Q-P3-2 (no chip stacking inside plans in v1).

## 2026-12-10 — Phase 2 — GATE ACCEPTED by the owner; Phase 3 starts
- Owner decisions (relayed via fpl-strategist, recorded in `docs/decisions/open-questions.md`):
  - **Q-S2 yes → ADR 0001:** gate accepted with the Barnes/Rogers attack-rate misses documented. The
    strict xfail `test_reference_run_passes_the_gate` stays. The attack-rate question becomes research
    brief **RB-001** (challenger vs held-out actual points, not vs the chat reference).
  - **Q-S1 yes → ADR 0002:** live recommendations use **full bonus (`bonus.scale: 1`)**; scale 0 only
    as the GW13 repro profile (`make repro` + reference test). Delivered as params **v2** through an
    owner-approved PR (no merge by tech-lead), with a `make holdout` re-run recorded here.
- Research backlog `docs/research/backlog.md`: dispatch RB-002 step 1 (bonus scale sweep on all
  finished GWs) first, then RB-001.
- Housekeeping found at gate acceptance:
  - **T0 (team id as input) is already complete**: T0a 2be797c, T0c dd3ca3a, T0b df95fd4, all merged
    in phase 2; its worktree no longer exists. Nothing to resume. Phase 3 builds on the per-team
    silver/gold keys (decision runs are per `team_id`). M1/M2/M3 (multi-team-plan §13) stay open
    with the owner; nothing in early phase 3 depends on them.
  - `.claude/worktrees/agent-ac33ff574b150c91c`: kept (paused D2, uncommitted design files).
  - `.claude/worktrees/qa-f1`: **not a registered git worktree** (no `.git`; `git worktree list` does
    not show it). It is a plain copy of the repo from 2026-12-02 18:05 (QA's F1 review scratch), 540 MB,
    mostly `.venv`; its `data/` holds only `.gitkeep`. No unique work found. Left in place; the owner
    may delete it (tech-lead does not touch `.claude/`).
  - Uncommitted `.claude/settings.json` change and `.claude/agents/fpl-strategist.md` are the owner's
    and were not committed by tech-lead.

## 2026-12-03 — Phase 2 — GATE reached (stopped for the owner)
- Main at 0acf467. Gate runs by ops-runner on 39aeb19 (T6c, merged after, changes no model output:
  QA showed `make repro` and `make holdout` identical on main and branch). Logs:
  `scratchpad/gate/` (session-local).
- **Same seed → identical output: PASS.** `make sim GW=13` twice: projection runs
  `20261203T205620Z` / `20261203T205629Z-projection-gw13` and decision runs
  `…205625Z` / `…205634Z-decision-gw13-t312597` have identical `sim_player` (3,983 rows),
  `sim_hist` (88,146 + 773 rows), `sim_squad` (7 rows) and `inputs_hash`. `make repro` twice:
  byte-identical.
- **5,000 sims in reasonable time: PASS.** 5,000 sims × GW13–18 × all players in 0.2 s (sim step); `make
  build` 8 s, `make project` 1 s, `make sim` 6–7 s end to end. `params_version` 1 on every run.
- **GW13 within ~5 %: PARTIAL.** `gate_verdict` (seed 13, 6,000 sims, params v1):
  fixture rates 2.08 % mean / 4.54 % max, 20/20 ✓; player-mean MAPE 4.01 % ✓; XI 56.96 v 57.7
  (−1.3 %) ✓; per-player cap ✗ on **Barnes −10.0 %** and **Rogers −10.0 %** (caps 7.6 / 7.7 %; ~11
  se of the mean; same on 5 seeds). Inputs at club level, minutes and cs match the reference; the gap
  is each player's own attack rate (see T6b). Not tuned away; recorded as a strict xfail.
- Live vs offline extract: XI 56.946 v 56.963; 15 players within 0.06 pts.
- Tests: `make test` 657 passed, 1 skipped, 1 xfailed (the gate miss); lint green.
- Known non-blocking items carried forward:
  - **Bonus:** `bonus.scale` 0 is the owner's choice, not a backtest win; full bonus is a phase-4
    challenger.
  - **Sim log line:** the decision-run XI log prints xpts beside the sim mean, so the per-player
    figures look inconsistent. QA: cosmetic only, the draws are identical. Relabel it.
  - **`make test-fast`:** about 28 s, at the 30 s target.
  - **Process-local sweep:** the `_tmp` sweep only cleans up after its own process.
  - **Venue league averages:** venue-specific league averages are a challenger.
  - **Injured players' share:** an injured player's share is reallocated to the rest of his club.
  - **`my_squad` value check:** the GW13 squad value is 1029 v bank + sell (from the build log).
  - **Unprojected players:** two players (676, 677) are missing from the availability snapshot.
  - **`make help`:** breaks under sh.
  - **Test reason string:** the `MISSES` reason should say "~11 se" (QA).
- **Owner decision needed:** accept the gate with Barnes/Rogers documented, or investigate their
  attack rates first (proposed as a phase-4 challenger: xG/xA window, finishing term).

## 2026-12-03 — Phase 2 — T6c merged (QA follow-ups)
- Branch / commits: `worktree-agent-a8d3711060e274051` (1356589, e86d2f4, 26ad4e0, 6745f09,
  fa0785d), merged 0acf467. Worktree removed.
- Agent(s): quant-researcher; qa-reviewer PASS.
- What: extract size bound 100 KB; extract default path from `REPO_ROOT`; `holdout.py` documents its
  residual leaks and drops `players.team_id` (guard refuses it); `models/console.utf8_stdout()` in
  CLI `main()`s, so `make holdout` works on a cp1252 console; `MISSES` wording softened.
- Evidence: `make repro` and `make holdout` (live) are identical on main and the branch.
- Tests: 657 passed, 1 skipped, 1 xfailed; lint green.

## 2026-12-03 — Phase 2 — T6b merged (params v1, gate verdict)
- Branch / commits: `worktree-agent-a111cb71f1bdfa472` (062e47c, 516ce54, 96724a1, 5f6926f, WIP
  49f50bf preserved by tech-lead at the turn limit) + finisher `worktree-agent-a65d445ec61176bb0`
  (0b84e6c, d247076), merged 5b2b12d. Worktrees removed.
- Agent(s): quant-researcher ×2; qa-reviewer PASS.
- What: `config/params.yaml` **version 1**: `bonus.scale: 0` (owner's reproduction decision; comment
  states it is not a backtest win, with the T6a numbers), `player_attack.share_denominator:
  team_strength` (neutral on the hold-out, GW13 reference MAE 5.02 → 4.01 %). `gate_verdict` in
  `models/reference_check.py`, printed by `make repro`: each fixture rate ≤ 5 %; player mean MAPE ≤ 5 %;
  per-player cap 5 % + (2·√2·se + 0.005)/ref (Monte Carlo noise of model and reference + reference
  rounding; not fitted to any player); XI ≤ 5 %; defined at ≥ 6,000 sims; haul/blank reported in pp,
  not gated.
- Evidence (`make repro`, seed 13, 6,000 sims, params v1): fixtures 2.08 % / max 4.54 %, 20/20;
  player MAPE 4.01 %, max 10.04 %, 10/15 within 5 %; XI 56.96 v 57.7 (−1.3 %); haul 1.1 pp, blank
  3.0 pp mean abs diff. **GATE: FAIL** on Barnes (5.53 v 6.15, −10.0 %, cap 7.6 %) and Rogers (4.91 v
  5.46, −10.0 %, cap 7.7 %), same on 5 seeds. Per-player se 0.029–0.055 pts.
- Misses (report only): club rates, minutes and cs match the reference; the gap is each player's own
  attack rate (Rogers' last-6 xA/90 0.058 vs season 0.143; both outscore their xG). Season-only or
  recent-only blends fix one and break the other; full bonus breaks Haaland/N.Jackson (+23–26 %).
  The reference likely used a different xG/xA source/window, a finishing term or player bonus.
  Others > 5 % within cap: Haaland −6.4 %, Egan +6.5 % (minutes), Van Hecke −5.0 %.
- Hold-out under v1 (champion baseline): MAE 2.013, RMSE 2.947, bias −0.615, slope 0.593; v0 better on
  60+ squared error and top-20 (+0.321 [0.079, 0.550]): the known bonus trade-off.
- Tests: `make test` 651 passed, 1 skipped, 1 xfailed (`test_reference_run_passes_the_gate`,
  strict); lint green.
- Follow-ups → T6c: extract size bound, extract script path, holdout docstring leaks, `make holdout`
  UnicodeEncodeError on a cp1252 console, soften "~8 se" to "≥5 se" (QA arithmetic).

## 2026-12-03 — Phase 2 — T6a merged (hold-out backtest GW6–12)
- Branch / commits: `worktree-agent-a07b338d1ebf39a30` (c423382, 6faae74), merged as 8160300.
  Worktree removed.
- Agent(s): quant-researcher (hit the 40-turn limit after committing both steps; tech-lead ran
  lint, tests, `make holdout` and the default-unchanged check); qa-reviewer PASS.
- What: `learn/holdout.py` + `make holdout` (read-only): target GW k in 6..12 projected as of k−1
  with a leakage guard (`check_cut`: player_gw/team_gw cut, allow-listed fixture/player/gameweek
  columns, neutral availability snapshot before GW k's deadline because live `prices_daily` starts
  2026-12-02). Metrics MAE/RMSE/bias/calibration, paired bootstrap (player-GW and GW-block, 2,000,
  90 %), top-20 decision metric. `player_attack.share_denominator` option in `attack.py`
  (`player_attack` default = current; `team_strength` = 60/40 last-5 club xG blend), read with a
  default in code, not yet in params. `make repro` identical on main and branch.
- Evidence (live silver, 2,168 appearances, 1.8 s), variant − champion, 90 % CI:
  - `bonus0`: abs err −0.044 [−0.056, −0.032] (better); sq err on 60+ +0.142 [+0.020, +0.263]
    (worse); bias −0.435 → −0.616; top-20 actual −0.243 [−0.486, −0.000] (worse). **Not a
    champion/challenger win**: MAE favours lower predictions; squared error, bias and decision
    quality get worse.
  - `bonus025`: abs err −0.035; top-20 −0.171 [−0.421, +0.114].
  - `denom_ts`: no detectable difference on any metric (abs err −0.000 ± 0.001).
  - GW13 reference player MAE: champion 12.27 %, bonus0 5.02 % (9/15), bonus025 4.00 % (10/15),
    denom_ts 13.06 %, bonus0+denom_ts 4.01 % (10/15, max 10.04 %).
- Caveats (QA): subsets condition on minutes > 0, so bias and slope are partly by construction;
  fixture schedule and `players.team_id` are current, not as of the deadline (minor, to document);
  top-20 rests on 7 GWs.
- Tests: `make test` 643 passed, 1 skipped, 2 xfailed; lint green.

## 2026-12-03 — Phase 2 — T5 merged (GW13 reproduction harness)
- Branch / commits: `worktree-agent-ae69b36b8f8e7252c` (42abf12, 9087f31, 6413d86, aad3675),
  merge on `main`. Worktree removed.
- Agent(s): quant-researcher; qa-reviewer PASS (minor: tighten the extract size bound to ~100 KB;
  extract script's default path should derive from the repo root).
- What: `tests/fixtures/reference/gw13.yaml` (copy of `docs/reference/gw13.md`, test checks it against
  the markdown); `tests/fixtures/gw13/` silver extract as of GW12, 26.9 KB, owner-approved, regenerated
  by `tests/fixtures/make_gw13_extract.py`; `models/reference_check.py` + `make repro [SIMS SEED SETS]`
  (in-memory run, no gold writes, `--set` overrides in memory only); 17 tests, player 5 % check xfail
  pending the tolerance definition.
- Evidence (6,000 sims, seed 13, champion params): fixture rates MAE 2.08 %, max 4.54 %, 20/20 within
  5 %; player means MAE 12.27 %, 3/15 within 5 %; XI 65.63 vs 57.7. Extract table equals the live-silver
  table exactly. What-ifs (report only): `bonus.scale=0` → player MAE 5.02 %, 9/15, XI 56.33;
  `0.25` → 4.00 %, 10/15, XI 58.21. Same seed → identical output (QA diffed two runs).
- Tests: `make test` 621 passed, 1 skipped, 2 xfailed; lint green.
- Open: which squad the ~58 XI reference is for (silver `my_squad` = post Calafiori→Jacquet incl.
  Bentley; the pre-transfer XI is ~1–1.4 pts lower). `make help` breaks under sh (pre-existing).
- Owner decisions same day: bonus none; tolerance and attack-share denominator delegated to
  quant-researcher (T6a backtest, T6b apply).

## 2026-12-03 — Phase 2 — T2f merged (bonus kept out of simulated distributions)
- Branch / commits: `worktree-agent-ad493f5616d53fc8f` (15698c7, 560a8f5, 900cd45) → merged to main.
- Agent(s): quant-researcher (build), qa-reviewer (PASS).
- What changed: per-sim points are whole event points; expected bonus tracked separately and added to
  `sim_player.mean` / `sim_squad.xi_mean` only; quantiles, haul/blank and histograms from event
  points; captain multiplier from `rules.yaml` everywhere; fractional event scoring refused; sim
  MODEL_VERSION 0.2.0. Definition fix (T2e finding 1); no params change.
- Evidence: `make test` 606 passed, 1 skipped on main after merge; lint green. QA: means identical to
  10 decimals vs main on a synthetic 15-player case incl. a double GW. Live GW13 blank %: Haaland
  0 → 61.5 (ref 62), Evanilson 4 → 52.4 (54), N.Jackson 10 → 52.9 (56), Tavernier 12 → 36.0 (37).
  Team 312597 GW13 xi_mean 65.7 (unchanged), xi_p50 55.
- Open (non-blocking): simulator bonus ignores `scoring.bonus` (= 1 today); still waiting on the
  owner for bonus in the mean, gate tolerance, attack-share denominator.

## 2026-12-03 — Phase 2 — T4b merged (squad simulation)
- Branch / commits: `worktree-agent-abf529c1cbe73acdd` (baaaf98, f90a75f) → merged to main (this
  entry's parent merge). Agent(s): quant-researcher (first attempt cut off by the spend limit with
  nothing saved; relaunched), qa-reviewer (PASS).
- What changed: `sim/squad.py` (formations from rules, best XI by xpts, bench order, autosubs,
  captain/vice), `sim/pipeline.py:sim_squad(run)` (draws regenerated from the projection run, equal to
  `sim_player` exactly), `config/rules.yaml squad.captain_multiplier: 2` (changes inputs_hash).
- Evidence: `make test` 598 passed, 1 skipped on main after merge; lint green. Live GW13 (scratch
  copy): `make sim GW=13` 5.6 s end to end; XI mean **65.7** (no autosub effect) vs ~58 reference;
  p10/p50/p90 48/64/82; captain Tavernier, vice Van Hecke. The gap is in projections (XI xpts +
  captain = 65.3); bonus in that XI ≈ 10 points, consistent with T2e's "no bonus" finding.
- Open (non-blocking): `summary.py` captain histogram uses literal 2.0 (should read the rules key);
  autosubs never trigger on live GW13 because regular starters have p60 = 1.0 (minutes model).
- Waiting on owner: bonus definition, gate tolerance per player vs average, attack-share denominator.

## 2026-12-03 — Phase 2 — T2e diagnosis of the GW13 gap (analysis only, no code change)
- Agent(s): quant-researcher (analysis; scripts and notes in the session scratchpad `t2e/`).
- Method: per-player component breakdown + 15 alternative definitions re-simulated (200k sims each)
  against `docs/reference/gw13.md`; current definitions reproduce the live run.
- Findings (ranked):
  1. **Simulator artefact (definition fix):** fractional expected bonus is added to every sim then
     floored, so players with bonus/90 ≥ 1 can never blank (Haaland 0 % vs 62 %). Without fractional
     bonus in the distribution, blank % error falls from 14.2 pp to ~2 pp for all 15.
  2. **Bonus in the mean:** the chat model's means look like **no bonus** (or ~0.25 of bonus/90),
     contradicting PLAN's "Bonus/90 … added per expected minute". Mean abs error: current 12.2 %
     (3/15 within 5 %); no bonus 5.3 % (8/15); bonus ×0.25 4.0 % (10/15) — options within noise on
     one week. **Owner decision needed** (params change ⇒ version bump + backtest).
  3. **Attack ~15 % low except Brighton:** using the club xG from `team_strength` (60/40, last 5) as
     the share denominator instead of the 50/50 last-6 re-blend gives 4.1 % mean error, 10/15 within
     5 % (structural, no new parameter; reverses a T2a choice).
  4. Ruled out: DC, goals conceded, saves. Unexplained: Rogers −11 % in every variant; rotation
     defenders' minutes (Egan +8 %).
- Expected after fixes 1 + 3 with no bonus: mean abs ~4.1 %, 10/15 within 5 %, blank ~2.8 pp,
  haul ~1.1 pp. Open: is the gate's "~5 %" per player or on average?

## 2026-12-03 — Phase 2 — T2d merged; first live GW13 run (gap found)
- Branch / commits: `worktree-agent-a0f7d4950b0ad7ff9` (688093f, 7a2af4b; agent hit turn limit after
  committing) → merged to main as bdf897e. Agent(s): quant-researcher, qa-reviewer (PASS), ops-runner.
- What changed: `models/pipeline.py:project(run)` (scoring checks vs the bootstrap silver was built
  from, then projections, availability, three gold tables); simulator reads `rules.yaml scoring` via
  `models.scoring.load_scoring` (one source); sim MODEL_VERSION 0.1.1.
- Evidence: `make test` 570 passed, 1 skipped on main; lint green. Live run on a scratch copy:
  `make project GW=13` 2 s; projection run with 5,000 sims 6 s; same seed ⇒ identical frames
  (bytes differ only by run_id); 675/677 players projected (2 not in the availability snapshot).
- **Gap:** only 3 of 15 reference players within 5 % (Barnes, Jacquet, Rayan). Forwards/attacking
  mids +22 % (Haaland, Evanilson, N.Jackson, Tavernier) with blank % far too low (Haaland 0 % vs 62 %);
  GK/several DEF/MID +8–16 %. Gap is already in xpts, so it is in projection definitions. Leading
  suspect: continuous expected bonus per minute (makes ≤2-point blanks impossible) and/or DC for
  MID/FWD. T2e (analysis only, no param changes) and T4b (squad sim) running in parallel.

## 2026-12-03 — Phase 2 — T2b/T2c merged (points components, scoring, projections frame)
- Branch / commits: `worktree-agent-a6538fce8fb03a310` (6ab01bd merge of T2b WIP 46519b6, 92f6f77,
  14754a4, 0492eb4, 7397f75) → merged to main as 2ab960e. Both worktrees removed.
- Agent(s): quant-researcher (T2b hit the turn limit; T2c finished it), qa-reviewer (PASS).
- What changed: `config/rules.yaml` `scoring` (verbatim from bootstrap `game_config.scoring`) +
  `scoring_thresholds` (60/60/3/2, not in the API); `models/scoring.py` (`check_game_config`,
  `check_history`); `player_points/{rates,poisson,points,assemble}.py`; `projections()` returns the full
  §5 frame; params `player_rates` (50/50 season/last 6) and per-status `recovery_gws` (`s: 1`, closes
  the T2a QA medium); `player_points` MODEL_VERSION 0.2.0; 51 new tests.
- Evidence: `make test` 558 passed, 1 skipped on main after merge; `make lint` green. QA: rules.yaml
  scoring == recorded `game_config.scoring` (35 keys); **`check_history` on live silver: 7,911
  finished player-matches, 0 differences from FPL `total_points`**; Poisson floor maths verified by
  brute force; xpts − Σ pts_* max abs diff 0.0; live frame validates against the gold schema.
- Open (non-blocking): pipeline must run the scoring checks (T2d spec); CS ignores a sub after 60' +
  late goal, own goals and penalties not modelled (documented); 675 of 677 players projected (T2d logs
  why); `make test-fast` ~84 s vs ~30 s target (queue a speed-up after the gate).
- Next: T2d (`models/pipeline.py:project`, simulator reads `rules.yaml scoring`, first live
  `make project GW=13` on a scratch copy) — running.

## 2026-12-03 — Phase 2 — T4a merged (Monte Carlo player simulator)
- Branch / commits: `worktree-agent-a44e838cdfff373f7` (bf85b76 merge of WIP f627a8e, 5c53148,
  7cf7b5f) → merged to main as 31d1215. Both T4a worktrees removed.
- Agent(s): quant-researcher (first session hit the turn limit; finishing session), qa-reviewer (PASS).
- What changed: `sim/montecarlo.py` (keyed SeedSequence streams, availability per GW, minutes,
  Poisson team goals, goals/assists by share, CS from simulated goals against, conceded, saves, DC,
  bonus, cards, 5-yellow ban from `rules.yaml`), `sim/summary.py` (`sim_player`, `sim_hist`),
  `sim/pipeline.py:sim_players(run)` (`sim_squad` stub), gold `sim_hist` lo/hi/count-sum checks, numpy.
- Evidence: `make test` 504 passed, 1 skipped on main after merge; `make lint` green. **5,000 sims ×
  700 players × 6 GWs in 5.8–6.0 s** (target < 60 s). Same seed identical; adding/removing a player
  leaves every other player bit-identical.
- Contract: gold v0.2.2 (goal allocation is conditionally independent — QA medium, accepted for
  phase 2, revisit in phase 3; assist rate measured at run time).
- Open: `rules.yaml scoring` layout differs between T2b (flat keys + `scoring_thresholds`, from the API)
  and the simulator's `SCORING_LAYOUT` (nested) → simulator adapts to T2b's layout at T2b merge;
  `RunContext.read(table)` public accessor (sim reads private `_tables`); haul/blank vs reference
  checked in T5.

## 2026-12-03 — Phase 2 — T2a merged (minutes, availability, attack)
- Branch / commits: `worktree-agent-a5bb81d63fa4d6104` (33d7ca6, 5d9180b) → merged to main as 8d47b51.
- Agent(s): quant-researcher (build), qa-reviewer (PASS; also ran the suite on main + branch: 444 passed).
- What changed: `team_strength.league_avg_goals` column (MODEL_VERSION 0.1.1, numbers unchanged);
  `models/player_points/` (availability from the as-of `prices_daily` snapshot, minutes p60/p1_59/xmins,
  xG/xA per 90 blend, shares, exp_goals/exp_assists, measured `assist_rate`, per-fixture frame);
  params `availability` section (judgement values, not chat-model values: `recovery_gws: 3`, `d: 0.5`
  fallback; `version` stays 0).
- Evidence: `make test` 444 passed, 1 skipped on main after merge; `make lint` green. Live GW13
  (as_of 12) sanity table in the T2a report: e.g. Barnes xmins 87.7, exp_goals 0.58; Haaland 90.0,
  0.45; all 15 reference players `p_available` 1.0; `assist_rate` 0.896 (301/336).
- Contract §5 changes (fold into v0.3 with T2b): club for future fixtures from the as-of snapshot;
  share denominator = club blend with the same 50/50 last-6 window; `assist_rate` incl. own goals,
  reused by the simulator; after-deadline caveat (`chance_of_playing_next_round` then refers to the
  next GW; live GW13 reproduction runs `after_deadline` because the first snapshot is 2026-12-02).
- Open: suspended players recover over 3 GWs (QA medium) → fixed in T2b with per-status recovery;
  minutes history counts injury absences as 0 (backtest in phase 4); injured players' share goes to
  rest of club (phase 4 challenger).

## 2026-12-03 — Phase 2 — T4a hit its turn limit; preserved and re-launched
- First T4a session (quant-researcher) stopped at 40 turns with ~1,700 uncommitted lines (sim core,
  summaries, pipeline, tests). Tech-lead committed them unchanged as WIP f627a8e on
  `worktree-agent-a7ecf6cbfa0df368c`; 149 sim + gold tests pass on it. A short finishing task merges
  that branch onto main, swaps the separate assist-rate constant for T2a's `assist_rate`, and runs the
  5,000-sim timing test. T2b runs in parallel (scoring from `bootstrap-static game_config`).

## 2026-12-03 — Phase 2 — T3b merged (gold v0.2 follow-ups)
- Branch / commits: `worktree-agent-ae9afc098c3c88964` (c72f7a2) → merged to main as 2091f92.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: gold schemas to v0.2 + quantile/bin/gw checks; `make project` (projection run, no sims)
  and `make sim` (projection run with sims → decision run per team); `read_gold(team_id, kind)`;
  complete-only DuckDB views; projection-link checks; `_tmp` sweep; exclusive run claim; one params
  loader; silver `team_gw` warning for team-matches with < 11 players.
- Evidence: `make test` 402 passed, 1 skipped on main after merge; `make lint` green.
- Contract: gold v0.2.1.
- Open (non-blocking): `_tmp` sweep is process-local (two concurrent runs could delete each other's
  staging; documented single-process rule, age-based sweep later); `sim_hist` `lo == bin` /
  `hi == bin + 1` / count-sum checks go to T4; the `team_gw` warning fires on the recorded 50-player
  fixtures (expected).

## 2026-12-03 — Phase 2 — T3 and T1 merged; gold contract v0.2
- Branch / commits: T3 `worktree-agent-aa13cca5366a7ab3b` (73b8d33) → c6f5250; T1
  `worktree-agent-a82dc7b8d4aaa8b71` (e091f07) → 4176c96. Contract v0.2 1e7f6fd.
- Agent(s): backend-engineer (T3), quant-researcher (T1 + contract review), qa-reviewer (PASS, PASS).
- What changed: T3 `transform/gold/` (provenance: run_id, inputs_hash; schemas + validator; runs:
  staged run-partitioned writer, `gold.runs`, `read_gold`, DuckDB views; registry; CLI), `make
  project`/`make sim` stubs, params `sim.haul_min_pts: 10`, `sim.blank_max_pts: 2` (version stays 0).
  T1 `models/team_strength.py` (`team_strength`, `fixture_rates`), `models/config.py`.
- Evidence: `make test` 370 passed, 1 skipped on main after both merges; `make lint` green.
  **GW13 fixture rates (live silver, as_of 12): mean abs error 2.08 %, max 4.5 % (EVE away), 20/20
  sides within 5 % of `docs/reference/gw13.md`** — reproduced independently by qa-reviewer.
  QA recomputed inputs_hash independently (match).
- Contract: quant-researcher signed off gold v0.1 with changes → v0.2 (sim runs split projection vs
  decision, as-of availability from `prices_daily`, keyed RNG streams, autosubs, etc.).
- Open (non-blocking, into T3b): `read_gold` default ignores team; DuckDB views show partitions of a
  run killed mid-finish; `make sim` doesn't check the projection run's GW; no stale `_tmp` sweep;
  duplicate `load_params` (`models/config.py` vs `transform/gold/provenance.py`); schemas need v0.2
  columns. T1 follow-ups: `league_avg_goals` column (into T2a); silver `team_gw` completeness warning
  (recorded fixtures give ~2 players per team-match, deflating xG); T5 needs a full offline input.
- Challenger noted for phase 4: venue-specific league averages (GW13 mean error 1.0 % vs 2.1 %).
- Next: T2a (minutes, availability, goals/assists) and T3b (gold v0.2 follow-ups) in parallel; then T2b.

## 2026-12-03 — Phase 2 — T0b merged (silver per team) — T0 complete
- Branch / commits: `worktree-agent-a66b364b415673e7b` (9baa1e9) → merged to main as df95fd4.
- Agent(s): backend-engineer (build, recovered draft 7b35d73 via `git apply --3way`), qa-reviewer (PASS).
- What changed: per-team `my_entry_gw`/`my_squad` keys and checks, new `entries`, team selection and
  skip rule in `context.py`, `--team` on build + Makefile, `data_access` team argument +
  `UnknownTeamError`; 11 new tests.
- Evidence: `make test` 290 passed, 1 skipped on main after merge; `make lint` green. QA fixture build:
  `my_entry_gw` 26 (13/team), `my_squad` 30 (15/team), `entries` 2; bronze picks path confirmed
  (`entry/{id}/picks/{gw}.json`); `--team abc` exit 2, absent team exit 1 with nothing written.
- Contract: silver v1.2 folded in.
- Open (non-blocking): no negative test of a rule breach in a non-default team; no test for `--team abc`.
  Naming: silver uses `team_id` for clubs (`teams`, `player_gw`, `team_gw`) and for entries
  (`my_squad`, `my_entry_gw`, `entries`); gold uses `club_id` for clubs (gold contract §0).
- Next: C2 draft written (`docs/contracts/gold-phase2.md` v0.1); T1 and T3 start in parallel.

## 2026-12-03 — Phase 2 — T0a merged (team-id resolver + multi-team ingest)
- Branch / commits: `worktree-agent-a2f836d8203f688d5` (1a77757 merge of preserved WIP 7b35d73,
  666fd7e defer silver edits to T0b, 84abd10) → merged to main as 2be797c.
- Agent(s): backend-engineer (build; first launch could not reach the old worktree, re-launched),
  qa-reviewer (PASS).
- What changed: `paths.team_id()`/`parse_team_ids` (CLI > env > config, `team_id_max`); old readers in
  `fpl_api`, `_entry`, `data_access` replaced; ingest `--team` list, new `team` mode, 404 handling,
  manifest v2 `team_ids`, `teams_in_bronze()`/`team_files()`; Makefile `ingest`/`ingest-team TEAM=`;
  fictional team 99000001 fixtures + generator; 17 new tests.
- Evidence: `make test` 280 passed, 1 skipped on main after merge; `make lint` green. QA also ran the
  suite on main+branch before merge (280 passed); confirmed GET-only, append-only, fictional fixtures.
- Contract: bronze v1.4 folded in (`docs/contracts/bronze.md` §8); silver v1.1c for T0c.
- Open (non-blocking): no test for a non-404 failure on `entry/{id}/` (team is not skipped; arguably
  right); `data_access` honours `FPL_TEAM_ID` and fails unclearly for a team without recorded
  fixtures; exit 2 shared by "incomplete" and "unknown team" (kept; stderr names the team).
- Next: T0b (silver per team), recovering the deferred silver edits from 7b35d73.

## 2026-12-03 — Phase 2 — T0c merged (phase-1 findings: .gitkeep, fixtures per GW)
- Branch / commits: `worktree-agent-a28df623a09ac1308` (7d59ffd) → merged to main as dd3ca3a.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: the atomic silver swap in `transform/build.py` keeps a pre-existing `silver/.gitkeep`
  (copied into the temp dir before the rename; not in the manifest/fingerprints); `silver/fixtures.py`
  expects `n_teams // 2` fixtures per GW instead of a literal 10 (blank/double rule unchanged).
- Evidence: `make test` 263 passed, 1 skipped on main after merge; `make lint` green. QA checked the
  restore path keeps `.gitkeep`; blank/double/triple tests already existed in `test_silver_core.py`.
- Contract: silver v1.2 note — fixtures per GW derived from the teams table; swap preserves `.gitkeep`.
- Open (non-blocking): `n // 2` only tested at 20 teams; no test of the failed-swap restore with
  `.gitkeep`. Phase-1 findings (a) and (b) closed.

## 2026-12-03 — Owner decisions (multi-team wording, admin_entry history)
- Agent(s): owner (decisions), tech-lead (recorded them).
- M4 approved: the `docs/PLAN.md` wording from `docs/design/multi-team-plan.md` §14 is applied (scope =
  any team id, default 312597; data-source row uses `{team_id}`). The `CLAUDE.md` part is approved but
  is outside `docs/`, so the owner applies it (patch saved by tech-lead, `git apply --check` clean).
- `admin_entry` history (T1 commit a015139): owner keeps the real values in git history; no history
  rewrite. Silver already writes 0 for private leagues. Closed.
- Phase 2: T0a and T0c delegated in parallel (see `docs/tasks/phase-2.md` Status).

## 2026-12-03 — Phase 1 — GATE passed
- Branch / commits: main at 2448ca2 (live run); recorded on main after 69dfac8.
- Agent(s): ops-runner (live run), qa-reviewer (gate review: PASS). Evidence relayed to tech-lead by
  the coordinator; tech-lead did not re-run it.
- Gate check 1 (`make ingest && make build` end-to-end; offline replay test):
  - `make ingest --mode full` exit 0, ~449 s. Bronze run `data/bronze/fpl/13/20261203T092424Z`,
    `complete=true`, 898 fetches, all HTTP 200, `errors=[]`.
  - Offline replay: `tests/test_e2e_phase1.py` passes (re-run by qa-reviewer).
- Gate check 2 (validation): `teams` 20; 10 fixtures in every GW (38 GWs, 380 fixtures), no team twice
  in a GW; 0 null player ids; `player_gw` unique per player per match.
- Gate check 3 (rebuild twice is identical): `make build` ×2 exit 0; the two silver manifests are
  identical ignoring `built_at` (row counts + sha256 per table). QA diffed them independently.
- Row counts: teams 20, gameweeks 38, players 677, fixtures 380, prices_daily 1352 (675 on 12-02 +
  677 on 12-03), player_gw 8588, team_gw 240, my_entry_gw 13, my_squad 15 (now_cost 989, sell 970,
  bank 39, value 1029), top100_picks 1500.
- QA extra checks: `my_squad` shape 2/5/5/3, ≤ 3 per club; all 15 sell prices = purchase +
  floor(half the rise), no profit on falls; previous bronze run `20261202T184722Z` untouched (mtimes).
- Tests: `make test` 262 passed, 1 skipped; `make lint` green.
- Findings (non-blocking, carried into phase 2 task T0):
  - (a) The atomic silver swap in `src/fpl_intel/transform/build.py` (~L200–212) replaces
    `data/silver/` wholesale and so deletes the tracked `data/silver/.gitkeep` on every build. Needs a
    fix and a test.
  - (b) `docs/phases.md` says "10 fixtures per GW", but the owner-approved rule in
    `docs/contracts/silver.md` (`fixtures` checks) allows blank/double GWs; align the wording and confirm
    the validator does not hard-code 10.
- Next step: phase 2 (owner-approved start, relayed 2026-12-03). First task T0 = team-id refactor +
  the two findings above.

## 2026-12-03 — Design — v2 open questions decided
- Branch / commits: docs-only commit on main (this entry).
- Agent(s): owner (decisions), tech-lead (recorded them).
- What changed: owner decisions on all 19 open v2 questions recorded in `docs/design/ui-spec.md` §12
  (Q1–Q12) and `docs/design/migration-plan.md` §15 (spec carry-overs + Q-N1–Q-N10), with the affected
  text updated in both docs. Headlines: team risk = P10 + worse-than-hold % + captain blank %; captain
  haul/blank on the player's own score; sandbox fast approximate by default + "Run full simulation";
  `gold.drivers` built for v2; overall ownership first; stale rule agreed; light theme needed; live
  points during the GW; "Copy plan as text" the only action; fonts chosen by motion-designer, bundled
  locally; no early build (v2 waits for phase 5); FT count derived in phase 3 with a config override;
  Node LTS + pnpm at phase 5; `make test` stays Python-only with `make web-test`/`make web-lint`;
  gold partitioned by `run_id`; localhost only; precomputed path filters; Streamlit kept until v2
  parity; what-if as function + CLI in phase 3.
- Evidence: docs only; no source, config or agent files touched.
- Open issues / next step (follow-ups):
  - **D2** (motion-designer): light theme token set + font family choice, bundled locally; before the
    phase 5 build. D2 also updates spec §2 (type, theme) and §11, left unchanged here.
  - **quant-researcher sign-off** on the `gold.drivers` and `gold.runs` table designs.
  - **`silver.event_live`**: silver contract amendment (backend-engineer), scheduled to land before the
    v2 `/logged` view.
  - **Q-N4 agent edits for the owner**: extend `.claude/agents/frontend-engineer` to own `web/` and
    `backend-engineer` to own `src/fpl_intel/api/`.

## 2026-12-02 — Design — D1 merged (v2 UI spec, tokens, component gallery; owner approved)
- Branch / commits: `worktree-agent-a8f7d4d8bcd2d1488` (b257388, 6b77983) → merged to main as 6688f9b.
- Agent(s): motion-designer (design), qa-reviewer (PASS on b257388, PASS on the 6b77983 delta), owner
  approval 2026-12-02.
- What changed: `docs/design/ui-spec.md` (six pages, shared states, motion, accessibility, data needs,
  shadcn/Motion map, 12 open questions), `docs/design/tokens/{tokens.css,tailwind.tokens.ts}`,
  `docs/design/gallery/` (self-contained, fictional sample data). Design only; no source changes.
- Evidence: `make test-fast` 262 passed, 1 skipped and `make lint` green on the branch. Gallery run in
  Chrome in full and reduced motion with no JS errors; max data-change motion 280 ms (cap 300 ms);
  29 sampled contrast pairs pass AA (disabled text 3.55, exempt).
- Open issues / next step: tech-lead writes `docs/design/migration-plan.md` (FastAPI endpoints per
  page). Proposed gold tables `gold.drivers` and `gold.runs` need quant-researcher sign-off. QA note:
  `latest_bronze_run_ts` is not in silver `_manifest.json`; the API must read bronze run timestamps.
  The 12 open questions in spec §12 are unanswered. The v2 build itself stays gated (phase 5 unless
  the owner pulls it forward).

## 2026-12-02 — Phase 1 — T6 test merged (end-to-end offline gate test)
- Branch / commits: `worktree-agent-a93663dc4d3a6ae53` (0c5f771) → merged to main as d026ae4; worktree
  and branch removed.
- Agent(s): backend-engineer (test), qa-reviewer (PASS).
- What changed: `tests/test_e2e_phase1.py` only. It runs a full ingest over the recorded fixtures (mock
  transport) → `build_silver()` → gate checks → second build → rebuild from scratch.
- Evidence (offline gate, items 1-offline, 2 and 3): main after merge `make test` 262 passed, 1 skipped;
  lint green; the test takes 1.4 s.
  - The bronze manifest is complete with no errors.
  - All 10 tables are built, and Parquet, DuckDB and `_manifest.json` agree.
  - 20 teams; 38 GWs × 10 fixtures, no team more than twice in any GW; no null player ids; player_gw
    unique per (player, fixture); my_squad 15.
  - Fingerprints are identical on rebuild and on a from-scratch rebuild.
  - Row counts: teams 20, gameweeks 38, players 50, fixtures 380, prices_daily 50, player_gw 649,
    team_gw 240, my_entry_gw 13, my_squad 15, top100_picks 45.
- Follow-ups (non-blocking): assert each fingerprint against its Parquet file on disk; replace the
  exact-10-per-GW assertion with the contract rule; `docs/phases.md` still says "10 fixtures per GW"
  (align with the owner-approved blank/double rule).
- Remaining for the gate: the live run (ops-runner: `make ingest && make build` against the live API,
  then a second build) and the gate review.

## 2026-12-02 — Phase 1 — T5 merged (silver my_entry_gw, my_squad, top100_picks)
- Branch / commits: `worktree-agent-a6fba4e3bd9743b38` (f37fe0b, 4ac3264 merge of main, d2e8be7) →
  merged to main as b7e6abd; worktree and branch removed.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: the three tables + private `silver/_entry.py`, `bronze_entry.py` / `bronze_top100.py`
  helpers, own tests. Lead exception: `test_schema_registry.py` stub tests now detect "skipped" by
  `NotImplementedError` (a fake stub replaces the real stubs T4 removed). `data_access.py` unchanged.
- Evidence: main after merge `make test` 261 passed, 1 skipped; lint green. Full build of all ten tables
  from the recorded fixtures: teams 20, gameweeks 38, players 50, fixtures 380, prices_daily 50,
  player_gw 649, team_gw 240, my_entry_gw 13, my_squad 15, top100_picks 45; deterministic. QA
  hand-checked my_squad 411 (initial 155 → now 157 → sell 156), 124 (57 → 64 → 60), 623 (40 → 39 → 39).
  sum(now_cost) 990 + bank 39 = 1029 = FPL value at gw 13.
- Follow-ups (non-blocking): delete the dead skipped test `test_my_squad.py:362`; docstring says
  contract v1.1 (→ v1.1b); `_check_top100` checks ≤ top_n, not equality with the run's distinct standings
  entries; `top100_picks` should require full/complete runs.
- Phase 1 status: T1–T5, T2b, T3b and F1 merged. Next: T6 gate test, then the live run.

## 2026-12-02 — Phase 1 — T4 merged (silver player_gw + team_gw)
- Branch / commits: `worktree-agent-a8fadaaebbc192563` (6d4381b) → merged to main as 66e1fbc; worktree
  and branch removed.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: `silver/player_gw.py` (team_id derived from the fixture), `silver/team_gw.py` (both
  sides of every finished fixture, player sums left-joined), own tests + `bronze_player_gw.py` helper.
- Evidence: main after merge `make test` 191 passed, 1 skipped (`my_squad` drift guard, waits on T5);
  `make lint` green; F1's `player_gw` schema drift guard now strict and passing. Recorded fixtures:
  player_gw 649 rows (11 real club-mover rows), team_gw 240 (120 finished × 2). QA hand-checked
  fixture 1 xg/xa/xgc against the element-summary JSON.
- Contract: silver v1.1b records team_gw gw/kickoff nullable, player_gw includes unfinished matches,
  missing element-summary raises.
- Follow-ups (non-blocking): test that player_gw skips when `fixtures` is missing; assert
  `fixture_finished` equals the fixture's `finished`.

## 2026-12-02 — Phase 1 — F1 merged (Streamlit app skeleton, parallel frontend track)
- Branch / commits: `worktree-agent-ab173cb22b15929f7` (b88cba1, e66a6ce) → merged to main as 2f2b1a5;
  worktree and branch removed.
- Agent(s): frontend-engineer (build), qa-reviewer (BLOCK on telemetry, then PASS).
- What changed: `app/Home.py` + pages My squad / Player explorer / Fixtures, `report/data_access.py`
  (silver Parquet per table, recorded-fixture fallback with a visible source label), `make app`
  (`uv run streamlit run app/Home.py --browser.gatherUsageStats false`), `.streamlit/config.toml`
  (`gatherUsageStats = false`), `streamlit` dependency (pulled forward from phase 3 by the owner).
- Evidence: main after merge 169 passed, 2 skipped; lint green. Headless smoke run on main: health
  `ok`, home page 200 (server then stopped). QA confirmed Streamlit reads the config from the repo root.
- Follow-ups: remove the recorded-fixture fallback once T5 lands; `my_squad` drift guard becomes strict
  with T5.

## 2026-12-02 — Phase 1 — T2b merged (ingest hardening, admin_entry scrub, atomic silver write)
- Branch / commits: `worktree-agent-aa86473ef7988628f` (39f0f01) → merged to main as 42f4035; worktree
  and branch removed.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: malformed-body handling, standings stop + page cap, CLI exit codes 0/2/1/3 (no
  tracebacks), default-client path closes the client, config-driven league id test, private leagues'
  `admin_entry` → 0, atomic silver write (tmp dir + swap, one DuckDB transaction, recovery of leftovers,
  Windows rename retry).
- Evidence: main after merge 136 passed; lint green. Verified on main: 7 private leagues, all
  `admin_entry` 0. QA: DuckDB-before-swap order kept (neither order is atomic across both stores);
  pre-season empty `current` needs no special case.
- Open (owner decision): real `admin_entry` values remain in git history (T1 commit a015139).
  Follow-ups: test for an empty `current`; `_retry_fs` on the restore rename (`build.py:313`); note in
  silver §1 that `silver/_manifest.json` is the authority if DuckDB and `silver/` disagree.

## 2026-12-02 — Phase 1 — T3b merged (per-table silver schemas)
- Branch / commits: `worktree-agent-aa671429c7a4dfadf` (9b84e35, 0373b7e, 5d6a6dc, 219fe9b) → merged to
  main as f04b56a.
- Agent(s): backend-engineer (build), qa-reviewer (BLOCK, BLOCK, PASS).
- What changed: each `silver/{table}.py` declares `COLS`/`PK`/`CHECKS`; `schemas.py` keeps only shared
  machinery; `build.py` keeps only the registry order; stubs detected dynamically; `bronze_*.py`
  helper extension point in `tests/transform/conftest.py`; built table with empty COLS/PK fails;
  dependency rule (`NotImplementedError` guard) documented and tested; `teams.strength` null test.
- Evidence: `make test` 104 passed on main after merge; `make lint` green. QA built the same bronze on
  main and the branch: five core tables byte-identical (fingerprints now pinned in a test). QA's scratch
  fill-in of `player_gw` with a real module + extra bronze helper: 0 failures (was 3 before the fix).
- Blocks were about parallel-readiness: hard-coded stub list and "only five tables built" assertions
  in shared tests, and the shared bronze writer. All fixed.
- Next: T4, T5 and T2b in parallel with QA's file rules (see `docs/tasks/phase-1.md`).

## 2026-12-02 — Phase 1 — T3 merged (silver core: build, DuckDB, 5 tables)
- Branch / commits: `worktree-agent-a99f884f940daadd6` (4abe699, 2bdd920 merge of main, 95ed27c) → merged
  to main as 09d3148.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: `transform/build.py` (`SILVER_TABLES` registry, `build_silver()`, Parquet, DuckDB,
  `_manifest.json`, CLI), `transform/schemas.py` (`SilverValidationError`, pandera schemas),
  `transform/context.py`, silver `teams/gameweeks/players/fixtures/prices_daily` + 5 skipped stubs,
  Makefile `build`, `pandera[polars]` dependency.
- Evidence: `make test` 87 passed on main after merge; `make lint` green. QA ran `make build` on a temp
  bronze: teams 20, gameweeks 38, players 50, fixtures 380, prices_daily 50. Every T3 validation case
  raises `SilverValidationError`; determinism (double build, rebuild from scratch) identical. Aborted
  gw-00 run verified harmless in code: all reads go through `latest_file`/`all_files`.
- Open issues / next step: silver contract amendments needed (teams.`strength` nullable: null for all
  20 teams in the live API; ≤2-per-team check applies to every GW; `n_fixtures` from fixtures.json
  excluding unscheduled; total fixtures = n(n-1); `context.py` in file list). Non-blocking QA notes:
  silver write is not atomic (temp + rename); `test_null_player_id` match too loose; no explicit
  test that `strength` is null. T4 and T5 both append to `TABLE_COLS`/`PRIMARY_KEYS`/`TABLE_CHECKS`
  in `schemas.py` → small merge conflict risk if run in parallel.

## 2026-12-02 — Phase 1 — T2 merged (fpl_api ingest, make ingest / ingest-daily)
- Branch / commits: `worktree-agent-a18e1a34ab3813c4b` (e271db4) → merged to main as 6de7937.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: `ingest/fpl_api.py` (`ingest(mode)`, CLI, `IngestAborted`), Makefile `ingest` +
  `ingest-daily`, `bronze_from_fixtures` in `tests/conftest.py`; T1 QA fixes (injectable wall clock for
  HTTP-date Retry-After, throttle upper bound, `__exit__` keeps the original exception).
- Evidence: `make test` 60 passed on main after merge; `make lint` green. QA: every T2 acceptance bullet
  exercised; GET-only/public host/no auth asserted; no live ingest run (that is T6).
- Open issues / next step: non-blocking QA notes: `_standings` can loop forever on `has_next: true`
  with empty results; `test_config_driven_ids` uses the default league id (doesn't prove config);
  CLI exit codes 1/2 and the default-client path are untested; malformed 200 bodies give raw
  tracebacks; exit code 2 on an incomplete run stops `make ingest && make build`. Contract v1.3 proposed
  (gw 00 for an aborted bootstrap + select by files never by gw; attempts=1 for non-2xx; client
  settings precedence; injected `now`; standings dedupe; CLI exit codes). T3 told to merge main and
  select bronze by file only.

## 2026-12-02 — Phase 1 — T1 merged (HTTP client, bronze writer/reader, recorded fixtures)
- Branch / commits: `worktree-agent-a4fa6febb6389d7e5` (a015139, 5bbede8) → merged to main as 63b1ff1.
- Agent(s): backend-engineer (build), qa-reviewer (PASS).
- What changed: `paths.py`, `config/sources.yaml`, `ingest/http.py` (`ThrottledClient`, `FetchError`),
  `ingest/bronze.py` (`BronzeRun`, readers), `tests/conftest.py` (`fpl_mock_transport`, `data_dir`),
  recorded GW13 fixtures (50 elements, 1.8 MB, names/region/private leagues scrubbed) + recorder script.
- Evidence: `make test` 33 passed on main after merge; `make lint` green. QA: every T1 acceptance bullet
  has an exercising test; private-league scrub verified in both commits (7 private redacted, 7 public kept).
- Open issues / next step: non-blocking QA notes — HTTP-date Retry-After uses real `time.time()` (untested);
  throttle test lacks an upper bound; private leagues' `admin_entry` ids remain in entry.json; a failing
  manifest write in `__exit__` can mask the original exception. Contract v1.2 to record: `get()` returns
  non-retryable responses (404) without raising, Retry-After = max(backoff, header), injectable `rng`,
  `paths.py` helpers. Next: T2 (fpl_api ingest) and T3 (silver core), both unblocked.

## 2026-12-02 — Phase 0 — Bootstrap
- Repo scaffold, CLAUDE.md, agents, commands, settings and hooks created. No model code.
- Next: `claude --agent tech-lead` → "Start phase 1 of docs/PLAN.md".
