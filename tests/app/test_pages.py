"""Page smoke tests with streamlit.testing.v1.AppTest on the recorded fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[2] / "app"
PAGES = [
    "Home.py",
    "pages/1_My_squad.py",
    "pages/2_Player_explorer.py",
    "pages/3_Fixtures.py",
]


@pytest.fixture(autouse=True)
def _fixtures_source(monkeypatch, tmp_path):
    monkeypatch.setenv("FPL_APP_SOURCE", "fixtures")
    monkeypatch.setenv("FPL_DATA_DIR", str(tmp_path))


def run(page: str) -> AppTest:
    at = AppTest.from_file(str(APP / page), default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def captions(at: AppTest) -> str:
    return " ".join(c.value for c in at.caption)


@pytest.mark.parametrize("page", PAGES)
def test_page_runs_and_shows_source(page):
    at = run(page)
    text = captions(at) + " ".join(m.value for m in at.markdown)
    assert "recorded fixtures (GW13)" in text
    assert "never acts on your FPL account" in text


def test_entry_squad_has_15_rows_and_pending_prices():
    at = run("pages/1_My_squad.py")
    df = at.dataframe[0].value
    assert len(df) == 15
    assert set(df["purchase price"]) == {"pending (T5)"}
    assert set(df["sell price"]) == {"pending (T5)"}
    assert list(df["slot"]) == list(range(1, 16))
    assert list(df["role"]).count("captain") == 1
    assert list(df["role"]).count("vice") == 1
    assert list(df["lineup"]).count("XI") == 11


def test_player_explorer_filters_change_row_count():
    at = run("pages/2_Player_explorer.py")
    total = len(at.dataframe[0].value)
    assert total == 50
    at.multiselect(key="positions").select("GKP").run()
    assert not at.exception
    gkp = len(at.dataframe[0].value)
    assert 0 < gkp < total
    assert set(at.dataframe[0].value["position"]) == {"GKP"}
    at.multiselect(key="clubs").select("ARS").run()
    assert not at.exception
    assert len(at.dataframe[0].value) <= gkp


def test_player_explorer_price_filter():
    at = run("pages/2_Player_explorer.py")
    total = len(at.dataframe[0].value)
    lo, hi = at.slider(key="price").value
    at.slider(key="price").set_value((lo, hi - 1.0)).run()
    assert not at.exception
    assert 0 < len(at.dataframe[0].value) < total


def test_player_chart_renders_for_player_with_history():
    at = run("pages/2_Player_explorer.py")
    assert len(at.get("vega_lite_chart")) == 3  # points, xG/xA, minutes
    assert any("matches" in c.value for c in at.caption)


def test_fixtures_filters_change_row_count():
    at = run("pages/3_Fixtures.py")
    assert len(at.dataframe[0].value) == 380
    at.multiselect(key="clubs").select("ARS").run()
    assert not at.exception
    arsenal = len(at.dataframe[0].value)
    assert arsenal == 38
    at.slider(key="gws").set_value((1, 5)).run()
    assert not at.exception
    assert len(at.dataframe[0].value) == 5


def test_fixtures_show_results_for_finished_only():
    at = run("pages/3_Fixtures.py")
    df = at.dataframe[0].value
    early = df[df["gw"] <= 12]
    late = df[df["gw"] >= 14]
    assert (early["result"] != "").all()
    assert (late["result"] == "").all()


def test_entry_squad_empty_state(monkeypatch):
    from fpl_intel.report import data_access as da

    empty = da.entry_squad().clear()
    monkeypatch.setattr(da, "entry_squad", lambda: empty)
    at = AppTest.from_file(str(APP / "pages/1_My_squad.py"), default_timeout=30).run()
    assert not at.exception
    assert any("No squad stored" in i.value for i in at.info)
    assert len(at.dataframe) == 0
