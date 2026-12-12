"""
Market Intelligence Analytics Module (S01-03).

Provides deterministic, vectorized analytics built strictly on existing validated
EPDK datasets and `src/metrics.py` / `src/regional_analytics.py` primitives:
1. Operator Intelligence (national shares, provincial footprint, DC mix, multi-operator comparison)
2. Competition Intelligence (HHI, CR4, CR8, Pareto concentration, provincial market concentration)
3. Power & Technology Structure (observed kW tier reconciliation, station power density)
4. Regional profile drilldown (per-province operator composition)
"""

from typing import Any, Dict, List, Tuple
import pandas as pd

from src.metrics import compute_kpis, detect_socket_conflicts


POWER_TIER_ORDER: List[str] = [
    "≤ 22 kW",
    "> 22 – < 50 kW",
    "50 – < 150 kW",
    "≥ 150 kW",
    "Güç Bilgisi Eksik / Çelişkili",
]

STATION_POWER_TIER_ORDER: List[str] = [
    "≤ 22 kW",
    "> 22 – < 50 kW",
    "50 – < 150 kW",
    "150 – < 500 kW",
    "≥ 500 kW",
]


def _canonical_operator_keys(df: pd.DataFrame) -> Tuple[pd.Series, Dict[str, str], Dict[str, str]]:
    """
    Resolves deterministic operator grouping keys preferring valid `operator_license_no`
    when available, falling back cleanly to `operator_name`.
    Returns `(op_key_series, key_to_name_map, key_to_license_map)`.
    """
    has_lic = "operator_license_no" in df.columns
    names = df["operator_name"].where(df["operator_name"].notna(), None).apply(
        lambda v: None if v is None or str(v).strip() in ("", "None", "nan", "NaN", "<NA>") else str(v).strip()
    )
    if has_lic:
        lics = df["operator_license_no"].where(df["operator_license_no"].notna(), None).apply(
            lambda v: None if v is None or str(v).strip() in ("", "None", "nan", "NaN", "<NA>") else str(v).strip()
        )
        keys = lics.where(lics.notna(), names.apply(lambda n: f"NAME:{n}" if n else None))
    else:
        lics = pd.Series(None, index=df.index, dtype=object)
        keys = names.apply(lambda n: f"NAME:{n}" if n else None)

    valid_mask = keys.notna()
    key_to_name: Dict[str, str] = {}
    key_to_lic: Dict[str, str] = {}
    if valid_mask.any():
        tmp = pd.DataFrame({"k": keys[valid_mask], "n": names[valid_mask], "l": lics[valid_mask]})
        for k, grp in tmp.groupby("k"):
            n_cand = grp["n"].dropna()
            key_to_name[str(k)] = str(n_cand.value_counts().index[0]) if not n_cand.empty else str(k)
            l_cand = grp["l"].dropna()
            key_to_lic[str(k)] = str(l_cand.iloc[0]) if not l_cand.empty else "Lisans Yok"
    return keys, key_to_name, key_to_lic


