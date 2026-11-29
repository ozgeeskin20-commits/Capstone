"""
Daily Archive Builder.

Derives a small, committable historical record from the raw snapshot that the
collector stores locally. Raw snapshots stay out of version control; only the
compact derived records below are written, so repository growth stays bounded.

Outputs (under data/archive/):
    daily/YYYY-MM-DD.csv.gz   Station-level facts for that day (small, gzipped).
    stations_dim.csv          One row per station ever observed, with first_seen
                              and last_seen. Sorted by station_id so day-to-day
                              diffs stay minimal.
    daily_totals.csv          One row per day, for fast time-series reads.

Reuses the existing loading, schema normalization and validation pipeline so the
archive and the dashboard always agree on how a record is interpreted.

Privacy: the raw payload may carry `sarjIstasyonuIsletmecisi`, which can hold a
natural person's name. That field is never written to the archive. Only the
licensed network operator's title and licence number are kept.

Usage:
    python -m src.archive.daily_archive
"""

import gzip
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import pandas as pd

from src.archive import geography, repo_snapshot
from src.data_loader import load_dataset
from src.validator import validate_charging_dataset
from src.metrics import detect_socket_conflicts

TZ_ISTANBUL = timezone(timedelta(hours=3))

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ARCHIVE_DIR = Path(os.getenv("ARCHIVE_DIR", REPO_ROOT / "data" / "archive"))
DAILY_DIR = ARCHIVE_DIR / "daily"
DIM_PATH = ARCHIVE_DIR / "stations_dim.csv"
TOTALS_PATH = ARCHIVE_DIR / "daily_totals.csv"

# Station attributes that change rarely; kept once in the dimension file.
DIM_COLUMNS = [
    "station_id",
    "station_name",
    "operator_license_no",
    "operator_name",
    "address",
    "latitude",
    "longitude",
    # Carried by the payload and retained verbatim. service_type separates
    # publicly accessible stations from private ones, which belong to different
    # markets; the rest are analysis dimensions the payload already provides.
    "service_type",
    "brand",
    "is_green_station",
    "distribution_company_license_no",
    "distribution_company",
    # Derived, not carried by the payload; see src/archive/geography.py.
    "province",
    "province_source",
    "first_seen",
    "last_seen",
]

# Measures that change day to day; written per day.
FACT_COLUMNS = [
    "station_id",
    "socket_count",
    "ac_socket_count",
    "dc_socket_count",
    "total_power_kw",
    "conflicting_socket_count",
    "unknown_socket_count",
    "excluded_power_socket_count",
    "missing_power_socket_count",
    "operator_license_no",
    "operator_name",
]

# Never written to the archive: may contain a natural person's name (KVKK).
EXCLUDED_FIELDS = ("sarjIstasyonuIsletmecisi",)


def archive_date(now: Optional[datetime] = None) -> str:
    """Returns the archive day label in Europe/Istanbul time."""
    moment = now or datetime.now(timezone.utc)
    return moment.astimezone(TZ_ISTANBUL).strftime("%Y-%m-%d")


def snapshot_time(manifest: Dict[str, Any]) -> datetime:
    """A date label must come from the observation, not a later archive build."""
    value = manifest.get("timestamp_utc") or manifest.get("snapshot_timestamp")
    if not isinstance(value, str):
        raise ValueError("Snapshot collection timestamp is missing.")
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("Snapshot collection timestamp must include a timezone.")
    return moment.astimezone(timezone.utc)


def read_latest_manifest(data_dir: Path) -> Dict[str, Any]:
    """Reads the collector's latest_manifest.json. Raises if missing or unusable."""
    manifest_path = Path(data_dir) / "latest_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(
            f"No collector manifest at {manifest_path}. Run the collector before building the archive."
        )
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    if manifest.get("status") != "success":
        raise ValueError(f"Latest manifest is not a successful snapshot: status={manifest.get('status')}")
    return manifest


def resolve_snapshot_path(manifest: Dict[str, Any], data_dir: Path) -> Path:
    """Resolves the snapshot file the manifest points at."""
    storage_path = manifest.get("storage_path")
    if storage_path:
        candidate = Path(storage_path)
        if candidate.exists():
            return candidate
    filename = manifest.get("filename")
    if filename:
        candidate = Path(data_dir) / filename
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"Snapshot file referenced by manifest not found (filename={filename}).")


