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
    "Global Pazar Analizi",
    "Pazar ve Talep Tahmini",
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
    assert len(at.error) == 1
    assert any("Simulated chart conversion failure" in e.value for e in at.error)


def _tiny_valid_png() -> bytes:
    """Returns a tiny 1x1 valid PNG for fast unit tests without invoking Kaleido."""
    from PIL import Image
    import io

    buf = io.BytesIO()
    Image.new("RGB", (400, 200), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def test_state_hash_detects_chart_table_and_notes_changes_with_identical_counts_and_kpis():
    """Hash must change when chart data, table values/order, or notes change even if KPIs & counts stay identical."""
    fig_a = go.Figure(go.Bar(x=["İstanbul", "Ankara"], y=[100, 50]))
    fig_b = go.Figure(go.Bar(x=["İstanbul", "Ankara"], y=[100, 75]))  # Same shape/count, different value
    fig_c = go.Figure(go.Bar(x=["İstanbul", "Ankara"], y=[100, 50]))
    fig_c.update_layout(title="Farklı Başlık")

    df_a = pd.DataFrame([{"il": "İstanbul", "soket": 100}, {"il": "Ankara", "soket": 50}])
    df_reordered = pd.DataFrame([{"il": "Ankara", "soket": 50}, {"il": "İstanbul", "soket": 100}])
    df_changed = pd.DataFrame([{"il": "İstanbul", "soket": 101}, {"il": "Ankara", "soket": 50}])

    base_kwargs = dict(
        page_id="Türkiye Haritası",
        lang="tr",
        data_fingerprint="snap-1",
        scope_filters=[("Aktif Filtreler", "Yok")],
        metrics=[{"label": "Soket", "value": "150", "delta": ""}],
        charts=[{"title": "Harita", "subtitle": "", "figure": fig_a}],
        tables=[{"title": "Özet", "subtitle": "", "df": df_a, "column_labels": {"il": "İl"}}],
        narratives=[{"heading": "Özet", "text": "Metin A"}],
        notes=["Not 1"],
        methodology_notes=["Yöntem 1"],
    )
    h_base = compute_report_state_hash(**base_kwargs)
    # Determinism: identical inputs produce identical hash (no timestamp jitter)
    assert h_base == compute_report_state_hash(**base_kwargs)

    # Chart data or title change with identical KPIs & chart_count == 1
    assert h_base != compute_report_state_hash(**{**base_kwargs, "charts": [{"title": "Harita", "subtitle": "", "figure": fig_b}]})
    assert h_base != compute_report_state_hash(**{**base_kwargs, "charts": [{"title": "Harita", "subtitle": "", "figure": fig_c}]})

    # Table row order or cell value change with identical KPIs & table_count == 1
    assert h_base != compute_report_state_hash(**{**base_kwargs, "tables": [{"title": "Özet", "subtitle": "", "df": df_reordered, "column_labels": {"il": "İl"}}]})
    assert h_base != compute_report_state_hash(**{**base_kwargs, "tables": [{"title": "Özet", "subtitle": "", "df": df_changed, "column_labels": {"il": "İl"}}]})

    # Methodology note or narrative change
    assert h_base != compute_report_state_hash(**{**base_kwargs, "methodology_notes": ["Yöntem 2"]})
    assert h_base != compute_report_state_hash(**{**base_kwargs, "narratives": [{"heading": "Özet", "text": "Metin B"}]})


def test_real_widget_keys_and_no_cross_page_or_inactive_subview_leak():
    """Verifies real dashboard widget keys across pages and ensures stale keys never leak."""
    from src.page_pdf_controls import build_page_pdf_request

    cap = ReportCapture(page_id="test")
    noisy_state = {
        "investment_budget": 12_000_000,
        "investment_minimum": True,
        "reg_prov_select": "İstanbul",
        "reg_prov_compare": ["İstanbul", "Ankara"],
        "reg_rank_metric": "Benzersiz Soket Sayısı",
        "op_intel_select": "ZES",
        "op_intel_compare": ["ZES", "TRUGO"],
        "comp_basis_select": "Güç (kW*)",
        "turkey_map_mode": "81 İl Koroplet Haritası",
        "choropleth_metric_select": "DC Soket Sayısı",
        "map_operator_select": "ESKI_OPERATOR",  # Must NOT appear unless operator metric is selected!
        "station_map_density_toggle": True,      # Must NOT appear in choropleth mode!
        "hist_start_date": "2026-11-25",
        "hist_end_date": "2026-12-19",
        "hist_subview_select": "Operatör Gelişimi",
        "hist_cmp_old": "2026-12-01",            # Inactive subview -> must NOT appear!
        "hist_cmp_new": "2026-12-02",
        "hist_op_old": "2026-11-29",             # Active subview -> MUST appear!
        "hist_op_new": "2026-12-19",
        "lifecycle_start": "2026-11-25",
        "lifecycle_end": "2026-12-19",
    }

    # 1. Investment minimum=True -> Evet (TR) / Yes (EN), no technical key names
    req_inv_tr, _ = build_page_pdf_request(
        active_page="Yatırım Senaryoları", page_title_tr="Yatırım Senaryoları",
        capture=cap, ts_display="19.12.2026", snapshot_meta={"snapshot_id": "s1"},
        global_filter_descriptions=["İl: İstanbul"], session_state=noisy_state, lang="tr",
    )
    inv_tr_dict = dict(req_inv_tr.scope_filters)
    assert inv_tr_dict["Her İle En Az 1 Soket"] == "Evet"
    assert "investment_minimum" not in str(req_inv_tr.scope_filters)
    assert "İl: İstanbul" not in str(req_inv_tr.scope_filters)

    req_inv_en, _ = build_page_pdf_request(
        active_page="Yatırım Senaryoları", page_title_tr="Yatırım Senaryoları",
        capture=cap, ts_display="19.12.2026", snapshot_meta={"snapshot_id": "s1"},
        global_filter_descriptions=["İl: İstanbul"], session_state=noisy_state, lang="en",
    )
    inv_en_dict = dict(req_inv_en.scope_filters)
    assert inv_en_dict["At Least 1 Socket per Province"] == "Yes"

    # 2. Türkiye Haritası choropleth mode: includes choropleth_metric_select, excludes inactive operator & density toggle
    req_map, _ = build_page_pdf_request(
        active_page="Türkiye Haritası", page_title_tr="Türkiye Şarj Altyapısı Haritası",
        capture=cap, ts_display="19.12.2026", snapshot_meta={"snapshot_id": "s1"},
        global_filter_descriptions=[], session_state=noisy_state, lang="tr",
    )
    map_dict = dict(req_map.scope_filters)
    assert map_dict["Harita Görünümü"] == "81 İl Koroplet Haritası"
    assert map_dict["Harita Ölçütü"] == "DC Soket Sayısı"
    assert "ESKI_OPERATOR" not in str(req_map.scope_filters)
    assert "0,20° Izgara Yoğunluk Görünümü" not in map_dict

    # Operator choropleth metric -> includes map_operator_select
    op_map_state = {**noisy_state, "choropleth_metric_select": "Seçili Operatör Varlığı (Soket)"}
    req_map_op, _ = build_page_pdf_request(
        active_page="Türkiye Haritası", page_title_tr="Türkiye Şarj Altyapısı Haritası",
        capture=cap, ts_display="19.12.2026", snapshot_meta={"snapshot_id": "s1"},
        global_filter_descriptions=[], session_state=op_map_state, lang="tr",
    )
    assert dict(req_map_op.scope_filters)["Seçili Operatör"] == "ESKI_OPERATOR"

    # Station location map mode -> includes density toggle, excludes choropleth metric
    stn_map_state = {**noisy_state, "turkey_map_mode": "İstasyon Konum Haritası"}
    req_map_stn, _ = build_page_pdf_request(
        active_page="Türkiye Haritası", page_title_tr="Türkiye Şarj Altyapısı Haritası",
        capture=cap, ts_display="19.12.2026", snapshot_meta={"snapshot_id": "s1"},
        global_filter_descriptions=[], session_state=stn_map_state, lang="tr",
    )
    stn_dict = dict(req_map_stn.scope_filters)
    assert stn_dict["0,20° Izgara Yoğunluk Görünümü"] == "Evet"
    assert "Harita Ölçütü" not in stn_dict

    # 3. Regional, Operator, Competition, Historical real keys
    req_reg, _ = build_page_pdf_request(
        active_page="Bölgesel Analiz", page_title_tr="Bölgesel Altyapı Analizi (81 İl)",
        capture=cap, ts_display="19.12.2026", snapshot_meta={"snapshot_id": "s1"},
        global_filter_descriptions=[], session_state=noisy_state, lang="tr",
    )
    assert "İstanbul, Ankara" in dict(req_reg.scope_filters)["Karşılaştırılan İller"]

    req_op, _ = build_page_pdf_request(
        active_page="Operatör Analizi", page_title_tr="Operatör Performans ve Ayak İzi Analizi",
        capture=cap, ts_display="19.12.2026", snapshot_meta={"snapshot_id": "s1"},
        global_filter_descriptions=[], session_state=noisy_state, lang="tr",
    )
    assert "ZES, TRUGO" in dict(req_op.scope_filters)["Karşılaştırılan Operatörler"]

    req_comp, _ = build_page_pdf_request(
        active_page="Rekabet Analizi", page_title_tr="Piyasa Rekabet ve Yoğunlaşma Yapısı",
        capture=cap, ts_display="19.12.2026", snapshot_meta={"snapshot_id": "s1"},
        global_filter_descriptions=[], session_state=noisy_state, lang="tr",
    )
    assert dict(req_comp.scope_filters)["Hesaplama Bazı"] == "Güç (kW*)"

    req_hist, _ = build_page_pdf_request(
        active_page="Tarihsel Analiz", page_title_tr="Tarihsel Analiz ve Gelişim",
        capture=cap, ts_display="19.12.2026", snapshot_meta={"snapshot_id": "s1"},
        global_filter_descriptions=["İl: İstanbul"], session_state=noisy_state, lang="tr",
    )
    hist_dict = dict(req_hist.scope_filters)
    assert hist_dict["Alt Görünüm"] == "Operatör Gelişimi"
    assert hist_dict["Operatör Karşılaştırma Günleri"] == "2026-11-29 → 2026-12-19"
    assert hist_dict["Dönemsel Giriş / Çıkış Aralığı"] == "2026-11-25 – 2026-12-19"
    assert "2026-12-01" not in str(req_hist.scope_filters)
    assert "İl: İstanbul" not in str(req_hist.scope_filters)


def test_apptest_map_metric_and_mode_change_invalidate_cached_pdf_and_preserve_unchanged(
    isolated_station_snapshot, monkeypatch
):
    """Changing map metric or map mode keeps chart_count == 1 but MUST invalidate cached PDF; unchanged rerun keeps it."""
    monkeypatch.setattr(
        "src.page_pdf_controls.generate_pdf_report",
        lambda req: generate_pdf_report(req, chart_renderer=lambda _f, _t: _tiny_valid_png()),
    )

    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.session_state["active_nav_page"] = "Türkiye Haritası"
    at.run()
    assert not at.exception

    # Prepare PDF with default choropleth metric ("Benzersiz Soket Sayısı")
    next(b for b in at.button if b.key == "pdf_prepare_btn").click().run()
    assert not at.exception
    assert "_ev_pdf_report_cache" in at.session_state
    cached_hash = at.session_state["_ev_pdf_report_cache"]["state_hash"]

    # Unchanged rerun MUST preserve cached PDF
    at.run()
    assert not at.exception
    assert "_ev_pdf_report_cache" in at.session_state
    assert at.session_state["_ev_pdf_report_cache"]["state_hash"] == cached_hash

    # Change choropleth metric (chart_count is STILL 1!) -> stale PDF MUST be invalidated
    at.selectbox(key="choropleth_metric_select").set_value("DC Soket Sayısı").run()
    assert not at.exception
    assert "_ev_pdf_report_cache" not in at.session_state
    assert any(b.key == "pdf_prepare_btn" for b in at.button)

    # Re-prepare and then switch map mode to "İstasyon Konum Haritası" (chart_count is STILL 1!) -> MUST invalidate
    next(b for b in at.button if b.key == "pdf_prepare_btn").click().run()
    assert "_ev_pdf_report_cache" in at.session_state
    at.session_state["turkey_map_mode"] = "İstasyon Konum Haritası"
    at.run()
    assert not at.exception
    assert "_ev_pdf_report_cache" not in at.session_state
    assert any(b.key == "pdf_prepare_btn" for b in at.button)


def test_apptest_investment_minimum_checkbox_reflected_in_pdf(isolated_station_snapshot, monkeypatch):
    """Checking 'Her ile en az 1 soket' (investment_minimum) must appear as Evet in the prepared PDF."""
    captured = []

    def fake_gen(req):
        captured.append(req)
        return generate_pdf_report(req, chart_renderer=lambda _f, _t: _tiny_valid_png())

    monkeypatch.setattr("src.page_pdf_controls.generate_pdf_report", fake_gen)
    at = AppTest.from_file(APP_PATH, default_timeout=45)
    at.session_state["active_nav_page"] = "Yatırım Senaryoları"
    at.session_state["investment_minimum"] = True
    at.run()
    assert not at.exception
    next(b for b in at.button if b.key == "pdf_prepare_btn").click().run()
    assert not at.exception
    assert len(captured) == 1
    assert dict(captured[0].scope_filters)["Her İle En Az 1 Soket"] == "Evet"
    _, text = _extract_pdf_text(at.session_state["_ev_pdf_report_cache"]["pdf_bytes"])
    flat_text = " ".join(text.split())
    assert "Her İle En Az 1 Soket: Evet" in flat_text
    assert "investment_minimum" not in flat_text


def test_kaleido_retry_recovers_fails_closed_and_pdf_metadata(monkeypatch):
    """render_plotly_to_png retries once on transient Kaleido failure, fails closed if retry fails, and PDF has metadata."""
    import src.pdf_report as pdf_mod

    fig = go.Figure(go.Bar(x=["AC", "DC"], y=[10, 20]))
    valid_png = _tiny_valid_png()

    # 1. Transient failure on first attempt -> restart & succeed on second attempt
    attempts = {"export": 0, "restarts": 0}

    def fake_ensure(force_restart: bool = False):
        if force_restart:
            attempts["restarts"] += 1

    def flaky_export(_fig, width, height, scale):
        attempts["export"] += 1
        if attempts["export"] == 1:
            raise RuntimeError("Simulated dead Kaleido browser")
        return valid_png

    monkeypatch.setattr(pdf_mod, "_ensure_kaleido_sync_server", fake_ensure)
    monkeypatch.setattr(pdf_mod, "_export_plotly_png_once", flaky_export)
    png_bytes = pdf_mod.render_plotly_to_png(fig, "Test Chart")
    assert png_bytes.startswith(b"\x89PNG")
    assert attempts["export"] == 2
    assert attempts["restarts"] == 1

    # 2. Persistent failure on both attempts -> fail closed with PdfChartRenderError
    def always_fail(_fig, width, height, scale):
        raise RuntimeError("Persistent Kaleido error")

    monkeypatch.setattr(pdf_mod, "_export_plotly_png_once", always_fail)
    with pytest.raises(PdfChartRenderError):
        pdf_mod.render_plotly_to_png(fig, "Broken Chart")

    # 3. Generated PDF includes standard reader metadata
    cap = ReportCapture(page_id="Genel Bakış")
    cap.record_metric("Toplam İstasyon", "100", None)
    req = PdfReportRequest(
        page_id="Genel Bakış",
        page_title="Genel Bakış",
        lang="tr",
        data_period="26.12.2026",
        scope_filters=[],
        capture=cap,
        generated_at="26.12.2026 16:30",
    )
    pdf_bytes = generate_pdf_report(req, chart_renderer=lambda _f, _t: valid_png)
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        meta = doc.metadata or {}
    assert meta.get("title") == "Genel Bakış"
    assert meta.get("author") == "EV Intelligence"
    assert meta.get("subject") == "26.12.2026"
