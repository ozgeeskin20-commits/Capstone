"""Dynamic forecasting series discovery, continuity extraction, and rolling-origin eligibility.

Reads only validated local datasets (`data/market_demo/` and `data/global/`).
Never hardcodes countries, observation years, or coverage lists; never mixes
incompatible sources, frequencies, vehicle categories, or projections into training data.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.global_data.registry import REPO_ROOT, DatasetRegistry
from src.global_intelligence import VEHICLE_CATEGORIES, compute_global_data_signature

_TR_MARKET_DEMO_DIR = REPO_ROOT / "data" / "market_demo"

# Minimum actual training observations at the earliest rolling origin by frequency
MIN_TRAIN_BY_FREQ: Dict[str, int] = {
    "monthly": 12,
    "quarterly": 8,
    "annual": 6,
}

# Candidate horizons supported by frequency
HORIZONS_BY_FREQ: Dict[str, Tuple[int, ...]] = {
    "monthly": (1, 3, 6),
    "quarterly": (1, 2, 4),
    "annual": (1, 2, 3),
}

# Minimum rolling-origin counts required dynamically for eligibility
MIN_EXPLORATORY_ORIGINS = 3
MIN_SELECTION_ORIGINS = 3
MIN_HOLDOUT_ORIGINS = 3


@dataclass(frozen=True)
class RollingSplitPlan:
    """Purged chronological rolling-origin split for a single `(series, horizon)`."""

    horizon: int
    eligible: bool
    reason: str
    evaluation_tier: str  # ineligible | exploratory | validated
    has_independent_holdout: bool
    selection_origins: Tuple[int, ...]
    holdout_origins: Tuple[int, ...]
    purge_gap_steps: int

    @property
    def n_total_origins(self) -> int:
        return len(self.selection_origins) + len(self.holdout_origins)


@dataclass
class ForecastSeriesSpec:
    """Canonical definition and trailing contiguous data for one forecastable series."""

    series_id: str
    country_code: str
    country_name: str
    source_id: str
    source_label: str
    source_sha256: str
    dataset_version: str
    metric_id: str
    metric_label: str
    unit: str
    frequency: str  # monthly | quarterly | annual
    seasonal_period: Optional[int]  # 12 | 4 | None
    vehicle_category: str  # passenger_cars | buses | trucks | vans_lcv | none
    powertrain: str  # EV (BEV+PHEV) | BEV | PHEV | none
    value_bounds: Tuple[float, Optional[float]]
    is_diffusion_eligible: bool
    is_session_demand: bool  # Always False for market/monthly aggregates
    periods: List[str]
    values: np.ndarray
    reference_current_period: str
    external_projections: pd.DataFrame
    reconciliation_group: Optional[str] = None
    reconciliation_role: Optional[str] = None  # total | component
    reconciliation_children: Tuple[str, ...] = ()

    @property
    def n_obs(self) -> int:
        return len(self.periods)

    @property
    def cutoff_period(self) -> str:
        return self.periods[-1] if self.periods else ""


def compute_rolling_origin_plan(
    n_obs: int,
    horizon: int,
    frequency: str,
    *,
    min_train_override: Optional[int] = None,
) -> RollingSplitPlan:
    """Computes purged chronological rolling origins from actual contiguous observation count.

    To prevent multi-step forecast target overlap between model selection and independent
    holdout evaluation, the first holdout origin `t_hold_0` must satisfy:
        `t_hold_0 >= t_sel_last + horizon`
    ensuring every holdout target `y_{t_hold + h}` lies strictly after all selection targets.
    """
    if horizon < 1:
        return RollingSplitPlan(
            horizon=horizon,
            eligible=False,
            reason="Horizon must be >= 1.",
            evaluation_tier="ineligible",
            has_independent_holdout=False,
            selection_origins=(),
            holdout_origins=(),
            purge_gap_steps=horizon,
        )

    min_train = min_train_override or MIN_TRAIN_BY_FREQ.get(frequency, 6)
    first_origin = min_train - 1
    last_origin = n_obs - 1 - horizon
    if last_origin < first_origin:
        return RollingSplitPlan(
            horizon=horizon,
            eligible=False,
            reason=f"Insufficient continuous observations ({n_obs}) for min_train={min_train} and horizon={horizon}.",
            evaluation_tier="ineligible",
            has_independent_holdout=False,
            selection_origins=(),
            holdout_origins=(),
            purge_gap_steps=horizon,
        )

    all_origins = list(range(first_origin, last_origin + 1))
    if len(all_origins) < MIN_EXPLORATORY_ORIGINS:
        return RollingSplitPlan(
            horizon=horizon,
            eligible=False,
            reason=f"Only {len(all_origins)} rolling origins available (requires >= {MIN_EXPLORATORY_ORIGINS}).",
            evaluation_tier="ineligible",
            has_independent_holdout=False,
            selection_origins=(),
            holdout_origins=(),
            purge_gap_steps=horizon,
        )

    # Check whether a purged independent holdout split is feasible:
    # We need `t_sel_last >= first_origin + (MIN_SELECTION_ORIGINS - 1)`
    # and `t_hold_first = t_sel_last + horizon` such that `last_origin - t_hold_first + 1 >= MIN_HOLDOUT_ORIGINS`.
    min_sel_last = first_origin + (MIN_SELECTION_ORIGINS - 1)
    max_sel_last = last_origin - (MIN_HOLDOUT_ORIGINS - 1) - horizon
    if max_sel_last >= min_sel_last:
        # Allocate ~60% of feasible span to selection, keeping at least MIN_HOLDOUT_ORIGINS for holdout
        feasible_span = max_sel_last - min_sel_last
        sel_last = min_sel_last + int(round(0.55 * feasible_span))
        sel_last = max(min_sel_last, min(max_sel_last, sel_last))
        selection_origins = tuple(range(first_origin, sel_last + 1))
        holdout_origins = tuple(range(sel_last + horizon, last_origin + 1))
        return RollingSplitPlan(
            horizon=horizon,
            eligible=True,
            reason="Purged selection + independent holdout rolling origins available.",
            evaluation_tier="validated",
            has_independent_holdout=True,
            selection_origins=selection_origins,
            holdout_origins=holdout_origins,
            purge_gap_steps=horizon,
        )

    return RollingSplitPlan(
        horizon=horizon,
        eligible=True,
        reason=(
            f"Exploratory rolling CV only ({len(all_origins)} origins); insufficient observations "
            f"for a {horizon}-step purged independent holdout."
        ),
        evaluation_tier="exploratory",
        has_independent_holdout=False,
        selection_origins=tuple(all_origins),
        holdout_origins=(),
        purge_gap_steps=horizon,
    )


def _step_period(period: str, frequency: str, step: int) -> str:
    """Advances an annual (`YYYY`), monthly (`YYYY-MM`), or quarterly (`YYYY-MM` DfT month) period."""
    if frequency == "annual":
        return f"{int(period[:4]) + step:04d}"
    if frequency == "monthly":
        p = pd.Period(period[:7], freq="M") + step
        return str(p)
    if frequency == "quarterly":
        p = pd.Period(period[:7], freq="M") + (3 * step)
        return str(p)
    raise ValueError(f"Unsupported frequency: '{frequency}'")


def advance_periods(last_period: str, frequency: str, horizon: int) -> List[str]:
    """Generates `horizon` future period labels dynamically from any observed cutoff."""
    return [_step_period(last_period, frequency, s) for s in range(1, horizon + 1)]


def _trailing_contiguous(df: pd.DataFrame, period_col: str, val_col: str, frequency: str) -> Tuple[List[str], np.ndarray]:
    """Extracts the longest trailing uninterrupted sequence without bridging missing gaps."""
    clean = df[[period_col, val_col]].dropna().sort_values(period_col).drop_duplicates(subset=[period_col], keep="last")
    if clean.empty:
        return [], np.array([], dtype=float)
    periods = clean[period_col].astype(str).tolist()
    values = pd.to_numeric(clean[val_col], errors="coerce").to_numpy(dtype=float)
    valid_mask = np.isfinite(values)
    periods = [p for p, ok in zip(periods, valid_mask) if ok]
    values = values[valid_mask]
    if not periods:
        return [], np.array([], dtype=float)

    start_idx = 0
    for idx in range(len(periods) - 1, 0, -1):
        expected = _step_period(periods[idx - 1], frequency, 1)
        if periods[idx] != expected:
            start_idx = idx
            break
    return periods[start_idx:], values[start_idx:]


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "missing"


def compute_forecast_data_signature(
    global_dir: Optional[Path] = None,
    market_demo_dir: Optional[Path] = None,
) -> str:
    """Deterministic signature across global snapshots AND Türkiye monthly ODMD/EPDK files."""
    g_sig = compute_global_data_signature(global_dir=global_dir)
    md_dir = Path(market_demo_dir) if market_demo_dir is not None else _TR_MARKET_DEMO_DIR
    parts = [g_sig]
    for fname in ("odmd.json", "epdk.json"):
        fp = md_dir / fname
        if fp.exists():
            st_obj = fp.stat()
            parts.append(f"{fname}:{st_obj.st_mtime_ns}_{st_obj.st_size}")
    return "|".join(parts)


def _load_tr_monthly_specs(
    market_demo_dir: Path,
    country_name: str,
) -> List[ForecastSeriesSpec]:
    specs: List[ForecastSeriesSpec] = []
    odmd_path = market_demo_dir / "odmd.json"
    epdk_path = market_demo_dir / "epdk.json"

    ref_month = ""
    if odmd_path.exists():
        odmd_raw = pd.DataFrame(json.loads(odmd_path.read_text(encoding="utf-8")))
        odmd_m = odmd_raw[odmd_raw["period_type"] == "monthly"].copy()
        odmd_m["month"] = odmd_m["period_end"].astype(str).str.slice(0, 7)
        if not odmd_m.empty:
            ref_month = max(ref_month, str(odmd_m["month"].max()))
        odmd_sha = _sha256_file(odmd_path)
        odmd_ver = f"odmd-monthly-{odmd_m['month'].max()}" if not odmd_m.empty else "odmd-empty"

        for col, m_id, label, unit, pt, bounds, diff_ok in (
            ("bev_sales", "bev_sales", "Aylık BEV Otomobil Satışı (ODMD)", "Araç", "BEV", (0.0, None), False),
            ("phev_sales", "phev_sales", "Aylık PHEV Otomobil Satışı (ODMD)", "Araç", "PHEV", (0.0, None), False),
            ("bev_share_calculated_pct", "bev_sales_share_pct", "Aylık BEV Satış Payı (ODMD, %)", "%", "BEV", (0.0, 100.0), True),
        ):
            if col not in odmd_m.columns:
                continue
            p_list, vals = _trailing_contiguous(odmd_m, "month", col, "monthly")
            if p_list:
                specs.append(
                    ForecastSeriesSpec(
                        series_id=f"TR:odmd_monthly:{m_id}:passenger_cars:{pt}:monthly",
                        country_code="TR",
                        country_name=country_name,
                        source_id="odmd_monthly",
                        source_label="ODMD Aylık Bülten",
                        source_sha256=odmd_sha,
                        dataset_version=odmd_ver,
                        metric_id=m_id,
                        metric_label=label,
                        unit=unit,
                        frequency="monthly",
                        seasonal_period=12,
                        vehicle_category="passenger_cars",
                        powertrain=pt,
                        value_bounds=bounds,
                        is_diffusion_eligible=diff_ok,
                        is_session_demand=False,
                        periods=p_list,
                        values=vals,
                        reference_current_period=ref_month or p_list[-1],
                        external_projections=pd.DataFrame(),
                    )
                )

    if epdk_path.exists():
        epdk_raw = pd.DataFrame(json.loads(epdk_path.read_text(encoding="utf-8")))
        if not epdk_raw.empty:
            ref_month = max(ref_month, str(epdk_raw["month"].max()))
        epdk_sha = _sha256_file(epdk_path)
        epdk_ver = f"epdk-monthly-{epdk_raw['month'].max()}" if not epdk_raw.empty else "epdk-empty"

        epdk_defs = (
            ("sockets", "epdk_monthly_sockets_total", "Ticari Şarj Soketi Sayısı — Toplam (EPDK)", "Soket", "none", "none", (0.0, None), True, "tr_epdk_sockets", "total", ("TR:epdk_monthly:epdk_monthly_sockets_ac:none:none:monthly", "TR:epdk_monthly:epdk_monthly_sockets_dc:none:none:monthly")),
            ("ac", "epdk_monthly_sockets_ac", "Ticari Şarj Soketi Sayısı — AC (EPDK)", "Soket", "none", "none", (0.0, None), True, "tr_epdk_sockets", "component", ()),
            ("dc", "epdk_monthly_sockets_dc", "Ticari Şarj Soketi Sayısı — DC (EPDK)", "Soket", "none", "none", (0.0, None), True, "tr_epdk_sockets", "component", ()),
            ("power_mw", "epdk_monthly_installed_power_mw", "Resmî Kurulu Şarj Gücü (EPDK, MW)", "MW", "none", "none", (0.0, None), True, None, None, ()),
            ("energy_mwh", "epdk_monthly_energy_mwh", "Aylık Şarj Elektrik Tüketimi (EPDK, MWh)", "MWh", "none", "none", (0.0, None), False, None, None, ()),
            ("ev_stock", "epdk_monthly_ev_stock", "Kayıtlı EV Parkı — Aylık (EPDK/TÜİK)", "Araç", "passenger_cars", "EV (BEV+PHEV)", (0.0, None), True, None, None, ()),
        )
        for col, m_id, label, unit, v_cat, pt, bounds, diff_ok, rec_grp, rec_role, rec_children in epdk_defs:
            if col not in epdk_raw.columns:
                continue
            p_list, vals = _trailing_contiguous(epdk_raw, "month", col, "monthly")
            if p_list:
                specs.append(
                    ForecastSeriesSpec(
                        series_id=f"TR:epdk_monthly:{m_id}:{v_cat}:{pt}:monthly",
                        country_code="TR",
                        country_name=country_name,
                        source_id="epdk_monthly",
                        source_label="EPDK Aylık İstatistik Raporu",
                        source_sha256=epdk_sha,
                        dataset_version=epdk_ver,
                        metric_id=m_id,
                        metric_label=label,
                        unit=unit,
                        frequency="monthly",
                        seasonal_period=12,
                        vehicle_category=v_cat,
                        powertrain=pt,
                        value_bounds=bounds,
                        is_diffusion_eligible=diff_ok,
                        is_session_demand=False,
                        periods=p_list,
                        values=vals,
                        reference_current_period=ref_month or p_list[-1],
                        external_projections=pd.DataFrame(),
                        reconciliation_group=rec_grp,
                        reconciliation_role=rec_role,
                        reconciliation_children=rec_children,
                    )
                )
    return specs


def _iea_extract_single_series(
    iea_hist: pd.DataFrame,
    iea_proj: pd.DataFrame,
    *,
    metric_name: str,
    vehicle_category: str,
    powertrain: str,
    charging_scope: str = "none",
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Extracts a single-source historical series and matching external projections from IEA."""
    sub = iea_hist[iea_hist["metric_name"] == metric_name].copy()
    psub = iea_proj[iea_proj["metric_name"].str.startswith(f"{metric_name}__")].copy() if not iea_proj.empty else pd.DataFrame()

    if charging_scope != "none":
        sub = sub[sub["charging_scope"] == charging_scope]
        if not psub.empty:
            psub = psub[psub["charging_scope"] == charging_scope]
        return sub, psub

    modes = VEHICLE_CATEGORIES[vehicle_category]["iea_modes"]
    if metric_name in ("ev_stock_share", "electricity_demand"):
        scopes = {f"{m}_ev" for m in modes}
    elif powertrain == "BEV":
        scopes = {f"{m}_bev" for m in modes}
    elif powertrain == "PHEV":
        scopes = {f"{m}_phev" for m in modes}
    else:
        scopes = {f"{m}_ev" for m in modes}

    sub = sub[sub["vehicle_scope"].isin(scopes)].copy()
    if not sub.empty:
        primary = modes[0]
        sub["_prio"] = np.where(sub["vehicle_scope"].str.startswith(f"{primary}_"), 0, 1)
        sub = sub.sort_values("_prio").drop_duplicates(subset=["country_code", "observation_period"], keep="first")

    if not psub.empty:
        psub = psub[psub["vehicle_scope"].isin(scopes)].copy()
    return sub, psub


