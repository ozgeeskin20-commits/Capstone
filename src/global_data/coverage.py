"""Data-driven global country coverage classifier (Levels 1-5).

Determines each ISO country's supported analytical capability tiers dynamically
from actual validated datasets present on disk. Never filters by pilot lists,
never uses AHP/TOPSIS/weighted prioritization, and never classifies countries
with economic/population context only as having EV market coverage.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import pandas as pd

from src.global_data.registry import DatasetRegistry
from src.global_data.schema import get_geographic_region

MIN_DETAILED_ANNUAL_PERIODS = 8
MIN_DETAILED_MONTHLY_PERIODS = 18

EV_MARKET_SOURCES = ("epdk_monthly", "odmd_monthly", "iea_global_ev", "eurostat_ev", "eafo")
CHARGING_INFRA_SOURCES = ("uk_dft_evci", "de_bnetza", "fr_irve", "eafo", "epdk_daily")


def _row_has_charging_metric(df: pd.DataFrame) -> bool:
    if df.empty:
        return False
    c_scope = df["charging_scope"].astype(str).str.lower()
    m_name = df["metric_name"].astype(str).str.lower()
    return bool(((c_scope != "none") | m_name.str.contains("charg|evse|capacity_per_evse")).any())


def _row_has_ev_market_metric(df: pd.DataFrame) -> bool:
    if df.empty:
        return False
    m_name = df["metric_name"].astype(str).str.lower()
    return bool(
        m_name.str.contains("stock|sales|registration|electricity_demand|bev|phev").any()
    )


def compute_global_coverage_matrix(
    registry: DatasetRegistry,
    *,
    tr_repo_root: Optional[Path] = None,
    research_cache_countries: Optional[Dict[str, Set[str]]] = None,
) -> pd.DataFrame:
    """Computes Level 1-5 capability matrix dynamically across all observed ISO countries."""
    all_tabular_sources = (
        "epdk_monthly",
        "odmd_monthly",
        "iea_global_ev",
        "eurostat_ev",
        "uk_dft_evci",
        "de_bnetza",
        "fr_irve",
        "eafo",
        "worldbank_wdi",
    )
    raw_wb_meta = registry.load_auxiliary_json("worldbank_wdi", "country_metadata.json")
    wb_country_meta: Dict[str, Dict[str, str]] = raw_wb_meta if isinstance(raw_wb_meta, dict) else {}

    country_records: Dict[str, Dict[str, Any]] = {}

    def _ensure_country(iso2: str, region: Optional[str] = None) -> Dict[str, Any]:
        code = str(iso2).strip().upper()
        if code not in country_records:
            country_records[code] = {
                "country_code": code,
                "geographic_region": get_geographic_region(
                    code, region, country_metadata=wb_country_meta
                ),
                "sources_present": set(),
                "historical_period_counts": {},
                "has_ev_market_data": False,
                "has_charging_infrastructure_data": False,
                "has_macro_economic_context": False,
                "siemens_reference_count": 0,
                "has_operational_research": False,
                "has_tr_detailed_pipeline": False,
            }
        return country_records[code]

    for sid in all_tabular_sources:
        df = registry.load_active_frame(sid)
        if df is None or df.empty:
            continue
        countries_only = df[df["geographic_level"] == "country"]
        for iso2, grp in countries_only.groupby("country_code"):
            rec = _ensure_country(str(iso2))
            rec["sources_present"].add(sid)
            if sid == "worldbank_wdi":
                rec["has_macro_economic_context"] = True
                continue

            if sid in ("epdk_monthly", "odmd_monthly", "eurostat_ev"):
                rec["has_ev_market_data"] = True
            elif sid == "iea_global_ev":
                if _row_has_ev_market_metric(grp):
                    rec["has_ev_market_data"] = True
                if _row_has_charging_metric(grp):
                    rec["has_charging_infrastructure_data"] = True
            elif sid in ("uk_dft_evci", "de_bnetza", "fr_irve", "eafo"):
                rec["has_charging_infrastructure_data"] = True
                if _row_has_ev_market_metric(grp):
                    rec["has_ev_market_data"] = True

            hist = grp[grp["observation_type"] == "historical_observed"]
            for gran, g_grp in hist.groupby("temporal_granularity"):
                prev = rec["historical_period_counts"].get(str(gran), 0)
                rec["historical_period_counts"][str(gran)] = max(
                    prev, int(g_grp["observation_period"].nunique())
                )

    # Family C: Siemens public references
    refs = registry.load_active_json("siemens_refs")
    if isinstance(refs, list):
        for item in refs:
            code = str(item.get("country_code") or "").strip().upper()
            if len(code) == 2 and code.isalpha():
                rec = _ensure_country(code)
                rec["sources_present"].add("siemens_refs")
                rec["siemens_reference_count"] += 1

    # Family B: Operational research datasets (UrbanEV / ACN-Data), isolated when present
    if research_cache_countries:
        for sid, iso_codes in research_cache_countries.items():
            for code in iso_codes:
                rec = _ensure_country(code)
                rec["sources_present"].add(sid)
                rec["has_operational_research"] = True

    # Family D / Level 5: Preserve existing Türkiye national + 81-province pipeline
    if tr_repo_root is not None:
        manifest_path = Path(tr_repo_root) / "data" / "current" / "manifest.json"
        if manifest_path.exists():
            rec = _ensure_country("TR")
            rec["sources_present"].update({"epdk_daily", "epdk_monthly", "odmd_monthly"})
            rec["has_ev_market_data"] = True
            rec["has_charging_infrastructure_data"] = True
            rec["has_tr_detailed_pipeline"] = True

    rows: List[Dict[str, Any]] = []
    for code in sorted(country_records):
        rec = country_records[code]
        hist_counts = rec["historical_period_counts"]
        max_annual = hist_counts.get("annual", 0)
        max_monthly = hist_counts.get("monthly", 0)

        # Economic/population context alone or marketing references alone NEVER qualify as EV market coverage.
        has_ev_or_infra = bool(
            rec["has_ev_market_data"]
            or rec["has_charging_infrastructure_data"]
            or rec["has_tr_detailed_pipeline"]
        )
        level_1 = has_ev_or_infra
        level_2 = has_ev_or_infra and (
            max_annual >= MIN_DETAILED_ANNUAL_PERIODS
            or max_monthly >= MIN_DETAILED_MONTHLY_PERIODS
            or rec["has_tr_detailed_pipeline"]
        )
        level_3 = rec["siemens_reference_count"] > 0
        level_4 = rec["has_operational_research"]
        level_5 = rec["has_tr_detailed_pipeline"] and code == "TR"

        highest_tier = 1 if level_1 else 0
        for tier_num, enabled in ((2, level_2), (3, level_3), (4, level_4), (5, level_5)):
            if enabled:
                highest_tier = max(highest_tier, tier_num)

        rows.append(
            {
                "country_code": code,
                "geographic_region": rec["geographic_region"],
                "has_ev_market_data": rec["has_ev_market_data"],
                "has_charging_infrastructure_data": rec["has_charging_infrastructure_data"],
                "has_macro_economic_context": rec["has_macro_economic_context"],
                "level_1_global_intelligence": level_1,
                "level_2_detailed_country": level_2,
                "level_3_siemens_commercial": level_3,
                "level_4_operational_forecasting": level_4,
                "level_5_turkiye_detailed": level_5,
                "highest_analytical_level": highest_tier,
                "annual_periods_observed": max_annual,
                "monthly_periods_observed": max_monthly,
                "siemens_reference_count": rec["siemens_reference_count"],
                "sources_present": ", ".join(sorted(rec["sources_present"])),
            }
        )

    if not rows:
        return pd.DataFrame(
            columns=[
                "country_code",
                "geographic_region",
                "has_ev_market_data",
                "has_charging_infrastructure_data",
                "has_macro_economic_context",
                "level_1_global_intelligence",
                "level_2_detailed_country",
                "level_3_siemens_commercial",
                "level_4_operational_forecasting",
                "level_5_turkiye_detailed",
                "highest_analytical_level",
                "annual_periods_observed",
                "monthly_periods_observed",
                "siemens_reference_count",
                "sources_present",
            ]
        )

    return pd.DataFrame(rows).sort_values(["geographic_region", "country_code"]).reset_index(drop=True)