def compute_operator_summary(enriched_df: pd.DataFrame) -> pd.DataFrame:
    """
    Computes national operator-level infrastructure KPIs and shares across all operators,
    keyed primarily by valid `operator_license_no` when available.

    Discloses excluded conflicting-operator and unidentified-operator sockets in `.attrs`.
    """
    cols = [
        "operator_name",
        "operator_license_no",
        "unique_stations",
        "unique_sockets",
        "ac_socket_count",
        "dc_socket_count",
        "conflicting_type_sockets_count",
        "unknown_type_sockets_count",
        "dc_share_pct",
        "sockets_per_station",
        "total_socket_power_kw",
        "avg_valid_power_kw",
        "provinces_served",
        "station_share_pct",
        "socket_share_pct",
        "power_share_pct",
    ]
    if enriched_df.empty or "operator_name" not in enriched_df.columns:
        out = pd.DataFrame(columns=cols)
        out.attrs = {"excluded_conflicting_sockets": 0, "unidentified_operator_sockets": 0, "total_observed_sockets": 0}
        return out

    op_keys, key_to_name, key_to_lic = _canonical_operator_keys(enriched_df)
    work = enriched_df.copy()
    work["_op_key"] = op_keys

    unidentified_sck = 0
    if "socket_id" in work.columns:
        unidentified_sck = int(work.loc[work["socket_id"].notna() & work["_op_key"].isna(), "socket_id"].nunique())

    valid_ops = work.loc[work["_op_key"].notna()].copy()
    if valid_ops.empty:
        out = pd.DataFrame(columns=cols)
        out.attrs = {"excluded_conflicting_sockets": 0, "unidentified_operator_sockets": unidentified_sck, "total_observed_sockets": 0}
        return out

    conflicts = detect_socket_conflicts(valid_ops)
    op_conflicts = conflicts["operator"]
    pwr_conflicts = conflicts["power"]
    type_conflicts = conflicts["type"]

    # Station-level counts per canonical operator key
    stn_rows = valid_ops.dropna(subset=["station_id"]).drop_duplicates(subset=["_op_key", "station_id"])
    stn_counts = stn_rows.groupby("_op_key")["station_id"].nunique()
    total_stations = max(1, int(work["station_id"].dropna().nunique())) if "station_id" in work.columns else 1

    # Provincial footprint per operator (only matched provinces)
    if "geographic_match_status" in stn_rows.columns and "province_code" in stn_rows.columns:
        matched_stn = stn_rows[
            (stn_rows["geographic_match_status"] == "matched") & stn_rows["province_code"].notna()
        ]
        prov_counts = matched_stn.groupby("_op_key")["province_code"].nunique()
    else:
        prov_counts = pd.Series(dtype=int)

    # Socket-level counts (excluding conflicting-operator sockets)
    if "socket_id" in valid_ops.columns and valid_ops["socket_id"].notna().any():
        sck_rows = valid_ops.loc[
            valid_ops["socket_id"].notna() & (~valid_ops["socket_id"].isin(op_conflicts))
        ].drop_duplicates(subset=["socket_id"])
    else:
        sck_rows = pd.DataFrame(columns=valid_ops.columns)

    total_unambig_sockets = max(1, int(len(sck_rows))) if not sck_rows.empty else 1

    if not sck_rows.empty:
        sck_ids = sck_rows["socket_id"]
        types = sck_rows["socket_type_normalized"] if "socket_type_normalized" in sck_rows.columns else pd.Series(None, index=sck_rows.index)
        is_conf = sck_ids.isin(type_conflicts) | (types == "Çelişkili")
        is_ac = (types == "AC") & (~is_conf)
        is_dc = (types == "DC") & (~is_conf)
        is_unk = ((types.isna()) | (~types.isin(["AC", "DC", "Çelişkili"]))) & (~is_conf)

        sck_frame = pd.DataFrame(
            {
                "_op_key": sck_rows["_op_key"],
                "unique_sockets": 1,
                "ac_socket_count": is_ac.astype(int),
                "dc_socket_count": is_dc.astype(int),
                "conflicting_type_sockets_count": is_conf.astype(int),
                "unknown_type_sockets_count": is_unk.astype(int),
            }
        ).groupby("_op_key").sum()

        if "power_kw_normalized" in sck_rows.columns:
            pwr_rows = sck_rows.loc[
                (~sck_rows["socket_id"].isin(pwr_conflicts)) & sck_rows["power_kw_normalized"].notna(),
                ["_op_key", "power_kw_normalized"],
            ]
            pwr_agg = pwr_rows.groupby("_op_key")["power_kw_normalized"].agg(["sum", "count"]) if not pwr_rows.empty else pd.DataFrame(columns=["sum", "count"])
        else:
            pwr_agg = pd.DataFrame(columns=["sum", "count"])
    else:
        sck_frame = pd.DataFrame(columns=["unique_sockets", "ac_socket_count", "dc_socket_count", "conflicting_type_sockets_count", "unknown_type_sockets_count"])
        pwr_agg = pd.DataFrame(columns=["sum", "count"])

    total_power_all = float(pwr_agg["sum"].sum()) if not pwr_agg.empty else 0.0

    all_keys = sorted(set(stn_counts.index) | set(sck_frame.index))
    records: List[Dict[str, Any]] = []
    for k in all_keys:
        u_stn = int(stn_counts.get(k, 0))
        u_sck = int(sck_frame.loc[k, "unique_sockets"]) if k in sck_frame.index else 0
        ac_c = int(sck_frame.loc[k, "ac_socket_count"]) if k in sck_frame.index else 0
        dc_c = int(sck_frame.loc[k, "dc_socket_count"]) if k in sck_frame.index else 0
        conf_c = int(sck_frame.loc[k, "conflicting_type_sockets_count"]) if k in sck_frame.index else 0
        unk_c = int(sck_frame.loc[k, "unknown_type_sockets_count"]) if k in sck_frame.index else 0
        tot_p = float(pwr_agg.loc[k, "sum"]) if k in pwr_agg.index else 0.0
        cnt_p = int(pwr_agg.loc[k, "count"]) if k in pwr_agg.index else 0

        records.append(
            {
                "operator_name": key_to_name.get(str(k), str(k)),
                "operator_license_no": key_to_lic.get(str(k), "Lisans Yok"),
                "unique_stations": u_stn,
                "unique_sockets": u_sck,
                "ac_socket_count": ac_c,
                "dc_socket_count": dc_c,
                "conflicting_type_sockets_count": conf_c,
                "unknown_type_sockets_count": unk_c,
                "dc_share_pct": round(dc_c / u_sck * 100.0, 2) if u_sck > 0 else 0.0,
                "sockets_per_station": round(u_sck / u_stn, 2) if u_stn > 0 else 0.0,
                "total_socket_power_kw": round(tot_p, 2),
                "avg_valid_power_kw": round(tot_p / cnt_p, 2) if cnt_p > 0 else 0.0,
                "provinces_served": int(prov_counts.get(k, 0)),
                "station_share_pct": round(u_stn / total_stations * 100.0, 2),
                "socket_share_pct": round(u_sck / total_unambig_sockets * 100.0, 2) if not sck_rows.empty else 0.0,
                "power_share_pct": round(tot_p / total_power_all * 100.0, 2) if total_power_all > 0 else 0.0,
            }
        )

    out = pd.DataFrame(records, columns=cols).sort_values(
        by=["unique_sockets", "unique_stations", "operator_name"],
        ascending=[False, False, True],
    ).reset_index(drop=True)
    out.attrs = {
        "excluded_conflicting_sockets": len(op_conflicts),
        "unidentified_operator_sockets": unidentified_sck,
        "denominator_sockets": int(len(sck_rows)),
        "denominator_stations": int(work["station_id"].dropna().nunique()) if "station_id" in work.columns else 0,
        "denominator_power_kw": round(total_power_all, 2),
    }
    return out