def discover_forecast_series(
    *,
    global_dir: Optional[Path] = None,
    market_demo_dir: Optional[Path] = None,
) -> List[ForecastSeriesSpec]:
    """Dynamically discovers all forecastable single-source series across validated snapshots."""
    reg = DatasetRegistry(global_dir)
    md_dir = Path(market_demo_dir) if market_demo_dir is not None else _TR_MARKET_DEMO_DIR

    meta_raw = reg.load_auxiliary_json("worldbank_wdi", "country_metadata.json")
    country_meta: Dict[str, Dict[str, str]] = meta_raw if isinstance(meta_raw, dict) else {}

    def _cname(cc: str) -> str:
        return (country_meta.get(cc) or {}).get("name") or ("Türkiye" if cc == "TR" else cc)

    specs: List[ForecastSeriesSpec] = []
    specs.extend(_load_tr_monthly_specs(md_dir, _cname("TR")))

    # Global reference calendar year (derived dynamically from observed annual max, never hardcoded)
    iea_df = reg.load_active_frame("iea_global_ev")
    iea_st = reg.get_state("iea_global_ev")
    eu_df = reg.load_active_frame("eurostat_ev")
    eu_st = reg.get_state("eurostat_ev")
    uk_df = reg.load_active_frame("uk_dft_evci")
    uk_st = reg.get_state("uk_dft_evci")

    max_annual_ref = ""
    for df_cand in (iea_df, eu_df):
        if df_cand is not None and not df_cand.empty:
            hist_p = df_cand.loc[df_cand["observation_type"] == "historical_observed", "observation_period"]
            if not hist_p.empty:
                max_annual_ref = max(max_annual_ref, str(hist_p.max())[:4])

    # 1. IEA annual series (historical_observed only; projections kept strictly external)
    if iea_df is not None and not iea_df.empty and iea_st is not None:
        iea_c = iea_df[iea_df["geographic_level"] == "country"].copy()
        iea_hist = iea_c[iea_c["observation_type"] == "historical_observed"].copy()
        iea_proj = iea_c[iea_c["observation_type"] == "source_projection"].copy()

        iea_sha = iea_st.sha256 or "unknown"
        iea_ver = iea_st.dataset_version or "unknown"

        # Vehicle targets
        for metric_name, m_id, m_label, unit, bounds, diff_ok in (
            ("ev_stock", "ev_stock", "EV Parkı — Yıllık (IEA)", "Araç", (0.0, None), True),
            ("ev_sales", "ev_sales", "Yeni EV Satışları — Yıllık (IEA)", "Araç", (0.0, None), False),
            ("ev_stock_share", "ev_stock_share_pct", "EV Park Payı — Yıllık (IEA, %)", "%", (0.0, 100.0), True),
            ("electricity_demand", "electricity_demand_gwh", "Şarj Elektrik Tüketimi — Yıllık (IEA, GWh)", "GWh", (0.0, None), False),
        ):
            for v_cat in VEHICLE_CATEGORIES:
                pts = ("EV (BEV+PHEV)",) if metric_name in ("ev_stock_share", "electricity_demand") else ("EV (BEV+PHEV)", "BEV", "PHEV")
                for pt in pts:
                    sub, psub = _iea_extract_single_series(
                        iea_hist, iea_proj, metric_name=metric_name, vehicle_category=v_cat, powertrain=pt
                    )
                    if sub.empty:
                        continue
                    for cc, grp in sub.groupby("country_code"):
                        p_list, vals = _trailing_contiguous(grp, "observation_period", "metric_value", "annual")
                        if not any(compute_rolling_origin_plan(len(p_list), h, "annual").eligible for h in HORIZONS_BY_FREQ["annual"]):
                            continue
                        c_proj = psub[psub["country_code"] == cc] if not psub.empty else pd.DataFrame()
                        specs.append(
                            ForecastSeriesSpec(
                                series_id=f"{cc}:iea_global_ev:{m_id}:{v_cat}:{pt}:annual",
                                country_code=str(cc),
                                country_name=_cname(str(cc)),
                                source_id="iea_global_ev",
                                source_label="IEA Global EV Data Explorer",
                                source_sha256=iea_sha,
                                dataset_version=iea_ver,
                                metric_id=m_id,
                                metric_label=m_label,
                                unit=unit,
                                frequency="annual",
                                seasonal_period=None,
                                vehicle_category=v_cat,
                                powertrain=pt,
                                value_bounds=bounds,
                                is_diffusion_eligible=diff_ok,
                                is_session_demand=False,
                                periods=p_list,
                                values=vals,
                                reference_current_period=max_annual_ref or p_list[-1],
                                external_projections=c_proj,
                            )
                        )

        # IEA Disjoint Charging Points (Total = slow + fast + ultra-fast)
        iea_chg = iea_hist[
            (iea_hist["metric_name"] == "ev_charging_points")
            & (iea_hist["charging_scope"].isin(["publicly_available_slow", "publicly_available_fast", "publicly_available_ultra-fast"]))
        ].copy()
        iea_chg_proj = iea_proj[iea_proj["metric_name"].str.startswith("ev_charging_points__")].copy()
        if not iea_chg.empty:
            for cc, cgrp in iea_chg.groupby("country_code"):
                piv = cgrp.pivot_table(index="observation_period", columns="charging_scope", values="metric_value", aggfunc="first").reset_index()
                piv.columns.name = None
                tier_cols = [c for c in ("publicly_available_slow", "publicly_available_fast", "publicly_available_ultra-fast") if c in piv.columns]
                piv["total"] = piv[tier_cols].sum(axis=1, min_count=1)
                p_tot, v_tot = _trailing_contiguous(piv, "observation_period", "total", "annual")
                if not any(compute_rolling_origin_plan(len(p_tot), h, "annual").eligible for h in HORIZONS_BY_FREQ["annual"]):
                    continue
                c_proj = iea_chg_proj[iea_chg_proj["country_code"] == cc] if not iea_chg_proj.empty else pd.DataFrame()
                child_ids: List[str] = []
                for scope_col, m_id, lbl in (
                    ("publicly_available_slow", "iea_charging_points_slow", "Kamuya Açık Yavaş Şarj Noktası (IEA)"),
                    ("publicly_available_fast", "iea_charging_points_fast", "Kamuya Açık Hızlı Şarj Noktası (IEA)"),
                    ("publicly_available_ultra-fast", "iea_charging_points_ultrafast", "Kamuya Açık Ultra Hızlı Şarj Noktası (IEA)"),
                ):
                    if scope_col not in piv.columns:
                        continue
                    pc, vc = _trailing_contiguous(piv, "observation_period", scope_col, "annual")
                    if any(compute_rolling_origin_plan(len(pc), h, "annual").eligible for h in HORIZONS_BY_FREQ["annual"]):
                        cid = f"{cc}:iea_global_ev:{m_id}:none:none:annual"
                        child_ids.append(cid)
                        specs.append(
                            ForecastSeriesSpec(
                                series_id=cid,
                                country_code=str(cc),
                                country_name=_cname(str(cc)),
                                source_id="iea_global_ev",
                                source_label="IEA Global EV Data Explorer",
                                source_sha256=iea_sha,
                                dataset_version=iea_ver,
                                metric_id=m_id,
                                metric_label=lbl,
                                unit="Şarj noktası (EVSE)",
                                frequency="annual",
                                seasonal_period=None,
                                vehicle_category="none",
                                powertrain="none",
                                value_bounds=(0.0, None),
                                is_diffusion_eligible=True,
                                is_session_demand=False,
                                periods=pc,
                                values=vc,
                                reference_current_period=max_annual_ref or pc[-1],
                                external_projections=pd.DataFrame(),
                                reconciliation_group=f"iea_chg:{cc}",
                                reconciliation_role="component",
                            )
                        )
                specs.append(
                    ForecastSeriesSpec(
                        series_id=f"{cc}:iea_global_ev:iea_charging_points_total:none:none:annual",
                        country_code=str(cc),
                        country_name=_cname(str(cc)),
                        source_id="iea_global_ev",
                        source_label="IEA Global EV Data Explorer",
                        source_sha256=iea_sha,
                        dataset_version=iea_ver,
                        metric_id="iea_charging_points_total",
                        metric_label="Kamuya Açık Şarj Noktası — Toplam (IEA EVSE)",
                        unit="Şarj noktası (EVSE)",
                        frequency="annual",
                        seasonal_period=None,
                        vehicle_category="none",
                        powertrain="none",
                        value_bounds=(0.0, None),
                        is_diffusion_eligible=True,
                        is_session_demand=False,
                        periods=p_tot,
                        values=v_tot,
                        reference_current_period=max_annual_ref or p_tot[-1],
                        external_projections=c_proj,
                        reconciliation_group=f"iea_chg:{cc}" if child_ids else None,
                        reconciliation_role="total" if child_ids else None,
                        reconciliation_children=tuple(child_ids),
                    )
                )

    # 2. Eurostat single-source annual series (stock & new_registrations)
    if eu_df is not None and not eu_df.empty and eu_st is not None:
        eu_c = eu_df[(eu_df["geographic_level"] == "country") & (eu_df["observation_type"] == "historical_observed")].copy()
        eu_sha = eu_st.sha256 or "unknown"
        eu_ver = eu_st.dataset_version or "unknown"
        for metric_name, m_id, m_label, diff_ok in (
            ("vehicle_stock", "eurostat_vehicle_stock", "EV Parkı — Yıllık (Eurostat)", True),
            ("new_vehicle_registrations", "new_vehicle_registrations", "Yeni EV Tescilleri — Yıllık (Eurostat)", False),
        ):
            m_sub = eu_c[eu_c["metric_name"] == metric_name]
            for v_cat, cfg in VEHICLE_CATEGORIES.items():
                prefix = cfg["eurostat_prefix"]
                for pt in ("EV (BEV+PHEV)", "BEV", "PHEV"):
                    if pt == "BEV":
                        pt_sub = m_sub[m_sub["vehicle_scope"] == f"{prefix}_bev"].copy()
                    elif pt == "PHEV":
                        pt_sub = m_sub[m_sub["vehicle_scope"].isin([f"{prefix}_phev_petrol", f"{prefix}_phev_diesel"])].copy()
                        if not pt_sub.empty:
                            pt_sub = pt_sub.groupby(["country_code", "observation_period"], as_index=False)["metric_value"].sum()
                    else:
                        pt_sub = m_sub[m_sub["vehicle_scope"].isin([f"{prefix}_bev", f"{prefix}_phev_petrol", f"{prefix}_phev_diesel"])].copy()
                        if not pt_sub.empty:
                            bev_keys = set(
                                zip(
                                    pt_sub.loc[pt_sub["vehicle_scope"] == f"{prefix}_bev", "country_code"],
                                    pt_sub.loc[pt_sub["vehicle_scope"] == f"{prefix}_bev", "observation_period"],
                                )
                            )
                            pt_sub = pt_sub[[(c, p) in bev_keys for c, p in zip(pt_sub["country_code"], pt_sub["observation_period"])]]
                            if not pt_sub.empty:
                                pt_sub = pt_sub.groupby(["country_code", "observation_period"], as_index=False)["metric_value"].sum()
                    if pt_sub.empty:
                        continue
                    for cc, grp in pt_sub.groupby("country_code"):
                        p_list, vals = _trailing_contiguous(grp, "observation_period", "metric_value", "annual")
                        if not any(compute_rolling_origin_plan(len(p_list), h, "annual").eligible for h in HORIZONS_BY_FREQ["annual"]):
                            continue
                        specs.append(
                            ForecastSeriesSpec(
                                series_id=f"{cc}:eurostat_ev:{m_id}:{v_cat}:{pt}:annual",
                                country_code=str(cc),
                                country_name=_cname(str(cc)),
                                source_id="eurostat_ev",
                                source_label="Eurostat",
                                source_sha256=eu_sha,
                                dataset_version=eu_ver,
                                metric_id=m_id,
                                metric_label=m_label,
                                unit="Araç",
                                frequency="annual",
                                seasonal_period=None,
                                vehicle_category=v_cat,
                                powertrain=pt,
                                value_bounds=(0.0, None),
                                is_diffusion_eligible=diff_ok,
                                is_session_demand=False,
                                periods=p_list,
                                values=vals,
                                reference_current_period=max_annual_ref or p_list[-1],
                                external_projections=pd.DataFrame(),
                            )
                        )

    # 3. UK DfT quarterly series (`evci9001` charging devices: 48 quarters + 50kW+: 13 quarters)
    if uk_df is not None and not uk_df.empty and uk_st is not None:
        uk_sha = uk_st.sha256 or "unknown"
        uk_ver = uk_st.dataset_version or "unknown"
        for scope, m_id, lbl in (
            ("all_public", "uk_public_charging_devices", "Kamuya Açık Şarj Cihazları — Çeyreklik (UK DfT evci9001)"),
            ("public_fast_ge_50kw", "uk_public_fast_devices_ge50kw", "50 kW+ Hızlı Şarj Cihazları — Çeyreklik (UK DfT evci9001)"),
        ):
            sub = uk_df[(uk_df["metric_name"] == "public_charging_devices") & (uk_df["charging_scope"] == scope)]
            p_list, vals = _trailing_contiguous(sub, "observation_period", "metric_value", "quarterly")
            if any(compute_rolling_origin_plan(len(p_list), h, "quarterly").eligible for h in HORIZONS_BY_FREQ["quarterly"]):
                specs.append(
                    ForecastSeriesSpec(
                        series_id=f"GB:uk_dft_evci:{m_id}:none:none:quarterly",
                        country_code="GB",
                        country_name=_cname("GB"),
                        source_id="uk_dft_evci",
                        source_label="Birleşik Krallık DfT (EVCI)",
                        source_sha256=uk_sha,
                        dataset_version=uk_ver,
                        metric_id=m_id,
                        metric_label=lbl,
                        unit="Şarj cihazı (Devices)",
                        frequency="quarterly",
                        seasonal_period=4,
                        vehicle_category="none",
                        powertrain="none",
                        value_bounds=(0.0, None),
                        is_diffusion_eligible=True,
                        is_session_demand=False,
                        periods=p_list,
                        values=vals,
                        reference_current_period=p_list[-1],
                        external_projections=pd.DataFrame(),
                    )
                )

    return sorted(specs, key=lambda s: (s.country_code, s.frequency, s.metric_id, s.vehicle_category, s.powertrain, s.source_id))
