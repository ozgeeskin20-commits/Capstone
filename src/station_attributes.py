"""
Station Attribute Intelligence Module (S01-04 Section 4).

Analyzes temporally compatible observed stations using retained station dimension
fields (`service_type`, `brand`, `is_green_station`, `distribution_company`,
`distribution_company_license_no`, `province`, `province_source`) strictly joined
to the current validated observation (never mixing delisted historical rows into
current metrics, and never multiplying sockets or inventing missing values).
"""

import re
from typing import Any, Dict, Tuple
import pandas as pd

from src.metrics import detect_socket_conflicts
from src.regional_analytics import PROVINCE_CODE_TO_NAME


def _tr_lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def normalize_service_type(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "Bilinmiyor"
    s = _tr_lower(str(val).strip())
    if s in ("halka_acik", "halka_acık", "halkaacik", "halka açık", "halka açik", "public"):
        return "Halka Açık"
    if s in ("ozel", "özel", "private"):
        return "Özel"
    return "Bilinmiyor"


def normalize_green_status(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "Bilinmiyor"
    s = _tr_lower(str(val).strip())
    if s in ("evet", "yes", "true", "1"):
        return "Yeşil (Kaynak Beyanlı)"
    if s in ("hayır", "hayir", "no", "false", "0"):
        return "Yeşil Değil"
    return "Bilinmiyor"


def normalize_brand_series(series: pd.Series) -> Tuple[pd.Series, Dict[str, Any]]:
    """
    Conservatively normalizes brand capitalization using whitespace collapsing
    and Turkish lowercase grouping without merging distinct brand names.

    Within each exact case-folded group, picks the most frequent mixed-case spelling
    (if any exists), otherwise the most frequent spelling overall (alphabetical tiebreak).
    Missing/empty entries remain 'Bilinmiyor'.
    """
    if series.empty:
        return pd.Series(dtype=object), {"raw_unique": 0, "normalized_unique": 0, "merged_case_groups": 0}

    cleaned = series.where(series.notna(), None).apply(
        lambda v: None if v is None or str(v).strip() in ("", "None", "nan", "NaN", "<NA>") else re.sub(r"\s+", " ", str(v).strip())
    )
    non_null = cleaned.dropna()
    if non_null.empty:
        return pd.Series("Bilinmiyor", index=series.index), {"raw_unique": 0, "normalized_unique": 0, "merged_case_groups": 0}

    folded = non_null.apply(_tr_lower)
    counts = pd.DataFrame({"raw": non_null, "fold": folded}).value_counts().reset_index(name="n")

    canonical_map: Dict[str, str] = {}
    merged_groups = 0
    for f_key, grp in counts.groupby("fold"):
        if len(grp) > 1:
            merged_groups += 1
        # Prefer mixed-case variant if available, else highest frequency then alphabetical
        grp = grp.copy()
        grp["is_mixed"] = grp["raw"].apply(lambda s: not s.islower() and not s.isupper())
        grp = grp.sort_values(by=["is_mixed", "n", "raw"], ascending=[False, False, True])
        canonical_map[f_key] = str(grp["raw"].iloc[0])

    normalized = pd.Series("Bilinmiyor", index=series.index, dtype=object)
    normalized.loc[non_null.index] = folded.map(canonical_map)

    meta = {
        "raw_unique": int(non_null.nunique()),
        "normalized_unique": int(len(canonical_map)),
        "merged_case_groups": merged_groups,
    }
    return normalized, meta


def _station_and_socket_base(enriched_df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame, set]:
    """Extracts 1-row-per-station and 1-row-per-socket frames for exact reconciliation."""
    if enriched_df.empty or "station_id" not in enriched_df.columns:
        return pd.DataFrame(), pd.DataFrame(), set()

    stn_cols = [
        c for c in (
            "station_id",
            "station_name",
            "operator_name",
            "operator_license_no",
            "province_code",
            "province_name",
            "geographic_match_status",
            "service_type",
            "brand",
            "is_green_station",
            "distribution_company",
            "distribution_company_license_no",
        )
        if c in enriched_df.columns
    ]
    stn_df = enriched_df.loc[enriched_df["station_id"].notna(), stn_cols].drop_duplicates(subset=["station_id"]).copy()

    if "socket_id" in enriched_df.columns and enriched_df["socket_id"].notna().any():
        conflicts = detect_socket_conflicts(enriched_df)
        pwr_conflicts = conflicts["power"]
        type_conflicts = conflicts["type"]
        sck_cols = [
            c for c in ("station_id", "socket_id", "operator_name", "socket_type_normalized", "power_kw_normalized")
            if c in enriched_df.columns
        ]
        sck_df = enriched_df.loc[enriched_df["socket_id"].notna(), sck_cols].drop_duplicates(subset=["socket_id"]).copy()

        # Attach station attributes onto unique sockets via many-to-one station_id join
        attr_cols = [c for c in stn_df.columns if c not in ("operator_name",)]
        sck_df = sck_df.merge(stn_df[attr_cols], on="station_id", how="left", validate="many_to_one")

        types = sck_df["socket_type_normalized"] if "socket_type_normalized" in sck_df.columns else pd.Series(None, index=sck_df.index)
        is_conf = sck_df["socket_id"].isin(type_conflicts) | (types == "Çelişkili")
        sck_df["_is_ac"] = ((types == "AC") & (~is_conf)).astype(int)
        sck_df["_is_dc"] = ((types == "DC") & (~is_conf)).astype(int)
        if "power_kw_normalized" in sck_df.columns:
            p_vals = pd.to_numeric(sck_df["power_kw_normalized"], errors="coerce")
            sck_df["_valid_pwr"] = p_vals.where(~sck_df["socket_id"].isin(pwr_conflicts), other=pd.NA)
        else:
            sck_df["_valid_pwr"] = pd.NA
    else:
        sck_df = pd.DataFrame()
        pwr_conflicts = set()

    return stn_df, sck_df, pwr_conflicts


def _aggregate_category_stats(
    stn_df: pd.DataFrame,
    sck_df: pd.DataFrame,
    group_col: str,
    categories: list[str],
) -> pd.DataFrame:
    total_stns = max(1, len(stn_df))
    total_scks = max(1, len(sck_df))

    stn_grp = stn_df.groupby(group_col)["station_id"].nunique() if not stn_df.empty else pd.Series(dtype=int)
    if not sck_df.empty:
        sck_grp = sck_df.groupby(group_col).agg(
            unique_sockets=("socket_id", "nunique"),
            ac_socket_count=("_is_ac", "sum"),
            dc_socket_count=("_is_dc", "sum"),
            total_socket_power_kw=("_valid_pwr", "sum"),
        )
    else:
        sck_grp = pd.DataFrame(columns=["unique_sockets", "ac_socket_count", "dc_socket_count", "total_socket_power_kw"])

    rows = []
    for cat in categories:
        u_stn = int(stn_grp.get(cat, 0))
        u_sck = int(sck_grp.loc[cat, "unique_sockets"]) if cat in sck_grp.index else 0
        ac_c = int(sck_grp.loc[cat, "ac_socket_count"]) if cat in sck_grp.index else 0
        dc_c = int(sck_grp.loc[cat, "dc_socket_count"]) if cat in sck_grp.index else 0
        tot_p = round(float(sck_grp.loc[cat, "total_socket_power_kw"]), 2) if cat in sck_grp.index else 0.0
        rows.append(
            {
                group_col: cat,
                "station_count": u_stn,
                "station_share_pct": round(u_stn / total_stns * 100.0, 2) if not stn_df.empty else 0.0,
                "unique_sockets": u_sck,
                "socket_share_pct": round(u_sck / total_scks * 100.0, 2) if not sck_df.empty else 0.0,
                "ac_socket_count": ac_c,
                "dc_socket_count": dc_c,
                "dc_share_pct": round(dc_c / u_sck * 100.0, 2) if u_sck > 0 else 0.0,
                "total_socket_power_kw": tot_p,
            }
        )
    return pd.DataFrame(rows)


def compute_service_type_analytics(
    enriched_df: pd.DataFrame,
) -> Tuple[Dict[str, Any], pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Computes Public / Private / Unknown station & socket infrastructure breakdowns."""
    stn_df, sck_df, _ = _station_and_socket_base(enriched_df)
    order = ["Halka Açık", "Özel", "Bilinmiyor"]

    if stn_df.empty:
        summary = {
            "total_stations": 0,
            "public_stations": 0,
            "private_stations": 0,
            "unknown_stations": 0,
            "public_station_pct": 0.0,
            "private_station_pct": 0.0,
            "unknown_station_pct": 0.0,
            "total_sockets": 0,
            "public_sockets": 0,
            "private_sockets": 0,
            "unknown_sockets": 0,
            "reconciles": True,
        }
        empty_df = pd.DataFrame(columns=["service_label", "station_count", "station_share_pct", "unique_sockets", "socket_share_pct", "ac_socket_count", "dc_socket_count", "dc_share_pct", "total_socket_power_kw"])
        return summary, empty_df, pd.DataFrame(), pd.DataFrame()

    stn_df["service_label"] = stn_df.get("service_type", pd.Series(None, index=stn_df.index)).apply(normalize_service_type)
    if not sck_df.empty:
        sck_df["service_label"] = sck_df.get("service_type", pd.Series(None, index=sck_df.index)).apply(normalize_service_type)

    breakdown = _aggregate_category_stats(stn_df, sck_df, "service_label", order)
    b_idx = breakdown.set_index("service_label")
    tot_stn = len(stn_df)
    tot_sck = len(sck_df)

    pub_stn = int(b_idx.loc["Halka Açık", "station_count"])
    priv_stn = int(b_idx.loc["Özel", "station_count"])
    unk_stn = int(b_idx.loc["Bilinmiyor", "station_count"])
    pub_sck = int(b_idx.loc["Halka Açık", "unique_sockets"])
    priv_sck = int(b_idx.loc["Özel", "unique_sockets"])
    unk_sck = int(b_idx.loc["Bilinmiyor", "unique_sockets"])

    summary = {
        "total_stations": tot_stn,
        "public_stations": pub_stn,
        "private_stations": priv_stn,
        "unknown_stations": unk_stn,
        "public_station_pct": round(pub_stn / tot_stn * 100.0, 2),
        "private_station_pct": round(priv_stn / tot_stn * 100.0, 2),
        "unknown_station_pct": round(unk_stn / tot_stn * 100.0, 2),
        "total_sockets": tot_sck,
        "public_sockets": pub_sck,
        "private_sockets": priv_sck,
        "unknown_sockets": unk_sck,
        "reconciles": (pub_stn + priv_stn + unk_stn == tot_stn) and (pub_sck + priv_sck + unk_sck == tot_sck),
    }

    # Province breakdown
    matched_stn = stn_df[(stn_df.get("geographic_match_status") == "matched") & stn_df["province_code"].notna()]
    if not matched_stn.empty:
        prov_piv = pd.crosstab(matched_stn["province_name"], matched_stn["service_label"]).reindex(columns=order, fill_value=0)
        prov_piv["Toplam İstasyon"] = prov_piv.sum(axis=1)
        prov_piv["Halka Açık Payı (%)"] = (prov_piv["Halka Açık"] / prov_piv["Toplam İstasyon"].clip(lower=1) * 100.0).round(1)
        by_province = prov_piv.reset_index().sort_values("Toplam İstasyon", ascending=False).reset_index(drop=True)
    else:
        by_province = pd.DataFrame()

    # Operator breakdown
    op_stn = stn_df[stn_df["operator_name"].notna()]
    if not op_stn.empty:
        op_piv = pd.crosstab(op_stn["operator_name"], op_stn["service_label"]).reindex(columns=order, fill_value=0)
        op_piv["Toplam İstasyon"] = op_piv.sum(axis=1)
        op_piv["Halka Açık Payı (%)"] = (op_piv["Halka Açık"] / op_piv["Toplam İstasyon"].clip(lower=1) * 100.0).round(1)
        by_operator = op_piv.reset_index().sort_values("Toplam İstasyon", ascending=False).reset_index(drop=True)
    else:
        by_operator = pd.DataFrame()

    return summary, breakdown, by_province, by_operator


def compute_green_station_analytics(
    enriched_df: pd.DataFrame,
) -> Tuple[Dict[str, Any], pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Computes source-reported Green Charging Station metrics and 81-province distribution."""
    stn_df, sck_df, _ = _station_and_socket_base(enriched_df)
    order = ["Yeşil (Kaynak Beyanlı)", "Yeşil Değil", "Bilinmiyor"]

    if stn_df.empty:
        summary = {
            "total_stations": 0,
            "green_stations": 0,
            "non_green_stations": 0,
            "unknown_stations": 0,
            "green_share_all_pct": 0.0,
            "green_share_known_pct": 0.0,
            "total_sockets": 0,
            "green_sockets": 0,
            "reconciles": True,
        }
        return summary, pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    stn_df["green_label"] = stn_df.get("is_green_station", pd.Series(None, index=stn_df.index)).apply(normalize_green_status)
    if not sck_df.empty:
        sck_df["green_label"] = sck_df.get("is_green_station", pd.Series(None, index=sck_df.index)).apply(normalize_green_status)

    breakdown = _aggregate_category_stats(stn_df, sck_df, "green_label", order)
    b_idx = breakdown.set_index("green_label")
    tot_stn = len(stn_df)
    tot_sck = len(sck_df)

    g_stn = int(b_idx.loc["Yeşil (Kaynak Beyanlı)", "station_count"])
    ng_stn = int(b_idx.loc["Yeşil Değil", "station_count"])
    unk_stn = int(b_idx.loc["Bilinmiyor", "station_count"])
    known_denom = g_stn + ng_stn
    g_sck = int(b_idx.loc["Yeşil (Kaynak Beyanlı)", "unique_sockets"])
    ng_sck = int(b_idx.loc["Yeşil Değil", "unique_sockets"])
    unk_sck = int(b_idx.loc["Bilinmiyor", "unique_sockets"])

    summary = {
        "total_stations": tot_stn,
        "green_stations": g_stn,
        "non_green_stations": ng_stn,
        "unknown_stations": unk_stn,
        "green_share_all_pct": round(g_stn / tot_stn * 100.0, 2),
        "green_share_known_pct": round(g_stn / known_denom * 100.0, 2) if known_denom > 0 else 0.0,
        "total_sockets": tot_sck,
        "green_sockets": g_sck,
        "reconciles": (g_stn + ng_stn + unk_stn == tot_stn) and (g_sck + ng_sck + unk_sck == tot_sck),
    }

    # All 81 provinces map frame
    matched_stn = stn_df[(stn_df.get("geographic_match_status") == "matched") & stn_df["province_code"].notna()].copy()
    matched_stn["province_code"] = matched_stn["province_code"].astype(str).str.zfill(2)
    matched_sck = (
        sck_df[(sck_df.get("geographic_match_status") == "matched") & sck_df["province_code"].notna()].copy()
        if not sck_df.empty else pd.DataFrame()
    )
    if not matched_sck.empty:
        matched_sck["province_code"] = matched_sck["province_code"].astype(str).str.zfill(2)
        sck_by_prov_tot = matched_sck.groupby("province_code")["socket_id"].nunique()
        sck_by_prov_green = matched_sck[matched_sck["green_label"] == "Yeşil (Kaynak Beyanlı)"].groupby("province_code")["socket_id"].nunique()
    else:
        sck_by_prov_tot = pd.Series(dtype=int)
        sck_by_prov_green = pd.Series(dtype=int)

    prov_piv = pd.crosstab(matched_stn["province_code"], matched_stn["green_label"]).reindex(columns=order, fill_value=0)
    prov_rows = []
    for code in sorted(PROVINCE_CODE_TO_NAME.keys()):
        g_c = int(prov_piv.loc[code, "Yeşil (Kaynak Beyanlı)"]) if code in prov_piv.index else 0
        ng_c = int(prov_piv.loc[code, "Yeşil Değil"]) if code in prov_piv.index else 0
        u_c = int(prov_piv.loc[code, "Bilinmiyor"]) if code in prov_piv.index else 0
        tot_p = g_c + ng_c + u_c
        prov_rows.append(
            {
                "province_code": code,
                "province_name": PROVINCE_CODE_TO_NAME[code],
                "green_stations": g_c,
                "non_green_stations": ng_c,
                "unknown_stations": u_c,
                "unique_stations": tot_p,
                "unique_sockets": int(sck_by_prov_tot.get(code, 0)),
                "green_sockets": int(sck_by_prov_green.get(code, 0)),
                "green_station_share_pct": round(g_c / tot_p * 100.0, 2) if tot_p > 0 else 0.0,
                "has_observed_infrastructure": tot_p > 0,
            }
        )
    by_province = pd.DataFrame(prov_rows).sort_values(by=["green_stations", "unique_stations"], ascending=[False, False]).reset_index(drop=True)

    # Operator breakdown
    op_stn = stn_df[stn_df["operator_name"].notna()]
    if not op_stn.empty:
        op_piv = pd.crosstab(op_stn["operator_name"], op_stn["green_label"]).reindex(columns=order, fill_value=0)
        op_piv["Toplam İstasyon"] = op_piv.sum(axis=1)
        op_piv["Yeşil Oranı (%)"] = (op_piv["Yeşil (Kaynak Beyanlı)"] / op_piv["Toplam İstasyon"].clip(lower=1) * 100.0).round(1)
        by_operator = op_piv.reset_index().sort_values(["Yeşil (Kaynak Beyanlı)", "Toplam İstasyon"], ascending=[False, False]).reset_index(drop=True)
    else:
        by_operator = pd.DataFrame()

    return summary, breakdown, by_province, by_operator


def compute_brand_analytics(
    enriched_df: pd.DataFrame,
) -> Tuple[Dict[str, Any], pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Computes conservatively normalized Brand intelligence rankings and operator/province links."""
    stn_df, sck_df, _ = _station_and_socket_base(enriched_df)
    if stn_df.empty:
        return {"raw_unique": 0, "normalized_unique": 0, "merged_case_groups": 0, "unknown_stations": 0}, pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    brand_norm_stn, norm_meta = normalize_brand_series(stn_df.get("brand", pd.Series(None, index=stn_df.index)))
    stn_df["brand_canonical"] = brand_norm_stn
    stn_df["service_label"] = stn_df.get("service_type", pd.Series(None, index=stn_df.index)).apply(normalize_service_type)

    brand_map = stn_df.set_index("station_id")["brand_canonical"].to_dict()
    if not sck_df.empty:
        sck_df["brand_canonical"] = sck_df["station_id"].map(brand_map).fillna("Bilinmiyor")

    tot_stns = max(1, len(stn_df))
    tot_scks = max(1, len(sck_df))

    stn_agg = stn_df.groupby("brand_canonical").agg(
        unique_stations=("station_id", "nunique"),
        public_stations=("service_label", lambda s: int((s == "Halka Açık").sum())),
        private_stations=("service_label", lambda s: int((s == "Özel").sum())),
        operator_count=("operator_name", "nunique"),
        provinces_served=("province_code", lambda s: int(s.dropna().nunique())),
    )

    if not sck_df.empty:
        sck_agg = sck_df.groupby("brand_canonical").agg(
            unique_sockets=("socket_id", "nunique"),
            ac_socket_count=("_is_ac", "sum"),
            dc_socket_count=("_is_dc", "sum"),
            total_socket_power_kw=("_valid_pwr", "sum"),
        )
    else:
        sck_agg = pd.DataFrame(columns=["unique_sockets", "ac_socket_count", "dc_socket_count", "total_socket_power_kw"])

    joined = stn_agg.join(sck_agg, how="left").fillna(0).reset_index()
    for int_c in ("unique_stations", "public_stations", "private_stations", "operator_count", "provinces_served", "unique_sockets", "ac_socket_count", "dc_socket_count"):
        joined[int_c] = joined[int_c].astype(int)
    joined["total_socket_power_kw"] = joined["total_socket_power_kw"].round(2)
    joined["station_share_pct"] = (joined["unique_stations"] / tot_stns * 100.0).round(2)
    joined["socket_share_pct"] = (joined["unique_sockets"] / tot_scks * 100.0).round(2) if not sck_df.empty else 0.0
    joined["dc_share_pct"] = (joined["dc_socket_count"] / joined["unique_sockets"].clip(lower=1) * 100.0).round(1)
    joined = joined.sort_values(by=["unique_stations", "unique_sockets", "brand_canonical"], ascending=[False, False, True]).reset_index(drop=True)

    # Top brand x province pairs
    matched_stn = stn_df[(stn_df.get("geographic_match_status") == "matched") & stn_df["province_name"].notna()]
    brand_prov = (
        matched_stn.groupby(["brand_canonical", "province_name"])["station_id"]
        .nunique()
        .reset_index(name="unique_stations")
        .sort_values("unique_stations", ascending=False)
        .reset_index(drop=True)
        if not matched_stn.empty else pd.DataFrame()
    )

    # Brand x operator relationships
    brand_op = (
        stn_df.dropna(subset=["operator_name"])
        .groupby(["brand_canonical", "operator_name"])["station_id"]
        .nunique()
        .reset_index(name="unique_stations")
        .sort_values("unique_stations", ascending=False)
        .reset_index(drop=True)
    )

    norm_meta["unknown_stations"] = int((stn_df["brand_canonical"] == "Bilinmiyor").sum())
    return norm_meta, joined, brand_prov, brand_op


def compute_distribution_company_analytics(
    enriched_df: pd.DataFrame,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Aggregates observed stations, sockets, rated power, and provincial/operator reach
    by electricity distribution company, keyed by valid license identifier when available.
    """
    stn_df, sck_df, _ = _station_and_socket_base(enriched_df)
    if stn_df.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    lic_raw = stn_df.get("distribution_company_license_no", pd.Series(None, index=stn_df.index))
    name_raw = stn_df.get("distribution_company", pd.Series(None, index=stn_df.index))

    lic_clean = lic_raw.where(lic_raw.notna(), None).apply(
        lambda v: None if v is None or str(v).strip() in ("", "None", "nan", "NaN", "<NA>") else str(v).strip()
    )
    name_clean = name_raw.where(name_raw.notna(), None).apply(
        lambda v: None if v is None or str(v).strip() in ("", "None", "nan", "NaN", "<NA>") else re.sub(r"\s+", " ", str(v).strip())
    )

    stn_df["license_no"] = lic_clean.fillna("Lisans Bilinmiyor")
    stn_df["edaş_key"] = lic_clean.where(
        lic_clean.notna(),
        name_clean.apply(lambda x: f"NAME:{_tr_lower(x)}" if isinstance(x, str) and x else "UNKNOWN"),
    )

    # Canonical company name per license key (most frequent spelling)
    display_map: Dict[str, str] = {}
    for key, grp in stn_df.groupby("edaş_key"):
        if key == "UNKNOWN":
            display_map[key] = "Bilinmiyor"
        else:
            cand = name_clean.loc[grp.index].dropna()
            if cand.empty:
                display_map[key] = str(key)
            else:
                display_map[key] = str(cand.value_counts().index[0])
    stn_df["distribution_company_clean"] = stn_df["edaş_key"].map(display_map)

    key_map = stn_df.set_index("station_id")["edaş_key"].to_dict()
    if not sck_df.empty:
        sck_df["edaş_key"] = sck_df["station_id"].map(key_map).fillna("UNKNOWN")

    tot_stns = max(1, len(stn_df))
    tot_scks = max(1, len(sck_df))

    stn_agg = stn_df.groupby(["edaş_key", "license_no", "distribution_company_clean"]).agg(
        unique_stations=("station_id", "nunique"),
        provinces_served=("province_code", lambda s: int(s.dropna().nunique())),
        operator_count=("operator_name", "nunique"),
    ).reset_index()

    if not sck_df.empty:
        sck_agg = sck_df.groupby("edaş_key").agg(
            unique_sockets=("socket_id", "nunique"),
            ac_socket_count=("_is_ac", "sum"),
            dc_socket_count=("_is_dc", "sum"),
            total_socket_power_kw=("_valid_pwr", "sum"),
            valid_pwr_count=("_valid_pwr", "count"),
        ).reset_index()
        out = stn_agg.merge(sck_agg, on="edaş_key", how="left").fillna(0)
    else:
        out = stn_agg.copy()
        for col in ("unique_sockets", "ac_socket_count", "dc_socket_count", "total_socket_power_kw", "valid_pwr_count"):
            out[col] = 0

    for int_c in ("unique_stations", "provinces_served", "operator_count", "unique_sockets", "ac_socket_count", "dc_socket_count"):
        out[int_c] = out[int_c].astype(int)
    out["total_socket_power_kw"] = out["total_socket_power_kw"].round(2)
    out["avg_valid_power_kw"] = (out["total_socket_power_kw"] / out["valid_pwr_count"].clip(lower=1)).round(2)
    out.loc[out["valid_pwr_count"] == 0, "avg_valid_power_kw"] = 0.0
    out["station_share_pct"] = (out["unique_stations"] / tot_stns * 100.0).round(2)
    out["socket_share_pct"] = (out["unique_sockets"] / tot_scks * 100.0).round(2) if not sck_df.empty else 0.0
    out["dc_share_pct"] = (out["dc_socket_count"] / out["unique_sockets"].clip(lower=1) * 100.0).round(1)
    out = out.rename(columns={"distribution_company_clean": "distribution_company"}).drop(columns=["valid_pwr_count"])
    out = out.sort_values(by=["unique_stations", "unique_sockets", "distribution_company"], ascending=[False, False, True]).reset_index(drop=True)

    # Company x Province & Company x Operator breakdowns
    matched_stn = stn_df[(stn_df.get("geographic_match_status") == "matched") & stn_df["province_name"].notna()]
    comp_prov = (
        matched_stn.groupby(["edaş_key", "distribution_company_clean", "province_name"])["station_id"]
        .nunique()
        .reset_index(name="unique_stations")
        .sort_values("unique_stations", ascending=False)
        .reset_index(drop=True)
        if not matched_stn.empty else pd.DataFrame()
    )
    comp_op = (
        stn_df.dropna(subset=["operator_name"])
        .groupby(["edaş_key", "distribution_company_clean", "operator_name"])["station_id"]
        .nunique()
        .reset_index(name="unique_stations")
        .sort_values("unique_stations", ascending=False)
        .reset_index(drop=True)
    )

    return out, comp_prov, comp_op
