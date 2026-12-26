"""IEA Global EV Data Explorer adapter (live JSON API + CSV snapshot normalizer)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd
import requests

from src.global_data.registry import http_get_with_backoff
from src.global_data.schema import FAMILY_A_COLUMNS, resolve_country_identifier

IEA_SOURCE_URL = "https://www.iea.org/data-and-statistics/data-tools/global-ev-data-explorer"
IEA_API_URL = "https://api.iea.org/electric-vehicles"

_UNIT_FALLBACKS = {
    "price_mean_2025USD": "2025_USD",
    "price_p0_2025USD": "2025_USD",
    "price_p25_2025USD": "2025_USD",
    "price_p50_2025USD": "2025_USD",
    "price_p75_2025USD": "2025_USD",
    "price_p95_2025USD": "2025_USD",
    "price_p100_2025USD": "2025_USD",
}


def normalize_iea_dataframe(
    raw_df: pd.DataFrame,
    *,
    dataset_version: str,
    retrieved_at_utc: Optional[str] = None,
    published_at: Optional[str] = None,
    source_url: str = IEA_SOURCE_URL,
) -> pd.DataFrame:
    """Normalizes an IEA Global EV Data Explorer table into the 19-field Family A schema.

    Separates `Historical` (`historical_observed`) from `Projections-*` (`source_projection`)
    and separates ISO countries from IEA macro-regions (`Europe`, `EU27`, `Rest of the World`).
    """
    required = {"region", "category", "parameter", "mode", "powertrain", "year", "unit", "value"}
    cols_lower = {c.lower().strip(): c for c in raw_df.columns}
    missing = required - set(cols_lower.keys())
    if missing:
        raise ValueError(f"IEA CSV missing expected columns: {sorted(missing)}")

    retrieved = retrieved_at_utc or datetime.now(timezone.utc).isoformat()
    pub_str = published_at or dataset_version

    records: List[Dict[str, Any]] = []
    for _, row in raw_df.iterrows():
        raw_val = row[cols_lower["value"]]
        if pd.isna(raw_val):
            continue
        param = str(row[cols_lower["parameter"]]).strip()
        raw_unit = "" if pd.isna(row[cols_lower["unit"]]) else str(row[cols_lower["unit"]]).strip()
        unit = raw_unit or _UNIT_FALLBACKS.get(param, "")
        if not unit:
            continue

        raw_region = "" if pd.isna(row[cols_lower["region"]]) else str(row[cols_lower["region"]]).strip()
        if not raw_region:
            continue
        code, geo_level = resolve_country_identifier(raw_region)
        category = str(row[cols_lower["category"]]).strip()
        obs_type = "historical_observed" if category.lower() == "historical" else "source_projection"
        mode = str(row[cols_lower["mode"]]).strip()
        powertrain = str(row[cols_lower["powertrain"]]).strip()
        year = int(row[cols_lower["year"]])

        param_lower = param.lower()
        is_charging = ("charging" in param_lower) or ("evse" in param_lower)
        metric_slug = param_lower.replace(",", "").replace(" ", "_").replace("-", "_")
        if obs_type == "source_projection" and category:
            metric_slug = f"{metric_slug}__{category.lower().replace('-', '_').replace(' ', '_')}"

        records.append(
            {
                "dataset_id": "iea_global_ev_explorer",
                "source_id": "iea_global_ev",
                "country_code": code,
                "geographic_level": geo_level,
                "geographic_id": raw_region,
                "observation_period": f"{year:04d}",
                "temporal_granularity": "annual",
                "metric_name": metric_slug,
                "metric_value": float(raw_val),
                "unit": unit,
                "vehicle_scope": "none" if is_charging else f"{mode.lower()}_{powertrain.lower()}".replace(" ", "_"),
                "charging_scope": f"{powertrain.lower()}".replace(" ", "_") if is_charging else "none",
                "observation_type": obs_type,
                "source_url": source_url,
                "retrieved_at": retrieved,
                "published_at": pub_str,
                "quality_flag": "verified",
                "license": "CC BY 4.0",
                "dataset_version": dataset_version,
            }
        )

    out = pd.DataFrame(records, columns=list(FAMILY_A_COLUMNS))
    if out.empty:
        return out

    key_cols = [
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
    ]
    return out.drop_duplicates(subset=key_cols + ["metric_value"], keep="first").reset_index(drop=True)


def fetch_iea_global_ev_dataset(
    *,
    years: Optional[Iterable[int]] = None,
    include_projections: bool = True,
    timeout: float = 25.0,
    session: Optional[requests.Session] = None,
) -> pd.DataFrame:
    """Fetches global IEA EV historical & projection series from the public IEA JSON API."""
    now_dt = datetime.now(timezone.utc)
    retrieved = now_dt.isoformat()
    target_years = list(years) if years is not None else list(range(2010, now_dt.year + 1))
    if include_projections and 2035 not in target_years:
        target_years.append(2035)

    all_rows: List[Dict[str, Any]] = []
    for yr in target_years:
        resp = http_get_with_backoff(
            IEA_API_URL,
            params={"year": int(yr)},
            timeout=timeout,
            session=session,
        )
        payload = resp.json()
        if not isinstance(payload, list):
            raise ValueError(f"Unexpected IEA API JSON response for year={yr}")
        all_rows.extend(payload)

    if not all_rows:
        return pd.DataFrame(columns=list(FAMILY_A_COLUMNS))

    raw_df = pd.DataFrame(all_rows)
    hist_years = [int(r["year"]) for r in all_rows if str(r.get("category", "")).lower() == "historical"]
    max_hist = max(hist_years) if hist_years else now_dt.year
    version = f"iea-api-{max_hist}-{retrieved[:10]}"
    return normalize_iea_dataframe(
        raw_df,
        dataset_version=version,
        retrieved_at_utc=retrieved,
        published_at=f"{max_hist}",
        source_url=IEA_API_URL,
    )


def load_and_normalize_iea_csv(csv_path: Path, *, dataset_version: str) -> pd.DataFrame:
    raw_df = pd.read_csv(csv_path)
    return normalize_iea_dataframe(raw_df, dataset_version=dataset_version)
