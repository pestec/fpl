"""PreToolUse guard: restricts only the tech-lead's own Edit/Write calls to docs/.

Reads the hook payload (JSON) on stdin. Exits 0 to allow; exits 2 with a reason on stderr to block,
and Claude Code shows that reason to the agent. Stdlib only.

Observed payload fields (captured from a real tech-lead Write): session_id, cwd, agent_id,
agent_type ("tech-lead" for the lead itself), hook_event_name, tool_name, tool_input.file_path.
So agent_type is present for the lead too: allow only when it names a *different* agent.
"""

import json
import os
import sys

LEAD = "tech-lead"


def _norm(path: str) -> str:
    """Absolute, forward-slash, case-folded path (Windows-safe)."""
    return os.path.normcase(os.path.abspath(path)).replace("\\", "/").rstrip("/")


def _is_under(path: str, root: str) -> bool:
    return path == root or path.startswith(root + "/")


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        print("lead_guard: could not parse hook payload; blocking to be safe.", file=sys.stderr)
        return 2

    # Delegated agents (backend-engineer, quant-researcher, ...) are not restricted.
    agent_type = payload.get("agent_type")
    if agent_type and agent_type != LEAD:
        return 0

    # Anything running inside an agent worktree is not the lead's own write.
    cwd = payload.get("cwd") or os.getcwd()
    if "/.claude/worktrees/" in _norm(cwd) + "/":
        return 0

    tool_input = payload.get("tool_input") or {}
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not raw:
        return 0

    root = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
    target = raw if os.path.isabs(raw) else os.path.join(root, raw)
    if _is_under(_norm(target), _norm(os.path.join(root, "docs"))):
        return 0

    print(
        f"lead_guard: tech-lead may only write under docs/ (tasks, contracts, progress). "
        f"Blocked: {raw}. Delegate source, test, config and .claude changes to the right agent.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
