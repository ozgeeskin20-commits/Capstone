"""
Regional Analytics and Station Dimension Enrichment Module for Phase A+.

Consumes the archive-derived `province` and `province_source` columns stored in
`data/archive/stations_dim.csv` (ADR-003) along with retained station attributes
(ADR-004: service_type, brand, is_green_station, distribution_company).

Does NOT duplicate address parsing from `src/archive/geography.py` or fabricate
missing province/district values.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import os

import numpy as np
import pandas as pd

from src.archive.geography import _fold
from src.metrics import compute_kpis, detect_socket_conflicts


# Verified ISO 3166-2:TR province codes ('01'..'81') -> canonical Turkish display name
PROVINCE_CODE_TO_NAME: Dict[str, str] = {
    "01": "Adana",
    "02": "Adıyaman",
    "03": "Afyonkarahisar",
    "04": "Ağrı",
    "05": "Amasya",
    "06": "Ankara",
    "07": "Antalya",
    "08": "Artvin",
    "09": "Aydın",
    "10": "Balıkesir",
    "11": "Bilecik",
    "12": "Bingöl",
    "13": "Bitlis",
    "14": "Bolu",
    "15": "Burdur",
    "16": "Bursa",
    "17": "Çanakkale",
    "18": "Çankırı",
    "19": "Çorum",
    "20": "Denizli",
    "21": "Diyarbakır",
    "22": "Edirne",
    "23": "Elazığ",
    "24": "Erzincan",
    "25": "Erzurum",
    "26": "Eskişehir",
    "27": "Gaziantep",
    "28": "Giresun",
    "29": "Gümüşhane",
    "30": "Hakkari",
    "31": "Hatay",
    "32": "Isparta",
    "33": "Mersin",
    "34": "İstanbul",
    "35": "İzmir",
    "36": "Kars",
    "37": "Kastamonu",
    "38": "Kayseri",
    "39": "Kırklareli",
    "40": "Kırşehir",
    "41": "Kocaeli",
    "42": "Konya",
    "43": "Kütahya",
    "44": "Malatya",
    "45": "Manisa",
    "46": "Kahramanmaraş",
    "47": "Mardin",
    "48": "Muğla",
    "49": "Muş",
    "50": "Nevşehir",
    "51": "Niğde",
    "52": "Ordu",
    "53": "Rize",
    "54": "Sakarya",
    "55": "Samsun",
    "56": "Siirt",
    "57": "Sinop",
    "58": "Sivas",
    "59": "Tekirdağ",
    "60": "Tokat",
    "61": "Trabzon",
    "62": "Tunceli",
    "63": "Şanlıurfa",
    "64": "Uşak",
    "65": "Van",
    "66": "Yozgat",
    "67": "Zonguldak",
    "68": "Aksaray",
    "69": "Bayburt",
    "70": "Karaman",
    "71": "Kırıkkale",
    "72": "Batman",
    "73": "Şırnak",
    "74": "Bartın",
    "75": "Ardahan",
    "76": "Iğdır",
    "77": "Yalova",
    "78": "Karabük",
    "79": "Kilis",
    "80": "Osmaniye",
    "81": "Düzce",
}

_FOLDED_TO_CODE: Dict[str, str] = {
    _fold(name): code for code, name in PROVINCE_CODE_TO_NAME.items()
}
_FOLDED_TO_CODE["ICEL"] = "33"
_FOLDED_TO_CODE["AFYON"] = "03"

PROVINCE_SUMMARY_COLUMNS = [
    "province_code",
    "province_name",
    "unique_stations",
    "unique_sockets",
    "ac_socket_count",
    "dc_socket_count",
    "conflicting_type_sockets_count",
    "unknown_type_sockets_count",
    "dc_share_pct",
    "operator_count",
    "sockets_per_station",
    "avg_valid_power_kw",
    "total_socket_power_kw",
    "station_share_national_pct",
    "socket_share_national_pct",
    "station_share_filtered_pct",
    "socket_share_filtered_pct",
    "address_derived_stations",
    "nearest_derived_stations",
    "has_observed_infrastructure",
]


def province_name_to_code(province_val: Any) -> Optional[str]:
    """Maps a stored province string (e.g. 'İSTANBUL') to its zero-padded code ('34')."""
    if province_val is None or (isinstance(province_val, float) and np.isnan(province_val)):
        return None
    s = str(province_val).strip()
    if not s or s.lower() in ("none", "nan", "<na>"):
        return None
    return _FOLDED_TO_CODE.get(_fold(s))


def get_stations_dim_path() -> Path:
    """Resolves `data/archive/stations_dim.csv` via `ARCHIVE_DIR` or repo root."""
    repo_root = Path(__file__).resolve().parent.parent
    archive_dir = Path(os.getenv("ARCHIVE_DIR", repo_root / "data" / "archive"))
    return archive_dir / "stations_dim.csv"


def load_stations_dimension(dim_path: Optional[Path] = None) -> pd.DataFrame:
    """Loads the station dimension CSV if present, preserving string identifiers."""
    target = Path(dim_path) if dim_path is not None else get_stations_dim_path()
    if not target.exists():
        return pd.DataFrame(
            columns=[
                "station_id",
                "latitude",
                "longitude",
                "service_type",
                "brand",
                "is_green_station",
                "distribution_company_license_no",
                "distribution_company",
                "province",
                "province_source",
                "first_seen",
                "last_seen",
            ]
        )
    return pd.read_csv(
        target,
        dtype={
            "station_id": str,
            "operator_license_no": str,
            "distribution_company_license_no": str,
        },
    )


def _clean_station_ids(series: pd.Series) -> pd.Series:
    return series.where(series.notna(), None).apply(
        lambda v: None if v is None or str(v).strip() in ("", "None", "nan", "NaN", "<NA>") else str(v).strip()
    )


def enrich_with_station_dimension(
    df: pd.DataFrame,
    dim_df: Optional[pd.DataFrame] = None,
    dim_path: Optional[Path] = None,
    snapshot_meta: Optional[Dict[str, Any]] = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Enriches a validated socket/station DataFrame with stored archive attributes
    from `stations_dim.csv` using a strict many-to-one left join on `station_id`.

    Uses the stored `province` and `province_source` fields (ADR-003) and retained
    station attributes (ADR-004). Never multiplies socket rows or invents values.
    """
    quality: Dict[str, Any] = {
        "total_unique_stations": 0,
        "matched_stations": 0,
        "address_derived_stations": 0,
        "nearest_derived_stations": 0,
        "unmatched_stations": 0,
        "ambiguous_stations": 0,
        "province_coverage_pct": 0.0,
        "stations_missing_from_dim": 0,
        "invalid_or_missing_coordinates": 0,
        "duplicate_dim_station_ids": 0,
        "dim_min_first_seen": None,
        "dim_max_last_seen": None,
        "snapshot_date": None,
    }
    if snapshot_meta:
        ts_raw = snapshot_meta.get("timestamp_utc") or snapshot_meta.get("snapshot_timestamp")
        if ts_raw:
            quality["snapshot_date"] = str(ts_raw)[:10]

    geo_cols = [
        "province_code",
        "province_name",
        "province_source",
        "geographic_match_status",
        "latitude",
        "longitude",
        "service_type",
        "brand",
        "is_green_station",
        "distribution_company_license_no",
        "distribution_company",
    ]
    if df.empty:
        out = df.copy()
        for col in geo_cols:
            if col not in out.columns:
                out[col] = pd.Series(dtype=object)
        return out, quality

    work_df = df.copy()
    if "station_id" not in work_df.columns:
        work_df["station_id"] = None
    work_df["_join_station_id"] = _clean_station_ids(work_df["station_id"])

    if dim_df is None:
        dim_df = load_stations_dimension(dim_path=dim_path)

    if not dim_df.empty:
        if "first_seen" in dim_df.columns and dim_df["first_seen"].notna().any():
            quality["dim_min_first_seen"] = str(dim_df["first_seen"].dropna().min())
        if "last_seen" in dim_df.columns and dim_df["last_seen"].notna().any():
            quality["dim_max_last_seen"] = str(dim_df["last_seen"].dropna().max())

        dim_work = dim_df.copy()
        dim_work["_join_station_id"] = _clean_station_ids(dim_work["station_id"])
        dim_work = dim_work.dropna(subset=["_join_station_id"])

        dup_counts = dim_work["_join_station_id"].value_counts()
        dup_ids = set(dup_counts[dup_counts > 1].index)
        quality["duplicate_dim_station_ids"] = len(dup_ids)

        # Resolve duplicates safely: conflicting province marks ambiguous rather than arbitrary first
        if dup_ids:
            non_dup = dim_work[~dim_work["_join_station_id"].isin(dup_ids)]
            resolved_dups = []
            for stn_id, grp in dim_work[dim_work["_join_station_id"].isin(dup_ids)].groupby("_join_station_id", sort=False):
                provs = {p for p in grp.get("province", pd.Series(dtype=object)).dropna().astype(str)}
                row = grp.iloc[0].copy()
                if len(provs) > 1:
                    row["province"] = None
                    row["province_source"] = "conflicting_duplicate"
                resolved_dups.append(row)
            dim_dedup = pd.concat([non_dup, pd.DataFrame(resolved_dups)], ignore_index=True) if resolved_dups else non_dup
        else:
            dim_dedup = dim_work

        dim_dedup["province_code"] = dim_dedup.get("province", pd.Series(dtype=object)).apply(province_name_to_code)
        dim_dedup["province_name"] = dim_dedup["province_code"].map(PROVINCE_CODE_TO_NAME)

        # Valid WGS84 numeric coordinates (Türkiye sanity bounds for map display)
        lat_s = pd.to_numeric(dim_dedup.get("latitude"), errors="coerce")
        lon_s = pd.to_numeric(dim_dedup.get("longitude"), errors="coerce")
        coord_ok = lat_s.notna() & lon_s.notna() & (lat_s >= 35.5) & (lat_s <= 42.5) & (lon_s >= 25.5) & (lon_s <= 45.0)
        dim_dedup["latitude"] = lat_s.where(coord_ok, np.nan)
        dim_dedup["longitude"] = lon_s.where(coord_ok, np.nan)

        src_raw = dim_dedup.get("province_source", pd.Series(dtype=object))
        is_conflict = src_raw == "conflicting_duplicate"
        has_prov = dim_dedup["province_code"].notna() & (~is_conflict)
        dim_dedup["geographic_match_status"] = np.where(
            is_conflict,
            "ambiguous",
            np.where(has_prov, "matched", "unmatched"),
        )
        dim_dedup["province_source"] = np.where(
            is_conflict,
            "ambiguous",
            np.where(has_prov, src_raw.fillna("unknown").astype(str), "unresolved"),
        )

        keep_cols = ["_join_station_id"]
        for c in geo_cols:
            if c not in dim_dedup.columns:
                dim_dedup[c] = None
            keep_cols.append(c)
        dim_join = dim_dedup[keep_cols].drop_duplicates(subset=["_join_station_id"])
    else:
        dim_join = pd.DataFrame(columns=["_join_station_id"] + geo_cols)

    # Drop pre-existing enriched columns before clean many-to-one left join
    drop_existing = [c for c in geo_cols if c in work_df.columns]
    if drop_existing:
        work_df = work_df.drop(columns=drop_existing)

    n_before = len(work_df)
    enriched = work_df.merge(dim_join, on="_join_station_id", how="left", validate="many_to_one")
    if len(enriched) != n_before:
        raise RuntimeError(f"Dimension join changed row count: {n_before} -> {len(enriched)}")

    missing_mask = enriched["_join_station_id"].isna() | enriched["geographic_match_status"].isna()
    enriched.loc[missing_mask, "geographic_match_status"] = "unmatched"
    enriched.loc[missing_mask, "province_source"] = "unresolved"

    dataset_stns = set(work_df["_join_station_id"].dropna().unique())
    dim_stns = set(dim_join["_join_station_id"].unique()) if not dim_join.empty else set()
    quality["stations_missing_from_dim"] = len(dataset_stns - dim_stns)

    enriched.index = df.index
    enriched = enriched.drop(columns=["_join_station_id"])

    # Station-level coverage metrics
    stn_rows = enriched.dropna(subset=["station_id"]).drop_duplicates(subset=["station_id"])
    if not stn_rows.empty:
        quality["total_unique_stations"] = int(len(stn_rows))
        quality["matched_stations"] = int((stn_rows["geographic_match_status"] == "matched").sum())
        quality["address_derived_stations"] = int(
            ((stn_rows["geographic_match_status"] == "matched") & (stn_rows["province_source"] == "address")).sum()
        )
        quality["nearest_derived_stations"] = int(
            ((stn_rows["geographic_match_status"] == "matched") & (stn_rows["province_source"] == "nearest")).sum()
        )
        quality["unmatched_stations"] = int((stn_rows["geographic_match_status"] == "unmatched").sum())
        quality["ambiguous_stations"] = int((stn_rows["geographic_match_status"] == "ambiguous").sum())
        quality["province_coverage_pct"] = round(
            quality["matched_stations"] / max(1, quality["total_unique_stations"]) * 100.0, 2
        )
        quality["invalid_or_missing_coordinates"] = int(
            (stn_rows["latitude"].isna() | stn_rows["longitude"].isna()).sum()
        )

    return enriched, quality


