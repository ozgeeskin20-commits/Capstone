"""Tests for S01-03 Market Intelligence analytics modules."""

import pandas as pd
import pytest

from src.market_intelligence import (
    compute_competition_overview,
    compute_concentration_metrics,
    compute_operator_summary,
    compute_power_technology_summary,
    compute_province_competition,
    compute_province_operator_breakdown,
)
from src.regional_analytics import enrich_with_station_dimension


def _fixture_enriched():
    df = pd.DataFrame(
        [
            {"station_id": "S1", "operator_name": "OpA", "socket_id": "K1", "socket_type_normalized": "DC", "power_kw_normalized": 180.0},
            {"station_id": "S1", "operator_name": "OpA", "socket_id": "K2", "socket_type_normalized": "DC", "power_kw_normalized": 180.0},
            {"station_id": "S2", "operator_name": "OpA", "socket_id": "K3", "socket_type_normalized": "AC", "power_kw_normalized": 22.0},
            {"station_id": "S3", "operator_name": "OpB", "socket_id": "K4", "socket_type_normalized": "DC", "power_kw_normalized": 60.0},
            {"station_id": "S4", "operator_name": "OpC", "socket_id": "K5", "socket_type_normalized": "AC", "power_kw_normalized": 11.0},
            {"station_id": "S5", "operator_name": "OpC", "socket_id": "K6", "socket_type_normalized": None, "power_kw_normalized": None},
            # Socket claimed by two distinct operators -> must be excluded from operator share sum
            {"station_id": "S6", "operator_name": "OpA", "socket_id": "K_CONF", "socket_type_normalized": "AC", "power_kw_normalized": 22.0},
            {"station_id": "S6", "operator_name": "OpB", "socket_id": "K_CONF", "socket_type_normalized": "AC", "power_kw_normalized": 22.0},
        ]
    )
    dim = pd.DataFrame(
        [
            {"station_id": "S1", "province": "İstanbul", "province_source": "address", "latitude": 41.01, "longitude": 28.97},
            {"station_id": "S2", "province": "Ankara", "province_source": "address", "latitude": 39.93, "longitude": 32.85},
            {"station_id": "S3", "province": "İstanbul", "province_source": "address", "latitude": 41.05, "longitude": 29.01},
            {"station_id": "S4", "province": "İzmir", "province_source": "nearest", "latitude": 38.42, "longitude": 27.14},
            {"station_id": "S5", "province": "İstanbul", "province_source": "address", "latitude": 41.02, "longitude": 28.99},
            {"station_id": "S6", "province": "İstanbul", "province_source": "address", "latitude": 41.03, "longitude": 29.00},
        ]
    )
    enriched, _ = enrich_with_station_dimension(df, dim_df=dim)
    return enriched


def test_operator_summary_and_province_breakdown():
    enriched = _fixture_enriched()
    op_df = compute_operator_summary(enriched)
    assert len(op_df) == 3
    # Total unambiguous sockets = 6 (K1..K6; K_CONF excluded)
    assert op_df["unique_sockets"].sum() == 6
    assert op_df["socket_share_pct"].sum() == pytest.approx(100.0, abs=0.1)

    opa = op_df.loc[op_df["operator_name"] == "OpA"].iloc[0]
    assert opa["unique_sockets"] == 3
    assert opa["provinces_served"] == 2  # İstanbul (S1, S6) & Ankara (S2)
    assert opa["dc_share_pct"] == pytest.approx(66.67, abs=0.02)

    ist_ops = compute_province_operator_breakdown(enriched, "34")
    assert set(ist_ops["operator_name"]) == {"OpA", "OpB", "OpC"}


def test_competition_concentration_hhi_cr4_pareto():
    # Exact 50 / 30 / 20 market -> HHI = 2500 + 900 + 400 = 3800
    conc = compute_concentration_metrics(pd.Series([50.0, 30.0, 20.0]))
    assert conc["hhi"] == pytest.approx(3800.0)
    assert conc["cr4"] == pytest.approx(100.0)
    assert conc["top1_share"] == pytest.approx(50.0)

    enriched = _fixture_enriched()
    op_df = compute_operator_summary(enriched)
    metrics, pareto = compute_competition_overview(op_df, basis="unique_sockets")
    assert len(pareto) == 3
    assert pareto["cumulative_share_pct"].iloc[-1] == pytest.approx(100.0, abs=0.1)
    assert 0 < metrics["hhi"] <= 10000.0

    prov_conc = compute_province_competition(enriched, min_sockets=2)
    ist = prov_conc.loc[prov_conc["province_code"] == "34"].iloc[0]
    assert ist["unique_sockets"] == 4
    assert ist["operator_count"] == 3


def test_power_technology_reconciliation_and_density():
    enriched = _fixture_enriched()
    summary, tier_df, stn_tier_df = compute_power_technology_summary(enriched)

    # Unique sockets: K1..K6 + K_CONF = 7
    assert summary["unique_sockets"] == 7
    assert int(tier_df["Soket Sayısı"].sum()) == 7
    assert summary["ultra_fast_sockets_ge150"] == 2
    assert summary["fast_dc_sockets_ge50"] == 3
    # Stations with valid power: S1(360), S2(22), S3(60), S4(11), S6(22) -> 5 stations, max=360 >= 150
    assert summary["stations_ge_150kw"] == 1
    assert summary["max_station_power_kw"] == pytest.approx(360.0)
    assert int(stn_tier_df["İstasyon Sayısı"].sum()) == 5