def load_validated_frame(snapshot_path: Path) -> pd.DataFrame:
    """Loads a raw snapshot through the project's normal loading and validation pipeline."""
    raw_df, _ = load_dataset(snapshot_path, filename_hint=snapshot_path.name)
    raw_df = raw_df.drop(columns=[c for c in EXCLUDED_FIELDS if c in raw_df.columns], errors="ignore")
    validated_df, _ = validate_charging_dataset(raw_df)
    return validated_df


def archive_sockets(df: pd.DataFrame) -> pd.DataFrame:
    """One deterministic socket entity; never select a conflicting value by row order."""
    columns = ["socket_id", "station_id", "socket_type_normalized", "_power", "_power_conflict"]
    if df.empty or "socket_id" not in df.columns:
        return pd.DataFrame(columns=columns)
    frame = df.dropna(subset=["socket_id", "station_id"]).copy()
    if frame.empty:
        return pd.DataFrame(columns=columns)
    ownership = frame.groupby("socket_id")["station_id"].nunique()
    if (ownership > 1).any():
        raise ValueError("A socket belongs to multiple station IDs; archive not published.")
    conflicts = detect_socket_conflicts(frame)
    for name in ("socket_type_normalized", "power_kw_normalized"):
        if name not in frame:
            frame[name] = pd.NA
    # first() only selects values after ambiguity has been identified below.
    sockets = frame.groupby("socket_id", sort=True).agg(
        station_id=("station_id", "first"),
        socket_type_normalized=("socket_type_normalized", "first"),
        _power=("power_kw_normalized", "first"),
    ).reset_index()
    sockets["station_id"] = sockets["station_id"].astype(str)
    types = sockets["socket_type_normalized"].fillna("Bilinmeyen")
    types = types.where(types.isin(["AC", "DC", "Çelişkili"]), "Bilinmeyen")
    sockets["socket_type_normalized"] = types.mask(sockets["socket_id"].isin(conflicts["type"]), "Çelişkili")
    sockets["_power_conflict"] = sockets["socket_id"].isin(conflicts["power"])
    sockets["_power"] = pd.to_numeric(sockets["_power"], errors="coerce")
    sockets.loc[sockets["_power_conflict"], "_power"] = float("nan")
    return sockets[columns]


def build_station_facts(df: pd.DataFrame) -> pd.DataFrame:
    """
    Aggregates the socket-level frame to one row per station.

    A station with no sockets is preserved with zero counts, matching the
    loader's behaviour of keeping socketless stations.
    """
    if df.empty or "station_id" not in df.columns:
        return pd.DataFrame(columns=FACT_COLUMNS)

    frame = df.dropna(subset=["station_id"]).copy()
    frame["station_id"] = frame["station_id"].astype(str)

    measures = archive_sockets(frame)
    types = measures["socket_type_normalized"]
    measures["_is_ac"] = (types == "AC").astype(int)
    measures["_is_dc"] = (types == "DC").astype(int)
    measures["_is_conflict"] = (types == "Çelişkili").astype(int)
    measures["_is_unknown"] = (types == "Bilinmeyen").astype(int)
    measures["_missing_power"] = (measures["_power"].isna() & ~measures["_power_conflict"].astype(bool)).astype(int)

    grouped = measures.groupby("station_id", dropna=False).agg(
        socket_count=("station_id", "size"),
        ac_socket_count=("_is_ac", "sum"),
        dc_socket_count=("_is_dc", "sum"),
        total_power_kw=("_power", "sum"),
        conflicting_socket_count=("_is_conflict", "sum"),
        unknown_socket_count=("_is_unknown", "sum"),
        excluded_power_socket_count=("_power_conflict", "sum"),
        missing_power_socket_count=("_missing_power", "sum"),
    )

    all_stations = pd.DataFrame({"station_id": frame["station_id"].drop_duplicates()})
    facts = all_stations.merge(grouped, on="station_id", how="left")
    count_columns = [c for c in FACT_COLUMNS if c.endswith("_count")]
    for column in count_columns:
        facts[column] = facts[column].fillna(0).astype(int)
    facts["total_power_kw"] = facts["total_power_kw"].fillna(0.0).round(2)
    attributes = build_station_attributes(df)
    facts = facts.merge(attributes[["station_id", "operator_license_no", "operator_name"]], on="station_id", validate="one_to_one")
    classified = facts[["ac_socket_count", "dc_socket_count", "conflicting_socket_count", "unknown_socket_count"]].sum(axis=1)
    if not classified.equals(facts["socket_count"]):
        raise ValueError("Socket categories do not reconcile.")

    return facts[FACT_COLUMNS].sort_values("station_id").reset_index(drop=True)


