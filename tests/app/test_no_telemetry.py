"""Guard: Streamlit usage-stats telemetry stays off (no trackers)."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_config_disables_usage_stats():
    cfg = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert cfg["browser"]["gatherUsageStats"] is False


def test_make_app_disables_usage_stats():
    lines = (ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
    run = [ln for ln in lines if "streamlit run" in ln]
    assert len(run) == 1
    assert "--browser.gatherUsageStats false" in run[0]
