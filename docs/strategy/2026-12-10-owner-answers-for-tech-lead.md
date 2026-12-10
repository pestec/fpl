# Owner answers and strategy decisions — handoff to tech-lead

- Date: 2026-12-10 · Author: fpl-strategist, from the owner's answers today
- Covers: the Phase 2 gate, bonus, `docs/PRODUCT.md` §9 (hosting, pricing, accounts, order of work),
  plan horizons, saved plans, research to dispatch.
- Records: `docs/decisions/open-questions.md` (Q-S1–Q-S9), ADRs 0001–0005, `docs/research/backlog.md`.

## 1. Owner answers

| # | Topic | Owner answer | Record |
|---|---|---|---|
| 1 | Phase 2 gate | **Accepted** with the Barnes/Rogers misses (−10 %) documented. Phase 3 may proceed. The miss is tested against actual points in RB-001, never tuned to the chat-model reference. | Q-S2, ADR 0001 |
| 2 | Bonus | **Full bonus (`bonus.scale: 1`) for live recommendations.** Scale 0 only for the GW13 repro (`make repro` and its test). | Q-S1, ADR 0002 |
| 3 | Launch (PRODUCT §9.2) | **Open beta for the rest of this season**, not a private beta. | Q-S4 |
| 4 | Accounts (§9.4) | **Optional accounts this season.** Anyone can import a team by team id from the public FPL API with no sign-up. Users **can create an account to save transfer plans**. This replaces the earlier "no accounts". | Q-S5, ADR 0004 |
| 5 | Defaults (§9.5) | **Three plans for every user: 3, 6 and 9 GWs.** Balanced risk (highest expected points) by default, FT banking to 5, and the hold rule below. | Q-S3, ADR 0003 |
| 6 | Hosting (§9.1) | **Build and run everything locally first.** Move to **Azure** only once everything works as expected. Azure target, unchanged: **budget £30/month, region UK South, domain TBD.** | Q-S5, Q-S6, Q-S7 |
| 7 | Pricing (§9.3) | **Free for the open beta this season. Paid subscriptions next season.** | Q-S5 |
| 8 | Order of work (§9.6) | **Front end starts now**, based on the agreed designs (`docs/design/`). | Q-S5 |
| 9 | Old decisions (§9.7) | **Overridden:** localhost-only (Q-N7) and "no web build before phase 5" (Q-N1). M1–M3 answered (§1.1). Update `docs/phases.md`, the ui-spec §12 / migration-plan §15 records and PRODUCT.md §9 to match. | Q-S6 |

**Not answered yet. Ask the owner, don't assume:**
- The domain (TBD). Don't buy or configure one until the owner names it. The "no FPL or Premier League
  marks in the name" rule (§2.8) applies to the domain too.
- §9.8 the CLAUDE.md edits. Several are now out of date (scope, accounts, commercial use next season,
  Azure hosting, M3 table names). Re-draft them before asking.

### 1.1 Team loading and table names (M1–M3, multi-team plan §13)
- **M1 yes:** fetch a team on demand when a user enters its team id.
- **M2:** fetch and keep **only the teams users request**, cached per team per GW. No crawling of other
  teams. Every fetch goes through the global FPL throttle (about 2 req/s).
- **M3 yes:** rename `my_entry_gw` → `entry_gw` and `my_squad` → `entry_squad`. On main the old names are
  still used: about 140 references in `src/`, `tests/` and `docs/contracts/` (checked 2026-12-10). This
  unblocks T0b. Do the rename as its own task, with contract updates, and rebuild silver from bronze
  to show identical tables under the new names. Don't mix it with feature work.

## 2. Decisions and acceptance criteria

### 2.1 Bonus — params v2 (task P0, ADR 0002)
`config/params.yaml` is still `version: 1`, `bonus.scale: 0` on main (checked 2026-12-10). P0 must
land, through a PR the owner approves:
- `bonus.scale: 1`, `version: 2`, a changelog line linking ADR 0002 and the T6a hold-out evidence.
- `make repro` and the GW13 reference test apply scale 0 through an override or a repro profile, not
  through the champion params. Output unchanged: fixtures 2.08 %, player MAPE 4.01 %, XI 56.96, and
  Barnes/Rogers still a strict xfail.
- Live `make project`, `make sim` and reports read scale 1 and show `params_version` 2.
- `make holdout` is re-run on main after the change and logged in `docs/progress.md` (bias about −0.43).
- RB-002 step 1 is done: scale 1 stays (`docs/research/results/RB-002.md`).

### 2.2 Plans over 3, 6 and 9 GWs (ADR 0003)
- **Horizon is a run input**, H ∈ {3, 6, 9}. `recommend()` returns all three plans, each with hold,
  p1..p5, gain vs hold, beats-hold %, P10/P90.
- **One projection `run_id` and one sim seed for all three plans.** Test: one call's three plans share
  `run_id` and seed.