def build_station_attributes(df: pd.DataFrame) -> pd.DataFrame:
    """Extracts one row of slowly changing attributes per station."""
    attribute_columns = [c for c in DIM_COLUMNS if c not in ("first_seen", "last_seen")]
    # Province is derived from the payload's attributes rather than read from
    # it, so it takes no part in the conflict check over observed values.
    observed_columns = [c for c in attribute_columns if c not in geography.PROVINCE_COLUMNS]
    if df.empty or "station_id" not in df.columns:
        return pd.DataFrame(columns=attribute_columns)

    frame = df.dropna(subset=["station_id"]).copy()
    frame["station_id"] = frame["station_id"].astype(str)
    for column in observed_columns:
        if column not in frame.columns:
            frame[column] = pd.NA

    if (frame.groupby("station_id")[observed_columns[1:]].nunique(dropna=True) > 1).any().any():
        raise ValueError("Conflicting station attributes; archive not published.")

    # There is at most one known value per attribute after the conflict check;
    # prefer it over a missing value without depending on row order.
    attributes = frame.groupby("station_id", sort=True)[observed_columns[1:]].first().reset_index()
    attributes = geography.add_province(attributes)
    return attributes[attribute_columns].sort_values("station_id").reset_index(drop=True)


def build_power_facts(df: pd.DataFrame, attributes: pd.DataFrame) -> pd.DataFrame:
    """Preserve observed numeric power levels per operator and type for each day.

    No physical unit is asserted. Conflicting/missing powers remain NA; their
    sockets are counted but do not contribute to a numeric power sum.
    """
    sockets = archive_sockets(df)
    keys = ["operator_license_no", "operator_name", "socket_type_normalized", "power_kw"]
    if sockets.empty:
        return pd.DataFrame(columns=keys + ["socket_count"])
    sockets = sockets.merge(attributes[["station_id", "operator_license_no", "operator_name"]], on="station_id", validate="many_to_one")
    sockets = sockets.rename(columns={"_power": "power_kw"})
    return sockets.groupby(keys, dropna=False, sort=True).size().rename("socket_count").reset_index()


def update_dimension(attributes: pd.DataFrame, day: str, dim_path: Optional[Path] = None) -> pd.DataFrame:
    """
    Merges today's station attributes into the dimension file.

    A station seen for the first time gets first_seen = today. Every station seen
    today gets last_seen = today. Stations absent today keep their previous
    last_seen, which is how a delisted station is recognised later.
    """
    dim_path = Path(dim_path) if dim_path is not None else DIM_PATH
    attribute_columns = [c for c in DIM_COLUMNS if c not in ("first_seen", "last_seen")]
    today = attributes.copy()
    today["station_id"] = today["station_id"].astype(str)

    if dim_path.exists():
        existing = pd.read_csv(dim_path, dtype={"station_id": str})
    else:
        existing = pd.DataFrame(columns=DIM_COLUMNS)

    if not existing.empty and existing["last_seen"].dropna().max() > day:
        raise ValueError("Backdated archive would regress last_seen; rebuild history in date order.")

    merged = existing.set_index("station_id") if not existing.empty else pd.DataFrame(columns=DIM_COLUMNS[1:])
    if not merged.empty:
        merged.index = merged.index.astype(str)

    today_indexed = today.set_index("station_id")

    rows = []
    for station_id, attrs in today_indexed.iterrows():
        previous = merged.loc[station_id] if station_id in merged.index else None
        first_seen = previous["first_seen"] if previous is not None and pd.notna(previous.get("first_seen")) else day
        row = {"station_id": station_id, "first_seen": first_seen, "last_seen": day}
        for column in attribute_columns:
            if column == "station_id":
                continue
            row[column] = attrs.get(column)
        rows.append(row)

    seen_today = set(today_indexed.index)
    for station_id, previous in merged.iterrows():
        if station_id in seen_today:
            continue
        row = {"station_id": station_id}
        for column in DIM_COLUMNS[1:]:
            row[column] = previous.get(column)
        rows.append(row)

    dimension = pd.DataFrame(rows)
    dimension = dimension.reindex(columns=DIM_COLUMNS)
    return dimension.sort_values("station_id").reset_index(drop=True)


