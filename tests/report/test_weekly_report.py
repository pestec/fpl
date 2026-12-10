"""Weekly report renderer: golden file, second team, degradation, formatting, determinism."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

from fpl_intel.report.weekly_report import (
    NA,
    ReportInputs,
    fmt_money,
    fmt_pct,
    fmt_pts,
    render_report,
    write_report,
)
from tests.report.synthetic import make_inputs

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "report" / "weekly_t312597.md"
TABLES = [
    "entry_state",
    "plans",
    "plan_moves",
    "lineup",
    "captain",
    "sim_squad",
    "chip_values",
    "template",
    "card_risk",
    "price_watch",
    "sim_player",
    "players",
    "teams",
    "gameweeks",
    "entry_squad",
]
SECTIONS = [
    "# FPL weekly recommendation",
    "## Squad status and flags",
    "## Transfer paths",
    "## Captain",
    "## XI and bench",
    "## Chip call",
    "## Top-100 ownership",
    "## Known limitations",
]


def test_matches_golden_file():
    md = render_report(make_inputs())
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(md, encoding="utf-8", newline="\n")
    assert md == GOLDEN.read_text(encoding="utf-8")


def test_sections_in_contract_order():
    md = render_report(make_inputs())
    positions = [md.index(s) for s in SECTIONS]
    assert positions == sorted(positions)


def test_header_provenance_and_recommendation_wording():
    md = render_report(make_inputs())
    assert "20261210T090000Z-d312597" in md and "20261210T085000Z-proj" in md
    assert "optimise 1" in md and "params_version" in md
    assert "2026-12-12 11:00 UTC" in md
    assert "recommendation" in md and "never makes transfers" in md
    assert "0001-phase2-gate-attack-rate-misses.md" in md


def test_key_content():
    md = render_report(make_inputs())
    cap = md.split("## Captain")[1].split("## XI")[0]
    assert "| 1 | **Hotel** |" in cap and "balanced" in cap and "bold" in cap
    assert "+9.10" in md and "**+9.10**" in md
    assert "use or lose by GW19" in md  # bboost and 3xc are never recommended
    assert "Unavailable (used GW8)" in md
    assert "BANNED next GW" in md and "Doubtful (75%)" in md
    assert "Nov\\|ember" in md  # pipes escaped
    assert "solver hit its time limit" in md
    assert "(C)" in md and "(V)" in md
    assert "£5.0m" in md and "-4 (1 paid)" in md


def test_risk_appetite_changes_bold_pick():
    cap = render_report(make_inputs(risk_appetite="bold")).split("## Captain")[1]
    assert "**Mike**" in cap and "**Hotel**" not in cap
    cap = render_report(make_inputs(risk_appetite="safe")).split("## Captain")[1]
    assert "**India**" in cap


def test_second_team():
    md = render_report(make_inputs(team_id=99000001))
    assert "team 99000001" in md and "d99000001" in md
    assert "312597" not in md


@pytest.mark.parametrize("table", TABLES)
def test_missing_table_degrades(table):
    inp = dataclasses.replace(make_inputs(), **{table: None})
    md = render_report(inp)
    for s in SECTIONS:
        assert s in md
    assert md == render_report(inp)


@pytest.mark.parametrize(
    ("table", "section"),
    [
        ("plans", "## Transfer paths"),
        ("captain", "## Captain"),
        ("lineup", "## XI and bench"),
        ("chip_values", "## Chip call"),
        ("template", "## Top-100 ownership"),
        ("entry_squad", "## Squad status and flags"),
    ],
)
def test_missing_main_table_says_not_available(table, section):
    md = render_report(dataclasses.replace(make_inputs(), **{table: None}))
    body = md.split(section)[1].split("\n## ")[0]
    assert NA in body


def test_empty_inputs_render():
    md = render_report(ReportInputs())
    assert md.count(NA) >= 6 and "## Known limitations" in md


def test_formatting():
    assert fmt_money(55) == "£5.5m" and fmt_money(100) == "£10.0m" and fmt_money(-1) == "-£0.1m"
    assert fmt_money(5) == "£0.5m" and fmt_money(None) == "-"
    assert fmt_pct(0.1234) == "12.3%" and fmt_pct(0.0) == "0.0%" and fmt_pct(1.0) == "100.0%"
    assert fmt_pts(3.456) == "3.46" and fmt_pts(2) == "2.00" and fmt_pts(None) == "-"


def test_deterministic():
    assert render_report(make_inputs()) == render_report(make_inputs())


def test_write_report(tmp_path, monkeypatch):
    monkeypatch.setenv("FPL_DATA_DIR", str(tmp_path))
    path = write_report("hello\n", "2026-27", 4, 312597, "RUN1")
    assert path == tmp_path / "reports" / "2026-27" / "gw04" / "t312597" / "RUN1.md"
    assert path.read_text(encoding="utf-8") == "hello\n"
    write_report("newer\n", "2026-27", 4, 312597, "RUN2")
    assert (path.parent / "latest.md").read_text(encoding="utf-8") == "newer\n"
    assert path.read_text(encoding="utf-8") == "hello\n"
    assert not list(path.parent.glob("*.tmp"))


def test_load_report_inputs_without_a_decision_run_fails_clearly(tmp_path, monkeypatch):
    from fpl_intel.report.weekly_report import load_report_inputs
    from fpl_intel.transform.gold.runs import GoldNotFound

    monkeypatch.setenv("FPL_DATA_DIR", str(tmp_path))
    with pytest.raises(GoldNotFound, match="no complete decision run for team 99000001"):
        load_report_inputs(99000001)