def _compute_group_infrastructure_metrics(
    group_df: pd.DataFrame,
    global_power_conflicts: Set[str],
    global_type_conflicts: Set[str],
) -> Dict[str, Any]:
    """Computes unassigned/group metrics using global conflict sets for exact reconciliation."""
    if group_df.empty:
        return {
            "unique_stations": 0,
            "unique_sockets": 0,
            "ac_socket_count": 0,
            "dc_socket_count": 0,
            "conflicting_type_sockets_count": 0,
            "unknown_type_sockets_count": 0,
            "dc_share_pct": 0.0,
            "operator_count": 0,
            "sockets_per_station": 0.0,
            "avg_valid_power_kw": 0.0,
            "total_socket_power_kw": 0.0,
        }

    unique_stations = int(group_df["station_id"].dropna().nunique()) if "station_id" in group_df.columns else 0
    op_count = int(group_df["operator_name"].dropna().nunique()) if "operator_name" in group_df.columns else 0
    has_sockets = "socket_id" in group_df.columns and group_df["socket_id"].notna().any()
    if not has_sockets:
        return {
            "unique_stations": unique_stations,
            "unique_sockets": 0,
            "ac_socket_count": 0,
            "dc_socket_count": 0,
            "conflicting_type_sockets_count": 0,
            "unknown_type_sockets_count": 0,
            "dc_share_pct": 0.0,
            "operator_count": op_count,
            "sockets_per_station": 0.0,
            "avg_valid_power_kw": 0.0,
            "total_socket_power_kw": 0.0,
        }

    sck_rows = group_df.loc[group_df["socket_id"].notna()]
    unique_sck = sck_rows.drop_duplicates(subset=["socket_id"])
    unique_sockets = int(len(unique_sck))

    if "power_kw_normalized" in sck_rows.columns:
        pwr_df = sck_rows.loc[
            (~sck_rows["socket_id"].isin(global_power_conflicts)) & sck_rows["power_kw_normalized"].notna(),
            ["socket_id", "power_kw_normalized"],
        ].drop_duplicates(subset=["socket_id"])
        total_power = float(pwr_df["power_kw_normalized"].sum())
        avg_pwr = round(total_power / len(pwr_df), 2) if len(pwr_df) > 0 else 0.0
    else:
        total_power = 0.0
        avg_pwr = 0.0

    if "socket_type_normalized" in unique_sck.columns:
        sck_ids = unique_sck["socket_id"]
        types = unique_sck["socket_type_normalized"]
        is_conf = sck_ids.isin(global_type_conflicts) | (types == "Çelişkili")
        ac_count = int(((types == "AC") & (~is_conf)).sum())
        dc_count = int(((types == "DC") & (~is_conf)).sum())
        conf_count = int(is_conf.sum())
        unk_count = int(((types.isna() | (~types.isin(["AC", "DC", "Çelişkili"]))) & (~is_conf)).sum())
    else:
        ac_count, dc_count, conf_count, unk_count = 0, 0, 0, unique_sockets

    return {
        "unique_stations": unique_stations,
        "unique_sockets": unique_sockets,
        "ac_socket_count": ac_count,
        "dc_socket_count": dc_count,
        "conflicting_type_sockets_count": conf_count,
        "unknown_type_sockets_count": unk_count,
        "dc_share_pct": round(dc_count / unique_sockets * 100.0, 2) if unique_sockets > 0 else 0.0,
        "operator_count": op_count,
        "sockets_per_station": round(unique_sockets / unique_stations, 2) if unique_stations > 0 else 0.0,
        "avg_valid_power_kw": avg_pwr,
        "total_socket_power_kw": round(total_power, 2),
    }


