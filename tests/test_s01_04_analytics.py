"""Targeted tests for S01-04 advanced analytics, reconciliation, and historical bounds."""

import pandas as pd
import pytest

from src.archive import daily_archive, history
from src.historical_analytics import (
    compute_historical_range_summary,
    compute_operator_historical_growth,
    compute_province_historical_comparison,
    list_operator_capable_days,
)
from src.market_intelligence import (
    compute_competition_overview,
    compute_connector_subtype_analytics,
    compute_operator_summary,
    compute_power_technology_summary,
)
from src.regional_analytics import enrich_with_station_dimension
from src.station_attributes import (
    compute_brand_analytics,
    compute_distribution_company_analytics,
    compute_green_station_analytics,
    compute_service_type_analytics,
)
from tests.test_daily_archive import archive_env, make_payload, write_snapshot
from datetime import datetime, timezone


def _s01_04_fixture():
    # 5 observed stations, 7 unique sockets (including 1 high-power AC=60kW and 1 unknown power)
    df = pd.DataFrame(
        [
            {"station_id": "S1", "operator_name": "OpA", "operator_license_no": "LIC-A", "socket_id": "K1", "socket_type_normalized": "DC", "socket_sub_type": "DC_CCS", "power_kw_normalized": 180.0},
            {"station_id": "S1", "operator_name": "OpA", "operator_license_no": "LIC-A", "socket_id": "K2", "socket_type_normalized": "DC", "socket_sub_type": "DC_CHADEMO", "power_kw_normalized": 50.0},
            {"station_id": "S2", "operator_name": "OpA", "operator_license_no": "LIC-A", "socket_id": "K3", "socket_type_normalized": "AC", "socket_sub_type": "AC_TYPE2", "power_kw_normalized": 60.0},  # High-power AC must NOT count as DC fast
            {"station_id": "S3", "operator_name": "OpB", "operator_license_no": "LIC-B", "socket_id": "K4", "socket_type_normalized": "AC", "socket_sub_type": "AC_TYPE2", "power_kw_normalized": 22.0},
            {"station_id": "S4", "operator_name": "OpC", "operator_license_no": "LIC-C", "socket_id": "K5", "socket_type_normalized": "Çelişkili", "socket_sub_type": "AC_TYPE2", "power_kw_normalized": 180.0},  # Conflicting type must NOT count as DC ultra-fast
            {"station_id": "S5", "operator_name": "OpC", "operator_license_no": "LIC-C", "socket_id": "K6", "socket_type_normalized": "DC", "socket_sub_type": "DC_CCS", "power_kw_normalized": None},
        ]
    )
    # Dimension includes an extra delisted station S_DELISTED that must NOT enter current metrics
    dim = pd.DataFrame(
        [
            {"station_id": "S1", "province": "İstanbul", "province_source": "address", "latitude": 41.01, "longitude": 28.97, "service_type": "HALKA_ACIK", "brand": "Ecojet", "is_green_station": "EVET", "distribution_company": "BEDAŞ", "distribution_company_license_no": "ED/1"},
            {"station_id": "S2", "province": "İstanbul", "province_source": "address", "latitude": 41.02, "longitude": 28.98, "service_type": "HALKA_ACIK", "brand": "ecojet", "is_green_station": "HAYIR", "distribution_company": "BEDAŞ", "distribution_company_license_no": "ED/1"},
            {"station_id": "S3", "province": "Ankara", "province_source": "nearest", "latitude": 39.93, "longitude": 32.85, "service_type": "OZEL", "brand": "Trugo", "is_green_station": "EVET", "distribution_company": "BAŞKENT", "distribution_company_license_no": "ED/2"},
            {"station_id": "S4", "province": "İzmir", "province_source": "address", "latitude": 38.42, "longitude": 27.14, "service_type": None, "brand": None, "is_green_station": None, "distribution_company": None, "distribution_company_license_no": None},
            {"station_id": "S5", "province": "Ankara", "province_source": "address", "latitude": 39.94, "longitude": 32.86, "service_type": "OZEL", "brand": "EcoJet  Plus", "is_green_station": "HAYIR", "distribution_company": "BAŞKENT", "distribution_company_license_no": "ED/2"},
            {"station_id": "S_DELISTED", "province": "Bursa", "province_source": "address", "latitude": 40.19, "longitude": 29.06, "service_type": "HALKA_ACIK", "brand": "DelistedBrand", "is_green_station": "EVET", "distribution_company": "UEDAŞ", "distribution_company_license_no": "ED/3"},
        ]
    )
    enriched, _ = enrich_with_station_dimension(df, dim_df=dim)
    return enriched, dim


