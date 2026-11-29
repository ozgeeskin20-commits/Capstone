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