def compute_province_summary(
    enriched_df: pd.DataFrame,
    baseline_df: Optional[pd.DataFrame] = None,
    include_all_provinces: bool = True,
) -> pd.DataFrame:
    """
    Computes vectorized 81-province infrastructure metrics over `enriched_df`.
    Distinguishes national infrastructure shares (`baseline_df`) from filter-scope shares.
    """
    ref_baseline = baseline_df if baseline_df is not None else enriched_df
    nat_kpis = compute_kpis(ref_baseline) if not ref_baseline.empty else {"unique_stations": 0, "unique_sockets": 0}
    nat_stations = int(nat_kpis.get("unique_stations") or 0)
    nat_sockets = int(nat_kpis.get("unique_sockets") or 0)

    scope_kpis = compute_kpis(enriched_df) if not enriched_df.empty else {"unique_stations": 0, "unique_sockets": 0}
    scope_stations = int(scope_kpis.get("unique_stations") or 0)
    scope_sockets = int(scope_kpis.get("unique_sockets") or 0)

    grouped_metrics: Dict[str, Dict[str, Any]] = {}
    if not enriched_df.empty and "province_code" in enriched_df.columns:
        conflicts = detect_socket_conflicts(enriched_df)
        global_power_conflicts = conflicts["power"]
        global_type_conflicts = conflicts["type"]

        matched_mask = (
            (enriched_df.get("geographic_match_status") == "matched")
            & enriched_df["province_code"].notna()
        )
        matched_df = enriched_df.loc[matched_mask]

        if not matched_df.empty:
            prov_series = matched_df["province_code"].astype(str).str.zfill(2)
            work = pd.DataFrame({"_prov": prov_series}, index=matched_df.index)
            for col in ("station_id", "socket_id", "operator_name", "socket_type_normalized", "power_kw_normalized", "province_source"):
                if col in matched_df.columns:
                    work[col] = matched_df[col]

            stn_unique = work.dropna(subset=["station_id"]).drop_duplicates(subset=["_prov", "station_id"])
            stn_counts = stn_unique.groupby("_prov")["station_id"].nunique().to_dict() if not stn_unique.empty else {}
            addr_counts = (
                stn_unique[stn_unique["province_source"] == "address"].groupby("_prov")["station_id"].nunique().to_dict()
                if "province_source" in stn_unique.columns and not stn_unique.empty
                else {}
            )
            near_counts = (
                stn_unique[stn_unique["province_source"] == "nearest"].groupby("_prov")["station_id"].nunique().to_dict()
                if "province_source" in stn_unique.columns and not stn_unique.empty
                else {}
            )
            op_counts = (
                work.dropna(subset=["operator_name"]).groupby("_prov")["operator_name"].nunique().to_dict()
                if "operator_name" in work.columns
                else {}
            )

            sck_counts: Dict[str, int] = {}
            ac_counts: Dict[str, int] = {}
            dc_counts: Dict[str, int] = {}
            conf_counts: Dict[str, int] = {}
            unk_counts: Dict[str, int] = {}
            pwr_sums: Dict[str, float] = {}
            pwr_valid_counts: Dict[str, int] = {}

            if "socket_id" in work.columns and work["socket_id"].notna().any():
                sck_rows = work.loc[work["socket_id"].notna()]
                unique_sck = sck_rows.drop_duplicates(subset=["_prov", "socket_id"])
                sck_ids = unique_sck["socket_id"]

                if "socket_type_normalized" in unique_sck.columns:
                    types = unique_sck["socket_type_normalized"]
                    is_conf = sck_ids.isin(global_type_conflicts) | (types == "Çelişkili")
                    is_ac = (types == "AC") & (~is_conf)
                    is_dc = (types == "DC") & (~is_conf)
                    is_unk = (types.isna() | (~types.isin(["AC", "DC", "Çelişkili"]))) & (~is_conf)
                else:
                    is_conf = pd.Series(False, index=unique_sck.index)
                    is_ac = pd.Series(False, index=unique_sck.index)
                    is_dc = pd.Series(False, index=unique_sck.index)
                    is_unk = pd.Series(True, index=unique_sck.index)

                sck_agg = pd.DataFrame(
                    {
                        "_prov": unique_sck["_prov"],
                        "_sck": 1,
                        "_ac": is_ac.astype(int),
                        "_dc": is_dc.astype(int),
                        "_conf": is_conf.astype(int),
                        "_unk": is_unk.astype(int),
                    }
                ).groupby("_prov").sum()

                sck_counts = sck_agg["_sck"].to_dict()
                ac_counts = sck_agg["_ac"].to_dict()
                dc_counts = sck_agg["_dc"].to_dict()
                conf_counts = sck_agg["_conf"].to_dict()
                unk_counts = sck_agg["_unk"].to_dict()

                if "power_kw_normalized" in sck_rows.columns:
                    pwr_rows = sck_rows.loc[
                        (~sck_rows["socket_id"].isin(global_power_conflicts)) & sck_rows["power_kw_normalized"].notna(),
                        ["_prov", "socket_id", "power_kw_normalized"],
                    ].drop_duplicates(subset=["_prov", "socket_id"])
                    if not pwr_rows.empty:
                        pwr_agg = pwr_rows.groupby("_prov")["power_kw_normalized"].agg(["sum", "count"])
                        pwr_sums = pwr_agg["sum"].to_dict()
                        pwr_valid_counts = pwr_agg["count"].to_dict()

            for code_str in set(stn_counts.keys()) | set(sck_counts.keys()):
                u_stn = int(stn_counts.get(code_str, 0))
                u_sck = int(sck_counts.get(code_str, 0))
                dc_c = int(dc_counts.get(code_str, 0))
                tot_p = float(pwr_sums.get(code_str, 0.0))
                cnt_p = int(pwr_valid_counts.get(code_str, 0))
                grouped_metrics[code_str] = {
                    "unique_stations": u_stn,
                    "unique_sockets": u_sck,
                    "ac_socket_count": int(ac_counts.get(code_str, 0)),
                    "dc_socket_count": dc_c,
                    "conflicting_type_sockets_count": int(conf_counts.get(code_str, 0)),
                    "unknown_type_sockets_count": int(unk_counts.get(code_str, 0)),
                    "dc_share_pct": round(dc_c / u_sck * 100.0, 2) if u_sck > 0 else 0.0,
                    "operator_count": int(op_counts.get(code_str, 0)),
                    "sockets_per_station": round(u_sck / u_stn, 2) if u_stn > 0 else 0.0,
                    "avg_valid_power_kw": round(tot_p / cnt_p, 2) if cnt_p > 0 else 0.0,
                    "total_socket_power_kw": round(tot_p, 2),
                    "address_derived_stations": int(addr_counts.get(code_str, 0)),
                    "nearest_derived_stations": int(near_counts.get(code_str, 0)),
                }

    codes_to_emit = sorted(PROVINCE_CODE_TO_NAME.keys()) if include_all_provinces else sorted(grouped_metrics.keys())
    rows: List[Dict[str, Any]] = []
    for code in codes_to_emit:
        m = grouped_metrics.get(
            code,
            {
                "unique_stations": 0,
                "unique_sockets": 0,
                "ac_socket_count": 0,
                "dc_socket_count": 0,
                "conflicting_type_sockets_count": 0,
                "unknown_type_sockets_count": 0,
                "dc_share_pct": 0.0,
                "operator_count": 0,
                "sockets_per_station": 0.0,
                "avg_valid_power_kw": 0.0,
                "total_socket_power_kw": 0.0,
                "address_derived_stations": 0,
                "nearest_derived_stations": 0,
            },
        )
        u_stn = m["unique_stations"]
        u_sck = m["unique_sockets"]
        rows.append(
            {
                "province_code": code,
                "province_name": PROVINCE_CODE_TO_NAME[code],
                "unique_stations": u_stn,
                "unique_sockets": u_sck,
                "ac_socket_count": m["ac_socket_count"],
                "dc_socket_count": m["dc_socket_count"],
                "conflicting_type_sockets_count": m["conflicting_type_sockets_count"],
                "unknown_type_sockets_count": m["unknown_type_sockets_count"],
                "dc_share_pct": m["dc_share_pct"],
                "operator_count": m["operator_count"],
                "sockets_per_station": m["sockets_per_station"],
                "avg_valid_power_kw": m["avg_valid_power_kw"],
                "total_socket_power_kw": m["total_socket_power_kw"],
                "station_share_national_pct": round(u_stn / nat_stations * 100.0, 2) if nat_stations > 0 else 0.0,
                "socket_share_national_pct": round(u_sck / nat_sockets * 100.0, 2) if nat_sockets > 0 else 0.0,
                "station_share_filtered_pct": round(u_stn / scope_stations * 100.0, 2) if scope_stations > 0 else 0.0,
                "socket_share_filtered_pct": round(u_sck / scope_sockets * 100.0, 2) if scope_sockets > 0 else 0.0,
                "address_derived_stations": m["address_derived_stations"],
                "nearest_derived_stations": m["nearest_derived_stations"],
                "has_observed_infrastructure": u_stn > 0,
            }
        )

    out = pd.DataFrame(rows, columns=PROVINCE_SUMMARY_COLUMNS)
    return out.sort_values(
        by=["unique_sockets", "unique_stations", "province_code"],
        ascending=[False, False, True],
    ).reset_index(drop=True)


