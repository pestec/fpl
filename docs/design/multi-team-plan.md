# fpl-intel: multi-team plan

2026-12-03 · author: tech-lead · trigger: owner decision 2026-12-03 (multi-team scope).

**Status: planning document.** The code refactor (§4–§9, with 312597 as the default team) is phase 2
task T0 (`docs/tasks/phase-2.md`); it does not depend on the wording changes below. The edits to
`CLAUDE.md` and `docs/PLAN.md` (§14) were **approved by the owner on 2026-12-03** (M4). The
`docs/PLAN.md` part is applied; the `CLAUDE.md` part is applied by the owner (tech-lead does not edit it). The
v2 UI impacts (§11) are folded into `docs/design/ui-spec.md` and `docs/design/migration-plan.md`
when phase 5 starts. Accounts and subscriptions (§12) are not designed here; only their risks are.

---

## Contents
1. The decision and what it changes
2. Gameweek framing (why plans name GW13 and GW19)
3. Shared versus per-team data
4. Team id as an input
5. Bronze
6. Silver
7. Gold
8. Make targets and CLI
9. Tests and fixtures
10. Migrating existing data
11. v2 UI: team-id entry and validation
12. Later: accounts and subscriptions (risks only)
13. Open questions for the owner
14. Proposed edits to `CLAUDE.md` and `docs/PLAN.md` (not applied)

---

## 1. The decision and what it changes

Owner, 2026-12-03: the platform asks the user for an FPL team id and loads that team. It will later
grow into accounts and subscriptions. **312597 becomes the default and test team, not the scope.**

What does not change: read-only public endpoints only, no login, no account actions, "the platform
recommends; the human clicks", bronze append-only, silver and gold reproducible from bronze, the
throttle (~2 req/s), and every number from stored inputs.

## 2. Gameweek framing

The platform runs **every gameweek** of the season, GW by GW. Plans name specific GWs only as
reference points:
- **GW13** is the week whose API responses were recorded as offline test fixtures, and the week of
  the planning chat whose numbers the phase 2 gate must reproduce (`docs/reference/gw13.md`). It is
  test data, not a limit.
- **GW19** is a rule date this season: the first chip set expires after it (`config/rules.yaml`).
  Phases 1–4 are scheduled to land before it so the chip calls are useful; the platform keeps running
  after it.
- Bronze folders and silver/gold rows carry the GW they describe; nothing in code is tied to 13 or
  19 (rules come from `config/rules.yaml`, the current GW from bootstrap `is_current`).

The proposed `CLAUDE.md`/`PLAN.md` edits (§14) say this explicitly.

## 3. Shared versus per-team data

| Data | Scope | Fetched / built | Key |
|---|---|---|---|
| bootstrap-static, fixtures, element-summary, event-live | shared | once per run | as today |
| top-100 standings, picks, transfers | shared | once per run | `entry_id` (top-100 managers) |
| silver `teams`, `gameweeks`, `players`, `fixtures`, `prices_daily`, `player_gw`, `team_gw`, `top100_picks`, (`event_live`, v2) | shared | once per build | as today |
| entry, history, transfers, picks/{gw} | **per team** | per team id requested | `team_id` |
| silver `my_entry_gw`, `my_squad` (sell prices), new `entries` | **per team** | every team found in bronze | `team_id` in the PK |
| gold projections, fixture rates, player sims and histograms, ownership, card risk, price forecast | shared (team-agnostic) | once per projection run | `run_id` |
| gold hold/plan squad sims, lineup, transfer paths and moves, FT state, captain options, chips, team-level drivers, predictions of decisions, decision grades | **per team** | per team per decision run | `run_id` + `team_id` |

Cost (from the GW13 live run: 898 fetches in ~449 s): shared data is 882 requests (bootstrap,
fixtures, live, 2 standings pages, 100 + 100 top-100 picks/transfers, 677 element-summaries); one team
is 3 requests + one picks file per GW played (13 at GW13, so 16; at most 41 by GW38), about 8–20 s
per extra team at 2 req/s. Adding teams is cheap; shared data dominates.

## 4. Team id as an input

- **Source of the id, in order:** CLI `--team <id>` (make `TEAM=<id>`), then env `FPL_TEAM_ID`, then
  `config/team.yaml: team_id` (the default, 312597). One resolver, `fpl_intel.paths.team_id(arg=None)`
  (or a small `fpl_intel.team` module), replaces the three private readers today
  (`ingest/fpl_api.load_team_id`, `transform/silver/_entry.team_id`, `report/data_access.team_id`).
