"""Analytical, scientific-comparability, and AppTest UI validation for S02-01 Global Market Intelligence."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import requests
from streamlit.testing.v1 import AppTest

from src.global_intelligence import (
    build_siemens_project_table,
    compute_global_data_signature,
    compute_spatial_economics_table,
    get_comparable_charging_series,
    get_comparable_vehicle_series,
    get_iea_projections_table,
    get_national_register_details,
    load_global_intelligence_bundle,
)
from src.page_pdf_controls import STATION_FILTER_INDEPENDENT_PAGES, build_page_pdf_request
from src.report_recorder import ReportCapture

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_PATH = str(REPO_ROOT / "app.py")


def test_source_precedence_and_non_overlapping_totals() -> None:
    bundle = load_global_intelligence_bundle()
    stock = get_comparable_vehicle_series(
        bundle,
        metric_family="ev_stock",
        vehicle_category="passenger_cars",
        powertrain="BEV",
    )
    # Eurostat takes precedence over IEA for Germany 2024 BEV stock (1,651,643 vs IEA 1,700,000; never summed)
    de24 = stock[(stock["country_code"] == "DE") & (stock["year"] == 2024)]
    assert len(de24) == 1
    assert de24.iloc[0]["source_id"] == "eurostat_ev"
    assert float(de24.iloc[0]["value"]) == 1651643.0

    # Non-Eurostat markets come from IEA without any country whitelist
    cn24 = stock[(stock["country_code"] == "CN") & (stock["year"] == 2024)]
    assert len(cn24) == 1
    assert cn24.iloc[0]["source_id"] == "iea_global_ev"

    # Macro-regions must NEVER appear in country-level output, and projections must stay separated
    assert "WORLD" not in set(stock["country_code"])
    assert "EU27" not in set(stock["country_code"])
    assert stock["year"].max() <= 2025

    proj = get_iea_projections_table(bundle, vehicle_category="passenger_cars", powertrain="EV (BEV+PHEV)")
    assert not proj.empty
    assert set(proj["observation_type"]) == {"source_projection"}


def test_charging_comparability_and_bnetza_survival_isolation() -> None:
    bundle = load_global_intelligence_bundle()
    chg = get_comparable_charging_series(bundle, geographic_level="country")
    # DE 2024 comes from IEA disjoint EVSE tiers (120k + 10k + 27k = 157k), NOT BNetzA commissioning survival curve
    de24 = chg[(chg["country_code"] == "DE") & (chg["year"] == 2024)]
    assert len(de24) == 1
    assert de24.iloc[0]["source_id"] == "iea_global_ev"
    assert float(de24.iloc[0]["value"]) == 157000.0

    # National 2026 registers appear on 2026 only, keeping UK chargers distinct from devices
    de26 = chg[(chg["country_code"] == "DE") & (chg["year"] == 2026)]
    gb26 = chg[(chg["country_code"] == "GB") & (chg["year"] == 2026)]
    assert not de26.empty and de26.iloc[0]["source_id"] == "de_bnetza"
    assert not gb26.empty and gb26.iloc[0]["source_id"] == "uk_dft_evci"

    details = get_national_register_details(bundle)
    assert {"DE", "GB", "FR"}.issubset(set(details.keys()))
    assert len(details["GB"]["devices_series"]) >= 10


def test_spatial_economics_ratios_exclude_economic_only_and_preserve_missing() -> None:
    bundle = load_global_intelligence_bundle()
    tbl = compute_spatial_economics_table(bundle, year=2024, vehicle_category="passenger_cars", powertrain="EV (BEV+PHEV)")
    assert not tbl.empty
    # Benin (economic-only in WDI) must NOT be classified as an EV market
    assert "BJ" not in set(tbl["country_code"])

    # Verify exact ratio math on Norway (NO) 2024
    no_row = tbl[tbl["country_code"] == "NO"].iloc[0]
    expected_evs_1k = (no_row["ev_stock"] / no_row["population_total"]) * 1000.0
    assert np.isclose(no_row["evs_per_1000_inhabitants"], expected_evs_1k)
    expected_pts_100k = (no_row["public_charging_points"] / no_row["population_total"]) * 100_000.0
    assert np.isclose(no_row["charging_points_per_100k_inhabitants"], expected_pts_100k)

    # Countries missing charging infrastructure in 2024 keep NaN (never 0)
    missing_chg = tbl[tbl["public_charging_points"].isna()]
    if not missing_chg.empty:
        assert missing_chg["evs_per_charging_point"].isna().all()


def test_siemens_table_and_cache_signature() -> None:
    bundle = load_global_intelligence_bundle()
    s_tbl = build_siemens_project_table(bundle)
    assert len(s_tbl) >= 10
    assert set(s_tbl["project_status"]) == {"announced", "planned", "ongoing", "completed"}
    assert (s_tbl["is_complete_market_record"] == False).all()  # noqa: E712

    sig = compute_global_data_signature()
    assert len(sig) >= 16


def test_global_market_page_renders_offline_in_tr_and_en_with_pdf_request(
    isolated_station_snapshot, monkeypatch
) -> None:
    def _forbid_network(*args, **kwargs):
        raise AssertionError("Dashboard must not make live HTTP requests during rendering")

    monkeypatch.setattr(requests, "get", _forbid_network)
    monkeypatch.setattr(requests.Session, "get", _forbid_network)
    monkeypatch.setenv("DASHBOARD_DEVELOPER_MODE", "false")

    at = AppTest.from_file(APP_PATH, default_timeout=45).run()
    assert not at.exception
    at.session_state["active_nav_page"] = "Global Pazar Analizi"
    at.run()
    assert not at.exception
    assert not at.error
    assert len(at.get("plotly_chart")) >= 4
    assert any(m.label == "EV Pazar Verili Ülke" for m in at.metric)

    # Switch vehicle category to Buses interactively
    at.selectbox(key="gm_vehicle_cat").set_value("buses").run()
    assert not at.exception

    # Switch language to English and verify translation + rendering
    lang_ctrl = next(ctrl for ctrl in at.get("button_group") if ctrl.key == "lang")
    lang_ctrl.set_value("English").run()
    assert not at.exception
    assert any("Countries with EV Market Data" in m.label for m in at.metric)

    # PDF request metadata integrates cleanly and isolates global scope
    assert "Global Pazar Analizi" in STATION_FILTER_INDEPENDENT_PAGES
    cap = ReportCapture(page_id="Global Pazar Analizi")
    cap.record_metric("EV Pazar Verili Ülke", "72", "Doğrulanmış")
    req, h = build_page_pdf_request(
        active_page="Global Pazar Analizi",
        page_title_tr="Global EV Pazar ve Mekânsal Ekonomi Analizi",
        capture=cap,
        ts_display="22.12.2026",
        snapshot_meta={"snapshot_id": "test"},
        global_filter_descriptions=["İl: İstanbul"],
        session_state=dict(at.session_state),
        lang="en",
    )
    assert "İstanbul" not in str(req.scope_filters)
    assert len(h) == 64