def compute_operator_province_presence(
    enriched_df: pd.DataFrame,
    operator_name: str,
) -> pd.DataFrame:
    """Computes per-province station and socket presence for a selected operator across all 81 provinces."""
    op_df = enriched_df[enriched_df["operator_name"] == operator_name] if not enriched_df.empty else enriched_df
    summary = compute_province_summary(op_df, baseline_df=enriched_df, include_all_provinces=True)
    return summary[["province_code", "province_name", "unique_stations", "unique_sockets", "total_socket_power_kw"]]


def build_station_map_frame(enriched_df: pd.DataFrame) -> pd.DataFrame:
    """
    Aggregates socket-level enriched rows to exact 1-row-per-station grain for map rendering.
    Preserves unknown/missing service_type and is_green_station values without fabrication.
    """
    cols = [
        "station_id",
        "station_name",
        "province_code",
        "province_name",
        "province_source",
        "operator_name",
        "latitude",
        "longitude",
        "socket_count",
        "ac_socket_count",
        "dc_socket_count",
        "conflicting_socket_count",
        "total_power_kw",
        "service_type",
        "is_green_station",
    ]
    if enriched_df.empty or "station_id" not in enriched_df.columns:
        return pd.DataFrame(columns=cols)

    valid_coords = enriched_df.dropna(subset=["station_id", "latitude", "longitude"]).copy()
    if valid_coords.empty:
        return pd.DataFrame(columns=cols)

    conflicts = detect_socket_conflicts(valid_coords)
    pwr_conflicts = conflicts["power"]
    type_conflicts = conflicts["type"]

    # Station-level base metadata (1 row per station_id)
    stn_meta = valid_coords.drop_duplicates(subset=["station_id"]).set_index("station_id")

    # Socket-level counts per station
    sck_rows = valid_coords.dropna(subset=["socket_id"]).drop_duplicates(subset=["station_id", "socket_id"])
    if not sck_rows.empty:
        sck_ids = sck_rows["socket_id"]
        types = sck_rows["socket_type_normalized"] if "socket_type_normalized" in sck_rows.columns else pd.Series(None, index=sck_rows.index)
        is_conf = sck_ids.isin(type_conflicts) | (types == "Çelişkili")
        is_ac = (types == "AC") & (~is_conf)
        is_dc = (types == "DC") & (~is_conf)
        pwr = (
            sck_rows["power_kw_normalized"].where(~sck_ids.isin(pwr_conflicts), 0.0).fillna(0.0)
            if "power_kw_normalized" in sck_rows.columns
            else 0.0
        )
        sck_agg = pd.DataFrame(
            {
                "station_id": sck_rows["station_id"],
                "socket_count": 1,
                "ac_socket_count": is_ac.astype(int),
                "dc_socket_count": is_dc.astype(int),
                "conflicting_socket_count": is_conf.astype(int),
                "total_power_kw": pwr,
            }
        ).groupby("station_id").sum()
    else:
        sck_agg = pd.DataFrame(
            columns=["socket_count", "ac_socket_count", "dc_socket_count", "conflicting_socket_count", "total_power_kw"]
        )

    out = stn_meta.join(sck_agg, how="left")
    for c in ("socket_count", "ac_socket_count", "dc_socket_count", "conflicting_socket_count"):
        out[c] = out[c].fillna(0).astype(int)
    out["total_power_kw"] = out["total_power_kw"].fillna(0.0).round(2)
    out = out.reset_index()

    for optional_col in ("station_name", "province_code", "province_name", "province_source", "operator_name", "service_type", "is_green_station"):
        if optional_col not in out.columns:
            out[optional_col] = pd.NA

    out["province_name"] = out["province_name"].fillna("Bilinmiyor")
    out["province_source"] = out["province_source"].fillna("unresolved")
    out["service_type"] = out["service_type"].fillna("Bilinmiyor")
    out["is_green_station"] = out["is_green_station"].fillna("Bilinmiyor")
    out["station_name"] = out["station_name"].fillna("İsimsiz İstasyon")
    out["operator_name"] = out["operator_name"].fillna("Bilinmiyor")

    return out[cols].reset_index(drop=True)


