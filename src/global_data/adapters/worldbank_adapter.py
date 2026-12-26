"""World Bank Open Data API v2 adapter (`SP.POP.TOTL`, `NY.GDP.MKTP.CD`, `NY.GDP.PCAP.CD`).

Covers all countries globally without pilot restrictions; filters out World Bank
aggregate regions (`region.id == "NA"`) into `macro_region` or excludes duplicates
so country totals remain clean.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests

from src.global_data.registry import http_get_with_backoff
from src.global_data.schema import FAMILY_A_COLUMNS

WB_API_BASE = "https://api.worldbank.org/v2"
WB_INDICATORS: Dict[str, Tuple[str, str]] = {
    "SP.POP.TOTL": ("population_total", "persons"),
    "NY.GDP.MKTP.CD": ("gdp_current_usd", "USD"),
    "NY.GDP.PCAP.CD": ("gdp_per_capita_usd", "USD_per_person"),
}


def parse_worldbank_countries(payload: Any) -> Dict[str, Dict[str, str]]:
    """Parses `/v2/country?format=json` into `{iso3: {iso2, name, region, ...}}` excluding aggregates."""
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        raise ValueError("Unexpected World Bank country metadata JSON structure.")
    mapping: Dict[str, Dict[str, str]] = {}
    for entry in payload[1]:
        region = entry.get("region") or {}
        if region.get("id") == "NA":
            continue  # Skip World Bank regional/income aggregates
        iso2 = str(entry.get("iso2Code") or "").strip().upper()
        iso3 = str(entry.get("id") or "").strip().upper()
        if len(iso2) != 2 or not iso2.isalpha() or len(iso3) != 3:
            continue
        income = entry.get("incomeLevel") or {}
        mapping[iso3] = {
            "iso2": iso2,
            "iso3": iso3,
            "name": " ".join(str(entry.get("name") or iso2).split()),
            "region": " ".join(str(region.get("value") or "").split()),
            "region_id": str(region.get("id") or "").strip(),
            "income_level": " ".join(str(income.get("value") or "").split()),
            "income_level_id": str(income.get("id") or "").strip(),
            "capital_city": " ".join(str(entry.get("capitalCity") or "").split()),
        }
    return mapping


def build_iso2_country_metadata(catalog: Dict[str, Dict[str, str]]) -> Dict[str, Dict[str, str]]:
    """Indexes World Bank verified country metadata by ISO 3166-1 alpha-2 code."""
    by_iso2: Dict[str, Dict[str, str]] = {}
    for iso3, meta in catalog.items():
        iso2 = str(meta.get("iso2") or "").strip().upper()
        if len(iso2) == 2 and iso2.isalpha():
            by_iso2[iso2] = {**meta, "iso3": iso3}
    return by_iso2


def fetch_worldbank_country_catalog(
    *,
    timeout: float = 25.0,
    session: Optional[requests.Session] = None,
) -> Dict[str, Dict[str, str]]:
    """Fetches World Bank `/v2/country` metadata catalog excluding aggregate entities."""
    _, country_records = _fetch_all_pages(
        f"{WB_API_BASE}/country",
        params={"format": "json", "per_page": 1000},
        timeout=timeout,
        session=session,
    )
    return parse_worldbank_countries([{}, country_records])


def normalize_worldbank_indicator_payload(
    indicator_code: str,
    payload: Any,
    country_catalog: Dict[str, Dict[str, str]],
    *,
    dataset_version: str,
    retrieved_at_utc: Optional[str] = None,
) -> pd.DataFrame:
    """Converts raw World Bank v2 JSON indicator records into canonical Family A schema."""
    if indicator_code not in WB_INDICATORS:
        raise ValueError(f"Unsupported World Bank indicator: {indicator_code}")
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        raise ValueError("Unexpected World Bank indicator JSON structure.")

    metric_name, unit = WB_INDICATORS[indicator_code]
    retrieved = retrieved_at_utc or datetime.now(timezone.utc).isoformat()
    meta_block = payload[0] if isinstance(payload[0], dict) else {}
    published_at = str(meta_block.get("lastupdated") or retrieved[:10])
    source_url = f"{WB_API_BASE}/country/all/indicator/{indicator_code}"

    rows: List[Dict[str, Any]] = []
    for item in payload[1]:
        val = item.get("value")
        if val is None:
            continue  # Preserve missing values as absent, never replace with zero
        iso3 = str(item.get("countryiso3code") or "").strip().upper()
        c_meta = country_catalog.get(iso3)
        if not c_meta:
            continue
        year_str = str(item.get("date") or "").strip()
        if len(year_str) != 4 or not year_str.isdigit():
            continue
        rows.append(
            {
                "dataset_id": f"worldbank_{indicator_code.lower()}",
                "source_id": "worldbank_wdi",
                "country_code": c_meta["iso2"],
                "geographic_level": "country",
                "geographic_id": iso3,
                "observation_period": year_str,
                "temporal_granularity": "annual",
                "metric_name": metric_name,
                "metric_value": float(val),
                "unit": unit,
                "vehicle_scope": "macro_context",
                "charging_scope": "none",
                "observation_type": "historical_observed",
                "source_url": source_url,
                "retrieved_at": retrieved,
                "published_at": published_at,
                "quality_flag": "external_context",
                "license": "CC BY 4.0",
                "dataset_version": dataset_version,
            }
        )

    return pd.DataFrame(rows, columns=list(FAMILY_A_COLUMNS))


def _fetch_all_pages(
    url: str,
    *,
    params: Dict[str, Any],
    timeout: float,
    session: Optional[requests.Session],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Fetches all pages from a World Bank JSON v2 endpoint cleanly."""
    first_resp = http_get_with_backoff(url, params={**params, "page": 1}, timeout=timeout, session=session)
    first_json = first_resp.json()
    if not isinstance(first_json, list) or len(first_json) < 2 or not isinstance(first_json[1], list):
        raise ValueError(f"Unexpected World Bank paginated response for {url}")
    meta = first_json[0] if isinstance(first_json[0], dict) else {}
    records: List[Dict[str, Any]] = list(first_json[1])
    total_pages = int(meta.get("pages") or 1)
    for page_num in range(2, total_pages + 1):
        resp = http_get_with_backoff(
            url, params={**params, "page": page_num}, timeout=timeout, session=session
        )
        page_json = resp.json()
        if isinstance(page_json, list) and len(page_json) >= 2 and isinstance(page_json[1], list):
            records.extend(page_json[1])
    return meta, records


