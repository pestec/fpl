import importlib.util
from pathlib import Path

HOOK = Path(__file__).resolve().parents[2] / ".claude" / "hooks" / "run_tests_if_code.py"
spec = importlib.util.spec_from_file_location("hook", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def test_src_maps_to_package_tests():
    assert hook.map_path("C:\\x\\repo\\src\\fpl_intel\\ingest\\fpl.py") == "tests/ingest"
    assert hook.map_path("/r/src/fpl_intel/optimise/a/b.py") == "tests/optimise"


def test_test_file_maps_to_itself():
    assert hook.map_path("/r/tests/sim/test_x.py") == "tests/sim/test_x.py"


def test_app_maps_to_tests_app():
    assert hook.map_path("/r/app/pages/0_Plan.py") == "tests/app"


def test_other_files_run_nothing():
    for p in ("/r/docs/a.md", "/r/config/rules.yaml", "/r/.claude/hooks/x.md", "/r/Makefile"):
        assert hook.map_path(p) is None
