"""UK Department for Transport (DfT) EV Charging Infrastructure Statistics (EVCI) adapter.

Uses the official GOV.UK Content API to discover the latest ODS tables (`evci0101`,
`evci0201`, `evci9001`), parses ODS XML via Python stdlib (`zipfile` + `ElementTree`),
and preserves DfT's distinction between `public_ev_chargers` (EVSE) and legacy
`public_charging_devices` (`evci9001`).
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests

from src.global_data.registry import http_get_with_backoff
from src.global_data.schema import FAMILY_A_COLUMNS

GOV_UK_EVCI_CONTENT_API = (
    "https://www.gov.uk/api/content/government/statistical-data-sets/"
    "electric-vehicle-charging-infrastructure-statistics-data-tables-evci"
)
GOV_UK_EVCI_PAGE = (
    "https://www.gov.uk/government/statistical-data-sets/"
    "electric-vehicle-charging-infrastructure-statistics-data-tables-evci"
)

_ODS_NS = {
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
}

_MONTH_MAP = {
    "january": "01",
    "february": "02",
    "march": "03",
    "april": "04",
    "may": "05",
    "june": "06",
    "july": "07",
    "august": "08",
    "september": "09",
    "october": "10",
    "november": "11",
    "december": "12",
}

_POWER_BAND_SCOPE = {
    "standard": "public_ac_standard_3_to_8kw",
    "standard plus": "public_ac_standard_plus_8_to_50kw",
    "rapid": "public_rapid_50_to_150kw",
    "ultra-rapid": "public_ultra_rapid_ge_150kw",
}


def extract_ods_sheets(ods_bytes: bytes, target_sheets: Tuple[str, ...]) -> Dict[str, List[List[str]]]:
    """Extracts rectangular row lists for named worksheets inside an `.ods` archive."""
    with zipfile.ZipFile(io.BytesIO(ods_bytes)) as zf:
        root = ET.fromstring(zf.read("content.xml"))

    sheets: Dict[str, List[List[str]]] = {}
    want = set(target_sheets)
    for tbl in root.findall(".//table:table", _ODS_NS):
        name = tbl.attrib.get(f"{{{_ODS_NS['table']}}}name", "")
        if name not in want:
            continue
        parsed_rows: List[List[str]] = []
        for row in tbl.findall("table:table-row", _ODS_NS):
            vals: List[str] = []
            for cell in row.findall("table:table-cell", _ODS_NS):
                rep = int(cell.attrib.get(f"{{{_ODS_NS['table']}}}number-columns-repeated", "1"))
                txt = "".join(p.text or "" for p in cell.findall(".//text:p", _ODS_NS)).strip()
                if rep > 20 and not txt:
                    continue
                vals.extend([txt] * min(rep, 20))
            while vals and vals[-1] == "":
                vals.pop()
            if any(vals):
                parsed_rows.append(vals)
        sheets[name] = parsed_rows
    return sheets


def _parse_dft_date_to_month(raw_date: str) -> Optional[str]:
    """Converts `'1 October 2026'` or `'2026 October'` into `'2026-10'`."""
    parts = [p.strip().lower() for p in str(raw_date or "").split() if p.strip()]
    year_token = next((p for p in parts if re.fullmatch(r"\d{4}", p)), None)
    month_token = next((_MONTH_MAP[p] for p in parts if p in _MONTH_MAP), None)
    if year_token and month_token:
        return f"{year_token}-{month_token}"
    return None


def _to_float_or_none(raw_val: str) -> Optional[float]:
    cleaned = str(raw_val or "").replace(",", "").strip()
    if not cleaned or cleaned in ("[x]", "[z]", "..", "-"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def discover_uk_dft_ods_urls(content_payload: Dict[str, Any]) -> Tuple[Dict[str, str], Optional[str]]:
    """Extracts the latest `evci0101`, `evci0201`, and `evci9001` ODS URLs from GOV.UK Content API."""
    attachments = (content_payload.get("details") or {}).get("attachments") or []
    found: Dict[str, str] = {}
    for att in attachments:
        url = str(att.get("url") or "")
        fname = url.lower().rsplit("/", 1)[-1]
        for prefix in ("evci0101", "evci0201", "evci9001"):
            if fname.startswith(prefix) and fname.endswith(".ods"):
                found[prefix] = url
    updated_at = content_payload.get("public_updated_at")
    return found, str(updated_at) if updated_at else None


def parse_uk_dft_evci_workbooks(
    *,
    evci0101_bytes: Optional[bytes] = None,
    evci0201_bytes: Optional[bytes] = None,
    evci9001_bytes: Optional[bytes] = None,
    dataset_version: str,
    published_at: str,
    retrieved_at_utc: Optional[str] = None,
) -> pd.DataFrame:
    """Normalizes UK DfT EVCI ODS tables into canonical Family A records."""
    retrieved = retrieved_at_utc or datetime.now(timezone.utc).isoformat()
    records: List[Dict[str, Any]] = []

    def _add(
        *,
        dataset_id: str,
        period: str,
        metric_name: str,
        value: float,
        unit: str,
        charging_scope: str,
        quality_flag: str = "verified",
    ) -> None:
        records.append(
            {
                "dataset_id": dataset_id,
                "source_id": "uk_dft_evci",
                "country_code": "GB",
                "geographic_level": "country",
                "geographic_id": "K02000001",
                "observation_period": period,
                "temporal_granularity": "monthly",
                "metric_name": metric_name,
                "metric_value": float(value),
                "unit": unit,
                "vehicle_scope": "none",
                "charging_scope": charging_scope,
                "observation_type": "historical_observed",
                "source_url": GOV_UK_EVCI_PAGE,
                "retrieved_at": retrieved,
                "published_at": published_at,
                "quality_flag": quality_flag,
                "license": "Open Government Licence v3.0",
                "dataset_version": dataset_version,
            }
        )

    if evci0101_bytes is not None:
        s01 = extract_ods_sheets(evci0101_bytes, ("EVCI0101e",)).get("EVCI0101e", [])
        hdr_idx = next((i for i, r in enumerate(s01) if r and r[0] == "Date" and "Key" in r), None)
        if hdr_idx is not None:
            cols = s01[hdr_idx]
            idx_geo = cols.index("Country / region code")
            idx_key = cols.index("Key")
            idx_val = cols.index("Value")
            for row in s01[hdr_idx + 1 :]:
                if len(row) <= max(idx_geo, idx_key, idx_val):
                    continue
                if row[idx_geo] != "K02000001":
                    continue  # National UK total only
                period = _parse_dft_date_to_month(row[0])
                val = _to_float_or_none(row[idx_val])
                if not period or val is None:
                    continue
                key = row[idx_key].strip()
                if key == "EV chargers":
                    _add(
                        dataset_id="uk_dft_evci0101",
                        period=period,
                        metric_name="public_ev_chargers",
                        value=val,
                        unit="ev_chargers",
                        charging_scope="all_public",
                    )
                elif key == "50kW+ EV chargers":
                    _add(
                        dataset_id="uk_dft_evci0101",
                        period=period,
                        metric_name="public_ev_chargers",
                        value=val,
                        unit="ev_chargers",
                        charging_scope="public_fast_ge_50kw",
                    )

    if evci0201_bytes is not None:
        s02 = extract_ods_sheets(evci0201_bytes, ("EVCI0201b",)).get("EVCI0201b", [])
        hdr_idx = next((i for i, r in enumerate(s02) if r and r[0] == "Date" and "Power Band" in r), None)
        if hdr_idx is not None:
            cols = s02[hdr_idx]
            idx_band = cols.index("Power Band")
            idx_val = cols.index("Value")
            for row in s02[hdr_idx + 1 :]:
                if len(row) <= max(idx_band, idx_val):
                    continue
                period = _parse_dft_date_to_month(row[0])
                val = _to_float_or_none(row[idx_val])
                band_scope = _POWER_BAND_SCOPE.get(row[idx_band].strip().lower())
                if not period or val is None or not band_scope:
                    continue
                _add(
                    dataset_id="uk_dft_evci0201",
                    period=period,
                    metric_name="public_ev_chargers",
                    value=val,
                    unit="ev_chargers",
                    charging_scope=band_scope,
                )

    if evci9001_bytes is not None:
        s90 = extract_ods_sheets(evci9001_bytes, ("3",)).get("3", [])
        hdr_idx = next((i for i, r in enumerate(s90) if r and r[0].startswith("Year")), None)
        if hdr_idx is not None:
            for row in s90[hdr_idx + 1 :]:
                if len(row) < 3:
                    continue
                period = _parse_dft_date_to_month(f"{row[0]} {row[1]}")
                if not period:
                    continue
                total_dev = _to_float_or_none(row[2])
                if total_dev is not None:
                    _add(
                        dataset_id="uk_dft_evci9001",
                        period=period,
                        metric_name="public_charging_devices",
                        value=total_dev,
                        unit="charging_devices",
                        charging_scope="all_public",
                        quality_flag="reconciled_with_caveat",
                    )
                if len(row) >= 4:
                    fast_dev = _to_float_or_none(row[3])
                    if fast_dev is not None:
                        _add(
                            dataset_id="uk_dft_evci9001",
                            period=period,
                            metric_name="public_charging_devices",
                            value=fast_dev,
                            unit="charging_devices",
                            charging_scope="public_fast_ge_50kw",
                            quality_flag="reconciled_with_caveat",
                        )

    out = pd.DataFrame(records, columns=list(FAMILY_A_COLUMNS))
    if out.empty:
        return out
    return out.drop_duplicates(
        subset=[
            "dataset_id",
            "source_id",
            "country_code",
            "geographic_level",
            "geographic_id",
            "observation_period",
            "temporal_granularity",
            "metric_name",
            "vehicle_scope",
            "charging_scope",
            "observation_type",
            "dataset_version",
        ],
        keep="first",
    ).reset_index(drop=True)


def fetch_uk_dft_evci_dataset(
    *,
    timeout: float = 30.0,
    session: Optional[requests.Session] = None,
) -> Tuple[pd.DataFrame, Optional[str]]:
    """Discovers and downloads official UK DfT EVCI ODS tables via GOV.UK Content API."""
    retrieved = datetime.now(timezone.utc).isoformat()
    meta_resp = http_get_with_backoff(GOV_UK_EVCI_CONTENT_API, timeout=timeout, session=session)
    urls, updated_at = discover_uk_dft_ods_urls(meta_resp.json())
    if not urls:
        raise ValueError("No EVCI ODS attachments found in GOV.UK Content API response.")

    blobs: Dict[str, Optional[bytes]] = {"evci0101": None, "evci0201": None, "evci9001": None}
    for key in blobs:
        if key in urls:
            resp = http_get_with_backoff(urls[key], timeout=timeout, session=session)
            blobs[key] = resp.content

    pub_date = (updated_at or retrieved)[:10]
    version = f"uk-dft-evci-{pub_date}"
    df = parse_uk_dft_evci_workbooks(
        evci0101_bytes=blobs["evci0101"],
        evci0201_bytes=blobs["evci0201"],
        evci9001_bytes=blobs["evci9001"],
        dataset_version=version,
        published_at=pub_date,
        retrieved_at_utc=retrieved,
    )
    return df, updated_at
