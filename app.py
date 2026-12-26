"""
EV Intelligence — Türkiye Elektrikli Araç Şarj Altyapısı Piyasa Zekâsı Platformu (S01-03)

Özellikler:
1. Yalın ve sunuma hazır Genel Bakış (Part A): Yalnızca ana sayfa başlığı, KPI kartları ve grafikler;
   arka plandaki güncellik denetimi bozulmadan alt kontrol alanına alınan kapsam filtreleri.
2. Dört yeni analitik sayfa (Part B): Bölgesel Analiz, Operatör Analizi, Rekabet Analizi, Güç ve Teknoloji.
3. Mevcut Harita, Tarihsel Analiz ve Veri Kalitesi görünümleri ile tam uyum.
4. Geliştirici / operasyonel kontroller varsayılan normal modda oluşturulmaz (DASHBOARD_DEVELOPER_MODE=false).
"""

from pathlib import Path
from typing import Any, Dict, Optional, Tuple
import hashlib
import io
import os

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from src.i18n import install_translation, render_language_switch

# Arayüz dili (Türkçe varsayılan / English): metinler ekrana basılmadan çevrilir.
install_translation(st)

from src.archive import history, repo_snapshot
from src.auto_collector import (
    format_timestamp_istanbul,
    get_local_data_dir,
    is_snapshot_fresh,
    live_collection_allowed,
    load_snapshot_from_manifest,
    parse_manifest_timestamp,
    run_auto_collection,
)
from src.dashboard_controller import (
    describe_active_filters,
    filter_dataset,
    handle_file_upload,
    point_value_by_index,
    point_value_by_location,
    selected_filter_values,
    toggle_filter_values,
)
from src.investment_page import render_investment_page
from src.market_demo_page import render_market_demo_page
from src.global_market_page import render_global_market_page
from src.forecast_page import render_forecast_page
from src.page_pdf_controls import render_page_pdf_controls
from src.report_recorder import begin_capture, end_capture
from src.lifecycle_page import render_lifecycle_section
from src.ev_transition import DEFAULT_TRANSITION_DURATION_MS, render_ev_tab_transition
from src.data_loader import generate_synthetic_fixture, load_dataset
from src.historical_analytics import (
    compute_historical_range_summary,
    compute_operator_daily_trend,
    compute_operator_historical_growth,
    compute_province_historical_comparison,
    list_operator_capable_days,
)
from src.map_views import (
    CHOROPLETH_METRICS,
    GEOJSON_PROVENANCE,
    build_province_choropleth,
    build_station_location_map,
    load_and_validate_turkey_geojson,
)
from src.market_intelligence import (
    compute_competition_overview,
    compute_connector_subtype_analytics,
    compute_operator_summary,
    compute_power_technology_summary,
    compute_province_competition,
    compute_province_operator_breakdown,
)
from src.station_attributes import (
    compute_brand_analytics,
    compute_distribution_company_analytics,
    compute_green_station_analytics,
    compute_service_type_analytics,
)
from src.metrics import (
    compute_kpis,
    get_ac_dc_distribution,
    get_observed_power_distribution,
    get_operator_power_ranking,
    get_operator_socket_ranking,
)
from src.regional_analytics import (
    PROVINCE_CODE_TO_NAME,
    build_station_map_frame,
    compute_operator_province_presence,
    compute_province_summary,
    compute_unassigned_summary,
    enrich_with_station_dimension,
    get_stations_dim_path,
    reconcile_regional_and_national,
)
from src.ui_theme import (
    AC_DC_COLOR_MAP,
    PLOTLY_CONFIG,
    TOKENS,
    apply_plotly_theme,
    get_app_css,
)
from src.validator import validate_charging_dataset


def developer_mode_enabled() -> bool:
    """Explicit opt-in environment flag for internal developer controls (default false)."""
    return os.getenv("DASHBOARD_DEVELOPER_MODE", "false").strip().lower() in ("1", "true", "yes")


# ------------------------------------------------------------------------------
# Sayfa Yapılandırması ve Kurumsal Tema
# ------------------------------------------------------------------------------
st.set_page_config(
    page_title="EV Intelligence | Türkiye Şarj Piyasası",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)
st.markdown(get_app_css(), unsafe_allow_html=True)


def _fmt_tr_int(val: Any) -> str:
    if val is None:
        return "-"
    return f"{int(val):,}".replace(",", ".")


def _fmt_tr_float(val: Any, decimals: int = 2) -> str:
    if val is None:
        return "-"
    return f"{float(val):,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _shorten_operator_label(name: Any, max_len: int = 24) -> str:
    s = str(name or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1].rstrip() + "…"


@st.cache_data(max_entries=2, show_spinner=False)
def _cached_turkey_geojson(geojson_path_str: str, mtime_ns: int):
    return load_and_validate_turkey_geojson(
        Path(geojson_path_str) if geojson_path_str else None
    )


@st.cache_data(max_entries=2, show_spinner=False)
def _load_validate_enrich_cached(
    storage_path: str,
    filename_hint: str,
    csv_sha256: str,
    csv_size_bytes: int,
    file_sig: str,
    dim_path_str: str,
    dim_sig: str,
    snapshot_meta_items: Tuple[Tuple[str, Any], ...],
):
    """Loads, validates, and enriches a snapshot keyed by disk signatures."""
    target = Path(storage_path)
    if csv_sha256:
        content = target.read_bytes()
        if hashlib.sha256(content).hexdigest() != csv_sha256:
            return None, None, None, None, None, "Depo veri dosyası bütünlük doğrulaması başarısız."
        if csv_size_bytes >= 0 and len(content) != csv_size_bytes:
            return None, None, None, None, None, "Depo veri dosyası boyut doğrulaması başarısız."
        raw_loaded, _ = load_dataset(io.BytesIO(content), filename_hint=filename_hint)
    else:
        raw_loaded, _ = load_dataset(target, filename_hint=filename_hint)

    val_df, val_summary = validate_charging_dataset(raw_loaded)
    meta_dict = dict(snapshot_meta_items)
    enr_df, geo_quality = enrich_with_station_dimension(
        val_df,
        dim_path=Path(dim_path_str),
        snapshot_meta=meta_dict,
    )
    return raw_loaded, val_df, val_summary, enr_df, geo_quality, None


def _compute_historical_delta() -> Optional[Dict[str, Any]]:
    """Computes change between the two latest valid historical observations."""
    try:
        series = history.daily_series()
    except Exception:
        return None
    if series.empty or "observation_available" not in series.columns:
        return None
    avail = series[series["observation_available"]].dropna(subset=["station_count", "socket_count"])
    if len(avail) < 2:
        return None
    prev = avail.iloc[-2]
    curr = avail.iloc[-1]
    prev_stn = float(prev["station_count"])
    curr_stn = float(curr["station_count"])
    prev_sck = float(prev["socket_count"])
    curr_sck = float(curr["socket_count"])
    stn_pct = ((curr_stn - prev_stn) / prev_stn * 100.0) if prev_stn > 0 else None
    sck_pct = ((curr_sck - prev_sck) / prev_sck * 100.0) if prev_sck > 0 else None
    return {
        "prev_date": pd.Timestamp(prev["date"]).strftime("%d.%m.%Y"),
        "curr_date": pd.Timestamp(curr["date"]).strftime("%d.%m.%Y"),
        "station_diff": int(curr_stn - prev_stn),
        "socket_diff": int(curr_sck - prev_sck),
        "station_pct": round(stn_pct, 2) if stn_pct is not None else None,
        "socket_pct": round(sck_pct, 2) if sck_pct is not None else None,
    }


