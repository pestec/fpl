# fpl-intel v2: migration and API plan

2026-12-02 · author: tech-lead · derived from `docs/design/ui-spec.md` (D1, owner-approved 2026-12-02,
merged as 6688f9b).

**Status: planning document only. Nothing here is built, delegated or scheduled.** The v2 build stays
gated: `docs/PLAN.md` and `docs/phases.md` put it in phase 5 (after GW19), and it starts only when the
owner says so. Every gold table below is **proposed** and needs quant-researcher and backend-engineer
sign-off before it goes into a contract. When phase 5 starts, the tech lead turns this plan into
`docs/contracts/api.md`, the gold contracts and a `docs/tasks/` file. The owner decided all open
questions on 2026-12-03 (§15); there is no early slice (Q12, Q-N1).

Target stack (owner's choice): Next.js App Router + Tailwind CSS + shadcn/ui + Motion (motion.dev),
reading from a small read-only FastAPI layer over the DuckDB/Parquet data.

---

## Contents
1. What v2 is and what it is not
2. Architecture
3. API conventions (envelope, provenance, freshness, availability, errors, units, allowed operations)
4. Shared endpoints (header, meta, runs, players, squad)
5. Endpoints per page: 5.1 This week · 5.2 Transfer sandbox · 5.3 Captain picker · 5.4 Player compare ·
   5.5 Plan ahead · 5.6 Model trust
6. The what-if evaluation (the only computing endpoint)
7. Proposed gold tables (draft schemas)
8. Staging: what ships on silver alone, what waits for which phase, and the early-page option
9. Repo layout
10. Design tokens into the app
11. Testing (offline fixtures, contract tests between API and UI)
12. Coexistence with the Streamlit v1 app
13. Guardrails
14. Build outline for phase 5 (indicative, not a task file)
15. Owner decisions on the open questions (2026-12-03)

---

## 1. What v2 is and what it is not

- **Is:** a local, read-only web front end over the same gold/silver tables the weekly Markdown report
  and the Streamlit v1 dashboard read. Six pages (spec §3.1), each built around one decision.
- **Is not:** a second model. The API serves stored numbers. It never projects, simulates or optimises,
  with exactly one exception: the sandbox what-if evaluation (§6), which calls the existing pipeline
  function (the same code path as `/fpl-what-if`), not a re-implementation.
- **Is not:** connected to the FPL account. No login, no account endpoints, no transfers, no "sync".
  The platform recommends; the human clicks in the FPL app.

## 2. Architecture

```
data/bronze/fpl/{gw}/{run_ts}/manifest.json  ─┐ (run timestamps for freshness only, via ingest.bronze)
data/silver/*.parquet + _manifest.json       ─┼─>  FastAPI (src/fpl_intel/api, 127.0.0.1:8765)
data/gold/**/*.parquet                        ─┘     GET /api/v1/...   (read-only)
                                                     POST /api/v1/what-if  -> fpl_intel.optimise.whatif.evaluate()
                                                            │
                                    Next.js (web/, 127.0.0.1:3000)  rewrites /api/* -> 127.0.0.1:8765
                                    Server Components for first paint; client components for interaction
```

Decisions (proposed; the build tasks confirm them):
- **Read Parquet, not the `fpl.duckdb` file.** Each request opens an **in-memory** DuckDB connection
  and queries `read_parquet()` over `data/silver/` and `data/gold/`, then closes it. Reasons: DuckDB
  allows one writer *or* many read-only processes, so an API holding `data/fpl.duckdb` open would block
  `make build`; on Windows an open file handle would also block the atomic silver directory swap
  (silver contract §1). The silver `_manifest.json` is already the authority when DuckDB and
  `data/silver/` disagree (T2b follow-up). No connection or file handle outlives a request.
- **One origin for the browser.** Next.js rewrites `/api/*` to the FastAPI process, so the browser
  never talks to a second origin and CORS stays closed (FastAPI allows no cross-origin requests).
- **Both processes bind to 127.0.0.1 only** (§13; decided by the owner, Q-N7).
- **Cache by manifest.** Responses may be memoised in-process keyed on `(silver built_at, run_id,
  params)`; a new build or run invalidates them. No cache on disk.
- **Polling for new runs.** The UI polls `GET /api/v1/header` every 60 s and on window focus; a changed
  `run_id` or `silver_built_at` triggers the spec's "new run arrives" motion (spec §5.1).

## 3. API conventions

### 3.1 Envelope (every response)

```json
{
  "api_version": "v1",
  "data": { "...": "endpoint payload" },
  "provenance": {
    "run_id": "r-20261205T090000Z-3f9a1c2e",
    "model_versions": {"team_strength": "1.0.0", "player_points": "1.0.0", "sim": "1.0.0",
                       "lineup": "1.0.0", "transfers": "1.0.0", "chips": "1.0.0"},
    "params_version": "3",
    "inputs_hash": "sha256:…",
    "built_at": "2026-12-05T09:12:44Z",
    "target_gw": 14,
    "n_sims": 5000,
    "seed": 13
  },
  "freshness": { "...": "§3.3" },
  "availability": {
    "status": "ok",
    "missing": [],
    "message": null
  }
}
```

- `provenance` is **required on every recommendation or projection payload** and is `null` only on
  silver-only payloads (squad, fixtures, players without projections, manifest). The API never returns
  a recommendation block without provenance: if the run row is missing, it returns
  `availability.status = "no_projection_yet"` and no recommendation fields (spec principle 5).
- **One run per page view.** All gold reads in one request are filtered to the same `run_id`. The
  default run is the latest `gold.runs` row with `status = 'complete'` for the target GW; `?run=` pins a
  specific run (deep links `/sandbox?run=…`, `/trust?run=…`).
- Values in the example (`r-…`, versions) are illustrative formats, not decided ones.

### 3.2 Provenance fields
| Field | Type | Source | Phase |
|---|---|---|---|
| run_id | string | `gold.runs.run_id` | 2 |
| model_versions | object module → version | `gold.runs.model_versions` | 2 (models, sim) / 3 (optimisers) |
| params_version | string | `gold.runs.params_version` (copied from `config/params.yaml: version` at run time) | 2 |
| inputs_hash | string | `gold.runs.inputs_hash` | 2 |
| built_at | UTC timestamp | `gold.runs.created_at` | 2 |
| target_gw, n_sims, seed | int | `gold.runs` | 2 |
| logged_before_deadline | bool | `gold.runs.logged_at` not null and < deadline | 4 |

### 3.3 Freshness and the stale rule

QA found that `latest_bronze_run_ts` is **not** in `data/silver/_manifest.json` (it holds only
`built_at` and table fingerprints). So the API reads bronze run timestamps itself, read-only, through
the existing bronze reader (`fpl_intel.ingest.bronze`), and follows the bronze contract's
select-by-file rule (never by gw folder or run order; aborted gw-`00` runs have no files).

| Field | How the API gets it |
|---|---|
| `silver_built_at` | `data/silver/_manifest.json: built_at` |
| `silver_bootstrap_run_ts` | the `bronze_run_ts` of silver `players` (every row of a state table comes from the same latest bootstrap file) |
| `latest_bronze_run_ts` | `latest_file("bootstrap-static.json")` → `RunInfo.run_ts` (the newest run whose manifest lists a bootstrap file; runs without a manifest are ignored) |
| `latest_bronze_complete` | that run's `RunInfo.complete` |
| `run_built_at`, `run_silver_built_at` | `gold.runs.created_at`, `gold.runs.silver_built_at` (phase 2+) |
| `deadline_time`, `hours_to_deadline` | `silver.gameweeks` for the target GW, server clock |

Response:
```json
"freshness": {
  "stale": true,
  "reasons": [
    {"code": "newer_bootstrap_than_silver", "detail": {"silver": "20261205T070000Z", "bronze": "20261205T104000Z"}},
    {"code": "run_older_than_silver", "detail": {"run_silver_built_at": "…", "silver_built_at": "…"}}
  ],
  "silver_built_at": "2026-12-05T07:04:10Z",
  "silver_bootstrap_run_ts": "20261205T070000Z",
  "latest_bronze_run_ts": "20261205T104000Z",
  "latest_bronze_complete": true,
  "run_built_at": "2026-12-05T09:12:44Z",
  "checked_at": "2026-12-05T10:41:02Z"
}
```

Reason codes (the UI maps each code to a fixed sentence; it never compares timestamps itself):
| Code | Rule (agreed by the owner, spec Q7) |
|---|---|
| `silver_too_old` | now − `silver_built_at` > 24 h |
| `newer_bootstrap_than_silver` | `latest_bronze_run_ts` > `silver_bootstrap_run_ts` (a snapshot was ingested but not built) |
| `run_older_than_silver` | the run was built from an older silver (`run_silver_built_at` < `silver_built_at`) |
| `near_deadline_newer_snapshot` | under 6 h to the deadline and any of the two snapshot rules above holds (the stricter rule from spec §4) |
| `silver_missing` | no `_manifest.json` (this is the Empty state, not Stale) |

The thresholds (24 h, 6 h; agreed by the owner, Q7) are read from config, not hard-coded. Proposed
home: a new `app:` section in `config/team.yaml` (`stale_after_hours: 24`, `strict_window_hours: 6`). "Offline" (UI cannot reach the API) is decided by the UI from the failed request, not by the API.

### 3.4 Availability (per block)
| status | Meaning | UI state (spec §4) |
|---|---|---|
| `ok` | data present | normal |
| `empty` | query succeeded with no rows (no squad stored, filter leaves nothing) | EmptyState; `message` names the fix (`make ingest`, `make build`) |
| `no_projection_yet` | the gold table or run for the target GW does not exist | PhaseNotice; `missing: [{"table": "gold.sim_player", "phase": 2}, …]` tells the UI which phase to name |
| `not_enough_evidence` | Model trust with < 6 graded GWs | EvidenceThresholdNotice; `detail: {graded: 3, required: 6}` |

Pages call several block endpoints, so one failing block shows ErrorState only in its card (spec §4).

### 3.5 Errors
HTTP 4xx/5xx with `{"error": {"id": "<uuid>", "code": "…", "message": "…", "retry": "make build"}}`.
The `id` is logged server-side with the traceback; the response never contains a traceback.
Validation errors from the what-if are **not** errors: they return 200 with `valid: false` and rule
failures (§6).

### 3.6 Units and formats
- Money: `Int32` **tenths of £m** (silver convention: 55 = £5.5m). The UI formats to £m.
- Probabilities: fractions 0–1 (`Float64`). The UI formats to integer percent.
- Points: `Float64`, unrounded. The UI rounds to 1 decimal.
- Timestamps: ISO 8601 UTC with `Z`. Bronze run stamps keep their native `%Y%m%dT%H%M%SZ` form under
  fields named `*_run_ts`. The UI localises.
- Ids: FPL integer ids. Positions `GKP|DEF|MID|FWD`; status `a|d|i|s|u|n`; chips
  `freehit|wildcard|bboost|3xc` (silver conventions).

### 3.7 What the API may and may not do
- **May:** select, join, filter, order by a stored column, limit, pick the latest row, count rows (for
  example fixtures per team per GW to label blank/double), reshape into JSON, read config values.
- **May not:** compute any rate, percentage, probability, expected value, delta, rank, price or
  distribution. If a page needs one, it is a gold column (§7) or a contract gap reported to the tech
  lead. Example: "delta vs hold" is `gold.sim_squad.delta_vs_hold_mean`, not `plan − hold` in the API;
  top-100 ownership % is `gold.ownership`, not a `COUNT/100` in the API.
- **Exception:** `POST /api/v1/what-if` calls the pipeline function (§6).
- **Writes:** none. No route writes under `data/`, `config/` or `docs/`.

## 4. Shared endpoints

All under `/api/v1`. All `GET` unless stated.

| Path | Params | Returns | Sources | Phase |
|---|---|---|---|---|
| `/header` | none | target GW, deadline, `deadline_state` (`pre`, `under_24h`, `under_6h`, `passed`, `none`), locked GW, freshness, latest-run provenance summary | `silver.gameweeks`, bronze manifests, `_manifest.json`, `gold.runs` | now (silver parts) / 2 (run) |
| `/meta` | none | api + contract version, team_id, season, `horizon_gws`, `risk_appetite`, `sim.n_sims`, rules subset (`max_per_club`, `free_per_gw`, `max_banked_free`, `hit_cost`, `chips.first_set_expires_after_gw`, `squad.positions`), `phases_available` (which gold tables exist) | `config/team.yaml`, `config/rules.yaml`, data dir listing | now |
| `/freshness` | none | §3.3 object alone (for the badge refresh) | as §3.3 | now |
| `/runs/latest` | `gw` | run row for the GW | `gold.runs` | 2 |
| `/runs/{run_id}` | none | full run row (popover: all model versions, params version, inputs hash, n_sims, seed, silver built_at, git commit) | `gold.runs` | 2 |
| `/data/manifest` | none | silver `built_at`, per-table `{rows, sha256}`; latest bronze runs (`run_ts`, mode, complete, error count) | `_manifest.json`, bronze manifests | now |
| `/squad` | `gw` (default target) | my 15: slot, position, club, captain/vice now, now_cost, purchase_price, sell_price, status, chance, news, news_added, yellow_cards, next fixture; bank and value | `silver.my_squad`, `players`, `teams`, `fixtures`, `my_entry_gw` | now |
| `/players` | `q`, `position`, `club`, `max_price`, `status`, `owned`, `sort` (stored column), `order`, `gw`, `horizon`, `limit`, `offset` | candidate rows: silver fields + projection summary when present | `silver.players`, `teams`; `gold.sim_player` | now / 2 |
| `/players/search` | `q`, `limit` | id, web_name, club, position, price (Command combobox) | `silver.players`, `teams` | now |
| `/players/{id}` | `gw`, `horizon`, `run` | one player card (see §5.4) | silver + gold | now / 2 / 3 |
| `/fixtures` | `from_gw`, `n`, `team` | fixtures with H/A, FDR, kickoff, per-team fixture count per GW (`blank`/`double` labels) | `silver.fixtures`, `teams`, `gameweeks` | now |

`/squad` response sketch:
```json
"data": {
  "team_id": 312597, "picks_gw": 13, "bank": 39, "value": 1029,
  "players": [
    {"player_id": 1, "web_name": "Player A", "position": "MID", "club_id": 7, "club_short": "AAA",
     "slot": 1, "is_captain": false, "is_vice_captain": true,
     "now_cost": 64, "purchase_price": 57, "sell_price": 60,
     "status": "d", "chance_of_playing_next_round": 75, "news": "…", "news_added": "…",
     "yellow_cards": 4,
     "next_fixture": {"gw": 14, "fixture_id": 131, "opponent_id": 3, "opponent_short": "BBB",
                      "is_home": true, "fdr": 2, "kickoff_time": "…"}}
  ]
}
```

**Target GW and deadline state.** The API derives the target GW from `gameweeks.deadline_time` and the
server clock (first GW whose deadline is in the future), not from `is_next`, because `is_next` only
flips when a new bootstrap snapshot is ingested and silver can be hours old at the deadline.

## 5. Endpoints per page

Phase column: **now** = silver v1.1b today; **2 / 3 / 4 / 5** = the phase whose tables first fill the
field. Every gold-backed field also needs its table's contract sign-off (§7).

### 5.1 This week (`/`)

Blocks are separate calls so a failing card fails alone (spec §5.1 states).

| Path | Params | Response fields | Sources | Phase |
|---|---|---|---|---|
| `GET /squad` | `gw` | §4 | silver | now |
| `GET /plan/summary` | `gw`, `run`, `path` (default 1) | recommended counts (transfers, hits, FT used), captain id, chip call; plan and hold `{mean, p10, p50, p90}` for the XI; `delta_vs_hold_mean`; `beats_hold_pct`; `worse_than_hold_pct`; `captain_blank_pct` (team risk = P10 + worse-than-hold + captain blank %, Q1); `is_hold_best`; `ft_next_gw_if_hold` | `gold.sim_squad`, `gold.transfer_paths`, `gold.lineup`, `gold.chips`, `gold.ft_state`, `gold.captain_options` | hold distribution 2; plan, paths, chips, FT 3 |
| `GET /lineup` | `gw`, `run`, `plan_id` (default `path-1`; `hold` allowed) | 15 rows: player_id, slot (1–11 XI, 12–15 bench order), is_captain, is_vice, formation; per player `{mean, p10, p90, haul_pct, blank_pct}` for the GW; IN/OUT markers vs current squad | `gold.lineup`, `gold.sim_player`, `silver.my_squad` | 3 (lineup), 2 (player numbers) |
| `GET /transfer-paths` | `gw`, `run`, `filter` (default `default`), `limit` (≤ 5) | per path: `path_rank`, `plan_id`, moves per GW (out, in, sell price, buy price, free/hit), `n_hits`, `hit_cost`, `horizon_mean/p10/p90`, `delta_vs_hold_gw`, `delta_vs_hold_horizon`, `beats_hold_pct` | `gold.transfer_paths`, `gold.transfer_moves`, `gold.sim_squad` | 3 |
| `GET /captain-options` | `gw`, `run`, `scope=xi`, `limit=3` | compact rows (see §5.3) | `gold.captain_options` | 3 |
| `GET /chips` | `gw`, `run` | per chip: status (`available`, `used`, `expired`), used_gw, expires_after_gw, call for target GW (`play`/`save`), gain by GW `{gw, mean, p10, p90, is_recommended_gw}` | `gold.chips`; used chips also from `silver.my_entry_gw.chip`; expiry from `config/rules.yaml` | used + expiry now; gains, call, remaining 3 |
| `GET /drivers` | `run`, `subject_type` (`transfer`, `captain`, `xi`, `chip`, `player`), `subject_id` | ranked drivers: `driver_key`, `direction`, `contribution_pts`, `value`, `value_unit`, `context` | `gold.drivers` | 3 |
| `GET /flags` | `gw`, `run` | per squad player: status, chance, news, news_added, yellow_cards (now); ban risk (`cards_to_ban`, `ban_window_open`, `ban_prob_next`), price forecast (`direction`, `prob`); overall ownership (primary, Q6), then top-100 owned/captain % with the GW they come from (secondary; lags one week) | `silver.players`; `gold.card_risk`, `gold.price_forecast`, `gold.ownership` | now / 3 |
| `GET /ft-state` | `gw`, `run`, `plan_id` | `ft_available_now`, per GW `{ft_before, ft_used, hits, ft_after}`, `max_banked` | `gold.ft_state`; max from rules | 3 |
| `GET /plan/text` | `gw`, `run`, `path` | plain-text plan for "Copy plan as text", rendered by the same template code as the weekly report so the two never disagree | phase 3 report templates over gold | 3 (Q10: the only action, confirmed) |
| `GET /logged` | `gw` | post-deadline view: logged prediction rows for the GW, `logged_at`, the picks actually made (`silver.my_squad` once picks for that GW are ingested), live points during the GW per player (`live_minutes`, `live_total_points`, `live_bonus`, `live_bronze_run_ts`; Q9) and for the XI, actual points (`silver.player_gw.total_points`), `graded` flag | `gold.predictions`, `silver.my_squad`, `silver.event_live` (§7.6), `silver.player_gw`, `gold.scorecard` | 4; live fields need `silver.event_live` (Q9) |

### 5.2 Transfer sandbox (`/sandbox`)

| Path | Params | Response fields | Sources | Phase |
|---|---|---|---|---|
| `GET /squad` | `gw` | §4 (incl. purchase and sell prices, bank) | silver | now |
| `GET /players` | `position` (locked to the sold player), `max_price` (tenths; the UI passes the budget figure the API returned, never its own sum), `club`, `sort` (`mean`, `price`, `haul_pct`, `blank_pct`, `web_name`), `order`, `gw`, `horizon` (`1` or `horizon_gws`), `run`, `limit` | rows: silver fields (name, club, position, now_cost, status, chance, season xG/xA/minutes) + `{mean, p10, p90, haul_pct, blank_pct}` for the GW or horizon | `silver.players`, `gold.sim_player` | now / 2 |
| `GET /players/{id}/distribution` | `gw_from`, `gw_to`, `run`, `basis` (`player`, `captain`) | histogram bins `{lo, hi, count}`, `n_sims`, `mean`, `p10`, `p90`, thresholds | `gold.sim_hist`, `gold.sim_player`, `gold.runs` | 2 |
| `GET /plan/hold` | `gw_from`, `gw_to`, `run` | hold XI `{mean, p10, p50, p90}`, histogram, auto XI and captain | `gold.sim_squad` (`plan_id='hold'`), `gold.sim_hist`, `gold.lineup` | 2 (numbers) / 3 (XI) |
| `POST /what-if` | body §6 | §6 | `fpl_intel.optimise.whatif.evaluate()` | logic 3, endpoint 5 |
| `GET /ft-state` | `gw`, `run` | §5.1 | `gold.ft_state` | 3 |
| `GET /drivers` | `subject_type=player`, `subject_id` | §5.1 | `gold.drivers` | 3 |

The "Max price" filter needs a stored budget: the what-if response returns `budget_for_slot` (bank +
sell price of the player being sold) computed by the pipeline function, so the UI never adds money.
Before a trial move exists, `/squad` returns `sell_price` and `bank` and the API returns
`max_affordable` per squad player (bank + that player's sell price). That sum is the one money
operation the API would do outside the what-if function; **proposal: move it into the what-if module
as a helper (`budget_for_slot`) and call it from the API**, so the API still computes nothing itself.

### 5.3 Captain picker (`/captain`)

| Path | Params | Response fields | Sources | Phase |
|---|---|---|---|---|
| `GET /captain-options` | `gw`, `run`, `scope` (`xi`, `squad`, `targets`), `position` | rows: player_id, fixture(s) with H/A and FDR, status; captain-points `{mean, p10, p50, p90, haul_pct, blank_pct}`; `rank_safe`, `rank_balanced`, `rank_bold` (ties share a rank); `recommended_for` (list of appetites); overall ownership (primary, Q6); top-100 owned/captain % with its GW (secondary); set-piece orders; thresholds `{haul_min, blank_max, basis}` (`basis = "player"`: haul/blank on the player's own score, Q2) | `gold.captain_options`, `gold.ownership`, `silver.players`, `silver.fixtures`, `gold.runs` | silver rows now; numbers and ranks 3 (sims 2) |
| `GET /captain-options/{player_id}` | `gw`, `run` | detail: captain-points histogram, drivers, `vice_suggestion` (player_id + numbers), `tc_value {mean, p10, p90}`, `tc_available` | `gold.sim_hist` (`basis=captain`), `gold.drivers`, `gold.lineup.is_vice`, `gold.chips` | 3 |
| `GET /meta` | none | default appetite (`risk_appetite`) | `config/team.yaml` | now |

One call returns all three rank columns, so the appetite toggle re-orders rows on the client by a
stored rank (allowed: sorting stored values) and the FLIP animation needs no network round trip. When
`availability = no_projection_yet`, rows come back ordered by slot, with no numbers and no
`recommended_for`, and the UI disables the toggle (spec §5.3).

### 5.4 Player compare (`/compare?ids=a,b,c,d`)

The page calls one endpoint per column so a failing player fails only in its column (spec §5.4).

| Path | Params | Response fields | Sources | Phase |
|---|---|---|---|---|
| `GET /players/search` | `q`, `limit` | §4 | silver | now |
| `GET /players/{id}` | `gw`, `horizon` (`1` or `horizon_gws`), `run` | header (name, club, position, price, status, news); `sell_price` if owned; season totals (minutes, starts, goals, assists, xG, xA, xGI, bonus, defensive_contribution); last 6 finished matches `{gw, minutes, total_points}`; set-piece orders; next 6 fixtures `{gw, opponent, is_home, fdr}`; price history `{snapshot_date, now_cost}`; overall ownership | `silver.players`, `teams`, `my_squad`, `player_gw` (`fixture_finished = true`), `fixtures`, `prices_daily` | now |
| (same response, gold part) | | projection per GW and horizon `{mean, p10, p90, haul_pct, blank_pct}`; histogram; `xmins`, `p60`, `xg_per90`, `xa_per90`; fixture team rates `{goals_for, goals_against, cs_prob}` | `gold.sim_player`, `gold.sim_hist`, `gold.projections`, `gold.fixture_rates` | 2 |
| (same response, gold part) | | price forecast; top-100 owned/captain %; top 3 drivers | `gold.price_forecast`, `gold.ownership`, `gold.drivers` | 3 |

"▲ highest / ▼ lowest" markers: the UI marks the best stored value across the open columns by sorting
(allowed by spec principle 4). Ties mark every tied column.

### 5.5 Plan ahead (`/plan`)

| Path | Params | Response fields | Sources | Phase |
|---|---|---|---|---|
| `GET /plan/horizon` | `from_gw` (default target), `n` (default `horizon_gws`) | GWs with deadline, `n_fixtures`, locked flag; chip expiry GW | `silver.gameweeks`, `config/rules.yaml`, `config/team.yaml` | now |
| `GET /fixtures/squad-grid` | `from_gw`, `n`, `run` | rows = 15 squad players (by position); cells per GW: list of fixtures `{opponent, is_home, fdr}` (0 = blank, 2 = double); phase 2 adds `{mean, p10, p90}` per player-GW; phase 3 adds `ban_risk` marker | `silver.my_squad`, `fixtures`, `teams`; `gold.sim_player`; `gold.card_risk` | now / 2 / 3 |
| `GET /chips` | `gw`, `run` | §5.1, gains for every GW in the horizon | `gold.chips`, `silver.my_entry_gw` | now (used, expiry) / 3 |
| `GET /ft-state` | `gw`, `run`, `plan_id` | §5.1 | `gold.ft_state` | 3 |
| `GET /transfer-paths` | `gw`, `run`, `filter` (`default`, `no_hits`, `max_moves_1`, `max_moves_2`; the fixed set the planner precomputes, Q-N8), `limit=5` | §5.1 | `gold.transfer_paths`, `gold.transfer_moves` | 3 |

The "Allow hits / Max moves" filters select a **precomputed** `filter_key`; the API never re-runs the
planner. The owner chose a fixed set of precomputed filter variants (Q-N8), so there is no second
computing endpoint.

### 5.6 Model trust (`/trust`)

| Path | Params | Response fields | Sources | Phase |
|---|---|---|---|---|
| `GET /data/manifest` | none | silver built_at, table rows and hashes, recent bronze runs | `_manifest.json`, bronze manifests | now |
| `GET /trust/summary` | `run` | champion version, params version, last run provenance, `graded_gws`, `enough_evidence` (≥ 6), `verdict_code` (a fixed code the UI maps to a sentence; null below 6 GWs) | `gold.model_versions`, `gold.runs`, `gold.scorecard` | 2 (run) / 4 |
| `GET /trust/error-by-gw` | `metric` (`points`, `minutes`, `goals`), `include_challengers` | per GW and model version: `mae`, `ci_lo`, `ci_hi`, `n` | `gold.scorecard` | 4 |
| `GET /trust/calibration` | `event` (`cs`, `p60`, `goal_involvement`, `haul`), `model_version`, `gw_from`, `gw_to` | bins `{pred_mean, obs_rate, n}`, `brier` | `gold.calibration` | 4 |
| `GET /trust/scorecard` | `gw_from`, `gw_to` | MAE by component × position, `n`, `trend` (stored) | `gold.scorecard` | 4 |
| `GET /trust/decisions` | `gw_from`, `gw_to` | per GW: recommended, alternatives, what you did, points of each | `gold.decisions` | 4 |
| `GET /trust/challengers` | `status` | per challenger: metric diffs, 90 % paired-bootstrap CI, n GWs, verdict, PR link | `gold.backtests` | 4 |
| `GET /trust/versions` | `limit=5` | last 5 versions, champion flag, rollback events and reason | `gold.model_versions` | 4 |
| `GET /trust/ensemble-weights` | `run` | weights by source | `gold.ensemble_weights` | 5 |

## 6. The what-if evaluation (the only computing endpoint)

**Rule:** the endpoint is a thin adapter. It validates the request shape, calls one pipeline function
and serialises the result. It does not check FPL rules, run the simulator or pick a lineup itself.

**Single code path (requirement on phase 3).** Today `/fpl-what-if` is a prompt that describes steps.
Phase 3 must implement those steps as code, for example `fpl_intel.optimise.whatif.evaluate(request) ->
WhatIfResult` with a CLI (`uv run python -m fpl_intel.optimise.whatif …`), and the slash command must
call that CLI. The API imports the same function. The phase 3 task file and contract must say this, so
there is one implementation of rule checks, hit cost, auto XI and common-random-number simulation.

Request (`POST /api/v1/what-if`, JSON):
```json
{
  "gw": 14,
  "gw_to": 14,
  "moves": [{"out": 1, "in": 2}],
  "captain": null,
  "run": null,
  "mode": "fast"
}
```
- `gw_to` = `gw` for "This GW", `gw + horizon_gws − 1` for "6 GWs".
- `captain` null = the function picks the best captain for the trial squad.
- `run` null = latest complete run for `gw` (its projections are the inputs).
- `mode`: `fast` (default, the approximate evaluation on every try) or `full` (`n_sims` from config,
  sent by the "Run full simulation" button). Decided by the owner (Q3). The approximation method is a
  phase 3 design choice (quant-researcher) and is reported in provenance.

Response `data`:
| Field | Meaning |
|---|---|
| `evaluation_id` | hash of the request + run_id + seed (same request → same answer) |
| `valid` | false if any rule fails; then the numeric fields are null |
| `rule_checks[]` | `{code, ok, detail}` for budget with sell prices, max per club, squad shape, FT and hit cost, bank after (codes map to fixed UI sentences) |
| `hit_cost`, `ft_used`, `ft_left`, `bank_after`, `budget_for_slot` | from the function; rules from `config/rules.yaml` |
| `plan` / `hold` | `{mean, p10, p50, p90, hist: [{lo, hi, count}]}` for the XI over `gw..gw_to` |
| `delta_vs_hold_mean`, `net_after_hits_mean`, `beats_hold_pct`, `worse_than_hold_pct` | from the function (common random numbers: same seed for plan and hold) |
| `captain_blank_pct` | the trial captain's blank % on the player's own score (team risk, Q1; basis Q2) |
| `mode` | `fast` or `full`, echoed so the UI labels the numbers "Approximate" or "Full simulation" |
| `lineup` | auto XI, bench order, captain, vice for the trial squad |
| `provenance` (envelope) | the run whose projections were used + `whatif_version`, `mode`, `n_sims`, `seed` |

Behaviour:
- Writes nothing; results are not logged to `gold.predictions` (only pipeline runs are logged).
- One evaluation at a time per process; a newer request from the same client supersedes the older
  one (the UI aborts the older fetch; spec §5.2 "latest request wins").
- Latency target from the spec: < 1 s for a one-GW evaluation in `fast` mode; the phase 3 function
  must be measured against it. `full` mode may take seconds (Q3).
- Before phase 3: returns `availability = no_projection_yet` with `missing: [{"table":
  "optimise.whatif", "phase": 3}]`.

## 7. Proposed gold tables (draft schemas)

> **Proposed: needs quant-researcher/backend sign-off.** Names, columns and keys below are drafts
> derived from spec §5–6 so the API can be planned. The owning phase's contract
> (`docs/contracts/gold-*.md`) fixes them; until then nothing builds to them.

### 7.0 Rules shared by every proposed table
- Every gold table carries `run_id Utf8`, `model_version Utf8` (of the producing module) and
  `inputs_hash Utf8` (CLAUDE.md medallion rule); `gold.runs` holds the full set per run.
- Money `Int32` tenths of £m; probabilities `Float64` in [0, 1]; points `Float64`; timestamps
  `Datetime("us","UTC")`; ids `Int32`.
- **Storage (approved by the owner, Q-N6):** run-scoped tables accumulate one partition per run
  (`data/gold/{table}/run_id={run_id}/part.parquet`) so past runs stay readable (provenance links,
  post-deadline view, trust page). Each partition is still reproducible from bronze as of its
  `silver_bootstrap_run_ts`. `gold.predictions` is append-only by definition (phase 4).
- Distributions: summary columns in the table; histogram bins in `gold.sim_hist` (one place, so axes
  and bins are data-driven; spec gap 9).

### 7.1 `gold.runs` — PK `run_id` — producer: run orchestration (backend) — **phase 2**
| column | dtype | note |
|---|---|---|
| run_id | Utf8 | unique; format decided by backend |
| target_gw | Int32 | |
| gw_from, gw_to | Int32 | projection horizon |
| status | Utf8 | `running`, `complete`, `failed` |
| created_at | Datetime UTC | |
| model_versions | Utf8 (JSON object module → version) | `team_strength`, `player_points`, `sim`; later `lineup`, `transfers`, `chips`, `analysis`, `ml`, `ensemble` |
| model_role | Utf8 | `champion` or `challenger` |
| params_version | Utf8 | `config/params.yaml: version` |
| rules_season | Utf8 | `config/rules.yaml: season` |
| inputs_hash | Utf8 | sha256 over silver fingerprints + params + rules + team config |
| silver_built_at | Datetime UTC | from `_manifest.json` |
| silver_bootstrap_run_ts | Utf8 | bronze run of the bootstrap silver used |
| n_sims | Int32 | |
| seed | Int64 | |
| haul_min_pts, blank_max_pts | Int32 | thresholds used by this run (spec gap 9) |
| captain_threshold_basis | Utf8 | `player` (owner decision Q2: captain haul/blank on the player's own score); kept as a column so a later change is visible in provenance |
| git_commit | Utf8 nullable | code version |
| logged_at | Datetime UTC nullable | when written to `gold.predictions` (phase 4) |

### 7.2 Phase 2 (quant-researcher: models, sim)
**`gold.projections`** — PK `(run_id, player_id, fixture_id)`. Defined by the phase 2 contract; the
API needs at least: `gw Int32`, `xmins Float64`, `p60 Float64`, `p1_59 Float64`, `xg_per90 Float64`,
`xa_per90 Float64`, `xpts Float64`, plus the per-component expected points the phase 2 gate grades.

**`gold.fixture_rates`** — PK `(run_id, fixture_id, team_id)`: `gw Int32`, `is_home Boolean`,
`goals_for_rate Float64`, `goals_against_rate Float64`, `cs_prob Float64`.

**`gold.sim_player`** — PK `(run_id, player_id, gw_from, gw_to)` (single GW rows have
`gw_from = gw_to`; one horizon row `gw_from..gw_to`):
`mean, p10, p50, p90 Float64`, `haul_pct, blank_pct Float64`, `p_appear Float64`, `n_sims Int32`.

**`gold.sim_hist`** — PK `(run_id, subject_type, subject_id, basis, gw_from, gw_to, bin)`:
`subject_type Utf8` (`player`, `squad`), `subject_id Utf8` (player id or plan_id), `basis Utf8`
(`player`, `captain`, `tc`, `xi`), `bin Int32`, `lo Float64`, `hi Float64`, `count Int32`.

**`gold.sim_squad`** — PK `(run_id, plan_id, gw_from, gw_to)`: `plan_id Utf8` (`hold`, `path-1`..`path-5`
per filter, see `transfer_paths`), `xi_mean, p10, p50, p90 Float64`, `delta_vs_hold_mean Float64`,
`beats_hold_pct Float64`, `worse_than_hold_pct Float64`, `hit_cost Int32`, `net_after_hits_mean
Float64`. Phase 2 fills `hold`; phase 3 fills the paths (common random numbers with hold).

### 7.3 Phase 3 (quant-researcher: optimisers; backend-engineer: analysis)
**`gold.lineup`** — PK `(run_id, plan_id, gw, player_id)`: `slot Int32` (1–11 XI, 12–15 bench order),
`is_captain Boolean`, `is_vice Boolean`, `formation Utf8` (e.g. `3-4-3`).

**`gold.transfer_paths`** — PK `(run_id, filter_key, path_rank)`: `plan_id Utf8`, `filter_key Utf8`
(`default`, `no_hits`, `max_moves_1`, …), `gw_from, gw_to Int32`, `n_moves Int32`, `n_hits Int32`,
`hit_cost Int32`, `horizon_mean, p10, p90 Float64`, `delta_vs_hold_gw Float64`,
`delta_vs_hold_horizon Float64`, `beats_hold_pct Float64`, `is_hold Boolean` (a "hold" path can rank).

**`gold.transfer_moves`** — PK `(run_id, plan_id, gw, move_index)`: `player_out Int32`, `player_in
Int32`, `sell_price_out Int32`, `price_in Int32`, `is_free Boolean`, `bank_after Int32`.

**`gold.ft_state`** — PK `(run_id, plan_id, gw)`: `ft_before Int32`, `ft_used Int32`, `hits Int32`,
`ft_after Int32`, `max_banked Int32` (copied from rules), `source Utf8` (`derived` from entry history
and `config/rules.yaml`, or `config` when the override is set; Q-N2).
The row for `plan_id = 'now'` is the current state (spec gap 3).

**`gold.captain_options`** — PK `(run_id, gw, player_id)`: `in_xi, in_squad, is_target Boolean`,
`mean, p10, p50, p90 Float64` (captain points, doubled by the model), `haul_pct, blank_pct Float64`
(on the player's own score, Q2), `rank_safe, rank_balanced, rank_bold Int32` (ties share a rank),
`recommended_safe, recommended_balanced, recommended_bold Boolean`, `is_vice_suggestion Boolean`,
`tc_mean, tc_p10, tc_p90 Float64` (tripled distribution, spec gap 10).

**`gold.chips`** — PK `(run_id, chip, gw)`: `chip Utf8` (`freehit`, `wildcard`, `bboost`, `3xc`),
`chip_set Int32` (1 = first half, 2 = second), `status Utf8` (`available`, `used`, `expired`),
`used_gw Int32 nullable`, `expires_after_gw Int32`, `gain_mean, gain_p10, gain_p90 Float64`,
`is_recommended_gw Boolean`, `call_this_gw Utf8` (`play`, `save`; only on the target GW row).

**`gold.drivers`** — PK `(run_id, subject_type, subject_id, driver_key)` (spec gap 1; Q4: approved for
v2 by the owner, table design still needs quant-researcher sign-off):
`subject_type Utf8` (`transfer`, `captain`, `xi`, `chip`, `player`), `subject_id Utf8`, `gw Int32`,
`driver_key Utf8` (`fixture`, `minutes`, `xg`, `xa`, `set_pieces`, `price`, `ownership`,
`availability`, `cards`, `bonus`, `dc`), `direction Int8` (+1 / −1), `contribution_pts Float64`,
`value Float64`, `value_unit Utf8`, `context_id Int32 nullable` (e.g. opponent team), `rank Int32`.
The UI renders one fixed sentence template per `driver_key`; nothing writes free text.

**`gold.ownership`** — PK `(run_id, gw, player_id)` — producer `analysis/template.py`:
`n_entries Int32`, `top100_owned_pct Float64`, `top100_captain_pct Float64`, `top100_eo_pct Float64`
(effective ownership), `top100_bronze_run_ts Utf8`.

**`gold.card_risk`** — PK `(run_id, player_id)` — producer `analysis/cards.py`: `yellow_cards Int32`,
`threshold Int32`, `club_games_played Int32`, `ban_window_open Boolean`, `cards_to_ban Int32`,
`ban_prob_next Float64`, `ban_prob_horizon Float64`.

**`gold.price_forecast`** — PK `(run_id, player_id, snapshot_date)` — producer `analysis/prices.py`:
`direction Utf8` (`rise`, `fall`, `none`), `prob Float64`.

### 7.4 Phase 4 (quant-researcher, backend-engineer)
- **`gold.predictions`**: defined by the phase 4 contract (logged before the deadline; the grading
  source). The API reads it for the post-deadline view.
- **`gold.scorecard`** — PK `(model_version, gw, component, position)`: `mae Float64`, `ci_lo, ci_hi
  Float64`, `n Int32`, `trend Utf8` (stored, not computed by the API).
- **`gold.calibration`** — PK `(model_version, event, gw_to, bin)`: `gw_from Int32`, `pred_mean
  Float64`, `obs_rate Float64`, `n Int32`, `brier Float64` (per event, repeated per bin or a separate
  summary row).
- **`gold.decisions`** — PK `(gw, decision_type, option)`: `option Utf8` (`recommended`,
  `alternative_n`, `actual`), `points Float64`, `run_id Utf8`.
- **`gold.backtests`** — PK `(challenger_id, metric)`: `champion_version, challenger_version Utf8`,
  `diff Float64`, `ci_lo, ci_hi Float64`, `n_gws Int32`, `verdict Utf8` (`wins`, `loses`,
  `inconclusive`), `pr_url Utf8 nullable`.
- **`gold.model_versions`** — PK `version`: `created_at`, `is_champion Boolean`, `event Utf8`
  (`promoted`, `rolled_back`, `retired`), `reason Utf8 nullable`, `backtest_id Utf8 nullable`.
- **`verdict_code`** for the trust summary comes from grading (phase 4), never from the API.

### 7.5 Phase 5
- **`gold.ensemble_weights`** — PK `(run_id, source)`: `weight Float64`, `window_gws Int32`.

### 7.6 Silver addition (required: the owner answered Q9 "yes")
- **`silver.event_live`** — PK `(gw, player_id)` from bronze `event-live/{gw}.json`: `minutes`,
  `total_points`, `bonus`, `bps`, `bronze_run_ts`. Silver contract amendment (backend-engineer);
  scheduled by the tech lead so it lands before the v2 `/logged` view.

## 8. Staging

### 8.1 What each page can show, by data available
| Page | Silver only ("no projection yet") | + phase 2 | + phase 3 | + phase 4 | + phase 5 |
|---|---|---|---|---|---|
| This week | squad by slot, next fixtures, status flags, news, yellow cards, bank, sell prices, chips used + expiry; PhaseNotice instead of summary | player mean/range on pitch tokens; hold XI distribution | full plan: transfers, XI/bench, captain, chip call, FT state, drivers, card risk, price forecast, top-100 ownership, copy as text | post-deadline "logged before the deadline", graded badge | ensemble provenance |
| Transfer sandbox | squad + finder on silver fields; Plan vs hold = PhaseNotice | candidate means/ranges, hold distribution | what-if logic exists (endpoint lands with the v2 API) | | |
| Captain picker | XI by slot with fixture, status, season xG/xA, set pieces; toggle disabled | (player distributions only; no ranks, no "recommended") | ranks per appetite, captain distributions, TC value, vice, drivers, top-100 captaincy | post-deadline logged captain | |
| Player compare | header, season stats, last 6 minutes, set pieces, fixtures, price history, overall ownership | projections, per-90, P(60+), fixture rates, small multiples | price forecast, top-100, drivers | | |
| Plan ahead | horizon, fixture grid (blank/double), chips used + expiry | per-cell mean/range | chip gains + recommended GW, FT bank, top 5 paths with filters, ban-risk markers | | |
| Model trust | PhaseNotice + data freshness card (manifest, bronze runs) | run metadata card | | error, calibration, scorecard, decisions, challengers, versions | ensemble weights |

### 8.2 Plan of record
The build happens in **phase 5**, when phases 2–4 have landed, so every page ships with full data at
the phase 5 gate. The silver-only modes are still built and tested, because they are the shared
"no projection yet" state the app shows every week between `make build` and the next run for a new GW
(spec §4). Order inside phase 5: §14.

### 8.3 Early-slice options (decided: Option 0, no early build; owner, Q12 and Q-N1, 2026-12-03)
| | Option 0: wait for phase 5 (plan of record) | Option A: early silver-only "This week" | Option B: early API only |
|---|---|---|---|
| Scope | nothing now | API: `/header`, `/meta`, `/freshness`, `/squad`, `/flags` (silver part), `/fixtures`, `/data/manifest`; web: app shell, header (deadline, freshness, provenance placeholder), This week in "no projection yet" mode, tokens, contract-test harness | the same API endpoints and tests, no Next.js |
| When | phase 5 | after the phase 1 gate, alongside phase 2 | after the phase 1 gate |
| Cost | none now | Node toolchain, settings and agent changes now (Q-N3, Q-N4); frontend-engineer time that phase 3 needs for the report and Streamlit; risk of rework when gold contracts land | backend-engineer time during phase 2; small |
| Benefit | full focus on phases 2–4 before the GW19 chip deadline | proves the API ↔ UI contract tests, token pipeline, shell, freshness rule and shared states early; a nicer week view (overlaps Streamlit "My squad") | proves the envelope, freshness rule and offline fixtures early; no new toolchain |
| Risk to GW19 | none | medium (parallel track) | low |

Tech-lead view: Option 0 protects the GW19 goal. **Owner decision (2026-12-03): Option 0.** The table
is kept as the record of what was considered.

## 9. Repo layout (proposed)

```
src/fpl_intel/api/            # FastAPI package (backend-engineer)
  __init__.py
  __main__.py                 # uvicorn on 127.0.0.1:<port from config>; `make api`
  main.py                     # create_app(): routers, error handler, no CORS
  envelope.py                 # Envelope, Provenance, Freshness, Availability, ErrorBody (pydantic)
  freshness.py                # §3.3, reads _manifest.json + ingest.bronze.latest_file/list_runs
  db.py                       # per-request in-memory DuckDB over Parquet; closes on exit
  readers/silver.py           # typed queries over data/silver/*.parquet
  readers/gold.py             # typed queries over data/gold/**; run selection (§3.1)
  routers/                    # header.py, meta.py, squad.py, players.py, fixtures.py, plan.py,
                              # captain.py, chips.py, drivers.py, trust.py, whatif.py
  schemas/                    # response models per endpoint = the API contract
  openapi_export.py           # writes web/src/lib/api/openapi.json (`make api-schema`)
tests/api/                    # mirrors the package; golden responses under tests/fixtures/api/
web/                          # Next.js app (frontend-engineer); `app/` stays the Streamlit v1 app
  package.json, pnpm-lock.yaml, next.config.ts, tsconfig.json, postcss.config.mjs, tailwind.config.ts
  components.json             # shadcn/ui config
  src/app/                    # App Router: layout.tsx, page.tsx (This week), sandbox/, captain/,
                              # compare/, plan/, trust/
  src/components/ui/          # shadcn/ui primitives (copied in, restyled per spec §11)
  src/components/fpl/         # custom components from spec §9 (Pitch, RangeBar, DistributionChart…)
  src/lib/api/                # client.ts, openapi.json (snapshot), schema.d.ts (generated types)
  src/lib/copy/               # fixed sentence templates: driver_key, stale reason codes, rule codes
  src/styles/tokens.css       # verbatim copy of docs/design/tokens/tokens.css (§10)
  src/styles/tailwind.tokens.ts  # verbatim copy of docs/design/tokens/tailwind.tokens.ts
  src/styles/globals.css
  tests/                      # vitest + Testing Library + axe; fixtures read from ../tests/fixtures/api
  e2e/                        # optional Playwright, offline, API mocked from the same fixtures
docs/contracts/api.md         # written by tech-lead before any API code
```

Why `src/fpl_intel/api/` rather than a top-level `api/`: the what-if endpoint imports pipeline code,
freshness uses `fpl_intel.ingest.bronze` and `fpl_intel.paths`, and one `pyproject.toml`, one `uv`
environment and `tests/` mirroring the package keep `make test` and `make lint` as they are. The Next.js
app goes in `web/` because `app/` is the Streamlit v1 dashboard and Next.js has its own `src/app/`.

New Make targets (proposed): `make api` (FastAPI), `make web` (Next.js dev server), `make app-v2` (both),
`make api-schema` (regenerate OpenAPI + TS types), `make web-test`, `make web-lint` (Q-N5: `make test`
stays Python-only; QA and the gate require `make web-test` and `make web-lint` on web branches).
Node.js LTS with pnpm, installed only when the phase 5 web build starts (Q-N3). Dependencies are
added in the phase that builds them: `fastapi` and `uvicorn` (Python, with `uv add`), and in `web/`
Next.js, React, Tailwind, shadcn/ui's Radix dependencies, `motion`, and dev tools (`openapi-typescript`,
`vitest`, Testing Library, `axe-core`). No analytics, no remote fonts, no CDN.

## 10. Design tokens into the app

- `docs/design/tokens/` stays the **design source of truth** (the gallery loads it from disk). The app
  holds **verbatim copies** in `web/src/styles/`. A web test asserts byte equality with the docs copies,
  so the two cannot drift; a change goes to `docs/design/tokens/` first (motion-designer), then is
  copied in the same commit.
- A second web test parses `tokens.css` and `tailwind.tokens.ts` and asserts every value matches (spec
  §11).
- `globals.css` imports `tokens.css` (runtime CSS variables, including the reduced-motion overrides).
- Tailwind: use the spec's v4 route that keeps both files verbatim, `@config "../tailwind.config.ts"`
  where the config spreads `themeExtension` and registers `motionPlugin` from `tailwind.tokens.ts`
  (spec §11 lists this as an alternative). If Tailwind v3 is chosen instead, the same config works
  under `theme.extend`. The frontend-engineer confirms the version at build time.
- shadcn/ui CSS variables are set from tokens in `globals.css` exactly as spec §11 lists; `Card` gets
  `.nm-raised`; `Input` and `Select` triggers get `.nm-well .nm-control`.
- Motion: `<MotionConfig reducedMotion="user">` at the root plus the in-app preference; components use
  `motion.transition.*` from `tailwind.tokens.ts`, never literal durations (spec §7.4).
- Fonts: the family motion-designer picks in D2 (spec Q11), bundled locally in `web/` (font files
  committed, loaded with `next/font/local` or `@font-face`); never `next/font/google` or a CDN.
- Themes: dark (D1) and light (D2, spec Q8). D2 adds the light token set to `docs/design/tokens/`;
  the copies and sync tests above cover both.

## 11. Testing

All tests run offline and are seeded.

**API (pytest, in `make test`)**
1. **Fixture data.** Build silver from the recorded GW13 fixtures into a temp `FPL_DATA_DIR`
   (the T6 end-to-end pattern: `bronze_from_fixtures` → `build_silver()`). Gold fixtures are small,
   **synthetic** Parquet tables written by test helpers under the proposed schemas, with obviously
   fictional values; they are replaced by real phase 2–4 outputs as those land.
2. **States.** For each endpoint: `ok`, `empty` (no squad), `no_projection_yet` (no gold), `stale`
   (a newer bronze bootstrap run added after the build), post-deadline (injected clock), and error.
   The clock is injectable (`now` dependency), like the ingest's `now`.
3. **Golden responses.** Each endpoint × state writes its JSON to
   `tests/fixtures/api/{endpoint}__{state}.json` only when run with an explicit regenerate flag; the
   normal test asserts equality. These files are the bridge to the UI tests.
4. **Envelope invariants.** Every response with recommendation or projection fields has non-null
   `provenance` with `run_id`, `model_versions` and `inputs_hash`; every gold read in one response
   uses one `run_id`.
5. **Read-only.** A route-inventory test: only `GET` routes plus exactly one `POST /api/v1/what-if`.
   A test hits every route and asserts the data directory tree (paths, sizes, hashes) is unchanged.
   Network is blocked in API tests (no `httpx`/socket use; the API never imports the ingest client).
6. **What-if adapter.** With the pipeline function mocked, the endpoint passes the request through and
   serialises the result unchanged; one integration test (`slow`) calls the real phase 3 function on
   fixtures and checks the CLI (slash-command path) and the API give the same result for the same
   request.
7. **Freshness.** Unit tests for each reason code, including the aborted gw-`00` run (ignored) and a
   run without a manifest (ignored).

**Contract between API and UI**
1. Pydantic response models are the contract; `docs/contracts/api.md` documents them.
2. `make api-schema` exports OpenAPI to `web/src/lib/api/openapi.json` and generates
   `schema.d.ts` with `openapi-typescript`. A pytest test fails if the committed `openapi.json`
   differs from `app.openapi()`; a web test fails if `schema.d.ts` is stale; `tsc --noEmit` fails if
   the UI reads a field the API no longer has.
3. UI tests load the **same golden JSON files** from `tests/fixtures/api/` (through a fetch mock), so
   the API and UI are tested against identical bytes in every state.

**UI (vitest, in `make web-test`; required by QA and the gate on web branches, Q-N5)**
- Component tests for every component state in spec §9 (the gallery is the visual reference), with
  `axe-core` checks; reduced-motion tests (final values at once, "was → now" text present).
- Page tests per state from the golden fixtures: no recommendation styling or "Recommended" text
  when `availability = no_projection_yet`; provenance chip present on every recommendation block.
- **Copy guard:** a test scans `web/src` strings for the spec §10 "Never use" list ("Apply",
  "Confirm transfer", "Make transfer", "Submit", "Save to FPL", "Sync", "Send to FPL", "Execute",
  "Guaranteed", "Will score", "Lock", "Transfer complete").
- **No-maths review rule:** QA checks every UI diff for arithmetic on API numbers beyond spec
  principle 4's allowed list (formatting, rounding, countdown, rank-change marker, animation frames).
- Optional `e2e/` Playwright suite (marked slow, `make web-e2e`), offline, API mocked from the golden
  fixtures; not part of the default run because it downloads browsers.

## 12. Coexistence with the Streamlit v1 app

- Streamlit v1 (`app/`, `make app`, port 8501) remains the dashboard of record through phases 3–4, as
  `docs/PLAN.md` says. Phase 3 extends it; v2 does not replace it until the owner says so.
- v2 runs on its own ports (API and web, both 127.0.0.1) via new targets; `make app` keeps meaning
  Streamlit until v2 reaches parity, then Streamlit is retired (owner, Q-N9).
- `src/fpl_intel/report/data_access.py` stays the Streamlit read layer. The API does **not** use its
  recorded-fixture fallback: with no silver, the API returns `empty` with "Run `make ingest` and
  `make build`", because v2 must show only stored data. Tests reach the fixtures by building silver
  from them (§11), not through a fallback.
- Shared logic stays in the pipeline (`optimise/`, `analysis/`, `report/templates`), never in either
  UI: the Markdown report, Streamlit and the API's `/plan/text` render the same stored numbers.
- Retiring Streamlit (removing the dependency and `app/`) happens once v2 reaches parity (owner,
  Q-N9); the parity check is part of the phase 5 task file.

## 13. Guardrails

- **No FPL login, no account actions.** The API has no outbound network access at all: it reads local
  files only. It has no route that could proxy to the FPL API. No credentials, cookies or `.env`.
- **Read-only.** All routes are `GET` except `POST /what-if`, which computes in memory and writes
  nothing (§11 tests enforce both).
- **Recommend-only wording.** Spec §10 applies to every string, including API reason codes and
  sentence templates: "Recommended", "Try in sandbox", "Trial plan", "Copy plan as text", "You make
  these changes in the FPL app." Never "Apply", "Submit", "Sync", "Make transfer". The copy guard
  test enforces it.
- **Local only.** Both servers bind to `127.0.0.1` (owner decision, Q-N7). No deployment, no tunnel,
  no auth layer, no LAN or phone access.
- **No telemetry.** `NEXT_TELEMETRY_DISABLED=1` in the web scripts; no analytics packages; no remote
  fonts or CDNs (the same standard QA applied to Streamlit's `gatherUsageStats`).
- **Numbers come from stored data.** The API serves gold/silver; the UI formats. No number in the app
  comes from an LLM, a literal or client arithmetic.
- **Provenance or nothing.** A recommendation without `run_id`, model versions and inputs hash is not
  served.
- **No secrets in git, no data in git.** Golden fixtures are built from the already-scrubbed recorded
  fixtures and synthetic gold values.

## 14. Build outline for phase 5 (indicative, not a task file)

Written properly as `docs/tasks/phase-5-v2.md` when the owner opens the build.

| # | Task | Owner | Depends on |
|---|---|---|---|
| D2 | Light token set and bundled font family (spec Q8, Q11); design task, before V3 | motion-designer | D1 |
| V0 | `docs/contracts/api.md` and gold contract sign-off (§7) | tech-lead, quant-researcher, backend-engineer | phases 2–4 contracts |
| V1 | API skeleton: envelope, errors, db, freshness, `/header`, `/meta`, `/freshness`, `/data/manifest`, route-inventory and read-only tests | backend-engineer | V0 |
| V2 | Silver endpoints: `/squad`, `/players`, `/players/search`, `/players/{id}` (silver part), `/fixtures`, `/fixtures/squad-grid`, `/plan/horizon`, golden fixtures | backend-engineer | V1 |
| V3 | Web scaffold: Next.js, Tailwind, shadcn, Motion, tokens copy (dark + light) + sync tests, bundled fonts, app shell, header, shared states, contract-test harness | frontend-engineer | V1 (schema export), D2 |
| V4 | Gold endpoints: runs, plan, lineup, transfer paths, captain, chips, drivers, flags, ft-state, plan/text | backend-engineer | V2, phase 3 tables |
| V5 | What-if endpoint over the phase 3 function | backend-engineer | V4, phase 3 `whatif.evaluate` |
| V6 | Pages: This week, Captain picker | frontend-engineer | V3, V4 |
| V7 | Pages: Sandbox, Player compare | frontend-engineer | V3, V5 |
| V8 | Pages: Plan ahead | frontend-engineer | V3, V4 |
| V9 | Trust endpoints + page; post-deadline `/logged` with live points | backend-engineer, frontend-engineer | phase 4 tables, `silver.event_live` (§7.6) |
| V10 | Accessibility and motion review against the spec and gallery | qa-reviewer (+ motion-designer review) | V6–V9 |

Each task branches from `main`, is reviewed by qa-reviewer and merged before the next dependent task
(CLAUDE.md). The phase 5 gate stays as written in `docs/phases.md`; v2 parity with the weekly report
would be an extra acceptance check proposed to the owner when the task file is written.

## 15. Owner decisions on the open questions

All 19 questions were answered by the owner on 2026-12-03. Text elsewhere in this plan was updated to
match; the sections changed are named after each decision.

### Carried over from spec §12 (the ones that change the API or the gold tables)
1. **Q1 Team risk.** P10 plus "chance this plan scores less than holding", captain blank %, or both?
   Decides the `gold.sim_squad` columns and the `/plan/summary` fields.
   **Decision (owner, 2026-12-03):** Both: P10 and the chance the plan scores less than holding,
   **and** captain blank %. (Changed: §5.1 `/plan/summary`, §6 response.)
2. **Q2 Haul/blank basis for the captain.** Doubled captain score or the player's own score? Decides
   `gold.captain_options` and `gold.runs.captain_threshold_basis`.
   **Decision (owner, 2026-12-03):** The player's own score. (Changed: §5.3 thresholds, §7.1
   `captain_threshold_basis`, §7.3 `gold.captain_options`.)
3. **Q3 What-if speed vs accuracy.** Always the full simulation, or a `fast` mode with a "Run full
   simulation" button? Decides the `mode` parameter and the phase 3 performance target (< 1 s).
   **Decision (owner, 2026-12-03):** Fast approximate evaluation by default, plus a "Run full
   simulation" button (`mode = "full"`). The < 1 s target applies to `fast`. (Changed: §6.)
4. **Q4 Drivers.** Is `gold.drivers` (ranked contributions in points) acceptable, or should "why" stay
   qualitative? Needs quant-researcher input too; every page's "why" depends on it.
   **Decision (owner, 2026-12-03):** Build `gold.drivers` for v2. The table design still needs
   quant-researcher sign-off (follow-up). (Changed: §7.3.)
5. **Q6 Ownership default.** Top-100 ownership/captaincy or overall ownership first? (Affects which
   field the API returns as primary; small.)
   **Decision (owner, 2026-12-03):** Overall ownership first (it is current); top-100
   ownership/captaincy secondary, labelled with its GW, because it lags one week. (Changed: §5.1
   `/flags`, §5.3 `/captain-options`.)
6. **Q7 Stale rule.** Stale if silver > 24 h old or a newer bootstrap snapshot exists than the run's
   inputs; under 6 h to the deadline, any newer snapshot. Agree, and are the thresholds right?
   **Decision (owner, 2026-12-03):** Agreed as proposed (24 h, 6 h). (Changed: §3.3 wording only.)
7. **Q9 Live points after the deadline.** If yes, a `silver.event_live` table (§7.6) and live fields on
   `/logged`; if no, the post-deadline view shows the logged plan until grading.
   **Decision (owner, 2026-12-03):** Yes. Build `silver.event_live` and add live fields to `/logged`
   (follow-up: silver contract amendment). (Changed: §5.1 `/logged`, §7.6, §14 V9.)
8. **Q10 "Copy plan as text".** OK as the only action? If yes, the text comes from `/plan/text` using
   the report templates.
   **Decision (owner, 2026-12-03):** Yes, the only action; text from `/plan/text`. (Changed: §5.1
   wording only.)
9. **Q12 Phase.** Build in phase 5 as planned, or pull a slice forward (§8.3)?
   **Decision (owner, 2026-12-03):** No early build; v2 waits for phase 5 as in `docs/PLAN.md`.
   (Changed: header status, §8.3.)

Spec questions Q5 (narrow navigation: OK), Q8 (a light theme is needed as well as dark: design task
D2) and Q11 (fonts: motion-designer picks the family in D2, bundled locally) do not change the API;
they are recorded in spec §12. Q8 and Q11 changed §10 and §14 here (D2 before V3).

### New questions from this plan
10. **Q-N1 Early slice.** Option 0, A or B in §8.3?
    **Decision (owner, 2026-12-03):** Moot: no early slice (follows from Q12), i.e. Option 0.
    (Changed: §8.3.)
11. **Q-N2 Free-transfer count (FPL-rule interpretation).** The public API gives `event_transfers` and
    chips per GW but not the free-transfer balance. Derive it in phase 3 from entry history and
    `config/rules.yaml` (banking to 5, how Wildcard/Free Hit weeks affect the bank), or let you enter it
    in config each week? Derivation embeds a rule interpretation you should confirm.
    **Decision (owner, 2026-12-03):** Derive it in phase 3 from entry history and
    `config/rules.yaml`, with a config override for when the derivation is wrong. (Changed: §7.3
    `gold.ft_state.source`.)
12. **Q-N3 Node toolchain.** Install Node.js LTS and choose a package manager (pnpm or npm); allow it in
    `.claude/settings.json`. Only needed when the web build starts.
    **Decision (owner, 2026-12-03):** Node.js LTS + pnpm, installed only when the phase 5 web build
    starts. (Changed: §9.)
13. **Q-N4 Agent ownership.** Extend `frontend-engineer` to own `web/` and `backend-engineer` to own
    `src/fpl_intel/api/` (`.claude/agents/` edits are yours to make).
    **Decision (owner, 2026-12-03):** Yes: `frontend-engineer` owns `web/`, `backend-engineer` owns
    `src/fpl_intel/api/`. The owner makes the `.claude/agents/` edits (follow-up).
14. **Q-N5 Test targets.** Keep `make test` Python-only (fast hook, no Node needed) with separate
    `make web-test` / `make web-lint` that QA runs on web branches and the gate requires? Or fold the
    web tests into `make test`?
    **Decision (owner, 2026-12-03):** `make test` stays Python-only; separate `make web-test` and
    `make web-lint`, which QA and the gate require on web branches. (Changed: §9, §11.)
15. **Q-N6 Gold run history.** Keep run-scoped gold tables partitioned by `run_id` (past runs stay
    readable, each reproducible from bronze), rather than rebuilding gold in place each run? This is
    how provenance links and the post-deadline view work; it refines the "gold is rebuilt from
    silver" rule, so it needs your OK.
    **Decision (owner, 2026-12-03):** Approved: run-scoped gold tables partitioned by `run_id`.
    (Changed: §7.0.)
16. **Q-N7 Local only vs phone.** Localhost only (default), or reachable from your phone on the home
    network? The latter needs an explicit bind address and is a security decision.
    **Decision (owner, 2026-12-03):** Localhost only (`127.0.0.1`). (Changed: §2, §13.)
17. **Q-N8 Transfer-path filters.** Precompute a fixed set of filter variants in the planner (the API
    selects one), or allow free-form filters (a second computing endpoint)?
    **Decision (owner, 2026-12-03):** Precompute a fixed set of filter variants. (Changed: §5.5.)
18. **Q-N9 Streamlit after v2.** Keep `make app` as Streamlit until v2 parity, then retire Streamlit?
    **Decision (owner, 2026-12-03):** Yes: keep Streamlit (`make app`) until v2 parity, then retire
    it. (Changed: §12.)
19. **Q-N10 What-if as code in phase 3.** Confirm that phase 3 delivers `/fpl-what-if` as a callable
    function with a CLI that the slash command runs (§6). This is the precondition for the
    sandbox and for "one code path".
    **Decision (owner, 2026-12-03):** Confirmed. The phase 3 task file and contract must say so.
