"""Read-only historical observations. Absence is not proof of physical closure."""

import gzip
import hashlib
import io
import json
from datetime import date
from pathlib import Path

import pandas as pd

from src.archive import daily_archive


def list_days(archive_dir=None):
    root = Path(archive_dir) if archive_dir is not None else daily_archive.ARCHIVE_DIR
    days = []
    for path in (root / "daily").glob("*.csv.gz"):
        try:
            days.append(date.fromisoformat(path.name[:-7]).isoformat())
        except ValueError:
            continue
    return sorted(days)


def read_day(day, archive_dir=None):
    """Read station facts, verifying new manifests and preserving legacy gaps."""
    day = date.fromisoformat(day).isoformat()
    root = Path(archive_dir) if archive_dir is not None else daily_archive.ARCHIVE_DIR
    path = root / "daily" / f"{day}.csv.gz"
    content = path.read_bytes()  # A missing observation is an error, never zeros.
    meta_path = root / "daily" / f"{day}.manifest.json"
    metadata = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else None
    if metadata and (metadata.get("date") != day or metadata.get("daily_sha256") != hashlib.sha256(content).hexdigest()):
        raise ValueError("Daily archive checksum/date mismatch.")
    frame = pd.read_csv(io.BytesIO(gzip.decompress(content)), dtype={"station_id": str, "operator_license_no": str})
    required = {"station_id", "socket_count", "ac_socket_count", "dc_socket_count", "total_power_kw"}
    if not required.issubset(frame.columns) or frame["station_id"].isna().any() or frame["station_id"].duplicated().any():
        raise ValueError("Daily archive requires unique non-empty station IDs and station measures.")
    if metadata and len(frame) != metadata.get("daily_rows"):
        raise ValueError("Daily archive row count mismatch.")
    for column in [c for c in frame.columns if c.endswith("_count")] + ["total_power_kw"]:
        frame[column] = pd.to_numeric(frame[column], errors="raise")
        if frame[column].isna().any() or (frame[column] < 0).any():
            raise ValueError("Daily archive contains missing or negative measures.")
        if column.endswith("_count") and (frame[column] % 1 != 0).any():
            raise ValueError("Socket counts must be integers.")
    if metadata:
        categories = ["ac_socket_count", "dc_socket_count", "conflicting_socket_count", "unknown_socket_count"]
        if not set(categories).issubset(frame.columns) or not frame[categories].sum(axis=1).equals(frame["socket_count"]):
            raise ValueError("Daily socket categories do not reconcile.")
    # Legacy archives never carried operator history. Do not join today's
    # dimension table and pretend it describes historical ownership.
    for column in ("operator_license_no", "operator_name"):
        if column not in frame:
            frame[column] = pd.NA
    frame.attrs["checksum_verified"] = metadata is not None
    return frame


def compare_days(old_day, new_day, archive_dir=None):
    if date.fromisoformat(old_day) >= date.fromisoformat(new_day):
        raise ValueError("Choose an earlier and a later observation date.")
    before, after = read_day(old_day, archive_dir), read_day(new_day, archive_dir)
    comparison = before.merge(
        after, on="station_id", how="outer", suffixes=("_old", "_new"),
        indicator=True, validate="one_to_one",
    )
    comparison["socket_count_change"] = (
        comparison["socket_count_new"].fillna(0) - comparison["socket_count_old"].fillna(0)
    ).astype(int)
    comparison["observation_status"] = comparison["_merge"].astype(str).map({
        "left_only": "Son gözlemde görünmüyor", "right_only": "Yeni görüldü", "both": "İki gözlemde de var",
    })
    comparison.attrs["old_day"] = old_day
    comparison.attrs["new_day"] = new_day
    comparison.attrs["checksum_verified"] = before.attrs["checksum_verified"] and after.attrs["checksum_verified"]
    return comparison.drop(columns="_merge").sort_values("station_id").reset_index(drop=True)


def daily_series(archive_dir=None):
    """Explicitly represent missing calendar days as NA, including all failures."""
    root = Path(archive_dir) if archive_dir is not None else daily_archive.ARCHIVE_DIR
    path = root / "daily_totals.csv"
    if not path.exists():
        return pd.DataFrame()
    totals = pd.read_csv(path, dtype={"date": str})
    if totals.empty:
        return totals
    if totals["date"].duplicated().any():
        raise ValueError("Daily totals contains duplicate dates.")
    totals["date"] = pd.to_datetime(totals["date"], format="%Y-%m-%d", errors="raise")
    totals = totals.set_index("date").sort_index()
    totals = totals.reindex(pd.date_range(totals.index.min(), totals.index.max(), freq="D", name="date"))
    available = set(list_days(root))
    has_file = totals.index.strftime("%Y-%m-%d").isin(available)
    totals.loc[~has_file, :] = pd.NA
    totals["observation_available"] = has_file & totals["station_count"].notna()
    return totals.reset_index()


def read_power_day(day, archive_dir=None):
    """Historical exact power levels; missing legacy data cannot be reconstructed."""
    day = date.fromisoformat(day).isoformat()
    root = Path(archive_dir) if archive_dir is not None else daily_archive.ARCHIVE_DIR
    manifest = json.loads((root / "daily" / f"{day}.manifest.json").read_text(encoding="utf-8"))
    content = (root / "power" / f"{day}.csv.gz").read_bytes()
    if manifest.get("date") != day or hashlib.sha256(content).hexdigest() != manifest.get("power_sha256"):
        raise ValueError("Historical power archive checksum/date mismatch.")
    frame = pd.read_csv(io.BytesIO(gzip.decompress(content)), dtype={"operator_license_no": str})
    if len(frame) != manifest.get("power_rows"):
        raise ValueError("Historical power row count mismatch.")
    return frame
