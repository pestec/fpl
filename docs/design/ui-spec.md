# fpl-intel v2 — UI spec

D1 · design only · 2026-12-02 · owner: motion-designer · review: qa-reviewer, then the owner.
**Status: draft for owner approval. Nothing is built from this until the owner approves it.**

Companion files (all under `docs/design/`):
- `tokens/tokens.css`: design tokens as CSS custom properties (source of truth for the gallery).
- `tokens/tailwind.tokens.ts`: the same values as a Tailwind theme extension plus Motion transitions.
- `gallery/index.html` (+ `gallery.css`, `gallery.js`): every component in every state, and the three
  motion demos. Open the file directly from disk; it uses no network, fonts, npm or build step.

Target stack (owner's choice): Next.js App Router + Tailwind CSS + shadcn/ui + Motion (motion.dev),
reading a small FastAPI layer over DuckDB. The tech lead derives the API and migration plan
(`docs/design/migration-plan.md`) from the data-needs tables here; this spec does not design the backend.

---

## Contents
1. Principles
2. Visual direction
3. Information architecture and navigation
4. Shared states (loading, empty, stale, error, pre/post-deadline, no projection yet)
5. Pages: 5.1 This week · 5.2 Transfer sandbox · 5.3 Captain picker · 5.4 Player compare ·
   5.5 Plan ahead · 5.6 Model trust
6. Data needs summary and gaps
7. Motion system
8. Accessibility
9. Component inventory (shadcn/ui primitive and Motion usage)
10. Copy and wording rules
11. Using the tokens
12. Owner decisions on the open questions (2026-12-03)

---

## 1. Principles

1. **Every screen makes one decision clearer.** Each page names the decision it supports in its
   header ("Who should I captain?"). Anything that doesn't help that decision moves to a drill-down or
   goes. This is not a game and not a copy of the FPL app.
2. **Uncertainty is never optional.** Wherever a projection appears, it shows the mean **and** the
   P10–P90 range, and, for players, haul % and blank %. A bare mean is a bug. Compact contexts (pitch
   token, table cell) show mean + range; the full set is one tap or hover away.
3. **Always say why.** Each recommendation lists its drivers (fixture, minutes, xG/xA, set pieces,
   price, ownership, availability, cards) in plain words with the number behind each, in the order of
   how much they moved the projection.
4. **The UI never computes or invents numbers.** It formats, sorts and filters stored values. Every
   number, delta, rank, percentage and driver comes from the API, which reads gold/silver tables. The
   only client-side arithmetic allowed: unit formatting (tenths of £m to £m), rounding for display,
   time-until-deadline, the position change of a row in a re-ordered list (the "▲2" marker), and the
   visual interpolation frames of an animation (never announced, never left on screen).
5. **Provenance on every recommendation.** Every recommendation block carries its `run_id`, model
   version and the time the run was built. A recommendation without provenance is not shown.
6. **The platform recommends; the human clicks.** No control looks or reads like it changes the FPL
   account. Actions are "Try in sandbox", "Compare", "Copy plan as text". See section 10.
7. **Motion only explains change.** It shows what changed and where it went (a swap, a re-rank, a
   distribution forming), finishes in under 300 ms, and disappears entirely under reduced motion
   without losing meaning.
8. **Honest about readiness.** Before phase 2/3 data exists, pages show what silver has and say plainly
   what is missing and when it arrives. Nothing is ordered or styled to look like a recommendation when
   it isn't one.

## 2. Visual direction

**"Instrument panel in a dark room."** Soft, extruded dark surfaces hold the content; the content
itself (numbers, labels, charts) is flat, crisp and high-contrast, like backlit readouts set into a
moulded console. Neumorphism is the casing, never the display.

| Layer | Treatment | Token |
|---|---|---|
| Canvas and cards | Same colour (#1A1F27); cards lift with a two-sided soft shadow | `--color-bg`, `--shadow-raised` |
| Wells | Inputs, chart plots, range tracks, the pitch: pressed into the surface | `--color-surface-well`, `--shadow-inset` |
| Controls | Raised (button) or inset (input) **plus** a 1 px edge at 4.03:1 | `--color-edge-control` |
| Overlays | Popover, dialog, tooltip, toast: flat, lighter, bordered, strong drop shadow; never neumorphic | `--color-surface-overlay`, `--shadow-overlay` |
| Data | Flat fills, no shadows, no gradients, no glow; tabular numerals | `--color-text`, semantic colours |

- **Type:** system UI font stack (no web fonts to download), tabular numerals for every number,
  `ui-monospace` for `run_id` and hashes. Hero numbers 44 px bold; body 16 px; table text 14 px;
  12 px only for badges and axis labels.
- **Colour:** near-monochrome slate surfaces. One interaction accent (soft violet #B3A6FF) used for
  primary buttons, selection and the champion series; it never means good or bad. Data meaning uses a
  colour-blind-safe set derived from Okabe-Ito: **good = blue**, **bad = vermillion**, **risk = yellow**,
  always with a sign, icon or pattern (section 8.5).
- **Density:** desktop is information-dense (this is an analysis tool); narrow screens show the decision
  first and push detail behind disclosure.
- **Shape:** radii 12–16 px on cards, 8 px on controls, pills for badges. Generous 20 px card padding;
  24 px gutters.

### 2.1 Style versus readability: conflicts and rulings

| Conflict | Ruling |
|---|---|
| Neumorphic edges are shadows at ~1.1:1, which fails WCAG 1.4.11 for controls | Every interactive control gets a 1 px `edge-control` border (4.03:1). Cards are non-interactive groupings and may rely on shadow, plus a 6 % white top edge for definition. |
| Selected/pressed state shown only by shadow inversion is invisible to many users | Selected = inset shadow **and** accent border **and** a check icon or "Selected" text, plus `aria-pressed`/`aria-selected`. |
| Shadows and gradients behind numbers reduce legibility | Data sits on flat fills. Charts render inside flat inset wells; no shadow or gradient within a plot area. |
| Disabled and enabled look the same in neumorphism | Disabled loses its shadow, gets a dashed edge and disabled text colour, and shows the reason ("No free transfers left: this costs −4"). |
| Focus can't be shown with soft shadows | Solid 2 px `#F5F7FA` ring with a 2 px bg-coloured offset (15.4:1), on every focusable element. |
| Saturated colours vibrate on dark backgrounds | Semantic colours are lightened to 6.7–11.7:1 against the canvas so they work as text, not only as fills. |
| A green pitch lowers badge contrast and reads as "game" | The pitch is a desaturated dark green-grey well (#1C2A24) with faint lines; text on it is 12.96:1. |
| Floating overlays look muddy as neumorphic blobs | Overlays are flat and bordered (`surface-overlay`, `shadow-overlay`). |
| Extruding every table row creates shadow noise | One raised card per table; rows separated by hairlines; hover/selected rows use a flat tint. |
| Skeleton shimmer is motion | Shimmer only while loading and disabled under reduced motion (static skeleton). |
| Tweening numbers shows in-between values that aren't data | Tweens last ≤ 240 ms, screen readers hear only the final value, and reduced motion shows the final value at once with a static "was → now". |

## 3. Information architecture and navigation

### 3.1 Pages and routes

| # | Page | Route | Decision it supports | Primary question in the header |
|---|---|---|---|---|
| 1 | This week | `/` | What do I do before this deadline? | "Your plan for GW{n}" |
| 2 | Transfer sandbox | `/sandbox` | Is this transfer better than holding, and how risky is it? | "Try a transfer against holding" |
| 3 | Captain picker | `/captain` | Who wears the armband, given my appetite for risk? | "Who should captain GW{n}?" |
| 4 | Player compare | `/compare?ids=a,b,c,d` | Which of these 2–4 players is the better pick? | "Compare players" |
| 5 | Plan ahead | `/plan` | When do I use transfers and chips over the next ~6 GWs? | "GW{n}–GW{n+5} plan" |
| 6 | Model trust | `/trust` | How much should I trust these numbers this week? | "How the model has done" |

Cross-links (deep links carry state in the URL so they can be bookmarked and shared locally):
- This week → Sandbox with the recommended path pre-loaded (`/sandbox?path=1&run=…`).
- This week / Sandbox → Captain picker (`/captain?gw=…`).
- Any player name → Compare with that player pre-filled (`/compare?ids=…`).
- Any provenance chip → Model trust filtered to that run (`/trust?run=…`).

### 3.2 App shell

Desktop (≥ 1024 px):
```
┌──────┬─────────────────────────────────────────────────────────────────────────────┐
│ NAV  │ GW14 · Deadline Sat 6 Dec 11:00 (1d 04h)   [Data: fresh ✓]  [run r-… · model v…]│  ← global header (sticky)
│ RAIL │─────────────────────────────────────────────────────────────────────────────│
│ 88px │ Page title + the decision question                    [page actions]         │
│      │ ┌ stale / error / phase banner (only when needed) ───────────────────────────┐ │
│ This │ └────────────────────────────────────────────────────────────────────────────┘ │
│ week │ 12-column grid, 24 px gutters, max content width 1440 px                     │
│ Sand │                                                                             │
│ Capt │                                                                             │
│ Comp │                                                                             │
│ Plan │                                                                             │
│ Trust│                                                                             │
│ ──── │                                                                             │
│ ⚙    │ (settings: motion preference, number density)                               │
└──────┴─────────────────────────────────────────────────────────────────────────────┘
```
Narrow (< 768 px): header collapses to one line ("GW14 · 1d 04h" + freshness dot + provenance icon
that opens a sheet). Bottom nav (64 px, raised): **This week · Sandbox · Captain · Plan · More**; "More"
opens a sheet with Compare, Model trust and Settings. Tablet (768–1023 px): nav rail collapses to
icons with labels below (still labelled, never icon-only).

### 3.3 Global header contents
- **Gameweek and deadline** (`DeadlineBar`): GW number, local deadline, countdown. States: pre-deadline,
  under 24 h (yellow risk diamond + "under 24 h"), passed ("Deadline passed: plan is locked as logged"),
  no upcoming deadline (season over / no data).
- **Freshness** (`FreshnessBadge`): fresh / stale / error / offline, with the time silver was built.
- **Provenance** (`ProvenanceChip`): `run_id` (short, monospace), model version, built-at; opens a
  popover with full run_id, all model versions, params version, inputs hash, n_sims and seed.

### 3.4 Keyboard
- Skip link "Skip to page content" is the first focusable element.
- Standard Tab order: header → nav → page. `/` focuses the page's player search where one exists.
  `Esc` closes popovers, sheets and dialogs and returns focus to the trigger.
- Toggle groups, tabs, lists and the pitch use roving tabindex: Tab enters once, arrows move.
- No single-letter shortcuts other than `/` (avoids clashes with screen readers).

## 4. Shared states

Every page implements all seven. Copy is plain and says what to do next.

| State | Trigger (decided by the API, not the UI) | Treatment |
|---|---|---|
| **Loading** | Request in flight | Skeletons shaped like the final layout (no spinners for page loads); the header stays usable. Shimmer off under reduced motion. Over 10 s: "Still loading… the API is slow or the pipeline is running." |
| **Empty** | Query succeeded with no rows (e.g. no squad stored yet, no player selected) | `EmptyState` card: what's missing, why, and the one action that fixes it ("Run `make ingest` then `make build`", "Pick a player to compare"). |
| **Stale** | API `freshness.stale = true` with reasons (e.g. newer bootstrap snapshot than the run's inputs; silver older than 24 h; flags changed since the run) | Yellow `StaleBanner` with diamond icon above the content: "This plan was built at 09:12 from data older than the latest price/flag snapshot (10:40). Re-run `make report` before acting." Numbers stay visible, provenance chip shows a clock icon. |
| **Error** | API error or validation failure | `ErrorState` in the failing block only (other blocks keep working): what failed, the error id, and the command to retry. Never a blank page; never a stack trace. |
| **Pre-deadline** | Now < `gameweeks.deadline_time` of the target GW | Normal. Countdown in the header. Under 6 h, the stale rule is stricter (any newer snapshot ⇒ stale). |
| **Post-deadline** | Now ≥ deadline | Recommendation becomes read-only "Logged before the deadline" (from `gold.predictions`), with what you actually picked beside it once picks are ingested, live points during the GW (from `silver.event_live`, Q9), and a "Graded after GW{n}" placeholder until grading runs. Sandbox switches its default GW to the next one. |
| **No projection yet** | Target GW has no `gold.projections` / optimiser rows (today: phases 2–3 not built; later: pipeline not yet run for the new GW) | `PhaseNotice`: "Projections arrive in phase 2; recommendations in phase 3." Page falls back to silver-only content (squad, flags, fixtures, season stats). Lists are sorted by name or slot, **never by anything that looks like merit**, and no block is titled "recommended". |

## 5. Pages

Layouts use the 12-column desktop grid; "span n" = columns. Narrow = single column, 16 px gutters.
Each page's data table lists every displayed field. **Status** is `exists` (in silver today, per
`docs/contracts/silver.md` v1.1b) or `phase N`. Proposed gold table names are marked *(proposed)*; the
tech lead fixes final names in `docs/contracts/`.

### 5.1 This week (`/`)

**Purpose.** One screen that answers "what should I do before this deadline?": transfers, captain and
vice, XI, bench order and chip call, each with uncertainty and the why.
**Decision.** Accept, adjust (in the sandbox) or ignore the recommended plan, then act in the FPL app.

**Layout, desktop**
```
┌ PlanSummary (span 12, raised) ──────────────────────────────────────────────────────────┐
│ Recommended for GW14: 1 transfer (free) · Captain Player C · No chip                      │
│ XI projection 56.2  [P10 41 ━━━━●━━━━ P90 73]   vs holding +2.4 ▲  beats holding 64%       │
│ Risk: P10 41 · worse than holding 36% · captain blank 31%                                  │
│ [Try in sandbox] [Copy plan as text]   You make these changes in the FPL app.  run r-…/v… │
└──────────────────────────────────────────────────────────────────────────────────────────┘
┌ Pitch: XI + bench order (span 7) ────────────┐ ┌ Transfers (span 5) ──────────────────────┐
│ inset pitch well; tokens: name, fixture,     │ │ OUT Player D (£6.1m sell) → IN Player Q   │
│ mean + mini range; C / VC badges; IN/OUT     │ │ +1.9 ▲ this GW · +4.6 over 6 GWs          │
│ markers on transferred players               │ │ Why: 3 drivers · Alternatives (paths 2–5) │
│ bench row 1-2-3 + GK                         │ ├ Captain ─────────────────────────────────┤
│                                              │ │ 1 Player C 2×: mean, range, haul, blank   │
│                                              │ │ 2, 3 compact · [Open captain picker]      │
│                                              │ ├ Chip call ───────────────────────────────┤
│                                              │ │ Save chips · FH gain by GW mini-bars      │
│                                              │ │ First set expires after GW19              │
└──────────────────────────────────────────────┘ └──────────────────────────────────────────┘
┌ Why this plan (span 7) ──────────────────────┐ ┌ Flags and risks (span 5) ────────────────┐
│ DriverList grouped by decision               │ │ status flags, card-ban risk, price moves  │
└──────────────────────────────────────────────┘ └──────────────────────────────────────────┘
```
**Layout, narrow.** PlanSummary (mean and range on two lines) → Transfers → Captain → Chip call →
XI as a list grouped by position with a "Pitch view" toggle → Why → Flags. "Try in sandbox" sticks to
the bottom above the nav.

**Components.** DeadlineBar, FreshnessBadge, ProvenanceChip, PlanSummary, MetricWithRange, RangeBar,
DeltaChip, RiskMeter, Pitch + PlayerToken, BenchRow, TransferCard, CaptainOptionRow (compact),
ChipCallCard, MiniBars, DriverList, StatusFlag, CardRiskBadge, PriceMoveBadge, StaleBanner,
PhaseNotice, Skeleton, EmptyState, ErrorState.

**States.**
- Loading: skeleton summary, pitch with 11 token placeholders, three card skeletons.
- Empty: no squad stored → "No squad stored for team 312597 yet. Run `make ingest` and `make build`."
- Stale: banner above the summary; the summary's numbers remain but the "beats holding" line shows
  "built 09:12, before the 10:40 flags".
- Error: per card (e.g. chips failed → only the Chip call card shows ErrorState).
- Pre-deadline: as drawn. Post-deadline: title "GW14 plan (logged before the deadline)", buttons
  replaced by "What you picked" column next to the recommendation, live points during the GW (from
  `silver.event_live`, Q9) and actual points once the GW is final, "Graded after GW14" badge.
- No projection yet (today): summary replaced by PhaseNotice; pitch shows the current XI from
  `my_squad` by slot, with fixtures and status flags, no means; transfers/captain/chip cards show
  "Arrives in phase 3"; Flags and risks card works (status, news, chance of playing, yellow cards).
- Hold is best: summary reads "Recommended: no transfer (bank it; 2 free next GW)".

**Motion.**
| What changes | Motion | Duration / easing | Reduced motion |
|---|---|---|---|
| A new run arrives while open (pipeline re-ran) | Changed numbers tween; changed players crossfade on the pitch | 240 ms `standard` (numbers), 180 ms `enter` | Values replaced at once; "Updated 10:41: 3 values changed" note with "was → now" in each changed cell for 10 s |
| Switching transfer path 1 → 2 (alternatives) | Pitch tokens for the two moves swap as in 5.2; totals tween | ≤ 280 ms total | Instant; IN/OUT markers static |
| Expand "Why" | Accordion height + fade | 180 ms `standard` | Instant open |

**Data needs.**
| Field | Shown as | Source | Status |
|---|---|---|---|
| Target GW, deadline | header, countdown | `silver.gameweeks` (`gw`, `deadline_time`, `is_next`) | exists |
| Squad: player, slot (XI 1–11, bench 12–15), position, club, captain/vice now | pitch, bench | `silver.my_squad`, `silver.players.web_name`, `silver.teams.short_name` | exists |
| Status, chance of playing, news, news time | StatusFlag, Flags card | `silver.players` (`status`, `chance_of_playing_next_round`, `news`, `news_added`) | exists |
| Next fixture per player (opponent, H/A, FDR) | token subtitle | `silver.fixtures` (`team_h/a`, `team_h/a_difficulty`, `gw`) | exists |
| Bank, team value | Transfers card footer | `silver.my_entry_gw` (`bank`, `value`) latest gw | exists |
| Sell price per player | TransferCard | `silver.my_squad.sell_price` | exists |
| Yellow cards this season | CardRiskBadge | `silver.players.yellow_cards` | exists |
| Ban risk (games until club's 19th, ban window open) | CardRiskBadge text | `gold.card_risk` *(proposed)* | phase 3 |
| Price rise/fall forecast | PriceMoveBadge | `gold.price_forecast` *(proposed)* | phase 3 |
| Player mean, P10, P90, haul %, blank % (this GW) | token, captain card | `gold.sim_player` *(proposed)* | phase 2 |
| Recommended XI, bench order, captain, vice | pitch layout, badges | `gold.lineup` *(proposed)* | phase 3 |
| Recommended transfer path (moves, hits, FT used) + alternatives 2–5 | TransferCard | `gold.transfer_paths` *(proposed)* | phase 3 |
| XI mean, P10, P90 for plan and for hold; delta vs hold; beats-hold %; worse-than-hold % | PlanSummary, RiskMeter | `gold.sim_squad` *(proposed)* | phase 2 (sim) + phase 3 (paths) |
| Captain blank % (team risk, Q1; player's own score, Q2) | PlanSummary risk line | `gold.captain_options` *(proposed)* | phase 3 |
| Chip call, FH/BB/TC gain by GW (mean, P10, P90), expiry GW | ChipCallCard | `gold.chips` *(proposed)*; expiry from `config/rules.yaml` via API | phase 3 |
| Free transfers available now / next GW | Transfers card | **gap**: not in silver; `gold.ft_state` *(proposed)* | phase 3 |
| Drivers per decision (key, direction, points contribution, value, plain-words template) | DriverList | **gap**: `gold.drivers` *(proposed)* | phase 3 |
| run_id, model versions, params version, built_at, inputs hash, n_sims, seed | ProvenanceChip | `gold.runs` *(proposed)*; `gold.predictions` | phase 2 (run) / phase 4 (logged) |
| Freshness: silver built_at, latest bronze snapshot, stale flag + reasons | FreshnessBadge, StaleBanner | `data/silver/_manifest.json` (`built_at`) exists; stale verdict from API | exists (inputs) / phase 5 (API) |
| Logged prediction, what you picked, actual points (post-deadline) | post-deadline view | `gold.predictions` (phase 4); `silver.my_squad` for picks (exists); `silver.player_gw.total_points` (exists) | phase 4 |
| Live points during the GW (Q9) | post-deadline view | `silver.event_live` *(proposed, new silver table)* | to schedule (before the v2 `/logged` view) |
| Overall ownership of my players (shown first, Q6) | Flags card | `silver.players.selected_by_percent` | exists |
| Top-100 ownership/captaincy of my players (secondary, labelled with its GW; lags one week, Q6) | Flags card ("template" note) | `gold.ownership` *(proposed)* from `silver.top100_picks` (exists, unaggregated) | phase 3 |

### 5.2 Transfer sandbox (`/sandbox`)

**Purpose.** Try one or more transfers (and a captain) and see projected points and risk change
against holding, before doing anything in the FPL app.
**Decision.** "Is this move worth a free transfer or a −4, and is the extra risk acceptable?"

**Layout, desktop**
```
┌ Squad (span 4) ───────────────┐ ┌ Pitch (span 5) ──────────────────┐ ┌ Plan vs hold (span 3, sticky) ┐
│ grouped GKP/DEF/MID/FWD       │ │ inset pitch; selected token has  │ │ XI projection                 │
│ row: name, club, sell £, mean │ │ accent edge; transferred-in      │ │ 56.2 (was 53.8) +2.4 ▲        │
│ [Sell] per row                │ │ tokens show IN badge             │ │ RangeBar plan vs hold (2 rows)│
├ Replacement finder ───────────┤ │                                  │ │ Beats holding 64%  RiskMeter  │
│ position locked to the sold   │ │ bench row                        │ │ Chance worse than hold 36%    │
│ player; filters: max price    │ │                                  │ │ Hits −0 · FT left 0 · Bank £… │
│ (from API budget), club, sort │ └──────────────────────────────────┘ │ Rules ✓ 3/club ✓ budget       │
│ list re-ranks on filter       │ ┌ Distribution: plan vs hold ──────┐ │ Horizon [This GW | 6 GWs]     │
│ row: mean + range, haul/blank │ │ overlaid histograms (plan solid, │ │ [Reset to my squad]           │
│ [Try] per row                 │ │ hold outline), P10/P90 markers   │ │ [Copy plan as text]           │
└───────────────────────────────┘ └──────────────────────────────────┘ └───────────────────────────────┘
```
**Layout, narrow.** Segmented tabs "Squad | Finder | Result". A sticky summary bar above the bottom
nav always shows plan mean, delta vs hold and beats-hold %, so the effect of a change is visible from
any tab. Tapping the bar opens Result.

**Interaction (keyboard-complete, drag is never required).** Select a player (row button or pitch
token, Enter) → "Sell" → finder opens with position fixed → arrow through candidates → Enter "Try" →
the API evaluates the trial plan → result animates in. Up to the number of transfers the API allows;
each beyond free shows "−4" before you try it. "Undo last" and "Reset to my squad" (confirm dialog if
more than one move).

**Evaluation mode (Q3, owner 2026-12-03).** Every try runs the fast approximate evaluation by default,
and the Plan vs hold panel labels its numbers "Approximate". A "Run full simulation" button in the
panel re-evaluates the same trial plan with the full simulation (`n_sims` from config); the result
replaces the approximate numbers and the label changes to "Full simulation · 5,000 sims" (count from
the API). Any new move returns the panel to approximate mode.

**Team risk (Q1, owner 2026-12-03).** Plan vs hold shows P10, the chance the trial plan scores less
than holding, **and** the trial captain's blank % (player's own score, Q2).

**Components.** SquadList, PlayerRow, Pitch + PlayerToken, ReplacementFinder (FilterBar, PlayerSearch,
CandidateRow), PlanVsHoldPanel (MetricWithRange ×2, DeltaChip, RiskMeter, RuleCheckList, HitCost,
BankLine), DistributionChart (overlay mode), HorizonToggle, CaptainSelect, ConfirmDialog, Toast,
ProvenanceChip, StaleBanner, PhaseNotice.

**States.**
- Loading: squad and pitch skeletons; Plan vs hold shows hold numbers once they arrive.
- Empty: no trial moves → Plan vs hold shows hold only, with "Pick a player to sell to start".
- Evaluating (sandbox-specific): previous numbers dim to 60 % with an "Evaluating…" label (or
  "Running full simulation…" after the button); inputs stay usable; latest request wins (earlier
  responses are discarded). No spinner animation under reduced motion.
- Invalid (from API validation): rule failures listed in RuleCheckList with the bad-colour ✕ and text
  ("4 players from Club X: max 3", "Over budget by £0.4m"); numbers not shown for an invalid plan.
- Hit: "This is transfer 2; it costs −4. Net vs hold: −1.6 ▼" (net value from the API).
- Stale: banner; trial evaluation still allowed but labelled with the run it used.
- Error: Plan vs hold shows ErrorState "Couldn't evaluate this plan (id …). Your trial moves are kept."
- Pre-deadline: target = next GW. Post-deadline: target moves to the following GW; banner "GW14
  deadline passed; trying moves for GW15".
- No projection yet: squad and finder work on silver (price, sell price, club, position, status, season
  stats); Plan vs hold shows PhaseNotice "Evaluating transfers needs projections (phase 2) and the
  what-if service (phase 3)". Rule checks still come from the API once it exists.

**Motion (the reference interaction).**
| Step | What moves | Duration / easing | Reduced motion |
|---|---|---|---|
| 1. Outgoing token | opacity 1→0, y 0→+6 px | 120 ms `exit` | Removed at once |
| 2. Incoming token | opacity 0→1, y −6→0 px, accent edge pulse once (opacity only) | 160 ms `enter`, starts at 120 ms | Appears at once with a static "IN · was Player D" label |
| 3. XI mean | number tweens old→new; DeltaChip appears | 240 ms `standard`, starts with step 1 | Final value at once; "was 53.8" text stays |
| 4. RangeBar plan row | P10/P90 ends and mean tick slide to new positions | 240 ms `standard` | Jump; ghost outline of the old range stays visible, labelled "hold" |
| 5. RiskMeter | fill width tweens | 240 ms `standard` | Jump; value text unchanged |
| 6. Distribution overlay | plan bins morph from hold heights to plan heights | 240 ms `standard` | Jump |
Whole swap ≤ 280 ms. Screen readers get one polite announcement after the result:
"Plan: 56.2 points, up 2.4 on holding, range 41 to 73, beats holding in 64 % of simulations."

**Data needs.**
| Field | Shown as | Source | Status |
|---|---|---|---|
| Squad, slots, positions, clubs, sell price, purchase price | SquadList, pitch | `silver.my_squad`, `silver.players`, `silver.teams` | exists |
| Bank | BankLine | `silver.my_entry_gw.bank` | exists |
| Candidate players: name, club, position, price, status, chance, season xG/xA/minutes | finder rows | `silver.players` | exists |
| Candidate mean, P10, P90, haul %, blank % (this GW and horizon) | CandidateRow, RangeBar | `gold.sim_player` *(proposed)* | phase 2 |
| Candidate order for each sort/filter | finder list order | sort by stored column (mean, price, haul %); no client maths | phase 2 |
| Hold XI mean, P10, P90, histogram | Plan vs hold, overlay | `gold.sim_squad` (plan_id = hold) *(proposed)* | phase 2 |
| Trial plan XI mean, P10, P90, histogram, delta vs hold, beats-hold %, chance worse than hold, net after hits, captain blank % (Q1); evaluation mode (`fast` default, `full` on the button, Q3) | Plan vs hold, RiskMeter | **gap**: what-if evaluation service (`/fpl-what-if` logic as an API call) | phase 3 logic / phase 5 API |
| Rule checks (budget with sell prices, 3/club, squad shape, FT and hit cost, bank after) | RuleCheckList, HitCost, BankLine | what-if service, reading `config/rules.yaml` | phase 3 / phase 5 API |
| Free transfers available | HitCost | `gold.ft_state` *(proposed)* | phase 3 |
| Auto XI and captain for the trial squad | pitch, CaptainSelect default | what-if service (lineup optimiser) | phase 3 |
| Drivers for "why this candidate" | DriverList in candidate detail | `gold.drivers` *(proposed)* | phase 3 |
| run_id, model version of the projections used | ProvenanceChip | `gold.runs` *(proposed)* | phase 2 |

### 5.3 Captain picker (`/captain`)

**Purpose.** Rank captain options by the manager's risk appetite and show what each choice risks.
**Decision.** "Who gets the armband (and the vice), and is it a Triple Captain week?"

**Layout, desktop**
```
┌ Controls (span 12) ─────────────────────────────────────────────────────────────────────┐
│ Appetite [Safe | Balanced ✓ | Bold]  (default from team.yaml: balanced)                    │
│ Show [My XI ✓ | My squad | Include transfer targets]   Position [All|DEF|MID|FWD]           │
│ What the modes mean: Safe = lowest blank %, Balanced = highest mean, Bold = highest haul %  │
└──────────────────────────────────────────────────────────────────────────────────────────┘
┌ Options (span 7) ─────────────────────────────┐ ┌ Selected option (span 5) ─────────────────┐
│ # Player  fixture  mean(×2)  [P10━●━P90]       │ │ Player C, captain points (×2 from data)   │
│   haul ▲ 18%  blank ▼ 31%  owned 38%           │ │ DistributionChart (builds on select)      │
│   top-100 capt 42% (last GW, secondary)        │ │ mean · P10 · P90 · haul · blank           │
│ rows re-rank smoothly on appetite/filter       │ │ Why: drivers in plain words               │
│ recommended row: "Recommended (balanced)" tag  │ │ Vice suggestion · TC value this GW        │
└─────────────────────────────────────────────────┘ └───────────────────────────────────────────┘
```
**Layout, narrow.** Controls collapse into one row (appetite segmented control + "Filters" sheet).
Options list full width; tapping a row expands it in place (distribution + drivers) instead of a side
panel.

**Components.** RiskAppetiteToggle (ToggleGroup), FilterBar, CaptainOptionRow, RangeBar,
HaulBlankMeter, OwnershipBadge, DistributionChart, DriverList, ViceCard, TCValueCard,
ProvenanceChip, RankChangeMarker (reduced motion), EmptyState.

**States.**
- Loading: 5 row skeletons; detail panel skeleton.
- Empty: filter leaves no options → "No players match. Clear the position filter." (button).
- Stale: banner; rows remain.
- Error: list-level ErrorState.
- Pre-deadline: normal. Post-deadline: read-only; shows "Logged captain: Player C" and your actual
  captain from picks; appetite toggle still re-ranks the logged options for learning.
- No projection yet: lists XI players by slot with fixture, status and season xG/xA only; appetite
  toggle disabled with the reason "Needs projections (phase 2)"; no "recommended" tag anywhere.
- Ties: equal rank from data shown as "=2".

**Motion.**
| What changes | Motion | Duration / easing | Reduced motion |
|---|---|---|---|
| Appetite or filter change re-ranks rows | FLIP: rows slide to new positions; rank numbers crossfade | 280 ms `standard` (Motion `layout`, spring visualDuration 0.28, bounce 0) | Instant reorder; each moved row shows "▲2" / "▼1" for 10 s (static text) |
| Rows filtered out / in | exit fade 120 ms `exit`; enter fade + 6 px 180 ms `enter` | ≤ 280 ms combined | Instant |
| Selecting a row | Detail panel crossfade; distribution builds (7.3) | 180 ms + 280 ms build | Static final chart |
| "Recommended" tag moves to another row | tag fades out/in with the row move | 120 ms | Instant |

**Data needs.**
| Field | Shown as | Source | Status |
|---|---|---|---|
| Candidate players, fixture, H/A, FDR, status | row | `silver.players`, `silver.fixtures`, `silver.my_squad` | exists |
| Captain points mean, P10, P90 (doubled by the model, not the UI); haul %, blank % on the player's own score (Q2) | row, detail | `gold.captain_options` *(proposed)* from sims | phase 3 (sims phase 2) |
| Rank per appetite (safe, balanced, bold) and recommended flag | row order, tag | `gold.captain_options.rank_safe/rank_balanced/rank_bold` *(proposed)* | phase 3 |
| Default appetite | toggle default | `config/team.yaml: risk_appetite` via API | exists (config) |
| Captain-points histogram | DistributionChart | `gold.sim_player` hist *(proposed)* | phase 2 |
| Overall ownership (shown first, Q6) | row meta | `silver.players.selected_by_percent` | exists |
| Top-100 captaincy % and ownership % (secondary, labelled with its GW; lags one week, Q6) | OwnershipBadge | `gold.ownership` *(proposed)*; raw `silver.top100_picks` | phase 3 |
| Drivers (fixture, minutes, xG, set pieces, ownership) | DriverList | `gold.drivers` *(proposed)* | phase 3 |
| Triple Captain value this GW (mean, P10, P90), TC available | TCValueCard | `gold.chips` *(proposed)* | phase 3 |
| Vice suggestion | ViceCard | `gold.lineup.is_vice` *(proposed)* | phase 3 |
| Set-piece roles | driver text, row meta | `silver.players.penalties_order`, `corners_and_indirect_freekicks_order`, `direct_freekicks_order` | exists |
| run_id, model version | ProvenanceChip | `gold.runs` *(proposed)* | phase 2 |

Haul and blank thresholds are shown in a tooltip ("Haul = 10+ points, blank = 2 or fewer") **from the
API**, so a threshold change in the model is reflected without a UI change. For a captain they apply
to the player's own score, not the doubled captain score (Q2): the tooltip says "of the player's own
points".

### 5.4 Player compare (`/compare`)

**Purpose.** Put 2–4 players side by side so a transfer or captain choice between them is obvious.
**Decision.** "Which of these is the better pick for my horizon and budget?"

**Layout, desktop**
```
┌ Picker: [Player A ×] [Player B ×] [+ Add player (/)]   Horizon [This GW | Next 6]  ───────┐
├───────────────┬──────────────┬──────────────┬──────────────┬──────────────┐
│ (sticky label)│ Player A     │ Player B     │ Player C     │ Player D     │ ← column headers: name,
│               │ CLB MID £6.1m│ …            │              │              │   club, pos, price, status
├ Projection ───┼──────────────┼──────────────┼──────────────┼──────────────┤
│ Mean          │ 5.4 ▲highest │ 4.9          │ …            │              │
│ P10–P90       │ RangeBar     │ RangeBar     │ (shared scale across columns)│
│ Haul / Blank  │ 18% / 31%    │ …            │              │              │
│ Distribution  │ small multiples, same axes                                │
├ Why ──────────┼ top 3 drivers per player in plain words ─────────────────┤
├ Fixtures ─────┼ next 6: opponent, H/A, FDR cell (+ team goal rate phase 2)│
├ Minutes ──────┼ last 6 GW minutes sparkline; P(60+) (phase 2)             │
├ Attack ───────┼ season xG, xA, goals, assists; per-90 (phase 2)           │
├ Set pieces ───┼ penalties / corners / free kicks order                    │
├ Price ────────┼ now, sell (if owned), 30-day price line, forecast (ph 3)   │
├ Ownership ────┼ overall % first; top-100 % and captaincy % (last GW, ph 3)│
└───────────────┴──────────────┴──────────────┴──────────────┴──────────────┘
```
**Layout, narrow.** Two columns visible; further columns scroll horizontally with snap; row labels
are sticky on the left. Picker becomes chips above the table with an "Add" sheet.

**Highlight rule.** Only where higher is unambiguously better (mean, haul %, P90) or lower is
unambiguously better (blank %), the best cell gets a text marker "▲ highest" / "▼ lowest" plus a flat
tint. This is a comparison of stored values, not a calculation. Price, ownership and fixtures are never
marked "best".

**Components.** PlayerSearch (Command combobox), PlayerChip, CompareTable, RangeBar (shared scale),
DistributionChart (small multiple), DriverList (compact), FixtureTicker, Sparkline, StatusFlag,
OwnershipBadge, PriceMoveBadge, EmptyState.

**States.**
- Loading: column skeletons per player as they are added.
- Empty: 0 players → EmptyState "Pick 2–4 players to compare" with the search focused; 1 player →
  second column is an "Add a player" drop zone (button, not drag).
- Max reached: "+ Add player" disabled with "Up to 4 players".
- Stale / Error: per column (a failed player shows ErrorState in its column only).
- Pre/post-deadline: no difference except the horizon starting GW.
- No projection yet: Projection, Why, Minutes P(60+) and Ownership top-100 rows show "phase 2/3" in
  muted text; silver rows (fixtures, season stats, set pieces, price, overall ownership) work.

**Motion.**
| What changes | Motion | Duration / easing | Reduced motion |
|---|---|---|---|
| Add a player | New column fades/slides in 6 px; other columns shift (layout) | 180 ms `enter`, layout 280 ms | Instant |
| Remove a player | Column fades out 120 ms; others close the gap | ≤ 280 ms | Instant |
| Horizon toggle | Projection cells' numbers tween; RangeBars slide | 240 ms `standard` | Instant + "was → now" |
| "▲ highest" marker moves | crossfade | 120 ms | Instant |

**Data needs.**
| Field | Shown as | Source | Status |
|---|---|---|---|
| Name, club, position, price, status, news | header | `silver.players`, `silver.teams` | exists |
| Sell price (if owned) | Price row | `silver.my_squad.sell_price` | exists |
| Season totals: minutes, starts, goals, assists, xG, xA, xGI, bonus, DC | Attack/Minutes rows | `silver.players` | exists |
| Per-match minutes (last 6), points | Sparkline | `silver.player_gw` (filter `fixture_finished`) | exists |
| Per-90 rates, P(60+), expected minutes | Attack/Minutes rows | `gold.projections` / features *(proposed)* | phase 2 |
| Set-piece order | Set pieces row | `silver.players.*_order` | exists |
| Next 6 fixtures, H/A, FDR | FixtureTicker | `silver.fixtures` | exists |
| Team goal rate / clean-sheet % per fixture | FixtureTicker detail | `gold.fixture_rates` *(proposed)* | phase 2 |
| Mean, P10, P90, haul %, blank % per GW and horizon; histogram | Projection rows | `gold.sim_player` *(proposed)* | phase 2 |
| Price history | price line | `silver.prices_daily.now_cost` by `snapshot_date` | exists |
| Price forecast | PriceMoveBadge | `gold.price_forecast` *(proposed)* | phase 3 |
| Overall ownership (shown first, Q6) | Ownership row | `silver.players.selected_by_percent` | exists |
| Top-100 ownership / captaincy % (secondary, labelled with its GW; lags one week, Q6) | Ownership row | `gold.ownership` *(proposed)* | phase 3 |
| Drivers | Why row | `gold.drivers` *(proposed)* | phase 3 |
| run_id, model version | ProvenanceChip in the header row | `gold.runs` *(proposed)* | phase 2 |

### 5.5 Plan ahead (`/plan`)

**Purpose.** See the next ~6 GWs at once: fixtures for my squad, banked transfers, chip timing and the
top multi-week transfer paths.
**Decision.** "Do I roll or use my transfer this week, and when do my chips earn the most before they
expire?"

**Layout, desktop**
```
┌ Horizon header: GW14 … GW19  ·  Chips expire after GW19 (diamond marker on the timeline) ─┐
├ FT bank (span 4) ────────────┐ ┌ Chip timeline (span 8) ─────────────────────────────────┐
│ ● ● ○ ○ ○  2 of max 5 banked │ │ rows: Free Hit / Wildcard / Bench Boost / Triple Captain │
│ per GW under path 1: 1→2→1…  │ │ cells per GW: gain mean + P10–P90 mini range;            │
└──────────────────────────────┘ │ recommended GW outlined + "Recommended" text; used chips │
                                 │ greyed with "used GW8"; expiry line after GW19          │
                                 └─────────────────────────────────────────────────────────┘
┌ Squad fixture grid (span 12): rows = my 15 players (grouped by position); cols = GW14..19 ───┐
│ cell: opponent short name, H/A, FDR number on FDR colour; phase 2 adds mean xP and a        │
│ thin P10–P90 tick; BLANK / DOUBLE GWs labelled in the column header                         │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
┌ Transfer paths (span 12): top 5 ranked; each: moves per GW, hits, horizon mean, P10–P90,      │
│ delta vs hold, beats-hold %; [Open in sandbox]; re-rank on "Allow hits" / "Max moves" filters│
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```
**Layout, narrow.** FT bank and next chip call as two stacked cards; the fixture grid becomes one card
per GW (swipe/scroll horizontally between GWs) listing the XI's fixtures; transfer paths as cards.

**Components.** HorizonHeader, FTBank (pips), ChipTimeline, FixtureGrid + FDRCell, GWColumnHeader
(blank/double badge), TransferPathList + PathCard, FilterBar, RangeBar (mini), DeltaChip,
ProvenanceChip, EmptyState, PhaseNotice.

**States.**
- Loading: grid skeleton with 15×6 cells.
- Empty: no fixtures scheduled in horizon (season end) → "No fixtures in the next 6 GWs".
- Stale / Error: per block.
- Pre-deadline: horizon starts at the next GW. Post-deadline: horizon shifts forward; the just-locked
  GW shows "locked" in its column header.
- No projection yet: fixture grid works (silver); chip timeline shows chips used (`my_entry_gw.chip`)
  and the expiry marker, gain cells "phase 3"; FT bank shows "Needs the transfer planner (phase 3)";
  paths block is a PhaseNotice.
- All chips used: timeline shows used GWs only and "No chips left in this set".

**Motion.**
| What changes | Motion | Duration / easing | Reduced motion |
|---|---|---|---|
| Path filter change re-ranks paths | FLIP re-rank | 280 ms `standard` | Instant + rank-change markers |
| Selecting a path updates the FT pips and outlines its moves in the grid | pips fill/empty; outlined cells fade | 180 ms `standard` | Instant |
| Horizon shift after deadline | columns crossfade | 180 ms fade | 100 ms fade |

**Data needs.**
| Field | Shown as | Source | Status |
|---|---|---|---|
| GWs in horizon, deadlines, blank/double (`n_fixtures`) | column headers | `silver.gameweeks`; horizon length from `config/team.yaml: horizon_gws` | exists |
| Fixtures per squad player per GW, H/A, FDR | FixtureGrid | `silver.fixtures`, `silver.my_squad` | exists |
| Chip expiry GW | timeline marker | `config/rules.yaml: chips.first_set_expires_after_gw` via API | exists (config) |
| Chips used and when | timeline | `silver.my_entry_gw.chip` | exists |
| Chips remaining | timeline | `gold.chips` *(proposed)* (rule logic, not UI) | phase 3 |
| Chip gain per GW (mean, P10, P90), recommended GW | timeline cells | `gold.chips` *(proposed)* | phase 3 |
| FT banked now, per GW under each path, max 5 | FTBank | `gold.ft_state` *(proposed)*; max from rules | phase 3 |
| Mean xP per player per GW, P10/P90 | grid cell | `gold.sim_player` / `gold.projections` *(proposed)* | phase 2 |
| Top 5 paths: moves per GW, hits, horizon mean, P10, P90, delta vs hold, beats-hold % | PathCard | `gold.transfer_paths` *(proposed)* | phase 3 |
| Path ranks under filters (allow hits, max moves) | list order | `gold.transfer_paths` per filter set, or API re-query | phase 3 |
| Card-ban window in horizon | grid cell marker (yellow diamond "ban risk") | `gold.card_risk` *(proposed)* | phase 3 |
| run_id, model version | ProvenanceChip | `gold.runs` *(proposed)* | phase 2 |

### 5.6 Model trust (`/trust`)

**Purpose.** Show, honestly, how well the model has predicted so far, so the manager knows how much
weight to give this week's numbers.
**Decision.** "Do I follow the model this week, or lean on my own judgement where it has been weak?"

**Layout, desktop**
```
┌ Live model (span 12) ───────────────────────────────────────────────────────────────────┐
│ Champion v{n} · params v{p} · last run r-… (built …) · inputs hash … · graded GWs: 7      │
│ Verdict line from data: "Points error is within the expected range over 7 GWs."           │
└──────────────────────────────────────────────────────────────────────────────────────────┘
┌ Points error by GW (span 7) ──────────────────┐ ┌ Calibration (span 5) ─────────────────────┐
│ line: MAE per GW, champion solid, challenger  │ │ reliability diagram: predicted vs observed │
│ dashed; shaded band = 90 % CI from data;      │ │ per bin, diagonal = perfect; bin sample    │
│ "6+ GWs before judging" note until n ≥ 6      │ │ sizes as text; event select: CS / P60 /    │
│                                               │ │ goal involvement / haul; Brier per event   │
└───────────────────────────────────────────────┘ └────────────────────────────────────────────┘
┌ Scorecard (span 7): MAE by component × position, n, trend arrow from data ─┐ ┌ Champion vs challenger (span 5) ┐
│                                                                            │ │ per challenger: metric diffs, 90 %│
├ Decision quality: recommended vs alternatives vs what you did, per GW ─────┤ │ bootstrap CI, verdict (wins /     │
│                                                                            │ │ loses / inconclusive), PR link    │
└────────────────────────────────────────────────────────────────────────────┘ └──────────────────────────────────┘
┌ Version history: last 5 versions, champion marker, rollbacks with reason ─────────────────────────────────────┐
```
**Layout, narrow.** Live model card → verdict → charts full width (each with "Show as table") →
scorecard as a stacked list → challenger cards → version history.

**Components.** RunMetaCard, TrendChart, CalibrationChart, ScorecardTable, DecisionQualityTable,
ChampionChallengerCard, VersionHistoryList, ProvenanceChip, EvidenceThresholdNotice, EmptyState.

**States.**
- Loading: chart-shaped skeletons.
- Empty / not enough evidence: fewer than 6 graded GWs → charts render the GWs that exist plus
  EvidenceThresholdNotice "3 of 6 GWs graded. Judge the model on 6+ GWs, never on one week."
  No verdict line is shown before 6 GWs.
- Stale: "Last grading ran for GW12; GW13 is finished but not graded. Run `make grade`."
- Error: per card.
- Pre/post-deadline: no difference.
- No projection yet (today, phases 1–3): whole page is a PhaseNotice "Grading starts in phase 4, after
  predictions are logged before deadlines" plus a data freshness card that works today (silver built_at,
  table row counts from `_manifest.json`).
- Rollback happened: version history highlights the rollback with its reason from data.

**Motion.**
| What changes | Motion | Duration / easing | Reduced motion |
|---|---|---|---|
| Calibration event select | points move to new positions | 240 ms `standard` | Instant |
| Toggle challenger series | dashed line fades in | 180 ms fade | 100 ms fade |
| New grading arrives | new GW point appears at the line end | 180 ms `enter` | Instant |

**Data needs.**
| Field | Shown as | Source | Status |
|---|---|---|---|
| Champion model version, params version, last run_id, built_at, inputs hash | RunMetaCard | `gold.runs` *(proposed)*, `config/params.yaml: version` | phase 2 (runs) / exists (params version) |
| Silver built_at and table fingerprints | freshness card | `data/silver/_manifest.json` | exists |
| MAE per GW (points, minutes, goals) by model version, CI band | TrendChart | `gold.scorecard` *(proposed)* | phase 4 |
| MAE by component × position, n | ScorecardTable | `gold.scorecard` *(proposed)*; also `docs/scorecard.md` | phase 4 |
| Calibration bins: predicted mean, observed rate, n per bin; Brier per event | CalibrationChart | `gold.calibration` *(proposed)* | phase 4 |
| Decision quality: recommended vs alternative vs actual points | DecisionQualityTable | `gold.decisions` *(proposed)* | phase 4 |
| Challenger results: metric diffs, 90 % paired-bootstrap CI, n GWs, verdict, PR link | ChampionChallengerCard | `gold.backtests` *(proposed)* | phase 4 |
| Last 5 versions, champion flag, rollback events + reason | VersionHistoryList | `gold.model_versions` *(proposed)* | phase 4 |
| Ensemble weights by source | small table in RunMetaCard | `gold.ensemble_weights` *(proposed)* | phase 5 |
| Graded GW count; "enough evidence" flag (≥ 6) | EvidenceThresholdNotice | `gold.scorecard` count from API | phase 4 |

## 6. Data needs summary and gaps

**Exists today (silver v1.1b):** `players`, `teams`, `fixtures`, `gameweeks`, `player_gw`, `team_gw`,
`my_squad` (with purchase and sell prices), `my_entry_gw` (bank, value, chip used), `prices_daily`,
`top100_picks`, plus `data/silver/_manifest.json`. These alone support the "no projection yet" version
of every page.

**Gaps found while designing (contract work for the tech lead):**
1. **Drivers ("why")** have no table. Proposed `gold.drivers`: `run_id, subject_type
   (transfer|captain|xi|chip|player), subject_id, driver_key (fixture|minutes|xg|xa|set_pieces|price|
   ownership|availability|cards|bonus|dc), direction (+/−), contribution_pts, value, value_unit,
   rank`. The UI renders a fixed sentence template per `driver_key` with these values; it never writes
   free text itself. All six pages need it (phase 3). Q4 (owner, 2026-12-03): build it for v2; the
   table design still needs quant-researcher sign-off.
2. **What-if evaluation** for the sandbox: a request/response service (squad + moves + captain →
   XI mean, P10, P90, histogram, delta vs hold, beats-hold %, chance worse than hold, net after hits,
   rule-check results, bank after, FT left). The `/fpl-what-if` command is the logic; the API must
   expose it (phase 3 logic, phase 5 API). Q3 (owner, 2026-12-03): a fast approximate mode is the
   default (latency target < 1 s for a 1-GW evaluation) and a full-simulation mode runs on the "Run
   full simulation" button. Q1: the response also carries the trial captain's blank %.
3. **Free transfers available** (now and per GW under a path) are not in silver. Proposed
   `gold.ft_state` from the transfer planner (phase 3).
4. **Chips remaining** need rule logic (chip set halves, expiry) → `gold.chips` (phase 3), not UI.
5. **Aggregates of silver** the UI must not compute: top-100 ownership/captaincy % from
   `top100_picks` (→ `gold.ownership`), per-90 rates and P(60+) (→ phase 2 features).
6. **Run metadata** in one place: `gold.runs` (run_id, model versions per module, params version,
   inputs hash, silver built_at, target GW, n_sims, seed, created_at). Needed from phase 2 so every
   projection can show provenance before `gold.predictions` (phase 4) exists.
7. **Freshness verdict**: the API returns `{stale, reasons[], silver_built_at, latest_bronze_run_ts,
   run_built_at}` so the UI never compares timestamps to decide staleness.
8. **Live points after the deadline**: event-live data is in bronze but not in silver;
   `player_gw.total_points` covers in-progress matches after an ingest. Q9 (owner, 2026-12-03):
   post-deadline pages show live points during the GW, from a new `silver.event_live` table.
9. **Haul/blank thresholds and histogram bins** must come with the sim output so tooltips and axes
   are data-driven.
10. **Captain points** (doubled, or tripled for TC) must be stored as their own distribution, not
    multiplied in the UI. Captain haul % and blank % use the player's own score (Q2).

## 7. Motion system

### 7.1 Rules
1. Motion explains a change in data or position. No decorative motion, no idle loops (the skeleton
   shimmer during loading is the only loop and stops under reduced motion).
2. Every data-change animation finishes in **< 300 ms** (`--motion-cap`). Longest: 280 ms.
3. No bounce, no overshoot (`bounce: 0`): numbers must never appear to pass their true value.
4. Latest data wins: a new change interrupts a running animation and animates from the current
   on-screen state to the new target (Motion does this by default; CSS uses transitions, not keyframes,
   for data).
5. Animations never block input. Nothing is disabled while animating.
6. Screen readers hear only final values, once, via a polite live region per page.
7. Only `transform` and `opacity` animate (plus SVG attributes in charts); no layout-thrashing
   properties outside Motion's `layout`.

### 7.2 Tokens
| Token | Value | Use | Reduced |
|---|---|---|---|
| `--dur-fast` | 120 ms | hover, press, focus, exit of a swapped item | 0 |
| `--dur-fade` | 120 ms | opacity crossfades | 100 ms |
| `--dur-base` | 180 ms | toggles, tabs, accordion, enter | 0 |
| `--dur-data` | 240 ms | number tweens, bars, ranges, meters | 0 |
| `--dur-layout` | 280 ms | FLIP re-rank, pitch swap total, insert/remove | 0 |
| `--dur-bar` + `--stagger-max` | 160 + 120 ms | distribution build | 0 |
| `--ease-standard` | cubic-bezier(0.2, 0, 0, 1) | data and layout | — |
| `--ease-enter` | cubic-bezier(0, 0, 0.2, 1) | arrivals | — |
| `--ease-exit` | cubic-bezier(0.4, 0, 1, 1) | departures | — |

### 7.3 The three signature motions
1. **Transfer swap** (sandbox, This week path switch): see the table in 5.2. 120 ms out, 160 ms in
   (overlapping start at 120 ms), totals/range/meter 240 ms from t = 0. Total 280 ms.
2. **Re-rank on filter** (captain picker, finder, paths): FLIP. Measure, reorder, invert, play with
   `--dur-layout` / `--ease-standard`; exits fade 120 ms; enters fade+6 px 180 ms. Reduced: instant
   reorder with static "▲2 / ▼1" markers for 10 s, announced as "List re-ordered by safe; Player C
   now first".
3. **Distribution build** (captain detail, sandbox overlay, compare): the stored histogram's bins grow
   from the baseline left to right (`--dur-bar` 160 ms each, `--stagger-step` 6 ms, capped at
   `--stagger-max` 120 ms), a sims counter counts to `n_sims` (linear), and the P10, P90 and mean
   markers fade in during the last 80 ms. Total 280 ms. The shape is the data's stored histogram from
   the first frame, only scaled, so no intermediate frame shows a false shape. Reduced: final chart at once.

### 7.4 Implementation notes for Motion (motion.dev)
- `<MotionConfig reducedMotion="user">` at the root, plus the in-app preference (Settings → Motion:
  System / Reduce) which sets `data-motion="reduce"` on `<html>` and `reducedMotion="always"`.
- Use `motion.transition.*` from `tailwind.tokens.ts`; don't write literal durations in components.
- Lists: `<motion.li layout>` with `transition={motion.transition.layout}` inside `<AnimatePresence
  mode="popLayout">`. Numbers: `animate(from, to, motion.transition.data)` writing text content, with
  `aria-hidden` on the animated node and the final value in a visually hidden sibling.
- CSS-only fallbacks use the `--dur-*` variables, so reduced motion needs no JS branch.

## 8. Accessibility

Target: WCAG 2.2 AA.

### 8.1 Text contrast (measured)
| Foreground | on bg #1A1F27 | on well #13171D | on overlay #242B36 | Use |
|---|---|---|---|---|
| text #ECEFF4 | 14.35 | 15.60 | 12.36 | primary text, numbers |
| text-2 #B7C0CC | 9.00 | 9.78 | 7.75 | secondary text |
| text-muted #949EAD | 6.11 | 6.64 | 5.26 | captions, axis labels (minimum for content) |
| text-disabled #6B7585 | 3.55 | 3.86 | 3.06 | disabled only (exempt), always with a reason in readable text |
| good #5CB8F2 | 7.56 | 8.21 | 6.51 | gains, haul |
| bad #F08A5D | 6.70 | 7.28 | 5.77 | losses, blank, errors |
| risk #F2D94E | 11.67 | 12.68 | 10.05 | risk, stale |
| accent #B3A6FF | 7.73 | 8.40 | 6.66 | links, selection |
| on-accent #14171C on accent | 8.40 | | | primary button label |
| text on pitch #1C2A24 | 12.96 | | | pitch tokens |
| text on FDR 1–5 | 7.45 / 9.25 / 9.05 / 8.55 / 7.30 | | | fixture cells |
| good on its own tint (badge, "best" cell) | 6.13 (on #1F313F) | | | measured in the gallery |
| bad on its own tint (badge, delta) | 5.12 (on #3C3030) | | | measured in the gallery; lowest semantic pair, keep the tint at ≤ 16 % |
| risk on its own tint | 9.14 (on #323224) | | | measured in the gallery |

Measured in Chrome from rendered colours (tints composited over the card) during the D1 review: all
29 sampled text and edge pairs pass AA; the only pair under 4.5 is disabled text (3.55, exempt).

### 8.2 Non-text contrast
- Control edges `#737E90`: 4.03:1 on bg, 4.38:1 on well, 3.47:1 on overlay (≥ 3:1).
- Focus ring `#F5F7FA`: 15.42:1. Chart marks (mean tick, band edge #8E99AA 5.74:1) ≥ 3:1.
- Neumorphic shadows are never the only boundary of anything interactive.

### 8.3 Focus
- `:focus-visible` → `--shadow-focus` (2 px offset + 2 px ring), combined with the element's own
  raised/inset shadow. Never removed. Focus is never hidden behind sticky header/nav
  (`scroll-margin-top` = header height).
- After a transfer is tried, focus stays on the "Try" button and the live region announces the result;
  after "Reset", focus moves to the squad list heading.

### 8.4 Keyboard
| Area | Keys |
|---|---|
| Nav rail / bottom nav | Tab; Enter to go |
| Toggle groups (appetite, horizon) | Tab in, ←/→ move, Space/Enter select |
| Lists (options, candidates, paths) | Tab in, ↑/↓ move, Enter select/expand; actions in a row (Try, Sell) are reachable with Tab |
| Pitch | Tokens in DOM order GK → DEF → MID → FWD → bench; arrows move; Enter opens the player menu (Sell, Compare, Details) |
| Compare | `/` focuses search; Delete on a focused column chip removes it |
| Dialogs / sheets | Focus trapped; Esc closes; focus returns to the trigger |
| Charts | Focusable figure with a summary label; "Show as table" button next to every chart |

### 8.5 Colour-blind-safe encodings
| Meaning | Colour | Second encoding (always present) |
|---|---|---|
| Good / gain / haul | blue #5CB8F2 | "+" sign, ▲, solid fill |
| Bad / loss / blank / error | vermillion #F08A5D | "−" sign, ▼, diagonal hatch on bars, ✕ for errors |
| Risk / stale / ban risk / under 24 h | yellow #F2D94E | ◆ diamond icon, dotted hatch on bars, the word "risk"/"stale" |
| Neutral / no change | grey #949EAD | "0.0", "=" |
| Uncertainty band | grey band, white mean tick | P10/P90 printed as numbers at the ends |
| Champion vs challenger | violet solid vs light grey **dashed** | legend text |
| FDR 1–5 | blue → grey → vermillion | the number 1–5 printed in each cell |

Blue / vermillion / yellow stay distinct under protanopia, deuteranopia and tritanopia; because every
use also carries a shape or sign, nothing depends on hue. QA should check the gallery with a CVD
simulator (Chrome DevTools → Rendering → Emulate vision deficiencies).

### 8.6 Screen readers and content
- Every number pair reads as a sentence: RangeBar has `aria-label="Mean 5.4, range 1 to 12 (P10 to
  P90)"`; HaulBlankMeter: "Haul (10 or more) 18 percent; blank (2 or fewer) 31 percent".
- Charts are `role="img"` with a summary, plus the data table.
- Status flags spell the status ("Doubtful, 50 % chance"), not just the colour/letter.
- Text reflows at 400 % zoom (narrow layout); nothing below 12 px; targets ≥ 40 px on touch
  (`--size-target`), ≥ 24 px everywhere (2.5.8).

## 9. Component inventory

| Component | Pages | shadcn/ui primitive | Motion usage | States in gallery |
|---|---|---|---|---|
| AppShell, NavRail, BottomNav | all | custom (+ `Sheet` for "More") | none (active indicator: 120 ms fade) | active, hover, focus |
| DeadlineBar | all | custom | countdown text only (no animation) | pre, < 24 h, passed, none |
| FreshnessBadge | all | `Badge` + `Tooltip` | none | fresh, stale, error, offline |
| ProvenanceChip | all recs | `Badge` + `Popover` | popover 120 ms fade | default, stale, open |
| StaleBanner / ErrorState / PhaseNotice / EmptyState | all | `Alert` | enter fade 120 ms | each variant |
| Skeleton | all | `Skeleton` | shimmer (loading only; off under reduced) | default, reduced |
| Card (raised surface) | all | `Card` | none | default |
| Button | all | `Button` | press 120 ms (shadow swap) | primary, secondary, ghost × default, hover, focus, pressed, disabled, loading |
| Input / Select / Slider / Switch / Checkbox | sandbox, compare, plan | `Input`, `Select`, `Slider`, `Switch`, `Checkbox` | none | empty, filled, focus, error, disabled |
| ToggleGroup (appetite, horizon) | captain, sandbox, compare | `ToggleGroup` | selection 120 ms | each option selected, focus, disabled |
| Tabs (narrow sandbox) | sandbox | `Tabs` | indicator `layoutId` 180 ms | active, focus |
| PlayerSearch | compare, sandbox | `Command` + `Popover` | list fade 120 ms | empty, results, no results |
| PlanSummary | this week | `Card` (custom content) | numbers tween 240 ms | normal, hold-best, post-deadline, no projection |
| MetricWithRange | many | custom | number tween 240 ms | normal, changed (was → now), unavailable |
| RangeBar | many | custom SVG | ends/tick slide 240 ms | normal, with hold ghost, compact, unavailable |
| HaulBlankMeter | captain, compare, sandbox | custom | bar width 240 ms | normal, unavailable |
| DistributionChart | captain, sandbox, compare | custom SVG | build 280 ms; morph 240 ms | loading, no sims, built, overlay (plan vs hold) |
| DeltaChip | many | `Badge` variant | fade 120 ms | gain, loss, zero |
| RiskMeter | this week, sandbox | custom (`Progress` semantics) | fill 240 ms | low, medium, high |
| DriverList | all recs | `Collapsible` / `Accordion` | expand 180 ms | collapsed, expanded, unavailable |
| StatusFlag | all | `Badge` | none | a, d, i, s, u, n |
| CardRiskBadge / PriceMoveBadge / OwnershipBadge | this week, compare, captain | `Badge` + `Tooltip` | none | each variant |
| Pitch + PlayerToken + BenchRow | this week, sandbox | custom | swap: exit 120 + enter 160 ms; `layout` | default, captain, vice, flagged, selected, IN, OUT, no projection |
| PlayerRow / CandidateRow | sandbox | custom (in `Table`/list) | `layout` re-rank 280 ms | default, selected, owned, flagged, unaffordable |
| TransferCard | this week, sandbox | `Card` | none | free, hit, hold |
| PlanVsHoldPanel + RuleCheckList | sandbox | `Card` | values 240 ms | hold only, evaluating, valid, invalid, error |
| CaptainOptionRow | captain, this week | custom | `layout` 280 ms; rank crossfade | default, recommended, selected, tie, moved (reduced) |
| TransferPathList / PathCard | plan, this week | custom | `layout` 280 ms | default, selected |
| CompareTable | compare | `Table` + `ScrollArea` | column insert/remove 280 ms | 2, 4, empty slot, missing data, best marker |
| FixtureTicker / FixtureGrid / FDRCell | plan, compare | custom (`Table` semantics) | none | FDR 1–5, blank, double, locked |
| FTBank | plan | custom | pip fill 180 ms | 0–5 banked |
| ChipTimeline | plan, this week | custom | none | available, recommended, used, expired |
| CalibrationChart | trust | custom SVG | point move 240 ms | normal, too few GWs |
| TrendChart | trust | custom SVG | series fade 180 ms | champion only, with challenger |
| ScorecardTable / DecisionQualityTable | trust | `Table` | none | normal, empty |
| ChampionChallengerCard | trust | `Card` | none | wins, loses, inconclusive |
| VersionHistoryList | trust | custom list | none | normal, rollback |
| Tooltip / glossary terms (P10, haul, blank, EO) | all | `Tooltip` / `HoverCard` | 120 ms fade | open |
| ConfirmDialog | sandbox | `AlertDialog` | 120 ms fade (no scale) | open |
| Toast ("Plan copied") | sandbox, this week | `Sonner` | 180 ms enter | default |

## 10. Copy and wording rules

The platform recommends; the human clicks. No string may suggest the app touches the FPL account.

| Use | Never use |
|---|---|
| "Recommended", "Suggested plan", "Try in sandbox", "Trial plan" | "Apply", "Confirm transfer", "Make transfer", "Submit", "Save to FPL", "Sync" |
| "Copy plan as text" (to paste where you like) | "Send to FPL", "Execute" |
| "You make these changes in the FPL app." (shown once per page near actions) | "Done!", "Transfer complete" |
| "Logged before the deadline" | "Your team" (for the trial squad, say "trial squad") |
| "Beats holding in 64 % of simulations" | "Guaranteed", "Will score", "Lock" |

- Numbers: points to 1 decimal, percentages as integers, money as £6.1m, ranges as "41–73".
- Probabilities always say what they count: "haul (10+ pts)", "blank (≤ 2 pts)".
- Drivers are short, plain sentences built from fixed templates: "Home to a weak defence: opponent
  concedes 1.8 expected goals (fixture)." The numbers come from `gold.drivers`.
- Every recommendation shows "run r-… · model v…" and, when stale, the word "stale".

## 11. Using the tokens

- `tokens/tokens.css` is the single runtime source; `tailwind.tokens.ts` mirrors the same literals for
  Tailwind utilities and Motion transitions. When a value changes, change both files in the same commit;
  a unit test in the v2 app should parse both and assert equality.
- Tailwind v3: `theme.extend = themeExtension`, `plugins: [motionPlugin]` (adds `.nm-raised`,
  `.nm-well`, `.nm-pressed`, `.nm-overlay`, `.nm-control`, `.tabular`).
- Tailwind v4: the variable names already follow v4's theme namespaces (`--color-*`, `--shadow-*`,
  `--radius-*`, `--ease-*`, `--text-*`, `--font-*`), so the `:root` block of `tokens.css` can be pasted
  into an `@theme` block to generate utilities (`bg-bg`, `shadow-raised`, `rounded-md`,
  `ease-standard`); keep the reduced-motion overrides outside `@theme`. Alternatively load the TS file
  with `@config`.
- shadcn/ui: set its CSS variables from these tokens (`--background: #1A1F27`, `--foreground: #ECEFF4`,
  `--primary: #B3A6FF`, `--primary-foreground: #14171C`, `--border: #737E90`, `--ring: #F5F7FA`,
  `--popover: #242B36`, `--muted-foreground: #949EAD`, `--destructive: #F08A5D`, `--radius: 12px`).
  Restyle `Card` with `.nm-raised`, `Input`/`Select` trigger with `.nm-well .nm-control`.
- Use `motion-reduce:` variants for any CSS animation not driven by the `--dur-*` variables.


## 12. Owner decisions on the open questions

All twelve questions were answered by the owner on 2026-12-03. Each decision is final for v2 unless
the owner reopens it. Where a decision changed text elsewhere in this spec, the section is named.

1. **Team "risk" wording.** The spec shows team risk as the P10 (downside) plus "chance this plan
   scores less than holding". Is that the risk you want, or blank % of the captain, or both?
   **Decision (owner, 2026-12-03):** Both. Team risk shows the P10 and the chance the plan scores
   less than holding, **and** the captain's blank %. (Changed: §5.1 PlanSummary and data needs,
   §5.2 Plan vs hold and data needs, §6 gap 2.)
2. **Haul / blank thresholds.** GW13 notes use haul 10+ and blank ≤ 2. For the captain, should haul
   and blank refer to the doubled captain score or the player's score?
   **Decision (owner, 2026-12-03):** The player's own score, not the doubled captain score. Mean,
   P10 and P90 for a captain stay in captain points (doubled by the model). (Changed: §5.1 and §5.3
   data needs, §5.3 threshold tooltip, §6 gap 10.)
3. **Sandbox speed versus accuracy.** A full 5,000-sim what-if per click may take seconds. Accept a
   faster approximate evaluation with a "Run full simulation" button, or always run the full sim?
   **Decision (owner, 2026-12-03):** Fast approximate evaluation by default on every try, plus a
   "Run full simulation" button. (Changed: §5.2 interaction, states and data needs, §6 gap 2.)
4. **Drivers.** Is the proposed `gold.drivers` (ranked contributions in points) acceptable to the
   quant-researcher, or should "why" stay qualitative in v2?
   **Decision (owner, 2026-12-03):** Build `gold.drivers` (ranked contributions in points) for v2.
   The table design still needs quant-researcher sign-off before it goes into a contract.
   (Changed: §6 gap 1.)
5. **Narrow navigation.** Four tabs + "More" (Compare and Model trust behind More): OK?
   **Decision (owner, 2026-12-03):** OK, as specified in §3.2.
6. **Ownership default.** Show top-100 ownership/captaincy (the template you play against) or overall
   ownership first?
   **Decision (owner, 2026-12-03):** Overall ownership first, because it is current. Top-100
   ownership/captaincy is secondary and is labelled with the GW it comes from, because it lags one
   week. (Changed: §5.1 data needs, §5.3 layout and data needs, §5.4 ownership row.)
7. **Stale rule.** Proposed: stale if silver is > 24 h old or a newer bootstrap snapshot exists than
   the run's inputs; under 6 h to the deadline, any newer snapshot. Agree?
   **Decision (owner, 2026-12-03):** Agreed as proposed (24 h; 6 h strict window). No text change.
8. **Theme.** Dark only for v2 (as briefed), or is a light theme needed later?
   **Decision (owner, 2026-12-03):** A light theme is needed as well as dark. Follow-up design task
   **D2** (motion-designer): a light token set, before the phase 5 build starts. D2 updates §2 and
   §11 (theme and token text) on its own branch; this commit leaves them unchanged.
9. **Post-deadline live points.** Show live points during the GW (needs event-live in silver), or only
   the logged plan until grading?
   **Decision (owner, 2026-12-03):** Yes, show live points during the GW. This needs a new
   `silver.event_live` table and live fields on the post-deadline (`/logged`) view. (Changed: §4
   post-deadline state, §5.1 states and data needs, §6 gap 8.)
10. **"Copy plan as text".** Is copying a plain-text plan acceptable as the only action, given the
    "human clicks" rule?
    **Decision (owner, 2026-12-03):** Yes; it is the only action. No text change.
11. **Fonts.** The spec uses the system font stack (no downloads). If you want a specific typeface
    (e.g. Inter), it must be bundled locally with the app.
    **Decision (owner, 2026-12-03):** The owner delegates the choice: motion-designer picks the best
    family for this data-dense platform (for example Inter with tabular figures, plus a monospace for
    numbers and ids), bundled locally with the app (no CDN, no remote font service). Part of D2,
    which updates the §2 type line; this commit leaves it unchanged.
12. **Phase.** PLAN.md places the v2 app in phase 5 (after GW19). Should any v2 page (e.g. This week
    with silver-only content) be built earlier, or does the build wait for phase 5 as planned?
    **Decision (owner, 2026-12-03):** No early build. The v2 build waits for phase 5, as in
    `docs/PLAN.md`. No text change.
