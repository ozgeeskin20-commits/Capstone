"""Consistent per-page PDF report preparation & download controls for all 11 pages.

Strict scope isolation:
- `Elektrikli Araç Pazarı` and `Yatırım Senaryoları` NEVER receive global station filters.
- `Tarihsel Analiz` uses its own archive date range and subview controls.
- Station-filtered pages reflect active global filters PLUS page-specific selectors.
- Stale PDFs are automatically invalidated whenever page, language, filters,
  scenario inputs, or underlying data change.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import streamlit as st

from src.i18n import get_language, translate
from src.map_views import CHOROPLETH_METRICS
from src.pdf_report import (
    PdfChartRenderError,
    PdfReportError,
    PdfReportRequest,
    build_pdf_filename,
    compute_report_state_hash,
    generate_pdf_report,
)
from src.report_recorder import ReportCapture

PDF_CACHE_KEY = "_ev_pdf_report_cache"
PDF_ERROR_KEY = "_ev_pdf_report_error"

STATION_FILTER_INDEPENDENT_PAGES = {
    "Tarihsel Analiz",
    "Yatırım Senaryoları",
    "Elektrikli Araç Pazarı",
    "Global Pazar Analizi",
    "Pazar ve Talep Tahmini",
}


def _tr(text: str, lang: str) -> str:
    return translate(text, lang=lang) if lang == "en" else text


def _fmt_list(values: Sequence[Any], lang: str, max_items: int = 5) -> str:
    items = [_tr(str(v), lang) for v in values if v is not None and str(v).strip()]
    if not items:
        return ""
    if len(items) <= max_items:
        return ", ".join(items)
    rest = len(items) - max_items
    suffix = f" (+{rest} more)" if lang == "en" else f" (+{rest} diğer)"
    return ", ".join(items[:max_items]) + suffix


def _format_money(val: Any, lang: str) -> str:
    try:
        num = int(round(float(val)))
    except (TypeError, ValueError):
        return str(val)
    if lang == "en":
        return f"{num:,} TRY"
    return f"{num:,}".replace(",", ".") + " TL"


def _build_scope_filters(
    active_page: str,
    lang: str,
    global_filter_descriptions: Sequence[str],
    session_state: Dict[str, Any],
    market_quality: Optional[Dict[str, Any]] = None,
) -> List[Tuple[str, str]]:
    """Collects exact, page-appropriate filter and input summaries."""
    pairs: List[Tuple[str, str]] = []

    if active_page == "Pazar ve Talep Tahmini":
        pairs.append((
            _tr("Kapsam", lang),
            _tr("Doğrulanmış ulusal ve küresel zaman serileri (istasyon filtrelerinden bağımsızdır)", lang),
        ))
        if session_state.get("fc_country"):
            pairs.append((_tr("Ülke / Piyasa", lang), str(session_state["fc_country"])))
        if session_state.get("fc_vehicle_cat"):
            pairs.append((_tr("Araç Kategorisi", lang), _tr(str(session_state["fc_vehicle_cat"]), lang)))
        if session_state.get("fc_series_id"):
            pairs.append((_tr("Tahmin Hedefi", lang), str(session_state["fc_series_id"])))
        if session_state.get("fc_horizon") is not None:
            pairs.append((_tr("Tahmin Ufku", lang), str(session_state["fc_horizon"])))
        return pairs

    if active_page == "Global Pazar Analizi":
        pairs.append((
            _tr("Kapsam", lang),
            _tr("Küresel doğrulanmış EV pazarı ve mekânsal ekonomi verileri (istasyon filtrelerinden bağımsızdır)", lang),
        ))
        if session_state.get("gm_region"):
            pairs.append((_tr("Bölge", lang), _tr(str(session_state["gm_region"]), lang)))
        if session_state.get("gm_metric"):
            pairs.append((_tr("Ölçüt", lang), _tr(str(session_state["gm_metric"]), lang)))
        if session_state.get("gm_vehicle_cat"):
            pairs.append((_tr("Araç Kategorisi", lang), _tr(str(session_state["gm_vehicle_cat"]), lang)))
        if session_state.get("gm_powertrain"):
            pairs.append((_tr("Güç Aktarım Tipi", lang), _tr(str(session_state["gm_powertrain"]), lang)))
        if session_state.get("gm_year"):
            pairs.append((_tr("Gözlem Yılı", lang), str(session_state["gm_year"])))
        if session_state.get("gm_countries"):
            pairs.append((_tr("Karşılaştırılan Ülkeler", lang), _fmt_list(session_state["gm_countries"], lang)))
        if session_state.get("gm_siemens_status") and session_state.get("gm_siemens_status") != "Tümü":
            pairs.append((_tr("Siemens Proje Durumu", lang), _tr(str(session_state["gm_siemens_status"]), lang)))
        if session_state.get("gm_siemens_country") and session_state.get("gm_siemens_country") != "Tümü":
            pairs.append((_tr("Siemens Referans Ülkesi", lang), str(session_state["gm_siemens_country"])))
        return pairs

    if active_page == "Elektrikli Araç Pazarı":
        pairs.append((
            _tr("Kapsam", lang),
            _tr("Ulusal aylık ODMD & EPDK raporları (istasyon filtrelerinden bağımsızdır)", lang),
        ))
        sm = session_state.get("market_demo_start_month")
        em = session_state.get("market_demo_end_month")
        if sm and em:
            pairs.append((_tr("Seçili Ay Aralığı", lang), f"{sm} – {em}"))
        return pairs

    if active_page == "Yatırım Senaryoları":
        pairs.append((
            _tr("Kapsam", lang),
            _tr("5 illik ulusal pilot senaryo (istasyon filtrelerinden bağımsızdır)", lang),
        ))
        budget = session_state.get("investment_budget", 10_000_000)
        pairs.append((_tr("Yatırım Bütçesi (Varsayım)", lang), _format_money(budget, lang)))
        min_one = bool(session_state.get("investment_minimum", False))
        pairs.append((
            _tr("Her İle En Az 1 Soket", lang),
            ("Yes" if min_one else "No") if lang == "en" else ("Evet" if min_one else "Hayır"),
        ))
        custom_parts: List[str] = []
        for code, prov_name in (
            ("34", "İstanbul"), ("06", "Ankara"), ("35", "İzmir"), ("16", "Bursa"), ("38", "Kayseri")
        ):
            t_val = session_state.get(f"investment_target_{code}", 4)
            c_val = session_state.get(f"investment_cost_{code}", 1_000_000)
            if lang == "en":
                custom_parts.append(f"{prov_name}: Target {t_val} sockets, Cost {_format_money(c_val, lang)}")
            else:
                custom_parts.append(f"{prov_name}: Hedef {t_val} soket, Maliyet {_format_money(c_val, lang)}")
        pairs.append((_tr("İl Hedef ve Maliyet Varsayımları", lang), "; ".join(custom_parts)))
        return pairs

    if active_page == "Tarihsel Analiz":
        pairs.append((
            _tr("Kapsam", lang),
            _tr("Tarihsel günlük arşiv serisi (anlık istasyon filtrelerinden bağımsızdır)", lang),
        ))
        s_day = session_state.get("hist_start_date")
        e_day = session_state.get("hist_end_date")
        if s_day and e_day:
            pairs.append((_tr("Tarih Aralığı", lang), f"{s_day} – {e_day}"))
        subview = session_state.get("hist_subview_select") or "Ulusal Eğilim & İstasyon Farkı"
        pairs.append((_tr("Alt Görünüm", lang), _tr(str(subview), lang)))
        # Include ONLY the comparison dates belonging to the currently active subview
        if subview == "Ulusal Eğilim & İstasyon Farkı":
            v_old, v_new = session_state.get("hist_cmp_old"), session_state.get("hist_cmp_new")
            if v_old and v_new:
                pairs.append((_tr("İstasyon Karşılaştırma Günleri", lang), f"{v_old} → {v_new}"))
        elif subview == "Operatör Gelişimi":
            v_old, v_new = session_state.get("hist_op_old"), session_state.get("hist_op_new")
            if v_old and v_new:
                pairs.append((_tr("Operatör Karşılaştırma Günleri", lang), f"{v_old} → {v_new}"))
        else:
            v_old, v_new = session_state.get("hist_prov_old"), session_state.get("hist_prov_new")
            if v_old and v_new:
                pairs.append((_tr("İl Karşılaştırma Günleri", lang), f"{v_old} → {v_new}"))
        lc_start = session_state.get("lifecycle_start")
        lc_end = session_state.get("lifecycle_end")
        if lc_start and lc_end:
            pairs.append((_tr("Dönemsel Giriş / Çıkış Aralığı", lang), f"{lc_start} – {lc_end}"))
        return pairs

    # Station-filtered pages (all other 8 pages)
    if global_filter_descriptions:
        translated_filters = [_tr(f, lang) for f in global_filter_descriptions]
        pairs.append((_tr("Aktif Filtreler", lang), " · ".join(translated_filters)))
    else:
        pairs.append((
            _tr("Aktif Filtreler", lang),
            "None (all registered stations in Türkiye)"
            if lang == "en"
            else "Yok (tüm Türkiye kayıtlı istasyonları)",
        ))

    if active_page == "Bölgesel Analiz":
        if session_state.get("reg_prov_select"):
            pairs.append((_tr("Seçili İl Profili", lang), str(session_state["reg_prov_select"])))
        if session_state.get("reg_prov_compare"):
            pairs.append((_tr("Karşılaştırılan İller", lang), _fmt_list(session_state["reg_prov_compare"], lang)))
        if session_state.get("reg_rank_metric"):
            pairs.append((_tr("Sıralama Ölçütü", lang), _tr(str(session_state["reg_rank_metric"]), lang)))
    elif active_page == "Operatör Analizi":
        if session_state.get("op_intel_select"):
            pairs.append((_tr("Seçili Operatör", lang), str(session_state["op_intel_select"])))
        if session_state.get("op_intel_compare"):
            pairs.append((_tr("Karşılaştırılan Operatörler", lang), _fmt_list(session_state["op_intel_compare"], lang)))
    elif active_page == "Rekabet Analizi":
        if session_state.get("comp_basis_select"):
            pairs.append((_tr("Hesaplama Bazı", lang), _tr(str(session_state["comp_basis_select"]), lang)))
    elif active_page == "İstasyon Özellikleri":
        if session_state.get("station_attr_tab"):
            pairs.append((_tr("Seçili Alt Görünüm", lang), _tr(str(session_state["station_attr_tab"]), lang)))
    elif active_page == "Türkiye Haritası":
        map_mode = session_state.get("turkey_map_mode") or "81 İl Koroplet Haritası"
        pairs.append((_tr("Harita Görünümü", lang), _tr(str(map_mode), lang)))
        if map_mode == "81 İl Koroplet Haritası":
            metric_label = session_state.get("choropleth_metric_select")
            if metric_label:
                pairs.append((_tr("Harita Ölçütü", lang), _tr(str(metric_label), lang)))
            # Include map_operator_select ONLY when the operator-distribution choropleth metric is active
            if CHOROPLETH_METRICS.get(str(metric_label or ""), {}).get("col") == "operator_sockets":
                if session_state.get("map_operator_select"):
                    pairs.append((_tr("Seçili Operatör", lang), str(session_state["map_operator_select"])))
        else:
            show_density = bool(session_state.get("station_map_density_toggle", False))
            pairs.append((
                _tr("0,20° Izgara Yoğunluk Görünümü", lang),
                ("Yes" if show_density else "No") if lang == "en" else ("Evet" if show_density else "Hayır"),
            ))

    return pairs


def _build_data_period_and_notes(
    active_page: str,
    lang: str,
    ts_display: Optional[str],
    snapshot_meta: Dict[str, Any],
    session_state: Dict[str, Any],
    market_quality: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str, List[str]]:
    """Returns (data_period, data_fingerprint, verified_methodology_notes)."""
    snap_id = str(
        snapshot_meta.get("snapshot_id")
        or snapshot_meta.get("csv_sha256")
        or snapshot_meta.get("sha256_hash")
        or "unknown"
    )
    obs_label = ts_display or ("Unknown date" if lang == "en" else "Tarih bilinmiyor")

    if active_page == "Pazar ve Talep Tahmini":
        from src.forecasting.series_catalog import compute_forecast_data_signature

        fc_sig = compute_forecast_data_signature()
        sid = session_state.get("fc_series_id") or "-"
        hor = session_state.get("fc_horizon") or "-"
        if lang == "en":
            period = f"Validated local snapshots · Series: {sid} · Horizon: {hor}"
            notes = [
                "Evaluation: Chronological rolling-origin backtesting (FPP3 tscv) compares identical origins with a multi-step purge gap between selection and holdout targets.",
                "Uncertainty & Short Series: Short series without >=6 purged holdout origins and >=20 observations are labeled Exploratory with prediction intervals suppressed.",
                "Scope Integrity: Historical training uses observed snapshots only (never IEA projections); market sales, stock, infrastructure, and electricity consumption do not represent hourly station occupancy.",
            ]
        else:
            period = f"Doğrulanmış yerel veri anlık görüntüleri · Seri: {sid} · Ufuk: {hor}"
            notes = [
                "Değerlendirme: Kronolojik rolling-origin geriye dönük test (FPP3 tscv), seçim ve holdout hedefleri arasında çok adımlı arındırma boşluğu koruyarak tüm modelleri aynı köklerde karşılaştırır.",
                "Belirsizlik ve Kısa Seriler: En az 6 arındırılmış holdout kaynağı ve 20 gözlem bulunmayan kısa seriler Keşifsel olarak işaretlenir ve tahmin aralıkları bastırılır.",
                "Kapsam Bütünlüğü: Model eğitimi yalnızca gerçekleşmiş gözlemleri kullanır (IEA projeksiyonları hariçtir); satış, park, altyapı ve elektrik tüketimi saatlik istasyon doluluğu değildir.",
            ]
        fingerprint = f"forecast:{fc_sig}:{sid}:{hor}:{session_state.get('fc_country')}:{session_state.get('fc_comp_countries')}"
        return period, fingerprint, notes

    if active_page == "Global Pazar Analizi":
        from src.global_intelligence import compute_global_data_signature

        g_sig = compute_global_data_signature()
        yr = session_state.get("gm_year") or "-"
        if lang == "en":
            period = f"Global validated datasets · Selected year: {yr}"
            notes = [
                "Sources: IEA Global EV Data Explorer, Eurostat, World Bank (WDI), UK DfT (EVCI), Germany BNetzA, France data.gouv.fr (IRVE), and public Siemens announcements.",
                "Scientific comparability: Official Eurostat registers take precedence over IEA for European vehicle stock/registrations without summing overlapping sources; missing values are never zero-filled.",
                "Spatial economics: Derived per-capita and per-GDP indicators require matching observation years and reflect observational relationships only (not causality).",
            ]
        else:
            period = f"Küresel doğrulanmış veri setleri · Seçili yıl: {yr}"
            notes = [
                "Kaynaklar: IEA Global EV Data Explorer, Eurostat, Dünya Bankası (WDI), Birleşik Krallık DfT (EVCI), Almanya BNetzA, Fransa data.gouv.fr (IRVE) ve kamuya açık Siemens duyuruları.",
                "Bilimsel karşılaştırılabilirlik: Avrupa araç parkı ve tescillerinde Eurostat önceliklidir; çakışan kaynaklar toplanmaz ve eksik değerler sıfır ile doldurulmaz.",
                "Mekânsal ekonomi: Kişi başı ve GSYİH oranları eşleşen gözlem yıllarına dayanır ve nedensellik değil gözlemsel ilişki gösterir.",
            ]
        fingerprint = f"global:{g_sig}:{yr}:{session_state.get('gm_metric')}:{session_state.get('gm_vehicle_cat')}:{session_state.get('gm_powertrain')}"
        return period, fingerprint, notes

    if active_page == "Elektrikli Araç Pazarı":
        sm = session_state.get("market_demo_start_month") or "2025-01"
        em = session_state.get("market_demo_end_month") or "2026-11"
        prep = (market_quality or {}).get("prepared_date") or "-"
        epdk_m = (market_quality or {}).get("epdk_months", "-")
        odmd_r = (market_quality or {}).get("odmd_reports", "-")
        if lang == "en":
            period = f"Selected range: {sm} – {em} · Last verified package: {prep}"
            notes = [
                "Sources: Official monthly reports of ODMD (passenger-car sales) and EPDK (commercial charging infrastructure & consumption).",
                "Missing observations: Months without an EPDK report are left blank (never filled with zero or carried forward).",
            ]
        else:
            period = f"Seçili aralık: {sm} – {em} · Son doğrulanan paket: {prep}"
            notes = [
                "Kaynaklar: Resmî ODMD (otomobil satışları) ve EPDK (ticari şarj altyapısı ve tüketimi) aylık istatistik raporları.",
                "Eksik gözlemler: EPDK aylık raporu bulunmayan aylar boş bırakılır; sıfırla doldurulmaz veya önceki aydan taşınmaz.",
            ]
        fingerprint = f"market_demo:{prep}:{odmd_r}:{epdk_m}:{sm}:{em}"
        return period, fingerprint, notes

    if active_page == "Yatırım Senaryoları":
        if lang == "en":
            period = f"EPDK October 2026 monthly report (energy weights) · EPDK registry snapshot: {obs_label}"
            notes = [
                "Scenario assumptions: Budget, per-socket investment cost, and province targets are user-defined scenario assumptions, not commercial quotes, demand forecasts, ROI, or unmet capacity estimates.",
                "Observed data vs. assumptions: Activity weights come from realized commercial AC/DC charging consumption (MWh) in the official EPDK October 2026 report; public DC socket counts provide current registry context only.",
                "Scope independence: Station-level sidebar/toolbar filters are not applied to this national pilot scenario.",
            ]
        else:
            period = f"EPDK Ekim 2026 aylık raporu (enerji ağırlıkları) · EPDK istasyon gözlemi: {obs_label}"
            notes = [
                "Senaryo varsayımı: Bütçe, soket başı yatırım maliyeti ve il hedefleri kullanıcı tarafından tanımlanan senaryo varsayımlarıdır; ticari teklif, talep tahmini, kârlılık veya ölçülmüş kapasite açığı değildir.",
                "Gözlenen veri ayrımı: Faaliyet ağırlıkları resmî EPDK Ekim 2026 aylık raporundaki gerçekleşen AC/DC toplam enerji tüketiminden (MWh) gelir; halka açık DC soket sayıları yalnızca güncel bağlam sunar.",
                "Kapsam bağımsızlığı: İstasyon filtreleri bu ulusal pilot senaryo hesabına uygulanmaz.",
            ]
        fingerprint = f"investment:{snap_id}:epdk_2026_10"
        return period, fingerprint, notes

    if active_page == "Tarihsel Analiz":
        s_day = session_state.get("hist_start_date") or "-"
        e_day = session_state.get("hist_end_date") or "-"
        if lang == "en":
            period = f"Archive range: {s_day} – {e_day} · Latest snapshot: {obs_label}"
            notes = [
                "Source: Daily EPDK charging-registry archive snapshots (Europe/Istanbul observation dates).",
                "Observation vs. installation: Register entries/exits reflect appearances/disappearances in EPDK registry snapshots, not confirmed physical construction or permanent closures.",
                "Missing archive days are never filled with zero or interpolated.",
                "Power unit caveat (kW*): The raw `soketGucu` field unit is not officially verified in the EPDK station API; labeled as kW* without MW conversion.",
            ]
        else:
            period = f"Arşiv aralığı: {s_day} – {e_day} · Son gözlem: {obs_label}"
            notes = [
                "Kaynak: Günlük EPDK şarj ağı kayıt arşivi gözlemleri (Europe/Istanbul gözlem tarihleri).",
                "Kayıt gözlemi ayrımı: Kayda giriş/çıkış sayıları EPDK kayıt gözlemlerindeki değişimi gösterir; fiziksel kurulum veya kesin kapanış anlamına gelmez.",
                "Arşivde eksik olan gözlem günleri sıfır kabul edilmez ve tahminle doldurulmaz.",
                "Güç birimi notu (kW*): İstasyon API'sindeki `soketGucu` alanının birimi kaynakta resmen doğrulanmadığı için kW* olarak etiketlenir ve MW dönüşümü yapılmaz.",
            ]
        fingerprint = f"history:{snap_id}:{s_day}:{e_day}"
        return period, fingerprint, notes

    # Standard EPDK station-registry pages
    if lang == "en":
        period = f"EPDK Registry Observation: {obs_label}"
        notes = [
            "Source: EPDK EV Charging Network Registry (registered stations and unique sockets; reflects registry records, not live operational uptime).",
            "Power unit caveat (kW*): The `soketGucu` unit is not officially confirmed by the EPDK API; values are preserved unmodified and labeled kW* without MW conversion.",
            "Classification integrity: Unique sockets reconcile as Total = AC + DC + Conflicting + Unknown; conflicting AC/DC records are never guessed into AC or DC.",
        ]
    else:
        period = f"EPDK Kayıt Gözlemi: {obs_label}"
        notes = [
            "Kaynak: EPDK Şarj Ağı Kayıtları (kayıtlı istasyon ve benzersiz soket sayılarıdır; anlık canlı çalışma/arıza durumunu değil kayıt varlığını gösterir).",
            "Güç birimi notu (kW*): EPDK API'sindeki `soketGucu` alanının fiziksel birimi kaynakta doğrulanmadığı için değerler değiştirilmeden kW* etiketiyle sunulur ve MW dönüşümü yapılmaz.",
            "Sınıflandırma bütünlüğü: Benzersiz soketler Toplam = AC + DC + Çelişkili + Bilinmeyen olarak mutabık tutulur; çelişkili kayıtlar tahminle AC veya DC'ye atanmaz.",
        ]
    return period, f"snapshot:{snap_id}", notes


def _load_market_quality_safe() -> Optional[Dict[str, Any]]:
    try:
        from src.market_demo_page import MARKET_DEMO_DIR

        q_path = Path(MARKET_DEMO_DIR) / "quality.json"
        if q_path.exists():
            return json.loads(q_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return None


def build_page_pdf_request(
    *,
    active_page: str,
    page_title_tr: str,
    capture: ReportCapture,
    ts_display: Optional[str],
    snapshot_meta: Dict[str, Any],
    global_filter_descriptions: Sequence[str],
    session_state: Dict[str, Any],
    lang: Optional[str] = None,
) -> Tuple[PdfReportRequest, str]:
    """Constructs a PdfReportRequest and its deterministic state_hash for the active page."""
    resolved_lang = lang or get_language()
    market_quality = _load_market_quality_safe() if active_page == "Elektrikli Araç Pazarı" else None

    scope_filters = _build_scope_filters(
        active_page=active_page,
        lang=resolved_lang,
        global_filter_descriptions=global_filter_descriptions,
        session_state=session_state,
        market_quality=market_quality,
    )
    data_period, data_fingerprint, methodology_notes = _build_data_period_and_notes(
        active_page=active_page,
        lang=resolved_lang,
        ts_display=ts_display,
        snapshot_meta=snapshot_meta,
        session_state=session_state,
        market_quality=market_quality,
    )
    display_title = _tr(page_title_tr, resolved_lang)
    state_hash = compute_report_state_hash(
        page_id=active_page,
        lang=resolved_lang,
        data_fingerprint=data_fingerprint,
        scope_filters=scope_filters,
        metrics=capture.metrics,
        charts=capture.charts,
        tables=capture.tables,
        narratives=capture.narratives,
        notes=capture.notes,
        methodology_notes=methodology_notes,
    )
    req = PdfReportRequest(
        page_id=active_page,
        page_title=display_title,
        lang=resolved_lang,
        data_period=data_period,
        scope_filters=scope_filters,
        capture=capture,
        methodology_notes=methodology_notes,
        data_fingerprint=data_fingerprint,
    )
    return req, state_hash


def render_page_pdf_controls(
    *,
    slot: Any,
    active_page: str,
    page_title_tr: str,
    capture: ReportCapture,
    ts_display: Optional[str],
    snapshot_meta: Dict[str, Any],
    global_filter_descriptions: Sequence[str],
    pdf_generator: Optional[Callable[[PdfReportRequest], bytes]] = None,
) -> str:
    """Renders the consistent PDF prepare/download control in `slot` and invalidates stale PDFs.

    Returns the current `state_hash`.
    """
    req, state_hash = build_page_pdf_request(
        active_page=active_page,
        page_title_tr=page_title_tr,
        capture=capture,
        ts_display=ts_display,
        snapshot_meta=snapshot_meta,
        global_filter_descriptions=global_filter_descriptions,
        session_state=dict(st.session_state),
    )

    cached = st.session_state.get(PDF_CACHE_KEY)
    if not isinstance(cached, dict) or cached.get("state_hash") != state_hash:
        # Invalidate any stale PDF as soon as page, language, filters, inputs, or data change
        st.session_state.pop(PDF_CACHE_KEY, None)
        cached = None

    err_state = st.session_state.get(PDF_ERROR_KEY)
    if isinstance(err_state, dict) and err_state.get("state_hash") != state_hash:
        st.session_state.pop(PDF_ERROR_KEY, None)
        err_state = None

    with slot.container():
        if cached is not None:
            st.download_button(
                "PDF Raporunu İndir",
                data=cached["pdf_bytes"],
                file_name=cached["filename"],
                mime="application/pdf",
                key="pdf_download_btn",
                on_click="ignore",
                width="stretch",
                type="primary",
            )
        else:
            if st.button(
                "PDF Raporu Hazırla",
                key="pdf_prepare_btn",
                width="stretch",
            ):
                try:
                    generator = pdf_generator or generate_pdf_report
                    with st.spinner("PDF raporu hazırlanıyor..."):
                        pdf_bytes = generator(req)
                    filename = build_pdf_filename(active_page, req.lang)
                    st.session_state[PDF_CACHE_KEY] = {
                        "state_hash": state_hash,
                        "pdf_bytes": pdf_bytes,
                        "filename": filename,
                    }
                    st.session_state.pop(PDF_ERROR_KEY, None)
                    st.rerun()
                except (PdfChartRenderError, PdfReportError) as exc:
                    st.session_state.pop(PDF_CACHE_KEY, None)
                    err_state = {"state_hash": state_hash, "message": str(exc)}
                    st.session_state[PDF_ERROR_KEY] = err_state
                except Exception as exc:
                    st.session_state.pop(PDF_CACHE_KEY, None)
                    err_state = {"state_hash": state_hash, "message": str(exc)}
                    st.session_state[PDF_ERROR_KEY] = err_state

        if isinstance(err_state, dict) and err_state.get("message") and cached is None:
            st.error(f"PDF raporu oluşturulamadı: {err_state['message']}")

    return state_hash
