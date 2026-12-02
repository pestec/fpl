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

## 2026-12-02 — Phase 0 — Bootstrap
- Repo scaffold, CLAUDE.md, agents, commands, settings and hooks created. No model code.
- Next: `claude --agent tech-lead` → "Start phase 1 of docs/PLAN.md".