def fetch_worldbank_dataset(
    *,
    date_range: Optional[str] = None,
    indicators: Tuple[str, ...] = tuple(WB_INDICATORS.keys()),
    per_page: int = 20000,
    timeout: float = 25.0,
    session: Optional[requests.Session] = None,
) -> pd.DataFrame:
    """Fetches global World Bank population & GDP indicators across all ISO countries."""
    now_dt = datetime.now(timezone.utc)
    retrieved = now_dt.isoformat()
    effective_range = date_range or f"2010:{now_dt.year}"
    dataset_version = f"wb-wdi-{retrieved[:10]}"

    _, country_records = _fetch_all_pages(
        f"{WB_API_BASE}/country",
        params={"format": "json", "per_page": 1000},
        timeout=timeout,
        session=session,
    )
    catalog = parse_worldbank_countries([{}, country_records])

    frames: List[pd.DataFrame] = []
    for code in indicators:
        meta, ind_records = _fetch_all_pages(
            f"{WB_API_BASE}/country/all/indicator/{code}",
            params={"format": "json", "date": effective_range, "per_page": per_page},
            timeout=timeout,
            session=session,
        )
        df = normalize_worldbank_indicator_payload(
            code,
            [meta, ind_records],
            catalog,
            dataset_version=dataset_version,
            retrieved_at_utc=retrieved,
        )
        if not df.empty:
            frames.append(df)

    if not frames:
        return pd.DataFrame(columns=list(FAMILY_A_COLUMNS))
    return pd.concat(frames, ignore_index=True)