- **The headline verdict comes from the 6-GW plan.** If the 3- or 9-GW plan disagrees, the page says so
  in one line and does not pick a winner.
- **Hold rule, per plan:** recommend a move only if it beats that plan's hold. A −4 needs ≥ +6 expected
  points over that plan's horizon **and** must beat hold in ≥ 65 % of sims. Test: a −4 path at +5.9, or
  at 64 %, is not recommended.
- **Decay stays at the champion value** (`optimise.gw_decay: 1.0`, no discount) until RB-003. So the
  9-GW plan is labelled "long range: least certain" and always shows P10/P90 and beats-hold %.
- **No accuracy figure per horizon** in the UI until RB-003 and graded predictions supply one. "Nearer
  GWs are less uncertain" is allowed.
- **Latency:** measure the 9-GW full mode in the 20-team latency gate. If p95 > 30 s, run it as an async
  job and show the 3- and 6-GW plans first. Reference: 700 × 6 GW solves in about 18 s (T3a).
- **Chips:** a 9-GW plan from GW15 crosses the GW19 expiry. `config/rules.yaml` has only
  `first_set_expires_after_gw: 19`. Model and test the second-half chip set, from the official 2026-27
  rules, before any 9-GW plan is shown.

### 2.3a Local first, cloud later (Q-S7)
- Build the whole platform (engine, API, web front end, accounts, saved plans) to run **locally**. No
  Azure resources, deployment, DNS or cloud spend until the owner says to move it.
- **Build it cloud-ready**, so the move is configuration, not a rewrite: settings and secrets from
  environment variables (local `.env`, Key Vault later), no Windows-only paths in the API or web, the
  database and storage behind one access layer, and the scheduler as a separate process.
- **Definition of "works as expected"** before the move (owner, 2026-12-10, Q-S8): **all functionality
  works, the front end is ready, and the quant research loop works**, so new models can be built and
  tested to improve expected-points predictions and suggested transfers. As testable criteria:
  1. **Engine:** Phase 3 gate passed (constraint tests, IP ≥ beam on past GWs, `recommend()` for
     3/6/9-GW plans, chips with both chip sets, what-if).
  2. **Front end ready:** the web app runs locally end to end for 20+ real team ids: team import,
     verdict, 3/6/9-GW plans, XI and captain, chips, sandbox, accounts with saved plans (ADR 0004),
     trust page; "beta" and "not affiliated" labels; privacy notice and deletion; latency targets
     met; FPL request rate never above the throttle.
  3. **Expected points reach the launch accuracy bar** (owner, Q-S9; definition in
     `docs/decisions/0005-launch-accuracy-bar.md`). The full learning loop is **continuous**, not a
     launch blocker. Before launch:
     - **Feature parity with competitors:** expected points per player for each of the next 9 GWs, with
       components, P10/P90 and haul/blank %.
     - **Verified on past GWs:** each past GW projected as of its deadline (no leakage) and compared with
       actual points. Iterate with challengers until the model passes ADR 0005:
       - beats the baselines (last-6 form, points-per-game × minutes, FPL `ep_next` from GW15) on
         squared error;
       - calibrated: bias ≤ 0.15 on all players and ≤ 0.30 on expected starters, slope 0.85–1.15,
         deciles within ±0.5;
       - top-20 and captain decisions at least as good as the baselines;
       - confirmed on **4 locked GWs** that were never used while iterating.
     - **One-command scoreboard** (RB-004), reproducible, reused by the trust page.
     - **Prediction logging from GW15** (§2.4) still applies: it supplies the `ep_next` comparison and
       the first live track record.
     The tuning automation, rollback rule and ML models (Phase 5) keep going after launch and do not
     block it. Any model change while iterating still goes through champion/challenger and an
     owner-approved PR.
- **Timing trade-off, for the owner to see:** the move waits for Phases 3–4 and the accuracy bar
  (not the whole Phase 5 loop). The open beta is "for the rest of this season" (Q-S4), so every week the move
  slips shortens the beta. The tech-lead should put an estimated move date on the plan and tell the
  owner if it goes past about GW25. That date is a planning estimate, not a measured one.
- The **open beta starts only after the move**, because it needs a public URL. So the terms-review
  decision (§2.3) can wait until just before the move, but no later.
- The £30/month cost estimate (§2.7) is written as part of the move, not now.

### 2.3 Open beta (Q-S4)
- Every page carries a **"beta"** label.
- The **trust page** shows every graded GW from the first logged one, with error, bias and calibration
  slope. There is no pass/fail bar for launch. For reference, the current hold-out champion on GW6–14
  has bias −0.434 and slope 0.500 (`docs/research/results/RB-001.md`). Calibration is the known weak
  point and will be visible.