def compute_province_operator_breakdown(
    enriched_df: pd.DataFrame,
    province_code: str,
) -> pd.DataFrame:
    """Computes operator breakdown inside a single selected province."""
    if enriched_df.empty or "province_code" not in enriched_df.columns:
        return pd.DataFrame()
    code_norm = str(province_code).zfill(2)
    sub = enriched_df[
        (enriched_df.get("geographic_match_status") == "matched")
        & (enriched_df["province_code"].astype(str).str.zfill(2) == code_norm)
    ]
    return compute_operator_summary(sub)


def compute_concentration_metrics(shares_pct: pd.Series) -> Dict[str, Any]:
    """
    Computes HHI (0-10,000 scale), CR4, CR8, top-1 share, and effective competitor count
    from percentage market shares (summing to ~100).
    """
    clean = pd.to_numeric(shares_pct, errors="coerce").dropna()
    clean = clean[clean > 0].sort_values(ascending=False)
    if clean.empty:
        return {
            "hhi": 0.0,
            "cr4": 0.0,
            "cr8": 0.0,
            "top1_share": 0.0,
            "effective_competitors": 0.0,
            "hhi_band": "Veri Yok",
        }

    # Re-normalize defensively so rounding differences in upstream percentages do not skew HHI
    norm = clean / clean.sum() * 100.0
    hhi = float((norm ** 2).sum())
    cr4 = float(norm.head(4).sum())
    cr8 = float(norm.head(8).sum())
    top1 = float(norm.iloc[0])
    eff_n = round(10000.0 / hhi, 1) if hhi > 0 else 0.0

    if hhi < 1500.0:
        band = "HHI < 1.500 (Düşük Yoğunlaşma Konvansiyonu)"
    elif hhi <= 2500.0:
        band = "1.500 ≤ HHI ≤ 2.500 (Orta Yoğunlaşma Konvansiyonu)"
    else:
        band = "HHI > 2.500 (Yüksek Yoğunlaşma Konvansiyonu)"

    return {
        "hhi": round(hhi, 1),
        "cr4": round(cr4, 2),
        "cr8": round(cr8, 2),
        "top1_share": round(top1, 2),
        "effective_competitors": eff_n,
        "hhi_band": band,
    }


