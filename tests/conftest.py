"""The test suite must never contact the live EPDK service."""

from urllib.parse import urlparse

import pytest
import requests


@pytest.fixture(autouse=True)
def forbid_live_epdk(monkeypatch):
    original = requests.Session.request

    def guarded(self, method, url, *args, **kwargs):
        host = urlparse(url).hostname or ""
        if host == "epdk.gov.tr" or host.endswith(".epdk.gov.tr"):
            raise AssertionError("Live EPDK calls are forbidden in tests; provide a mock.")
        return original(self, method, url, *args, **kwargs)

    monkeypatch.setattr(requests.Session, "request", guarded)


@pytest.fixture(autouse=True)
def isolate_repository_snapshots(tmp_path, monkeypatch):
    """A test must not read or overwrite the checkout's real observation."""
    from src.archive import repo_snapshot
    root = tmp_path / "repository-current"
    monkeypatch.setattr(repo_snapshot, "CURRENT_DIR", root)
    monkeypatch.setattr(repo_snapshot, "SNAPSHOT_PATH", root / "sockets_latest.csv")
    monkeypatch.setattr(repo_snapshot, "MANIFEST_PATH", root / "manifest.json")


@pytest.fixture
def isolated_station_snapshot(tmp_path, monkeypatch):
    """Seeds a temporary validated station snapshot so AppTest runs without _local_data or live API."""
    from datetime import datetime, timezone
    import pandas as pd

    from src import auto_collector
    from src.archive import repo_snapshot

    records = []
    for index in range(12):
        station = f"S{index // 2:03d}"
        records.append(
            {
                "station_id": station,
                "station_name": f"Istasyon {station}",
                "operator_name": f"Operator {index % 3}",
                "operator_license_no": f"L{index % 3}",
                "socket_id": f"{station}-{index}",
                "socket_type": "DC" if index % 2 else "AC",
                "socket_sub_type": "CCS2" if index % 2 else "Type 2",
                "power_kw": 180.0 if index % 2 else 22.0,
                "address": "Mahalle / MELIKGAZI / KAYSERI",
                "_is_valid": True,
                "_validation_errors": [],
            }
        )
    frame = pd.DataFrame(records)
    now = datetime.now(timezone.utc)
    manifest = {
        "snapshot_id": "20261217_090000_test",
        "timestamp_utc": now.isoformat(),
        "sha256_hash": "a" * 64,
    }
    repo_snapshot.write_snapshot(frame, manifest, repo_snapshot.SNAPSHOT_PATH, repo_snapshot.MANIFEST_PATH)

    monkeypatch.setenv("LOCAL_DATA_DIR", str(tmp_path / "empty-local"))
    monkeypatch.delenv("DASHBOARD_ALLOW_LIVE_COLLECTION", raising=False)
    monkeypatch.delenv("EPDK_COLLECTION_ENABLED", raising=False)
    monkeypatch.setenv("DASHBOARD_DEVELOPER_MODE", "false")

    def forbidden_client(*args, **kwargs):
        raise AssertionError("Dashboard AppTest must not contact live EPDK API")

    monkeypatch.setattr(auto_collector, "EPDKApiClient", forbidden_client)
    return repo_snapshot.SNAPSHOT_PATH
