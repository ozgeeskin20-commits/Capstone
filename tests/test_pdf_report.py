"""Unit and AppTest verification for per-page structured A4 PDF reports."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import pymupdf
import pytest
from streamlit.testing.v1 import AppTest

from src.pdf_report import (
    PdfChartRenderError,
    PdfReportRequest,
    build_pdf_filename,
    compute_report_state_hash,
    generate_pdf_report,
)
from src.report_recorder import ReportCapture

APP_PATH = str(Path(__file__).resolve().parents[1] / "app.py")

ALL_11_PAGES = [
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
]


def _extract_pdf_text(pdf_bytes: bytes) -> tuple[int, str]:
    assert pdf_bytes.startswith(b"%PDF-")
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        return len(doc), "\n".join(page.get_text() for page in doc)


def test_pdf_generator_turkish_unicode_table_truncation_nan_and_page_numbers():
    fig = go.Figure(go.Bar(x=["İstanbul", "Şanlıurfa", "Çanakkale"], y=[4500, 120, 85]))
    fig.update_layout(title="İl Bazlı Şarj Soketleri")

    # 30-row table with NaN value -> must truncate to 15 rows and keep NaN as em-dash (never 0)
    df = pd.DataFrame([
        {"province": f"İl-{i:02d} (ğüşıöç)", "sockets": i * 10, "energy_mwh": None if i == 1 else float(i) * 12.5}
        for i in range(1, 31)
    ])

    capture = ReportCapture(page_id="Genel Bakış")
    capture.record_metric("Kayıtlı İstasyon Sayısı", "17.396", "Gözlem: 17.12.2026")
    capture.record_metric("Benzersiz Soket Sayısı", "51.123", "AC + DC")
    capture.record_text("markdown", '<div class="chart-heading">İl Dağılımı (Türkçe: ĞÜŞİÖÇ)</div>')
    capture.record_plotly(fig)
    capture.record_text("markdown", '<div class="chart-heading">81 İl Özeti</div>')
    capture.record_dataframe(df, column_config={"province": "İl", "sockets": "Soket", "energy_mwh": "Tüketim (MWh)"})

    req = PdfReportRequest(
        page_id="Genel Bakış",
        page_title="Türkiye Şarj Piyasası",
        lang="tr",
        data_period="EPDK Kayıt Gözlemi: 17.12.2026 04:40 TSİ",
        scope_filters=[("Aktif Filtreler", "İl: İstanbul · Akım Tipi: DC")],
        capture=capture,
        methodology_notes=["Güç birimi doğrulanmamıştır (kW*)."],
        data_fingerprint="snap-123",
    )

    pdf_bytes = generate_pdf_report(req)
    num_pages, full_text = _extract_pdf_text(pdf_bytes)
    assert num_pages >= 1
    assert "Türkiye Şarj Piyasası" in full_text
    assert "İl-01 (ğüşıöç)" in full_text
    assert "İl Dağılımı (Türkçe: ĞÜŞİÖÇ)" in full_text
    assert "İl: İstanbul" in full_text
    assert "ilk 15 / 30" in full_text
    assert "İl-16" not in full_text
    assert "—" in full_text
    assert f"Sayfa 1 / {num_pages}" in full_text
    assert "kW*" in full_text


def test_pdf_generator_english_localization_and_filename():
    capture = ReportCapture(page_id="Elektrikli Araç Pazarı")
    capture.record_metric("Battery Electric Car Sales", "16,332 units", "Month: 2026-11")
    req = PdfReportRequest(
        page_id="Elektrikli Araç Pazarı",
        page_title="Electric Vehicle Market",
        lang="en",
        data_period="Selected range: 2025-01 – 2026-11",
        scope_filters=[("Scope", "National monthly reports (independent of station filters)")],
        capture=capture,
        methodology_notes=["ODMD passenger-car sales and EPDK/TUIK EV stock are separate indicators."],
    )
    pdf_bytes = generate_pdf_report(req)
    num_pages, full_text = _extract_pdf_text(pdf_bytes)
    assert "Electric Vehicle Market" in full_text
    assert "Generated On" in full_text
    assert "Key Indicators" in full_text
    assert f"Page 1 / {num_pages}" in full_text
    assert "ODMD passenger-car sales" in full_text
    assert build_pdf_filename("Elektrikli Araç Pazarı", "en").endswith("_en.pdf")
    assert build_pdf_filename("Genel Bakış", "tr").startswith("ev_intelligence_genel_bakis_")


def test_pdf_generator_fails_closed_on_chart_render_failure():
    fig = go.Figure(go.Bar(x=["A"], y=[1]))
    capture = ReportCapture(page_id="Genel Bakış")
    capture.record_text("markdown", '<div class="chart-heading">Hatalı Grafik</div>')
    capture.record_plotly(fig)
    req = PdfReportRequest(
        page_id="Genel Bakış",
        page_title="Türkiye Şarj Piyasası",
        lang="tr",
        data_period="17.12.2026",
        scope_filters=[],
        capture=capture,
    )

    def broken_renderer(_fig, _title):
        raise RuntimeError("Kaleido browser crashed")

    with pytest.raises(RuntimeError, match="Kaleido browser crashed"):
        generate_pdf_report(req, chart_renderer=broken_renderer)

    def invalid_png_renderer(_fig, _title):
        return b"not-a-png"

    with pytest.raises(PdfChartRenderError, match="Geçersiz PNG"):
        generate_pdf_report(req, chart_renderer=invalid_png_renderer)


def test_state_hash_invalidates_on_filter_language_or_data_change():
    base = dict(
        page_id="Genel Bakış",
        lang="tr",
        data_fingerprint="snap-1",
        scope_filters=[("Aktif Filtreler", "Yok")],
        metrics=[{"label": "İstasyon", "value": "10", "delta": ""}],
        chart_count=2,
        table_count=1,
    )
    h0 = compute_report_state_hash(**base)
    assert h0 != compute_report_state_hash(**{**base, "lang": "en"})
    assert h0 != compute_report_state_hash(**{**base, "data_fingerprint": "snap-2"})
    assert h0 != compute_report_state_hash(**{**base, "scope_filters": [("Aktif Filtreler", "Akım Tipi: DC")]})
    assert h0 != compute_report_state_hash(**{**base, "page_id": "Rekabet Analizi"})


def test_all_11_pages_expose_pdf_button_without_eager_generation(isolated_station_snapshot, monkeypatch):
    calls = []

    def spy_generate(req):
        calls.append(req.page_id)
        return b"%PDF-1.4\n"

    monkeypatch.setattr("src.page_pdf_controls.generate_pdf_report", spy_generate)

    for page in ALL_11_PAGES:
        at = AppTest.from_file(APP_PATH, default_timeout=45)
        at.session_state["active_nav_page"] = page
        at.run()
        assert not at.exception, f"{page} raised exception: {at.exception}"
        pdf_buttons = [b for b in at.button if b.key == "pdf_prepare_btn"]
        assert len(pdf_buttons) == 1, f"{page} missing pdf_prepare_btn"
    # Opening all 11 pages must NEVER trigger eager PDF generation
    assert calls == []


def test_apptest_pdf_prepare_invalidate_on_filter_and_scope_isolation(isolated_station_snapshot, monkeypatch):
    captured_requests = []

    def fake_generate(req):
        captured_requests.append(req)
        # Produce real valid PDF bytes (without needing Kaleido for every chart in fast unit test)
        return generate_pdf_report(req, chart_renderer=lambda _f, _t: _tiny_valid_png())

    monkeypatch.setattr("src.page_pdf_controls.generate_pdf_report", fake_generate)

    # 1. Genel Bakış with DC filter -> prepare PDF -> download ready -> changing filter invalidates stale PDF
    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.session_state["active_nav_page"] = "Genel Bakış"
    at.session_state["filter_current_type"] = "DC"
    at.run()
    assert not at.exception
    next(b for b in at.button if b.key == "pdf_prepare_btn").click().run()
    assert not at.exception
    assert len(captured_requests) == 1
    assert any("DC" in v for _, v in captured_requests[0].scope_filters)
    assert "_ev_pdf_report_cache" in at.session_state

    # Change filter to AC -> stale cached PDF must be invalidated immediately
    at.session_state["filter_current_type"] = "AC"
    at.run()
    assert not at.exception
    assert "_ev_pdf_report_cache" not in at.session_state
    assert any(b.key == "pdf_prepare_btn" for b in at.button)

    # 2. Elektrikli Araç Pazarı MUST ignore active station filters (DC/AC)
    at.session_state["active_nav_page"] = "Elektrikli Araç Pazarı"
    at.run()
    assert not at.exception
    next(b for b in at.button if b.key == "pdf_prepare_btn").click().run()
    assert not at.exception
    ev_req = captured_requests[-1]
    assert ev_req.page_id == "Elektrikli Araç Pazarı"
    filter_text = " ".join(v for _, v in ev_req.scope_filters)
    assert "bağımsızdır" in filter_text
    assert "Akım Tipi" not in filter_text

    # 3. Yatırım Senaryoları MUST ignore station filters and reflect budget assumption
    at.session_state["active_nav_page"] = "Yatırım Senaryoları"
    at.session_state["investment_budget"] = 15_000_000
    at.run()
    assert not at.exception
    next(b for b in at.button if b.key == "pdf_prepare_btn").click().run()
    assert not at.exception
    inv_req = captured_requests[-1]
    assert inv_req.page_id == "Yatırım Senaryoları"
    inv_text = " ".join(v for _, v in inv_req.scope_filters)
    assert "15.000.000 TL" in inv_text
    assert "Akım Tipi" not in inv_text


def test_apptest_chart_error_shows_error_and_never_exposes_broken_pdf(isolated_station_snapshot, monkeypatch):
    def failing_generate(_req):
        raise PdfChartRenderError("Simulated chart conversion failure")

    monkeypatch.setattr("src.page_pdf_controls.generate_pdf_report", failing_generate)
    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.session_state["active_nav_page"] = "Genel Bakış"
    at.run()
    next(b for b in at.button if b.key == "pdf_prepare_btn").click().run()
    assert not at.exception
    assert "_ev_pdf_report_cache" not in at.session_state
    assert any("Simulated chart conversion failure" in e.value for e in at.error)


def _tiny_valid_png() -> bytes:
    """Returns a tiny 1x1 valid PNG for fast unit tests without invoking Kaleido."""
    from PIL import Image
    import io

    buf = io.BytesIO()
    Image.new("RGB", (400, 200), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()
