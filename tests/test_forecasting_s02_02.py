"""Focused scientific, integrity, lifecycle, and offline UI tests for S02-02 forecasting."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from src.forecasting.evaluation import (
    record_forecast_vintage,
    run_compatible_country_comparison,
    run_forecast_with_reconciliation,
    run_series_forecast,
)
from src.forecasting.series_catalog import (
    ForecastSeriesSpec,
    advance_periods,
    compute_forecast_data_signature,
    compute_rolling_origin_plan,
    discover_forecast_series,
)
from src.page_pdf_controls import build_page_pdf_request


def test_dynamic_series_discovery_covers_tr_and_global_without_hardcoding() -> None:
    catalog = discover_forecast_series()
    assert catalog, "Expected verified TR and international forecast series."

    sources = {s.source_id for s in catalog}
    assert {"odmd_monthly", "epdk_monthly", "uk_dft_evci", "iea_global_ev", "eurostat_ev"}.issubset(sources)
    assert "de_bnetza" not in sources
    assert "fr_irve" not in sources

    assert all(not s.is_session_demand for s in catalog)

    iea_specs = [s for s in catalog if s.source_id == "iea_global_ev"]
    assert iea_specs
    for sp in iea_specs:
        assert all(int(p) <= 2025 for p in sp.periods)
        if not sp.external_projections.empty:
            assert all(int(p) >= 2030 for p in sp.external_projections["observation_period"].astype(str))


def test_dynamic_2026_2027_and_beyond_without_hardcoded_years(tmp_path: Path) -> None:
    from datetime import datetime, timezone
    from src.global_data.registry import DatasetRegistry

    global_dir = tmp_path / "global"
    demo_dir = tmp_path / "market_demo"
    demo_dir.mkdir(parents=True)

    real_iea = DatasetRegistry().load_active_frame("iea_global_ev")
    assert real_iea is not None
    no_rows = real_iea[
        (real_iea["country_code"] == "NO")
        & (real_iea["metric_name"] == "ev_stock")
        & (real_iea["vehicle_scope"] == "cars_bev")
    ].copy()
    template_row = no_rows[no_rows["observation_type"] == "historical_observed"].sort_values("observation_period").iloc[-1].to_dict()
    base_val = float(template_row["metric_value"])
    extra_rows = []
    for yr, mult in (("2026", 1.12), ("2027", 1.24)):
        r = dict(template_row)
        r["observation_period"] = yr
        r["metric_value"] = base_val * mult
        extra_rows.append(r)
    extended_iea = pd.concat([no_rows, pd.DataFrame(extra_rows)], ignore_index=True)

    reg_tmp = DatasetRegistry(global_dir)
    _state, rep = reg_tmp.commit_validated_frame(
        "iea_global_ev",
        extended_iea,
        dataset_version="iea-test-2027",
        now_utc=datetime(2028, 1, 15, tzinfo=timezone.utc),
    )
    assert rep.valid, rep.errors

    odmd_rows = [
        {
            "period_type": "monthly",
            "period_end": f"{yr}-{m:02d}-28",
            "bev_sales": float(8000 + idx * 450),
            "phev_sales": float(1200 + idx * 40),
            "bev_share_calculated_pct": min(45.0, 12.0 + idx * 0.6),
        }
        for idx, (yr, m) in enumerate([(2025, m) for m in range(1, 13)] + [(2026, m) for m in range(1, 13)] + [(2027, 1), (2027, 2)])
    ]
    (demo_dir / "odmd.json").write_text(json.dumps(odmd_rows), encoding="utf-8")

    catalog = discover_forecast_series(global_dir=global_dir, market_demo_dir=demo_dir)
    no_spec = next(
        s for s in catalog
        if s.country_code == "NO" and s.source_id == "iea_global_ev" and s.metric_id == "ev_stock" and s.powertrain == "BEV"
    )
    tr_spec = next(s for s in catalog if s.country_code == "TR" and s.metric_id == "bev_sales")

    assert no_spec.cutoff_period == "2027"
    assert tr_spec.cutoff_period == "2027-02"
    assert advance_periods(no_spec.cutoff_period, "annual", 3) == ["2028", "2029", "2030"]
    assert advance_periods(tr_spec.cutoff_period, "monthly", 3) == ["2027-03", "2027-04", "2027-05"]


def test_purged_rolling_origin_split_prevents_multistep_overlap() -> None:
    plan_annual = compute_rolling_origin_plan(16, 2, "annual")
    assert plan_annual.eligible
    assert plan_annual.has_independent_holdout
    assert min(plan_annual.holdout_origins) >= max(plan_annual.selection_origins) + 2

    plan_qtr = compute_rolling_origin_plan(48, 4, "quarterly")
    assert plan_qtr.eligible
    assert plan_qtr.evaluation_tier == "validated"
    assert plan_qtr.has_independent_holdout
    assert min(plan_qtr.holdout_origins) >= max(plan_qtr.selection_origins) + 4

    plan_tr_h6 = compute_rolling_origin_plan(22, 6, "monthly")
    assert plan_tr_h6.eligible
    assert plan_tr_h6.evaluation_tier == "exploratory"
    assert not plan_tr_h6.has_independent_holdout


def test_constant_series_mase_undefined_falls_back_to_mae() -> None:
    periods = [str(y) for y in range(2010, 2026)]
    spec = ForecastSeriesSpec(
        series_id="XX:test:const:none:none:annual",
        country_code="XX",
        country_name="Testland",
        source_id="test_source",
        source_label="Test Source",
        source_sha256="abc123",
        dataset_version="v1",
        metric_id="const_metric",
        metric_label="Constant Series",
        unit="Units",
        frequency="annual",
        seasonal_period=None,
        vehicle_category="none",
        powertrain="none",
        value_bounds=(0.0, None),
        is_diffusion_eligible=False,
        is_session_demand=False,
        periods=periods,
        values=np.full(len(periods), 100.0, dtype=float),
        reference_current_period="2025",
        external_projections=pd.DataFrame(),
    )
    res = run_series_forecast(spec, 2)
    assert res.selection_criterion == "mae"
    assert res.selected_model_id == "naive"
    sel_cand = next(c for c in res.candidates if c.is_selected)
    assert sel_cand.selection_mase is None
    assert sel_cand.selection_mae == pytest.approx(0.0)
    assert [p.point_forecast for p in res.forecasts] == pytest.approx([100.0, 100.0])


def test_exploratory_series_suppresses_prediction_intervals() -> None:
    catalog = discover_forecast_series()
    tr_bev = next(s for s in catalog if s.series_id == "TR:odmd_monthly:bev_sales:passenger_cars:BEV:monthly")
    res_tr = run_series_forecast(tr_bev, 6)
    assert res_tr.split_plan.evaluation_tier == "exploratory"
    assert not res_tr.intervals_reliable
    for pt in res_tr.forecasts:
        assert pt.lower_80 is None and pt.upper_80 is None
        assert pt.lower_95 is None and pt.upper_95 is None

    gb_qtr = next(
        s for s in catalog
        if s.country_code == "GB" and s.source_id == "uk_dft_evci" and s.metric_id == "uk_public_charging_devices"
    )
    res_gb = run_series_forecast(gb_qtr, 4)
    assert res_gb.split_plan.evaluation_tier == "validated"
    assert res_gb.intervals_reliable
    for pt in res_gb.forecasts:
        assert pt.lower_95 is not None and pt.upper_95 is not None
        assert pt.lower_80 is not None and pt.upper_80 is not None
        assert 0.0 <= pt.lower_95 <= pt.lower_80 <= pt.point_forecast <= pt.upper_80 <= pt.upper_95


def test_tr_epdk_unpublished_period_nowcast_and_ac_dc_reconciliation() -> None:
    catalog = discover_forecast_series()
    epdk_tot = next(
        s for s in catalog if s.series_id == "TR:epdk_monthly:epdk_monthly_sockets_total:none:none:monthly"
    )
    res = run_forecast_with_reconciliation(epdk_tot, 3, catalog)
    assert res.reconciled_applied
    assert len(res.forecasts) == 3

    # EPDK cutoff is 2026-10 while ODMD reaches 2026-11 => step 1 (2026-11) is unpublished-period estimate
    assert res.forecasts[0].period == "2026-11"
    assert res.forecasts[0].observation_stage == "unpublished_period_estimate"
    assert res.forecasts[1].observation_stage == "future_forecast"
    assert res.forecasts[2].observation_stage == "future_forecast"

    comp_lists = list(res.reconciled_components.values())
    assert len(comp_lists) == 2
    for step_idx, tot_pt in enumerate(res.forecasts):
        tot_val = tot_pt.reconciled_forecast if tot_pt.reconciled_forecast is not None else tot_pt.point_forecast
        comp_sum = sum(c[step_idx].reconciled_forecast or 0.0 for c in comp_lists)
        assert comp_sum == pytest.approx(tot_val, rel=1e-6, abs=1e-4)
        assert all((c[step_idx].reconciled_forecast or 0.0) >= 0.0 for c in comp_lists)


def test_compatible_country_comparison_and_vintage_invalidation(tmp_path: Path) -> None:
    catalog = discover_forecast_series()
    tr_iea_stock = next(
        s
        for s in catalog
        if s.country_code == "TR"
        and s.source_id == "iea_global_ev"
        and s.metric_id == "ev_stock"
        and s.vehicle_category == "passenger_cars"
        and s.powertrain == "BEV"
    )
    comp_df = run_compatible_country_comparison(tr_iea_stock, ["TR", "DE", "NO"], 2, catalog)
    assert set(comp_df["country_code"].unique()) == {"TR", "DE", "NO"}

    res = run_series_forecast(tr_iea_stock, 2)
    pub1, msg1, v1 = record_forecast_vintage(res, root_dir=tmp_path)
    assert pub1 and v1 is not None

    # Same data version does not trigger duplicate retrain
    pub2, _msg2, _v2 = record_forecast_vintage(res, root_dir=tmp_path)
    assert not pub2

    # Changed upstream sha256/dataset_version triggers automatic vintage refresh
    res.spec.source_sha256 = "new_sha_999"
    res.spec.dataset_version = "v_next"
    pub3, _msg3, v3 = record_forecast_vintage(res, root_dir=tmp_path)
    assert pub3 and v3 is not None and v3.trained_on_dataset_version == "v_next"

    # Signature change check
    g1 = tmp_path / "g"
    m1 = tmp_path / "m"
    g1.mkdir()
    m1.mkdir()
    (m1 / "odmd.json").write_text("[]", encoding="utf-8")
    sig_a = compute_forecast_data_signature(global_dir=g1, market_demo_dir=m1)
    (m1 / "odmd.json").write_text("[1]", encoding="utf-8")
    sig_b = compute_forecast_data_signature(global_dir=g1, market_demo_dir=m1)
    assert sig_a != sig_b


def test_forecast_page_apptest_offline_tr_en_and_pdf(isolated_station_snapshot: dict) -> None:
    _ = isolated_station_snapshot
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=45)
    app.run()
    assert len(app.exception) == 0

    app.radio[0].set_value("Pazar ve Talep Tahmini").run()
    assert len(app.exception) == 0
    assert len(app.metric) >= 4
    assert len(app.get("plotly_chart")) >= 2
    assert any("Tahmin CSV" in (btn.label or "") for btn in app.get("download_button"))

    # Verify EN language toggle renders cleanly without exceptions
    lang_radio = next((r for r in app.radio if r.key == "app_lang_radio"), None)
    if lang_radio is not None:
        lang_radio.set_value("EN").run()
        assert len(app.exception) == 0

    from src.report_recorder import ReportCapture

    ss_subset = {
        k: app.session_state[k]
        for k in ("fc_country", "fc_vehicle_cat", "fc_series_id", "fc_horizon")
        if k in app.session_state
    }
    req, state_hash = build_page_pdf_request(
        active_page="Pazar ve Talep Tahmini",
        page_title_tr="Pazar ve Talep Tahmini",
        capture=ReportCapture(page_id="Pazar ve Talep Tahmini"),
        ts_display=None,
        snapshot_meta={},
        global_filter_descriptions=[],
        session_state=ss_subset,
        lang="en",
    )
    assert req.page_title == "Market & Demand Forecasting"
    assert len(req.scope_filters) >= 2
    assert state_hash
