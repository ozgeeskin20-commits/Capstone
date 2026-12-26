"""Atomic, checksum-verified, revision-tracked local snapshot store and resilient HTTP fetcher."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd
import requests

from src.global_data.policies import SourcePolicy, get_source_policy
from src.global_data.schema import ValidationReport, validate_market_macro_frame

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GLOBAL_DATA_DIR = REPO_ROOT / "data" / "global"
RETRYABLE_STATUS_CODES = (429, 500, 502, 503, 504)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    """Writes bytes atomically with post-write integrity verification."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".stage-{target.stem}-", dir=target.parent) as stage_dir:
        tmp = Path(stage_dir) / target.name
        tmp.write_bytes(payload)
        if tmp.read_bytes() != payload:
            raise IOError(f"Staging verification failed for {target}")
        os.replace(tmp, target)


def _atomic_write_json(target: Path, data: Any) -> None:
    encoded = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _atomic_write_bytes(target, encoded)


@dataclass
class SourceState:
    """Persistent operational state and revision history for one registered source."""

    source_id: str
    status: str = "not_yet_ingested"  # ok | unchanged_remote | validation_failed_retained_previous | fetch_failed_retained_previous
    dataset_version: Optional[str] = None
    sha256: Optional[str] = None
    etag: Optional[str] = None
    last_modified: Optional[str] = None
    row_count: int = 0
    latest_published_observation_date: Optional[str] = None
    last_successful_retrieval_utc: Optional[str] = None
    last_attempted_retrieval_utc: Optional[str] = None
    last_published_at_utc: Optional[str] = None
    active_data_file: Optional[str] = None
    error_message: Optional[str] = None
    alert_required: bool = False
    revision_history: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "SourceState":
        return cls(**{k: v for k, v in payload.items() if k in cls.__dataclass_fields__})


