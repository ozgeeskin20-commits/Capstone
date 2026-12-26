"""Read-only projection adapter converting existing Türkiye EPDK/ODMD snapshots into Family A schema.

Never modifies existing `data/market_demo/`, `data/archive/`, or `data/current/` files,
keeps ODMD passenger-car sales strictly distinct from EPDK/TÜİK vehicle stock, and never
sums cumulative YTD figures with monthly figures.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from src.global_data.schema import FAMILY_A_COLUMNS


def project_tr_market_demo_to_family_a(
    market_demo_dir: Path,
    *,
    retrieved_at_utc: Optional[str] = None,
    dataset_version: Optional[str] = None,
) -> pd.DataFrame:
    """Projects `epdk.json` and `odmd.json` into standardized Family A long-format records."""
    root = Path(market_demo_dir)
    epdk_rows: List[Dict[str, Any]] = json.loads((root / "epdk.json").read_text(encoding="utf-8"))
    odmd_rows: List[Dict[str, Any]] = json.loads((root / "odmd.json").read_text(encoding="utf-8"))
    retrieved = retrieved_at_utc or datetime.now(timezone.utc).isoformat()
    version = dataset_version or f"tr-macro-{retrieved[:10]}"

    records: List[Dict[str, Any]] = []

    epdk_metric_specs = (
        ("ev_stock", "ev_stock", "vehicles", "all_ev", "none"),
        ("sockets", "charging_sockets", "sockets", "none", "commercial_all"),
        ("ac", "ac_charging_sockets", "sockets", "none", "commercial_ac"),
        ("dc", "dc_charging_sockets", "sockets", "none", "commercial_dc"),
        ("power_mw", "installed_charging_power", "MW", "none", "commercial_all"),
        ("energy_mwh", "monthly_charging_energy", "MWh", "none", "commercial_all"),
    )
    for row in epdk_rows:
        month = str(row["month"])
        src_url = str(row.get("source_url") or "https://www.epdk.gov.tr")
        for key, metric_name, unit, veh_scope, chg_scope in epdk_metric_specs:
            val = row.get(key)
            if val is None:
                continue  # Missing values preserved as absent, never converted to zero
            records.append(
                {
                    "dataset_id": "tr_epdk_monthly",
                    "source_id": "epdk_monthly",
                    "country_code": "TR",
                    "geographic_level": "country",
                    "geographic_id": "TR",
                    "observation_period": month,
                    "temporal_granularity": "monthly",
                    "metric_name": metric_name,
                    "metric_value": float(val),
                    "unit": unit,
                    "vehicle_scope": veh_scope,
                    "charging_scope": chg_scope,
                    "observation_type": "historical_observed",
                    "source_url": src_url,
                    "retrieved_at": retrieved,
                    "published_at": str(row.get("source_report") or month),
                    "quality_flag": "verified",
                    "license": "EPDK public market report",
                    "dataset_version": version,
                }
            )

    odmd_metric_specs = (
        ("bev_sales", "bev_sales", "vehicles", "passenger_car_lcv_bev"),
        ("phev_sales", "phev_sales", "vehicles", "passenger_car_lcv_phev"),
        ("total_car_sales", "total_car_sales", "vehicles", "passenger_car_lcv_all"),
    )
    for row in odmd_rows:
        if row.get("period_type") != "monthly":
            continue  # Strictly separate YTD from single-month series
        month = str(row["period_end"])[:7]
        src_url = str(row.get("source_url") or "https://www.odmd.org.tr")
        for key, metric_name, unit, veh_scope in odmd_metric_specs:
            val = row.get(key)
            if val is None:
                continue
            records.append(
                {
                    "dataset_id": "tr_odmd_monthly",
                    "source_id": "odmd_monthly",
                    "country_code": "TR",
                    "geographic_level": "country",
                    "geographic_id": "TR",
                    "observation_period": month,
                    "temporal_granularity": "monthly",
                    "metric_name": metric_name,
                    "metric_value": float(val),
                    "unit": unit,
                    "vehicle_scope": veh_scope,
                    "charging_scope": "none",
                    "observation_type": "historical_observed",
                    "source_url": src_url,
                    "retrieved_at": retrieved,
                    "published_at": str(row.get("period_end") or month),
                    "quality_flag": "reconciled_with_caveat",
                    "license": "ODMD press bulletin",
                    "dataset_version": version,
                }
            )

    return pd.DataFrame(records, columns=list(FAMILY_A_COLUMNS))
