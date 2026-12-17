"""Offline unit tests for ODMD & EPDK monthly report collectors and atomic updater."""

import json
import shutil
from pathlib import Path

import pytest

from src.market_reports import ReviewRequired
from src.market_reports.epdk_collector import (
    discover_epdk_reports,
    merge_epdk_observations,
    validate_epdk_record,
)
from src.market_reports.odmd_collector import (
    discover_odmd_reports,
    merge_odmd_observations,
)
from src.market_reports.updater import (
    compute_quality_report,
    run_update,
    write_market_demo_bundle,
)


def test_discover_odmd_and_epdk_links_from_html():
    odmd_html = (
        '<a href="wf_docudownload.aspx?primary_id=6210">2026 Aralık Otomobil ve Hafif Ticari Araç Pazar Değerlendirme</a>'
        '<a href="/folders/2/other.pdf">Basın Duyurusu</a>'
    )
    odmd_items = discover_odmd_reports(page_html=odmd_html)
    assert len(odmd_items) == 1
    assert odmd_items[0]["year"] == 2026 and odmd_items[0]["month"] == 12
    assert "primary_id=6210" in odmd_items[0]["source_url"]

    epdk_html = (
        '<a href="/Detay/DownloadDocument?id=abc=" title="Şarj Hizmeti Piyasası Aylık İstatistikleri-Kasım 2026">'
        '<img src="/Content/img/pdf.png"></a>'
        '<a href="/Detay/Other">Alakasız Link</a>'
    )
    epdk_items = discover_epdk_reports(page_html=epdk_html)
    assert len(epdk_items) == 1
    assert epdk_items[0]["period"] == "2026-11"


def test_odmd_merge_deduplicates_and_quarantines_modified_report():
    existing = [{
        "period_start": "2026-11-01",
        "period_end": "2026-11-30",
        "period_type": "monthly",
        "total_car_sales": 100000,
        "bev_sales": 15000,
        "bev_share_reported_pct": 15.0,
        "previous_year_bev_sales": 10000,
        "source_sha256": "aaa",
        "source_url": "https://example.org/nov.pdf",
    }]
    # Exact duplicate -> ignored (0 added, 0 review)
    merged, reviews, added = merge_odmd_observations(existing, [dict(existing[0])])
    assert added == 0 and reviews == [] and len(merged) == 1

    # Altered report for same period -> quarantined, existing preserved
    altered = dict(existing[0], bev_sales=15999, source_sha256="bbb")
    merged, reviews, added = merge_odmd_observations(existing, [altered])
    assert added == 0
    assert len(reviews) == 1
    assert merged[0]["bev_sales"] == 15000
    assert merged[0]["source_sha256"] == "aaa"


def test_epdk_strict_unit_date_and_reconciliation_validation():
    valid = {
        "month": "2026-11",
        "ev_stock": 350000,
        "sockets": 38000,
        "ac": 22000,
        "dc": 16000,
        "power_mw": 2800,
        "energy_mwh": 45000.5,
        "source_report": "2026-11",
        "source_url": "https://epdk.gov.tr/x",
        "source_sha256": "abc123",
        "source_pages": {"ev_stock": 3, "sockets": 5, "ac": 5, "dc": 5, "power_mw": 17, "energy_mwh": 10},
    }
    validate_epdk_record(valid, power_unit="MW", energy_unit="MWh", max_month="2026-12")

    # Reject non-MWh unit (e.g. kWh table)
    with pytest.raises(ReviewRequired, match="MWh"):
        validate_epdk_record(valid, power_unit="MW", energy_unit="kWh", max_month="2026-12")

    # Reject non-MW unit (e.g. kW*)
    with pytest.raises(ReviewRequired, match="MW"):
        validate_epdk_record(valid, power_unit="kW*", energy_unit="MWh", max_month="2026-12")

    # Reject future month
    with pytest.raises(ReviewRequired, match="Gelecek"):
        validate_epdk_record(dict(valid, month="2027-01"), max_month="2026-12")

    # Reject AC + DC != sockets
    with pytest.raises(ReviewRequired, match="AC \\+ DC"):
        validate_epdk_record(dict(valid, ac=20000), max_month="2026-12")