def compute_unassigned_summary(enriched_df: pd.DataFrame) -> Dict[str, Any]:
    """Computes infrastructure metrics for records that are unmatched or ambiguous."""
    if enriched_df.empty:
        return {
            "unmatched_stations": 0,
            "ambiguous_stations": 0,
            "unassigned_unique_stations": 0,
            "unassigned_unique_sockets": 0,
            "unassigned_ac_sockets": 0,
            "unassigned_dc_sockets": 0,
            "unassigned_conflicting_sockets": 0,
            "unassigned_unknown_sockets": 0,
            "unassigned_total_power_kw": 0.0,
        }

    conflicts = detect_socket_conflicts(enriched_df)
    status_series = enriched_df.get("geographic_match_status", pd.Series("unmatched", index=enriched_df.index))
    unassigned_df = enriched_df[status_series != "matched"]

    m = _compute_group_infrastructure_metrics(
        unassigned_df,
        global_power_conflicts=conflicts["power"],
        global_type_conflicts=conflicts["type"],
    )

    unmatched_stns = 0
    ambiguous_stns = 0
    if not unassigned_df.empty and "station_id" in unassigned_df.columns:
        valid_stn = unassigned_df.dropna(subset=["station_id"]).drop_duplicates(subset=["station_id"])
        unmatched_stns = int((valid_stn["geographic_match_status"] == "unmatched").sum())
        ambiguous_stns = int((valid_stn["geographic_match_status"] == "ambiguous").sum())

    return {
        "unmatched_stations": unmatched_stns,
        "ambiguous_stations": ambiguous_stns,
        "unassigned_unique_stations": m["unique_stations"],
        "unassigned_unique_sockets": m["unique_sockets"],
        "unassigned_ac_sockets": m["ac_socket_count"],
        "unassigned_dc_sockets": m["dc_socket_count"],
        "unassigned_conflicting_sockets": m["conflicting_type_sockets_count"],
        "unassigned_unknown_sockets": m["unknown_type_sockets_count"],
        "unassigned_total_power_kw": m["total_socket_power_kw"],
    }


