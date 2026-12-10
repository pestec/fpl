"""PostToolUse hook: run only the tests that mirror the edited file.

Contract: reads the hook JSON on stdin; exit 0 = fine, exit 2 + stderr tail = tests failed.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def map_path(path: str) -> str | None:
    """Map an edited file path to a pytest target (relative, posix) or None for nothing."""
    p = path.replace("\\", "/")
    if not p.endswith(".py"):
        return None
    m = re.search(r"/src/fpl_intel/([^/]+)/", p)
    if m:
        return f"tests/{m.group(1)}"
    m = re.search(r"/(tests/[^/]+/.*\.py)$", p)
    if m:
        return m.group(1)
    if re.search(r"/app/", p) and "/tests/" not in p:
        return "tests/app"
    return None


def main() -> int:
    data = json.load(sys.stdin)
    path = (data.get("tool_input") or {}).get("file_path", "")
    target = map_path(path)
    if target is None or not (ROOT / target).exists():
        return 0
    r = subprocess.run(
        ["uv", "run", "pytest", target, "-q", "-x", "-m", "not slow", "-p", "no:cacheprovider"],
        capture_output=True,
        text=True,
        timeout=170,
        cwd=ROOT,
    )
    if r.returncode not in (0, 5):  # 5 = nothing collected
        print(r.stdout[-3000:] + r.stderr[-1000:], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
