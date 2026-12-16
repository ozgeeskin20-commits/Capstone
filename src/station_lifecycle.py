"""
Station Lifecycle Analysis.

Answers, for a chosen date range: which stations entered the register, which
left it, and what the entering stations look like in power terms.

This cannot be read from a snapshot. The source publishes only the current
state and carries no commissioning date, so entry and exit are derived from the
dated archive: a station's `first_seen` is the first day it appeared in our
observations, and `last_seen` the most recent day it did.

`first_seen` is an observation date, not a commissioning date, and the archive
begins on its own first day. Every station present on that first day has
`first_seen` equal to it, and those are **not** entries — they are the opening
population. They are reported separately and never counted as additions, so a
range that reaches back to the start of the archive does not report seventeen
thousand stations as newly built.

Power for an entering station is read from the daily facts of the last day in
the range on which that station was observed, so a station that entered and
left inside the range still carries the capacity it had.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from src.market_intelligence import STATION_POWER_TIER_ORDER

REPO_ROOT = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = REPO_ROOT / "data" / "archive"
DAILY_DIR = ARCHIVE_DIR / "daily"
DIM_PATH = ARCHIVE_DIR / "stations_dim.csv"

FACT_COLUMNS = [
    "station_id",
    "socket_count",
    "ac_socket_count",
    "dc_socket_count",
    "total_power_kw",
]

ATTRIBUTE_COLUMNS = [
    "station_id",
    "station_name",
    "operator_name",
    "province",
    "service_type",
    "is_green_station",
    "brand",
    "first_seen",
    "last_seen",
]


def station_power_tier(power_kw: Any) -> str:
    """Buckets a station's summed nameplate power, using the project's station tiers."""
    value = pd.to_numeric(power_kw, errors="coerce")
    if pd.isna(value):
        return "Güç Bilgisi Yok"
    if value <= 22.0:
        return STATION_POWER_TIER_ORDER[0]
    if value < 50.0:
        return STATION_POWER_TIER_ORDER[1]
    if value < 150.0:
        return STATION_POWER_TIER_ORDER[2]
    if value < 500.0:
        return STATION_POWER_TIER_ORDER[3]
    return STATION_POWER_TIER_ORDER[4]


def available_days(daily_dir: Optional[Path] = None) -> List[str]:
    """Returns the archived observation days, oldest first."""
    directory = Path(daily_dir) if daily_dir is not None else DAILY_DIR
    if not directory.exists():
        return []
    return sorted(p.name[:10] for p in directory.glob("*.csv.gz"))


def load_dimension(dim_path: Optional[Path] = None) -> pd.DataFrame:
    """Reads the station dimension, keeping only the columns this module needs."""
    path = Path(dim_path) if dim_path is not None else DIM_PATH
    if not path.exists():
        return pd.DataFrame(columns=ATTRIBUTE_COLUMNS)
    frame = pd.read_csv(path, dtype={"station_id": str})
    for column in ATTRIBUTE_COLUMNS:
        if column not in frame.columns:
            frame[column] = pd.NA
    return frame[ATTRIBUTE_COLUMNS]


def load_day_facts(day: str, daily_dir: Optional[Path] = None) -> pd.DataFrame:
    """Reads one day's station-level facts. Returns an empty frame when absent."""
    directory = Path(daily_dir) if daily_dir is not None else DAILY_DIR
    path = directory / f"{day}.csv.gz"
    if not path.exists():
        return pd.DataFrame(columns=FACT_COLUMNS)
    frame = pd.read_csv(path, dtype={"station_id": str})
    for column in FACT_COLUMNS:
        if column not in frame.columns:
            frame[column] = pd.NA
    return frame[FACT_COLUMNS]


def _facts_as_of(
    station_ids: pd.Series,
    days_in_range: List[str],
    daily_dir: Optional[Path] = None,
) -> pd.DataFrame:
    """
    Returns one row of facts per station, taken from the latest day in the range
    on which that station appears. Walking backwards means a station that left
    during the range still carries the capacity it last had.
    """
    wanted = set(station_ids.astype(str))
    collected: List[pd.DataFrame] = []

    for day in reversed(days_in_range):
        if not wanted:
            break
        facts = load_day_facts(day, daily_dir)
        if facts.empty:
            continue
        hit = facts[facts["station_id"].isin(wanted)].copy()
        if hit.empty:
            continue
        hit["facts_from_day"] = day
        collected.append(hit)
        wanted -= set(hit["station_id"])

    if not collected:
        return pd.DataFrame(columns=FACT_COLUMNS + ["facts_from_day"])
    return pd.concat(collected, ignore_index=True)


def _breakdown(frame: pd.DataFrame, column: str, label: str) -> pd.DataFrame:
    """Counts stations and sums capacity by one attribute, busiest first."""
    if frame.empty or column not in frame.columns:
        return pd.DataFrame(columns=[label, "Istasyon", "Toplam Guc (kW)"])
    grouped = (
        frame.assign(**{column: frame[column].fillna("Bilinmiyor")})
        .groupby(column, dropna=False)
        .agg(Istasyon=("station_id", "nunique"), **{"Toplam Guc (kW)": ("total_power_kw", "sum")})
        .reset_index()
        .rename(columns={column: label})
    )
    grouped["Toplam Guc (kW)"] = grouped["Toplam Guc (kW)"].round(1)
    return grouped.sort_values("Istasyon", ascending=False).reset_index(drop=True)


