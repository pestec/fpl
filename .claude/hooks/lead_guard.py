"""PreToolUse guard for the tech-lead agent: Edit/Write allowed only under docs/.

Reads the hook payload (JSON) on stdin. Exits 0 to allow; exits 2 with a reason on stderr to block,
and Claude Code shows that reason to the agent. Stdlib only.
"""

import json
import os
import sys
from pathlib import Path


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        print("lead_guard: could not parse hook payload; blocking to be safe.", file=sys.stderr)
        return 2

    tool_input = payload.get("tool_input") or {}
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not raw:
        return 0

    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd())
    target = Path(raw)
    if not target.is_absolute():
        target = root / target
    target = target.resolve()

    allowed_roots = [
        (root / "docs").resolve(),
        (Path.home() / ".claude" / "plans").resolve(),
    ]
    if any(target == a or a in target.parents for a in allowed_roots):
        return 0

    print(
        f"lead_guard: tech-lead may only write under docs/ (tasks, contracts, progress). "
        f"Blocked: {raw}. Delegate source, test, config and .claude changes to the right agent.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
