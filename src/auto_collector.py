"""
Automatic EPDK Data Acquisition Module.

Provides transparent snapshot management for the dashboard:
- Checks for existing recent snapshots in local storage.
- Falls back to the snapshot committed in the repository before calling the endpoint.
- Serves stale data without requests by default; live local collection is opt-in.
- Prevents duplicate API calls via session-state caching and collector locks.
- Converts timestamps to Europe/Istanbul for user-facing display.

This module bridges the collector subsystem with the Streamlit dashboard,
ensuring the dashboard opens with current data without user interaction.
"""

import json
import os
import io
import hashlib
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Any, Optional, Tuple
from dataclasses import dataclass

from src.collector.api_client import EPDKApiClient
from src.collector.validator import CollectorValidator
from src.collector.storage import LocalStorageAdapter
from src.collector.collector_service import CollectorService
from src.data_loader import load_dataset
from src.archive import repo_snapshot


# Default freshness threshold: 24 hours
DEFAULT_FRESHNESS_HOURS = 24

# Istanbul timezone offset (UTC+3)
try:
    from zoneinfo import ZoneInfo
    TZ_ISTANBUL = ZoneInfo("Europe/Istanbul")
except ImportError:
    TZ_ISTANBUL = timezone(timedelta(hours=3))


@dataclass
class AutoCollectionResult:
    """Result of an automatic data acquisition attempt."""
    success: bool
    source: str  # "cache", "existing_snapshot", "fresh_collection", "error"
    manifest: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    is_stale: bool = False
    collection_report: Optional[Dict[str, Any]] = None


def get_local_data_dir() -> Path:
    """Returns the local data directory path."""
    base_dir = Path(__file__).resolve().parent.parent
    return Path(os.getenv("LOCAL_DATA_DIR", base_dir / "_local_data"))


