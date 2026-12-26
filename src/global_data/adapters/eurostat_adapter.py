"""Eurostat Statistics API v1.0 JSON-stat 2.0 adapter for European EV stock and registrations.

Fetches verified official annual series across:
- `road_eqs_carpda`: Passenger cars stock by motor energy
- `road_eqr_carpda`: New passenger car registrations by motor energy
- `road_eqs_busmot`: Motor coaches, buses and trolley buses stock by motor energy
- `road_eqr_busmot`: New motor coaches, buses and trolley buses registrations by motor energy
- `road_eqs_lormot`: Lorries (>3.5t) stock by motor energy
- `road_eqr_lormot`: New lorries (>3.5t) registrations by motor energy

Preserves `vehicle_stock` vs `new_vehicle_registrations` explicitly separate and never
maps Eurostat `EL`/`UK`/`EU27_2020` ambiguously.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd
import requests

from src.global_data.registry import http_get_with_backoff
from src.global_data.schema import FAMILY_A_COLUMNS, resolve_country_identifier

EUROSTAT_API_BASE = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"

# (dataset_code, metric_name, vehicle_class)
EUROSTAT_EV_DATASETS: Tuple[Tuple[str, str, str], ...] = (
    ("road_eqs_carpda", "vehicle_stock", "cars"),
    ("road_eqr_carpda", "new_vehicle_registrations", "cars"),
    ("road_eqs_busmot", "vehicle_stock", "buses"),
    ("road_eqr_busmot", "new_vehicle_registrations", "buses"),
    ("road_eqs_lormot", "vehicle_stock", "trucks"),
    ("road_eqr_lormot", "new_vehicle_registrations", "trucks"),
)

# Motor-energy codes mapped explicitly without conflating BEV, PHEV, HEV, and total fleet
MOTOR_ENERGY_SCOPES: Dict[str, str] = {
    "ELC": "bev",
    "ELC_PET_PI": "phev_petrol",
    "ELC_DIE_PI": "phev_diesel",
    "ALT": "alternative_total",
    "HYD_FCELL": "fcev",
    "TOTAL": "all_powertrains",
}


_VEHICLE_CLASS_MAP: Dict[str, str] = {
    "LOR_GT3P5": "trucks_gt3p5",
    "VG_LE3P5": "lcv_le3p5",
}


def parse_eurostat_jsonstat(
    payload: Dict[str, Any],
    *,
    dataset_code: str,
    metric_name: str,
    vehicle_class: str,
    dataset_version: str,
    retrieved_at_utc: Optional[str] = None,
) -> pd.DataFrame:
    """Flattens a Eurostat JSON-stat 2.0 response into canonical Family A rows."""
    if not isinstance(payload, dict) or "dimension" not in payload or "id" not in payload:
        raise ValueError(f"Unexpected Eurostat JSON-stat payload for '{dataset_code}'.")

    dim_order: List[str] = list(payload["id"])
    sizes: List[int] = list(payload["size"])
    dims: Dict[str, Any] = payload["dimension"]
    values_raw = payload.get("value") or {}
    if isinstance(values_raw, list):
        values_map = {i: v for i, v in enumerate(values_raw) if v is not None}
    elif isinstance(values_raw, dict):
        values_map = {int(k): v for k, v in values_raw.items() if v is not None}
    else:
        raise ValueError(f"Unsupported Eurostat value block in '{dataset_code}'.")

    if not values_map:
        return pd.DataFrame(columns=list(FAMILY_A_COLUMNS))

    # Build index -> code lookup per dimension
    dim_codes: List[List[str]] = []
    for dim_name in dim_order:
        cat_index = (dims[dim_name].get("category") or {}).get("index") or {}
        if isinstance(cat_index, dict):
            ordered_codes = [k for k, _ in sorted(cat_index.items(), key=lambda kv: kv[1])]
        elif isinstance(cat_index, list):
            ordered_codes = list(cat_index)
        else:
            ordered_codes = []
        dim_codes.append(ordered_codes)

    # Precompute row-major strides
    strides: List[int] = [1] * len(sizes)
    for idx in range(len(sizes) - 2, -1, -1):
        strides[idx] = strides[idx + 1] * sizes[idx + 1]

    retrieved = retrieved_at_utc or datetime.now(timezone.utc).isoformat()
    updated_raw = str(payload.get("updated") or retrieved)
    published_at = updated_raw[:10]
    source_url = f"{EUROSTAT_API_BASE}/{dataset_code}"

    rows: List[Dict[str, Any]] = []
    for flat_idx, raw_val in values_map.items():
        if raw_val is None or pd.isna(raw_val):
            continue
        rem = flat_idx
        coords: Dict[str, str] = {}
        for d_i, dim_name in enumerate(dim_order):
            pos = rem // strides[d_i]
            rem = rem % strides[d_i]
            coords[dim_name] = dim_codes[d_i][pos]

        # Keep aggregate legal-form totals when `leg_form` dimension is present (`road_eqs_carpda`)
        if "leg_form" in coords and coords["leg_form"] != "TOTAL":
            continue

        mot_code = coords.get("mot_nrg", "")
        if mot_code not in MOTOR_ENERGY_SCOPES:
            continue
        geo_raw = coords.get("geo", "").strip()
        time_raw = coords.get("time", "").strip()
        if not geo_raw or len(time_raw) != 4 or not time_raw.isdigit():
            continue

        code, geo_level = resolve_country_identifier(geo_raw)
        veh_prefix = vehicle_class
        if "vehicle" in coords and coords["vehicle"]:
            veh_prefix = _VEHICLE_CLASS_MAP.get(coords["vehicle"], coords["vehicle"].lower())
        veh_scope = f"{veh_prefix}_{MOTOR_ENERGY_SCOPES[mot_code]}"

        rows.append(
            {
                "dataset_id": f"eurostat_{dataset_code}",
                "source_id": "eurostat_ev",
                "country_code": code,
                "geographic_level": geo_level,
                "geographic_id": geo_raw,
                "observation_period": time_raw,
                "temporal_granularity": "annual",
                "metric_name": metric_name,
                "metric_value": float(raw_val),
                "unit": "Vehicles",
                "vehicle_scope": veh_scope,
                "charging_scope": "none",
                "observation_type": "historical_observed",
                "source_url": source_url,
                "retrieved_at": retrieved,
                "published_at": published_at,
                "quality_flag": "verified",
                "license": "CC BY 4.0 (Eurostat)",
                "dataset_version": dataset_version,
            }
        )

    return pd.DataFrame(rows, columns=list(FAMILY_A_COLUMNS))


def fetch_eurostat_ev_dataset(
    *,
    since_year: int = 2012,
    datasets: Iterable[Tuple[str, str, str]] = EUROSTAT_EV_DATASETS,
    timeout: float = 35.0,
    session: Optional[requests.Session] = None,
) -> Tuple[pd.DataFrame, Optional[str]]:
    """Fetches European EV stock & registration datasets from Eurostat JSON-stat API v1.0."""
    retrieved = datetime.now(timezone.utc).isoformat()
    frames: List[pd.DataFrame] = []
    updated_timestamps: List[str] = []
    mot_filter = list(MOTOR_ENERGY_SCOPES.keys())

    for ds_code, metric_name, veh_class in datasets:
        params: List[Tuple[str, Any]] = [
            ("lang", "en"),
            ("sinceTimePeriod", str(since_year)),
        ]
        for mot in mot_filter:
            params.append(("mot_nrg", mot))

        resp = http_get_with_backoff(
            f"{EUROSTAT_API_BASE}/{ds_code}",
            params=params,  # type: ignore[arg-type]
            timeout=timeout,
            session=session,
        )
        payload = resp.json()
        if payload.get("updated"):
            updated_timestamps.append(str(payload["updated"]))
        df = parse_eurostat_jsonstat(
            payload,
            dataset_code=ds_code,
            metric_name=metric_name,
            vehicle_class=veh_class,
            dataset_version=f"eurostat-{str(payload.get('updated') or retrieved)[:10]}",
            retrieved_at_utc=retrieved,
        )
        if not df.empty:
            frames.append(df)

    if not frames:
        return pd.DataFrame(columns=list(FAMILY_A_COLUMNS)), None

    combined = pd.concat(frames, ignore_index=True)
    max_updated = max(updated_timestamps) if updated_timestamps else retrieved
    combined["dataset_version"] = f"eurostat-{max_updated[:10]}"
    return combined, max_updated