def http_get_with_backoff(
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    params: Optional[Dict[str, Any]] = None,
    timeout: float = 20.0,
    max_retries: int = 3,
    backoff_base_seconds: float = 1.0,
    session: Optional[requests.Session] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> requests.Response:
    """Fetches a URL with bounded retries, timeouts, and exponential backoff."""
    sess = session or requests.Session()
    req_headers = {"User-Agent": "Capstone-EV-GlobalData/1.0"}
    if headers:
        req_headers.update(headers)

    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            resp = sess.get(url, headers=req_headers, params=params, timeout=timeout)
            if resp.status_code in RETRYABLE_STATUS_CODES and attempt < max_retries:
                retry_after = resp.headers.get("Retry-After")
                delay = float(retry_after) if (retry_after and retry_after.isdigit()) else backoff_base_seconds * (2 ** attempt)
                sleep_fn(delay)
                continue
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if attempt >= max_retries:
                raise
            sleep_fn(backoff_base_seconds * (2 ** attempt))

    raise RuntimeError(f"Unexpected retry loop termination for {url}: {last_exc}")


def check_remote_release_changed(
    url: str,
    current_state: Optional[SourceState],
    *,
    timeout: float = 10.0,
    session: Optional[requests.Session] = None,
) -> Tuple[bool, Dict[str, Optional[str]]]:
    """Checks remote ETag / Last-Modified headers before downloading full payloads."""
    sess = session or requests.Session()
    req_headers: Dict[str, str] = {"User-Agent": "Capstone-EV-GlobalData/1.0"}
    if current_state and current_state.etag:
        req_headers["If-None-Match"] = current_state.etag
    if current_state and current_state.last_modified:
        req_headers["If-Modified-Since"] = current_state.last_modified

    resp = sess.head(url, headers=req_headers, timeout=timeout, allow_redirects=True)
    if resp.status_code == 304:
        return False, {"etag": current_state.etag if current_state else None, "last_modified": current_state.last_modified if current_state else None}

    remote_etag = resp.headers.get("ETag")
    remote_lm = resp.headers.get("Last-Modified")
    if current_state and current_state.sha256:
        if remote_etag and current_state.etag and remote_etag == current_state.etag:
            return False, {"etag": remote_etag, "last_modified": remote_lm}
        if remote_lm and current_state.last_modified and remote_lm == current_state.last_modified and not remote_etag:
            return False, {"etag": remote_etag, "last_modified": remote_lm}

    return True, {"etag": remote_etag, "last_modified": remote_lm}


class DatasetRegistry:
    """Manages versioned, validated global datasets with automatic fallback on failures."""

    def __init__(self, root_dir: Optional[Path] = None) -> None:
        self.root_dir = Path(root_dir) if root_dir is not None else DEFAULT_GLOBAL_DATA_DIR

    def source_dir(self, source_id: str) -> Path:
        return self.root_dir / source_id

    def get_state(self, source_id: str) -> Optional[SourceState]:
        state_path = self.source_dir(source_id) / "state.json"
        if not state_path.exists():
            return None
        payload = json.loads(state_path.read_text(encoding="utf-8"))
        return SourceState.from_dict(payload)

    def _append_alert(self, alert: Dict[str, Any]) -> None:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        alert_file = self.root_dir / "alerts.jsonl"
        existing = alert_file.read_bytes() if alert_file.exists() else b""
        line = (json.dumps(alert, ensure_ascii=False) + "\n").encode("utf-8")
        _atomic_write_bytes(alert_file, existing + line)

    def load_active_frame(self, source_id: str) -> Optional[pd.DataFrame]:
        """Reads the currently validated CSV snapshot after verifying SHA-256 integrity."""
        state = self.get_state(source_id)
        if state is None or not state.active_data_file or not state.sha256:
            return None
        data_path = self.source_dir(source_id) / state.active_data_file
        if not data_path.exists():
            return None
        raw = data_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != state.sha256:
            raise ValueError(f"Checksum mismatch for active snapshot of '{source_id}'.")
        if data_path.suffix.lower() == ".json":
            return pd.DataFrame(json.loads(raw.decode("utf-8")))
        return pd.read_csv(data_path, dtype={"country_code": str, "geographic_id": str, "observation_period": str})

    def load_active_json(self, source_id: str) -> Optional[Any]:
        """Reads an active JSON payload (e.g., commercial references) with SHA-256 verification."""
        state = self.get_state(source_id)
        if state is None or not state.active_data_file or not state.sha256:
            return None
        data_path = self.source_dir(source_id) / state.active_data_file
        if not data_path.exists():
            return None
        raw = data_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != state.sha256:
            raise ValueError(f"Checksum mismatch for active JSON snapshot of '{source_id}'.")
        return json.loads(raw.decode("utf-8"))

    def save_auxiliary_json(self, source_id: str, filename: str, payload: Any) -> Path:
        """Atomically persists auxiliary metadata (e.g., country_metadata, candidate reviews)."""
        get_source_policy(source_id)
        target = self.source_dir(source_id) / filename
        _atomic_write_json(target, payload)
        return target

    def load_auxiliary_json(self, source_id: str, filename: str) -> Optional[Any]:
        """Loads auxiliary JSON metadata for a source if present."""
        target = self.source_dir(source_id) / filename
        if not target.exists():
            return None
        return json.loads(target.read_text(encoding="utf-8"))

    def commit_validated_frame(
        self,
        source_id: str,
        df: pd.DataFrame,
        *,
        dataset_version: str,
        published_at_utc: Optional[str] = None,
        etag: Optional[str] = None,
        last_modified: Optional[str] = None,
        allow_signed_metrics: Tuple[str, ...] = (),
        now_utc: Optional[datetime] = None,
    ) -> Tuple[SourceState, ValidationReport]:
        """Validates `df` strictly against Family A rules before updating the active dataset.

        Never overwrites an existing valid dataset if validation fails.
        """
        policy: SourcePolicy = get_source_policy(source_id)
        attempt_ts = (now_utc or datetime.now(timezone.utc)).isoformat()
        prior = self.get_state(source_id) or SourceState(source_id=source_id)

        report = validate_market_macro_frame(df, allow_signed_metrics=allow_signed_metrics, now_utc=now_utc)
        if not report.valid:
            return self._record_failure(
                prior=prior,
                status="validation_failed_retained_previous",
                attempt_ts=attempt_ts,
                error_message="; ".join(report.errors),
            ), report

        ordered = df.sort_values(
            [
                "geographic_level",
                "country_code",
                "geographic_id",
                "metric_name",
                "observation_period",
                "vehicle_scope",
                "charging_scope",
                "observation_type",
                "dataset_version",
            ]
        ).reset_index(drop=True)
        csv_bytes = ordered.to_csv(index=False).encode("utf-8")
        new_sha = hashlib.sha256(csv_bytes).hexdigest()

        # Skip overwriting if payload bytes are identical to current active snapshot
        if prior.sha256 == new_sha and prior.active_data_file and (self.source_dir(source_id) / prior.active_data_file).exists():
            prior.status = "unchanged_remote"
            prior.last_attempted_retrieval_utc = attempt_ts
            prior.last_successful_retrieval_utc = attempt_ts
            prior.etag = etag or prior.etag
            prior.last_modified = last_modified or prior.last_modified
            prior.error_message = None
            prior.alert_required = False
            _atomic_write_json(self.source_dir(source_id) / "state.json", prior.to_dict())
            return prior, report

        return self._write_new_revision(
            source_id=source_id,
            policy=policy,
            prior=prior,
            payload_bytes=csv_bytes,
            filename="data.csv",
            new_sha=new_sha,
            row_count=len(ordered),
            latest_obs=report.observation_period_max,
            dataset_version=dataset_version,
            published_at_utc=published_at_utc,
            etag=etag,
            last_modified=last_modified,
            attempt_ts=attempt_ts,
        ), report

    def commit_validated_records_json(
        self,
        source_id: str,
        records: List[Dict[str, Any]],
        *,
        dataset_version: str,
        latest_observation_date: Optional[str],
        validator: Callable[[List[Dict[str, Any]]], List[str]],
        published_at_utc: Optional[str] = None,
        etag: Optional[str] = None,
        last_modified: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[SourceState, List[str]]:
        """Validates non-tabular family snapshots (e.g. Family C Siemens references) before commit."""
        policy = get_source_policy(source_id)
        attempt_ts = (now_utc or datetime.now(timezone.utc)).isoformat()
        prior = self.get_state(source_id) or SourceState(source_id=source_id)

        errors = validator(records)
        if errors:
            state = self._record_failure(
                prior=prior,
                status="validation_failed_retained_previous",
                attempt_ts=attempt_ts,
                error_message="; ".join(errors),
            )
            return state, errors

        payload_bytes = (json.dumps(records, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        new_sha = hashlib.sha256(payload_bytes).hexdigest()

        if prior.sha256 == new_sha and prior.active_data_file and (self.source_dir(source_id) / prior.active_data_file).exists():
            prior.status = "unchanged_remote"
            prior.last_attempted_retrieval_utc = attempt_ts
            prior.last_successful_retrieval_utc = attempt_ts
            prior.error_message = None
            prior.alert_required = False
            _atomic_write_json(self.source_dir(source_id) / "state.json", prior.to_dict())
            return prior, []

        state = self._write_new_revision(
            source_id=source_id,
            policy=policy,
            prior=prior,
            payload_bytes=payload_bytes,
            filename="data.json",
            new_sha=new_sha,
            row_count=len(records),
            latest_obs=latest_observation_date,
            dataset_version=dataset_version,
            published_at_utc=published_at_utc,
            etag=etag,
            last_modified=last_modified,
            attempt_ts=attempt_ts,
        )
        return state, []

    def record_fetch_failure(
        self,
        source_id: str,
        error_message: str,
        *,
        now_utc: Optional[datetime] = None,
    ) -> SourceState:
        """Records a network/API retrieval error while retaining any prior validated snapshot."""
        get_source_policy(source_id)
        attempt_ts = (now_utc or datetime.now(timezone.utc)).isoformat()
        prior = self.get_state(source_id) or SourceState(source_id=source_id)
        return self._record_failure(
            prior=prior,
            status="fetch_failed_retained_previous",
            attempt_ts=attempt_ts,
            error_message=error_message,
        )

    def _record_failure(
        self,
        *,
        prior: SourceState,
        status: str,
        attempt_ts: str,
        error_message: str,
    ) -> SourceState:
        prior.status = status
        prior.last_attempted_retrieval_utc = attempt_ts
        prior.error_message = error_message
        prior.alert_required = True
        _atomic_write_json(self.source_dir(prior.source_id) / "state.json", prior.to_dict())
        self._append_alert(
            {
                "timestamp_utc": attempt_ts,
                "source_id": prior.source_id,
                "status": status,
                "error_message": error_message,
                "retained_dataset_version": prior.dataset_version,
                "retained_sha256": prior.sha256,
            }
        )
        return prior

    def _write_new_revision(
        self,
        *,
        source_id: str,
        policy: SourcePolicy,
        prior: SourceState,
        payload_bytes: bytes,
        filename: str,
        new_sha: str,
        row_count: int,
        latest_obs: Optional[str],
        dataset_version: str,
        published_at_utc: Optional[str],
        etag: Optional[str],
        last_modified: Optional[str],
        attempt_ts: str,
    ) -> SourceState:
        src_dir = self.source_dir(source_id)
        # Archive previous revision payload if upgrading to a new version
        history = list(prior.revision_history)
        if prior.sha256 and prior.dataset_version:
            history.append(
                {
                    "dataset_version": prior.dataset_version,
                    "sha256": prior.sha256,
                    "row_count": prior.row_count,
                    "latest_published_observation_date": prior.latest_published_observation_date,
                    "superseded_at_utc": attempt_ts,
                }
            )

        version_dir = src_dir / "versions" / dataset_version
        _atomic_write_bytes(version_dir / filename, payload_bytes)
        _atomic_write_bytes(src_dir / filename, payload_bytes)

        manifest = {
            "source_id": source_id,
            "dataset_family": policy.dataset_family,
            "dataset_version": dataset_version,
            "sha256": new_sha,
            "size_bytes": len(payload_bytes),
            "row_count": row_count,
            "latest_published_observation_date": latest_obs,
            "retrieved_at_utc": attempt_ts,
            "published_at_utc": published_at_utc,
            "license": policy.license,
            "official_source_url": policy.official_source_url,
        }
        _atomic_write_json(src_dir / "manifest.json", manifest)

        updated = SourceState(
            source_id=source_id,
            status="ok",
            dataset_version=dataset_version,
            sha256=new_sha,
            etag=etag,
            last_modified=last_modified,
            row_count=row_count,
            latest_published_observation_date=latest_obs,
            last_successful_retrieval_utc=attempt_ts,
            last_attempted_retrieval_utc=attempt_ts,
            last_published_at_utc=published_at_utc,
            active_data_file=filename,
            error_message=None,
            alert_required=False,
            revision_history=history,
        )
        _atomic_write_json(src_dir / "state.json", updated.to_dict())
        return updated

    def compute_cache_key(self, source_ids: Optional[List[str]] = None) -> str:
        """Produces a deterministic cache-invalidation key from active snapshot checksums."""
        targets = sorted(source_ids) if source_ids is not None else sorted(
            p.name for p in self.root_dir.iterdir() if p.is_dir()
        ) if self.root_dir.exists() else []
        parts: List[str] = []
        for sid in targets:
            st_obj = self.get_state(sid)
            if st_obj is None:
                parts.append(f"{sid}:none")
            else:
                parts.append(f"{sid}:{st_obj.dataset_version}:{st_obj.sha256}")
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]
