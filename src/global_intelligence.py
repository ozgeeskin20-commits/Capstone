"""Global EV Market & Spatial Economics Intelligence Engine (S02-01).

Consumes ONLY validated local snapshots under `data/global/` via `DatasetRegistry`
and existing verified Türkiye repository artifacts (zero live API calls).

Enforces strict scientific comparability:
- Never mixes `historical_observed` with `source_projection` (`STEPS`/`CPS`).
- Never mixes `macro_region` aggregates (`WORLD`, `EU27`, etc.) with ISO2 countries.
- Never sums overlapping sources (`iea_global_ev` vs `eurostat_ev` vs national registers);
  applies explicit source precedence per metric family.
- Distinguishes `vehicle_stock`, `ev_sales`, and `new_vehicle_registrations`.
- Distinguishes `charging_stations`, `charging_devices` (UK legacy), `charging_points` (EVSE),
  and EPDK `sockets`.
- Never interprets Germany BNetzA active commissioning-year survival counts as historical
  national infrastructure totals.
- Never fills missing observations with zeros.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.global_data.coverage import compute_global_coverage_matrix
from src.global_data.freshness import assess_source_freshness
from src.global_data.policies import build_update_readiness_matrix, get_source_policy
from src.global_data.registry import REPO_ROOT, DatasetRegistry, SourceState

# Fallback ISO2 -> ISO3 mapping for territories/countries lacking World Bank WDI metadata
_ISO2_TO_ISO3_FALLBACK: Dict[str, str] = {
    "TR": "TUR",
    "DE": "DEU",
    "GB": "GBR",
    "FR": "FRA",
    "IT": "ITA",
    "ES": "ESP",
    "NL": "NLD",
    "NO": "NOR",
    "SE": "SWE",
    "DK": "DNK",
    "FI": "FIN",
    "BE": "BEL",
    "AT": "AUT",
    "CH": "CHE",
    "PL": "POL",
    "PT": "PRT",
    "IE": "IRL",
    "GR": "GRC",
    "CZ": "CZE",
    "HU": "HUN",
    "RO": "ROU",
    "BG": "BGR",
    "HR": "HRV",
    "SK": "SVK",
    "SI": "SVN",
    "EE": "EST",
    "LV": "LVA",
    "LT": "LTU",
    "LU": "LUX",
    "MT": "MLT",
    "CY": "CYP",
    "IS": "ISL",
    "LI": "LIE",
    "UA": "UKR",
    "US": "USA",
    "CA": "CAN",
    "MX": "MEX",
    "BR": "BRA",
    "AR": "ARG",
    "CL": "CHL",
    "CO": "COL",
    "CR": "CRI",
    "UY": "URY",
    "CN": "CHN",
    "JP": "JPN",
    "KR": "KOR",
    "AU": "AUS",
    "NZ": "NZL",
    "IN": "IND",
    "ID": "IDN",
    "TH": "THA",
    "MY": "MYS",
    "SG": "SGP",
    "VN": "VNM",
    "PH": "PHL",
    "KH": "KHM",
    "LA": "LAO",
    "NP": "NPL",
    "AE": "ARE",
    "SA": "SAU",
    "IL": "ISR",
    "JO": "JOR",
    "MA": "MAR",
    "ZA": "ZAF",
    "SC": "SYC",
    "RU": "RUS",
    "UZ": "UZB",
    "XK": "XKX",
}

VEHICLE_CATEGORIES: Dict[str, Dict[str, Any]] = {
    "passenger_cars": {
        "label_tr": "Binek Otomobil",
        "iea_modes": ("cars", "all_cars"),
        "eurostat_prefix": "cars",
    },
    "buses": {
        "label_tr": "Otobüs",
        "iea_modes": ("buses",),
        "eurostat_prefix": "buses",
    },
    "trucks": {
        "label_tr": "Kamyon (>3,5t / Ağır)",
        "iea_modes": ("trucks",),
        "eurostat_prefix": "trucks_gt3p5",
    },
    "vans_lcv": {
        "label_tr": "Hafif Ticari / Van",
        "iea_modes": ("vans",),
        "eurostat_prefix": "lcv_le3p5",
    },
}

POWERTRAIN_OPTIONS: Tuple[str, ...] = ("EV (BEV+PHEV)", "BEV", "PHEV")


@dataclass
class GlobalIntelligenceBundle:
    """In-memory validated global snapshot bundle keyed by deterministic dataset checksums."""

    cache_key: str
    coverage_df: pd.DataFrame
    country_meta: Dict[str, Dict[str, str]]
    iea_df: pd.DataFrame
    eurostat_df: pd.DataFrame
    worldbank_df: pd.DataFrame
    uk_dft_df: pd.DataFrame
    de_bnetza_df: pd.DataFrame
    fr_irve_df: pd.DataFrame
    siemens_refs: List[Dict[str, Any]]
    siemens_candidates: List[Dict[str, Any]]
    readiness_rows: List[Dict[str, Any]]
    freshness_rows: List[Dict[str, Any]]
    manifests: Dict[str, Dict[str, Any]]


def compute_global_data_signature(
    global_dir: Optional[Path] = None,
    tr_repo_root: Optional[Path] = None,
) -> str:
    """Computes a lightweight deterministic cache key from disk manifests and TR snapshot."""
    reg = DatasetRegistry(global_dir)
    key = reg.compute_cache_key()
    root = Path(tr_repo_root) if tr_repo_root is not None else REPO_ROOT
    tr_manifest = root / "data" / "current" / "manifest.json"
    if tr_manifest.exists():
        st_stat = tr_manifest.stat()
        return f"{key}|tr:{st_stat.st_mtime_ns}_{st_stat.st_size}"
    return key


def _safe_load_frame(reg: DatasetRegistry, source_id: str) -> pd.DataFrame:
    df = reg.load_active_frame(source_id)
    return df if df is not None else pd.DataFrame()


def load_global_intelligence_bundle(
    global_dir: Optional[Path] = None,
    tr_repo_root: Optional[Path] = None,
) -> GlobalIntelligenceBundle:
    """Loads all validated local global datasets and metadata with zero network calls."""
    reg = DatasetRegistry(global_dir)
    repo_root = Path(tr_repo_root) if tr_repo_root is not None else REPO_ROOT

    wb_meta_raw = reg.load_auxiliary_json("worldbank_wdi", "country_metadata.json")
    country_meta: Dict[str, Dict[str, str]] = wb_meta_raw if isinstance(wb_meta_raw, dict) else {}

    coverage_df = compute_global_coverage_matrix(reg, tr_repo_root=repo_root)
    if not coverage_df.empty:
        coverage_df = coverage_df.copy()
        coverage_df["country_name"] = coverage_df["country_code"].map(
            lambda c: (country_meta.get(c) or {}).get("name") or c
        )
        coverage_df["iso3"] = coverage_df["country_code"].map(
            lambda c: (country_meta.get(c) or {}).get("iso3") or _ISO2_TO_ISO3_FALLBACK.get(c, "")
        )

    manifests: Dict[str, Dict[str, Any]] = {}
    for sid in (
        "worldbank_wdi",
        "iea_global_ev",
        "eurostat_ev",
        "uk_dft_evci",
        "de_bnetza",
        "fr_irve",
        "siemens_refs",
    ):
        m_path = reg.source_dir(sid) / "manifest.json"
        if m_path.exists():
            manifests[sid] = json.loads(m_path.read_text(encoding="utf-8"))

    readiness_rows = build_update_readiness_matrix(registry=reg, tr_data_root=repo_root)
    freshness_rows: List[Dict[str, Any]] = []
    for row in readiness_rows:
        sid = row["source_id"]
        st_obj = reg.get_state(sid)
        if st_obj is None and row.get("current_state_status") == "verified_existing_repo_snapshot":
            st_obj = SourceState(
                source_id=sid,
                status="ok",
                sha256="repo_snapshot_verified",
                latest_published_observation_date=row.get("last_validated_observation_date"),
            )
        freshness_rows.append(assess_source_freshness(get_source_policy(sid), st_obj).__dict__)

    refs_raw = reg.load_active_json("siemens_refs")
    cands_raw = reg.load_auxiliary_json("siemens_refs", "candidate_announcements.json")

    return GlobalIntelligenceBundle(
        cache_key=compute_global_data_signature(global_dir=global_dir, tr_repo_root=repo_root),
        coverage_df=coverage_df,
        country_meta=country_meta,
        iea_df=_safe_load_frame(reg, "iea_global_ev"),
        eurostat_df=_safe_load_frame(reg, "eurostat_ev"),
        worldbank_df=_safe_load_frame(reg, "worldbank_wdi"),
        uk_dft_df=_safe_load_frame(reg, "uk_dft_evci"),
        de_bnetza_df=_safe_load_frame(reg, "de_bnetza"),
        fr_irve_df=_safe_load_frame(reg, "fr_irve"),
        siemens_refs=refs_raw if isinstance(refs_raw, list) else [],
        siemens_candidates=cands_raw if isinstance(cands_raw, list) else [],
        readiness_rows=readiness_rows,
        freshness_rows=freshness_rows,
        manifests=manifests,
    )


def _country_label(code: str, country_meta: Dict[str, Dict[str, str]]) -> str:
    name = (country_meta.get(code) or {}).get("name")
    return f"{name} ({code})" if name and name != code else code


def _country_iso3(code: str, country_meta: Dict[str, Dict[str, str]]) -> str:
    return (country_meta.get(code) or {}).get("iso3") or _ISO2_TO_ISO3_FALLBACK.get(code, "")


def _extract_iea_vehicle_series(
    iea_df: pd.DataFrame,
    *,
    metric_name: str,
    vehicle_category: str,
    powertrain: str,
    geographic_level: str = "country",
) -> pd.DataFrame:
    """Extracts non-overlapping historical IEA vehicle stock/sales/share/demand series."""
    if iea_df.empty:
        return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])

    cat_cfg = VEHICLE_CATEGORIES[vehicle_category]
    modes = cat_cfg["iea_modes"]

    sub = iea_df[
        (iea_df["geographic_level"] == geographic_level)
        & (iea_df["observation_type"] == "historical_observed")
        & (iea_df["metric_name"] == metric_name)
    ].copy()
    if sub.empty:
        return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])

    if metric_name == "electricity_demand":
        # IEA electricity_demand uses vehicle_scope like `cars_ev`, `buses_ev`, `trucks_ev`, `vans_ev`, `ev_ev`
        target_scopes = {f"{m}_ev" for m in modes}
        sub = sub[sub["vehicle_scope"].isin(target_scopes)]
    elif metric_name in ("ev_stock_share", "ev_sales_share"):
        # Shares in IEA are reported under powertrain `EV` (cars_ev, buses_ev, etc.)
        target_scopes = {f"{m}_ev" for m in modes}
        sub = sub[sub["vehicle_scope"].isin(target_scopes)]
    else:
        if powertrain == "BEV":
            target_scopes = {f"{m}_bev" for m in modes}
            sub = sub[sub["vehicle_scope"].isin(target_scopes)]
        elif powertrain == "PHEV":
            target_scopes = {f"{m}_phev" for m in modes}
            sub = sub[sub["vehicle_scope"].isin(target_scopes)]
        else:
            # Prefer explicit combined `<mode>_ev` when present; fall back to summing disjoint BEV+PHEV
            ev_scopes = {f"{m}_ev" for m in modes}
            bev_phev_scopes = {f"{m}_bev" for m in modes} | {f"{m}_phev" for m in modes}
            ev_rows = sub[sub["vehicle_scope"].isin(ev_scopes)].copy()
            bp_rows = sub[sub["vehicle_scope"].isin(bev_phev_scopes)].copy()
            if not bp_rows.empty:
                bp_sum = (
                    bp_rows.groupby(["country_code", "observation_period", "unit", "published_at"], as_index=False)[
                        "metric_value"
                    ]
                    .sum()
                )
                bp_sum["source_id"] = "iea_global_ev"
                bp_sum["priority"] = 2
            else:
                bp_sum = pd.DataFrame()
            if not ev_rows.empty:
                ev_part = ev_rows[
                    ["country_code", "observation_period", "unit", "published_at", "metric_value"]
                ].copy()
                ev_part["source_id"] = "iea_global_ev"
                ev_part["priority"] = 1
            else:
                ev_part = pd.DataFrame()
            combined = pd.concat([ev_part, bp_sum], ignore_index=True)
            if combined.empty:
                return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])
            combined = (
                combined.sort_values("priority")
                .drop_duplicates(subset=["country_code", "observation_period"], keep="first")
                .drop(columns=["priority"])
            )
            combined["year"] = combined["observation_period"].astype(int)
            return combined.rename(columns={"metric_value": "value"})[
                ["country_code", "year", "value", "unit", "source_id", "published_at"]
            ].reset_index(drop=True)

    if sub.empty:
        return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])

    # If multiple mode variants exist (e.g. `cars` vs `all_cars`), prefer primary mode (`cars` first)
    primary_mode = modes[0]
    sub["_prio"] = np.where(sub["vehicle_scope"].str.startswith(f"{primary_mode}_"), 0, 1)
    sub = (
        sub.sort_values("_prio")
        .drop_duplicates(subset=["country_code", "observation_period"], keep="first")
        .copy()
    )
    sub["year"] = sub["observation_period"].astype(int)
    return sub.rename(columns={"metric_value": "value"})[
        ["country_code", "year", "value", "unit", "source_id", "published_at"]
    ].reset_index(drop=True)


def _extract_eurostat_vehicle_series(
    eurostat_df: pd.DataFrame,
    *,
    metric_name: str,
    vehicle_category: str,
    powertrain: str,
    geographic_level: str = "country",
) -> pd.DataFrame:
    """Extracts non-overlapping Eurostat vehicle stock or registration series."""
    if eurostat_df.empty:
        return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])

    prefix = VEHICLE_CATEGORIES[vehicle_category]["eurostat_prefix"]
    sub = eurostat_df[
        (eurostat_df["geographic_level"] == geographic_level)
        & (eurostat_df["observation_type"] == "historical_observed")
        & (eurostat_df["metric_name"] == metric_name)
    ].copy()
    if sub.empty:
        return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])

    if powertrain == "BEV":
        sub = sub[sub["vehicle_scope"] == f"{prefix}_bev"]
    elif powertrain == "PHEV":
        sub = sub[sub["vehicle_scope"].isin([f"{prefix}_phev_petrol", f"{prefix}_phev_diesel"])]
        if sub.empty:
            return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])
        sub = (
            sub.groupby(["country_code", "observation_period", "unit", "published_at"], as_index=False)["metric_value"]
            .sum()
        )
    else:
        sub = sub[
            sub["vehicle_scope"].isin([f"{prefix}_bev", f"{prefix}_phev_petrol", f"{prefix}_phev_diesel"])
        ]
        if sub.empty:
            return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])
        # Require at least BEV to avoid summing PHEV-only fragments without BEV
        bev_keys = set(
            zip(
                sub.loc[sub["vehicle_scope"] == f"{prefix}_bev", "country_code"],
                sub.loc[sub["vehicle_scope"] == f"{prefix}_bev", "observation_period"],
            )
        )
        sub = sub[
            [
                (c, p) in bev_keys
                for c, p in zip(sub["country_code"], sub["observation_period"])
            ]
        ]
        if sub.empty:
            return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])
        sub = (
            sub.groupby(["country_code", "observation_period", "unit", "published_at"], as_index=False)["metric_value"]
            .sum()
        )

    sub["source_id"] = "eurostat_ev"
    sub["year"] = sub["observation_period"].astype(int)
    return sub.rename(columns={"metric_value": "value"})[
        ["country_code", "year", "value", "unit", "source_id", "published_at"]
    ].reset_index(drop=True)


def get_comparable_vehicle_series(
    bundle: GlobalIntelligenceBundle,
    *,
    metric_family: str,
    vehicle_category: str = "passenger_cars",
    powertrain: str = "EV (BEV+PHEV)",
    geographic_level: str = "country",
) -> pd.DataFrame:
    """Returns comparable non-overlapping vehicle series with explicit source precedence.

    Precedence rules:
    - `ev_stock`: Eurostat (`eurostat_ev`, official national vehicle registers) takes precedence
      over IEA (`iea_global_ev`) when both exist for the same `(country_code, year)`;
      IEA fills all remaining global countries without double-counting.
    - `ev_sales`: IEA (`iea_global_ev`) sales only (never conflated with registrations).
    - `new_registrations`: Eurostat (`eurostat_ev`) registrations only (never conflated with sales).
    - `ev_stock_share` / `ev_sales_share` / `electricity_demand`: IEA (`iea_global_ev`).
    """
    if metric_family == "ev_stock":
        eu_df = _extract_eurostat_vehicle_series(
            bundle.eurostat_df,
            metric_name="vehicle_stock",
            vehicle_category=vehicle_category,
            powertrain=powertrain,
            geographic_level=geographic_level,
        )
        iea_df = _extract_iea_vehicle_series(
            bundle.iea_df,
            metric_name="ev_stock",
            vehicle_category=vehicle_category,
            powertrain=powertrain,
            geographic_level=geographic_level,
        )
        if not eu_df.empty:
            eu_df["priority"] = 1
        if not iea_df.empty:
            iea_df["priority"] = 2
        merged = pd.concat([eu_df, iea_df], ignore_index=True)
        if merged.empty:
            return pd.DataFrame(columns=["country_code", "year", "value", "unit", "source_id", "published_at"])
        merged = (
            merged.sort_values("priority")
            .drop_duplicates(subset=["country_code", "year"], keep="first")
            .drop(columns=["priority"])
            .sort_values(["country_code", "year"])
            .reset_index(drop=True)
        )
        return merged

    if metric_family == "ev_sales":
        return _extract_iea_vehicle_series(
            bundle.iea_df,
            metric_name="ev_sales",
            vehicle_category=vehicle_category,
            powertrain=powertrain,
            geographic_level=geographic_level,
        )

    if metric_family == "new_registrations":
        return _extract_eurostat_vehicle_series(
            bundle.eurostat_df,
            metric_name="new_vehicle_registrations",
            vehicle_category=vehicle_category,
            powertrain=powertrain,
            geographic_level=geographic_level,
        )

    if metric_family in ("ev_stock_share", "ev_sales_share", "electricity_demand"):
        return _extract_iea_vehicle_series(
            bundle.iea_df,
            metric_name=metric_family,
            vehicle_category=vehicle_category,
            powertrain=powertrain,
            geographic_level=geographic_level,
        )

    raise ValueError(f"Unsupported vehicle metric family: '{metric_family}'")


def get_comparable_charging_series(
    bundle: GlobalIntelligenceBundle,
    *,
    geographic_level: str = "country",
) -> pd.DataFrame:
    """Returns comparable annual public charging points (EVSE) series across countries.

    Uses IEA disjoint public EVSE categories (`slow + fast + ultra-fast`), and supplements
    latest national EVSE snapshots (`uk_dft_evci` `2026-10` -> `2026` EV chargers, `de_bnetza`
    `2026-12-08` -> `2026`, `fr_irve` `2026-12-22` -> `2026`) only for year `2026` where IEA
    annual series ends at `2025`. Never mixes `de_bnetza` commissioning-year survival counts.
    """
    frames: List[pd.DataFrame] = []

    if not bundle.iea_df.empty:
        iea_chg = bundle.iea_df[
            (bundle.iea_df["geographic_level"] == geographic_level)
            & (bundle.iea_df["observation_type"] == "historical_observed")
            & (bundle.iea_df["metric_name"] == "ev_charging_points")
            & (
                bundle.iea_df["charging_scope"].isin(
                    ["publicly_available_slow", "publicly_available_fast", "publicly_available_ultra-fast"]
                )
            )
        ].copy()
        if not iea_chg.empty:
            piv = (
                iea_chg.pivot_table(
                    index=["country_code", "observation_period", "unit", "published_at"],
                    columns="charging_scope",
                    values="metric_value",
                    aggfunc="first",
                )
                .reset_index()
            )
            piv.columns.name = None
            tier_cols = [
                c
                for c in ("publicly_available_slow", "publicly_available_fast", "publicly_available_ultra-fast")
                if c in piv.columns
            ]
            piv["value"] = piv[tier_cols].sum(axis=1, min_count=1)
            piv["slow_points"] = piv["publicly_available_slow"] if "publicly_available_slow" in piv.columns else np.nan
            fast_cols = [c for c in ("publicly_available_fast", "publicly_available_ultra-fast") if c in piv.columns]
            piv["fast_plus_ultrafast_points"] = piv[fast_cols].sum(axis=1, min_count=1) if fast_cols else np.nan
            piv["year"] = piv["observation_period"].astype(int)
            piv["source_id"] = "iea_global_ev"
            frames.append(
                piv[
                    [
                        "country_code",
                        "year",
                        "value",
                        "slow_points",
                        "fast_plus_ultrafast_points",
                        "unit",
                        "source_id",
                        "published_at",
                    ]
                ]
            )

    if geographic_level == "country":
        # National latest-year EVSE registers (2026) kept strictly on their own register year
        if not bundle.uk_dft_df.empty:
            uk_oct = bundle.uk_dft_df[
                (bundle.uk_dft_df["metric_name"] == "public_ev_chargers")
                & (bundle.uk_dft_df["charging_scope"].isin(["all_public", "public_fast_ge_50kw"]))
            ].copy()
            if not uk_oct.empty:
                uk_oct["year"] = uk_oct["observation_period"].astype(str).str.slice(0, 4).astype(int)
                # Take latest month within each year (e.g. 2025-10, 2026-10) ONLY for 2026+ not covered by IEA
                uk_2026 = uk_oct[uk_oct["year"] >= 2026]
                if not uk_2026.empty:
                    latest_p = uk_2026["observation_period"].max()
                    snap = uk_2026[uk_2026["observation_period"] == latest_p]
                    tot_row = snap[snap["charging_scope"] == "all_public"]
                    fast_row = snap[snap["charging_scope"] == "public_fast_ge_50kw"]
                    if not tot_row.empty:
                        tot_val = float(tot_row["metric_value"].iloc[0])
                        fast_val = float(fast_row["metric_value"].iloc[0]) if not fast_row.empty else np.nan
                        frames.append(
                            pd.DataFrame(
                                [
                                    {
                                        "country_code": "GB",
                                        "year": int(latest_p[:4]),
                                        "value": tot_val,
                                        "slow_points": tot_val - fast_val if not np.isnan(fast_val) else np.nan,
                                        "fast_plus_ultrafast_points": fast_val,
                                        "unit": "charging_points",
                                        "source_id": "uk_dft_evci",
                                        "published_at": str(tot_row["published_at"].iloc[0]),
                                    }
                                ]
                            )
                        )

        for nat_df, sid, cc in (
            (bundle.de_bnetza_df, "de_bnetza", "DE"),
            (bundle.fr_irve_df, "fr_irve", "FR"),
        ):
            if nat_df.empty:
                continue
            daily = nat_df[
                (nat_df["temporal_granularity"] == "daily")
                & (nat_df["metric_name"] == "charging_points")
                & (nat_df["charging_scope"].isin(["all_public", "public_ac", "public_dc"]))
            ]
            if daily.empty:
                continue
            latest_d = daily["observation_period"].max()
            snap = daily[daily["observation_period"] == latest_d]
            tot_r = snap[snap["charging_scope"] == "all_public"]
            if tot_r.empty:
                continue
            ac_r = snap[snap["charging_scope"] == "public_ac"]
            dc_r = snap[snap["charging_scope"] == "public_dc"]
            frames.append(
                pd.DataFrame(
                    [
                        {
                            "country_code": cc,
                            "year": int(str(latest_d)[:4]),
                            "value": float(tot_r["metric_value"].iloc[0]),
                            "slow_points": float(ac_r["metric_value"].iloc[0]) if not ac_r.empty else np.nan,
                            "fast_plus_ultrafast_points": float(dc_r["metric_value"].iloc[0]) if not dc_r.empty else np.nan,
                            "unit": "charging_points",
                            "source_id": sid,
                            "published_at": str(tot_r["published_at"].iloc[0]),
                        }
                    ]
                )
            )

    if not frames:
        return pd.DataFrame(
            columns=[
                "country_code",
                "year",
                "value",
                "slow_points",
                "fast_plus_ultrafast_points",
                "unit",
                "source_id",
                "published_at",
            ]
        )

    combined = pd.concat(frames, ignore_index=True)
    # IEA takes precedence on historical annual series <=2025; national registers supply 2026+
    combined["_prio"] = np.where(combined["source_id"] == "iea_global_ev", 0, 1)
    return (
        combined.sort_values("_prio")
        .drop_duplicates(subset=["country_code", "year"], keep="first")
        .drop(columns=["_prio"])
        .sort_values(["country_code", "year"])
        .reset_index(drop=True)
    )


def _extract_worldbank_wide(worldbank_df: pd.DataFrame) -> pd.DataFrame:
    """Pivots World Bank annual population, GDP, and GDP/capita into country-year columns."""
    if worldbank_df.empty:
        return pd.DataFrame(
            columns=["country_code", "year", "population_total", "gdp_current_usd", "gdp_per_capita_usd", "wb_published_at"]
        )
    sub = worldbank_df[worldbank_df["geographic_level"] == "country"].copy()
    sub["year"] = sub["observation_period"].astype(int)
    piv = (
        sub.pivot_table(
            index=["country_code", "year"],
            columns="metric_name",
            values="metric_value",
            aggfunc="first",
        )
        .reset_index()
    )
    piv.columns.name = None
    for col in ("population_total", "gdp_current_usd", "gdp_per_capita_usd"):
        if col not in piv.columns:
            piv[col] = np.nan
    pub_map = sub.groupby(["country_code", "year"])["published_at"].first().reset_index().rename(columns={"published_at": "wb_published_at"})
    return piv.merge(pub_map, on=["country_code", "year"], how="left")


def _compute_same_source_yoy(df: pd.DataFrame, val_col: str, out_col: str) -> pd.DataFrame:
    """Computes YoY % growth strictly between consecutive `t-1` and `t` from the SAME source_id."""
    if df.empty:
        return pd.DataFrame(columns=["country_code", "year", out_col])
    work = df[["country_code", "year", "source_id", val_col]].sort_values(["country_code", "year"]).copy()
    prev = work.copy()
    prev["year"] = prev["year"] + 1
    prev = prev.rename(columns={val_col: "_prev_val", "source_id": "_prev_src"})
    joined = work.merge(prev, on=["country_code", "year"], how="left")
    valid = (
        joined["source_id"].eq(joined["_prev_src"])
        & joined["_prev_val"].notna()
        & (joined["_prev_val"] > 0)
        & joined[val_col].notna()
    )
    joined[out_col] = np.where(valid, ((joined[val_col] - joined["_prev_val"]) / joined["_prev_val"]) * 100.0, np.nan)
    return joined[["country_code", "year", out_col]]


def compute_spatial_economics_table(
    bundle: GlobalIntelligenceBundle,
    *,
    year: int,
    vehicle_category: str = "passenger_cars",
    powertrain: str = "EV (BEV+PHEV)",
    region_filter: Optional[str] = None,
) -> pd.DataFrame:
    """Builds country-level EV & Spatial Economics table for an exact observation year.

    Every derived ratio requires exact matching `(country_code, year)` numerators and
    denominators; missing observations stay `NaN` (never 0).
    """
    stock_df = get_comparable_vehicle_series(
        bundle,
        metric_family="ev_stock",
        vehicle_category=vehicle_category,
        powertrain=powertrain,
    )
    sales_df = get_comparable_vehicle_series(
        bundle,
        metric_family="ev_sales",
        vehicle_category=vehicle_category,
        powertrain=powertrain,
    )
    reg_df = get_comparable_vehicle_series(
        bundle,
        metric_family="new_registrations",
        vehicle_category=vehicle_category,
        powertrain=powertrain,
    )
    share_df = get_comparable_vehicle_series(
        bundle,
        metric_family="ev_stock_share",
        vehicle_category=vehicle_category,
        powertrain=powertrain,
    )
    elec_df = get_comparable_vehicle_series(
        bundle,
        metric_family="electricity_demand",
        vehicle_category=vehicle_category,
        powertrain=powertrain,
    )
    chg_df = get_comparable_charging_series(bundle, geographic_level="country")
    wb_df = _extract_worldbank_wide(bundle.worldbank_df)

    stock_yoy = _compute_same_source_yoy(stock_df, "value", "ev_stock_yoy_pct")
    chg_yoy = _compute_same_source_yoy(chg_df, "value", "charging_points_yoy_pct")

    s_y = stock_df[stock_df["year"] == year].rename(columns={"value": "ev_stock", "source_id": "ev_stock_source"})
    sa_y = sales_df[sales_df["year"] == year].rename(columns={"value": "ev_sales", "source_id": "ev_sales_source"})
    rg_y = reg_df[reg_df["year"] == year].rename(columns={"value": "new_registrations", "source_id": "registrations_source"})
    sh_y = share_df[share_df["year"] == year].rename(columns={"value": "ev_stock_share_pct"})
    el_y = elec_df[elec_df["year"] == year].rename(columns={"value": "electricity_demand_gwh"})
    ch_y = chg_df[chg_df["year"] == year].rename(columns={"value": "public_charging_points", "source_id": "charging_source"})
    wb_y = wb_df[wb_df["year"] == year]
    sy_y = stock_yoy[stock_yoy["year"] == year]
    cy_y = chg_yoy[chg_yoy["year"] == year]

    # Universe of countries that have EV market or charging infrastructure in ANY year (never economic-only!)
    cov = bundle.coverage_df
    if cov.empty:
        return pd.DataFrame()
    eligible = cov[cov["has_ev_market_data"] | cov["has_charging_infrastructure_data"]].copy()
    if region_filter and region_filter != "Tüm Bölgeler":
        eligible = eligible[eligible["geographic_region"] == region_filter]
    if eligible.empty:
        return pd.DataFrame()

    base = eligible[
        [
            "country_code",
            "country_name",
            "iso3",
            "geographic_region",
            "has_ev_market_data",
            "has_charging_infrastructure_data",
        ]
    ].copy()
    base["year"] = int(year)

    for sub_df, cols in (
        (s_y, ["country_code", "ev_stock", "ev_stock_source"]),
        (sa_y, ["country_code", "ev_sales", "ev_sales_source"]),
        (rg_y, ["country_code", "new_registrations", "registrations_source"]),
        (sh_y, ["country_code", "ev_stock_share_pct"]),
        (el_y, ["country_code", "electricity_demand_gwh"]),
        (ch_y, ["country_code", "public_charging_points", "slow_points", "fast_plus_ultrafast_points", "charging_source"]),
        (wb_y, ["country_code", "population_total", "gdp_current_usd", "gdp_per_capita_usd"]),
        (sy_y, ["country_code", "ev_stock_yoy_pct"]),
        (cy_y, ["country_code", "charging_points_yoy_pct"]),
    ):
        if not sub_df.empty:
            base = base.merge(sub_df[cols], on="country_code", how="left")
        else:
            for col in cols:
                if col != "country_code" and col not in base.columns:
                    base[col] = np.nan

    # Spatial economics ratios (strictly requiring matching-year non-zero denominators)
    pop_valid = base["population_total"].notna() & (base["population_total"] > 0)
    gdp_valid = base["gdp_current_usd"].notna() & (base["gdp_current_usd"] > 0)
    chg_valid = base["public_charging_points"].notna() & (base["public_charging_points"] > 0)

    base["evs_per_1000_inhabitants"] = np.where(
        base["ev_stock"].notna() & pop_valid,
        (base["ev_stock"] / base["population_total"]) * 1000.0,
        np.nan,
    )
    base["charging_points_per_100k_inhabitants"] = np.where(
        base["public_charging_points"].notna() & pop_valid,
        (base["public_charging_points"] / base["population_total"]) * 100_000.0,
        np.nan,
    )
    base["evs_per_charging_point"] = np.where(
        base["ev_stock"].notna() & chg_valid,
        base["ev_stock"] / base["public_charging_points"],
        np.nan,
    )
    base["charging_points_per_1b_usd_gdp"] = np.where(
        base["public_charging_points"].notna() & gdp_valid,
        (base["public_charging_points"] / base["gdp_current_usd"]) * 1e9,
        np.nan,
    )

    return base.sort_values(["geographic_region", "country_code"]).reset_index(drop=True)


def get_national_register_details(bundle: GlobalIntelligenceBundle) -> Dict[str, Dict[str, Any]]:
    """Extracts verified national charging register breakdowns (`DE`, `GB`, `FR`) without mixing definitions."""
    details: Dict[str, Dict[str, Any]] = {}

    if not bundle.de_bnetza_df.empty:
        de_daily = bundle.de_bnetza_df[bundle.de_bnetza_df["temporal_granularity"] == "daily"].copy()
        if not de_daily.empty:
            snap_date = str(de_daily["observation_period"].max())
            snap = de_daily[de_daily["observation_period"] == snap_date]
            details["DE"] = {
                "source_name": "Bundesnetzagentur Ladesäulenregister",
                "snapshot_date": snap_date,
                "rows": snap[["metric_name", "charging_scope", "metric_value", "unit"]].to_dict("records"),
                "caveat": "Includes notified active facilities (`In Betrieb`). Commissioning-year counts reflect active-register survival, not historical national totals.",
            }

    if not bundle.uk_dft_df.empty:
        uk_chargers = bundle.uk_dft_df[bundle.uk_dft_df["metric_name"] == "public_ev_chargers"].copy()
        uk_devices = bundle.uk_dft_df[bundle.uk_dft_df["metric_name"] == "public_charging_devices"].copy()
        latest_c = str(uk_chargers["observation_period"].max()) if not uk_chargers.empty else None
        latest_d = str(uk_devices["observation_period"].max()) if not uk_devices.empty else None
        details["GB"] = {
            "source_name": "UK Department for Transport (EVCI)",
            "snapshot_date": latest_c or latest_d,
            "chargers_rows": (
                uk_chargers[uk_chargers["observation_period"] == latest_c][
                    ["metric_name", "charging_scope", "metric_value", "unit"]
                ].to_dict("records")
                if latest_c
                else []
            ),
            "devices_series": uk_devices[uk_devices["charging_scope"] == "all_public"][
                ["observation_period", "metric_value", "unit"]
            ]
            .sort_values("observation_period")
            .to_dict("records")
            if not uk_devices.empty
            else [],
            "caveat": "DfT `ev_chargers` (EVSE) and legacy `charging_devices` (`evci9001`) measure different physical units and are never summed.",
        }

    if not bundle.fr_irve_df.empty:
        snap_date = str(bundle.fr_irve_df["observation_period"].max())
        snap = bundle.fr_irve_df[bundle.fr_irve_df["observation_period"] == snap_date]
        details["FR"] = {
            "source_name": "France Base Nationale des IRVE (data.gouv.fr)",
            "snapshot_date": snap_date,
            "rows": snap[["metric_name", "charging_scope", "metric_value", "unit"]].to_dict("records"),
            "caveat": "Points reporting >1,500 kW (Watt-vs-kW operator entries) are reported separately as excluded outliers rather than silently rescaled.",
        }

    return details


def get_iea_projections_table(
    bundle: GlobalIntelligenceBundle,
    *,
    vehicle_category: str = "passenger_cars",
    powertrain: str = "EV (BEV+PHEV)",
) -> pd.DataFrame:
    """Returns strictly separated IEA `source_projection` (`STEPS` / `CPS`) series."""
    if bundle.iea_df.empty:
        return pd.DataFrame()
    proj = bundle.iea_df[bundle.iea_df["observation_type"] == "source_projection"].copy()
    if proj.empty:
        return pd.DataFrame()
    modes = VEHICLE_CATEGORIES[vehicle_category]["iea_modes"]
    target_prefixes = tuple(f"{m}_" for m in modes)
    proj = proj[
        proj["metric_name"].str.startswith(("ev_stock__", "ev_sales__", "ev_charging_points__", "electricity_demand__"))
        & (proj["vehicle_scope"].str.startswith(target_prefixes) | (proj["vehicle_scope"] == "none"))
    ].copy()
    if powertrain == "BEV":
        proj = proj[proj["vehicle_scope"].str.endswith("_bev") | (proj["vehicle_scope"] == "none")]
    elif powertrain == "PHEV":
        proj = proj[proj["vehicle_scope"].str.endswith("_phev") | (proj["vehicle_scope"] == "none")]
    return proj.sort_values(["geographic_level", "country_code", "metric_name", "observation_period"]).reset_index(drop=True)


def build_siemens_project_table(bundle: GlobalIntelligenceBundle) -> pd.DataFrame:
    """Builds a clean display DataFrame of verified public Siemens eMobility project references."""
    if not bundle.siemens_refs:
        return pd.DataFrame()
    rows: List[Dict[str, Any]] = []
    for item in bundle.siemens_refs:
        cc = str(item.get("country_code") or "").upper()
        c_meta = bundle.country_meta.get(cc) or {}
        rows.append(
            {
                "reference_id": item.get("reference_id"),
                "country_code": cc,
                "country_name": c_meta.get("name") or cc,
                "geographic_region": c_meta.get("region") or "",
                "customer_or_partner": item.get("customer_or_partner"),
                "city_or_site": item.get("city_or_site") or "-",
                "role_type": item.get("role_type"),
                "project_status": item.get("project_status"),
                "reported_charging_points": item.get("reported_charging_points"),
                "scope_summary": item.get("scope_summary"),
                "published_at": item.get("published_at"),
                "source_url": item.get("source_url"),
                "is_complete_market_record": item.get("is_complete_market_record", False),
            }
        )
    return pd.DataFrame(rows)
