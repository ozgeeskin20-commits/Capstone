"""Unit and AppTest checks for the ODMD-EPDK EV Market Demo page."""

from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from src.market_demo_page import (
    build_epdk_comparison,
    filter_odmd_series,
    load_market_demo_data,
)


def test_load_market_demo_data_and_quality_differences():
    odmd_df, epdk_df, quality = load_market_demo_data()
    monthly_df = odmd_df[odmd_df["period_type"] == "monthly"]
    ytd_df = odmd_df[odmd_df["period_type"] == "ytd"]
    # Future-proof: allow new verified months to append without breaking, while keeping strict invariants
    assert len(monthly_df) >= 23
    assert len(monthly_df) == len(ytd_df)
    assert len(monthly_df) == quality["odmd_reports"]
    assert len(odmd_df) == quality["observations"]
    assert len(epdk_df) >= 22
    assert len(epdk_df) == quality["epdk_months"]
    assert (epdk_df["ac"].astype(int) + epdk_df["dc"].astype(int) == epdk_df["sockets"].astype(int)).all()
    assert (epdk_df["power_mw"] > 0).all()
    assert (epdk_df["ev_stock"] > 0).all()

    diffs = quality["cross_check_differences"]
    # All four documented historical source consistency differences remain unaltered
    for expected in (
        ["2025-06", 25864, 25646],
        ["2025-07", 17204, 17225],
        ["2026-08", 11852, 11878],
        ["2026-10", 14813, 14380],
    ):
        assert expected in diffs


def test_monthly_and_ytd_are_strictly_separated():
    odmd_df, _, _ = load_market_demo_data()
    monthly = filter_odmd_series(odmd_df, "monthly", "2025-01", "2025-03")
    ytd = filter_odmd_series(odmd_df, "ytd", "2025-01", "2025-03")
    assert set(monthly["period_type"]) == {"monthly"}
    assert set(ytd["period_type"]) == {"ytd"}
    assert len(monthly) == 3
    assert len(ytd) == 3
    with pytest.raises(ValueError):
        filter_odmd_series(odmd_df, "monthly", "2026-05", "2025-01")


def test_epdk_comparison_keeps_missing_month_as_nan():
    odmd_df, epdk_df, _ = load_market_demo_data()
    # Explicitly drop 2026-11 from epdk_df so this invariant stays deterministic even after 2026-11 EPDK is published
    epdk_without_nov = epdk_df[epdk_df["month"] != "2026-11"].copy()
    comp = build_epdk_comparison(odmd_df, epdk_without_nov, "2026-10", "2026-11").set_index("month")
    assert pd.notna(comp.loc["2026-10", "sockets"])
    assert pd.notna(comp.loc["2026-10", "energy_mwh"])
    # Missing EPDK month must stay NaN (never zero-filled or carried forward)
    assert pd.isna(comp.loc["2026-11", "sockets"])
    assert pd.isna(comp.loc["2026-11", "power_mw"])
    assert pd.isna(comp.loc["2026-11", "energy_mwh"])
    assert pd.isna(comp.loc["2026-11", "ev_stock"])


def test_market_demo_page_renders_in_tr_and_en_and_switches_period(isolated_station_snapshot):
    app_path = str(Path(__file__).resolve().parents[1] / "app.py")
    at = AppTest.from_file(app_path, default_timeout=45)
    at.session_state["active_nav_page"] = "Elektrikli Araç Pazarı"
    at.run()
    assert not at.exception
    # Rich executive layout: 4 KPI cards, 4 non-overlapping charts, dropdown month filters, collapsed details
    assert len(at.metric) == 4
    assert len(at.get("plotly_chart")) == 4
    assert any("Elektrikli Araç Pazarı" in m.value and "(Demo)" not in m.value for m in at.markdown)
    assert any("Son doğrulanan veri:" in m.value and "Otomatik kontrol:" not in m.value for m in at.markdown)
    assert any("Zamanlayıcı Durumu:" in m.value for m in at.markdown)
    assert any("Kaynak tutarlılığı notu" in c.value for c in at.caption)
    assert any("Bu veriler ne söylüyor?" in m.value for m in at.markdown)
    assert any(exp.label == "Veriler ve açıklamalar" for exp in at.expander)

    # Change end month via dropdown selectbox
    at.selectbox(key="market_demo_end_month").set_value("2026-10").run()
    assert not at.exception
    assert any("2026-10" in (m.delta or "") for m in at.metric)

    # English language check
    at_en = AppTest.from_file(app_path, default_timeout=45)
    at_en.session_state["lang"] = "en"
    at_en.session_state["active_nav_page"] = "Elektrikli Araç Pazarı"
    at_en.run()
    assert not at_en.exception
    assert len(at_en.metric) == 4
    assert len(at_en.get("plotly_chart")) == 4
    assert any("Electric Vehicle Market" in m.value and "Demo" not in m.value for m in at_en.markdown)
    assert any("Last verified data:" in m.value and "Scheduled check:" not in m.value for m in at_en.markdown)
    assert any("Scheduler Status:" in m.value for m in at_en.markdown)
