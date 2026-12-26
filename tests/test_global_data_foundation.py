"""Offline tests for S02-00 global data foundation, resilience, freshness, and forecast lifecycle."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest
import requests

from src.global_data.adapters.siemens_refs_adapter import (
    CURATED_SIEMENS_PUBLIC_REFERENCES,
    validate_siemens_references,
)
from src.global_data.coverage import compute_global_coverage_matrix
from src.global_data.forecast_lifecycle import (
    ForecastLifecycleManager,
    ForecastVintage,
)
from src.global_data.freshness import assess_source_freshness
from src.global_data.policies import (
    DEFAULT_SOURCE_POLICIES,
    build_update_readiness_matrix,
    get_source_policy,
)
from src.global_data.registry import (
    DatasetRegistry,
    check_remote_release_changed,
    http_get_with_backoff,
)
from src.global_data.schema import (
    FAMILY_A_COLUMNS,
    resolve_country_identifier,
    validate_market_macro_frame,
)


def _sample_macro_df(
    country_code: str = "DE",
    period: str = "2024",
    value: float = 150000.0,
    version: str = "v1",
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "dataset_id": "iea_global_ev_explorer",
                "source_id": "iea_global_ev",
                "country_code": country_code,
                "geographic_level": "country",
                "geographic_id": country_code,
                "observation_period": period,
                "temporal_granularity": "annual",
                "metric_name": "ev_stock",
                "metric_value": value,
                "unit": "Vehicles",
                "vehicle_scope": "cars_bev",
                "charging_scope": "none",
                "observation_type": "historical_observed",
                "source_url": "https://www.iea.org/data-and-statistics/data-tools/global-ev-data-explorer",
                "retrieved_at": "2026-12-17T10:00:00+00:00",
                "published_at": "2026-05-01",
                "quality_flag": "verified",
                "license": "CC BY 4.0",
                "dataset_version": version,
            }
        ],
        columns=list(FAMILY_A_COLUMNS),
    )


def test_schema_rejects_missing_values_inconsistent_units_and_duplicates() -> None:
    bad_nan = _sample_macro_df()
    bad_nan.loc[0, "metric_value"] = None
    rep_nan = validate_market_macro_frame(bad_nan, now_utc=datetime(2026, 12, 17, tzinfo=timezone.utc))
    assert not rep_nan.valid
    assert any("missing or non-numeric" in e for e in rep_nan.errors)

    row1 = _sample_macro_df(period="2023", value=100.0)
    row2 = _sample_macro_df(period="2024", value=120.0)
    row2.loc[0, "unit"] = "MW"
    rep_unit = validate_market_macro_frame(
        pd.concat([row1, row2], ignore_index=True),
        now_utc=datetime(2026, 12, 17, tzinfo=timezone.utc),
    )
    assert not rep_unit.valid
    assert any("Inconsistent units" in e for e in rep_unit.errors)

    dup = pd.concat([_sample_macro_df(), _sample_macro_df()], ignore_index=True)
    rep_dup = validate_market_macro_frame(dup, now_utc=datetime(2026, 12, 17, tzinfo=timezone.utc))
    assert not rep_dup.valid
    assert any("duplicate" in e.lower() for e in rep_dup.errors)


def test_schema_rejects_future_historical_periods_dynamically() -> None:
    future_hist = _sample_macro_df(period="2028")
    rep = validate_market_macro_frame(future_hist, now_utc=datetime(2026, 12, 17, tzinfo=timezone.utc))
    assert not rep.valid
    assert any("future periods" in e for e in rep.errors)

    # Projections into 2030 are allowed
    proj = future_hist.copy()
    proj.loc[0, "observation_type"] = "source_projection"
    proj.loc[0, "observation_period"] = "2030"
    assert validate_market_macro_frame(proj, now_utc=datetime(2026, 12, 17, tzinfo=timezone.utc)).valid


def test_resolve_country_identifier_preserves_macro_regions() -> None:
    assert resolve_country_identifier("Turkey") == ("TR", "country")
    assert resolve_country_identifier("Türkiye") == ("TR", "country")
    assert resolve_country_identifier("Brazil") == ("BR", "country")
    assert resolve_country_identifier("Rest of the world") == ("ROW", "macro_region")
    assert resolve_country_identifier("EU27") == ("EU27", "macro_region")


def test_registry_preserves_last_validated_dataset_on_validation_and_fetch_failures(tmp_path: Path) -> None:
    reg = DatasetRegistry(tmp_path)
    valid_df = _sample_macro_df(period="2024", value=500.0, version="2026.1")
    state1, rep1 = reg.commit_validated_frame("iea_global_ev", valid_df, dataset_version="2026.1")
    assert rep1.valid
    assert state1.status == "ok"
    original_sha = state1.sha256

    # Re-committing identical bytes marks verified_unchanged without creating false revision
    state_same, _ = reg.commit_validated_frame("iea_global_ev", valid_df, dataset_version="2026.1")
    assert state_same.status == "unchanged_remote"
    assert state_same.sha256 == original_sha
    assert state_same.revision_history == []

    # Invalid dataset must NOT overwrite active validated snapshot and must record alert
    invalid_df = _sample_macro_df(period="2024", value=-10.0, version="2026.2")
    state_bad, rep_bad = reg.commit_validated_frame("iea_global_ev", invalid_df, dataset_version="2026.2")
    assert not rep_bad.valid
    assert state_bad.status == "validation_failed_retained_previous"
    assert state_bad.sha256 == original_sha
    assert state_bad.alert_required is True
    active = reg.load_active_frame("iea_global_ev")
    assert active is not None and float(active.loc[0, "metric_value"]) == 500.0

    # Network failure retains prior valid dataset and logs alert
    state_err = reg.record_fetch_failure("iea_global_ev", "HTTP 503 upstream unavailable")
    assert state_err.status == "fetch_failed_retained_previous"
    assert state_err.sha256 == original_sha
    alerts = (tmp_path / "alerts.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(alerts) == 2

    # Valid new version archives prior revision cleanly and changes cache key
    key_before = reg.compute_cache_key(["iea_global_ev"])
    valid_v2 = _sample_macro_df(period="2024", value=550.0, version="2026.2")
    state_v2, rep_v2 = reg.commit_validated_frame("iea_global_ev", valid_v2, dataset_version="2026.2")
    assert rep_v2.valid and state_v2.status == "ok"
    assert len(state_v2.revision_history) == 1
    assert reg.compute_cache_key(["iea_global_ev"]) != key_before


def test_http_backoff_and_conditional_head_check() -> None:
    resp_429 = MagicMock(status_code=429, headers={"Retry-After": "0"})
    resp_ok = MagicMock(status_code=200, headers={})
    resp_ok.raise_for_status = MagicMock()
    sess = MagicMock()
    sess.get.side_effect = [resp_429, resp_ok]

    slept = []
    out = http_get_with_backoff("https://example.org/data", session=sess, sleep_fn=slept.append)
    assert out is resp_ok
    assert slept == [0.0]

    # 304 Not Modified avoids download
    head_304 = MagicMock(status_code=304, headers={})
    sess.head.return_value = head_304
    st = reg_state = type("S", (), {"etag": '"abc"', "last_modified": None, "sha256": "deadbeef"})()
    changed, _ = check_remote_release_changed("https://example.org/data", reg_state, session=sess)
    assert changed is False


def test_freshness_honest_classifications(tmp_path: Path) -> None:
    reg = DatasetRegistry(tmp_path)
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    # Static benchmark
    f_urban = assess_source_freshness(get_source_policy("urbanev"), None, now_utc=now)
    assert f_urban.category == "static_research_benchmark"
    assert f_urban.ci_automation_verified is False

    # Unverified open API source before ingestion
    f_wb = assess_source_freshness(get_source_policy("worldbank_wdi"), None, now_utc=now)
    assert f_wb.category == "not_yet_ingested"
    assert f_wb.ci_automation_verified is False

    # Delayed source publication
    old_wb = _sample_macro_df(country_code="BR", period="2023", value=100.0)
    old_wb["source_id"] = "worldbank_wdi"
    st_wb, _ = reg.commit_validated_frame("worldbank_wdi", old_wb, dataset_version="wb-2023", now_utc=now)
    f_wb_delayed = assess_source_freshness(get_source_policy("worldbank_wdi"), st_wb, now_utc=now)
    assert f_wb_delayed.category == "delayed_source_publication"

    # Failed update retains fallback honesty
    st_wb_fail = reg.record_fetch_failure("worldbank_wdi", "timeout", now_utc=now)
    f_wb_fail = assess_source_freshness(get_source_policy("worldbank_wdi"), st_wb_fail, now_utc=now)
    assert f_wb_fail.category == "failed_update_using_last_valid"
    assert f_wb_fail.has_validated_data is True


def test_forecast_lifecycle_retrain_invalidation_and_deterioration_block(tmp_path: Path) -> None:
    reg = DatasetRegistry(tmp_path)
    df = _sample_macro_df(country_code="TR", period="2024", value=1000.0, version="v1")
    st1, _ = reg.commit_validated_frame("iea_global_ev", df, dataset_version="v1")

    fm = ForecastLifecycleManager(tmp_path)
    assert fm.needs_retrain(st1, "TR", "ev_stock") is True

    v1 = ForecastVintage(
        forecast_vintage_id="fv-1",
        source_id="iea_global_ev",
        country_code="TR",
        target_metric="ev_stock",
        temporal_granularity="annual",
        model_name="DampedETS",
        trained_on_dataset_version=st1.dataset_version or "",
        trained_on_sha256=st1.sha256 or "",
        trained_on_period_max="2024",
        backtest_mae=50.0,
        baseline_mae=80.0,
        backtest_smape=5.0,
        status="pending",
        created_at_utc="2026-12-17T10:00:00+00:00",
    )
    ok, _ = fm.publish_vintage(v1)
    assert ok is True
    # Unchanged dataset must NOT retrain on rerun
    assert fm.needs_retrain(st1, "TR", "ev_stock") is False

    # Updating dataset triggers retrain
    df2 = _sample_macro_df(country_code="TR", period="2025", value=1200.0, version="v2")
    st2, _ = reg.commit_validated_frame("iea_global_ev", df2, dataset_version="v2")
    assert fm.needs_retrain(st2, "TR", "ev_stock") is True

    # Deteriorated model accuracy is blocked and v1 remains active
    v2_bad = ForecastVintage(
        forecast_vintage_id="fv-2",
        source_id="iea_global_ev",
        country_code="TR",
        target_metric="ev_stock",
        temporal_granularity="annual",
        model_name="DampedETS",
        trained_on_dataset_version=st2.dataset_version or "",
        trained_on_sha256=st2.sha256 or "",
        trained_on_period_max="2025",
        backtest_mae=75.0,  # >20% worse than v1's 50.0
        baseline_mae=80.0,
        backtest_smape=8.0,
        status="pending",
        created_at_utc="2026-12-17T11:00:00+00:00",
    )
    ok2, reason = fm.publish_vintage(v2_bad)
    assert ok2 is False
    assert "deteriorated" in reason.lower()
    active = fm.get_active_vintage("iea_global_ev", "TR", "ev_stock")
    assert active is not None and active.forecast_vintage_id == "fv-1"


def test_dynamic_coverage_matrix_and_readiness_without_pilot_restrictions(tmp_path: Path) -> None:
    reg = DatasetRegistry(tmp_path)
    # Feed 9 annual years for JP (non-European global market) and 3 years for BR
    jp_rows = pd.concat(
        [_sample_macro_df(country_code="JP", period=str(yr), value=1000.0 + yr) for yr in range(2016, 2025)],
        ignore_index=True,
    )
    br_rows = pd.concat(
        [_sample_macro_df(country_code="BR", period=str(yr), value=200.0 + yr) for yr in range(2022, 2025)],
        ignore_index=True,
    )
    reg.commit_validated_frame("iea_global_ev", pd.concat([jp_rows, br_rows], ignore_index=True), dataset_version="2025")
    reg.commit_validated_records_json(
        "siemens_refs",
        CURATED_SIEMENS_PUBLIC_REFERENCES,
        dataset_version="refs-1",
        latest_observation_date="2024-09-16",
        validator=validate_siemens_references,
    )

    cov = compute_global_coverage_matrix(
        reg,
        tr_repo_root=Path(__file__).resolve().parents[1],
        research_cache_countries={"urbanev": {"CN"}},
    )
    by_code = cov.set_index("country_code")

    assert bool(by_code.loc["JP", "level_1_global_intelligence"]) is True
    assert bool(by_code.loc["JP", "level_2_detailed_country"]) is True
    assert bool(by_code.loc["BR", "level_1_global_intelligence"]) is True
    assert bool(by_code.loc["BR", "level_2_detailed_country"]) is False
    assert bool(by_code.loc["DE", "level_3_siemens_commercial"]) is True
    assert bool(by_code.loc["CN", "level_4_operational_forecasting"]) is True
    assert bool(by_code.loc["TR", "level_5_turkiye_detailed"]) is True

    matrix = build_update_readiness_matrix(registry=reg, tr_data_root=Path(__file__).resolve().parents[1])
    assert {r["source_id"] for r in matrix} == set(DEFAULT_SOURCE_POLICIES.keys())