def compute_competition_overview(
    op_summary_df: pd.DataFrame,
    basis: str = "unique_sockets",
) -> Tuple[Dict[str, Any], pd.DataFrame]:
    """
    Computes competition metrics and a Pareto concentration DataFrame with explicit
    denominator disclosure for `unique_sockets`, `unique_stations`, or `total_socket_power_kw`.
    """
    pareto_cols = ["rank", "operator_name", "value", "share_pct", "cumulative_share_pct"]
    if op_summary_df.empty or basis not in op_summary_df.columns:
        base = compute_concentration_metrics(pd.Series(dtype=float))
        base.update({"denominator_value": 0.0, "included_operator_count": 0, "excluded_conflicting_sockets": 0, "unidentified_operator_sockets": 0})
        return base, pd.DataFrame(columns=pareto_cols)

    work = op_summary_df[["operator_name", basis]].copy()
    work["value"] = pd.to_numeric(work[basis], errors="coerce").fillna(0.0)
    work = work[work["value"] > 0].sort_values(by=["value", "operator_name"], ascending=[False, True]).reset_index(drop=True)
    if work.empty:
        base = compute_concentration_metrics(pd.Series(dtype=float))
        base.update({"denominator_value": 0.0, "included_operator_count": 0, "excluded_conflicting_sockets": 0, "unidentified_operator_sockets": 0})
        return base, pd.DataFrame(columns=pareto_cols)

    total = float(work["value"].sum())
    work["rank"] = range(1, len(work) + 1)
    work["share_pct"] = (work["value"] / total * 100.0).round(2)
    work["cumulative_share_pct"] = (work["value"].cumsum() / total * 100.0).round(2)

    metrics = compute_concentration_metrics(work["value"] / total * 100.0)
    attrs = getattr(op_summary_df, "attrs", {}) or {}
    metrics["denominator_value"] = round(total, 2)
    metrics["included_operator_count"] = int(len(work))
    metrics["excluded_conflicting_sockets"] = int(attrs.get("excluded_conflicting_sockets", 0))
    metrics["unidentified_operator_sockets"] = int(attrs.get("unidentified_operator_sockets", 0))
    return metrics, work[pareto_cols]


