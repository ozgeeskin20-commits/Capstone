"""Offline tests for S02-00A global EV data adapters, coverage classification, and autonomous updates."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

from src.global_data.adapters.de_bnetza_adapter import (
    aggregate_bnetza_csv_lines,
    discover_bnetza_csv_url,
)
from src.global_data.adapters.eurostat_adapter import parse_eurostat_jsonstat
from src.global_data.adapters.fr_irve_adapter import (
    aggregate_irve_csv_lines,
    select_irve_csv_resource,
)
from src.global_data.adapters.iea_adapter import fetch_iea_global_ev_dataset
from src.global_data.adapters.siemens_refs_adapter import (
    CURATED_SIEMENS_PUBLIC_REFERENCES,
    VALID_PROJECT_STATUSES,
    parse_siemens_press_rss,
    validate_siemens_references,
)
from src.global_data.adapters.uk_dft_adapter import (
    discover_uk_dft_ods_urls,
    parse_uk_dft_evci_workbooks,
)
from src.global_data.adapters.worldbank_adapter import (
    build_iso2_country_metadata,
    parse_worldbank_countries,
)
from src.global_data.coverage import compute_global_coverage_matrix
from src.global_data.policies import get_source_policy, is_check_due
from src.global_data.registry import DatasetRegistry
from src.global_data.schema import FAMILY_A_COLUMNS, validate_market_macro_frame
from src.global_data.update_runner import run_global_data_updates


def _build_minimal_ods(sheets: dict[str, list[list[str]]]) -> bytes:
    ns_table = 'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"'
    ns_text = 'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
    ns_office = 'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
    parts = [f'<office:document-content {ns_office} {ns_table} {ns_text}><office:body><office:spreadsheet>']
    for name, rows in sheets.items():
        parts.append(f'<table:table table:name="{name}">')
        for r in rows:
            parts.append("<table:table-row>")
            for cell in r:
                parts.append(f"<table:table-cell><text:p>{cell}</text:p></table:table-cell>")
            parts.append("</table:table-row>")
        parts.append("</table:table>")
    parts.append("</office:spreadsheet></office:body></office:document-content>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("content.xml", "".join(parts).encode("utf-8"))
    return buf.getvalue()


def test_worldbank_metadata_and_economic_only_coverage_isolation(tmp_path: Path) -> None:
    payload = [
        {"page": 1},
        [
            {"id": "WLD", "iso2Code": "1W", "name": "World", "region": {"id": "NA", "value": "Aggregates"}},
            {
                "id": "BEN",
                "iso2Code": "BJ",
                "name": "Benin",
                "region": {"id": "SSF", "value": "Sub-Saharan Africa "},
                "incomeLevel": {"id": "LMC", "value": "Lower middle income"},
                "capitalCity": "Porto-Novo",
            },
            {
                "id": "NOR",
                "iso2Code": "NO",
                "name": "Norway",
                "region": {"id": "ECS", "value": "Europe & Central Asia"},
                "incomeLevel": {"id": "HIC", "value": "High income"},
                "capitalCity": "Oslo",
            },
        ],
    ]
    catalog = parse_worldbank_countries(payload)
    meta = build_iso2_country_metadata(catalog)
    assert meta["BJ"]["region"] == "Sub-Saharan Africa"

    reg = DatasetRegistry(tmp_path)
    reg.save_auxiliary_json("worldbank_wdi", "country_metadata.json", meta)
    wb_df = pd.DataFrame(
        [
            {
                "dataset_id": "worldbank_sp.pop.totl",
                "source_id": "worldbank_wdi",
                "country_code": "BJ",
                "geographic_level": "country",
                "geographic_id": "BEN",
                "observation_period": "2024",
                "temporal_granularity": "annual",
                "metric_name": "population_total",
                "metric_value": 14000000.0,
                "unit": "persons",
                "vehicle_scope": "macro_context",
                "charging_scope": "none",
                "observation_type": "historical_observed",
                "source_url": "https://api.worldbank.org/v2",
                "retrieved_at": "2026-12-22T10:00:00+00:00",
                "published_at": "2026-07-01",
                "quality_flag": "external_context",
                "license": "CC BY 4.0",
                "dataset_version": "wb-test",
            }
        ],
        columns=list(FAMILY_A_COLUMNS),
    )
    reg.commit_validated_frame("worldbank_wdi", wb_df, dataset_version="wb-test")

    cov = compute_global_coverage_matrix(reg)
    row_bj = cov[cov["country_code"] == "BJ"].iloc[0]
    assert row_bj["geographic_region"] == "Sub-Saharan Africa"
    assert bool(row_bj["has_macro_economic_context"]) is True
    assert bool(row_bj["has_ev_market_data"]) is False
    # Economic/population data alone MUST NOT mark BJ as EV market intelligence coverage
    assert bool(row_bj["level_1_global_intelligence"]) is False
    assert int(row_bj["highest_analytical_level"]) == 0


def test_eurostat_jsonstat_parser_maps_special_codes_and_scopes() -> None:
    payload = {
        "version": "2.0",
        "updated": "2026-12-13T23:00:00+0100",
        "id": ["freq", "unit", "mot_nrg", "geo", "time", "leg_form"],
        "size": [1, 1, 2, 3, 1, 2],
        "dimension": {
            "freq": {"category": {"index": {"A": 0}}},
            "unit": {"category": {"index": {"NR": 0}}},
            "mot_nrg": {"category": {"index": {"ELC": 0, "ELC_PET_PI": 1}}},
            "geo": {"category": {"index": {"EL": 0, "EU27_2020": 1, "DE": 2}}},
            "time": {"category": {"index": {"2024": 0}}},
            "leg_form": {"category": {"index": {"TOTAL": 0, "PER_PHY": 1}}},
        },
        "value": {"0": 15000, "1": 9000, "2": 4500000, "4": 1650000, "6": 8000, "10": 950000},
    }
    df = parse_eurostat_jsonstat(
        payload,
        dataset_code="road_eqs_carpda",
        metric_name="vehicle_stock",
        vehicle_class="cars",
        dataset_version="eurostat-2026-12-13",
    )
    rep = validate_market_macro_frame(df, now_utc=datetime(2026, 12, 22, tzinfo=timezone.utc))
    assert rep.valid, rep.errors
    assert len(df) == 5  # PER_PHY row excluded cleanly
    assert set(df.loc[df["geographic_level"] == "country", "country_code"]) == {"GR", "DE"}
    assert set(df.loc[df["geographic_level"] == "macro_region", "country_code"]) == {"EU27"}
    assert set(df["vehicle_scope"]) == {"cars_bev", "cars_phev_petrol"}

    lor_payload = {
        "version": "2.0",
        "updated": "2026-12-13T23:00:00+0100",
        "id": ["freq", "unit", "vehicle", "mot_nrg", "geo", "time"],
        "size": [1, 1, 2, 1, 1, 1],
        "dimension": {
            "freq": {"category": {"index": {"A": 0}}},
            "unit": {"category": {"index": {"NR": 0}}},
            "vehicle": {"category": {"index": {"LOR_GT3P5": 0, "VG_LE3P5": 1}}},
            "mot_nrg": {"category": {"index": {"ELC": 0}}},
            "geo": {"category": {"index": {"DE": 0}}},
            "time": {"category": {"index": {"2024": 0}}},
        },
        "value": {"0": 1200, "1": 65000},
    }
    df_lor = parse_eurostat_jsonstat(
        lor_payload,
        dataset_code="road_eqs_lormot",
        metric_name="vehicle_stock",
        vehicle_class="trucks",
        dataset_version="eurostat-2026-12-13",
    )
    assert validate_market_macro_frame(df_lor, now_utc=datetime(2026, 12, 22, tzinfo=timezone.utc)).valid
    assert set(df_lor["vehicle_scope"]) == {"trucks_gt3p5_bev", "lcv_le3p5_bev"}


def test_uk_dft_ods_parser_separates_chargers_and_devices() -> None:
    content_api = {
        "public_updated_at": "2026-11-25T09:30:05+00:00",
        "details": {
            "attachments": [
                {"url": "https://assets.publishing.service.gov.uk/media/x/evci0101_2026-10.ods"},
                {"url": "https://assets.publishing.service.gov.uk/media/y/evci0201_2026-10.ods"},
                {"url": "https://assets.publishing.service.gov.uk/media/z/evci9001_2026-10.ods"},
            ]
        },
    }
    urls, upd = discover_uk_dft_ods_urls(content_api)
    assert set(urls.keys()) == {"evci0101", "evci0201", "evci9001"}
    assert upd == "2026-11-25T09:30:05+00:00"

    ods_0101 = _build_minimal_ods(
        {
            "EVCI0101e": [
                ["Date", "Notes", "Country / region code", "Country / region", "Key", "Value"],
                ["1 October 2026", "[no note]", "K02000001", "United Kingdom", "EV chargers", "124,738.0"],
                ["1 October 2026", "[no note]", "K02000001", "United Kingdom", "50kW+ EV chargers", "29,722.0"],
                ["1 October 2026", "[no note]", "E92000001", "England", "EV chargers", "104,281.0"],
            ]
        }
    )
    ods_0201 = _build_minimal_ods(
        {
            "EVCI0201b": [
                ["Date", "Notes", "Power Band", "Value"],
                ["1 October 2026", "[note 5]", "Ultra-rapid", "15,335"],
                ["1 October 2026", "[note 5]", "Standard", "61,339"],
            ]
        }
    )
    ods_9001 = _build_minimal_ods(
        {
            "3": [
                ["Year [Note 1]", "Month", "Total charging devices [Note 2]", "50kW or above charging devices [Note 4]"],
                ["2015", "January", "2,283", "[x]"],
                ["2026", "October", "95,000", "21,000"],
            ]
        }
    )
    df = parse_uk_dft_evci_workbooks(
        evci0101_bytes=ods_0101,
        evci0201_bytes=ods_0201,
        evci9001_bytes=ods_9001,
        dataset_version="uk-dft-evci-2026-11-25",
        published_at="2026-11-25",
    )
    rep = validate_market_macro_frame(df, now_utc=datetime(2026, 12, 22, tzinfo=timezone.utc))
    assert rep.valid, rep.errors
    assert set(df["metric_name"]) == {"public_ev_chargers", "public_charging_devices"}
    # Missing `[x]` in 2015-01 for 50kW+ devices must NOT become 0
    dev_2015 = df[(df["metric_name"] == "public_charging_devices") & (df["observation_period"] == "2015-01")]
    assert len(dev_2015) == 1
    assert dev_2015.iloc[0]["charging_scope"] == "all_public"


def test_bnetza_discovery_and_stream_aggregation() -> None:
    html = '<a href="/Bundesnetzagentur/DE/Fachthemen/ElektrizitaetundGas/E-Mobilitaet/Ladesaeulenregister_BNetzA_2026-12-08.csv">CSV</a>'
    url, snap_date = discover_bnetza_csv_url(html)
    assert snap_date == "2026-12-08"
    assert url.endswith("Ladesaeulenregister_BNetzA_2026-12-08.csv")

    lines = [
        "\ufeffLadesäulenregister Bundesnetzagentur",
        "Hinweis:",
        "Ladeeinrichtungs-ID;Betreiber;Anzeigename (Karte);Status;Art der Ladeeinrichtung;Anzahl Ladepunkte;Nennleistung Ladeeinrichtung [kW];Inbetriebnahmedatum;Steckertypen1;Nennleistung Stecker1;Steckertypen2;Nennleistung Stecker2",
        "1001;OpA;OpA;In Betrieb;Normalladeeinrichtung;2;44,0;15.05.2023;AC Steckdose Typ 2;22;AC Steckdose Typ 2;22",
        "1002;OpB;OpB;In Betrieb;Schnellladeeinrichtung;2;300;01.02.2025;DC Kupplung Combo;150;DC Kupplung Combo;150",
        "1003;OpC;OpC;Außer Betrieb;Normalladeeinrichtung;1;22;01.01.2020;AC Steckdose Typ 2;22;;",
    ]
    df = aggregate_bnetza_csv_lines(
        lines,
        snapshot_date="2026-12-08",
        source_url=url,
        dataset_version="de-bnetza-2026-12-08",
    )
    rep = validate_market_macro_frame(df, now_utc=datetime(2026, 12, 22, tzinfo=timezone.utc))
    assert rep.valid, rep.errors
    st_all = df[(df["metric_name"] == "charging_stations") & (df["charging_scope"] == "all_public")].iloc[0]["metric_value"]
    pts_ac = df[(df["metric_name"] == "charging_points") & (df["charging_scope"] == "public_ac")].iloc[0]["metric_value"]
    pts_dc = df[(df["metric_name"] == "charging_points") & (df["charging_scope"] == "public_dc")].iloc[0]["metric_value"]
    cap_kw = df[df["metric_name"] == "installed_capacity_kw"].iloc[0]["metric_value"]
    assert st_all == 2.0
    assert pts_ac == 2.0
    assert pts_dc == 2.0
    assert cap_kw == 344.0


def test_france_irve_resource_selection_and_outlier_guard() -> None:
    ds_payload = {
        "last_modified": "2026-12-22T06:38:53+00:00",
        "resources": [
            {
                "title": "Consolidation de la dernière version à date du schéma (v2.3.1) - 20261222",
                "format": "csv",
                "url": "https://static.data.gouv.fr/resources/irve.csv",
                "last_modified": "2026-12-22T06:38:03+00:00",
                "checksum": {"value": "abc123"},
            }
        ],
    }
    url, mod_dt, sha1 = select_irve_csv_resource(ds_payload)
    assert mod_dt == "2026-12-22" and sha1 == "abc123"

    lines = [
        "id_station_itinerance,id_pdc_itinerance,puissance_nominale,prise_type_ef,prise_type_2,prise_type_combo_ccs,prise_type_chademo,nom_station,coordonneesXY",
        "FRST01,FRPD01,22,false,true,false,false,St1,[2.0,48.0]",
        "FRST01,FRPD01,22,false,true,false,false,St1,[2.0,48.0]",  # Duplicate PDC skipped
        "FRST01,FRPD02,150,false,false,true,false,St1,[2.0,48.0]",
        "FRST02,FRPD03,22000,false,true,false,false,St2,[2.1,48.1]",  # Watt outlier excluded cleanly
    ]
    df = aggregate_irve_csv_lines(
        lines,
        snapshot_date="2026-12-22",
        source_url=url,
        dataset_version="fr-irve-2026-12-22",
    )
    rep = validate_market_macro_frame(df, now_utc=datetime(2026, 12, 22, tzinfo=timezone.utc))
    assert rep.valid, rep.errors
    assert df[(df["metric_name"] == "charging_stations")].iloc[0]["metric_value"] == 2.0
    assert df[(df["metric_name"] == "charging_points") & (df["charging_scope"] == "all_public")].iloc[0]["metric_value"] == 3.0
    assert df[df["metric_name"] == "installed_capacity_kw"].iloc[0]["metric_value"] == 172.0
    assert df[df["metric_name"] == "excluded_capacity_outlier_points"].iloc[0]["metric_value"] == 1.0


def test_iea_api_deduplicates_and_skips_blank_units() -> None:
    sess = MagicMock()
    r = MagicMock(status_code=200, headers={})
    r.raise_for_status = MagicMock()
    r.json.return_value = [
        {"region": "", "category": "Historical", "parameter": "price_p50_2025USD", "mode": "City car", "powertrain": "BEV", "year": 2024, "unit": "", "value": 45000},
        {"region": "United Arab Emirates", "category": "Historical", "parameter": "Average capacity per EVSE", "mode": "EVSE", "powertrain": "Publicly available fast", "year": 2024, "unit": "kW/EVSE", "value": 15.0},
        {"region": "United Arab Emirates", "category": "Historical", "parameter": "Average capacity per EVSE", "mode": "EVSE", "powertrain": "Publicly available fast", "year": 2024, "unit": "kW/EVSE", "value": 15.0},
        {"region": "USA", "category": "Historical", "parameter": "sales-historical-price-data", "mode": "Cars", "powertrain": "BEV", "year": 2024, "unit": "", "value": 45000},
        {"region": "World", "category": "Projection-STEPS", "parameter": "EV stock", "mode": "Cars", "powertrain": "EV", "year": 2035, "unit": "Vehicles", "value": 250000000},
    ]
    sess.get.return_value = r
    df = fetch_iea_global_ev_dataset(years=[2024], include_projections=False, session=sess)
    assert len(df) == 2
    assert validate_market_macro_frame(df, now_utc=datetime(2026, 12, 22, tzinfo=timezone.utc)).valid


def test_siemens_project_statuses_and_rss_candidate_detection() -> None:
    assert validate_siemens_references(CURATED_SIEMENS_PUBLIC_REFERENCES) == []
    present_statuses = {r["project_status"] for r in CURATED_SIEMENS_PUBLIC_REFERENCES}
    assert present_statuses == set(VALID_PROJECT_STATUSES)

    bad_records = [{**CURATED_SIEMENS_PUBLIC_REFERENCES[0], "project_status": "secret_pipeline"}]
    assert any("project_status" in e for e in validate_siemens_references(bad_records))

    rss_xml = b"""<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Siemens expands Depot360 e-bus charging hub in Spain</title>
        <link>https://press.siemens.com/global/en/pressrelease/new-spain-depot360</link>
        <pubDate>Mon, 21 Dec 2026 10:00:00 +0000</pubDate>
        <description>New eMobility fast charger deployment for electric buses.</description>
      </item>
      <item>
        <title>Siemens Mireo trains order</title>
        <link>https://press.siemens.com/global/en/pressrelease/mireo-trains</link>
        <pubDate>Tue, 15 Dec 2026 14:38:37 +0000</pubDate>
        <description>Regional passenger rail contract.</description>
      </item>
    </channel></rss>"""
    cands = parse_siemens_press_rss(rss_xml)
    assert len(cands) == 1
    assert cands[0]["project_status"] == "announced"
    assert cands[0]["review_required"] is True
    assert cands[0]["is_complete_market_record"] is False


def test_schedule_gating_and_runner_cache_invalidation(tmp_path: Path) -> None:
    policy = get_source_policy("eurostat_ev")
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    assert is_check_due(policy, None, now_utc=now) is True

    recent_state = type("S", (), {"last_attempted_retrieval_utc": (now - timedelta(hours=12)).isoformat()})()
    stale_state = type("S", (), {"last_attempted_retrieval_utc": (now - timedelta(hours=200)).isoformat()})()
    assert is_check_due(policy, recent_state, now_utc=now) is False
    assert is_check_due(policy, stale_state, now_utc=now) is True

    res = run_global_data_updates(
        global_dir=tmp_path,
        tr_repo_root=tmp_path,
        sources=["siemens_refs"],
        include_network=False,
    )
    assert res["cache_invalidated"] is True
    assert res["ev_market_country_count"] == 0  # Only Siemens references -> never counts as EV market data
