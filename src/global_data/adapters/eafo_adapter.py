"""EAFO (European Alternative Fuels Observatory) CSV snapshot adapter."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd

from src.global_data.schema import FAMILY_A_COLUMNS, resolve_country_identifier

EAFO_SOURCE_URL = "https://alternative-fuels-observatory.ec.europa.eu/"


def normalize_eafo_dataframe(
    raw_df: pd.DataFrame,
    *,
    dataset_version: str,
    retrieved_at_utc: Optional[str] = None,
    published_at: Optional[str] = None,
) -> pd.DataFrame:
    """Normalizes EAFO recharging-point or vehicle export CSVs into Family A schema.

    Preserves `recharging_points` explicitly distinct from EPDK `sockets`.
    Expected columns: `country`, `period`, `metric`, `power_category`, `unit`, `value`
    (optional `granularity` defaulting to `annual`, `vehicle_scope`).
    """
    required = {"country", "period", "metric", "power_category", "unit", "value"}
    cols_lower = {c.lower().strip(): c for c in raw_df.columns}
    missing = required - set(cols_lower.keys())
    if missing:
        raise ValueError(f"EAFO CSV missing expected columns: {sorted(missing)}")

    retrieved = retrieved_at_utc or datetime.now(timezone.utc).isoformat()
    pub_str = published_at or dataset_version

    records: List[Dict[str, Any]] = []
    for _, row in raw_df.iterrows():
        raw_val = row[cols_lower["value"]]
        if pd.isna(raw_val):
            continue
        raw_country = str(row[cols_lower["country"]]).strip()
        code, geo_level = resolve_country_identifier(raw_country)
        period = str(row[cols_lower["period"]]).strip()
        gran = str(row[cols_lower["granularity"]]).strip().lower() if "granularity" in cols_lower else "annual"
        metric_name = str(row[cols_lower["metric"]]).strip().lower().replace(" ", "_")
        power_cat = str(row[cols_lower["power_category"]]).strip().lower().replace(" ", "_")
        veh_scope = str(row[cols_lower["vehicle_scope"]]).strip().lower() if "vehicle_scope" in cols_lower else "none"
        unit = str(row[cols_lower["unit"]]).strip()

        records.append(
            {
                "dataset_id": "eafo_observatory",
                "source_id": "eafo",
                "country_code": code,
                "geographic_level": geo_level,
                "geographic_id": raw_country,
                "observation_period": period,
                "temporal_granularity": gran,
                "metric_name": metric_name,
                "metric_value": float(raw_val),
                "unit": unit,
                "vehicle_scope": veh_scope or "none",
                "charging_scope": power_cat or "all_public",
                "observation_type": "historical_observed",
                "source_url": EAFO_SOURCE_URL,
                "retrieved_at": retrieved,
                "published_at": pub_str,
                "quality_flag": "reconciled_with_caveat",
                "license": "CC BY 4.0-equivalent (EU portal) / national terms",
                "dataset_version": dataset_version,
            }
        )

    return pd.DataFrame(records, columns=list(FAMILY_A_COLUMNS))