def compute_province_competition(
    enriched_df: pd.DataFrame,
    min_sockets: int = 10,
) -> pd.DataFrame:
    """Computes operator concentration metrics (HHI, CR4, Top-1 share) for each province."""
    cols = [
        "province_code",
        "province_name",
        "unique_stations",
        "unique_sockets",
        "operator_count",
        "top1_operator",
        "top1_share_pct",
        "cr4_pct",
        "hhi",
        "hhi_band",
        "meets_sample_threshold",
    ]
    if enriched_df.empty or "province_code" not in enriched_df.columns or "socket_id" not in enriched_df.columns:
        return pd.DataFrame(columns=cols)

    matched = enriched_df[
        (enriched_df.get("geographic_match_status") == "matched")
        & enriched_df["province_code"].notna()
        & enriched_df["socket_id"].notna()
        & enriched_df["operator_name"].notna()
    ].copy()
    if matched.empty:
        return pd.DataFrame(columns=cols)

    op_conflicts = detect_socket_conflicts(matched)["operator"]
    clean = matched.loc[~matched["socket_id"].isin(op_conflicts), ["province_code", "province_name", "operator_name", "station_id", "socket_id"]].drop_duplicates(subset=["socket_id"])
    if clean.empty:
        return pd.DataFrame(columns=cols)

    stn_by_prov = matched.dropna(subset=["station_id"]).groupby("province_code")["station_id"].nunique().to_dict()
    prov_op = clean.groupby(["province_code", "province_name", "operator_name"])["socket_id"].nunique().reset_index(name="sockets")

    rows: List[Dict[str, Any]] = []
    for (p_code, p_name), grp in prov_op.groupby(["province_code", "province_name"]):
        grp_sorted = grp.sort_values(by=["sockets", "operator_name"], ascending=[False, True])
        tot_sck = int(grp_sorted["sockets"].sum())
        if tot_sck <= 0:
            continue
        shares = grp_sorted["sockets"] / tot_sck * 100.0
        conc = compute_concentration_metrics(shares)
        rows.append(
            {
                "province_code": str(p_code).zfill(2),
                "province_name": p_name,
                "unique_stations": int(stn_by_prov.get(p_code, 0)),
                "unique_sockets": tot_sck,
                "operator_count": int(len(grp_sorted)),
                "top1_operator": str(grp_sorted["operator_name"].iloc[0]),
                "top1_share_pct": conc["top1_share"],
                "cr4_pct": conc["cr4"],
                "hhi": conc["hhi"],
                "hhi_band": conc["hhi_band"],
                "meets_sample_threshold": tot_sck >= min_sockets,
            }
        )

    out = pd.DataFrame(rows, columns=cols)
    if out.empty:
        return out
    return out.sort_values(by=["unique_sockets", "hhi"], ascending=[False, False]).reset_index(drop=True)