def test_epdk_merge_quarantines_conflicting_month_and_keeps_verified():
    existing = [{
        "month": "2026-10",
        "ev_stock": 300000,
        "sockets": 35000,
        "ac": 20000,
        "dc": 15000,
        "power_mw": 2500,
        "energy_mwh": 40000.0,
        "source_report": "2026-10",
        "source_url": "https://epdk.gov.tr/oct",
        "source_sha256": "hash1",
        "source_pages": {"ev_stock": 3, "sockets": 5, "ac": 5, "dc": 5, "power_mw": 17, "energy_mwh": 10},
    }]
    conflicting = dict(existing[0], sockets=35001, ac=20001, source_sha256="hash2")
    merged, reviews, added = merge_epdk_observations(existing, [conflicting], max_month="2026-12")
    assert added == 0
    assert len(reviews) == 1
    assert merged[0]["sockets"] == 35000


def test_updater_no_network_preserves_four_consistency_differences(tmp_path):
    src_dir = Path(__file__).resolve().parents[1] / "data" / "market_demo"
    for name in ("odmd.json", "epdk.json", "quality.json"):
        shutil.copy2(src_dir / name, tmp_path / name)

    before_odmd = (tmp_path / "odmd.json").read_bytes()
    existing_quality = json.loads((tmp_path / "quality.json").read_text(encoding="utf-8"))
    result = run_update(data_dir=tmp_path, source="all", dry_run=False, no_network=True)
    assert result["updated"] is False
    assert result["odmd_added"] == 0
    assert result["epdk_added"] == 0
    assert result["cross_checks"] >= 17
    assert result["cross_checks"] == existing_quality["cross_checks"]
    for expected in (
        ["2025-06", 25864, 25646],
        ["2025-07", 17204, 17225],
        ["2026-08", 11852, 11878],
        ["2026-10", 14813, 14380],
    ):
        assert expected in result["cross_check_differences"]
    assert (tmp_path / "odmd.json").read_bytes() == before_odmd


def test_atomic_bundle_write_and_rollback(tmp_path, monkeypatch):
    odmd = [{"period_end": "2025-01-31", "period_type": "monthly", "bev_sales": 10}]
    epdk = [{"month": "2025-01", "sockets": 100}]
    quality = compute_quality_report(odmd, epdk, [])
    write_market_demo_bundle(tmp_path, odmd, epdk, quality, [])
    original_odmd = (tmp_path / "odmd.json").read_bytes()

    real_replace = __import__("os").replace
    call_count = {"n": 0}

    def flaky_replace(src, dst):
        call_count["n"] += 1
        if call_count["n"] == 2:
            raise OSError("Simulated disk failure mid-bundle")
        return real_replace(src, dst)

    monkeypatch.setattr("src.market_reports.updater.os.replace", flaky_replace)
    with pytest.raises(OSError, match="Simulated"):
        write_market_demo_bundle(tmp_path, [{"period_end": "2025-02-28", "period_type": "monthly", "bev_sales": 99}], epdk, quality, [])

    # Rollback restored odmd.json cleanly
    assert (tmp_path / "odmd.json").read_bytes() == original_odmd


def test_consistency_check_detects_new_period_difference():
    src_dir = Path(__file__).resolve().parents[1] / "data" / "market_demo"
    odmd = [r for r in json.loads((src_dir / "odmd.json").read_text(encoding="utf-8")) if r["period_end"] <= "2026-11-30"]
    epdk = [r for r in json.loads((src_dir / "epdk.json").read_text(encoding="utf-8")) if r["month"] <= "2026-10"]
    nov_ytd = next(r for r in odmd if r["period_end"].startswith("2026-11") and r["period_type"] == "ytd")
    odmd.extend([
        {
            **nov_ytd,
            "period_start": "2026-12-01",
            "period_end": "2026-12-31",
            "period_type": "monthly",
            "bev_sales": 20000,
        },
        {
            **nov_ytd,
            "period_start": "2026-01-01",
            "period_end": "2026-12-31",
            "period_type": "ytd",
            "bev_sales": int(nov_ytd["bev_sales"]) + 20150,  # +150 discrepancy
        },
    ])
    quality = compute_quality_report(odmd, epdk, [])
    diff_months = [row[0] for row in quality["cross_check_differences"]]
    assert diff_months == ["2025-06", "2025-07", "2026-08", "2026-10", "2026-12"]
    assert quality["cross_check_differences"][-1] == ["2026-12", 20150, 20000]


