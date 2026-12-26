"""Offline adapter tests for TR projection, World Bank v2, IEA, EAFO, and Siemens references."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

from src.global_data.adapters.eafo_adapter import normalize_eafo_dataframe
from src.global_data.adapters.iea_adapter import normalize_iea_dataframe
from src.global_data.adapters.siemens_refs_adapter import (
    CURATED_SIEMENS_PUBLIC_REFERENCES,
    validate_siemens_references,
)
from src.global_data.adapters.tr_macro_adapter import project_tr_market_demo_to_family_a
from src.global_data.adapters.worldbank_adapter import (
    fetch_worldbank_dataset,
    normalize_worldbank_indicator_payload,
    parse_worldbank_countries,
)
from src.global_data.schema import validate_market_macro_frame

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_tr_macro_adapter_projects_epdk_and_odmd_without_mixing_ytd_or_stock() -> None:
    df = project_tr_market_demo_to_family_a(REPO_ROOT / "data" / "market_demo")
    rep = validate_market_macro_frame(df, now_utc=datetime(2026, 12, 17, tzinfo=timezone.utc))
    assert rep.valid, rep.errors
    assert rep.countries == ["TR"]

    odmd_bev = df[(df["source_id"] == "odmd_monthly") & (df["metric_name"] == "bev_sales")]
    # Single-month records only (23 months), never summed with YTD
    assert len(odmd_bev) == 23
    assert odmd_bev["observation_period"].max() == "2026-11"

    epdk_sockets = df[(df["source_id"] == "epdk_monthly") & (df["metric_name"] == "charging_sockets")]
    # Preserves 22 observed months (does not fabricate missing 2026-11)
    assert len(epdk_sockets) == 22
    assert "2026-11" not in set(epdk_sockets["observation_period"])


def test_worldbank_adapter_filters_aggregates_and_preserves_missing_nulls() -> None:
    countries_payload = [
        {"page": 1},
        [
            {"id": "WLD", "iso2Code": "1W", "name": "World", "region": {"id": "NA", "value": "Aggregates"}},
            {"id": "TUR", "iso2Code": "TR", "name": "Turkiye", "region": {"id": "ECS", "value": "Europe & Central Asia"}},
            {"id": "BRA", "iso2Code": "BR", "name": "Brazil", "region": {"id": "LCN", "value": "Latin America & Caribbean"}},
        ],
    ]
    catalog = parse_worldbank_countries(countries_payload)
    assert set(catalog.keys()) == {"TUR", "BRA"}

    ind_payload = [
        {"lastupdated": "2026-07-01"},
        [
            {"countryiso3code": "TUR", "date": "2024", "value": 85500000},
            {"countryiso3code": "BRA", "date": "2024", "value": None},  # Missing must remain absent
            {"countryiso3code": "WLD", "date": "2024", "value": 8100000000},
        ],
    ]
    df = normalize_worldbank_indicator_payload(
        "SP.POP.TOTL", ind_payload, catalog, dataset_version="wb-2026-07-01"
    )
    assert len(df) == 1
    assert df.loc[0, "country_code"] == "TR"
    assert validate_market_macro_frame(df, now_utc=datetime(2026, 12, 17, tzinfo=timezone.utc)).valid

    # End-to-end mocked live fetch wrapper
    sess = MagicMock()
    r_cnt = MagicMock(status_code=200, headers={})
    r_cnt.json.return_value = countries_payload
    r_ind = MagicMock(status_code=200, headers={})
    r_ind.json.return_value = ind_payload
    sess.get.side_effect = [r_cnt, r_ind]
    live_df = fetch_worldbank_dataset(indicators=("SP.POP.TOTL",), session=sess)
    assert len(live_df) == 1


def test_iea_and_eafo_adapters_normalize_globally_and_keep_projections_separate() -> None:
    raw_iea = pd.DataFrame(
        [
            {"region": "Norway", "category": "Historical", "parameter": "EV stock", "mode": "Cars", "powertrain": "BEV", "year": 2024, "unit": "Vehicles", "value": 780000},
            {"region": "Norway", "category": "Projections-STEPS", "parameter": "EV stock", "mode": "Cars", "powertrain": "BEV", "year": 2030, "unit": "Vehicles", "value": 1400000},
            {"region": "Rest of the world", "category": "Historical", "parameter": "Charging points", "mode": "EV", "powertrain": "Public fast", "year": 2024, "unit": "Charging points", "value": 52000},
        ]
    )
    iea_df = normalize_iea_dataframe(raw_iea, dataset_version="iea-2025")
    assert validate_market_macro_frame(iea_df, now_utc=datetime(2026, 12, 17, tzinfo=timezone.utc)).valid
    assert set(iea_df["observation_type"]) == {"historical_observed", "source_projection"}
    assert set(iea_df["geographic_level"]) == {"country", "macro_region"}

    raw_eafo = pd.DataFrame(
        [
            {"country": "Netherlands", "period": "2024", "metric": "recharging_points", "power_category": "dc_150_350kw", "unit": "recharging_points", "value": 4200},
            {"country": "Turkiye", "period": "2024", "metric": "recharging_points", "power_category": "dc_all", "unit": "recharging_points", "value": 10200},
        ]
    )
    eafo_df = normalize_eafo_dataframe(raw_eafo, dataset_version="eafo-2025")
    assert validate_market_macro_frame(eafo_df, now_utc=datetime(2026, 12, 17, tzinfo=timezone.utc)).valid
    assert set(eafo_df["country_code"]) == {"NL", "TR"}


def test_siemens_curated_references_pass_strict_provenance_validation() -> None:
    errs = validate_siemens_references(CURATED_SIEMENS_PUBLIC_REFERENCES)
    assert errs == []