def compute_power_technology_summary(
    enriched_df: pd.DataFrame,
) -> Tuple[Dict[str, Any], pd.DataFrame, pd.DataFrame]:
    """
    Computes power & technology structure metrics, observed kW segment table (reconciling 100%
    to unique sockets), and station-level power density distribution.

    Uses only observed `power_kw_normalized` and `socket_type_normalized` values without
    fabricating missing capacities or connector protocols.
    """
    empty_sck_tiers = pd.DataFrame(columns=["Güç Segmenti", "Akım Tipi", "Soket Sayısı", "Oran (%)"])
    empty_stn_tiers = pd.DataFrame(columns=["İstasyon Güç Segmenti", "İstasyon Sayısı", "Oran (%)"])
    base_kpis = compute_kpis(enriched_df)

    if enriched_df.empty or "socket_id" not in enriched_df.columns or not enriched_df["socket_id"].notna().any():
        summary = {
            **base_kpis,
            "valid_power_sockets": 0,
            "missing_or_conflicting_power_sockets": 0,
            "median_valid_power_kw": 0.0,
            "max_valid_power_kw": 0.0,
            "fast_dc_sockets_ge50": 0,
            "ultra_fast_sockets_ge150": 0,
            "fast_share_valid_pct": 0.0,
            "avg_station_power_kw": 0.0,
            "median_station_power_kw": 0.0,
            "max_station_power_kw": 0.0,
            "stations_ge_150kw": 0,
            "stations_ge_500kw": 0,
        }
        return summary, empty_sck_tiers, empty_stn_tiers

    conflicts = detect_socket_conflicts(enriched_df)
    pwr_conflicts = conflicts["power"]
    type_conflicts = conflicts["type"]

    sck_cols = [c for c in ("station_id", "socket_id", "socket_type_normalized", "power_kw_normalized") if c in enriched_df.columns]
    sck_unique = enriched_df.loc[enriched_df["socket_id"].notna(), sck_cols].drop_duplicates(subset=["socket_id"]).copy()
    total_sockets = len(sck_unique)

    # Socket type classification
    if "socket_type_normalized" in sck_unique.columns:
        t_raw = sck_unique["socket_type_normalized"].fillna("Bilinmiyor")
        is_t_conf = sck_unique["socket_id"].isin(type_conflicts) | (t_raw == "Çelişkili")
        sck_type = t_raw.where(~is_t_conf, "Çelişkili")
        sck_type = sck_type.where(sck_type.isin(["AC", "DC", "Çelişkili"]), "Bilinmiyor")
    else:
        sck_type = pd.Series("Bilinmiyor", index=sck_unique.index)
    sck_unique["_ac_dc"] = sck_type

    # Power validity & unambiguous mask
    if "power_kw_normalized" in sck_unique.columns:
        pwr_vals = pd.to_numeric(sck_unique["power_kw_normalized"], errors="coerce")
        valid_pwr_mask = (~sck_unique["socket_id"].isin(pwr_conflicts)) & pwr_vals.notna() & (pwr_vals > 0)
    else:
        pwr_vals = pd.Series(float("nan"), index=sck_unique.index)
        valid_pwr_mask = pd.Series(False, index=sck_unique.index)

    valid_pwr = pwr_vals.loc[valid_pwr_mask]
    valid_count = int(len(valid_pwr))
    missing_or_conf_count = total_sockets - valid_count

    tier_series = pd.Series(POWER_TIER_ORDER[4], index=sck_unique.index)
    tier_series.loc[valid_pwr_mask & (pwr_vals <= 22.0)] = POWER_TIER_ORDER[0]
    tier_series.loc[valid_pwr_mask & (pwr_vals > 22.0) & (pwr_vals < 50.0)] = POWER_TIER_ORDER[1]
    tier_series.loc[valid_pwr_mask & (pwr_vals >= 50.0) & (pwr_vals < 150.0)] = POWER_TIER_ORDER[2]
    tier_series.loc[valid_pwr_mask & (pwr_vals >= 150.0)] = POWER_TIER_ORDER[3]
    sck_unique["Güç Segmenti"] = pd.Categorical(tier_series, categories=POWER_TIER_ORDER, ordered=True)

    tier_df = (
        sck_unique.groupby(["Güç Segmenti", "_ac_dc"], observed=True)
        .size()
        .reset_index(name="Soket Sayısı")
    )
    tier_df.columns = ["Güç Segmenti", "Akım Tipi", "Soket Sayısı"]
    tier_df["Oran (%)"] = (tier_df["Soket Sayısı"] / max(1, total_sockets) * 100.0).round(2)
    tier_df["Güç Segmenti"] = tier_df["Güç Segmenti"].astype(str)

    # Station-level installed power density (unambiguous sockets only)
    valid_sck_rows = sck_unique.loc[valid_pwr_mask & sck_unique["station_id"].notna()].copy()
    valid_sck_rows["_pwr"] = pwr_vals.loc[valid_sck_rows.index]
    if not valid_sck_rows.empty:
        stn_pwr = valid_sck_rows.groupby("station_id")["_pwr"].sum()
        avg_stn_p = round(float(stn_pwr.mean()), 2)
        med_stn_p = round(float(stn_pwr.median()), 2)
        max_stn_p = round(float(stn_pwr.max()), 1)
        stns_ge150 = int((stn_pwr >= 150.0).sum())
        stns_ge500 = int((stn_pwr >= 500.0).sum())

        stn_tier_s = pd.Series(STATION_POWER_TIER_ORDER[0], index=stn_pwr.index)
        stn_tier_s.loc[(stn_pwr > 22.0) & (stn_pwr < 50.0)] = STATION_POWER_TIER_ORDER[1]
        stn_tier_s.loc[(stn_pwr >= 50.0) & (stn_pwr < 150.0)] = STATION_POWER_TIER_ORDER[2]
        stn_tier_s.loc[(stn_pwr >= 150.0) & (stn_pwr < 500.0)] = STATION_POWER_TIER_ORDER[3]
        stn_tier_s.loc[stn_pwr >= 500.0] = STATION_POWER_TIER_ORDER[4]
        stn_cat = pd.Categorical(stn_tier_s, categories=STATION_POWER_TIER_ORDER, ordered=True)
        stn_tier_df = stn_cat.value_counts().sort_index().reset_index()
        stn_tier_df.columns = ["İstasyon Güç Segmenti", "İstasyon Sayısı"]
        stn_tier_df["İstasyon Güç Segmenti"] = stn_tier_df["İstasyon Güç Segmenti"].astype(str)
        stn_tier_df["Oran (%)"] = (stn_tier_df["İstasyon Sayısı"] / max(1, len(stn_pwr)) * 100.0).round(2)
    else:
        avg_stn_p, med_stn_p, max_stn_p, stns_ge150, stns_ge500 = 0.0, 0.0, 0.0, 0, 0
        stn_tier_df = empty_stn_tiers

    # Combine DC classification strictly with power threshold (never label AC/conflicting as DC fast-charging)
    dc_valid_mask = valid_pwr_mask & (sck_type == "DC")
    fast_ge50 = int((dc_valid_mask & (pwr_vals >= 50.0)).sum())
    ultra_ge150 = int((dc_valid_mask & (pwr_vals >= 150.0)).sum())
    ac_ge22 = int((valid_pwr_mask & (sck_type == "AC") & (pwr_vals >= 22.0)).sum())
    missing_pwr_count = int((~sck_unique["socket_id"].isin(pwr_conflicts) & (pwr_vals.isna() | (pwr_vals <= 0))).sum())
    conflicting_pwr_count = int(sck_unique["socket_id"].isin(pwr_conflicts).sum())

    summary = {
        **base_kpis,
        "valid_power_sockets": valid_count,
        "missing_or_conflicting_power_sockets": missing_or_conf_count,
        "missing_power_sockets": missing_pwr_count,
        "conflicting_power_sockets": conflicting_pwr_count,
        "median_valid_power_kw": round(float(valid_pwr.median()), 1) if valid_count > 0 else 0.0,
        "max_valid_power_kw": round(float(valid_pwr.max()), 1) if valid_count > 0 else 0.0,
        "fast_dc_sockets_ge50": fast_ge50,
        "ultra_fast_sockets_ge150": ultra_ge150,
        "ac_ge_22_sockets": ac_ge22,
        "fast_share_valid_pct": round(fast_ge50 / valid_count * 100.0, 2) if valid_count > 0 else 0.0,
        "avg_station_power_kw": avg_stn_p,
        "median_station_power_kw": med_stn_p,
        "max_station_power_kw": max_stn_p,
        "stations_ge_150kw": stns_ge150,
        "stations_ge_500kw": stns_ge500,
    }
    return summary, tier_df, stn_tier_df