- **Validation (code, before any request):** a positive integer no larger than a configured upper
  bound (a config value, not a literal; it only catches typos, the API is the real check). Anything
  else fails loudly with the bad value.
- **Validation (ingest):** the first per-team request is `entry/{id}/`. HTTP 404 → the team does not
  exist: the run records the error in its manifest and stops fetching for that team (shared data is
  unaffected); the CLI exits non-zero with "team {id} not found". No partial team silently.
- **Multiple teams:** `TEAM` accepts a comma-separated list for ingest (`TEAM=312597,123`); build
  always builds every team in bronze (§6); project/report take one team.
- `config/team.yaml` keeps `team_id` as the default. `horizon_gws`, `risk_appetite` and `sim` stay
  global for now; per-team settings wait for accounts (§12).

## 5. Bronze

- **Layout: unchanged.** Per-team files already live under `entry/{team_id}/…` inside a run
  directory, so many teams can share one run (bronze contract §3).
- **Manifest:** `schema_version: 2` adds `team_ids: [int]` (teams fetched in that run); `team_id` is
  kept, set to the first id, so v1 readers still work. v1 manifests are read as
  `team_ids = [team_id]`. No existing file is rewritten.
- **New mode `team`** (`make ingest-team TEAM=<id>`): bootstrap (needed for the gw folder, 1 request)
  plus the per-team endpoints for the given ids. `full` = shared data + default team + any `TEAM`
  ids; `daily` unchanged (no team data).
- **Readers:** `teams_in_bronze() -> list[int]` (ids with a stored `entry/{id}/history.json`); per-team
  files are selected with `latest_file(f"entry/{id}/…")` exactly as today (select by file, never by
  gw folder). A team ingested last week and another today each get their own latest files.
- **Contract:** bronze v1.4 (manifest v2, mode `team`, `teams_in_bronze`).

## 6. Silver

