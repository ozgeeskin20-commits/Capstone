"""Tests for Phase A regional analytics, offline Türkiye GeoJSON maps, and Market Overview KPIs."""

import pandas as pd
import pytest

from src.map_views import (
    CHOROPLETH_METRICS,
    GEOJSON_PROVENANCE,
    build_province_choropleth,
    build_station_location_map,
    load_and_validate_turkey_geojson,
)
from src.metrics import compute_kpis
from src.regional_analytics import (
    PROVINCE_CODE_TO_NAME,
    build_station_map_frame,
    compute_operator_province_presence,
    compute_province_summary,
    enrich_with_station_dimension,
    province_name_to_code,
    reconcile_regional_and_national,
)


def _sample_socket_rows() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "station_id": "ST-1",
                "station_name": "İstasyon İstanbul",
                "operator_name": "ZES",
                "socket_id": "SCK-1",
                "socket_type_normalized": "DC",
                "power_kw_normalized": 120.0,
            },
            {
                "station_id": "ST-1",
                "station_name": "İstasyon İstanbul",
                "operator_name": "ZES",
                "socket_id": "SCK-2",
                "socket_type_normalized": "AC",
                "power_kw_normalized": 22.0,
            },
            {
                "station_id": "ST-2",
                "station_name": "İstasyon Ankara",
                "operator_name": "EŞARJ",
                "socket_id": "SCK-3",
                "socket_type_normalized": "DC",
                "power_kw_normalized": 180.0,
            },
            {
                "station_id": "ST-3",
                "station_name": "İstasyon Çakışma",
                "operator_name": "ZES",
                "socket_id": "SCK-4",
                "socket_type_normalized": "AC",
                "power_kw_normalized": 11.0,
            },
            {
                "station_id": "ST-4",
                "station_name": "İstasyon Soketsiz",
                "operator_name": "TRUGO",
                "socket_id": None,
                "socket_type_normalized": None,
                "power_kw_normalized": None,
            },
            {
                "station_id": "ST-5",
                "station_name": "İstasyon İzmir",
                "operator_name": "ZES",
                "socket_id": "SCK-5",
                "socket_type_normalized": "DC",
                "power_kw_normalized": 60.0,
            },
        ]
    )


def _sample_dim_rows() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "station_id": "ST-1",
                "province": "İstanbul",
                "province_source": "address",
                "latitude": 41.01,
                "longitude": 28.97,
                "service_type": "HALKA_ACIK",
                "brand": "ZES",
                "is_green_station": "Evet",
                "distribution_company": "BEDAŞ",
                "first_seen": "2026-11-25",
                "last_seen": "2026-12-06",
            },
            {
                "station_id": "ST-2",
                "province": "Ankara",
                "province_source": "nearest",
                "latitude": 39.93,
                "longitude": 32.85,
                "service_type": None,
                "brand": "EŞARJ",
                "is_green_station": None,
                "distribution_company": "BAŞKENT",
                "first_seen": "2026-11-25",
                "last_seen": "2026-12-06",
            },
            # Conflicting duplicate for ST-3 -> must become ambiguous instead of picking arbitrary first
            {
                "station_id": "ST-3",
                "province": "Bursa",
                "province_source": "address",
                "latitude": 40.19,
                "longitude": 29.06,
                "service_type": "OZEL",
                "brand": "ZES",
                "is_green_station": "Hayır",
                "distribution_company": "UEDAŞ",
                "first_seen": "2026-11-25",
                "last_seen": "2026-12-06",
            },
            {
                "station_id": "ST-3",
                "province": "Kocaeli",
                "province_source": "address",
                "latitude": 40.76,
                "longitude": 29.92,
                "service_type": "OZEL",
                "brand": "ZES",
                "is_green_station": "Hayır",
                "distribution_company": "SEDAŞ",
                "first_seen": "2026-11-25",
                "last_seen": "2026-12-06",
            },
            {
                "station_id": "ST-4",
                "province": "İzmir",
                "province_source": "address",
                "latitude": 38.42,
                "longitude": 27.14,
                "service_type": "HALKA_ACIK",
                "brand": "TRUGO",
                "is_green_station": None,
                "distribution_company": "GDZ",
                "first_seen": "2026-11-25",
                "last_seen": "2026-12-06",
            },
            # Outside Türkiye bounds + unresolved province
            {
                "station_id": "ST-5",
                "province": None,
                "province_source": None,
                "latitude": 10.0,
                "longitude": 10.0,
                "service_type": None,
                "brand": None,
                "is_green_station": None,
                "distribution_company": None,
                "first_seen": "2026-11-25",
                "last_seen": "2026-12-06",
            },
        ]
    )