# ------------------------------------------------------------------------------
# Üst Gezinme Çubuğu (Marka + Dil Seçici + Yatay Sayfa Sekmeleri)
# Sol kenar çubuğu yalnızca geliştirici modunda (Geliştirici Araçları) görünür.
# ------------------------------------------------------------------------------
NAV_PAGES = [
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

with st.container(key="app_topbar"):
    _brand_col, _lang_col = st.columns([5, 1], vertical_alignment="center")
    with _brand_col:
        st.markdown(
            '<div class="topbar-brand">'
            '<span class="topbar-brand-mark"></span>'
            '<span class="topbar-brand-name">EV Intelligence</span>'
            '<span class="topbar-brand-divider"></span>'
            '<span class="topbar-brand-tagline">Türkiye Şarj Piyasası Analitiği</span>'
            '</div>',
            unsafe_allow_html=True,
        )
    with _lang_col:
        render_language_switch(st, show_label=False)
    active_page = st.radio(
        "Gezinme",
        options=NAV_PAGES,
        index=0,
        key="active_nav_page",
        horizontal=True,
        label_visibility="collapsed",
    )


# ------------------------------------------------------------------------------
# Veri Yükleme (Salt-Okunur Varsayılan) + Geliştirici Modu Kapısı
# ------------------------------------------------------------------------------
_SNAP_KEY = "epdk_snapshot_data"
_META_KEY = "epdk_snapshot_meta"
_MANIFEST_KEY = "epdk_manifest"
_SOURCE_KIND_KEY = "epdk_source_kind"
_FORCE_KEY = "epdk_force_refresh"
_FILTER_CACHE_KEY = "epdk_filtered_analytics_cache"

local_data_dir = get_local_data_dir()
dim_path = get_stations_dim_path()
dim_sig = (
    f"{dim_path.stat().st_mtime_ns}_{dim_path.stat().st_size}"
    if dim_path.exists()
    else "no_dim"
)

raw_df = None
is_synthetic = False
snapshot_meta: Dict[str, Any] = {}
raw_source_kind = "repository_snapshot"
upload_error_msg = None

pre_validated_df = None
pre_summary = None
pre_enriched_df = None
pre_geo_quality = None

is_dev_mode = developer_mode_enabled()
dev_show_reconciliation = False

if is_dev_mode:
    with st.sidebar.expander("Geliştirici Araçları", expanded=False):
        refresh_label = "🔄 Şimdi Güncelle" if live_collection_allowed() else "🔄 Veriyi Yeniden Yükle"
        if st.button(refresh_label, use_container_width=True):
            keys_to_clear = [
                k for k in list(st.session_state.keys())
                if k in [_SNAP_KEY, _META_KEY, _MANIFEST_KEY, _SOURCE_KIND_KEY, _FILTER_CACHE_KEY]
                or k.startswith(("_validated_df_", "_validation_summary_", "_geo_"))
            ]
            for key in keys_to_clear:
                del st.session_state[key]
            st.session_state[_FORCE_KEY] = True

        dev_show_reconciliation = st.checkbox("Harita Mutabakatını Göster", value=False, key="dev_reconcile")
        dev_source = st.selectbox(
            "Veri Kaynağı",
            options=["Kayıtlı Veri (Varsayılan)", "Yerel Dosya Yükle", "Yerel Arşiv Seç", "Sentetik Test Verisi"],
            index=0,
            key="dev_source_select",
        )
        if dev_source == "Yerel Dosya Yükle":
            uploaded_file = st.file_uploader("Dosya Seç (CSV / JSON / ZIP)", type=["csv", "json", "zip", "gz"])
            if uploaded_file is not None:
                raw_df, _, upload_error_msg = handle_file_upload(uploaded_file, load_dataset)
                if raw_df is not None:
                    snapshot_meta = raw_df.attrs.get("metadata", {})
                    raw_source_kind = "uploaded"
        elif dev_source == "Yerel Arşiv Seç":
            local_files = (
                sorted(
                    [
                        f for f in local_data_dir.glob("*")
                        if f.suffix.lower() in [".json", ".zip", ".csv", ".gz"]
                        and not f.name.endswith(".jsonl")
                        and not f.name.startswith("epdk_meta_")
                    ],
                    key=lambda x: x.name,
                )
                if local_data_dir.exists()
                else []
            )
            if local_files:
                selected_local = st.selectbox("Yerel Arşiv", options=[f.name for f in local_files], index=0)
                if selected_local:
                    raw_df, _ = load_dataset(local_data_dir / selected_local, filename_hint=selected_local)
                    snapshot_meta = raw_df.attrs.get("metadata", {})
                    raw_source_kind = "local_archive"
        elif dev_source == "Sentetik Test Verisi":
            is_synthetic = True
            raw_source_kind = "synthetic"
            raw_df = generate_synthetic_fixture(num_records=250, seed=42)

if raw_df is None and not is_synthetic and upload_error_msg is None:
    repo_version = tuple(
        (path.stat().st_mtime_ns, path.stat().st_size) if path.exists() else None
        for path in (repo_snapshot.MANIFEST_PATH, repo_snapshot.SNAPSHOT_PATH, dim_path)
    )
    if st.session_state.get("_repo_file_version") != repo_version:
        for key in list(st.session_state):
            if key in (_SNAP_KEY, _META_KEY, _MANIFEST_KEY, _SOURCE_KIND_KEY, _FILTER_CACHE_KEY) or key.startswith(
                ("_validated_df_", "_validation_summary_", "_geo_")
            ):
                del st.session_state[key]
        st.session_state["_repo_file_version"] = repo_version

    force_refresh = bool(st.session_state.pop(_FORCE_KEY, False))
    if _SNAP_KEY in st.session_state and not force_refresh:
        raw_df = st.session_state[_SNAP_KEY]
        snapshot_meta = st.session_state.get(_META_KEY, {})
        raw_source_kind = st.session_state.get(_SOURCE_KIND_KEY, "repository_snapshot")
    else:
        with st.spinner("Veriler yükleniyor..."):
            result = run_auto_collection(data_dir=local_data_dir, force_refresh=force_refresh)

        if result.success and result.manifest:
            storage_path = result.manifest.get("storage_path")
            target_file = Path(storage_path) if storage_path else None
            if target_file is not None and not target_file.is_absolute():
                target_file = local_data_dir / target_file
            if target_file is None or not target_file.exists():
                fname = result.manifest.get("filename")
                if fname:
                    target_file = local_data_dir / fname

            load_error = None
            if target_file is not None and target_file.exists():
                fstat = target_file.stat()
                file_sig = f"{fstat.st_mtime_ns}_{fstat.st_size}"
                meta_items = tuple(sorted((str(k), str(v)) for k, v in result.manifest.items() if k != "columns"))
                raw_df, pre_validated_df, pre_summary, pre_enriched_df, pre_geo_quality, load_error = _load_validate_enrich_cached(
                    storage_path=str(target_file),
                    filename_hint=target_file.name,
                    csv_sha256=str(result.manifest.get("csv_sha256") or ""),
                    csv_size_bytes=int(result.manifest.get("csv_size_bytes", -1)),
                    file_sig=file_sig,
                    dim_path_str=str(dim_path),
                    dim_sig=dim_sig,
                    snapshot_meta_items=meta_items,
                )
            else:
                raw_df, load_error = load_snapshot_from_manifest(result.manifest, local_data_dir)

            if raw_df is not None:
                snapshot_meta = result.manifest
                raw_source_kind = result.source
                st.session_state[_SNAP_KEY] = raw_df
                st.session_state[_META_KEY] = snapshot_meta
                st.session_state[_SOURCE_KIND_KEY] = raw_source_kind
                st.session_state[_MANIFEST_KEY] = result.manifest
            else:
                st.error(f"Veri dosyası şu anda yüklenemedi: {load_error}")
                st.stop()
        else:
            st.error(f"Piyasa verisi şu anda yüklenemedi: {result.error_message or 'Kayıtlı veri bulunamadı.'}")
            st.stop()

if upload_error_msg:
    st.error(f"Yüklenen dosya okunamadı: {upload_error_msg}")
    st.stop()
if raw_df is None or raw_df.empty:
    st.info("Görüntülenecek kayıtlı veri bulunamadı.")
    st.stop()
if raw_df.attrs.get("metadata", {}).get("integrity_error"):
    st.error("Seçili veri dosyasının bütünlük kontrolü doğrulanamadı.")
    st.stop()


# ------------------------------------------------------------------------------
# Doğrulama, Zenginleştirme ve Arka Plan Güncellik Hesaplaması
# ------------------------------------------------------------------------------
VALIDATION_VERSION = "v1.2.2"
snap_ident = (
    snapshot_meta.get("snapshot_id")
    or snapshot_meta.get("csv_sha256")
    or snapshot_meta.get("sha256_hash")
    or snapshot_meta.get("source_sha256")
    or "default"
)
val_df_key = f"_validated_df_{snap_ident}_{len(raw_df)}_{VALIDATION_VERSION}"
val_sum_key = f"_validation_summary_{snap_ident}_{len(raw_df)}_{VALIDATION_VERSION}"

if pre_validated_df is not None and pre_summary is not None:
    validated_df = pre_validated_df
    summary = pre_summary
    st.session_state[val_df_key] = validated_df
    st.session_state[val_sum_key] = summary
elif val_df_key in st.session_state and val_sum_key in st.session_state:
    validated_df = st.session_state[val_df_key]
    summary = st.session_state[val_sum_key]
else:
    validated_df, summary = validate_charging_dataset(raw_df)
    st.session_state[val_df_key] = validated_df
    st.session_state[val_sum_key] = summary

geo_df_key = f"_geo_enriched_df_{snap_ident}_{len(validated_df)}_{dim_sig}"
geo_sum_key = f"_geo_quality_{snap_ident}_{len(validated_df)}_{dim_sig}"
if pre_enriched_df is not None and pre_geo_quality is not None:
    enriched_validated_df = pre_enriched_df
    geo_quality = pre_geo_quality
    st.session_state[geo_df_key] = enriched_validated_df
    st.session_state[geo_sum_key] = geo_quality
elif geo_df_key in st.session_state and geo_sum_key in st.session_state:
    enriched_validated_df = st.session_state[geo_df_key]
    geo_quality = st.session_state[geo_sum_key]
else:
    enriched_validated_df, geo_quality = enrich_with_station_dimension(
        validated_df, dim_path=dim_path, snapshot_meta=snapshot_meta
    )
    st.session_state[geo_df_key] = enriched_validated_df
    st.session_state[geo_sum_key] = geo_quality

# Arka plan güncellik durumu korunur (Genel Bakış başlığında yer almaz)
ts_dt = parse_manifest_timestamp(snapshot_meta) if snapshot_meta else None
ts_display = format_timestamp_istanbul(ts_dt) if ts_dt else None
freshness = is_snapshot_fresh(snapshot_meta) if ts_dt else False
st.session_state["epdk_freshness"] = freshness


# ------------------------------------------------------------------------------
# Sayfa Başlığı (Genel Bakış'ta yalnızca sade ana başlık yer alır)
# ------------------------------------------------------------------------------
PAGE_TITLES = {
    "Genel Bakış": "Türkiye Şarj Piyasası",
    "Bölgesel Analiz": "Bölgesel Altyapı Analizi (81 İl)",
    "Operatör Analizi": "Operatör Performans ve Ayak İzi Analizi",
    "Rekabet Analizi": "Piyasa Rekabet ve Yoğunlaşma Yapısı",
    "Güç ve Teknoloji": "Güç Kapasitesi ve Teknoloji Yapısı",
    "İstasyon Özellikleri": "İstasyon Özellikleri ve Altyapı Nitelikleri",
    "Türkiye Haritası": "Türkiye Şarj Altyapısı Haritası",
    "Tarihsel Analiz": "Tarihsel Analiz ve Gelişim",
    "Veri Kalitesi": "Veri Kalitesi ve İstasyon Kayıtları",
    "Yatırım Senaryoları": "Yatırım Senaryoları",
    "Elektrikli Araç Pazarı": "Elektrikli Araç Pazarı",
    "Global Pazar Analizi": "Global EV Pazar ve Mekânsal Ekonomi Analizi",
    "Pazar ve Talep Tahmini": "Pazar ve Talep Tahmini",
}

title_col, pdf_col = st.columns([5.2, 1.4], vertical_alignment="center")
with title_col:
    if active_page == "Genel Bakış":
        st.markdown(f'<h1 class="page-title">{PAGE_TITLES[active_page]}</h1>', unsafe_allow_html=True)
    elif active_page == "Global Pazar Analizi":
        st.markdown(
            f'<div class="title-row">'
            f'<h1 class="page-title">{PAGE_TITLES[active_page]}</h1>'
            f'<div class="obs-meta"><span>Küresel Doğrulanmış Kayıtlar</span></div>'
            f'</div>',
            unsafe_allow_html=True,
        )
    elif active_page == "Pazar ve Talep Tahmini":
        st.markdown(
            f'<div class="title-row">'
            f'<h1 class="page-title">{PAGE_TITLES[active_page]}</h1>'
            f'<div class="obs-meta"><span>Tahmin ve Geriye Dönük Test</span></div>'
            f'</div>',
            unsafe_allow_html=True,
        )
    else:
        obs_text = (
            f'<span>Gözlem: <strong>{ts_display}</strong></span>'
            if freshness and ts_display
            else (
                f'<span class="stale-inline"><span class="stale-dot"></span>Güncel değil</span><span>· {ts_display}</span>'
                if ts_display
                else "<span>EPDK Verisi</span>"
            )
        )
        st.markdown(
            f'<div class="title-row">'
            f'<h1 class="page-title">{PAGE_TITLES[active_page]}</h1>'
            f'<div class="obs-meta">{obs_text}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
pdf_action_slot = pdf_col.empty()

if is_synthetic:
    st.warning("Sentetik geliştirici test verisi aktif (gerçek EPDK verisi değildir).")


# ------------------------------------------------------------------------------
# Filtre Durumu Yönetimi
# ------------------------------------------------------------------------------
available_operators = sorted(enriched_validated_df["operator_name"].dropna().unique().tolist())
valid_powers = (
    enriched_validated_df["power_kw_normalized"].dropna()
    if "power_kw_normalized" in enriched_validated_df.columns
    else pd.Series(dtype=float)
)
min_power = float(valid_powers.min()) if not valid_powers.empty else 0.0
max_power = float(valid_powers.max()) if not valid_powers.empty else 500.0


def _options(column: str) -> list:
    """Distinct non-empty values of a station attribute, or [] when absent."""
    if column not in enriched_validated_df.columns:
        return []
    return sorted(enriched_validated_df[column].dropna().astype(str).unique().tolist())


available_provinces = _options("province_name")
available_service_types = _options("service_type")
available_brands = _options("brand")

if "filter_operators" not in st.session_state:
    st.session_state["filter_operators"] = []
if "filter_current_type" not in st.session_state:
    st.session_state["filter_current_type"] = "Tümü"
if "filter_power_range" not in st.session_state:
    st.session_state["filter_power_range"] = (float(min_power), float(max_power))
for _key, _default in (
    ("filter_provinces", []),
    ("filter_service_types", []),
    ("filter_brands", []),
    ("filter_green", "Tümü"),
):
    if _key not in st.session_state:
        st.session_state[_key] = _default


def _reset_filters() -> None:
    st.session_state["filter_operators"] = []
    st.session_state["filter_current_type"] = "Tümü"
    st.session_state["filter_power_range"] = (float(min_power), float(max_power))
    st.session_state["filter_provinces"] = []
    st.session_state["filter_service_types"] = []
    st.session_state["filter_brands"] = []
    st.session_state["filter_green"] = "Tümü"


def _render_filter_controls() -> Tuple[list, str, Tuple[float, float], list, list, str, list]:
    with st.container(border=True):
        fc1, fc2, fc3, fc4 = st.columns([2.2, 1.35, 2.0, 0.75], gap="medium", vertical_alignment="bottom")
        with fc1:
            ops = st.multiselect(
                "Operatör",
                options=available_operators,
                placeholder="Tüm operatörler",
                key="filter_operators",
            )
        with fc2:
            c_type = st.segmented_control(
                "Akım Türü",
                options=["Tümü", "AC", "DC"],
                key="filter_current_type",
            )
            if c_type is None:
                c_type = "Tümü"
        with fc3:
            if min_power < max_power:
                p_rng = st.slider(
                    "Güç Aralığı (kW*)",
                    min_value=float(min_power),
                    max_value=float(max_power),
                    step=1.0,
                    key="filter_power_range",
                )
            else:
                p_rng = (min_power, max_power)
        with fc4:
            st.button(
                "Sıfırla",
                on_click=_reset_filters,
                use_container_width=True,
                help="Tüm filtreleri varsayılan değerlere döndürür.",
            )

        # İstasyon düzeyi filtreler: hangi istasyonların kapsamda olduğunu belirler.
        sc1, sc2, sc3, sc4 = st.columns([2.2, 1.6, 1.5, 1.6], gap="medium", vertical_alignment="bottom")
        with sc1:
            provs = st.multiselect(
                "İl",
                options=available_provinces,
                placeholder="Tüm iller",
                key="filter_provinces",
            )
        with sc2:
            services = st.multiselect(
                "Hizmet Şekli",
                options=available_service_types,
                placeholder="Halka açık + özel",
                key="filter_service_types",
                help="Halka kapalı istasyonlar yalnızca kendi filolarına hizmet verir.",
            )
        with sc3:
            green = st.segmented_control(
                "Yeşil Şarj",
                options=["Tümü", "EVET", "HAYIR"],
                key="filter_green",
            )
            if green is None:
                green = "Tümü"
        with sc4:
            brands = st.multiselect(
                "Marka",
                options=available_brands,
                placeholder="Tüm markalar",
                key="filter_brands",
            )
    return ops, c_type, p_rng, provs, services, green, brands


# Harita ve veri gezgini sayfalarında filtreleme işin kendisidir, bu yüzden araç çubuğu açık durur.
# Genel Bakış'ta ise kapalı bir bölüm olarak başlığın hemen altında yer alır: filtreler artık her
# sayfayı etkilediği için erişilebilir olmaları gerekir, ancak açık bir çubuk ilk ekranı KPI'lardan
# önce doldururdu.
if active_page in ("Türkiye Haritası", "Veri Kalitesi"):
    (
        selected_operators,
        selected_type,
        power_range,
        selected_provinces,
        selected_service_types,
        selected_green,
        selected_brands,
    ) = _render_filter_controls()
elif active_page == "Genel Bakış":
    with st.expander("Kapsam Filtreleri", expanded=False):
        (
            selected_operators,
            selected_type,
            power_range,
            selected_provinces,
            selected_service_types,
            selected_green,
            selected_brands,
        ) = _render_filter_controls()
else:
    selected_operators = st.session_state.get("filter_operators", [])
    selected_type = st.session_state.get("filter_current_type") or "Tümü"
    power_range = st.session_state.get("filter_power_range", (float(min_power), float(max_power)))
    selected_provinces = st.session_state.get("filter_provinces", [])
    selected_service_types = st.session_state.get("filter_service_types", [])
    selected_green = st.session_state.get("filter_green") or "Tümü"
    selected_brands = st.session_state.get("filter_brands", [])

filter_all_ops = len(selected_operators) == 0


def _active_filter_labels() -> list:
    """Short labels for every filter that is currently narrowing the dataset."""
    return describe_active_filters(
        selected_operators=selected_operators,
        selected_type=selected_type,
        power_range=power_range,
        min_power=min_power,
        max_power=max_power,
        selected_provinces=selected_provinces,
        selected_service_types=selected_service_types,
        selected_green=selected_green,
        selected_brands=selected_brands,
    )


def _render_scope_notice() -> None:
    """
    Warns that an analysis page is reporting a filtered subset, not the whole registry.

    Pages that carry market-level measures (operator shares, HHI, CR4) are easy to
    misread once a filter is on, so the active scope is stated on the page itself
    rather than only in the filter bar, which these pages do not display. A reset
    control is offered alongside, because otherwise the filter could only be
    cleared by navigating back to a page that shows the bar.
    """
    labels = _active_filter_labels()
    if not labels:
        return
    with st.container(border=True):
        nc1, nc2 = st.columns([5.0, 1.2], gap="medium", vertical_alignment="center")
        with nc1:
            st.markdown(
                "**Bu sayfadaki tüm göstergeler seçili kapsamla sınırlıdır — "
                "Türkiye geneli değildir.**  \n"
                + " · ".join(labels)
            )
        with nc2:
            st.button(
                "Filtreleri Sıfırla",
                on_click=_reset_filters,
                use_container_width=True,
                key="scope_notice_reset",
                help="Tüm filtreleri kaldırır ve sayfayı Türkiye geneline döndürür.",
            )


# ------------------------------------------------------------------------------
# Grafikten Filtreye: Tıklanan Nokta Kapsamı Daraltır
# ------------------------------------------------------------------------------
# Bir çubuğa veya ile tıklamak, filtre çubuğundan aynı seçimi yapmakla birebir aynı
# şeyi yapar: oturum durumundaki filtreyi yazar. Böylece tıklama ayrı bir mekanizma
# kurmaz, mevcut kapsamı kullanır ve tüm sayfalar, kapsam bandı ve sıfırlama düğmesi
# hiçbir değişiklik gerektirmeden doğru çalışır.


def _clickable_chart(fig, *, key: str, resolve, target: str, allowed: list, **kwargs) -> None:
    """Renders a chart whose clicked points narrow the dashboard scope.

    `target` is the session-state key the click writes, so a click sets exactly
    the filter the matching control in the filter bar sets and every page, the
    scope banner and the reset control react without knowing a chart was
    involved. Writing happens in a selection callback, which Streamlit runs
    before the widgets of the next run exist, so the filter controls bound to
    the same keys accept the new value instead of raising. Selection is limited
    to points: box and lasso would let one drag rewrite the scope with a dozen
    values the user never meant to pick.
    """

    def _apply() -> None:
        picked = selected_filter_values(st.session_state.get(key), resolve, allowed)
        updated = toggle_filter_values(st.session_state.get(target), picked)
        if updated is not None:
            st.session_state[target] = updated

    st.plotly_chart(
        fig,
        width="stretch",
        theme=None,
        config=PLOTLY_CONFIG,
        key=key,
        on_select=_apply,
        selection_mode="points",
        **kwargs,
    )


def _render_scope_reset_button() -> None:
    """Pins a reset control to the corner of the viewport while a filter is active.

    Rendered last and positioned by CSS, so it floats above whatever page is
    showing rather than taking a place in any one of them.
    """
    if not _active_filter_labels():
        return
    with st.container(key="scope_float"):
        st.button(
            "✕  Filtreyi kaldır",
            on_click=_reset_filters,
            key="scope_float_reset",
            help="Tüm filtreleri kaldırır ve sayfayı Türkiye geneline döndürür.",
        )


CLICK_HINT = "Tıklayınca sayfa o kapsama daralır; aynı yere tekrar tıklayınca geri açılır."


def _click_hint() -> None:
    """Notes that a chart is clickable, on screen only.

    Carries a class the report recorder ignores: the hint is meaningless in a
    printed report, where there is nothing to click.
    """
    st.markdown(f'<div class="chart-click-hint">{CLICK_HINT}</div>', unsafe_allow_html=True)


# ------------------------------------------------------------------------------
# Kapsam İmzasına Bağlı Analitik Hesaplama Önbelleği
# ------------------------------------------------------------------------------
filter_cache_key = (
    snap_ident,
    dim_sig,
    len(enriched_validated_df),
    bool(filter_all_ops),
    tuple(selected_operators),
    selected_type,
    (float(power_range[0]), float(power_range[1])),
    tuple(selected_provinces),
    tuple(selected_service_types),
    selected_green,
    tuple(selected_brands),
)
cached_bundle = st.session_state.get(_FILTER_CACHE_KEY)

if cached_bundle is not None and cached_bundle.get("key") == filter_cache_key:
    filtered_df = cached_bundle["filtered_df"]
    station_subtext = cached_bundle["station_subtext"]
    kpis = cached_bundle["kpis"]
    province_summary_df = cached_bundle["province_summary_df"]
    unassigned_filtered = cached_bundle["unassigned_filtered"]
    reconciliation = cached_bundle["reconciliation"]
else:
    filtered_df, _, station_subtext = filter_dataset(
        validated_df=enriched_validated_df,
        filter_all_ops=filter_all_ops,
        selected_operators=selected_operators,
        selected_type=selected_type,
        power_range=power_range,
        min_power=min_power,
        max_power=max_power,
        selected_provinces=selected_provinces,
        selected_service_types=selected_service_types,
        selected_green=selected_green,
        selected_brands=selected_brands,
    )
    kpis = compute_kpis(filtered_df)
    province_summary_df = compute_province_summary(
        filtered_df,
        baseline_df=enriched_validated_df,
        include_all_provinces=True,
    )
    unassigned_filtered = compute_unassigned_summary(filtered_df)
    reconciliation = reconcile_regional_and_national(filtered_df, province_summary_df)
    st.session_state[_FILTER_CACHE_KEY] = {
        "key": filter_cache_key,
        "filtered_df": filtered_df,
        "station_subtext": station_subtext,
        "kpis": kpis,
        "province_summary_df": province_summary_df,
        "unassigned_filtered": unassigned_filtered,
        "reconciliation": reconciliation,
    }

# Geliştirici modu açıksa teknik tanılama sol çekmecede
if is_dev_mode:
    with st.sidebar.expander("Teknik Tanılama", expanded=False):
        h = (
            snapshot_meta.get("csv_sha256")
            or snapshot_meta.get("sha256_hash")
            or snapshot_meta.get("source_sha256")
            or "-"
        )
        st.caption(
            f"snapshot_id: {snapshot_meta.get('snapshot_id', '-')}\n\n"
            f"SHA-256: {str(h)[:16]}...\n\n"
            f"Adres/Komşu: {geo_quality['address_derived_stations']}/{geo_quality['nearest_derived_stations']}\n\n"
            f"Mutabakat: {reconciliation['all_reconciled']}\n\n"
            f"GeoJSON: {GEOJSON_PROVENANCE['commit_sha'][:10]}"
        )


# ==============================================================================
# SAYFA 1: GENEL BAKIŞ (Temiz İlk Ekran: Başlık -> Kapsam Filtreleri -> KPI -> Harita & Grafikler)
# ==============================================================================
begin_capture(active_page)

# Kapsam daraltılmışken her sayfada erişilebilir kalan sıfırlama düğmesi. Sayfa
# gövdelerinden önce çizilir: boş bir kapsam sayfayı st.stop() ile erken durdurduğunda
# kullanıcının elinde çıkış yolu kalması gerekir. Konumu CSS ile sabitlendiği için
# belgedeki sırası görünümünü etkilemez.
_render_scope_reset_button()

if active_page == "Genel Bakış":
    _render_scope_notice()
    if filtered_df.empty:
        st.info("Seçili filtre kriterlerine uygun kayıt bulunamadı. Başlığın altındaki Kapsam Filtreleri bölümünden sıfırlayabilirsiniz.")
    else:
        has_sockets = snapshot_meta.get("has_socket_data", True) and summary.unique_sockets > 0
        # Tarihsel karşılaştırma yalnızca filtresiz görünümde anlamlıdır: arşiv serisi Türkiye
        # genelini sayar, dolayısıyla filtrelenmiş bir bugünü filtresiz bir düne kıyaslamak
        # gerçek olmayan bir düşüş üretirdi. İstasyon düzeyi filtreler de bu kontrole dahildir.
        is_unfiltered = not _active_filter_labels()
        hist_delta = _compute_historical_delta() if is_unfiltered else None

        # 1. KPI Kartları (3x2 Dengeli Düzen)
        r1 = st.columns(3, gap="medium")
        with r1[0]:
            if hist_delta and hist_delta.get("station_pct") is not None:
                s_diff = hist_delta["station_diff"]
                if s_diff == 0:
                    stn_delta, stn_color, stn_arrow = f"Son gün ({hist_delta['curr_date']}): Değişim yok", "off", "off"
                else:
                    sign = "+" if s_diff > 0 else ""
                    stn_delta = f"{sign}{_fmt_tr_int(s_diff)} ({sign}%{_fmt_tr_float(hist_delta['station_pct'], 2)}) son günde"
                    stn_color, stn_arrow = "normal", "auto"
            elif not is_unfiltered and summary.unique_stations > 0:
                stn_share = kpis["unique_stations"] / summary.unique_stations * 100.0
                stn_delta, stn_color, stn_arrow = f"Ulusal istasyon payı: %{_fmt_tr_float(stn_share, 1)}", "off", "off"
            else:
                stn_delta, stn_color, stn_arrow = station_subtext, "off", "off"
            st.metric(
                label="Kayıtlı İstasyon Sayısı",
                value=_fmt_tr_int(kpis["unique_stations"]),
                delta=stn_delta,
                delta_color=stn_color,
                delta_arrow=stn_arrow,
                help="EPDK verisindeki benzersiz şarj istasyonu sayısı.",
            )
        with r1[1]:
            st.metric(
                label="Soketi Bulunan İstasyon",
                value=_fmt_tr_int(kpis.get("stations_with_sockets", 0)),
                delta=f"İstasyon başına ort. {_fmt_tr_float(kpis['sockets_per_station'], 2)} soket",
                delta_color="off",
                delta_arrow="off",
                help="En az bir kayıtlı soketi bulunan istasyon sayısı.",
            )
        with r1[2]:
            if not has_sockets:
                sck_val, sck_delta, sck_color, sck_arrow = "Mevcut Değil", "Soket verisi bulunmuyor", "off", "off"
            else:
                sck_val = _fmt_tr_int(kpis["unique_sockets"])
                if hist_delta and hist_delta.get("socket_pct") is not None:
                    d_sck = hist_delta["socket_diff"]
                    if d_sck == 0:
                        sck_delta, sck_color, sck_arrow = f"Son gün ({hist_delta['curr_date']}): Değişim yok", "off", "off"
                    else:
                        sign = "+" if d_sck > 0 else ""
                        sck_delta = f"{sign}{_fmt_tr_int(d_sck)} ({sign}%{_fmt_tr_float(hist_delta['socket_pct'], 2)}) son günde"
                        sck_color, sck_arrow = "normal", "auto"
                elif not is_unfiltered and summary.unique_sockets > 0:
                    sck_share = kpis["unique_sockets"] / summary.unique_sockets * 100.0
                    sck_delta, sck_color, sck_arrow = f"Ulusal soket payı: %{_fmt_tr_float(sck_share, 1)}", "off", "off"
                else:
                    sck_delta, sck_color, sck_arrow = "Tekil şarj konnektörü", "off", "off"
            st.metric(
                label="Benzersiz Soket Sayısı",
                value=sck_val,
                delta=sck_delta,
                delta_color=sck_color,
                delta_arrow=sck_arrow,
                help="Kapsamdaki benzersiz şarj soketi sayısı.",
            )

        r2 = st.columns(3, gap="medium")
        with r2[0]:
            st.metric(
                label="AC / DC Soket Dağılımı",
                value=f"{_fmt_tr_int(kpis['ac_socket_count'])} / {_fmt_tr_int(kpis['dc_socket_count'])}",
                delta=f"DC hızlı şarj payı: %{_fmt_tr_float(kpis.get('dc_share_pct'), 1)}",
                delta_color="off",
                delta_arrow="off",
                help="AC ve DC konnektör adetleri ile toplam içindeki DC oranı.",
            )
        with r2[1]:
            st.metric(
                label="Kayıtta Görülen Operatör Sayısı",
                value=_fmt_tr_int(kpis["operator_count"]),
                delta="Seçili kapsamda kayıtta görülen işletmeciler",
                delta_color="off",
                delta_arrow="off",
                help="Seçili kapsamda istasyonu bulunan işletmeci sayısı.",
            )
        with r2[2]:
            pwr_val = f"{_fmt_tr_float(kpis['total_socket_power_kw'], 1)} kW*" if kpis["total_socket_power_kw"] is not None else "-"
            avg_p = _fmt_tr_float(kpis.get("avg_valid_power_kw"), 1)
            st.metric(
                label="Toplam Anma Gücü (kW*)",
                value=pwr_val,
                delta=f"Soket başına ort. {avg_p} kW*",
                delta_color="off",
                delta_arrow="off",
                help="Geçerli soket anma güçlerinin toplamıdır; şebeke kapasitesi değildir. Kaynak API yanıtında birim açıkça belirtilmemiştir; kW sektör kabulü olarak kullanılmıştır.",
            )

        # 2. Türkiye Haritası (60%) + AC/DC Dağılımı (40%)
        m_left, m_right = st.columns([1.5, 1], gap="medium")
        with m_left:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">İl Bazlı Soket Dağılımı</div>', unsafe_allow_html=True)
                st.markdown('<div class="chart-subcaption">81 il genelinde kayıtlı soket yoğunluğu</div>', unsafe_allow_html=True)
                gj_path = Path(__file__).resolve().parent / "data" / "reference" / "tr_provinces_81.geojson"
                gj = _cached_turkey_geojson(str(gj_path), gj_path.stat().st_mtime_ns if gj_path.exists() else 0)
                fig_compact_map = build_province_choropleth(
                    province_summary_df,
                    geojson=gj,
                    metric_label="Soket Sayısı",
                    metric_col="unique_sockets",
                    compact=True,
                )
                _clickable_chart(
                    fig_compact_map,
                    key="click_overview_map",
                    resolve=point_value_by_location(PROVINCE_CODE_TO_NAME),
                    target="filter_provinces",
                    allowed=available_provinces,
                )
                _click_hint()

        with m_right:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">AC / DC Soket Dağılımı</div>', unsafe_allow_html=True)
                st.markdown('<div class="chart-subcaption">Akım tipine göre konnektör kırılımı</div>', unsafe_allow_html=True)
                ac_dc_df = get_ac_dc_distribution(filtered_df)
                if not ac_dc_df.empty and ac_dc_df["Soket Sayısı"].sum() > 0:
                    fig_pie = px.pie(
                        ac_dc_df,
                        values="Soket Sayısı",
                        names="Tip",
                        hole=0.56,
                        color="Tip",
                        color_discrete_map=AC_DC_COLOR_MAP,
                    )
                    fig_pie.update_traces(
                        textposition="inside",
                        textinfo="percent",
                        hovertemplate="<b>%{label}</b><br>Soket: %{value:,}<br>Oran: %{percent}<extra></extra>",
                    )
                    apply_plotly_theme(fig_pie, height=350)
                    fig_pie.update_layout(legend=dict(orientation="h", yanchor="bottom", y=-0.06, xanchor="center", x=0.5))
                    st.plotly_chart(fig_pie, width="stretch", theme=None, config=PLOTLY_CONFIG)
                else:
                    st.info("Soket dağılım verisi bulunmuyor.")

        # 3. Lider Operatörler (Soket Sayısı ve Anma Gücü)
        o_left, o_right = st.columns(2, gap="medium")
        with o_left:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">Soket Sayısına Göre İlk 10 Operatör</div>', unsafe_allow_html=True)
                st.markdown('<div class="chart-subcaption">Kayıtlı soket sıralaması</div>', unsafe_allow_html=True)
                op_ranking = get_operator_socket_ranking(filtered_df, top_n=10)
                if not op_ranking.empty:
                    op_plot = op_ranking.copy()
                    op_plot["Operatör (Kısa)"] = op_plot["Operatör"].apply(_shorten_operator_label)
                    fig_op = px.bar(
                        op_plot,
                        x="Soket Sayısı",
                        y="Operatör (Kısa)",
                        orientation="h",
                        color="Soket Sayısı",
                        color_continuous_scale=[[0, TOKENS["secondary_teal"]], [1, TOKENS["primary_navy"]]],
                        hover_name="Operatör",
                        hover_data={"Operatör (Kısa)": False, "İstasyon Sayısı": True, "Soket Sayısı Payı (%)": ":.2f"},
                        labels={"Operatör (Kısa)": "", "Soket Sayısı": "Soket Sayısı"},
                    )
                    fig_op.update_traces(texttemplate="%{x:,.0f}", textposition="outside", cliponaxis=False)
                    apply_plotly_theme(fig_op, height=340)
                    fig_op.update_layout(yaxis=dict(autorange="reversed"), coloraxis_showscale=False, margin=dict(t=8, b=8, l=6, r=42))
                    _clickable_chart(
                        fig_op,
                        key="click_overview_operator_sockets",
                        resolve=point_value_by_index(op_plot["Operatör"].tolist()),
                        target="filter_operators",
                        allowed=available_operators,
                    )
                    st.caption("Kaynak: EPDK · Operatör yüzdeleri ticari pazar payını veya kullanım oranını göstermez.")
                    _click_hint()
                else:
                    st.info("Operatör soket verisi bulunamadı.")

        with o_right:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">Anma Gücüne Göre İlk 10 Operatör (kW*)</div>', unsafe_allow_html=True)
                st.markdown('<div class="chart-subcaption">Geçerli soket anma güçlerinin toplamı</div>', unsafe_allow_html=True)
                op_power = get_operator_power_ranking(filtered_df, top_n=10)
                if not op_power.empty:
                    op_pwr_plot = op_power.copy()
                    op_pwr_plot["Operatör (Kısa)"] = op_pwr_plot["Operatör"].apply(_shorten_operator_label)
                    fig_opp = px.bar(
                        op_pwr_plot,
                        x="Toplam Soket Gücü (kW)",
                        y="Operatör (Kısa)",
                        orientation="h",
                        color="Toplam Soket Gücü (kW)",
                        color_continuous_scale=[[0, "#99DFD8"], [1, TOKENS["primary_teal"]]],
                        hover_name="Operatör",
                        hover_data={"Operatör (Kısa)": False, "Ortalama Soket Gücü (kW)": ":.1f"},
                        labels={"Operatör (Kısa)": "", "Toplam Soket Gücü (kW)": "Toplam Güç (kW*)"},
                    )
                    fig_opp.update_traces(texttemplate="%{x:,.0f}", textposition="outside", cliponaxis=False)
                    apply_plotly_theme(fig_opp, height=340)
                    fig_opp.update_layout(yaxis=dict(autorange="reversed"), coloraxis_showscale=False, margin=dict(t=8, b=8, l=6, r=48))
                    _clickable_chart(
                        fig_opp,
                        key="click_overview_operator_power",
                        resolve=point_value_by_index(op_pwr_plot["Operatör"].tolist()),
                        target="filter_operators",
                        allowed=available_operators,
                    )
                    st.caption("Kaynak API yanıtında birim açıkça belirtilmemiştir; kW sektör kabulü olarak kullanılmıştır. kW* şebeke bağlantı kapasitesi değildir.")
                else:
                    st.info("Operatör güç verisi bulunamadı.")

        # 4. İl Sıralamaları ve Tarihsel Eğilim
        b_left, b_right = st.columns(2, gap="medium")
        with b_left:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">En Yüksek Kapasiteli İller (İlk 10)</div>', unsafe_allow_html=True)
                st.markdown('<div class="chart-subcaption">Soket sayısına göre önde gelen iller</div>', unsafe_allow_html=True)
                top_provs = province_summary_df[province_summary_df["has_observed_infrastructure"]].head(10)
                if not top_provs.empty:
                    fig_prov = px.bar(
                        top_provs,
                        x="unique_sockets",
                        y="province_name",
                        orientation="h",
                        color="unique_sockets",
                        color_continuous_scale=[[0, "#99DFD8"], [1, TOKENS["primary_navy"]]],
                        hover_data={"province_code": True, "unique_stations": True, "socket_share_national_pct": ":.2f"},
                        labels={"province_name": "", "unique_sockets": "Soket Sayısı", "unique_stations": "İstasyon"},
                    )
                    fig_prov.update_traces(texttemplate="%{x:,.0f}", textposition="outside", cliponaxis=False)
                    apply_plotly_theme(fig_prov, height=330)
                    fig_prov.update_layout(yaxis=dict(autorange="reversed"), coloraxis_showscale=False, margin=dict(t=8, b=8, l=6, r=40))
                    _clickable_chart(
                        fig_prov,
                        key="click_overview_provinces",
                        resolve=point_value_by_index(top_provs["province_name"].tolist()),
                        target="filter_provinces",
                        allowed=available_provinces,
                    )
                    _click_hint()
                else:
                    st.info("İl düzeyinde eşleşen altyapı bulunamadı.")

        with b_right:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">Tarihsel İstasyon ve Soket Eğilimi</div>', unsafe_allow_html=True)
                st.markdown('<div class="chart-subcaption">Ulusal günlük gözlem serisi</div>', unsafe_allow_html=True)
                try:
                    series = history.daily_series()
                    if not series.empty and series["observation_available"].any():
                        fig_trend = px.line(
                            series,
                            x="date",
                            y=["station_count", "socket_count"],
                            markers=True,
                            labels={"date": "Tarih", "value": "Kayıt Sayısı", "variable": ""},
                            color_discrete_map={"station_count": TOKENS["primary_navy"], "socket_count": TOKENS["primary_teal"]},
                        )
                        fig_trend.for_each_trace(
                            lambda tr: tr.update(name="İstasyon Sayısı" if tr.name == "station_count" else "Soket Sayısı")
                        )
                        fig_trend.update_traces(connectgaps=False, line=dict(width=2.5))
                        apply_plotly_theme(fig_trend, height=330)
                        fig_trend.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
                        st.plotly_chart(fig_trend, width="stretch", theme=None, config=PLOTLY_CONFIG)
                        st.caption("Kaynak: EPDK arşivi · Eksik günler sıfır olarak doldurulmaz.")
                    else:
                        st.info("Tarihsel eğilim için yeterli arşiv verisi bulunamadı.")
                except (OSError, ValueError, KeyError):
                    st.warning("Tarihsel seri şu anda görüntülenemiyor.")


# ==============================================================================
# SAYFA 2: BÖLGESEL ANALİZ (81 İl Özet, Sıralama, İl Profili, Çoklu İl Karşılaştırması)
# ==============================================================================
elif active_page == "Bölgesel Analiz":
    _render_scope_notice()
    sorted_provs = province_summary_df.sort_values(
        by=["unique_sockets", "unique_stations", "province_code"], ascending=[False, False, True]
    ).reset_index(drop=True)
    prov_options = sorted_provs["province_name"].tolist()

    with st.container(border=True):
        rc1, rc2, rc3 = st.columns([1.1, 1.8, 1.2], gap="medium")
        with rc1:
            selected_prov_name = st.selectbox("İl Profili Seçin", options=prov_options, index=0, key="reg_prov_select")
        with rc2:
            compare_provs = st.multiselect(
                "Çoklu İl Karşılaştırması",
                options=prov_options,
                default=prov_options[:5],
                key="reg_prov_compare",
            )
        with rc3:
            rank_metric_label = st.selectbox(
                "Sıralama Ölçütü",
                options=[
                    "Soket Sayısı",
                    "İstasyon Sayısı",
                    "DC Soket Payı (%)",
                    "Toplam Anma Gücü (kW*)",
                    "Kayıtta Görülen Operatör Sayısı",
                ],
                index=0,
                key="reg_rank_metric",
            )

    rank_col_map = {
        "Soket Sayısı": "unique_sockets",
        "İstasyon Sayısı": "unique_stations",
        "DC Soket Payı (%)": "dc_share_pct",
        "Toplam Anma Gücü (kW*)": "total_socket_power_kw",
        "Kayıtta Görülen Operatör Sayısı": "operator_count",
    }
    rank_col = rank_col_map[rank_metric_label]

    prov_row = sorted_provs.loc[sorted_provs["province_name"] == selected_prov_name].iloc[0]
    prov_code = str(prov_row["province_code"]).zfill(2)

    # Seçili İl Profili KPI Kartları (3x2)
    pr1 = st.columns(3, gap="medium")
    pr1[0].metric(
        "Seçili İl İstasyon Sayısı",
        _fmt_tr_int(prov_row["unique_stations"]),
        delta=f"Ulusal pay: %{_fmt_tr_float(prov_row['station_share_national_pct'], 2)}",
        delta_color="off",
        delta_arrow="off",
    )
    pr1[1].metric(
        "Seçili İl Soket Sayısı",
        _fmt_tr_int(prov_row["unique_sockets"]),
        delta=f"Ulusal pay: %{_fmt_tr_float(prov_row['socket_share_national_pct'], 2)}",
        delta_color="off",
        delta_arrow="off",
    )
    pr1[2].metric(
        "AC / DC Soket Yapısı",
        f"{_fmt_tr_int(prov_row['ac_socket_count'])} / {_fmt_tr_int(prov_row['dc_socket_count'])}",
        delta=f"DC oranı: %{_fmt_tr_float(prov_row['dc_share_pct'], 1)}",
        delta_color="off",
        delta_arrow="off",
    )

    pr2 = st.columns(3, gap="medium")
    pr2[0].metric(
        "Toplam Anma Gücü (kW*)",
        f"{_fmt_tr_float(prov_row['total_socket_power_kw'], 1)} kW*",
        delta=f"Soket başı ort. {_fmt_tr_float(prov_row['avg_valid_power_kw'], 1)} kW*",
        delta_color="off",
        delta_arrow="off",
    )
    pr2[1].metric(
        "İlde Kayıtta Görülen Operatör Sayısı",
        _fmt_tr_int(prov_row["operator_count"]),
        delta=f"İstasyon başı {_fmt_tr_float(prov_row['sockets_per_station'], 2)} soket",
        delta_color="off",
        delta_arrow="off",
    )
    national_rank = int(sorted_provs.index[sorted_provs["province_name"] == selected_prov_name][0]) + 1
    pr2[2].metric(
        "Türkiye Sıralaması (Soket)",
        f"#{national_rank} / 81",
        delta=f"İl Kodu: {prov_code}",
        delta_color="off",
        delta_arrow="off",
    )

    # Seçili İl Operatör Kırılımı + Çoklu İl Karşılaştırması
    rc_left, rc_right = st.columns(2, gap="medium")
    with rc_left:
        with st.container(border=True):
            st.markdown(f'<div class="chart-heading">{selected_prov_name} — Önde Gelen Operatörler</div>', unsafe_allow_html=True)
            st.markdown('<div class="chart-subcaption">İl içindeki kayıtlı soket dağılımı (ilk 10)</div>', unsafe_allow_html=True)
            prov_ops = compute_province_operator_breakdown(filtered_df, prov_code)
            if not prov_ops.empty:
                p_top = prov_ops.head(10).copy()
                p_top["Operatör (Kısa)"] = p_top["operator_name"].apply(_shorten_operator_label)
                fig_po = px.bar(
                    p_top,
                    x="unique_sockets",
                    y="Operatör (Kısa)",
                    orientation="h",
                    color="unique_sockets",
                    color_continuous_scale=[[0, TOKENS["secondary_teal"]], [1, TOKENS["primary_navy"]]],
                    hover_name="operator_name",
                    hover_data={"Operatör (Kısa)": False, "unique_stations": True, "dc_share_pct": ":.1f"},
                    labels={"Operatör (Kısa)": "", "unique_sockets": "Soket Sayısı"},
                )
                fig_po.update_traces(texttemplate="%{x:,.0f}", textposition="outside", cliponaxis=False)
                apply_plotly_theme(fig_po, height=340)
                fig_po.update_layout(yaxis=dict(autorange="reversed"), coloraxis_showscale=False, margin=dict(t=8, b=8, l=6, r=40))
                _clickable_chart(
                    fig_po,
                    key="click_region_operators",
                    resolve=point_value_by_index(p_top["operator_name"].tolist()),
                    target="filter_operators",
                    allowed=available_operators,
                )
                _click_hint()
            else:
                st.info("Bu ilde eşleşen operatör kaydı bulunamadı.")

    with rc_right:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Çoklu İl Karşılaştırması</div>', unsafe_allow_html=True)
            st.markdown('<div class="chart-subcaption">Seçili illerde AC ve DC soket kapasitesi</div>', unsafe_allow_html=True)
            comp_df = sorted_provs[sorted_provs["province_name"].isin(compare_provs)] if compare_provs else sorted_provs.head(5)
            if not comp_df.empty:
                melted = comp_df.melt(
                    id_vars=["province_name"],
                    value_vars=["ac_socket_count", "dc_socket_count"],
                    var_name="Tip",
                    value_name="Soket Sayısı",
                )
                melted["Tip"] = melted["Tip"].map({"ac_socket_count": "AC", "dc_socket_count": "DC"})
                fig_cmp = px.bar(
                    melted,
                    x="province_name",
                    y="Soket Sayısı",
                    color="Tip",
                    barmode="group",
                    color_discrete_map={"AC": TOKENS["primary_teal"], "DC": TOKENS["secondary_teal"]},
                    labels={"province_name": "İl", "Soket Sayısı": "Soket Sayısı", "Tip": "Akım Tipi"},
                )
                apply_plotly_theme(fig_cmp, height=340)
                fig_cmp.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
                _clickable_chart(
                    fig_cmp,
                    key="click_region_compare",
                    resolve=point_value_by_index(comp_df["province_name"].tolist()),
                    target="filter_provinces",
                    allowed=available_provinces,
                )
                _click_hint()

    # İl Sıralaması & 81 İl Özet Tablosu
    with st.container(border=True):
        st.markdown(f'<div class="chart-heading">İl Sıralaması — {rank_metric_label} (İlk 15)</div>', unsafe_allow_html=True)
        top_ranked = sorted_provs.sort_values(by=[rank_col, "province_code"], ascending=[False, True]).head(15)
        fig_rr = px.bar(
            top_ranked,
            x="province_name",
            y=rank_col,
            color=rank_col,
            color_continuous_scale=[[0, TOKENS["secondary_teal"]], [1, TOKENS["primary_navy"]]],
            hover_data={"province_code": True, "unique_stations": True, "unique_sockets": True},
            labels={"province_name": "İl", rank_col: rank_metric_label},
        )
        apply_plotly_theme(fig_rr, height=300)
        fig_rr.update_layout(coloraxis_showscale=False)
        _clickable_chart(
            fig_rr,
            key="click_region_ranking",
            resolve=point_value_by_index(top_ranked["province_name"].tolist()),
            target="filter_provinces",
            allowed=available_provinces,
        )
        _click_hint()

    with st.container(border=True):
        st.markdown('<div class="chart-heading">81 İl Altyapı Özet Tablosu</div>', unsafe_allow_html=True)
        st.markdown('<div class="chart-subcaption">Kaynak: EPDK ve arşiv il eşleştirmesi · İlçe verisi yetkili ulusal referans olmadan türetilmez.</div>', unsafe_allow_html=True)
        reg_cols = [
            "province_code",
            "province_name",
            "unique_stations",
            "unique_sockets",
            "ac_socket_count",
            "dc_socket_count",
            "dc_share_pct",
            "operator_count",
            "total_socket_power_kw",
            "socket_share_national_pct",
            "station_share_national_pct",
        ]
        st.dataframe(
            sorted_provs[reg_cols],
            width="stretch",
            hide_index=True,
            column_config={
                "province_code": st.column_config.TextColumn("İl Kodu"),
                "province_name": st.column_config.TextColumn("İl"),
                "unique_stations": st.column_config.NumberColumn("İstasyon", format="%d"),
                "unique_sockets": st.column_config.NumberColumn("Soket", format="%d"),
                "ac_socket_count": st.column_config.NumberColumn("AC Soket", format="%d"),
                "dc_socket_count": st.column_config.NumberColumn("DC Soket", format="%d"),
                "dc_share_pct": st.column_config.NumberColumn("DC Payı (%)", format="%.1f"),
                "operator_count": st.column_config.NumberColumn("Operatör", format="%d"),
                "total_socket_power_kw": st.column_config.NumberColumn("Anma Gücü (kW*)", format="%.1f"),
                "socket_share_national_pct": st.column_config.NumberColumn("Ulusal Soket Payı (%)", format="%.2f"),
                "station_share_national_pct": st.column_config.NumberColumn("Ulusal İstasyon Payı (%)", format="%.2f"),
            },
        )


# ==============================================================================
# SAYFA 3: OPERATÖR ANALİZİ
# ==============================================================================
elif active_page == "Operatör Analizi":
    _render_scope_notice()
    op_summary_df = compute_operator_summary(filtered_df)
    if op_summary_df.empty:
        st.info("Seçili kapsamda operatör verisi bulunamadı. Filtreleri gevşetmeyi deneyin.")
    else:
        op_names = op_summary_df["operator_name"].tolist()
        with st.container(border=True):
            oc1, oc2 = st.columns([1.2, 1.8], gap="medium")
            with oc1:
                chosen_op = st.selectbox("Operatör Seçin", options=op_names, index=0, key="op_intel_select")
            with oc2:
                compare_ops = st.multiselect(
                    "Yan Yana Karşılaştırılacak Operatörler",
                    options=op_names,
                    default=op_names[:4],
                    key="op_intel_compare",
                )

        op_row = op_summary_df.loc[op_summary_df["operator_name"] == chosen_op].iloc[0]

        # Operatör KPI Kartları (3x2)
        ok1 = st.columns(3, gap="medium")
        ok1[0].metric(
            "Ulusal Soket Pazar Payı (Altyapı)",
            f"%{_fmt_tr_float(op_row['socket_share_pct'], 2)}",
            delta=f"{_fmt_tr_int(op_row['unique_sockets'])} benzersiz soket",
            delta_color="off",
            delta_arrow="off",
            help="EPDK sicilindeki çakışmasız soketler içindeki paydır; ticari kullanım veya ciro payı değildir.",
        )
        ok1[1].metric(
            "Kayıtlı İstasyon Sayısı",
            _fmt_tr_int(op_row["unique_stations"]),
            delta=f"Ulusal istasyon payı: %{_fmt_tr_float(op_row['station_share_pct'], 2)}",
            delta_color="off",
            delta_arrow="off",
        )
        ok1[2].metric(
            "Kurulu Anma Gücü (kW*)",
            f"{_fmt_tr_float(op_row['total_socket_power_kw'], 1)} kW*",
            delta=f"Güç payı: %{_fmt_tr_float(op_row['power_share_pct'], 2)}",
            delta_color="off",
            delta_arrow="off",
        )

        ok2 = st.columns(3, gap="medium")
        ok2[0].metric(
            "Hizmet Verilen İl Sayısı",
            f"{_fmt_tr_int(op_row['provinces_served'])} / 81",
            delta="İl eşleşmesi doğrulanmış istasyonlar",
            delta_color="off",
            delta_arrow="off",
        )
        ok2[1].metric(
            "İstasyon Başına Ortalama Soket",
            _fmt_tr_float(op_row["sockets_per_station"], 2),
            delta=f"Ort. soket gücü: {_fmt_tr_float(op_row['avg_valid_power_kw'], 1)} kW*",
            delta_color="off",
            delta_arrow="off",
        )
        ok2[2].metric(
            "DC Soket Oranı",
            f"%{_fmt_tr_float(op_row['dc_share_pct'], 1)}",
            delta=f"{_fmt_tr_int(op_row['ac_socket_count'])} AC · {_fmt_tr_int(op_row['dc_socket_count'])} DC",
            delta_color="off",
            delta_arrow="off",
        )

        # Operatör Coğrafi Ayak İzi (60:40) + En Güçlü İller
        presence_df = compute_operator_province_presence(filtered_df, chosen_op)
        presence_df["has_observed_infrastructure"] = presence_df["unique_sockets"] > 0

        om_left, om_right = st.columns([1.5, 1], gap="medium")
        with om_left:
            with st.container(border=True):
                st.markdown(f'<div class="chart-heading">{_shorten_operator_label(chosen_op, 34)} — Coğrafi Ayak İzi</div>', unsafe_allow_html=True)
                st.markdown('<div class="chart-subcaption">Operatörün il bazlı soket dağılımı (gri illerde istasyon yok)</div>', unsafe_allow_html=True)
                gj_path = Path(__file__).resolve().parent / "data" / "reference" / "tr_provinces_81.geojson"
                gj = _cached_turkey_geojson(str(gj_path), gj_path.stat().st_mtime_ns if gj_path.exists() else 0)
                fig_op_map = build_province_choropleth(
                    presence_df,
                    geojson=gj,
                    metric_label="Soket Sayısı",
                    metric_col="unique_sockets",
                    compact=True,
                )
                _clickable_chart(
                    fig_op_map,
                    key="click_operator_map",
                    resolve=point_value_by_location(PROVINCE_CODE_TO_NAME),
                    target="filter_provinces",
                    allowed=available_provinces,
                )
                _click_hint()

        with om_right:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">Operatörün İlk 10 İli</div>', unsafe_allow_html=True)
                st.markdown('<div class="chart-subcaption">Soket sayısına göre yoğunlaştığı iller</div>', unsafe_allow_html=True)
                top_op_provs = presence_df[presence_df["unique_sockets"] > 0].head(10)
                if not top_op_provs.empty:
                    fig_opp_prov = px.bar(
                        top_op_provs,
                        x="unique_sockets",
                        y="province_name",
                        orientation="h",
                        color="unique_sockets",
                        color_continuous_scale=[[0, TOKENS["secondary_teal"]], [1, TOKENS["primary_navy"]]],
                        labels={"province_name": "", "unique_sockets": "Soket Sayısı"},
                    )
                    fig_opp_prov.update_traces(texttemplate="%{x:,.0f}", textposition="outside", cliponaxis=False)
                    apply_plotly_theme(fig_opp_prov, height=350)
                    fig_opp_prov.update_layout(yaxis=dict(autorange="reversed"), coloraxis_showscale=False, margin=dict(t=8, b=8, l=6, r=40))
                    _clickable_chart(
                        fig_opp_prov,
                        key="click_operator_provinces",
                        resolve=point_value_by_index(top_op_provs["province_name"].tolist()),
                        target="filter_provinces",
                        allowed=available_provinces,
                    )
                    _click_hint()
                else:
                    st.info("Bu operatör için il eşleşmesi bulunamadı.")

        # Yan Yana Operatör Karşılaştırması
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Seçili Operatörlerin Yan Yana Karşılaştırması</div>', unsafe_allow_html=True)
            cmp_ops_df = op_summary_df[op_summary_df["operator_name"].isin(compare_ops)] if compare_ops else op_summary_df.head(4)
            if not cmp_ops_df.empty:
                cmp_plot = cmp_ops_df.copy()
                cmp_plot["Operatör"] = cmp_plot["operator_name"].apply(_shorten_operator_label)
                melted_op = cmp_plot.melt(
                    id_vars=["Operatör"],
                    value_vars=["ac_socket_count", "dc_socket_count"],
                    var_name="Tip",
                    value_name="Soket Sayısı",
                )
                melted_op["Tip"] = melted_op["Tip"].map({"ac_socket_count": "AC", "dc_socket_count": "DC"})
                fig_op_cmp = px.bar(
                    melted_op,
                    x="Operatör",
                    y="Soket Sayısı",
                    color="Tip",
                    barmode="group",
                    color_discrete_map={"AC": TOKENS["primary_teal"], "DC": TOKENS["secondary_teal"]},
                    labels={"Soket Sayısı": "Soket Sayısı", "Tip": "Akım Tipi"},
                )
                apply_plotly_theme(fig_op_cmp, height=300)
                fig_op_cmp.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
                st.plotly_chart(fig_op_cmp, width="stretch", theme=None, config=PLOTLY_CONFIG)

                st.dataframe(
                    cmp_ops_df[
                        [
                            "operator_name",
                            "unique_stations",
                            "unique_sockets",
                            "socket_share_pct",
                            "dc_share_pct",
                            "provinces_served",
                            "sockets_per_station",
                            "total_socket_power_kw",
                            "avg_valid_power_kw",
                        ]
                    ],
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "operator_name": st.column_config.TextColumn("Operatör"),
                        "unique_stations": st.column_config.NumberColumn("İstasyon", format="%d"),
                        "unique_sockets": st.column_config.NumberColumn("Soket", format="%d"),
                        "socket_share_pct": st.column_config.NumberColumn("Soket Payı (%)", format="%.2f"),
                        "dc_share_pct": st.column_config.NumberColumn("DC Payı (%)", format="%.1f"),
                        "provinces_served": st.column_config.NumberColumn("İl Sayısı", format="%d"),
                        "sockets_per_station": st.column_config.NumberColumn("Soket/İst.", format="%.2f"),
                        "total_socket_power_kw": st.column_config.NumberColumn("Anma Gücü (kW*)", format="%.1f"),
                        "avg_valid_power_kw": st.column_config.NumberColumn("Ort. Güç (kW*)", format="%.1f"),
                    },
                )
                st.caption("Kaynak: EPDK · Operatör payları altyapı büyüklüğünü ölçer; ciro veya şarj talebi göstergesi değildir.")


# ==============================================================================
# SAYFA 4: REKABET ANALİZİ (HHI, CR4, CR8, Pareto, İl Bazlı Yoğunlaşma)
# ==============================================================================
elif active_page == "Rekabet Analizi":
    _render_scope_notice()
    op_summary_df = compute_operator_summary(filtered_df)
    if op_summary_df.empty:
        st.info("Seçili kapsamda rekabet ölçütü hesaplanacak operatör bulunamadı. Filtreleri gevşetmeyi deneyin.")
        st.stop()
    with st.container(border=True):
        basis_label = st.segmented_control(
            "Yoğunlaşma Ölçüm Bazı",
            options=["Soket Sayısı", "İstasyon Sayısı", "Kurulu Güç (kW*)"],
            default="Soket Sayısı",
            key="comp_basis_select",
        )
        if basis_label is None:
            basis_label = "Soket Sayısı"

    basis_col = {
        "Soket Sayısı": "unique_sockets",
        "İstasyon Sayısı": "unique_stations",
        "Kurulu Güç (kW*)": "total_socket_power_kw",
    }[basis_label]

    conc_metrics, pareto_df = compute_competition_overview(op_summary_df, basis=basis_col)

    ck1 = st.columns(4, gap="medium")
    ck1[0].metric(
        "HHI (Herfindahl-Hirschman)",
        _fmt_tr_float(conc_metrics["hhi"], 1),
        delta=conc_metrics["hhi_band"],
        delta_color="off",
        delta_arrow="off",
        help="0–10.000 ölçeğinde istatistiksel yoğunlaşma ölçüsüdür; DOJ/FTC eşikleri kesin hukuki rekabet bulgusu değil betimleyici referanstır.",
    )
    ck1[1].metric(
        "CR4 (İlk 4 Operatör)",
        f"%{_fmt_tr_float(conc_metrics['cr4'], 2)}",
        delta=f"Payda: {_fmt_tr_float(conc_metrics.get('denominator_value'), 0)} · {conc_metrics.get('included_operator_count', 0)} operatör",
        delta_color="off",
        delta_arrow="off",
    )
    ck1[2].metric(
        "CR8 (İlk 8 Operatör)",
        f"%{_fmt_tr_float(conc_metrics['cr8'], 2)}",
        delta="En büyük 8 lisanslı işletmeci payı",
        delta_color="off",
        delta_arrow="off",
    )
    ck1[3].metric(
        "Lider Payı / Etkin Rakip",
        f"%{_fmt_tr_float(conc_metrics['top1_share'], 2)}",
        delta=f"Etkin rakip eşdeğeri: {_fmt_tr_float(conc_metrics['effective_competitors'], 1)}",
        delta_color="off",
        delta_arrow="off",
    )
    st.caption(
        f"Kapsam ve Payda Açıklaması: Analize {conc_metrics.get('included_operator_count', 0)} operatör dahildir "
        f"(payda: {_fmt_tr_float(conc_metrics.get('denominator_value'), 1)}). "
        f"Hariç tutulan çelişkili operatör atamalı soket: {_fmt_tr_int(conc_metrics.get('excluded_conflicting_sockets', 0))} · "
        f"Kimliği belirsiz soket: {_fmt_tr_int(conc_metrics.get('unidentified_operator_sockets', 0))}."
    )

    prov_conc_df = compute_province_competition(filtered_df, min_sockets=10)

    cm_left, cm_right = st.columns([1.25, 1], gap="medium")
    with cm_left:
        with st.container(border=True):
            st.markdown(f'<div class="chart-heading">Pareto Yoğunlaşma Eğrisi — {basis_label} (İlk 20 Operatör)</div>', unsafe_allow_html=True)
            st.markdown('<div class="chart-subcaption">Tekil pay (%) ve kümülatif yoğunlaşma eğrisi</div>', unsafe_allow_html=True)
            if not pareto_df.empty:
                top20 = pareto_df.head(20).copy()
                top20["Kısa Ad"] = top20["operator_name"].apply(_shorten_operator_label)
                fig_pareto = make_subplots(specs=[[{"secondary_y": True}]])
                fig_pareto.add_trace(
                    go.Bar(
                        x=top20["Kısa Ad"],
                        y=top20["share_pct"],
                        name="Operatör Payı (%)",
                        marker_color=TOKENS["primary_teal"],
                        customdata=top20["operator_name"],
                        hovertemplate="<b>%{customdata}</b><br>Pay: %{y:.2f}%<extra></extra>",
                    ),
                    secondary_y=False,
                )
                fig_pareto.add_trace(
                    go.Scatter(
                        x=top20["Kısa Ad"],
                        y=top20["cumulative_share_pct"],
                        name="Kümülatif Pay (%)",
                        mode="lines+markers",
                        line=dict(color=TOKENS["primary_navy"], width=2.5),
                        marker=dict(size=6),
                        hovertemplate="Kümülatif Pay: %{y:.2f}%<extra></extra>",
                    ),
                    secondary_y=True,
                )
                apply_plotly_theme(fig_pareto, height=360)
                fig_pareto.update_layout(
                    xaxis=dict(tickangle=-35, gridcolor=TOKENS["border"], automargin=True),
                    margin=dict(l=50, r=55, t=8, b=8),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
                )
                fig_pareto.update_yaxes(title_text="Pay (%)", secondary_y=False, range=[0, max(25, float(top20["share_pct"].max()) * 1.2)], automargin=True)
                fig_pareto.update_yaxes(title_text="Kümülatif (%)", secondary_y=True, range=[0, 105], automargin=True)
                _clickable_chart(
                    fig_pareto,
                    key="click_competition_pareto",
                    resolve=point_value_by_index(top20["operator_name"].tolist()),
                    target="filter_operators",
                    allowed=available_operators,
                )
                _click_hint()

    with cm_right:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">İl Bazlı Rekabet Yoğunlaşması (HHI)</div>', unsafe_allow_html=True)
            st.markdown('<div class="chart-subcaption">Soket hacmi yüksek ilk 15 ilde piyasa yoğunlaşması</div>', unsafe_allow_html=True)
            if not prov_conc_df.empty:
                top_pc = prov_conc_df[prov_conc_df["meets_sample_threshold"]].head(15).sort_values("hhi", ascending=True)
                fig_hhi = px.bar(
                    top_pc,
                    x="hhi",
                    y="province_name",
                    orientation="h",
                    color="hhi",
                    color_continuous_scale=[[0, TOKENS["secondary_teal"]], [0.5, TOKENS["primary_teal"]], [1, TOKENS["primary_navy"]]],
                    hover_data={"top1_operator": True, "top1_share_pct": ":.1f", "cr4_pct": ":.1f", "operator_count": True},
                    labels={"province_name": "", "hhi": "İl HHI"},
                )
                fig_hhi.add_vline(x=1500, line_dash="dash", line_color=TOKENS["text_secondary"])
                fig_hhi.add_vline(x=2500, line_dash="dot", line_color=TOKENS["warning"])
                apply_plotly_theme(fig_hhi, height=360)
                fig_hhi.update_layout(coloraxis_showscale=False, margin=dict(l=60, r=10, t=8, b=8))
                fig_hhi.update_yaxes(automargin=True)
                _clickable_chart(
                    fig_hhi,
                    key="click_competition_hhi",
                    resolve=point_value_by_index(top_pc["province_name"].tolist()),
                    target="filter_provinces",
                    allowed=available_provinces,
                )
                _click_hint()

    with st.container(border=True):
        st.markdown('<div class="chart-heading">İl Bazlı Yoğunlaşma Tablosu ve Yorum Notları</div>', unsafe_allow_html=True)
        if not prov_conc_df.empty:
            st.dataframe(
                prov_conc_df[
                    ["province_name", "unique_stations", "unique_sockets", "operator_count", "top1_operator", "top1_share_pct", "cr4_pct", "hhi", "hhi_band"]
                ],
                width="stretch",
                hide_index=True,
                column_config={
                    "province_name": st.column_config.TextColumn("İl"),
                    "unique_stations": st.column_config.NumberColumn("İstasyon", format="%d"),
                    "unique_sockets": st.column_config.NumberColumn("Soket", format="%d"),
                    "operator_count": st.column_config.NumberColumn("Operatör", format="%d"),
                    "top1_operator": st.column_config.TextColumn("Lider Operatör"),
                    "top1_share_pct": st.column_config.NumberColumn("Lider Payı (%)", format="%.1f"),
                    "cr4_pct": st.column_config.NumberColumn("CR4 (%)", format="%.1f"),
                    "hhi": st.column_config.NumberColumn("HHI", format="%.1f"),
                    "hhi_band": st.column_config.TextColumn("Yapısal Bant"),
                },
            )
        st.caption(
            "Yorum Notu: HHI ve CR4/CR8 göstergeleri yalnızca kayıtlı fiziksel altyapı dağılımına dayanır ve "
            "fiili şarj enerjisi satışı veya ciro pazar payını göstermez. Betimleyici yoğunlaşma eşikleri (<1.500 / 1.500–2.500 / >2.500) "
            "düzenleyici rekabet ihlali bulgusu anlamına gelmez; küçük illerde az sayıda istasyon yüksek HHI üretebilir."
        )


# ==============================================================================
# SAYFA 5: GÜÇ VE TEKNOLOJİ ANALİZİ
# ==============================================================================
elif active_page == "Güç ve Teknoloji":
    _render_scope_notice()
    if filtered_df.empty:
        st.info("Seçili kapsamda soket bulunamadı. Filtreleri gevşetmeyi deneyin.")
        st.stop()
    pt_summary, sck_tier_df, stn_tier_df = compute_power_technology_summary(filtered_df)
    subtype_info = compute_connector_subtype_analytics(filtered_df)

    pk1 = st.columns(3, gap="medium")
    pk1[0].metric(
        "Toplam Kurulu Anma Gücü (kW*)",
        f"{_fmt_tr_float(pt_summary['total_socket_power_kw'], 1)} kW*",
        delta=f"Geçerli {_fmt_tr_int(pt_summary['valid_power_sockets'])} soket toplamı",
        delta_color="off",
        delta_arrow="off",
        help="Kaynak EPDK cevabındaki sayısal güç değerleri kW varsayılmıştır; eşzamanlı şebeke bağlantı gücü değildir.",
    )
    pk1[1].metric(
        "Soket Başına Ortalama Güç",
        f"{_fmt_tr_float(pt_summary['avg_valid_power_kw'], 1)} kW*",
        delta=f"Medyan: {_fmt_tr_float(pt_summary['median_valid_power_kw'], 1)} kW* · Maks: {_fmt_tr_float(pt_summary['max_valid_power_kw'], 0)} kW*",
        delta_color="off",
        delta_arrow="off",
    )
    pk1[2].metric(
        "DC Hızlı Şarj (DC ≥ 50 kW*)",
        _fmt_tr_int(pt_summary["fast_dc_sockets_ge50"]),
        delta=f"DC ultra hızlı (≥150 kW*): {_fmt_tr_int(pt_summary['ultra_fast_sockets_ge150'])} · Pay: %{_fmt_tr_float(pt_summary['fast_share_valid_pct'], 1)}",
        delta_color="off",
        delta_arrow="off",
        help="Yalnızca DC sınıflı ve geçerli güç değerine sahip soketler DC hızlı şarj olarak sayılır.",
    )

    pk2 = st.columns(3, gap="medium")
    pk2[0].metric(
        "İstasyon Güç Yoğunluğu (Ort.)",
        f"{_fmt_tr_float(pt_summary['avg_station_power_kw'], 1)} kW*",
        delta=f"Medyan: {_fmt_tr_float(pt_summary['median_station_power_kw'], 1)} kW* · ≥150 kW* tesis: {_fmt_tr_int(pt_summary['stations_ge_150kw'])}",
        delta_color="off",
        delta_arrow="off",
    )
    pk2[1].metric(
        "AC / DC Teknoloji Oranı",
        f"%{_fmt_tr_float(100.0 - float(pt_summary.get('dc_share_pct') or 0.0), 1)} AC / %{_fmt_tr_float(pt_summary.get('dc_share_pct'), 1)} DC",
        delta=f"AC ≥ 22 kW*: {_fmt_tr_int(pt_summary.get('ac_ge_22_sockets', 0))} soket",
        delta_color="off",
        delta_arrow="off",
    )
    pk2[2].metric(
        "Eksik / Çelişkili Kayıtlar",
        _fmt_tr_int((pt_summary.get("conflicting_type_sockets_count") or 0) + (pt_summary.get("unknown_type_sockets_count") or 0)),
        delta=f"Güç eksik: {_fmt_tr_int(pt_summary.get('missing_power_sockets', 0))} · Güç çelişkisi: {_fmt_tr_int(pt_summary.get('conflicting_power_sockets', 0))}",
        delta_color="off",
        delta_arrow="off",
    )

    pt_left, pt_right = st.columns(2, gap="medium")
    with pt_left:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Soket Alt Tipi Dağılımı (AC/DC)</div>', unsafe_allow_html=True)
            st.markdown('<div class="chart-subcaption">Gözlenen bağlantı alt tipleri (AC_TYPE2, DC_CCS, DC_CHADEMO vb.)</div>', unsafe_allow_html=True)
            sub_df = subtype_info["subtype_summary_df"]
            if not sub_df.empty:
                fig_sub = px.bar(
                    sub_df,
                    x="Alt Tip",
                    y="Soket Sayısı",
                    color="Akım Tipi",
                    barmode="stack",
                    color_discrete_map=AC_DC_COLOR_MAP,
                    hover_data={"Pay (%)": ":.2f", "Ort. Güç (kW*)": ":.1f", "Toplam Güç (kW*)": ":,.1f"},
                    labels={"Alt Tip": "Soket Alt Tipi", "Soket Sayısı": "Soket Sayısı"},
                )
                apply_plotly_theme(fig_sub, height=320)
                fig_sub.update_layout(legend=dict(title_text="", orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
                st.plotly_chart(fig_sub, width="stretch", theme=None, config=PLOTLY_CONFIG)
                st.dataframe(sub_df, width="stretch", hide_index=True)

    with pt_right:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Güç Segmentasyonu ve AC/DC Kırılımı</div>', unsafe_allow_html=True)
            st.markdown('<div class="chart-subcaption">Birbirinden ayrık kW* bantlarına göre tüm benzersiz soketlerin mutabakatı</div>', unsafe_allow_html=True)
            if not sck_tier_df.empty:
                fig_tier = px.bar(
                    sck_tier_df,
                    x="Güç Segmenti",
                    y="Soket Sayısı",
                    color="Akım Tipi",
                    barmode="stack",
                    color_discrete_map=AC_DC_COLOR_MAP,
                    labels={"Güç Segmenti": "", "Soket Sayısı": "Soket Sayısı", "Akım Tipi": "Tip"},
                )
                apply_plotly_theme(fig_tier, height=320)
                fig_tier.update_layout(
                    xaxis=dict(tickangle=-15),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
                )
                st.plotly_chart(fig_tier, width="stretch", theme=None, config=PLOTLY_CONFIG)

            if not stn_tier_df.empty:
                st.markdown('<div class="chart-heading" style="margin-top:8px;">İstasyon Güç Yoğunluğu Dilimleri</div>', unsafe_allow_html=True)
                fig_stn_tier = px.bar(
                    stn_tier_df,
                    x="İstasyon Güç Segmenti",
                    y="İstasyon Sayısı",
                    color_discrete_sequence=[TOKENS["primary_navy"]],
                    text="İstasyon Sayısı",
                    labels={"İstasyon Güç Segmenti": "İstasyon Toplam Gücü (kW*)", "İstasyon Sayısı": "İstasyon Sayısı"},
                )
                fig_stn_tier.update_traces(texttemplate="%{y:,.0f}", textposition="outside", cliponaxis=False)
                apply_plotly_theme(fig_stn_tier, height=250)
                st.plotly_chart(fig_stn_tier, width="stretch", theme=None, config=PLOTLY_CONFIG)

    mix_l, mix_r = st.columns(2, gap="medium")
    with mix_l:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Operatör Bazlı Teknoloji Karması (İlk 15)</div>', unsafe_allow_html=True)
            op_mix = subtype_info["operator_tech_mix_df"]
            if not op_mix.empty:
                st.dataframe(op_mix.head(15), width="stretch", hide_index=True)
    with mix_r:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">İl Bazlı Teknoloji Karması (İlk 15)</div>', unsafe_allow_html=True)
            prov_mix = subtype_info["province_tech_mix_df"]
            if not prov_mix.empty:
                st.dataframe(prov_mix.head(15), width="stretch", hide_index=True)

    with st.container(border=True):
        st.markdown('<div class="chart-heading">Gözlenen Ayrık Soket Güç Değerleri (İlk 20 Değer, kW*)</div>', unsafe_allow_html=True)
        obs_pwr = get_observed_power_distribution(filtered_df)
        if not obs_pwr.empty:
            top_vals = obs_pwr.groupby("Güç (kW)")["Soket Sayısı"].sum().nlargest(20).index
            obs_plot = obs_pwr[obs_pwr["Güç (kW)"].isin(top_vals)].copy()
            obs_plot["Güç Etiketi"] = obs_plot["Güç (kW)"].apply(lambda v: f"{_fmt_tr_float(v, 0 if float(v).is_integer() else 1)} kW")
            fig_obs = px.bar(
                obs_plot,
                x="Güç Etiketi",
                y="Soket Sayısı",
                color="Akım Tipi",
                barmode="stack",
                color_discrete_map=AC_DC_COLOR_MAP,
                labels={"Güç Etiketi": "Soket Gücü (kW*)", "Soket Sayısı": "Soket Sayısı"},
            )
            apply_plotly_theme(fig_obs, height=300)
            fig_obs.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
            st.plotly_chart(fig_obs, width="stretch", theme=None, config=PLOTLY_CONFIG)

        st.caption(
            "Varsayım Notu: AC veya çelişkili sınıflı soketler yüksek güç taşısalar dahi DC hızlı şarj sınıfına dahil edilmez. "
            "Kaynak API yanıtında birim açıkça belirtilmemiştir; kW sektör kabulü olarak kullanılmıştır. Veriler resmi mevzuat sınıfı iddiası taşımaz."
        )


# ==============================================================================
# SAYFA 6: İSTASYON ÖZELLİKLERİ (Halka Açık/Özel, Yeşil Şarj, Marka, EDAŞ)
# ==============================================================================
elif active_page == "İstasyon Özellikleri":
    _render_scope_notice()
    attr_tab = st.segmented_control(
        "İstasyon Niteliği Boyutu",
        options=[
            "Halka Açık / Özel",
            "Yeşil Şarj İstasyonları",
            "Marka Zekâsı",
            "Elektrik Dağıtım Şirketleri",
        ],
        default="Halka Açık / Özel",
        key="station_attr_tab",
    )
    if attr_tab is None:
        attr_tab = "Halka Açık / Özel"

    if attr_tab == "Halka Açık / Özel":
        svc_sum, svc_bk, svc_prov, svc_op = compute_service_type_analytics(filtered_df)
        sk = st.columns(4, gap="medium")
        sk[0].metric("Halka Açık İstasyon", _fmt_tr_int(svc_sum["public_stations"]), delta=f"Pay: %{_fmt_tr_float(svc_sum['public_station_pct'], 1)} · {_fmt_tr_int(svc_sum['public_sockets'])} soket", delta_color="off", delta_arrow="off")
        sk[1].metric("Özel İstasyon", _fmt_tr_int(svc_sum["private_stations"]), delta=f"Pay: %{_fmt_tr_float(svc_sum['private_station_pct'], 1)} · {_fmt_tr_int(svc_sum['private_sockets'])} soket", delta_color="off", delta_arrow="off")
        sk[2].metric("Bilinmeyen Erişim Türü", _fmt_tr_int(svc_sum["unknown_stations"]), delta=f"Pay: %{_fmt_tr_float(svc_sum['unknown_station_pct'], 1)}", delta_color="off", delta_arrow="off")
        sk[3].metric("Toplam Gözlenen İstasyon", _fmt_tr_int(svc_sum["total_stations"]), delta=f"{_fmt_tr_int(svc_sum['total_sockets'])} soket", delta_color="off", delta_arrow="off")

        c_a1, c_a2 = st.columns(2, gap="medium")
        with c_a1:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">Erişim Türüne Göre Altyapı ve Teknoloji</div>', unsafe_allow_html=True)
                st.dataframe(
                    svc_bk,
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "service_label": st.column_config.TextColumn("Erişim Türü"),
                        "station_count": st.column_config.NumberColumn("İstasyon", format="%d"),
                        "station_share_pct": st.column_config.NumberColumn("İstasyon Payı (%)", format="%.2f"),
                        "unique_sockets": st.column_config.NumberColumn("Soket", format="%d"),
                        "socket_share_pct": st.column_config.NumberColumn("Soket Payı (%)", format="%.2f"),
                        "ac_socket_count": st.column_config.NumberColumn("AC Soket", format="%d"),
                        "dc_socket_count": st.column_config.NumberColumn("DC Soket", format="%d"),
                        "dc_share_pct": st.column_config.NumberColumn("DC Oranı (%)", format="%.1f"),
                        "total_socket_power_kw": st.column_config.NumberColumn("Anma Gücü (kW*)", format="%.1f"),
                    },
                )
        with c_a2:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">İllere Göre Halka Açık / Özel Dağılımı (İlk 15)</div>', unsafe_allow_html=True)
                if not svc_prov.empty:
                    top_sp = svc_prov.head(15).melt(id_vars=["province_name"], value_vars=["Halka Açık", "Özel"], var_name="Tür", value_name="İstasyon")
                    fig_sp = px.bar(top_sp, x="province_name", y="İstasyon", color="Tür", barmode="stack", color_discrete_map={"Halka Açık": TOKENS["primary_teal"], "Özel": TOKENS["primary_navy"]})
                    apply_plotly_theme(fig_sp, height=300)
                    fig_sp.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
                    _clickable_chart(
                        fig_sp,
                        key="click_service_provinces",
                        resolve=point_value_by_index(svc_prov.head(15)["province_name"].tolist()),
                        target="filter_provinces",
                        allowed=available_provinces,
                    )
                    _click_hint()

        with st.container(border=True):
            st.markdown('<div class="chart-heading">Operatör Bazlı Halka Açık / Özel Dağılımı (İlk 25)</div>', unsafe_allow_html=True)
            if not svc_op.empty:
                st.dataframe(svc_op.head(25), width="stretch", hide_index=True)
            st.caption("Not: Özel sınıflı istasyonlar kamuya açık erişilebilir altyapı olarak değerlendirilmez.")

    elif attr_tab == "Yeşil Şarj İstasyonları":
        gr_sum, gr_bk, gr_prov, gr_op = compute_green_station_analytics(filtered_df)
        gk = st.columns(4, gap="medium")
        gk[0].metric("Kaynak Beyanlı Yeşil İstasyon", _fmt_tr_int(gr_sum["green_stations"]), delta=f"{_fmt_tr_int(gr_sum['green_sockets'])} soket", delta_color="off", delta_arrow="off")
        gk[1].metric("Yeşil Olmayan İstasyon", _fmt_tr_int(gr_sum["non_green_stations"]), delta="Kaynak beyanı: HAYIR", delta_color="off", delta_arrow="off")
        gk[2].metric("Bilinmeyen Sınıflandırma", _fmt_tr_int(gr_sum["unknown_stations"]), delta="Eksik veya tanımsız", delta_color="off", delta_arrow="off")
        gk[3].metric("Yeşil İstasyon Oranı (Tüm Ağ)", f"%{_fmt_tr_float(gr_sum['green_share_all_pct'], 1)}", delta=f"Bilinen payda ({_fmt_tr_int(gr_sum['green_stations'] + gr_sum['non_green_stations'])}): %{_fmt_tr_float(gr_sum['green_share_known_pct'], 1)}", delta_color="off", delta_arrow="off")

        gm_l, gm_r = st.columns([1.45, 1], gap="medium")
        with gm_l:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">İl Bazlı Yeşil İstasyon Haritası (Kaynak Beyanlı)</div>', unsafe_allow_html=True)
                gj_path = Path(__file__).resolve().parent / "data" / "reference" / "tr_provinces_81.geojson"
                gj = _cached_turkey_geojson(str(gj_path), gj_path.stat().st_mtime_ns if gj_path.exists() else 0)
                fig_gr_map = build_province_choropleth(gr_prov, geojson=gj, metric_label="Yeşil İstasyon", metric_col="green_stations", compact=True)
                _clickable_chart(
                    fig_gr_map,
                    key="click_green_map",
                    resolve=point_value_by_location(PROVINCE_CODE_TO_NAME),
                    target="filter_provinces",
                    allowed=available_provinces,
                )
                _click_hint()
        with gm_r:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">Operatör Bazlı Yeşil İstasyon Karşılaştırması (İlk 15)</div>', unsafe_allow_html=True)
                if not gr_op.empty:
                    top_go = gr_op.head(15).copy()
                    top_go["Kısa"] = top_go["operator_name"].apply(_shorten_operator_label)
                    fig_go = px.bar(top_go, x="Yeşil (Kaynak Beyanlı)", y="Kısa", orientation="h", color_discrete_sequence=[TOKENS["secondary_teal"]], hover_name="operator_name", hover_data={"Kısa": False, "Toplam İstasyon": True, "Yeşil Oranı (%)": True}, labels={"Kısa": ""})
                    apply_plotly_theme(fig_go, height=340)
                    fig_go.update_layout(yaxis=dict(autorange="reversed"))
                    _clickable_chart(
                        fig_go,
                        key="click_green_operators",
                        resolve=point_value_by_index(top_go["operator_name"].tolist()),
                        target="filter_operators",
                        allowed=available_operators,
                    )
                    _click_hint()
        st.caption("Açıklama: Bu sınıflandırma EPDK kaynak beyanına (yesilSarjIstasyonuMu) dayanır; doğrulanmış yenilenebilir elektrik tüketimi, fiili karbon tasarrufu veya emisyon azaltımı anlamına gelmez.")

    elif attr_tab == "Marka Zekâsı":
        br_meta, br_df, br_prov, br_op = compute_brand_analytics(filtered_df)
        bk = st.columns(4, gap="medium")
        bk[0].metric("Tekil İstasyon Markası", _fmt_tr_int(br_meta["normalized_unique"]), delta=f"Ham yazım: {_fmt_tr_int(br_meta['raw_unique'])} · Birleşen harf grubu: {br_meta['merged_case_groups']}", delta_color="off", delta_arrow="off")
        bk[1].metric("Bilinmeyen Marka İstasyon", _fmt_tr_int(br_meta["unknown_stations"]), delta="Eksik değerler korunur", delta_color="off", delta_arrow="off")
        if not br_df.empty:
            top_b = br_df[br_df["brand_canonical"] != "Bilinmiyor"].iloc[0] if (br_df["brand_canonical"] != "Bilinmiyor").any() else br_df.iloc[0]
            bk[2].metric("En Yaygın İstasyon Markası", str(top_b["brand_canonical"]), delta=f"{_fmt_tr_int(top_b['unique_stations'])} istasyon (%{_fmt_tr_float(top_b['station_share_pct'], 1)})", delta_color="off", delta_arrow="off")
            bk[3].metric("Lider Marka Soket Sayısı", _fmt_tr_int(top_b["unique_sockets"]), delta=f"{_fmt_tr_int(top_b['provinces_served'])} il · DC: %{_fmt_tr_float(top_b['dc_share_pct'], 1)}", delta_color="off", delta_arrow="off")

        bc1, bc2 = st.columns([1.2, 1], gap="medium")
        with bc1:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">En Yaygın İstasyon Markaları (İlk 15)</div>', unsafe_allow_html=True)
                top15_b = br_df.head(15).copy()
                fig_br = px.bar(top15_b, x="unique_stations", y="brand_canonical", orientation="h", color="dc_share_pct", color_continuous_scale=[[0, TOKENS["secondary_teal"]], [1, TOKENS["primary_navy"]]], hover_data={"unique_sockets": True, "provinces_served": True, "operator_count": True}, labels={"brand_canonical": "", "unique_stations": "İstasyon Sayısı", "dc_share_pct": "DC %"})
                apply_plotly_theme(fig_br, height=340)
                fig_br.update_layout(yaxis=dict(autorange="reversed"))
                st.plotly_chart(fig_br, width="stretch", theme=None, config=PLOTLY_CONFIG)
        with bc2:
            with st.container(border=True):
                st.markdown('<div class="chart-heading">Marka – Operatör İlişkileri (İlk 20)</div>', unsafe_allow_html=True)
                st.dataframe(br_op.head(20), width="stretch", hide_index=True, column_config={"brand_canonical": st.column_config.TextColumn("Marka"), "operator_name": st.column_config.TextColumn("Operatör"), "unique_stations": st.column_config.NumberColumn("İstasyon", format="%d")})
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Marka Özet Tablosu ve İl Dağılımı</div>', unsafe_allow_html=True)
            st.dataframe(br_df.head(50), width="stretch", hide_index=True)
            st.caption("Not: Yalnızca boşluk ve Türkçe büyük/küçük harf tutarsızlıkları muhafazakâr biçimde birleştirilmiştir; istasyon markaları şarj cihazı üreticisini temsil etmez.")

    else:
        ed_df, ed_prov, ed_op = compute_distribution_company_analytics(filtered_df)
        ek = st.columns(4, gap="medium")
        ek[0].metric("Dağıtım Şirketi Sayısı", _fmt_tr_int(len(ed_df)), delta="Geçerli lisans numarası ile gruplu", delta_color="off", delta_arrow="off")
        if not ed_df.empty:
            top_e = ed_df.iloc[0]
            ek[1].metric("En Yüksek İstasyon Payı", f"%{_fmt_tr_float(top_e['station_share_pct'], 1)}", delta=_shorten_operator_label(top_e["distribution_company"], 30), delta_color="off", delta_arrow="off")
            ek[2].metric("Lider Bölge Kurulu Anma Gücü", f"{_fmt_tr_float(top_e['total_socket_power_kw'], 1)} kW*", delta=f"{_fmt_tr_int(top_e['unique_sockets'])} soket", delta_color="off", delta_arrow="off")
            ek[3].metric("Lider Bölge Kapsamı", f"{_fmt_tr_int(top_e['provinces_served'])} il", delta=f"{_fmt_tr_int(top_e['operator_count'])} kayıtta görülen operatör", delta_color="off", delta_arrow="off")

        with st.container(border=True):
            st.markdown('<div class="chart-heading">Elektrik Dağıtım Şirketlerine Göre Altyapı (İlk 15)</div>', unsafe_allow_html=True)
            top15_e = ed_df.head(15).copy()
            top15_e["Kısa Ad"] = top15_e["distribution_company"].apply(lambda x: _shorten_operator_label(x, 30))
            fig_ed = px.bar(top15_e, x="unique_stations", y="Kısa Ad", orientation="h", color="total_socket_power_kw", color_continuous_scale=[[0, TOKENS["secondary_teal"]], [1, TOKENS["primary_navy"]]], hover_name="distribution_company", hover_data={"Kısa Ad": False, "license_no": True, "unique_sockets": True, "dc_share_pct": ":.1f", "provinces_served": True}, labels={"Kısa Ad": "", "unique_stations": "İstasyon Sayısı", "total_socket_power_kw": "Anma Gücü (kW*)"})
            apply_plotly_theme(fig_ed, height=340)
            fig_ed.update_layout(yaxis=dict(autorange="reversed"))
            st.plotly_chart(fig_ed, width="stretch", theme=None, config=PLOTLY_CONFIG)

        with st.container(border=True):
            st.markdown('<div class="chart-heading">Elektrik Dağıtım Şirketi Özet Tablosu</div>', unsafe_allow_html=True)
            st.dataframe(
                ed_df[["license_no", "distribution_company", "unique_stations", "station_share_pct", "unique_sockets", "ac_socket_count", "dc_socket_count", "total_socket_power_kw", "provinces_served", "operator_count"]],
                width="stretch",
                hide_index=True,
                column_config={
                    "license_no": st.column_config.TextColumn("Lisans No"),
                    "distribution_company": st.column_config.TextColumn("Elektrik Dağıtım Şirketi"),
                    "unique_stations": st.column_config.NumberColumn("İstasyon", format="%d"),
                    "station_share_pct": st.column_config.NumberColumn("İstasyon Payı (%)", format="%.2f"),
                    "unique_sockets": st.column_config.NumberColumn("Soket", format="%d"),
                    "ac_socket_count": st.column_config.NumberColumn("AC Soket", format="%d"),
                    "dc_socket_count": st.column_config.NumberColumn("DC Soket", format="%d"),
                    "total_socket_power_kw": st.column_config.NumberColumn("Anma Gücü (kW*)", format="%.1f"),
                    "provinces_served": st.column_config.NumberColumn("İl Sayısı", format="%d"),
                    "operator_count": st.column_config.NumberColumn("Operatör", format="%d"),
                },
            )
            st.caption("Uyarı: Anma gücü toplamları fiili elektrik tüketimi, eşzamanlı şebeke yükü veya mevcut şebeke bağlantı kapasitesi anlamına gelmez.")


# ==============================================================================
# SAYFA 6: TÜRKİYE HARİTASI
# ==============================================================================
elif active_page == "Türkiye Haritası":
    if filtered_df.empty:
        st.info("Seçili filtre kriterlerine uygun kayıt bulunamadı.")
    else:
        gj_path = Path(__file__).resolve().parent / "data" / "reference" / "tr_provinces_81.geojson"
        gj = _cached_turkey_geojson(str(gj_path), gj_path.stat().st_mtime_ns if gj_path.exists() else 0)

        with st.container(border=True):
            map_mode = st.segmented_control(
                "Harita Görünümü",
                options=["81 İl Koroplet Haritası", "İstasyon Konum Haritası"],
                default="81 İl Koroplet Haritası",
                key="turkey_map_mode",
            )
            if map_mode is None:
                map_mode = "81 İl Koroplet Haritası"

            if map_mode == "81 İl Koroplet Haritası":
                c_m1, c_m2 = st.columns([1.4, 1], gap="medium")
                with c_m1:
                    selected_metric_label = st.selectbox(
                        "Harita Ölçütü",
                        options=list(CHOROPLETH_METRICS.keys()),
                        index=0,
                        key="choropleth_metric_select",
                    )
                metric_col = CHOROPLETH_METRICS[selected_metric_label]["col"]

                map_df = province_summary_df.copy()
                if metric_col == "operator_sockets":
                    with c_m2:
                        op_choices = sorted(filtered_df["operator_name"].dropna().unique().tolist())
                        chosen_op = st.selectbox("Operatör Seçin", options=op_choices, index=0, key="map_operator_select")
                    presence = compute_operator_province_presence(filtered_df, chosen_op)
                    map_df = map_df.drop(columns=["operator_sockets"], errors="ignore").merge(
                        presence[["province_code", "unique_sockets"]].rename(columns={"unique_sockets": "operator_sockets"}),
                        on="province_code",
                        how="left",
                    )
                    map_df["operator_sockets"] = map_df["operator_sockets"].fillna(0).astype(int)
                    map_df["has_observed_infrastructure"] = map_df["operator_sockets"] > 0

                fig_choro = build_province_choropleth(
                    map_df,
                    geojson=gj,
                    metric_label=selected_metric_label,
                    metric_col=metric_col,
                    compact=False,
                )
                _clickable_chart(
                    fig_choro,
                    key="click_turkey_map",
                    resolve=point_value_by_location(PROVINCE_CODE_TO_NAME),
                    target="filter_provinces",
                    allowed=available_provinces,
                )
                _click_hint()
                st.caption("Kaynak: EPDK il verileri · Gri iller seçili kapsamda gözlenen kayıt bulunmadığını gösterir.")

                if is_dev_mode and dev_show_reconciliation and reconciliation["all_reconciled"]:
                    st.success(
                        f"Mutabakat: {_fmt_tr_int(reconciliation['regional_stations'])} + "
                        f"{_fmt_tr_int(reconciliation['unassigned_stations'])} = "
                        f"{_fmt_tr_int(reconciliation['national_stations'])} istasyon."
                    )
            else:
                station_map_df = build_station_map_frame(filtered_df)
                d_col1, d_col2 = st.columns([1.5, 1])
                with d_col1:
                    show_density = st.checkbox(
                        "0,20° Izgara Yoğunluk Görünümü",
                        value=False,
                        key="station_map_density_toggle",
                    )
                with d_col2:
                    st.caption(f"Haritalanan istasyon: {_fmt_tr_int(len(station_map_df))}")

                fig_stns = build_station_location_map(station_map_df, geojson=gj, show_density=show_density)
                st.plotly_chart(fig_stns, width="stretch", theme=None, config=PLOTLY_CONFIG)
                st.caption("Kaynak: EPDK koordinat verileri · İstasyon yoğunluğu kullanım talebi anlamına gelmez.")


# ==============================================================================
# SAYFA 8: TARİHSEL ANALİZ (Ulusal Eğilim, Operatör Gelişimi, İl Değişimi)
# ==============================================================================
elif active_page == "Tarihsel Analiz":
    st.info(
        "Bu görünüm doğrulanmış günlük arşivi kapsar (eksik günler sıfır sayılmaz). "
        "Net değişimler fiili fiziksel kurulum veya kapanış kanıtı değildir."
    )
    days = history.list_days()
    try:
        series = history.daily_series()
        if series.empty:
            st.info("Tarihsel analiz için henüz arşiv kaydı bulunmuyor.")
        else:
            avail_dates = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in series.loc[series["observation_available"], "date"]]
            with st.container(border=True):
                dr1, dr2 = st.columns(2, gap="medium")
                with dr1:
                    start_date = st.selectbox("Başlangıç Tarihi", options=avail_dates, index=0, key="hist_start_date")
                end_candidates = [d for d in avail_dates if d >= start_date]
                with dr2:
                    end_date = st.selectbox("Bitiş Tarihi", options=end_candidates, index=len(end_candidates) - 1, key="hist_end_date")

            sliced_series, hist_meta = compute_historical_range_summary(series, start_date=start_date, end_date=end_date)

            # Dönem Özeti KPI Kartları
            hk = st.columns(4, gap="medium")
            hk[0].metric("Net İstasyon Değişimi", f"{hist_meta['station_change']:+d}", delta=f"Oran: %{_fmt_tr_float(hist_meta['station_pct'], 2)}" if hist_meta["station_pct"] is not None else "Oran yok", delta_color="off", delta_arrow="auto" if hist_meta["station_change"] != 0 else "off")
            hk[1].metric("Net Soket Değişimi", f"{hist_meta['socket_change']:+d}", delta=f"Oran: %{_fmt_tr_float(hist_meta['socket_pct'], 2)}" if hist_meta["socket_pct"] is not None else "Oran yok", delta_color="off", delta_arrow="auto" if hist_meta["socket_change"] != 0 else "off")
            hk[2].metric("AC / DC Net Değişimi", f"{hist_meta['ac_change']:+d} AC / {hist_meta['dc_change']:+d} DC", delta=f"Gözlenen gün: {hist_meta['observed_days']} · Eksik: {hist_meta['missing_days']}", delta_color="off", delta_arrow="off")
            hk[3].metric("Kurulu Anma Gücü Değişimi", f"{_fmt_tr_float(hist_meta['power_change_kw'], 1)} kW*", delta=f"Oran: %{_fmt_tr_float(hist_meta['power_pct'], 2)}" if hist_meta["power_pct"] is not None else "-", delta_color="off", delta_arrow="auto" if hist_meta["power_change_kw"] != 0 else "off")

            # Günlük / Haftalık / Aylık / Yıllık Kapsam Durumu
            periods = hist_meta.get("periods", {})
            hp_cols = st.columns(4, gap="medium")
            for idx, p_name in enumerate(["Günlük", "Haftalık (≥7 Gün)", "Aylık (≥30 Gün)", "Yıllık (≥365 Gün)"]):
                p_info = periods.get(p_name, {})
                if p_info.get("supported"):
                    hp_cols[idx].metric(
                        p_name,
                        f"{p_info['socket_diff']:+d} soket",
                        delta=f"{p_info['ref_date']} → {p_info['target_date']} ({p_info['station_diff']:+d} ist.)",
                        delta_color="off",
                        delta_arrow="off",
                    )
                else:
                    hp_cols[idx].metric(p_name, "Kapsam Yetersiz", delta=p_info.get("reason", "Yeterli veri yok")[:46], delta_color="off", delta_arrow="off")

            hist_subview = st.segmented_control(
                "Tarihsel Alt Görünüm",
                options=["Ulusal Eğilim & İstasyon Farkı", "Operatör Gelişimi", "İl Bazlı Gözlenen Değişim"],
                default="Ulusal Eğilim & İstasyon Farkı",
                key="hist_subview_select",
            )
            if hist_subview is None:
                hist_subview = "Ulusal Eğilim & İstasyon Farkı"

            if hist_subview == "Ulusal Eğilim & İstasyon Farkı":
                hl, hr = st.columns(2, gap="medium")
                with hl:
                    with st.container(border=True):
                        st.markdown('<div class="chart-heading">İstasyon ve AC/DC Soket Eğilimi</div>', unsafe_allow_html=True)
                        fig_acdc_h = px.line(sliced_series, x="date", y=["ac_socket_count", "dc_socket_count", "station_count"], markers=True, color_discrete_map={"ac_socket_count": TOKENS["primary_teal"], "dc_socket_count": TOKENS["secondary_teal"], "station_count": TOKENS["primary_navy"]}, labels={"date": "Tarih", "value": "Adet", "variable": ""})
                        fig_acdc_h.for_each_trace(lambda tr: tr.update(name={"ac_socket_count": "AC Soket", "dc_socket_count": "DC Soket", "station_count": "İstasyon"}.get(tr.name, tr.name)))
                        fig_acdc_h.update_traces(connectgaps=False)
                        apply_plotly_theme(fig_acdc_h, height=320)
                        fig_acdc_h.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
                        st.plotly_chart(fig_acdc_h, width="stretch", theme=None, config=PLOTLY_CONFIG)
                with hr:
                    with st.container(border=True):
                        st.markdown('<div class="chart-heading">Toplam Anma Gücü Gelişimi (kW*)</div>', unsafe_allow_html=True)
                        fig_pw_h = px.line(sliced_series, x="date", y="total_power_kw", markers=True, color_discrete_sequence=[TOKENS["primary_navy"]], labels={"date": "Tarih", "total_power_kw": "Toplam Anma Gücü (kW*)"})
                        fig_pw_h.update_traces(connectgaps=False)
                        apply_plotly_theme(fig_pw_h, height=320)
                        st.plotly_chart(fig_pw_h, width="stretch", theme=None, config=PLOTLY_CONFIG)

                if len(days) >= 2:
                    with st.container(border=True):
                        st.markdown('<div class="chart-heading">İki Tarih Arası İstasyon Bazlı Gözlem Farkı</div>', unsafe_allow_html=True)
                        sel_c1, sel_c2 = st.columns(2, gap="medium")
                        with sel_c1:
                            old_day = st.selectbox("Önceki gözlem tarihi", days[:-1], index=len(days) - 2, key="hist_cmp_old")
                        later_days = [day for day in days if day > old_day]
                        with sel_c2:
                            new_day = st.selectbox("Sonraki gözlem tarihi", later_days, index=len(later_days) - 1, key="hist_cmp_new")
                        comparison = history.compare_days(old_day, new_day)
                        c1, c2, c3 = st.columns(3, gap="medium")
                        c1.metric("Yeni görülen istasyon", int((comparison["observation_status"] == "Yeni görüldü").sum()))
                        c2.metric("Son gözlemde görünmeyen", int((comparison["observation_status"] == "Son gözlemde görünmüyor").sum()))
                        c3.metric("Net kayıtlı soket değişimi", int(comparison["socket_count_change"].sum()))
                        st.dataframe(comparison.head(200), width="stretch", hide_index=True)

            elif hist_subview == "Operatör Gelişimi":
                op_days = list_operator_capable_days()
                if len(op_days) < 2:
                    st.info("Operatör bazlı tarihsel analiz için en az iki operatör etiketli günlük arşiv gereklidir.")
                else:
                    st.caption(f"Operatör arşivi kapsamı: `{op_days[0]}` – `{op_days[-1]}` ({len(op_days)} gün). Bu tarihten önceki eski arşivlerde operatör kimliği bulunmadığından geriye dönük kurgulanmaz.")
                    trend_df, top_op_names = compute_operator_daily_trend(op_days, top_n=8)
                    with st.container(border=True):
                        st.markdown('<div class="chart-heading">İlk 8 Operatörün Soket Pazar Payı Gelişimi (%)</div>', unsafe_allow_html=True)
                        if not trend_df.empty:
                            sub_tr = trend_df[trend_df["operator_name"].isin(top_op_names)].copy()
                            sub_tr["Operatör"] = sub_tr["operator_name"].apply(_shorten_operator_label)
                            fig_otr = px.line(sub_tr, x="date", y="share_pct", color="Operatör", markers=True, labels={"date": "Tarih", "share_pct": "Soket Payı (%)"})
                            apply_plotly_theme(fig_otr, height=340)
                            st.plotly_chart(fig_otr, width="stretch", theme=None, config=PLOTLY_CONFIG)

                    with st.container(border=True):
                        st.markdown('<div class="chart-heading">Operatör Büyüme, Pay ve Sıralama Değişimi</div>', unsafe_allow_html=True)
                        oc1, oc2 = st.columns(2, gap="medium")
                        with oc1:
                            op_old = st.selectbox("Başlangıç Günü (Operatörlü)", op_days[:-1], index=0, key="hist_op_old")
                        later_op = [d for d in op_days if d > op_old]
                        with oc2:
                            op_new = st.selectbox("Bitiş Günü", later_op, index=len(later_op) - 1, key="hist_op_new")
                        op_growth = compute_operator_historical_growth(op_old, op_new)
                        if op_growth.get("supported"):
                            g_tbl = op_growth["table"]
                            st.dataframe(
                                g_tbl[["operator_name", "operator_license_no", "stations_old", "stations_new", "station_change", "sockets_old", "sockets_new", "socket_change", "socket_pct_change", "share_old_pct", "share_new_pct", "share_change_pp", "rank_old", "rank_new", "rank_change", "power_change_kw"]],
                                width="stretch",
                                hide_index=True,
                                column_config={
                                    "operator_name": st.column_config.TextColumn("Operatör"),
                                    "operator_license_no": st.column_config.TextColumn("Lisans No"),
                                    "stations_old": st.column_config.NumberColumn("İst. (Baş)", format="%d"),
                                    "stations_new": st.column_config.NumberColumn("İst. (Son)", format="%d"),
                                    "station_change": st.column_config.NumberColumn("İst. Fark", format="%+d"),
                                    "sockets_old": st.column_config.NumberColumn("Soket (Baş)", format="%d"),
                                    "sockets_new": st.column_config.NumberColumn("Soket (Son)", format="%d"),
                                    "socket_change": st.column_config.NumberColumn("Soket Fark", format="%+d"),
                                    "socket_pct_change": st.column_config.NumberColumn("Büyüme (%)", format="%.2f"),
                                    "share_old_pct": st.column_config.NumberColumn("Pay Baş (%)", format="%.2f"),
                                    "share_new_pct": st.column_config.NumberColumn("Pay Son (%)", format="%.2f"),
                                    "share_change_pp": st.column_config.NumberColumn("Pay Fark (yp)", format="%+.2f"),
                                    "rank_old": st.column_config.NumberColumn("Sıra Baş", format="%.0f"),
                                    "rank_new": st.column_config.NumberColumn("Sıra Son", format="%.0f"),
                                    "rank_change": st.column_config.NumberColumn("Sıra Değişimi", format="%+.0f"),
                                    "power_change_kw": st.column_config.NumberColumn("Güç Fark (kW*)", format="%+.1f"),
                                },
                            )

            else:
                if len(days) < 2:
                    st.info("İl bazlı tarihsel karşılaştırma için en az iki günlük arşiv gereklidir.")
                else:
                    with st.container(border=True):
                        pc1, pc2 = st.columns(2, gap="medium")
                        with pc1:
                            p_old = st.selectbox("İl Karşılaştırma Başlangıcı", days[:-1], index=0, key="hist_prov_old")
                        later_p = [d for d in days if d > p_old]
                        with pc2:
                            p_new = st.selectbox("İl Karşılaştırma Bitişi", later_p, index=len(later_p) - 1, key="hist_prov_new")
                        p_comp, p_meta = compute_province_historical_comparison(p_old, p_new)
                        top_pg = p_comp.head(15)
                        if not top_pg.empty:
                            fig_pg = px.bar(top_pg, x="province_name", y="socket_net_change", color_discrete_sequence=[TOKENS["primary_teal"]], labels={"province_name": "İl", "socket_net_change": "Net Soket Değişimi"})
                            apply_plotly_theme(fig_pg, height=300)
                            st.plotly_chart(fig_pg, width="stretch", theme=None, config=PLOTLY_CONFIG)
                        st.dataframe(p_comp, width="stretch", hide_index=True)
                        st.caption(
                            f"Not: İl eşleştirmesi istasyonun sabit konum boyutuna (`stations_dim.csv`) dayanır (eşleşmeyen eski: {p_meta['unmatched_old']}, yeni: {p_meta['unmatched_new']}); "
                            "güncel ticari nitelikler (hizmet türü, yeşil beyan vb.) geçmiş tarihlere yansıtılmaz."
                        )
    except (OSError, ValueError, KeyError):
        st.error("Geçmiş arşiv verileri şu anda okunamıyor.")

    st.divider()
    render_lifecycle_section()


# ==============================================================================
# SAYFA 8: VERİ KALİTESİ
# ==============================================================================
elif active_page == "Yatırım Senaryoları":
    render_investment_page(enriched_validated_df, snapshot_meta)

elif active_page == "Elektrikli Araç Pazarı":
    render_market_demo_page()

elif active_page == "Global Pazar Analizi":
    render_global_market_page()

elif active_page == "Pazar ve Talep Tahmini":
    render_forecast_page()

else:
    q_cols = st.columns(4, gap="medium")
    q_cols[0].metric("Toplam Benzersiz İstasyon", _fmt_tr_int(geo_quality["total_unique_stations"]))
    q_cols[1].metric("İl Eşleşme Kapsamı", f"%{_fmt_tr_float(geo_quality['province_coverage_pct'], 1)}")
    q_cols[2].metric(
        "İl Bilgisi Eksik / Belirsiz",
        _fmt_tr_int(geo_quality["unmatched_stations"] + geo_quality["ambiguous_stations"]),
    )
    q_cols[3].metric(
        "Gözlem Durumu",
        "Güncel" if freshness else "Güncel değil",
        delta=ts_display or "Tarih yok",
        delta_color="off",
        delta_arrow="off",
    )

    with st.container(border=True):
        st.markdown('<div class="chart-heading">Filtrelenmiş İstasyon ve Soket Kayıtları</div>', unsafe_allow_html=True)
        st.markdown('<div class="chart-subcaption">Performans amacıyla seçili kapsamdaki ilk 200 kayıt listelenmektedir.</div>', unsafe_allow_html=True)
        display_cols = [
            c for c in [
                "station_id",
                "station_name",
                "province_name",
                "socket_id",
                "operator_name",
                "socket_type_normalized",
                "power_kw_normalized",
                "service_type",
                "is_green_station",
            ]
            if c in filtered_df.columns
        ]
        st.dataframe(
            filtered_df[display_cols].head(200),
            width="stretch",
            hide_index=True,
            column_config={
                "station_id": st.column_config.TextColumn("İstasyon ID"),
                "station_name": st.column_config.TextColumn("İstasyon Adı"),
                "province_name": st.column_config.TextColumn("İl"),
                "socket_id": st.column_config.TextColumn("Soket ID"),
                "operator_name": st.column_config.TextColumn("Operatör"),
                "socket_type_normalized": st.column_config.TextColumn("Akım Tipi"),
                "power_kw_normalized": st.column_config.NumberColumn("Güç (kW*)", format="%.1f"),
                "service_type": st.column_config.TextColumn("Hizmet Şekli"),
                "is_green_station": st.column_config.TextColumn("Yeşil İstasyon"),
            },
        )
        st.caption("Kaynak: EPDK · İlçe verisi yetkili ulusal referans olmadan türetilmez.")

page_capture = end_capture()
if page_capture is not None:
    render_page_pdf_controls(
        slot=pdf_action_slot,
        active_page=active_page,
        page_title_tr=PAGE_TITLES[active_page],
        capture=page_capture,
        ts_display=ts_display,
        snapshot_meta=snapshot_meta,
        global_filter_descriptions=_active_filter_labels(),
    )

# Ana sayfa geçişlerinde elektrikli araç şarj animasyonu (yalnızca görsel geçiş; veri yenilemez)
render_ev_tab_transition(duration_ms=DEFAULT_TRANSITION_DURATION_MS)