- `my_entry_gw`: PK `gw` → **`(team_id, gw)`**. Checks per team (gw ascending without gaps from that
  team's `started_event`).
- `my_squad`: PK `player_id` → **`(team_id, player_id)`**. All checks run per team (15 rows, 2/5/5/3,
  ≤ 3 per club, one captain and one vice, sell-price bounds). The purchase-price and Free Hit rules
  apply per team from that team's own transfers, chips and picks.
- **New `entries`** — PK `team_id`: `team_id Int32`, `team_name Utf8` (the FPL team name),
  `started_event Int32`, `last_picks_gw Int32`, `bronze_run_ts Utf8`. **No manager names, no region,
  no other personal fields** are copied into silver (privacy; they stay only in bronze).
- **Which teams:** silver holds **every team found in bronze**, so silver stays a pure function of
  bronze. A team whose files are incomplete (entry but no history, or no picks yet) is skipped with a
  logged reason; the default team being missing still fails loudly, as today.
- **Table names:** keep `my_entry_gw` and `my_squad` in T0 to avoid churn across tests, the app and
  contracts. Renaming to `entry_gw` / `entry_squad` is optional later (owner question M3).
- Consumers filter by `team_id` (the app's `data_access` takes a `team_id` argument).
- **Contract:** silver v1.2 (PK changes, per-team checks, `entries`, skip rule).

## 7. Gold

Phase 2 tables are player-level and must be **team-agnostic** from the start (that is why T0 comes
first): `gold.projections`, `gold.fixture_rates`, `gold.sim_player`, `gold.sim_hist` (player and
captain bases) carry no `team_id`.

Proposed changes to the draft schemas in `docs/design/migration-plan.md` §7 (for the phase 3–4
contracts):
- `gold.runs`: add `run_kind Utf8` (`projection` = shared player run, `decision` = per-team run),
  `team_id Int32 nullable` (null for `projection`), `projection_run_id Utf8 nullable` (the shared run a
  decision run used). Every decision run points at exactly one projection run, so many teams reuse one
  set of sims.
- Add `team_id Int32` to the key of every per-team table: `sim_squad`, `lineup`, `transfer_paths`,
  `transfer_moves`, `ft_state`, `captain_options` (`in_xi`/`in_squad` depend on the team), `chips`,
  `decisions`; `drivers` gets `team_id` nullable (null for player-level subjects).
- `gold.predictions` (phase 4): player projections are logged once per projection run; each team's
  decisions (XI, captain, transfers, chip) are logged per decision run with `team_id`. Grading of the
  points model is shared; decision quality is graded per team.
- Storage stays run-partitioned (Q-N6): `data/gold/{table}/run_id={run_id}/part.parquet`.

## 8. Make targets and CLI

| Target | Change |
|---|---|
| `make ingest` | shared data + default team; `TEAM=<id>[,<id>…]` adds teams |
| `make ingest-team TEAM=<id>` | new: bootstrap + that team's endpoints only (~8–20 s) |
| `make ingest-daily` | unchanged |
| `make build` | builds every team in bronze; `TEAM=<id>` additionally asserts that team is present |
| `make project`, `make sim` | team-agnostic (phase 2) |
| `make report`, `/fpl-week`, `/fpl-what-if` | `TEAM=<id>`, default from config (phase 3) |
| `make grade` | per team for decisions, shared for the points model (phase 4) |
| `make app` (Streamlit) | team picker over `silver.entries`; default team preselected |

Makefile recipes pass `$(if $(TEAM),--team $(TEAM))`, which works under cmd.exe and sh.

## 9. Tests and fixtures

- The recorded fixtures for 312597 stay the default team's fixtures; tests that assume one team keep
  passing because the default team is unchanged.
- Add a **second, synthetic team** to the offline fixtures (fictional id, e.g. `1`): a copy of the
  scrubbed 312597 entry files with a different squad, so tests prove two teams build side by side
  (PKs, per-team checks, sell prices, no cross-team leakage). Values are obviously fictional.
- New tests: team-id resolver precedence and validation; ingest `team` mode; 404 team; manifest v2 and
  v1 reading; `teams_in_bronze`; silver with two teams; skip rule for an incomplete team; a team-id
  argument in `data_access`.
- Tests stay offline and seeded (`CLAUDE.md`).

## 10. Migrating existing data

- **Bronze:** nothing to migrate. Existing runs (`20261202T184722Z`, `20261203T092424Z`) have v1
  manifests with `team_id: 312597` and `entry/312597/…` paths, which the v2 readers accept. Nothing
  is edited or moved (append-only).
- **Silver and DuckDB:** rebuilt by `make build` after T0 merges; the new PKs and `entries` appear.
  The rebuild-twice-identical check is re-run as T0 acceptance.
- **Gold:** none exists yet (phase 2 creates it team-agnostic).
- **Config:** `config/team.yaml` unchanged (its `team_id` is now the default); one comment line
  changes.

## 11. v2 UI: team-id entry and validation

Impacts on `docs/design/ui-spec.md` and `docs/design/migration-plan.md` (to be applied when phase 5
starts; D2 is editing ui-spec §2/§11 now, so nothing is changed there today):
- **Team entry:** a `TeamPicker` in the global header (spec §3.3) and a first-run screen when no team
  is chosen: a numeric input labelled "FPL team id" with help text on where to find it (the number in
  the FPL "Points" page URL), plus a list of teams already loaded (`silver.entries`: id + team name).
  The chosen team is in the URL (`?team=`) so deep links keep it; the default team is preselected.
- **Validation states:** not a number / out of range (client-side format check only, no data
  maths); valid but **not loaded** → EmptyState "Team {id} has no data yet. Run
  `make ingest-team TEAM={id}` then `make build`." (or the button in M1 below); loaded but stale →
  the existing stale rules apply per team; FPL 404 → "No FPL team with id {id}".
- **API:** every per-team route takes `team` (default from `/meta`); new `GET /api/v1/teams`
  (loaded teams); `/meta` returns `default_team_id` and the id bounds. Per-team gold reads filter on
  `team_id` and the run's `team_id` must match (envelope invariant).
- **Copy:** "your team" becomes "team {name}" where several teams exist; the spec §10 rules still
  hold. Manager names are never shown (privacy, §6).
- **Read-only conflict:** the API is read-only with no outbound network (migration plan §3.7, §13).
  So the UI cannot fetch a new team itself; the user runs a command. Letting the UI trigger an ingest
  would add a writing, network-calling endpoint: owner question M1.

## 12. Later: accounts and subscriptions (risks to flag, not a design)

1. **Terms of use.** FPL data is used today under the "personal use only" guardrail. Serving other
   people, and above all charging them, may breach the FPL site terms and the terms of the optional
   sources (FPL Joe, FBref, Understat). **data-scout must check the terms before any subscription
   work**, and the owner decides; until then the platform stays personal use.
2. **Hosting and security.** Accounts imply a hosted service, which reverses the localhost-only
   decision (Q-N7): authentication, TLS, secrets, a database other than a local DuckDB file, backups,
   and abuse protection. It needs its own threat model and phase.
3. **Personal data.** Team ids link to named managers. Storing other people's data brings privacy
   duties (GDPR in the UK/EU): what is stored, for how long, deletion on request. §6 already keeps
   manager names out of silver.
4. **Rate limits and cost.** Shared data stays ~880 requests per run regardless of users; each team
   adds ~16–41 requests. Hundreds of teams at 2 req/s means hours per refresh and a real risk of being
   blocked by FPL; it would need scheduling, caching of unchanged per-team files and possibly a lower
   refresh rate per team.
5. **Compute.** Projections and sims are shared (one run); decision runs (IP optimisers) are per
   team and dominate cost with many users.
6. **"Recommends; human clicks."** Still holds for every user: no logins, no account actions, ever.

## 13. Open questions for the owner

- **M1 Loading a new team from the UI.** Keep the v2 API read-only (user runs
  `make ingest-team TEAM=<id>`), or add one owner-approved endpoint that triggers a team ingest
  (outbound network + bronze writes from the API, a change to migration plan §3.7/§13)?
  Tech-lead view: read-only until accounts are designed.
- **M2 Which teams `make ingest` refreshes.** Only the default team (plus `TEAM`), or every team
  already in bronze (cost ~16–41 requests each)? Proposed default: only the default team plus `TEAM`.
- **M3 Table names.** Keep `my_entry_gw` / `my_squad` (T0 proposal) or rename to `entry_gw` /
  `entry_squad` in a later task?
- **M4 Approve the `CLAUDE.md` and `docs/PLAN.md` edits in §14.** **Decided 2026-12-03: approved.**

## 14. Proposed edits to `CLAUDE.md` and `docs/PLAN.md` (not applied)

Unified diff against main at the time of writing. **Not applied**: the owner reviews and applies it
(for example `git apply` from a saved copy). The phase 2 refactor does not wait for it.

```diff
--- a/CLAUDE.md
+++ b/CLAUDE.md
@@ -4,10 +4,16 @@
 
 ## Goal
 A local platform that turns the weekly FPL analysis into one repeatable run. It outputs a
-**transfer plan, captain, lineup and chip call** for team **312597**, logs every prediction before
-the deadline, grades it after the gameweek and adjusts itself only on evidence.
+**transfer plan, captain, lineup and chip call** for any FPL team id the user enters, logs every
+prediction before the deadline, grades it after the gameweek and adjusts itself only on evidence.
 
-v1 scope: team 312597 only, GW by GW, from ingestion to a recommendation report.
+Scope: any FPL team id, entered by the user (`TEAM=<id>` on make targets; default
+`config/team.yaml: team_id`, today **312597**, which is also the test team). Shared data (players,
+fixtures, history, live, top-100) is fetched once; per-team data is keyed by `team_id`
+(`docs/design/multi-team-plan.md`). Accounts and subscriptions are a later, separate decision.
+The platform runs **every gameweek**, GW by GW, from ingestion to a recommendation report. GW13 (the
+recorded test fixtures and model reference) and GW19 (first chip-set expiry) are reference points in
+this season, not the scope.
 **The platform recommends; the human clicks.** No automatic transfers, ever.
 
 ## Stack
@@ -20,8 +26,9 @@
   edited or deleted. Snapshot `bootstrap-static` daily (prices change around 01:30 UK).
 - **Silver and gold are derived.** They are rebuilt only from bronze (silver) and silver (gold), in
   `src/fpl_intel/transform/`. Every run must be reproducible from bronze alone.
-- **Silver is validated** (pandera/Pydantic): no null player ids, 20 teams, 10 fixtures per GW, one
-  row per player per match. Schemas fail loudly when the API changes shape.
+- **Silver is validated** (pandera/Pydantic): no null player ids, 20 teams, 10 fixtures per GW
+  (blank/double GWs pass only under the silver contract's rule and are logged), one row per player
+  per match, one row per `team_id` per key in per-team tables. Schemas fail loudly when the API changes shape.
 - **Every gold output carries** `run_id`, model version(s) and inputs hash. Projections are logged to
   `gold.predictions` **before** the deadline; that table is what grading uses.
 - `data/` is git-ignored. Never commit data or the DuckDB file.
@@ -35,7 +42,7 @@
 - Code reads rules from `config/rules.yaml`. Don't hard-code them, and check them at the start of each season.
 
 ## Config
-- `config/team.yaml`: team id, horizon, risk appetite, sim defaults.
+- `config/team.yaml`: default team id (overridden by `TEAM=<id>`), horizon, risk appetite, sim defaults.
 - `config/params.yaml`: tunable parameters, **versioned**. Bump `version` on every change and link the
   backtest that justified it.
 - `config/rules.yaml`: game rules.
@@ -46,7 +53,7 @@
 | `make setup` | `uv sync` |
 | `make test` / `make test-fast` | full pytest / not-slow, stop at first failure (runs after every edit) |
 | `make lint` / `make fmt` | ruff check + format |
-| `make ingest` | pull sources into bronze |
+| `make ingest` | pull sources into bronze (shared data + `TEAM`, default from `config/team.yaml`) |
 | `make build` | bronze → silver → gold features |
 | `make project` | team ratings + player projections |
 | `make sim` | Monte Carlo |
@@ -88,7 +95,8 @@
   per-week moves; keep the last 5 model versions; roll back if error rises two weeks running.
 - **News claims need a source link.** The `news-extract` skill's JSON schema is mandatory.
 - **Scraping:** throttle to about 2 req/s with retries and back-off; cache everything in bronze;
-  respect robots.txt and site terms; personal use only.
+  respect robots.txt and site terms; personal use only. Any commercial or multi-user use (accounts,
+  subscriptions) needs a data-scout terms check and owner approval first.
 - **External sources are optional.** The core model must run on the FPL API alone.
 - Judge the model on calibration and error over 6+ GWs, never on one week's rank.
 - **No `git push`.** Work on branches; QA-approved task branches merge into `main` locally (see
--- a/docs/PLAN.md
+++ b/docs/PLAN.md
@@ -6,7 +6,7 @@
 
 Build a local platform that turns everything this season's FPL analysis used into one repeatable weekly run. It outputs a transfer plan, a captain, a lineup and a chip call, then scores its own predictions after each gameweek and adjusts itself.
 
-**Scope (v1):** team 312597 only, GW-by-GW, from data ingestion to a recommendation report. No automatic transfers: the platform recommends and you click.
+**Scope (v1):** any FPL team id the user enters (default and test team 312597), GW-by-GW for every gameweek of the season, from data ingestion to a recommendation report. Shared data is fetched once; per-team data is keyed by team id (see `docs/design/multi-team-plan.md`). GW13 and GW19 appear in this plan as reference points (the recorded test week and the first chip-set expiry), not as the only weeks the platform serves. Accounts and subscriptions are a later phase that needs its own terms and hosting decisions. No automatic transfers: the platform recommends and you click.
 
 **Principles**
 
@@ -63,7 +63,7 @@
 | FPL fixtures | Every fixture, kickoff, FDR, results | `/api/fixtures/` | Daily |
 | FPL player history | Per-match minutes, goals, assists, xG, xA, xGC, bonus, BPS, saves, defensive contribution, cards | `/api/element-summary/{id}/` (about 460 calls) | After each gameweek |
 | FPL live gameweek | Live points per player | `/api/event/{gw}/live/` | During and after the gameweek |
-| Your team | Picks, bank, value, transfers, chips, rank history | `/api/entry/312597/...` (`event/{gw}/picks`, `transfers`, `history`) | After each deadline and gameweek |
+| Your team (any team id; default 312597) | Picks, bank, value, transfers, chips, rank history | `/api/entry/{team_id}/...` (`event/{gw}/picks`, `transfers`, `history`) | After each deadline and gameweek |
 | Top 100 | Overall standings, then each manager's picks, captain, chips, transfers | `/api/leagues-classic/314/standings/` + entry endpoints | After each deadline (transfers show only then) |
 | FPL Joe | Betting-market team goals and clean sheet % per fixture | fpljoe.com (rendered page) | Deadline day |
 | FBref | Shots and shots on target per 90 | fbref.com shooting table | Weekly |
@@ -123,7 +123,7 @@
 **`CLAUDE.md` should state**
 
 - The goal and the medallion layout (bronze is append-only; silver and gold are rebuilt from it).
-- Team id 312597, the FPL rules that matter (3 per club, sell price = purchase + half the rise, free transfers bank to 5, 5 yellows before a club's 19th game = 1-match ban, first chip set expires after GW19).
+- The default team id (312597; any team id can be passed with `TEAM=<id>`), the FPL rules that matter (3 per club, sell price = purchase + half the rise, free transfers bank to 5, 5 yellows before a club's 19th game = 1-match ban, first chip set expires after GW19).
 - Commands: `make ingest`, `make build`, `make project`, `make sim`, `make report`, `make grade`.
 - Never make transfers or log in to FPL; never hard-code a player's numbers; every model change comes with a backtest.
 
@@ -158,7 +158,7 @@
 │   ├── skills/news-extract/
 │   └── settings.json    # hooks: run pytest after model edits
 ├── config/
-│   ├── team.yaml        # team id 312597, risk appetite
+│   ├── team.yaml        # default team id (312597), risk appetite
 │   └── params.yaml      # tuned parameters, versioned
 ├── data/                # git-ignored
 │   ├── bronze/{source}/{gw}/{timestamp}.json
@@ -181,7 +181,7 @@
 
 ## Build phases
 
-About seven weeks of evenings gets you a working, self-grading platform before the GW19 chip deadline; phase 4 is the one that makes it "get smarter".
+About seven weeks of evenings gets you a working, self-grading platform before the GW19 chip deadline; phase 4 is the one that makes it "get smarter". GW19 is a target date for this season (the first chip set expires after it), not a limit: the platform runs every gameweek before and after it.
 
 &#91;embedded content: roadmap · 5 phases, each with its acceptance gate\]
 
@@ -192,7 +192,7 @@
 Paste these into Claude Code in VS Code one at a time, and review each result before the next. Start each in plan mode (Shift+Tab) so you approve the plan first.
 
 1. **Scaffold.** "Create a Python project called fpl-intel using uv, with the folder structure in this plan, a Makefile, pytest and ruff. Write CLAUDE.md with the goal, FPL rules and commands from this plan. Don't write any model code yet."
-2. **Ingest.** "Build `ingest/fpl_api.py`: fetch bootstrap-static, fixtures, every player's element-summary, and team 312597's picks, transfers and history. Throttle to 2 requests a second with retries. Save raw JSON to `data/bronze/fpl/{gw}/{timestamp}/`. Add `make ingest` and a test with a recorded sample."
+2. **Ingest.** "Build `ingest/fpl_api.py`: fetch bootstrap-static, fixtures, every player's element-summary, and the picks, transfers and history of the team id given (default 312597). Throttle to 2 requests a second with retries. Save raw JSON to `data/bronze/fpl/{gw}/{timestamp}/`. Add `make ingest` and a test with a recorded sample."
 3. **Silver.** "Build bronze-to-silver transforms into Parquet and DuckDB: players, teams, fixtures, player\_gw (one row per player per match), team\_gw, my\_squad (with purchase and sell prices), prices\_daily. Validate with pandera and test row counts."
 4. **Team ratings and projections.** "Implement `team_strength.py` and `player_points.py` exactly as the 'What the current model uses' table describes, each points component a separate tested function. Output projections for the next 6 GWs to `gold.projections` with a model version."
 5. **Simulator.** "Implement `sim/montecarlo.py`: per fixture Poisson goals, goals and assists assigned by xG/xA share, minutes and yellow cards rolled, 5-card bans applied. Return per-player points distributions; seed-controlled and vectorised with NumPy."
@@ -261,7 +261,7 @@
 5. **Review and approve** the plan, let it write the files, then commit: `git add -A && git commit -m "bootstrap agents"`.
 6. **Start the tech lead.** Exit, then run `claude --agent tech-lead` and say: *"Start phase 1 of docs/PLAN.md. Write the task file and contracts, delegate, review, and stop at the phase 1 gate."*
 7. **Check each gate yourself.** Read `docs/progress.md` and the diff, run `make test`, merge, push to GitHub, then tell it to start the next phase. Phases 1–5 take about seven weeks of evenings.
-8. **Validate against this chat.** At the phase 2 gate, ask the lead to reproduce this week's GW13 numbers (for example Haaland, Tavernier and Jacquet averages); within about 5% means the model was rebuilt correctly.
+8. **Validate against this chat.** At the phase 2 gate, ask the lead to reproduce this week's GW13 numbers (GW13 is the reference week because its inputs are recorded; the platform itself runs every GW) (for example Haaland, Tavernier and Jacquet averages); within about 5% means the model was rebuilt correctly.
 
 ## Running on its own
 
```