def test_station_attributes_temporal_scope_and_reconciliation():
    enriched, _ = _s01_04_fixture()
    assert enriched["station_id"].nunique() == 5
    assert "S_DELISTED" not in set(enriched["station_id"])

    # Public / Private / Unknown reconciliation
    svc_sum, svc_bk, _, _ = compute_service_type_analytics(enriched)
    assert svc_sum["reconciles"] is True
    assert svc_sum["total_stations"] == 5
    assert svc_sum["public_stations"] == 2
    assert svc_sum["private_stations"] == 2
    assert svc_sum["unknown_stations"] == 1
    assert svc_sum["total_sockets"] == 6
    assert int(svc_bk["station_count"].sum()) == 5
    assert int(svc_bk["unique_sockets"].sum()) == 6

    # Green / Non-Green / Unknown reconciliation
    gr_sum, _, gr_prov, _ = compute_green_station_analytics(enriched)
    assert gr_sum["reconciles"] is True
    assert gr_sum["green_stations"] == 2
    assert gr_sum["non_green_stations"] == 2
    assert gr_sum["unknown_stations"] == 1
    assert gr_sum["green_share_all_pct"] == pytest.approx(40.0)
    assert gr_sum["green_share_known_pct"] == pytest.approx(50.0)
    assert len(gr_prov) == 81
    assert int(gr_prov["green_stations"].sum()) == 2

    # Conservative brand normalization: 'Ecojet' & 'ecojet' merge; 'EcoJet  Plus' stays distinct; None -> Bilinmiyor
    br_meta, br_df, _, _ = compute_brand_analytics(enriched)
    assert br_meta["merged_case_groups"] == 1
    assert br_meta["unknown_stations"] == 1
    assert set(br_df["brand_canonical"]) == {"Ecojet", "Trugo", "EcoJet Plus", "Bilinmiyor"}
    assert "DelistedBrand" not in set(br_df["brand_canonical"])

    # EDAŞ reconciliation
    ed_df, _, _ = compute_distribution_company_analytics(enriched)
    assert int(ed_df["unique_stations"].sum()) == 5
    assert int(ed_df["unique_sockets"].sum()) == 6
    assert set(ed_df["license_no"]) == {"ED/1", "ED/2", "Lisans Bilinmiyor"}


def test_dc_fast_condition_excludes_ac_and_conflicting_and_reconciles_tiers():
    enriched, _ = _s01_04_fixture()
    pt_sum, sck_tier_df, _ = compute_power_technology_summary(enriched)

    # K1=180 DC, K2=50 DC, K3=60 AC (NOT DC!), K4=22 AC, K5=180 Çelişkili (NOT DC!), K6=None DC
    assert pt_sum["fast_dc_sockets_ge50"] == 2  # Only K1 & K2
    assert pt_sum["ultra_fast_sockets_ge150"] == 1  # Only K1
    assert int(sck_tier_df["Soket Sayısı"].sum()) == 6  # Reconciles 100%

    sub_info = compute_connector_subtype_analytics(enriched)
    assert sub_info["total_sockets"] == 6
    assert int(sub_info["subtype_summary_df"]["Soket Sayısı"].sum()) == 6

    op_df = compute_operator_summary(enriched)
    conc, _ = compute_competition_overview(op_df, basis="unique_sockets")
    assert conc["denominator_value"] == 6.0
    assert conc["included_operator_count"] == 3


def test_historical_coverage_missing_days_and_operator_bounds(archive_env):
    data_dir, archive_dir = archive_env
    # Day 1 (Nov 25) and Day 3 (Nov 27) leaving Nov 26 missing
    write_snapshot(data_dir, make_payload(20), "20261125_120000_a")
    daily_archive.build_archive(data_dir, now=datetime(2026, 11, 25, 23, tzinfo=timezone.utc))
    write_snapshot(data_dir, make_payload(22), "20261127_120000_b")
    daily_archive.build_archive(data_dir, now=datetime(2026, 11, 27, 23, tzinfo=timezone.utc))

    series = history.daily_series(archive_dir)
    _, meta = compute_historical_range_summary(series)
    assert meta["calendar_days"] == 3
    assert meta["observed_days"] == 2
    assert meta["missing_days"] == 1
    assert meta["station_change"] == 2
    assert meta["periods"]["Günlük"]["supported"] is False
    assert "gözlem yok" in meta["periods"]["Günlük"]["reason"]
    assert meta["periods"]["Aylık (≥30 Gün)"]["supported"] is False
    assert meta["periods"]["Yıllık (≥365 Gün)"]["supported"] is False

    cap_days = list_operator_capable_days(archive_dir)
    assert cap_days == ["2026-11-25", "2026-11-27"]
    op_growth = compute_operator_historical_growth("2026-11-25", "2026-11-27", archive_dir=archive_dir)
    assert op_growth["supported"] is True
    assert op_growth["total_sockets_new"] > op_growth["total_sockets_old"]

    # Static geographic province comparison (make_payload produces station_ids "0".."21")
    dim = pd.DataFrame([{"station_id": str(i), "province": "İstanbul"} for i in range(25)])
    p_comp, p_meta = compute_province_historical_comparison("2026-11-25", "2026-11-27", dim_df=dim, archive_dir=archive_dir)
    assert p_meta["unmatched_new"] == 0
    assert p_comp.iloc[0]["station_net_change"] == 2


def test_daily_change_requires_the_previous_calendar_observation():
    series = pd.DataFrame({
        "date": pd.date_range("2026-12-08", periods=4),
        "station_count": [100, None, 104, 105],
        "socket_count": [200, None, 212, 215],
        "ac_socket_count": [100, None, 105, 106],
        "dc_socket_count": [100, None, 107, 109],
        "total_power_kw": [2000, None, 2300, 2350],
        "observation_available": [True, False, True, True],
    })
    _, gap_meta = compute_historical_range_summary(series, end_date="2026-12-10")
    assert gap_meta["socket_change"] == 12
    assert gap_meta["periods"]["Günlük"]["supported"] is False

    _, next_meta = compute_historical_range_summary(series)
    daily = next_meta["periods"]["Günlük"]
    assert daily["supported"] is True
    assert daily["ref_date"] == "2026-12-10"
    assert daily["target_date"] == "2026-12-11"
    assert daily["socket_diff"] == 3