def compute_connector_subtype_analytics(enriched_df: pd.DataFrame) -> Dict[str, Any]:
    """
    Analyzes observed connector subtypes (`socket_sub_type` e.g. AC_TYPE2, DC_CCS, DC_CHADEMO)
    paired with `socket_type_normalized`, power ratings, and operator/province breakdowns.
    """
    empty = {
        "subtype_summary_df": pd.DataFrame(columns=["Alt Tip", "Akım Tipi", "Soket Sayısı", "Pay (%)", "Toplam Güç (kW*)", "Ort. Güç (kW*)", "Medyan Güç (kW*)"]),
        "operator_tech_mix_df": pd.DataFrame(),
        "province_tech_mix_df": pd.DataFrame(),
        "total_sockets": 0,
        "unknown_subtype_sockets": 0,
    }
    if enriched_df.empty or "socket_id" not in enriched_df.columns or not enriched_df["socket_id"].notna().any():
        return empty

    conflicts = detect_socket_conflicts(enriched_df)
    pwr_conflicts = conflicts["power"]
    type_conflicts = conflicts["type"]
    op_conflicts = conflicts["operator"]

    cols = [c for c in ("socket_id", "socket_sub_type", "socket_type_normalized", "power_kw_normalized", "operator_name", "province_name", "geographic_match_status") if c in enriched_df.columns]
    sck = enriched_df.loc[enriched_df["socket_id"].notna(), cols].drop_duplicates(subset=["socket_id"]).copy()
    tot = len(sck)

    if "socket_sub_type" in sck.columns:
        sub_raw = sck["socket_sub_type"].where(sck["socket_sub_type"].notna(), None).apply(
            lambda v: "Bilinmiyor" if v is None or str(v).strip() in ("", "None", "nan", "NaN", "<NA>") else str(v).strip()
        )
    else:
        sub_raw = pd.Series("Bilinmiyor", index=sck.index)
    sck["_sub"] = sub_raw

    if "socket_type_normalized" in sck.columns:
        t_raw = sck["socket_type_normalized"].fillna("Bilinmiyor")
        is_conf = sck["socket_id"].isin(type_conflicts) | (t_raw == "Çelişkili")
        ac_dc = t_raw.where(~is_conf, "Çelişkili")
        ac_dc = ac_dc.where(ac_dc.isin(["AC", "DC", "Çelişkili"]), "Bilinmiyor")
    else:
        ac_dc = pd.Series("Bilinmiyor", index=sck.index)
    sck["_ac_dc"] = ac_dc

    if "power_kw_normalized" in sck.columns:
        p_vals = pd.to_numeric(sck["power_kw_normalized"], errors="coerce")
        sck["_pwr"] = p_vals.where((~sck["socket_id"].isin(pwr_conflicts)) & p_vals.notna() & (p_vals > 0), other=pd.NA)
    else:
        sck["_pwr"] = pd.NA

    grp = sck.groupby(["_sub", "_ac_dc"], observed=True).agg(
        unique_sockets=("socket_id", "nunique"),
        total_power=("_pwr", "sum"),
        avg_power=("_pwr", "mean"),
        med_power=("_pwr", "median"),
    ).reset_index()
    grp["share_pct"] = (grp["unique_sockets"] / max(1, tot) * 100.0).round(2)
    grp["total_power"] = grp["total_power"].fillna(0.0).round(2)
    grp["avg_power"] = grp["avg_power"].fillna(0.0).round(1)
    grp["med_power"] = grp["med_power"].fillna(0.0).round(1)
    grp = grp.sort_values("unique_sockets", ascending=False).reset_index(drop=True)
    grp.columns = ["Alt Tip", "Akım Tipi", "Soket Sayısı", "Toplam Güç (kW*)", "Ort. Güç (kW*)", "Medyan Güç (kW*)", "Pay (%)"]
    grp = grp[["Alt Tip", "Akım Tipi", "Soket Sayısı", "Pay (%)", "Toplam Güç (kW*)", "Ort. Güç (kW*)", "Medyan Güç (kW*)"]]

    # Operator tech mix (excluding conflicting operator sockets)
    if "operator_name" in sck.columns:
        sck_op = sck[(~sck["socket_id"].isin(op_conflicts)) & sck["operator_name"].notna()]
        op_mix = pd.crosstab(sck_op["operator_name"], sck_op["_sub"])
        op_mix["Toplam Soket"] = op_mix.sum(axis=1)
        op_mix = op_mix.reset_index().sort_values("Toplam Soket", ascending=False).reset_index(drop=True)
    else:
        op_mix = pd.DataFrame()

    # Province tech mix (only matched provinces)
    if "province_name" in sck.columns and "geographic_match_status" in sck.columns:
        sck_prov = sck[(sck["geographic_match_status"] == "matched") & sck["province_name"].notna()]
        prov_mix = pd.crosstab(sck_prov["province_name"], sck_prov["_sub"])
        prov_mix["Toplam Soket"] = prov_mix.sum(axis=1)
        prov_mix = prov_mix.reset_index().sort_values("Toplam Soket", ascending=False).reset_index(drop=True)
    else:
        prov_mix = pd.DataFrame()

    return {
        "subtype_summary_df": grp,
        "operator_tech_mix_df": op_mix,
        "province_tech_mix_df": prov_mix,
        "total_sockets": tot,
        "unknown_subtype_sockets": int((sck["_sub"] == "Bilinmiyor").sum()),
    }
