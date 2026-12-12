"""
Historical Market Development Analytics Module (S01-04 Section 6).

Built strictly on `src/archive/history.py` and verified daily archives:
- Respects ADR-001: never treats missing collection days as zero and never
  interprets observed net change as physical installations/closures.
- Restricts operator-level historical series and comparisons strictly to
  archived days carrying observed `operator_license_no` / `operator_name`
  (never backfilling legacy archives with current ownership).
- Suppresses unsupported monthly/YoY comparisons until sufficient historical
  coverage exists.
"""

from datetime import date
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

from src.archive import history
from src.regional_analytics import PROVINCE_CODE_TO_NAME, load_stations_dimension, province_name_to_code


def compute_historical_range_summary(
    series: pd.DataFrame,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Slices the daily archive series (preserving missing calendar days as NA) and
    computes period changes, AC/DC shifts, and daily/weekly/monthly/YoY availability.
    """
    empty_meta = {
        "calendar_days": 0,
        "observed_days": 0,
        "missing_days": 0,
        "span_days": 0,
        "first_observed_date": None,
        "last_observed_date": None,
        "station_change": 0,
        "station_pct": None,
        "socket_change": 0,
        "socket_pct": None,
        "ac_change": 0,
        "dc_change": 0,
        "power_change_kw": 0.0,
        "power_pct": None,
        "periods": {},
    }
    if series.empty or "date" not in series.columns:
        return series, empty_meta

    df = series.copy()
    df["date"] = pd.to_datetime(df["date"])
    if start_date:
        df = df[df["date"] >= pd.Timestamp(start_date)]
    if end_date:
        df = df[df["date"] <= pd.Timestamp(end_date)]
    df = df.sort_values("date").reset_index(drop=True)

    if df.empty:
        return df, empty_meta

    avail = df[df.get("observation_available", False).fillna(False)].copy()
    cal_days = len(df)
    obs_days = len(avail)
    miss_days = cal_days - obs_days

    if obs_days < 1:
        empty_meta.update({"calendar_days": cal_days, "missing_days": miss_days})
        return df, empty_meta

    first = avail.iloc[0]
    last = avail.iloc[-1]
    span_days = int((pd.Timestamp(last["date"]) - pd.Timestamp(first["date"])).days)

    def _diff_and_pct(col: str) -> Tuple[float, Optional[float]]:
        v0 = pd.to_numeric(first.get(col), errors="coerce")
        v1 = pd.to_numeric(last.get(col), errors="coerce")
        if pd.isna(v0) or pd.isna(v1):
            return 0.0, None
        d = float(v1 - v0)
        p = round(d / float(v0) * 100.0, 2) if float(v0) > 0 else None
        return d, p

    s_d, s_p = _diff_and_pct("station_count")
    k_d, k_p = _diff_and_pct("socket_count")
    ac_d, _ = _diff_and_pct("ac_socket_count")
    dc_d, _ = _diff_and_pct("dc_socket_count")
    pw_d, pw_p = _diff_and_pct("total_power_kw")

    # Period-horizon availability (Daily >=1d, Weekly >=7d, Monthly >=30d, YoY >=365d)
    last_dt = pd.Timestamp(last["date"])
    periods: Dict[str, Dict[str, Any]] = {}
    for label, min_gap in [("Günlük", 1), ("Haftalık (≥7 Gün)", 7), ("Aylık (≥30 Gün)", 30), ("Yıllık (≥365 Gün)", 365)]:
        reference_date = last_dt - pd.Timedelta(days=min_gap)
        # A missing yesterday cannot turn a multi-day observation difference
        # into a daily change. Longer horizons disclose their actual dates.
        if min_gap == 1:
            candidates = avail[avail["date"] == reference_date]
        else:
            candidates = avail[avail["date"] <= reference_date]
        if candidates.empty:
            periods[label] = {
                "supported": False,
                "reason": (
                    "Önceki takvim gününde gözlem yok"
                    if min_gap == 1 else
                    f"En az {min_gap} gün gerekir (mevcut: {span_days} gün)"
                ),
            }
        else:
            ref = candidates.iloc[-1]
            stn_diff = int(float(last["station_count"]) - float(ref["station_count"]))
            sck_diff = int(float(last["socket_count"]) - float(ref["socket_count"]))
            sck_pct = round(sck_diff / float(ref["socket_count"]) * 100.0, 2) if float(ref["socket_count"]) > 0 else None
            pwr_diff = round(float(last["total_power_kw"]) - float(ref["total_power_kw"]), 2)
            periods[label] = {
                "supported": True,
                "ref_date": pd.Timestamp(ref["date"]).strftime("%Y-%m-%d"),
                "target_date": last_dt.strftime("%Y-%m-%d"),
                "station_diff": stn_diff,
                "socket_diff": sck_diff,
                "socket_pct": sck_pct,
                "power_diff_kw": pwr_diff,
            }

    meta = {
        "calendar_days": cal_days,
        "observed_days": obs_days,
        "missing_days": miss_days,
        "span_days": span_days,
        "first_observed_date": pd.Timestamp(first["date"]).strftime("%Y-%m-%d"),
        "last_observed_date": last_dt.strftime("%Y-%m-%d"),
        "station_change": int(s_d),
        "station_pct": s_p,
        "socket_change": int(k_d),
        "socket_pct": k_p,
        "ac_change": int(ac_d),
        "dc_change": int(dc_d),
        "power_change_kw": round(pw_d, 2),
        "power_pct": pw_p,
        "periods": periods,
    }
    return df, meta


def list_operator_capable_days(archive_dir: Optional[Any] = None) -> List[str]:
    """
    Returns sorted archived dates that actually carry operator identifiers
    (`operator_license_no` / `operator_name`), excluding legacy archives.
    """
    days = history.list_days(archive_dir)
    capable: List[str] = []
    for d in days:
        try:
            df = history.read_day(d, archive_dir)
        except Exception:
            continue
        has_lic = "operator_license_no" in df.columns and df["operator_license_no"].notna().any()
        has_name = "operator_name" in df.columns and df["operator_name"].notna().any()
        if df.attrs.get("checksum_verified") and (has_lic or has_name):
            capable.append(d)
    return capable


def _canonical_hist_op_key(df: pd.DataFrame) -> Tuple[pd.Series, Dict[str, str]]:
    lic = df["operator_license_no"].where(df["operator_license_no"].notna(), None).apply(
        lambda v: None if v is None or str(v).strip() in ("", "None", "nan", "<NA>") else str(v).strip()
    )
    name = df["operator_name"].where(df["operator_name"].notna(), None).apply(
        lambda v: None if v is None or str(v).strip() in ("", "None", "nan", "<NA>") else str(v).strip()
    )
    keys = lic.where(lic.notna(), name.apply(lambda n: f"NAME:{n}" if n else None))
    name_map: Dict[str, str] = {}
    valid = keys.notna()
    if valid.any():
        tmp = pd.DataFrame({"k": keys[valid], "n": name[valid]})
        for k, grp in tmp.groupby("k"):
            c = grp["n"].dropna()
            name_map[str(k)] = str(c.value_counts().index[0]) if not c.empty else str(k)
    return keys, name_map


def compute_operator_historical_growth(
    old_day: str,
    new_day: str,
    archive_dir: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Computes operator socket growth, market-share evolution (pp), rated power change,
    and rank changes between two operator-capable archived dates.
    """
    if date.fromisoformat(old_day) >= date.fromisoformat(new_day):
        return {"supported": False, "reason": "Önceki tarih sonraki tarihten küçük olmalıdır.", "table": pd.DataFrame()}

    before = history.read_day(old_day, archive_dir)
    after = history.read_day(new_day, archive_dir)

    b_ok = before.attrs.get("checksum_verified") and (before["operator_license_no"].notna().any() or before["operator_name"].notna().any())
    a_ok = after.attrs.get("checksum_verified") and (after["operator_license_no"].notna().any() or after["operator_name"].notna().any())
    if not (b_ok and a_ok):
        return {
            "supported": False,
            "reason": "Seçilen tarihlerden en az biri operatör geçmişi içermeyen eski arşiv dönemine ait (eksik geçmiş geriye dönük doldurulmaz).",
            "table": pd.DataFrame(),
        }

    k_b, map_b = _canonical_hist_op_key(before)
    k_a, map_a = _canonical_hist_op_key(after)
    name_map = {**map_b, **map_a}

    b_df = before.assign(_op_key=k_b).dropna(subset=["_op_key"])
    a_df = after.assign(_op_key=k_a).dropna(subset=["_op_key"])

    agg_b = b_df.groupby("_op_key").agg(
        stations_old=("station_id", "nunique"),
        sockets_old=("socket_count", "sum"),
        power_old_kw=("total_power_kw", "sum"),
    )
    agg_a = a_df.groupby("_op_key").agg(
        stations_new=("station_id", "nunique"),
        sockets_new=("socket_count", "sum"),
        power_new_kw=("total_power_kw", "sum"),
    )

    merged = agg_b.join(agg_a, how="outer").fillna(0).reset_index()
    for c in ("stations_old", "sockets_old", "stations_new", "sockets_new"):
        merged[c] = merged[c].astype(int)
    merged["power_old_kw"] = merged["power_old_kw"].round(2)
    merged["power_new_kw"] = merged["power_new_kw"].round(2)

    tot_old = max(1, int(merged["sockets_old"].sum()))
    tot_new = max(1, int(merged["sockets_new"].sum()))
    merged["share_old_pct"] = (merged["sockets_old"] / tot_old * 100.0).round(2)
    merged["share_new_pct"] = (merged["sockets_new"] / tot_new * 100.0).round(2)
    merged["share_change_pp"] = (merged["share_new_pct"] - merged["share_old_pct"]).round(2)

    merged["socket_change"] = merged["sockets_new"] - merged["sockets_old"]
    merged["station_change"] = merged["stations_new"] - merged["stations_old"]
    merged["power_change_kw"] = (merged["power_new_kw"] - merged["power_old_kw"]).round(2)
    merged["socket_pct_change"] = merged.apply(
        lambda r: round(r["socket_change"] / r["sockets_old"] * 100.0, 2) if r["sockets_old"] > 0 else None,
        axis=1,
    )

    # Dense competition ranks (only operators present in respective day get numeric rank)
    merged["rank_old"] = merged["sockets_old"].where(merged["sockets_old"] > 0).rank(ascending=False, method="min")
    merged["rank_new"] = merged["sockets_new"].where(merged["sockets_new"] > 0).rank(ascending=False, method="min")
    merged["rank_change"] = (merged["rank_old"] - merged["rank_new"])  # positive = climbed in rank

    merged["operator_name"] = merged["_op_key"].map(lambda k: name_map.get(str(k), str(k)))
    merged["operator_license_no"] = merged["_op_key"].map(lambda k: str(k) if not str(k).startswith("NAME:") else "Lisans Yok")
    merged = merged.sort_values(by=["sockets_new", "socket_change", "operator_name"], ascending=[False, False, True]).reset_index(drop=True)

    return {
        "supported": True,
        "old_day": old_day,
        "new_day": new_day,
        "total_sockets_old": int(agg_b["sockets_old"].sum()),
        "total_sockets_new": int(agg_a["sockets_new"].sum()),
        "table": merged,
    }


def compute_operator_daily_trend(
    capable_days: List[str],
    top_n: int = 8,
    archive_dir: Optional[Any] = None,
) -> Tuple[pd.DataFrame, List[str]]:
    """
    Builds multi-day operator socket and market-share evolution across operator-capable days.
    Returns `(trend_df, top_operator_names)`.
    """
    if not capable_days:
        return pd.DataFrame(), []

    frames = []
    global_name_map: Dict[str, str] = {}
    for d in capable_days:
        df = history.read_day(d, archive_dir)
        k_s, n_map = _canonical_hist_op_key(df)
        global_name_map.update(n_map)
        sub = df.assign(_op_key=k_s).dropna(subset=["_op_key"])
        day_tot = max(1, int(sub["socket_count"].sum()))
        grp = sub.groupby("_op_key").agg(
            sockets=("socket_count", "sum"),
            stations=("station_id", "nunique"),
        ).reset_index()
        grp["date"] = pd.to_datetime(d)
        grp["share_pct"] = (grp["sockets"] / day_tot * 100.0).round(2)
        frames.append(grp)

    if not frames:
        return pd.DataFrame(), []

    all_df = pd.concat(frames, ignore_index=True)
    all_df["operator_name"] = all_df["_op_key"].map(lambda k: global_name_map.get(str(k), str(k)))

    latest_dt = all_df["date"].max()
    top_ops = (
        all_df[all_df["date"] == latest_dt]
        .sort_values("sockets", ascending=False)
        .head(top_n)["operator_name"]
        .tolist()
    )
    return all_df, top_ops


def compute_province_historical_comparison(
    old_day: str,
    new_day: str,
    dim_df: Optional[pd.DataFrame] = None,
    archive_dir: Optional[Any] = None,
) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """
    Compares province-level observed infrastructure between two archived dates
    by joining station_id with static geographic province assignments (`ADR-003`).
    Never attaches non-geographic current commercial attributes to historical dates.
    """
    before = history.read_day(old_day, archive_dir)
    after = history.read_day(new_day, archive_dir)
    if dim_df is None:
        dim_df = load_stations_dimension()

    dim_geo = dim_df[["station_id", "province"]].dropna(subset=["station_id"]).drop_duplicates(subset=["station_id"]).copy()
    dim_geo["province_code"] = dim_geo["province"].apply(province_name_to_code)
    dim_geo["province_name"] = dim_geo["province_code"].map(PROVINCE_CODE_TO_NAME)
    dim_geo = dim_geo[["station_id", "province_code", "province_name"]]

    b_join = before.merge(dim_geo, on="station_id", how="left")
    a_join = after.merge(dim_geo, on="station_id", how="left")

    unmatched_old = int(b_join["province_code"].isna().sum())
    unmatched_new = int(a_join["province_code"].isna().sum())

    b_grp = b_join.dropna(subset=["province_code"]).groupby(["province_code", "province_name"]).agg(
        stations_old=("station_id", "nunique"),
        sockets_old=("socket_count", "sum"),
        power_old_kw=("total_power_kw", "sum"),
    )
    a_grp = a_join.dropna(subset=["province_code"]).groupby(["province_code", "province_name"]).agg(
        stations_new=("station_id", "nunique"),
        sockets_new=("socket_count", "sum"),
        power_new_kw=("total_power_kw", "sum"),
    )

    comp = b_grp.join(a_grp, how="outer").fillna(0).reset_index()
    for col in ("stations_old", "sockets_old", "stations_new", "sockets_new"):
        comp[col] = comp[col].astype(int)
    comp["power_old_kw"] = comp["power_old_kw"].round(2)
    comp["power_new_kw"] = comp["power_new_kw"].round(2)
    comp["station_net_change"] = comp["stations_new"] - comp["stations_old"]
    comp["socket_net_change"] = comp["sockets_new"] - comp["sockets_old"]
    comp["power_net_change_kw"] = (comp["power_new_kw"] - comp["power_old_kw"]).round(2)
    comp["socket_pct_change"] = comp.apply(
        lambda r: round(r["socket_net_change"] / r["sockets_old"] * 100.0, 2) if r["sockets_old"] > 0 else None,
        axis=1,
    )
    comp = comp.sort_values(by=["socket_net_change", "sockets_new"], ascending=[False, False]).reset_index(drop=True)
    return comp, {"unmatched_old": unmatched_old, "unmatched_new": unmatched_new}
