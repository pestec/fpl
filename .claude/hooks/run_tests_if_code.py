import json, subprocess, sys

data = json.load(sys.stdin)
path = (data.get("tool_input") or {}).get("file_path", "").replace("\\", "/")
if not any(p in path for p in ("/src/", "/tests/", "/app-web/")):
    sys.exit(0)  # docs, briefs, ADRs: no tests
r = subprocess.run(["uv", "run", "pytest", "-q", "-x", "-m", "not slow"],
                   capture_output=True, text=True, timeout=170)
if r.returncode != 0:
    print(r.stdout[-3000:] + r.stderr[-1000:], file=sys.stderr)
    sys.exit(2)  # send the failure back to the agent