def compute_period_lifecycle(
    start_date: str,
    end_date: str,
    dim_df: Optional[pd.DataFrame] = None,
    daily_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Computes entries and exits between two archived days, inclusive.

    Returns a dictionary with a `summary` block, the `added` and `removed`
    station frames, and breakdowns of the entering stations by operator,
    province, power tier and service type.
    """
    days = available_days(daily_dir)
    dimension = load_dimension() if dim_df is None else dim_df.copy()

    empty = pd.DataFrame()
    summary: Dict[str, Any] = {
        "start_date": start_date,
        "end_date": end_date,
        "archive_start": days[0] if days else None,
        "archive_end": days[-1] if days else None,
        "observed_days_in_range": 0,
        "baseline_excluded": 0,
        "added_count": 0,
        "removed_count": 0,
        "net_change": 0,
        "added_total_power_kw": 0.0,
        "added_socket_count": 0,
        "added_dc_socket_count": 0,
        "power_min_kw": None,
        "power_max_kw": None,
        "power_mean_kw": None,
        "power_median_kw": None,
        "added_without_power": 0,
    }

    if not days or dimension.empty or start_date > end_date:
        return {
            "summary": summary,
            "added": empty,
            "removed": empty,
            "by_operator": empty,
            "by_province": empty,
            "by_power_tier": empty,
            "by_service_type": empty,
        }

    days_in_range = [d for d in days if start_date <= d <= end_date]
    summary["observed_days_in_range"] = len(days_in_range)
    archive_start = days[0]
    archive_end = days[-1]

    in_range = dimension["first_seen"].between(start_date, end_date, inclusive="both")

    # Stations present on the archive's first day are the opening population,
    # not entries: the register existed before we began observing it.
    baseline_mask = in_range & (dimension["first_seen"] == archive_start)
    summary["baseline_excluded"] = int(baseline_mask.sum())

    added = dimension[in_range & ~baseline_mask].copy()

    # A station still present on the archive's last day has not left.
    removed = dimension[
        dimension["last_seen"].between(start_date, end_date, inclusive="both")
        & (dimension["last_seen"] != archive_end)
    ].copy()

    if not added.empty:
        facts = _facts_as_of(added["station_id"], days_in_range, daily_dir)
        added = added.merge(facts, on="station_id", how="left")
        added["total_power_kw"] = pd.to_numeric(added["total_power_kw"], errors="coerce")
        added["power_tier"] = added["total_power_kw"].apply(station_power_tier)

        powers = added["total_power_kw"].dropna()
        powers = powers[powers > 0]
        summary.update(
            {
                "added_count": int(len(added)),
                "added_total_power_kw": round(float(added["total_power_kw"].sum(skipna=True)), 1),
                "added_socket_count": int(pd.to_numeric(added["socket_count"], errors="coerce").sum(skipna=True)),
                "added_dc_socket_count": int(
                    pd.to_numeric(added["dc_socket_count"], errors="coerce").sum(skipna=True)
                ),
                "added_without_power": int(added["total_power_kw"].isna().sum() + (added["total_power_kw"] == 0).sum()),
            }
        )
        if not powers.empty:
            summary.update(
                {
                    "power_min_kw": round(float(powers.min()), 1),
                    "power_max_kw": round(float(powers.max()), 1),
                    "power_mean_kw": round(float(powers.mean()), 1),
                    "power_median_kw": round(float(powers.median()), 1),
                }
            )

    if not removed.empty:
        removed_facts = _facts_as_of(removed["station_id"], days_in_range, daily_dir)
        removed = removed.merge(removed_facts, on="station_id", how="left")
        removed["total_power_kw"] = pd.to_numeric(removed["total_power_kw"], errors="coerce")

    summary["removed_count"] = int(len(removed))
    summary["net_change"] = summary["added_count"] - summary["removed_count"]

    tier_breakdown = _breakdown(added, "power_tier", "Güç Segmenti")
    if not tier_breakdown.empty:
        order = STATION_POWER_TIER_ORDER + ["Güç Bilgisi Yok"]
        tier_breakdown["__order"] = tier_breakdown["Güç Segmenti"].apply(
            lambda v: order.index(v) if v in order else len(order)
        )
        tier_breakdown = tier_breakdown.sort_values("__order").drop(columns="__order").reset_index(drop=True)

    return {
        "summary": summary,
        "added": added,
        "removed": removed,
        "by_operator": _breakdown(added, "operator_name", "Operatör"),
        "by_province": _breakdown(added, "province", "İl"),
        "by_power_tier": tier_breakdown,
        "by_service_type": _breakdown(added, "service_type", "Hizmet Şekli"),
    }
