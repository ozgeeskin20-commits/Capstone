from datetime import datetime, timezone, timedelta

import pytest

from src import auto_collector
from src.archive import repo_snapshot
from tests.test_repo_snapshot import make_validated_frame, source_manifest
from tests.test_daily_archive import archive_env, make_payload, write_snapshot


@pytest.mark.parametrize("stale,force,exists", [(False, False, True), (True, False, True), (True, True, True), (False, True, False)])
def test_readonly_never_constructs_api_client(tmp_path, monkeypatch, stale, force, exists):
    snapshot = tmp_path / "sockets_latest.csv"
    manifest = tmp_path / "manifest.json"
    monkeypatch.setattr(repo_snapshot, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(repo_snapshot, "MANIFEST_PATH", manifest)
    monkeypatch.delenv("DASHBOARD_ALLOW_LIVE_COLLECTION", raising=False)
    monkeypatch.setenv("EPDK_COLLECTION_ENABLED", "true")
    if exists:
        moment = datetime.now(timezone.utc) - timedelta(hours=40 if stale else 1)
        repo_snapshot.write_snapshot(make_validated_frame(), source_manifest(moment), snapshot, manifest)
    calls = []

    def spy_client(*args, **kwargs):
        calls.append(True)
        raise AssertionError("live request forbidden")

    monkeypatch.setattr(auto_collector, "EPDKApiClient", spy_client)
    result = auto_collector.run_auto_collection(data_dir=tmp_path / "local", force_refresh=force)
    assert calls == []
    assert result.success == exists
    if exists:
        assert result.is_stale == stale


def test_disabled_collection_gate_is_never_overridden(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_ALLOW_LIVE_COLLECTION", "true")
    monkeypatch.setenv("EPDK_COLLECTION_ENABLED", "false")
    monkeypatch.setattr(repo_snapshot, "read_manifest", lambda: None)
    calls = []
    monkeypatch.setattr(auto_collector, "EPDKApiClient", lambda: calls.append(True))
    assert not auto_collector.run_auto_collection(data_dir=tmp_path, force_refresh=True).success
    assert not calls
    import os
    assert os.environ["EPDK_COLLECTION_ENABLED"] == "false"


def test_csv_tampering_is_rejected_before_load(tmp_path):
    snapshot, manifest = tmp_path / "sockets_latest.csv", tmp_path / "manifest.json"
    meta = repo_snapshot.write_snapshot(make_validated_frame(), source_manifest(datetime.now(timezone.utc)), snapshot, manifest)
    snapshot.write_bytes(snapshot.read_bytes().replace(b"180.0", b"190.0"))
    assert repo_snapshot.read_manifest(snapshot, manifest) is None
    meta["storage_path"] = str(snapshot)
    frame, error = auto_collector.load_snapshot_from_manifest(meta, tmp_path)
    assert frame is None
    assert "bütünlük" in error


def test_newer_repository_snapshot_wins_over_older_local(tmp_path, monkeypatch):
    from src.collector.storage import LocalStorageAdapter
    snapshot, manifest = tmp_path / "sockets_latest.csv", tmp_path / "manifest.json"
    now = datetime.now(timezone.utc)
    repo_snapshot.write_snapshot(make_validated_frame(), source_manifest(now), snapshot, manifest)
    monkeypatch.setattr(repo_snapshot, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(repo_snapshot, "MANIFEST_PATH", manifest)
    LocalStorageAdapter(base_dir=tmp_path / "local").update_latest_manifest({
        "status": "success", "snapshot_id": "older", "timestamp_utc": (now - timedelta(days=2)).isoformat(),
    })
    result = auto_collector.run_auto_collection(data_dir=tmp_path / "local", allow_live_collection=False)
    assert result.source == "repository_snapshot"


def test_actual_dashboard_refresh_filters_history_and_new_snapshot(archive_env, monkeypatch):
    """Execute app.py, including interactions; HTTP 200 is not sufficient."""
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from src.archive import daily_archive

    data_dir, _ = archive_env
    # The dashboard has no local raw snapshot; it must use the repository copy.
    monkeypatch.setenv("LOCAL_DATA_DIR", str(data_dir.parent / "empty-local"))
    monkeypatch.delenv("DASHBOARD_ALLOW_LIVE_COLLECTION", raising=False)
    monkeypatch.delenv("EPDK_COLLECTION_ENABLED", raising=False)
    for day, count in [(25, 20), (26, 21)]:
        write_snapshot(data_dir, make_payload(count), f"202611{day}_120000_a")
        daily_archive.build_archive(data_dir, now=datetime(2026, 11, day, 23, tzinfo=timezone.utc))
    calls = []

    def spy_client(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Dashboard cannot collect live data")

    monkeypatch.setattr(auto_collector, "EPDKApiClient", spy_client)
    monkeypatch.setenv("DASHBOARD_DEVELOPER_MODE", "false")
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
    assert not app.exception
    assert len(app.radio) >= 1
    assert app.radio[0].options == [
        "Genel Bakış",
        "Bölgesel Analiz",
        "Operatör Analizi",
        "Rekabet Analizi",
        "Güç ve Teknoloji",
        "İstasyon Özellikleri",
        "Türkiye Haritası",
        "Tarihsel Analiz",
        "Veri Kalitesi",
        "Yatırım Senaryoları",
        "Elektrikli Araç Pazarı",
        "Global Pazar Analizi",
        "Pazar ve Talep Tahmini",
    ]
    assert not any("Yeniden Yükle" in button.label for button in app.button)
    assert len(app.get("plotly_chart")) >= 5
    assert any(metric.label == "Kayıtlı İstasyon Sayısı" and metric.value == "21" for metric in app.metric)
    ac_dc_ctrl = next(ctrl for ctrl in app.get("button_group") if "AC" in ctrl.options)
    ac_dc_ctrl.set_value("AC").run()
    assert not app.exception
    next(button for button in app.button if button.label == "Sıfırla").click().run()
    assert not app.exception
    app.radio[0].set_value("Tarihsel Analiz").run()
    assert not app.exception
    assert any(metric.label == "Yeni görülen istasyon" for metric in app.metric)
    write_snapshot(data_dir, make_payload(22), "20261127_120000_new")
    daily_archive.build_archive(data_dir, now=datetime(2026, 11, 27, 23, tzinfo=timezone.utc))
    app.run()
    assert not app.exception
    assert app.session_state["epdk_manifest"]["snapshot_id"] == "20261127_120000_new"
    app.radio[0].set_value("Yatırım Senaryoları").run()
    assert not app.exception
    assert any(metric.label == "Önerilen ek DC soket" and metric.value == "10" for metric in app.metric)
    app.slider(key="investment_budget").set_value(0).run()
    assert not app.exception
    assert any(metric.label == "Önerilen ek DC soket" and metric.value == "0" for metric in app.metric)
    app.checkbox(key="investment_minimum").check().run()
    assert not app.exception
    assert any("karşılamıyor" in warning.value for warning in app.warning)
    # Other pages retain their original navigation and state after the new page.
    app.radio[0].set_value("Genel Bakış").run()
    assert not app.exception
    assert any(metric.label == "Kayıtlı İstasyon Sayısı" and metric.value == "22" for metric in app.metric)
    for page in app.radio[0].options:
        app.radio[0].set_value(page).run()
        assert not app.exception, page
        assert not app.error, page
    monkeypatch.setenv("DASHBOARD_DEVELOPER_MODE", "true")
    dev_app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
    assert not dev_app.exception
    next(button for button in dev_app.button if button.label == "🔄 Veriyi Yeniden Yükle").click().run()
    assert not dev_app.exception
    assert not calls