def reconcile_regional_and_national(
    enriched_df: pd.DataFrame,
    province_summary: Optional[pd.DataFrame] = None,
) -> Dict[str, Any]:
    """Verifies exact mathematical reconciliation between provincial + unassigned and national KPIs."""
    if province_summary is None:
        province_summary = compute_province_summary(enriched_df, include_all_provinces=False)

    national = compute_kpis(enriched_df) if not enriched_df.empty else {
        "unique_stations": 0,
        "unique_sockets": 0,
        "ac_socket_count": 0,
        "dc_socket_count": 0,
        "conflicting_type_sockets_count": 0,
        "unknown_type_sockets_count": 0,
        "total_socket_power_kw": 0.0,
    }
    unassigned = compute_unassigned_summary(enriched_df)

    nat_stations = int(national.get("unique_stations") or 0)
    nat_sockets = int(national.get("unique_sockets") or 0)
    nat_ac = int(national.get("ac_socket_count") or 0)
    nat_dc = int(national.get("dc_socket_count") or 0)
    nat_conf = int(national.get("conflicting_type_sockets_count") or 0)
    nat_unk = int(national.get("unknown_type_sockets_count") or 0)
    nat_pwr = float(national.get("total_socket_power_kw") or 0.0)

    reg_stations = int(province_summary["unique_stations"].sum()) if not province_summary.empty else 0
    reg_sockets = int(province_summary["unique_sockets"].sum()) if not province_summary.empty else 0
    reg_ac = int(province_summary["ac_socket_count"].sum()) if not province_summary.empty else 0
    reg_dc = int(province_summary["dc_socket_count"].sum()) if not province_summary.empty else 0
    reg_conf = int(province_summary["conflicting_type_sockets_count"].sum()) if not province_summary.empty else 0
    reg_unk = int(province_summary["unknown_type_sockets_count"].sum()) if not province_summary.empty else 0
    reg_pwr = float(province_summary["total_socket_power_kw"].sum()) if not province_summary.empty else 0.0

    cross_province_socket_conflicts = 0
    if not enriched_df.empty and "socket_id" in enriched_df.columns and "province_code" in enriched_df.columns:
        matched_socks = enriched_df[
            (enriched_df.get("geographic_match_status") == "matched")
            & enriched_df["socket_id"].notna()
            & enriched_df["province_code"].notna()
        ]
        if not matched_socks.empty:
            prov_per_sock = matched_socks.groupby("socket_id")["province_code"].nunique()
            cross_province_socket_conflicts = int((prov_per_sock > 1).sum())

    stations_ok = (reg_stations + unassigned["unassigned_unique_stations"]) == nat_stations
    sockets_ok = (reg_sockets + unassigned["unassigned_unique_sockets"]) == nat_sockets
    ac_ok = (reg_ac + unassigned["unassigned_ac_sockets"]) == nat_ac
    dc_ok = (reg_dc + unassigned["unassigned_dc_sockets"]) == nat_dc
    conf_ok = (reg_conf + unassigned["unassigned_conflicting_sockets"]) == nat_conf
    unk_ok = (reg_unk + unassigned["unassigned_unknown_sockets"]) == nat_unk
    category_ok = (nat_ac + nat_dc + nat_conf + nat_unk) == nat_sockets
    power_ok = abs((reg_pwr + unassigned["unassigned_total_power_kw"]) - nat_pwr) <= 0.1

    all_reconciled = (
        stations_ok
        and sockets_ok
        and ac_ok
        and dc_ok
        and conf_ok
        and unk_ok
        and category_ok
        and power_ok
        and cross_province_socket_conflicts == 0
    )

    return {
        "national_stations": nat_stations,
        "regional_stations": reg_stations,
        "unassigned_stations": unassigned["unassigned_unique_stations"],
        "national_sockets": nat_sockets,
        "regional_sockets": reg_sockets,
        "unassigned_sockets": unassigned["unassigned_unique_sockets"],
        "national_power_kw": round(nat_pwr, 2),
        "regional_power_kw": round(reg_pwr, 2),
        "unassigned_power_kw": round(unassigned["unassigned_total_power_kw"], 2),
        "stations_reconciled": stations_ok,
        "sockets_reconciled": sockets_ok,
        "categories_reconciled": ac_ok and dc_ok and conf_ok and unk_ok and category_ok,
        "power_reconciled": power_ok,
        "cross_province_socket_conflicts": cross_province_socket_conflicts,
        "all_reconciled": all_reconciled,
    }