def test_updater_lifecycle_new_repeat_altered_download_error_and_dashboard_compat(
    tmp_path, monkeypatch, isolated_station_snapshot
):
    from streamlit.testing.v1 import AppTest
    from src.market_demo_page import load_market_demo_data

    src_dir = Path(__file__).resolve().parents[1] / "data" / "market_demo"
    # Slice to deterministic baseline (<= 2026-11 ODMD, <= 2026-10 EPDK) so future months never break this test
    existing_odmd = [r for r in json.loads((src_dir / "odmd.json").read_text(encoding="utf-8")) if r["period_end"] <= "2026-11-30"]
    existing_epdk = [r for r in json.loads((src_dir / "epdk.json").read_text(encoding="utf-8")) if r["month"] <= "2026-10"]
    (tmp_path / "odmd.json").write_text(json.dumps(existing_odmd, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp_path / "epdk.json").write_text(json.dumps(existing_epdk, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.copy2(src_dir / "quality.json", tmp_path / "quality.json")

    nov_m = next(r for r in existing_odmd if r["period_end"].startswith("2026-11") and r["period_type"] == "monthly")
    nov_y = next(r for r in existing_odmd if r["period_end"].startswith("2026-11") and r["period_type"] == "ytd")
    oct_e = next(r for r in existing_epdk if r["month"] == "2026-10")

    new_odmd_obs = [
        {
            **nov_m,
            "period_start": "2026-12-01",
            "period_end": "2026-12-31",
            "period_type": "monthly",
            "total_car_sales": 120000,
            "bev_sales": 18000,
            "bev_share_reported_pct": 15.0,
            "bev_share_calculated_pct": 15.0,
            "source_sha256": "new-odmd-sha",
            "report_title": "2026 Aralık Otomobil ve Hafif Ticari Araç Pazar Değerlendirme",
        },
        {
            **nov_y,
            "period_start": "2026-01-01",
            "period_end": "2026-12-31",
            "period_type": "ytd",
            "total_car_sales": int(nov_y["total_car_sales"]) + 120000,
            "bev_sales": int(nov_y["bev_sales"]) + 18000,
            "source_sha256": "new-odmd-sha",
            "report_title": "2026 Aralık Otomobil ve Hafif Ticari Araç Pazar Değerlendirme",
        },
    ]
    new_epdk_obs = [{
        **oct_e,
        "month": "2026-11",
        "ev_stock": int(oct_e["ev_stock"]) + 12000,
        "sockets": int(oct_e["sockets"]) + 1000,
        "ac": int(oct_e["ac"]) + 600,
        "dc": int(oct_e["dc"]) + 400,
        "power_mw": round(float(oct_e["power_mw"]) + 85.0, 2),
        "energy_mwh": round(float(oct_e["energy_mwh"]) + 1500.0, 2),
        "source_report": "2026-11",
        "source_sha256": "new-epdk-sha",
    }]

    monkeypatch.setattr(
        "src.market_reports.updater.discover_odmd_reports",
        lambda: [{"year": 2026, "month": 12, "title": "2026 Aralık Otomobil ve Hafif Ticari Araç Pazar Değerlendirme", "source_url": "https://www.odmd.org.tr/dec.pdf"}],
    )
    monkeypatch.setattr("src.market_reports.updater.download_odmd_pdf", lambda url: (b"%PDF-1.4", "new-odmd-sha"))
    monkeypatch.setattr("src.market_reports.updater.extract_odmd_observations", lambda b, t, u: new_odmd_obs)

    monkeypatch.setattr(
        "src.market_reports.updater.discover_epdk_reports",
        lambda: [{"period": "2026-11", "title": "Kasım 2026", "source_url": "https://www.epdk.gov.tr/nov"}],
    )
    monkeypatch.setattr("src.market_reports.updater.download_epdk_pdf", lambda url: (b"%PDF-1.4", "new-epdk-sha"))
    monkeypatch.setattr("src.market_reports.updater.extract_epdk_observations", lambda b, p, u: new_epdk_obs)

    # 1. New valid data with scheduler enabled -> added cleanly and scheduled_updates_enabled=True recorded
    monkeypatch.setenv("MARKET_REPORTS_ENABLED", "true")
    res_new = run_update(data_dir=tmp_path, source="all", dry_run=False, no_network=False)
    assert res_new["updated"] is True
    assert res_new["odmd_added"] == 2
    assert res_new["epdk_added"] == 1
    assert res_new["review_count"] == 0
    assert res_new["scheduled_updates_enabled"] is True
    assert res_new["last_update_status"] == "updated"

    # Verify candidate JSONs load cleanly in dashboard loader and AppTest
    odmd_df, epdk_df, quality = load_market_demo_data(tmp_path)
    assert "2026-12" in set(odmd_df["month"])
    assert "2026-11" in set(epdk_df["month"])
    assert quality["scheduled_updates_enabled"] is True
    assert quality["last_update_status"] == "updated"
    assert len(quality["cross_check_differences"]) == 4

    monkeypatch.setattr("src.market_demo_page.MARKET_DEMO_DIR", tmp_path)
    app_path = str(Path(__file__).resolve().parents[1] / "app.py")
    at = AppTest.from_file(app_path, default_timeout=45)
    at.session_state["active_nav_page"] = "Elektrikli Araç Pazarı"
    at.run()
    assert not at.exception
    assert len(at.metric) == 4
    assert len(at.get("plotly_chart")) == 4
    assert any("2026-12" in (m.delta or "") for m in at.metric)
    assert any("Son doğrulanan veri:" in m.value for m in at.markdown)
    assert any("Zamanlayıcı Durumu:" in m.value and "etkindir" in m.value for m in at.markdown)

    # 2. Repeat of same reports -> no-op
    before_bytes = {name: (tmp_path / name).read_bytes() for name in ("odmd.json", "epdk.json", "quality.json")}
    res_repeat = run_update(data_dir=tmp_path, source="all", dry_run=False, no_network=False)
    assert res_repeat["updated"] is False
    assert res_repeat["odmd_added"] == 0 and res_repeat["epdk_added"] == 0
    assert res_repeat["review_written"] is False
    for name, content in before_bytes.items():
        assert (tmp_path / name).read_bytes() == content

    # 3. Download failure on a new month -> review_queue.json persisted, verified data untouched
    monkeypatch.setattr(
        "src.market_reports.updater.discover_epdk_reports",
        lambda: [{"period": "2026-12", "title": "Aralık 2026", "source_url": "https://www.epdk.gov.tr/dec"}],
    )
    monkeypatch.setattr(
        "src.market_reports.updater.download_epdk_pdf",
        lambda url: (_ for _ in ()).throw(OSError("Simulated network timeout")),
    )
    res_err = run_update(data_dir=tmp_path, source="epdk", dry_run=False, no_network=False)
    assert res_err["updated"] is False
    assert res_err["review_count"] == 1
    assert res_err["review_written"] is True
    assert res_err["last_update_status"] == "review_required"
    assert (tmp_path / "review_queue.json").exists()
    queued = json.loads((tmp_path / "review_queue.json").read_text(encoding="utf-8"))
    assert len(queued) == 1 and queued[0]["period"] == "2026-12"
    for name, content in before_bytes.items():
        assert (tmp_path / name).read_bytes() == content

    # Dashboard surfaces the pending review count while keeping scheduler status separate
    at_review = AppTest.from_file(app_path, default_timeout=45)
    at_review.session_state["active_nav_page"] = "Elektrikli Araç Pazarı"
    at_review.run()
    assert not at_review.exception
    assert any("İnceleme bekleyen rapor: 1" in m.value for m in at_review.markdown)


def test_atomic_bundle_rollback_on_third_file_failure(tmp_path, monkeypatch):
    odmd = [{"period_end": "2025-01-31", "period_type": "monthly", "bev_sales": 10}]
    epdk = [{"month": "2025-01", "sockets": 100}]
    quality = compute_quality_report(odmd, epdk, [])
    write_market_demo_bundle(tmp_path, odmd, epdk, quality, [])
    orig = {name: (tmp_path / name).read_bytes() for name in ("odmd.json", "epdk.json", "quality.json")}

    real_replace = __import__("os").replace
    call_count = {"n": 0}

    def fail_on_third(src, dst):
        call_count["n"] += 1
        if call_count["n"] == 3:
            raise OSError("Simulated interruption on quality.json")
        return real_replace(src, dst)

    monkeypatch.setattr("src.market_reports.updater.os.replace", fail_on_third)
    with pytest.raises(OSError, match="quality.json"):
        write_market_demo_bundle(
            tmp_path,
            [{"period_end": "2025-02-28", "period_type": "monthly", "bev_sales": 99}],
            [{"month": "2025-02", "sockets": 200}],
            compute_quality_report([], [], []),
            [],
        )

    for name, content in orig.items():
        assert (tmp_path / name).read_bytes() == content