def parse_manifest_timestamp(manifest: Dict[str, Any]) -> Optional[datetime]:
    """Parses the timestamp_utc field from a manifest into a timezone-aware datetime."""
    ts_str = manifest.get("timestamp_utc") or manifest.get("snapshot_timestamp")
    if not isinstance(ts_str, str) or not ts_str:
        return None
    try:
        # Handle ISO format with or without timezone
        if ts_str.endswith("Z"):
            ts_str = ts_str[:-1] + "+00:00"
        dt = datetime.fromisoformat(ts_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def format_timestamp_istanbul(dt: datetime) -> str:
    """Formats a datetime in Europe/Istanbul timezone for display."""
    istanbul_dt = dt.astimezone(TZ_ISTANBUL)
    return istanbul_dt.strftime("%d.%m.%Y %H:%M:%S")


def is_snapshot_fresh(manifest: Dict[str, Any], max_age_hours: float = DEFAULT_FRESHNESS_HOURS) -> bool:
    """Checks whether a manifest's snapshot is within the freshness threshold."""
    ts = parse_manifest_timestamp(manifest)
    if ts is None:
        return False
    now = datetime.now(timezone.utc)
    age = now - ts
    return timedelta(0) <= age < timedelta(hours=max_age_hours)


def live_collection_allowed() -> bool:
    """Live collection is an explicit local opt-in, never a dashboard default."""
    return (
        os.getenv("DASHBOARD_ALLOW_LIVE_COLLECTION", "false").lower() == "true"
        and os.getenv("EPDK_COLLECTION_ENABLED", "false").lower() == "true"
    )


def load_snapshot_from_manifest(manifest: Dict[str, Any], data_dir: Path) -> Tuple[Optional[Any], Optional[str]]:
    """
    Loads the DataFrame from a manifest's storage_path.
    Returns (df, error_message).
    """
    storage_path = manifest.get("storage_path")
    if not storage_path:
        return None, "Manifest'te storage_path alanı bulunamadı."

    target = Path(storage_path)
    if not target.is_absolute():
        target = data_dir / target

    if not target.exists():
        # Try just the filename in data_dir
        filename = manifest.get("filename")
        if filename:
            target = data_dir / filename
        if not target.exists():
            return None, f"Anlık görüntü dosyası bulunamadı: {target}"

    try:
        if manifest.get("csv_sha256"):
            content = target.read_bytes()
            if hashlib.sha256(content).hexdigest() != manifest["csv_sha256"]:
                return None, "Depo CSV bütünlük doğrulaması başarısız."
            if len(content) != manifest.get("csv_size_bytes", len(content)):
                return None, "Depo CSV boyut doğrulaması başarısız."
            df, mappings = load_dataset(io.BytesIO(content), filename_hint=target.name)
        else:
            df, mappings = load_dataset(target, filename_hint=target.name)
        return df, None
    except Exception as e:
        return None, f"Veri yükleme hatası: {e}"


def _stored_manifest(storage: LocalStorageAdapter) -> Tuple[Optional[Dict[str, Any]], str]:
    """
    Returns the best already-stored snapshot without contacting the endpoint.

    Select the newest dated successful observation, regardless of where it is
    stored. Returns (None, "error") when neither source is available.
    """
    try:
        existing = storage.get_latest_manifest()
    except Exception:
        existing = None
    candidates = []
    if existing and existing.get("status") == "success":
        candidates.append((existing, "existing_snapshot"))
    repo_manifest = repo_snapshot.read_manifest()
    if repo_manifest:
        candidates.append((repo_manifest, "repository_snapshot"))
    if candidates:
        oldest = datetime.min.replace(tzinfo=timezone.utc)
        return max(candidates, key=lambda item: parse_manifest_timestamp(item[0]) or oldest)
    return None, "error"


def run_auto_collection(
    data_dir: Optional[Path] = None,
    freshness_hours: float = DEFAULT_FRESHNESS_HOURS,
    force_refresh: bool = False,
    allow_live_collection: Optional[bool] = None,
) -> AutoCollectionResult:
    """
    Snapshot acquisition pipeline:
    Default: serve the newest stored observation, or report missing data.
    Live local opt-in requires BOTH DASHBOARD_ALLOW_LIVE_COLLECTION=true and
    EPDK_COLLECTION_ENABLED=true. Only then does the legacy live path apply:
    1. Check existing manifest for a fresh snapshot.
    2. Otherwise use the snapshot committed to the repository, if it is fresh.
    3. If neither is fresh (or force_refresh), run a live collection cycle.
    4. Return the result with manifest metadata.

    Step 2 exists because a hosted deployment starts with an empty local data
    directory after every cold start. Without it, each cold start would issue
    its own request to a third-party endpoint the project does not own.

    The caller is responsible for session-state caching to avoid re-runs on Streamlit rerenders.
    """
    if data_dir is None:
        data_dir = get_local_data_dir()

    storage = LocalStorageAdapter(base_dir=data_dir)

    # Hosted/read-only use never reaches an API client, even with stale data,
    # a refresh request, no snapshot, or an explicitly disabled collection gate.
    requested = live_collection_allowed() if allow_live_collection is None else allow_live_collection
    enabled = os.getenv("EPDK_COLLECTION_ENABLED", "false").lower() == "true"
    if not requested or not enabled:
        existing, source = _stored_manifest(storage)
        if existing:
            return AutoCollectionResult(
                success=True, source=source, manifest=existing,
                is_stale=not is_snapshot_fresh(existing, freshness_hours),
            )
        return AutoCollectionResult(
            success=False, source="error",
            error_message="Kayıtlı veri bulunamadı. Günlük veri toplama görevinin tamamlanması bekleniyor.",
        )

    # 1. Check existing manifest
    if not force_refresh:
        try:
            existing_manifest = storage.get_latest_manifest()
        except Exception:
            existing_manifest = None

        if existing_manifest and existing_manifest.get("status") == "success":
            if is_snapshot_fresh(existing_manifest, freshness_hours):
                return AutoCollectionResult(
                    success=True,
                    source="existing_snapshot",
                    manifest=existing_manifest,
                    is_stale=False,
                )
            else:
                # Existing but stale — will try to refresh
                pass

        # 1b. Prefer the snapshot committed to the repository over a live call.
        repo_manifest = repo_snapshot.read_manifest()
        if repo_manifest and is_snapshot_fresh(repo_manifest, freshness_hours):
            return AutoCollectionResult(
                success=True,
                source="repository_snapshot",
                manifest=repo_manifest,
                is_stale=False,
            )

    # 3. Run collection
    try:
        api_client = EPDKApiClient()
        validator = CollectorValidator(
            min_stations_threshold=int(os.getenv("MIN_STATIONS_THRESHOLD", "50"))
        )
        service = CollectorService(
            api_client=api_client,
            validator=validator,
            storage=storage,
        )

        report = service.run_collection()
        status = report.get("status")

        if status == "success":
            # Read the updated manifest
            updated_manifest = storage.get_latest_manifest()
            return AutoCollectionResult(
                success=True,
                source="fresh_collection",
                manifest=updated_manifest or report,
                is_stale=False,
                collection_report=report,
            )
        elif status == "skipped":
            # Another process is collecting — use whatever is already stored
            existing, existing_source = _stored_manifest(storage)
            if existing:
                return AutoCollectionResult(
                    success=True,
                    source=existing_source,
                    manifest=existing,
                    is_stale=not is_snapshot_fresh(existing, freshness_hours),
                    collection_report=report,
                )
            return AutoCollectionResult(
                success=False,
                source="error",
                error_message="Başka bir toplama işlemi devam ediyor ve mevcut veri bulunamadı.",
                collection_report=report,
            )
        else:
            # Collection failed — fall back to whatever is already stored
            existing, existing_source = _stored_manifest(storage)
            if existing:
                return AutoCollectionResult(
                    success=True,
                    source=existing_source,
                    manifest=existing,
                    is_stale=not is_snapshot_fresh(existing, freshness_hours),
                    collection_report=report,
                )
            error_detail = report.get("details", {}).get("error", "Bilinmeyen hata")
            stage = report.get("stage", "bilinmiyor")
            return AutoCollectionResult(
                success=False,
                source="error",
                error_message=f"EPDK veri toplama başarısız ({stage}): {error_detail}",
                collection_report=report,
            )

    except Exception as e:
        # Network/system error — use whatever is already stored
        existing, existing_source = _stored_manifest(storage)
        if existing:
            return AutoCollectionResult(
                success=True,
                source=existing_source,
                manifest=existing,
                is_stale=not is_snapshot_fresh(existing, freshness_hours),
                error_message=f"Bağlantı hatası: {e}",
            )
        return AutoCollectionResult(
            success=False,
            source="error",
            error_message=f"EPDK API bağlantı hatası: {e}",
        )
