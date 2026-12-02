# D1 — v2 UI spec, design tokens and component gallery (design only)

- **Owner:** motion-designer (`.claude/agents/motion-designer.md`) · **Reviewer:** qa-reviewer, then the
  owner. **Requested:** 2026-12-02.
- **Status:** on hold until the next Claude Code restart (the agent file is new and loads at startup).
  After the restart: launch motion-designer with this brief.
- **Gate:** design only. **No page or app is built until the owner approves the spec.** The branch is
  merged only after QA review **and** owner approval.
- **Context:** `docs/PLAN.md` puts the v2 app (Next.js + Tailwind over a FastAPI layer on DuckDB) in
  phase 5, after GW19. The owner pulled the design and planning forward; the build stays gated.

## Target stack (owner's choice; design for it, install nothing)
Next.js (App Router) + Tailwind CSS + shadcn/ui + Motion (motion.dev, formerly Framer Motion), reading
from a small FastAPI layer over DuckDB. The tech lead writes the migration/API plan from the spec
(`docs/design/migration-plan.md`), so the spec describes what each page needs, not the backend.

## Read first
`CLAUDE.md`; `docs/PLAN.md` (goal, "What the current model uses", learning loop, v1/v2 UI section);
`docs/phases.md` (what data arrives in which phase); `docs/contracts/silver.md`; `docs/reference/gw13.md`;
`config/rules.yaml`; `.claude/agents/frontend-engineer.md`; the Streamlit app in `app/` and
`src/fpl_intel/report/data_access.py`.

## Pages
1. **This week**: the recommendation for the coming deadline (transfers, captain, XI, bench order,
   chip call), with uncertainty and the why.
2. **Transfer sandbox**: try transfers and see projected points and risk change against holding.
3. **Captain picker**: captain options with mean, P10–P90, haul %, blank % and drivers.
4. **Player compare**: 2–4 players side by side: stats, fixtures, projections, price, ownership.
5. **Plan ahead**: next ~6 GWs: fixtures, banked transfers, chip timing.
6. **Model trust**: calibration and error over time, scorecard, champion vs challenger, model version
   and run_id.

## Deliverables (all under `docs/design/`; nothing outside it)
- `docs/design/ui-spec.md`:
  - Principles, information architecture and navigation.
  - Per page: purpose, the decision it supports, layout (desktop + narrow), components, and every
    state: loading, empty, stale data, error, pre- vs post-deadline, no projection yet.
  - Motion per page: what changes, duration, easing, and the reduced-motion fallback.
  - Accessibility: WCAG AA text contrast on the neumorphic surfaces, focus states, keyboard use, and
    colour-blind-safe good/bad/risk encodings.
- **Data needs per page** (a table in the spec):
  - Every displayed field, its source table, and a tag: "exists" (silver today) or "phase N"
    (`gold.projections`, sims, optimiser output, `gold.predictions`/scorecard).
  - The UI never computes or invents numbers. Uncertainty and the "why" drivers come from data.
  - Every recommendation shows `run_id` and model version.
  - Wording never implies the app acts on the FPL account.
- **Tokens:**
  - `docs/design/tokens/tailwind.tokens.ts`: a Tailwind theme extension covering colours, raised/inset/focus neumorphic shadows, radii, spacing, type scale, z-index, and motion durations/easings.
  - `docs/design/tokens/tokens.css`: the same values as CSS custom properties.
  - Data-change motion stays under 300 ms, with a reduced-motion variant.
- **Component gallery** (`docs/design/gallery/index.html` plus local CSS/JS):
  - Self-contained and opens from disk: no CDNs, external fonts, trackers, npm or build step. Uses `tokens.css`.
  - Shows every component the six pages need, in each of its states.
  - Demos the key motions in plain JS/CSS, honouring `prefers-reduced-motion`:
    - a transfer swap animating projected points and risk;
    - options re-ranking on filter change;
    - a distribution building from simulation results.
  - Uses obviously fictional sample data ("Player A") under a visible "sample data" label. No real players' numbers.
- A table in the spec mapping each component to its shadcn/ui primitive (or "custom") and its Motion
  usage.

## Done means
Committed on the designer's branch (no push). The report lists: files, the visual direction, data gaps
per page, style-vs-readability conflicts and how they were resolved, and open questions for the owner.