def build_totals_row(facts: pd.DataFrame, day: str, attributes: pd.DataFrame, manifest: Dict[str, Any]) -> Dict[str, Any]:
    """Builds the one-row daily summary used for time-series reads."""
    operator_count = 0
    if "operator_license_no" in attributes.columns:
        operator_count = int(attributes["operator_license_no"].dropna().nunique())
    if operator_count == 0 and "operator_name" in attributes.columns:
        operator_count = int(attributes["operator_name"].dropna().nunique())

    return {
        "date": day,
        "station_count": int(len(facts)),
        "socket_count": int(facts["socket_count"].sum()),
        "ac_socket_count": int(facts["ac_socket_count"].sum()),
        "dc_socket_count": int(facts["dc_socket_count"].sum()),
        "conflicting_socket_count": int(facts["conflicting_socket_count"].sum()),
        "unknown_socket_count": int(facts["unknown_socket_count"].sum()),
        "excluded_power_socket_count": int(facts["excluded_power_socket_count"].sum()),
        "missing_power_socket_count": int(facts["missing_power_socket_count"].sum()),
        "total_power_kw": round(float(facts["total_power_kw"].sum()), 2),
        "operator_count": operator_count,
        "snapshot_id": manifest.get("snapshot_id", ""),
        "snapshot_sha256": manifest.get("sha256_hash", ""),
    }


def update_totals(row: Dict[str, Any], totals_path: Optional[Path] = None) -> pd.DataFrame:
    """Writes or replaces the row for this day, keeping one row per date."""
    totals_path = Path(totals_path) if totals_path is not None else TOTALS_PATH
    if totals_path.exists():
        totals = pd.read_csv(totals_path)
        totals = totals[totals["date"].astype(str) != row["date"]]
        totals = pd.concat([totals, pd.DataFrame([row])], ignore_index=True)
    else:
        totals = pd.DataFrame([row])
    return totals.sort_values("date").reset_index(drop=True)