- **Terms review conflict.** The Phase 4 gate says "terms review done before anything is public", and
  an open beta is public. PRODUCT §8: the FPL T&Cs 28(b) and 28(d) bar commercial use and automated
  extraction, and 29 claims the Game data. Before launch, either the terms review is done or the owner
  accepts that risk for a free, non-commercial beta. Record which in `docs/phases.md`. The
  "not affiliated" notice, the privacy notice and "never ask for credentials" still apply.

### 2.4 Prediction logging — start now (urgent)
Even with the build local, the track record is built from runs logged **before** each deadline. A GW
not logged before its deadline can never be on the track record. Logging now means the trust page has
history on beta day. **Start before the GW15 deadline, 2026-12-12 13:30 UTC:** run `make project` +
`make sim` before each deadline and keep the run (it already carries `run_id`, model version and inputs
hash). Full `gold.predictions` and grading can follow in Phase 4. Starting at GW15 gives 6 graded GWs
around GW20.

### 2.5 Order of work (owner: front end now)
- **Front end starts now**, on the agreed designs (`docs/design/`, ui-spec decisions of 2026-12-03).
  Update `docs/phases.md` to match. Accounts (save plans) move from Phase 6 into the beta.
- **Keep the quant-researcher on the engine:** T3b → T4 (chips) → T5 → T11 (`whatif`, which saved plans
  need) → T12 `recommend()`. The web work runs on backend/frontend capacity, against API contracts with
  recorded fixtures, until `recommend()` lands. The GW19 chip expiry hits every user, the owner too.

### 2.7 Accounts and saved plans (ADR 0004)
- **Team import:** team id + public FPL API only. **Never ask for or store FPL credentials**, never log in
  to FPL for a user. The site account is our own (email or a social login), separate from FPL.
- **Saved plans:** store the moves, the horizon, and the `run_id`, `params_version` and gain at save time.
  Re-score every view against the latest run and the team's current state with T11 `whatif`. Show
  "gain when saved / gain now", and a status of valid, weaker or invalid (rules in ADR 0004). **Never
  change a saved plan.** "Re-plan from here" creates a new one.
- **Privacy (UK/EU GDPR):** an account links an email to a team id, which names a manager. Before
  accounts go live: privacy notice, minimal data, a retention limit, account and data deletion on
  request. Region: **UK South** (owner, Q-S6). Keep secrets in Azure Key Vault (or equivalent), never in
  the repo.
- **Budget: £30/month** for everything on Azure. Before deploying, write a cost estimate against this cap
  (compute for API and solver jobs, storage, database, bandwidth) and set an Azure budget alert below it.
  The per-team IP solve (about 18 s for 6 GWs, more for 9) is the cost driver: cache solves and share
  work across identical squads (PRODUCT §5). If the estimate goes over £30, bring options to the owner
  before deploying.
- **Rate limits:** imports go through the global FPL throttle (about 2 req/s) and the per-team cache.
  Accounts do not bypass either.

### 2.8 Paid subscriptions next season — start the terms work now
Paid subscriptions are commercial use of FPL data. PRODUCT §8: T&Cs 28(b) (commercial exploitation),
28(d) (automated extraction), 29 (Premier League owns "any Game data", prior written consent). Before
any paid tier:
- get a lawyer's review, and ask the Premier League for consent where needed;
- don't use FPL or Premier League marks in the name or logo;
- never sell paid mini-league features (13, 28(g)).

Put this on the plan as a dated task well before next season. Don't add billing code until it clears.
The beta stays free and non-commercial: say so on the site with the "not affiliated" notice.

### 2.6 Phase 3 report and gate additions (from ADR 0001/0002)
- Reports list the Barnes/Rogers attack-rate under-projection as a known limitation until RB-001 closes.
- Chips and captain read `bonus.scale` from params. Never assume 0.
- Add one decision metric to the Phase 3 gate: actual points of the top projected captain.

## 3. Housekeeping
- **Do not remove `.claude/worktrees/agent-ac33ff574b150c91c`.** Its commit is in main, but it holds the
  owner-paused D2 work, uncommitted: changes to `gallery.css`, `index.html`, `tailwind.tokens.ts` and
  `tokens.css`, plus an untracked `docs/design/fonts/` (checked 2026-12-10). Resume D2 there or have the
  owner decide.
- `.claude/worktrees/qa-f1` is a full repo copy that git does not list as a worktree. Check before
  deleting.

## 4. Research ready for dispatch
Ranked in `docs/research/backlog.md`.

| ID | What | When |
|---|---|---|
| RB-004 | Launch scoreboard: champion vs baselines on past GWs, against ADR 0005. **First.** | Now |
| RB-003 | Part A: projection error by lead time (1–9 GWs). Part B: horizon × decay × hit-rule replay vs hold. | Part A now; Part B after T5 |
| RB-002 | Step 2: BPS-based bonus vs scale 1 | Now |
| RB-001 | Remaining attack-rate variants (shrinkage, finishing term) | Now |

Ready for dispatch: RB-004 (first), RB-001 (remaining variants), RB-002 (step 2), RB-003 (part A).