def test_geojson_validation_and_provenance():
    assert GEOJSON_PROVENANCE["license"] == "Apache-2.0"
    assert len(GEOJSON_PROVENANCE["sha256"]) == 64

    geojson = load_and_validate_turkey_geojson()
    assert geojson["type"] == "FeatureCollection"
    features = geojson["features"]
    assert len(features) == 81

    feature_ids = {f["id"] for f in features}
    assert feature_ids == set(PROVINCE_CODE_TO_NAME.keys())
    assert province_name_to_code("Afyonkarahisar") == "03"
    assert province_name_to_code("Afyon") == "03"
    assert province_name_to_code("İstanbul") == "34"


def test_enrichment_province_summary_and_reconciliation():
    df = _sample_socket_rows()
    dim_df = _sample_dim_rows()

    enriched, quality = enrich_with_station_dimension(
        df,
        dim_df=dim_df,
        snapshot_meta={"timestamp_utc": "2026-12-06T17:27:12+00:00"},
    )
    assert len(enriched) == len(df)
    assert quality["duplicate_dim_station_ids"] == 1
    assert quality["snapshot_date"] == "2026-12-06"

    st3_status = enriched.loc[enriched["station_id"] == "ST-3", "geographic_match_status"].iloc[0]
    st5_status = enriched.loc[enriched["station_id"] == "ST-5", "geographic_match_status"].iloc[0]
    assert st3_status == "ambiguous"
    assert st5_status == "unmatched"

    st2_src = enriched.loc[enriched["station_id"] == "ST-2", "province_source"].iloc[0]
    assert st2_src == "nearest"

    # Full 81-province summary
    summary_all = compute_province_summary(enriched, include_all_provinces=True)
    assert len(summary_all) == 81
    assert set(summary_all["province_code"]) == set(PROVINCE_CODE_TO_NAME.keys())

    # National vs filtered scope share distinction
    # Sample has 5 total unique sockets (SCK-1..SCK-5) and 3 DC sockets; Ankara has 1 DC socket
    dc_only = enriched[enriched["socket_type_normalized"] == "DC"]
    summary_dc = compute_province_summary(dc_only, baseline_df=enriched, include_all_provinces=False)
    ank_row = summary_dc.loc[summary_dc["province_code"] == "06"].iloc[0]
    assert ank_row["unique_sockets"] == 1
    assert ank_row["socket_share_national_pct"] == pytest.approx(20.0)
    assert ank_row["socket_share_filtered_pct"] == pytest.approx(100.0 / 3.0, abs=0.02)

    reconcile = reconcile_regional_and_national(enriched, summary_all)
    assert reconcile["all_reconciled"] is True
    assert reconcile["national_stations"] == 5
    assert reconcile["regional_stations"] == 3
    assert reconcile["unassigned_stations"] == 2
    assert reconcile["national_sockets"] == 5
    assert reconcile["regional_sockets"] == 3
    assert reconcile["unassigned_sockets"] == 2

    zes_presence = compute_operator_province_presence(enriched, "ZES")
    assert len(zes_presence) == 81
    ist_zes = zes_presence.loc[zes_presence["province_code"] == "34"].iloc[0]
    assert ist_zes["unique_stations"] == 1
    assert ist_zes["unique_sockets"] == 2


def test_station_map_frame_and_offline_plotly_maps():
    df = _sample_socket_rows()
    dim_df = _sample_dim_rows()
    enriched, _ = enrich_with_station_dimension(df, dim_df=dim_df)

    # ST-5 has out-of-bounds coordinates (10.0, 10.0), so 4 valid mapped stations remain
    station_frame = build_station_map_frame(enriched)
    assert len(station_frame) == 4
    assert station_frame["station_id"].nunique() == 4

    ank = station_frame.loc[station_frame["station_id"] == "ST-2"].iloc[0]
    assert ank["service_type"] == "Bilinmiyor"
    assert ank["is_green_station"] == "Bilinmiyor"

    geojson = load_and_validate_turkey_geojson()
    summary = compute_province_summary(enriched, include_all_provinces=True)
    summary["operator_sockets"] = summary["unique_sockets"]

    for label, meta in CHOROPLETH_METRICS.items():
        fig = build_province_choropleth(summary, geojson, label, meta["col"], compact=False)
        assert fig is not None and len(fig.data) >= 1

    fig_scatter = build_station_location_map(station_frame, geojson, show_density=False)
    assert len(fig_scatter.data) >= 2

    fig_density = build_station_location_map(station_frame, geojson, show_density=True)
    assert len(fig_density.data) == 2


def test_compute_kpis_phase_a_metrics():
    df = _sample_socket_rows()
    kpis = compute_kpis(df)
    assert kpis["unique_stations"] == 5
    assert kpis["stations_with_sockets"] == 4
    assert kpis["unique_sockets"] == 5
    assert kpis["dc_socket_count"] == 3
    assert kpis["ac_socket_count"] == 2
    assert kpis["dc_share_pct"] == pytest.approx(60.0)
    assert kpis["avg_valid_power_kw"] == pytest.approx(78.6)
    assert kpis["total_socket_power_kw"] == pytest.approx(393.0)