def write_outputs(
    facts: pd.DataFrame, dimension: pd.DataFrame, totals: pd.DataFrame, day: str,
    power_facts: pd.DataFrame, validated: pd.DataFrame, source_manifest: Dict[str, Any],
) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """Stage the entire bundle before publication; roll back ordinary write errors.

    Individual replacements are atomic, not a filesystem-wide transaction. The
    workflow commits the completed bundle together; readers verify the CSV hash.
    A process/power interruption still requires restoring the last Git commit.
    """
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    daily_path = DAILY_DIR / f"{day}.csv.gz"
    power_path = ARCHIVE_DIR / "power" / f"{day}.csv.gz"
    day_manifest_path = DAILY_DIR / f"{day}.manifest.json"
    with tempfile.TemporaryDirectory(prefix="archive-build-", dir=ARCHIVE_DIR.parent) as staging:
        stage = Path(staging)
        current = repo_snapshot.write_snapshot(
            validated, source_manifest, stage / "current.csv", stage / "current.json"
        )
        # The deployed filename stays stable; the temporary filename must not leak.
        current["filename"] = repo_snapshot.SNAPSHOT_PATH.name
        payloads = {
            daily_path: gzip.compress(facts.to_csv(index=False, lineterminator="\n").encode("utf-8"), mtime=0),
            power_path: gzip.compress(power_facts.to_csv(index=False, lineterminator="\n").encode("utf-8"), mtime=0),
            DIM_PATH: dimension.to_csv(index=False, lineterminator="\n").encode("utf-8"),
            TOTALS_PATH: totals.to_csv(index=False, lineterminator="\n").encode("utf-8"),
            repo_snapshot.SNAPSHOT_PATH: (stage / "current.csv").read_bytes(),
        }
        daily_manifest = {
            "schema_version": 2, "date": day,
            "snapshot_id": source_manifest.get("snapshot_id"),
            "timestamp_utc": snapshot_time(source_manifest).isoformat(),
            "source_sha256": source_manifest.get("sha256_hash"),
            "daily_sha256": hashlib.sha256(payloads[daily_path]).hexdigest(),
            "daily_rows": len(facts),
            "power_sha256": hashlib.sha256(payloads[power_path]).hexdigest(),
            "power_rows": len(power_facts),
            "power_unit_verified": False,
        }
        payloads[day_manifest_path] = (json.dumps(daily_manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        payloads[repo_snapshot.MANIFEST_PATH] = (json.dumps(current, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        staged = {}
        for index, (path, content) in enumerate(payloads.items()):
            temporary = stage / f"output-{index}"
            temporary.write_bytes(content)
            if temporary.read_bytes() != content:
                raise ValueError("Staged archive read-back failed.")
            staged[path] = temporary
        previous = {path: path.read_bytes() if path.exists() else None for path in payloads}
        published = []
        try:
            for path, temporary in staged.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(temporary, path)
                published.append(path)
        except Exception:
            for path in reversed(published):
                original = previous[path]
                if original is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(original)
            raise

    return ({"daily": str(daily_path), "power": str(power_path), "manifest": str(day_manifest_path),
             "dimension": str(DIM_PATH), "totals": str(TOTALS_PATH),
             "current": str(repo_snapshot.SNAPSHOT_PATH)}, current)


def build_archive(
    data_dir: Optional[Path] = None, now: Optional[datetime] = None,
    allow_revision: bool = False,
) -> Dict[str, Any]:
    """Runs one archive build from the collector's latest verified snapshot."""
    if data_dir is None:
        data_dir = Path(os.getenv("LOCAL_DATA_DIR", REPO_ROOT / "_local_data"))

    manifest = read_latest_manifest(data_dir)
    observed_at = snapshot_time(manifest)
    clock = now or datetime.now(timezone.utc)
    if clock.tzinfo is None:
        raise ValueError("Archive clock must include a timezone.")
    if observed_at > clock + timedelta(minutes=5):
        raise ValueError("Snapshot collection timestamp is in the future.")
    day = archive_date(observed_at)
    snapshot_path = resolve_snapshot_path(manifest, data_dir)
    raw = snapshot_path.read_bytes()
    if snapshot_path.name.endswith(".gz"):
        raw = gzip.decompress(raw)
    if not manifest.get("sha256_hash") or hashlib.sha256(raw).hexdigest() != manifest["sha256_hash"]:
        raise ValueError("Raw snapshot checksum mismatch; archive not published.")

    validated = load_validated_frame(snapshot_path)
    facts = build_station_facts(validated)
    attributes = build_station_attributes(validated)

    if facts.empty:
        raise ValueError("Snapshot produced no station rows; archive not written.")

    if TOTALS_PATH.exists():
        existing = pd.read_csv(TOTALS_PATH, dtype={"date": str})
        if not existing.empty:
            if day < existing["date"].max():
                raise ValueError("Backdated archive rejected; rebuild history in date order.")
            same_day = existing[existing["date"] == day]
            if not same_day.empty and not allow_revision:
                previous = same_day.iloc[-1]
                if (previous["snapshot_id"] != manifest.get("snapshot_id")
                        or previous["snapshot_sha256"] != manifest.get("sha256_hash")):
                    raise ValueError("An observation already exists for this day; explicit revision required.")
            baseline = existing[existing["date"] < day].sort_values("date")
            limit = float(os.getenv("MAX_STATION_DROP_FRACTION", "0.10"))
            if not 0 <= limit <= 1:
                raise ValueError("MAX_STATION_DROP_FRACTION must be between 0 and 1.")
            if not baseline.empty:
                previous_count = int(baseline.iloc[-1]["station_count"])
                if previous_count and len(facts) < previous_count * (1 - limit):
                    raise ValueError("Station count drop exceeds quality threshold; previous archive preserved.")

    dimension = update_dimension(attributes, day)
    totals_row = build_totals_row(facts, day, attributes, manifest)
    totals = update_totals(totals_row)
    power_facts = build_power_facts(validated, attributes)
    paths, current = write_outputs(facts, dimension, totals, day, power_facts, validated, manifest)

    new_stations = int((dimension["first_seen"] == day).sum())
    return {
        "status": "success",
        "date": day,
        "snapshot_id": manifest.get("snapshot_id"),
        "stations_in_archive": int(len(dimension)),
        "new_station_ids_today": new_stations,
        "totals": totals_row,
        "current_snapshot": current,
        "paths": paths,
    }


def backfill_province(dim_path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Fills `province` and `province_source` in an existing dimension file.

    A one-off migration for rows written before the column existed. Stations
    still observed daily would acquire a province on the next build anyway;
    this also covers stations that have since left the register and are
    therefore never rebuilt. Only the two province columns are written; every
    other value, including first_seen and last_seen, is preserved.
    """
    dim_path = Path(dim_path) if dim_path is not None else DIM_PATH
    if not dim_path.exists():
        raise FileNotFoundError(f"No dimension file at {dim_path}.")

    dimension = pd.read_csv(dim_path, dtype={"station_id": str})
    before = int(dimension["province"].notna().sum()) if "province" in dimension.columns else 0

    dimension = geography.add_province(dimension.drop(columns=geography.PROVINCE_COLUMNS, errors="ignore"))
    dimension = dimension.reindex(columns=DIM_COLUMNS).sort_values("station_id").reset_index(drop=True)

    temp_path = dim_path.with_suffix(dim_path.suffix + ".tmp")
    dimension.to_csv(temp_path, index=False, encoding="utf-8", lineterminator="\n")
    os.replace(temp_path, dim_path)

    report = geography.coverage(dimension)
    report["already_set"] = before
    report["rows"] = int(len(dimension))
    return report


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-today", action="store_true", help="Only inspect the recorded day; never collect.")
    parser.add_argument("--allow-revision", action="store_true", help="Explicitly replace an observation on the same day.")
    parser.add_argument(
        "--backfill-province",
        action="store_true",
        help="One-off: fill province in the existing dimension file; never collect.",
    )
    args = parser.parse_args()
    if args.check_today:
        print("true" if archive_is_complete(archive_date()) else "false")
        return 0
    if args.backfill_province:
        try:
            report = backfill_province()
        except Exception as error:  # noqa: BLE001 - CLI boundary reports and exits
            print(f"[Archive] Backfill failed: {type(error).__name__}: {error}")
            return 1
        print(f"[Archive] Rows            : {report['rows']}")
        print(f"[Archive] From address    : {report['address']}")
        print(f"[Archive] From nearest    : {report['nearest']}")
        print(f"[Archive] Unresolved      : {report['unresolved']}")
        return 0
    try:
        result = build_archive(allow_revision=args.allow_revision)
    except Exception as error:  # noqa: BLE001 - CLI boundary reports and exits
        print(f"[Archive] Failed: {type(error).__name__}: {error}")
        return 1

    totals = result["totals"]
    print(f"[Archive] Date            : {result['date']}")
    print(f"[Archive] Stations        : {totals['station_count']}")
    print(f"[Archive] Sockets         : {totals['socket_count']}")
    print(f"[Archive] Installed power : {totals['total_power_kw']} kW")
    print(f"[Archive] First seen today: {result['new_station_ids_today']}")
    print(f"[Archive] Daily file      : {result['paths']['daily']}")
    print(f"[Archive] Current snapshot: {result['paths']['current']} "
          f"({result['current_snapshot']['row_count']} rows)")
    return 0


def archive_is_complete(day: str) -> bool:
    """Skip collection only after the day's archive and current CSV verify."""
    from src.archive.history import read_day, read_power_day
    try:
        meta = json.loads((DAILY_DIR / f"{day}.manifest.json").read_text(encoding="utf-8"))
        facts = read_day(day, ARCHIVE_DIR)
        power = read_power_day(day, ARCHIVE_DIR)
        current = repo_snapshot.read_manifest()
        if not current or not current.get("csv_integrity_verified"):
            return False
        totals = pd.read_csv(TOTALS_PATH, dtype={"date": str})
        row = totals[totals["date"] == day]
        return (
            len(row) == 1 and facts.attrs["checksum_verified"]
            and meta.get("snapshot_id") == current.get("snapshot_id") == row.iloc[0]["snapshot_id"]
            and archive_date(snapshot_time(current)) == day
            and len(facts) == int(row.iloc[0]["station_count"])
            and int(facts["socket_count"].sum()) == int(row.iloc[0]["socket_count"]) == int(power["socket_count"].sum())
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


if __name__ == "__main__":
    raise SystemExit(main())
