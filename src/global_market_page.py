"""Global Spatial Market Intelligence page (`Global Pazar Analizi` / `Global Market Intelligence`).

Consumes only validated local global snapshots (`data/global/`) via cached loaders
keyed by `compute_global_data_signature()`. Issues zero live network calls.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.global_intelligence import (
    POWERTRAIN_OPTIONS,
    VEHICLE_CATEGORIES,
    GlobalIntelligenceBundle,
    build_siemens_project_table,
    compute_global_data_signature,
    compute_spatial_economics_table,
    get_comparable_charging_series,
    get_comparable_vehicle_series,
    get_iea_projections_table,
    get_national_register_details,
    load_global_intelligence_bundle,
)
from src.ui_theme import CHOROPLETH_TEAL_SCALE, PLOTLY_CONFIG, TOKENS, apply_plotly_theme

_MAP_METRICS: Dict[str, Dict[str, str]] = {
    "ev_stock": {
        "label": "EV Parkı (Adet)",
        "unit": "Araç",
        "kind": "int",
        "source_col": "ev_stock_source",
    },
    "evs_per_1000_inhabitants": {
        "label": "1.000 Kişi Başına EV",
        "unit": "Araç / 1.000 kişi",
        "kind": "float1",
        "source_col": "ev_stock_source",
    },
    "public_charging_points": {
        "label": "Kamuya Açık Şarj Noktası",
        "unit": "Şarj noktası (EVSE)",
        "kind": "int",
        "source_col": "charging_source",
    },
    "charging_points_per_100k_inhabitants": {
        "label": "100.000 Kişi Başına Şarj Noktası",
        "unit": "Nokta / 100.000 kişi",
        "kind": "float1",
        "source_col": "charging_source",
    },
    "evs_per_charging_point": {
        "label": "Şarj Noktası Başına EV",
        "unit": "EV / Şarj noktası",
        "kind": "float1",
        "source_col": "ev_stock_source",
    },
    "ev_sales": {
        "label": "Yeni EV Satışları",
        "unit": "Araç",
        "kind": "int",
        "source_col": "ev_sales_source",
    },
    "new_registrations": {
        "label": "Yeni EV Tescilleri (Avrupa)",
        "unit": "Araç",
        "kind": "int",
        "source_col": "registrations_source",
    },
    "ev_stock_share_pct": {
        "label": "EV Park Payı (%)",
        "unit": "%",
        "kind": "float2",
        "source_col": "ev_stock_source",
    },
    "electricity_demand_gwh": {
        "label": "Şarj Elektrik Tüketimi (GWh)",
        "unit": "GWh",
        "kind": "float1",
        "source_col": "ev_stock_source",
    },
    "gdp_per_capita_usd": {
        "label": "Kişi Başı GSYİH (USD)",
        "unit": "USD / kişi",
        "kind": "int",
        "source_col": "ev_stock_source",
    },
}

_SOURCE_DISPLAY_NAMES: Dict[str, str] = {
    "iea_global_ev": "IEA Global EV Data Explorer",
    "eurostat_ev": "Eurostat",
    "worldbank_wdi": "Dünya Bankası (WDI)",
    "uk_dft_evci": "Birleşik Krallık DfT (EVCI)",
    "de_bnetza": "Almanya Bundesnetzagentur",
    "fr_irve": "Fransa data.gouv.fr (IRVE)",
    "siemens_refs": "Siemens Kamu Duyuruları",
    "epdk_daily": "EPDK Günlük Kayıt",
    "epdk_monthly": "EPDK Aylık Rapor",
    "odmd_monthly": "ODMD Aylık Bülten",
}

_STATUS_LABELS_TR: Dict[str, str] = {
    "announced": "Duyurulan",
    "planned": "Planlanan",
    "ongoing": "Devam Eden",
    "completed": "Tamamlanan",
}

_ROLE_LABELS_TR: Dict[str, str] = {
    "equipment_supplier": "Ekipman Sağlayıcısı",
    "cpo_operator": "Şarj Ağı İşletmecisi",
    "fleet_customer": "Filo Müşterisi",
    "project_partner": "Proje Ortağı",
}


def _fmt_int(val: Any) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{int(round(float(val))):,}".replace(",", ".")


def _fmt_float(val: Any, decimals: int = 1) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{float(val):,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_by_kind(val: Any, kind: str) -> str:
    if kind == "int":
        return _fmt_int(val)
    if kind == "float2":
        return _fmt_float(val, 2)
    return _fmt_float(val, 1)


@st.cache_data(max_entries=2, show_spinner=False)
def _cached_global_bundle(data_sig: str) -> GlobalIntelligenceBundle:
    del data_sig  # Cache key dependency
    return load_global_intelligence_bundle()


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_spatial_table(
    data_sig: str,
    year: int,
    vehicle_category: str,
    powertrain: str,
    region_filter: str,
) -> pd.DataFrame:
    bundle = _cached_global_bundle(data_sig)
    return compute_spatial_economics_table(
        bundle,
        year=year,
        vehicle_category=vehicle_category,
        powertrain=powertrain,
        region_filter=region_filter,
    )


def _available_historical_years(bundle: GlobalIntelligenceBundle) -> List[int]:
    years: set[int] = set()
    for df in (bundle.iea_df, bundle.eurostat_df):
        if not df.empty:
            hist = df[df["observation_type"] == "historical_observed"]
            for p in hist["observation_period"].dropna().astype(str):
                if len(p) >= 4 and p[:4].isdigit():
                    years.add(int(p[:4]))
    for df in (bundle.uk_dft_df, bundle.de_bnetza_df, bundle.fr_irve_df):
        if not df.empty:
            for p in df["observation_period"].dropna().astype(str):
                if len(p) >= 4 and p[:4].isdigit():
                    years.add(int(p[:4]))
    return sorted(years)


def _build_world_choropleth(
    spatial_df: pd.DataFrame,
    *,
    metric_col: str,
    metric_label: str,
    unit: str,
    year: int,
) -> go.Figure:
    """Builds an interactive world choropleth keeping missing countries neutrally shaded."""
    plot_df = spatial_df[spatial_df["iso3"].astype(str).str.len() == 3].copy()
    valid_df = plot_df[plot_df[metric_col].notna()].copy()

    fig = go.Figure()
    if not valid_df.empty:
        src_col = _MAP_METRICS[metric_col]["source_col"]
        valid_df["_source_name"] = valid_df[src_col].map(lambda s: _SOURCE_DISPLAY_NAMES.get(str(s), str(s)))
        valid_df["_formatted_val"] = valid_df[metric_col].map(
            lambda v: _fmt_by_kind(v, _MAP_METRICS[metric_col]["kind"])
        )
        fig.add_trace(
            go.Choropleth(
                locations=valid_df["iso3"],
                z=valid_df[metric_col],
                text=valid_df["country_name"],
                customdata=np.stack(
                    [valid_df["_formatted_val"], valid_df["_source_name"], valid_df["geographic_region"]],
                    axis=-1,
                ),
                colorscale=CHOROPLETH_TEAL_SCALE,
                marker_line_color="#FFFFFF",
                marker_line_width=0.6,
                colorbar=dict(
                    title=dict(text=unit, font=dict(size=11, color=TOKENS["text_secondary"])),
                    thickness=12,
                    len=0.72,
                    tickfont=dict(size=10.5, color=TOKENS["text_secondary"]),
                ),
                hovertemplate=(
                    "<b>%{text}</b> (%{customdata[2]})<br>"
                    f"{metric_label} ({year}): <b>%{{customdata[0]}}</b> {unit}<br>"
                    "Kaynak: %{customdata[1]}<extra></extra>"
                ),
            )
        )

    fig.update_geos(
        showframe=False,
        showcoastlines=True,
        coastlinecolor="#CBD5E1",
        showland=True,
        landcolor="#E2E8F0",
        showcountries=True,
        countrycolor="#FFFFFF",
        projection_type="natural earth",
        bgcolor="rgba(0,0,0,0)",
    )
    apply_plotly_theme(fig, height=400)
    fig.update_layout(margin=dict(l=4, r=4, t=12, b=4))
    return fig


def _render_national_registers(bundle: GlobalIntelligenceBundle) -> None:
    """Renders verified national charging register cards for DE, GB, FR without mixing units."""
    details = get_national_register_details(bundle)
    if not details:
        return

    with st.container(border=True):
        st.markdown('<div class="chart-heading">Ulusal Şarj Altyapısı Kayıtları (Almanya, Birleşik Krallık, Fransa)</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="chart-subcaption">Ülke kaynakları kendi resmi tanımlarını korur (EVSE şarj noktası vs. fiziksel cihaz); birbirinin yerine veya üzerine toplanmaz.</div>',
            unsafe_allow_html=True,
        )

        cols = st.columns(len(details), gap="medium")
        for col, (cc, info) in zip(cols, details.items()):
            with col:
                st.markdown(f"**{cc} — {info['source_name']}**")
                st.caption(f"Kayıt tarihi: {info['snapshot_date']}")
                if cc == "DE":
                    rows_df = pd.DataFrame(info["rows"])
                    pts_all = rows_df.loc[
                        (rows_df["metric_name"] == "charging_points") & (rows_df["charging_scope"] == "all_public"),
                        "metric_value",
                    ]
                    pts_dc = rows_df.loc[
                        (rows_df["metric_name"] == "charging_points") & (rows_df["charging_scope"] == "public_dc"),
                        "metric_value",
                    ]
                    cap = rows_df.loc[rows_df["metric_name"] == "installed_capacity_kw", "metric_value"]
                    st.metric(
                        "Aktif Şarj Noktası",
                        _fmt_int(pts_all.iloc[0]) if not pts_all.empty else "—",
                        delta=f"DC: {_fmt_int(pts_dc.iloc[0]) if not pts_dc.empty else '—'} · Güç: {_fmt_int(cap.iloc[0]) if not cap.empty else '—'} kW",
                        delta_color="off",
                        delta_arrow="off",
                    )
                    tiers = rows_df[rows_df["charging_scope"].str.startswith("power_")].copy()
                    if not tiers.empty:
                        tiers["Güç Sınıfı"] = tiers["charging_scope"].map(
                            {
                                "power_le_22kw": "≤ 22 kW",
                                "power_gt_22_to_lt_50kw": "> 22 – < 50 kW",
                                "power_50_to_lt_150kw": "50 – < 150 kW",
                                "power_ge_150kw": "≥ 150 kW",
                            }
                        )
                        st.dataframe(
                            tiers[["Güç Sınıfı", "metric_value"]].rename(columns={"metric_value": "Şarj Noktası"}),
                            width="stretch",
                            hide_index=True,
                        )
                elif cc == "GB":
                    rows_df = pd.DataFrame(info["chargers_rows"])
                    tot = rows_df.loc[rows_df["charging_scope"] == "all_public", "metric_value"]
                    fast = rows_df.loc[rows_df["charging_scope"] == "public_fast_ge_50kw", "metric_value"]
                    st.metric(
                        "Kamuya Açık EV Şarj Noktası",
                        _fmt_int(tot.iloc[0]) if not tot.empty else "—",
                        delta=f"50 kW+: {_fmt_int(fast.iloc[0]) if not fast.empty else '—'}",
                        delta_color="off",
                        delta_arrow="off",
                    )
                    bands = rows_df[rows_df["charging_scope"].str.contains("standard|rapid")].copy()
                    if not bands.empty:
                        bands["Güç Bandı"] = bands["charging_scope"].map(
                            {
                                "public_ac_standard_3_to_8kw": "Standart (3–<8 kW)",
                                "public_ac_standard_plus_8_to_50kw": "Standart+ (8–<50 kW)",
                                "public_rapid_50_to_150kw": "Hızlı (50–<150 kW)",
                                "public_ultra_rapid_ge_150kw": "Ultra Hızlı (≥ 150 kW)",
                            }
                        )
                        st.dataframe(
                            bands[["Güç Bandı", "metric_value"]].rename(columns={"metric_value": "EV Şarj Noktası"}),
                            width="stretch",
                            hide_index=True,
                        )
                elif cc == "FR":
                    rows_df = pd.DataFrame(info["rows"])
                    pts_all = rows_df.loc[
                        (rows_df["metric_name"] == "charging_points") & (rows_df["charging_scope"] == "all_public"),
                        "metric_value",
                    ]
                    pts_dc = rows_df.loc[
                        (rows_df["metric_name"] == "charging_points") & (rows_df["charging_scope"] == "public_dc"),
                        "metric_value",
                    ]
                    cap = rows_df.loc[rows_df["metric_name"] == "installed_capacity_kw", "metric_value"]
                    st.metric(
                        "Kayıtlı PDC Şarj Noktası",
                        _fmt_int(pts_all.iloc[0]) if not pts_all.empty else "—",
                        delta=f"DC: {_fmt_int(pts_dc.iloc[0]) if not pts_dc.empty else '—'} · Geçerli Güç: {_fmt_int(cap.iloc[0]) if not cap.empty else '—'} kW",
                        delta_color="off",
                        delta_arrow="off",
                    )
                    tiers = rows_df[rows_df["charging_scope"].str.startswith("power_")].copy()
                    if not tiers.empty:
                        tiers["Güç Sınıfı"] = tiers["charging_scope"].map(
                            {
                                "power_le_22kw": "≤ 22 kW",
                                "power_gt_22_to_lt_50kw": "> 22 – < 50 kW",
                                "power_50_to_lt_150kw": "50 – < 150 kW",
                                "power_ge_150kw": "≥ 150 kW",
                            }
                        )
                        st.dataframe(
                            tiers[["Güç Sınıfı", "metric_value"]].rename(columns={"metric_value": "Şarj Noktası"}),
                            width="stretch",
                            hide_index=True,
                        )
                st.caption(info["caveat"])


def render_global_market_page() -> None:
    """Renders the Global Market Intelligence & Spatial Economics page (`Global Pazar Analizi`)."""
    data_sig = compute_global_data_signature()
    bundle = _cached_global_bundle(data_sig)

    if bundle.coverage_df.empty:
        st.warning("Doğrulanmış küresel veri seti henüz bulunamadı. Yerel küresel arşiv oluşturulduğunda bu sayfa otomatik olarak dolacaktır.")
        return

    cov = bundle.coverage_df
    ev_market_count = int(cov["has_ev_market_data"].sum())
    infra_count = int(cov["has_charging_infrastructure_data"].sum())
    years = _available_historical_years(bundle)
    if not years:
        st.warning("Geçerli tarihsel gözlem yılı bulunamadı.")
        return

    default_year = 2024 if 2024 in years else years[-1]
    regions = ["Tüm Bölgeler"] + sorted(
        {
            str(r)
            for r in cov.loc[cov["has_ev_market_data"] | cov["has_charging_infrastructure_data"], "geographic_region"]
            if str(r).strip()
        }
    )

    # --------------------------------------------------------------------------
    # 1. Küresel Kapsam Özeti KPI Şeridi
    # --------------------------------------------------------------------------
    latest_iea_hist = (
        bundle.iea_df.loc[bundle.iea_df["observation_type"] == "historical_observed", "observation_period"].max()
        if not bundle.iea_df.empty
        else None
    )
    latest_eu_obs = bundle.eurostat_df["observation_period"].max() if not bundle.eurostat_df.empty else None

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    k1.metric(
        "EV Pazar Verili Ülke",
        _fmt_int(ev_market_count),
        delta="Doğrulanmış ulusal & IEA verileri",
        delta_color="off",
        delta_arrow="off",
    )
    k2.metric(
        "Şarj Altyapısı Verili Ülke",
        _fmt_int(infra_count),
        delta="EVSE / kamuya açık şarj noktası",
        delta_color="off",
        delta_arrow="off",
    )
    k3.metric(
        "Küresel Yıllık Seri Kapsamı",
        f"{years[0]} – {latest_iea_hist or years[-1]}",
        delta=f"Eurostat son yıl: {latest_eu_obs or '—'}",
        delta_color="off",
        delta_arrow="off",
    )
    k4.metric(
        "Otomatik Bulut Güncellemesi",
        "Onay Bekliyor",
        delta="Sayfa içi canlı API çağrısı kapalı",
        delta_color="off",
        delta_arrow="off",
    )

    # --------------------------------------------------------------------------
    # 2. Analiz Seçicileri
    # --------------------------------------------------------------------------
    metric_keys = list(_MAP_METRICS.keys())
    cat_keys = list(VEHICLE_CATEGORIES.keys())

    with st.container(border=True):
        c1, c2, c3, c4, c5 = st.columns([1.4, 1.8, 1.3, 1.1, 0.9], gap="medium")
        with c1:
            selected_region = st.selectbox("Bölge", options=regions, index=0, key="gm_region")
        with c2:
            selected_metric = st.selectbox(
                "Harita ve Sıralama Ölçütü",
                options=metric_keys,
                index=1,
                format_func=lambda k: _MAP_METRICS[k]["label"],
                key="gm_metric",
            )
        with c3:
            selected_cat = st.selectbox(
                "Araç Kategorisi",
                options=cat_keys,
                index=0,
                format_func=lambda k: VEHICLE_CATEGORIES[k]["label_tr"],
                key="gm_vehicle_cat",
            )
        with c4:
            selected_pt = st.selectbox(
                "Güç Aktarım Tipi",
                options=list(POWERTRAIN_OPTIONS),
                index=0,
                key="gm_powertrain",
            )
        with c5:
            selected_year = st.selectbox(
                "Gözlem Yılı",
                options=list(reversed(years)),
                index=list(reversed(years)).index(default_year),
                key="gm_year",
            )

    spatial_df = _cached_spatial_table(
        data_sig,
        int(selected_year),
        selected_cat,
        selected_pt,
        selected_region,
    )

    if spatial_df.empty:
        st.info("Seçili bölge ve ölçütler için doğrulanmış ülke verisi bulunamadı.")
        return

    # --------------------------------------------------------------------------
    # 3. Dünya Choropleth Haritası (60%) + Lider Piyasalar (40%)
    # --------------------------------------------------------------------------
    metric_meta = _MAP_METRICS[selected_metric]
    valid_metric_df = spatial_df[spatial_df[selected_metric].notna()].sort_values(selected_metric, ascending=False)

    map_col, rank_col = st.columns([1.5, 1.0], gap="medium")
    with map_col:
        with st.container(border=True):
            st.markdown(
                f'<div class="chart-heading">{metric_meta["label"]} — Küresel Dağılım ({selected_year})</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                '<div class="chart-subcaption">Gri ülkeler seçili yıl/kapsamda doğrulanmış veri eksikliğini gösterir (sıfır kabul edilmez).</div>',
                unsafe_allow_html=True,
            )
            fig_map = _build_world_choropleth(
                spatial_df,
                metric_col=selected_metric,
                metric_label=metric_meta["label"],
                unit=metric_meta["unit"],
                year=int(selected_year),
            )
            st.plotly_chart(fig_map, width="stretch", theme=None, config=PLOTLY_CONFIG)

    with rank_col:
        with st.container(border=True):
            st.markdown(
                f'<div class="chart-heading">Öne Çıkan Ülkeler ({selected_year})</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="chart-subcaption">Seçili kapsamda veri bulunan ülke sayısı: {len(valid_metric_df)}</div>',
                unsafe_allow_html=True,
            )
            if valid_metric_df.empty:
                st.info("Seçili yıl ve araç kategorisi için karşılaştırılabilir ülke verisi bulunmuyor.")
            else:
                top_n = valid_metric_df.head(12).iloc[::-1]
                fig_bar = px.bar(
                    top_n,
                    x=selected_metric,
                    y="country_name",
                    orientation="h",
                    color_discrete_sequence=[TOKENS["primary_teal"]],
                    labels={selected_metric: metric_meta["unit"], "country_name": "Ülke"},
                )
                apply_plotly_theme(fig_bar, height=380)
                fig_bar.update_layout(margin=dict(l=8, r=12, t=8, b=32))
                st.plotly_chart(fig_bar, width="stretch", theme=None, config=PLOTLY_CONFIG)

    # --------------------------------------------------------------------------
    # 4. Çoklu Ülke Karşılaştırması ve Türkiye Kıyaslaması
    # --------------------------------------------------------------------------
    available_cc = sorted(spatial_df["country_code"].unique().tolist())
    preferred_defaults = [c for c in ("TR", "DE", "GB", "FR", "NO", "CN", "US") if c in available_cc]
    if not preferred_defaults:
        preferred_defaults = available_cc[:5]

    with st.container(border=True):
        st.markdown('<div class="chart-heading">Çoklu Ülke Karşılaştırması ve Türkiye Konumlandırması</div>', unsafe_allow_html=True)
        selected_countries = st.multiselect(
            "Karşılaştırılacak Ülkeler",
            options=available_cc,
            default=preferred_defaults,
            format_func=lambda c: f"{(bundle.country_meta.get(c) or {}).get('name') or c} ({c})",
            key="gm_countries",
        )
        if not selected_countries:
            selected_countries = preferred_defaults

        comp_df = spatial_df[spatial_df["country_code"].isin(selected_countries)].copy()
        display_rows = []
        for _, r in comp_df.iterrows():
            display_rows.append(
                {
                    "Ülke": f"{r['country_name']} ({r['country_code']})",
                    "Bölge": r["geographic_region"],
                    "EV Parkı": _fmt_int(r["ev_stock"]),
                    "EV / 1.000 Kişi": _fmt_float(r["evs_per_1000_inhabitants"], 1),
                    "Kamuya Açık Şarj Noktası": _fmt_int(r["public_charging_points"]),
                    "Nokta / 100 bin Kişi": _fmt_float(r["charging_points_per_100k_inhabitants"], 1),
                    "EV / Şarj Noktası": _fmt_float(r["evs_per_charging_point"], 1),
                    "Yeni Satışlar": _fmt_int(r["ev_sales"]),
                    "Yeni Tesciller": _fmt_int(r["new_registrations"]),
                    "Kişi Başı GSYİH (USD)": _fmt_int(r["gdp_per_capita_usd"]),
                    "Park Kaynağı": _SOURCE_DISPLAY_NAMES.get(str(r["ev_stock_source"]), "—")
                    if pd.notna(r.get("ev_stock_source"))
                    else "—",
                }
            )
        st.dataframe(pd.DataFrame(display_rows), width="stretch", hide_index=True)
        st.caption(
            f"Not ({selected_year}): Tüm oranlar yalnızca aynı gözlem yılına ait eşleşen pay ve Dünya Bankası Nüfus/GSYİH paydaları ile hesaplanır; eksik gözlemler '—' olarak bırakılır."
        )

    # --------------------------------------------------------------------------
    # 5. Mekânsal Ekonomi (Saçılım Grafikleri)
    # --------------------------------------------------------------------------
    sc_col1, sc_col2 = st.columns(2, gap="medium")

    with sc_col1:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Kişi Başı GSYİH vs. EV Benimsenmesi</div>', unsafe_allow_html=True)
            st.markdown(
                '<div class="chart-subcaption">Gözlemsel ilişkiyi gösterir; korelasyon nedensellik anlamına gelmez.</div>',
                unsafe_allow_html=True,
            )
            sc1_df = spatial_df.dropna(subset=["gdp_per_capita_usd", "evs_per_1000_inhabitants"]).copy()
            if sc1_df.empty:
                st.info("Seçili yıl için eşleşen GSYİH ve EV parkı verisi bulunmuyor.")
            else:
                sc1_df["_highlight"] = np.where(
                    sc1_df["country_code"] == "TR",
                    "Türkiye",
                    np.where(sc1_df["country_code"].isin(selected_countries), "Seçili Piyasalar", "Diğer Ülkeler"),
                )
                fig_sc1 = px.scatter(
                    sc1_df,
                    x="gdp_per_capita_usd",
                    y="evs_per_1000_inhabitants",
                    color="_highlight",
                    text=np.where(sc1_df["country_code"].isin(selected_countries), sc1_df["country_code"], ""),
                    hover_name="country_name",
                    color_discrete_map={
                        "Türkiye": TOKENS["warning"],
                        "Seçili Piyasalar": TOKENS["primary_teal"],
                        "Diğer Ülkeler": "#94A3B8",
                    },
                    labels={
                        "gdp_per_capita_usd": "Kişi Başı GSYİH (USD)",
                        "evs_per_1000_inhabitants": "1.000 Kişi Başına EV",
                        "_highlight": "Grup",
                    },
                )
                fig_sc1.update_traces(textposition="top center", marker=dict(size=9, opacity=0.85))
                apply_plotly_theme(fig_sc1, height=340)
                st.plotly_chart(fig_sc1, width="stretch", theme=None, config=PLOTLY_CONFIG)

    with sc_col2:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">EV Parkı Büyümesi vs. Şarj Altyapısı Büyümesi</div>', unsafe_allow_html=True)
            st.markdown(
                '<div class="chart-subcaption">Yalnızca aynı kaynaktan ardışık yıl çiftine sahip ülkeler gösterilir (% yıllık değişim).</div>',
                unsafe_allow_html=True,
            )
            sc2_df = spatial_df.dropna(subset=["ev_stock_yoy_pct", "charging_points_yoy_pct"]).copy()
            if sc2_df.empty:
                st.info("Seçili yıl için eşleşen aynı kaynaklı yıllık büyüme çifti bulunmuyor.")
            else:
                sc2_df["_highlight"] = np.where(
                    sc2_df["country_code"] == "TR",
                    "Türkiye",
                    np.where(sc2_df["country_code"].isin(selected_countries), "Seçili Piyasalar", "Diğer Ülkeler"),
                )
                fig_sc2 = px.scatter(
                    sc2_df,
                    x="ev_stock_yoy_pct",
                    y="charging_points_yoy_pct",
                    color="_highlight",
                    text=np.where(sc2_df["country_code"].isin(selected_countries), sc2_df["country_code"], ""),
                    hover_name="country_name",
                    color_discrete_map={
                        "Türkiye": TOKENS["warning"],
                        "Seçili Piyasalar": TOKENS["primary_teal"],
                        "Diğer Ülkeler": "#94A3B8",
                    },
                    labels={
                        "ev_stock_yoy_pct": "EV Parkı Büyümesi (%)",
                        "charging_points_yoy_pct": "Kamuya Açık Şarj Noktası Büyümesi (%)",
                        "_highlight": "Grup",
                    },
                )
                fig_sc2.update_traces(textposition="top center", marker=dict(size=9, opacity=0.85))
                apply_plotly_theme(fig_sc2, height=340)
                st.plotly_chart(fig_sc2, width="stretch", theme=None, config=PLOTLY_CONFIG)

    # --------------------------------------------------------------------------
    # 6. Tarihsel Piyasa Gelişimi ve Şarj Altyapısı Teknolojisi
    # --------------------------------------------------------------------------
    hist_col1, hist_col2 = st.columns(2, gap="medium")

    with hist_col1:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Tarihsel EV Parkı Gelişimi (Gözlemlenen Yıllık Seri)</div>', unsafe_allow_html=True)
            st.markdown(
                '<div class="chart-subcaption">Yalnızca gerçekleşmiş tarihsel gözlemler çizilir; gelecek projeksiyonları ayrı tutulur.</div>',
                unsafe_allow_html=True,
            )
            hist_stock = get_comparable_vehicle_series(
                bundle,
                metric_family="ev_stock",
                vehicle_category=selected_cat,
                powertrain=selected_pt,
            )
            hist_sub = hist_stock[hist_stock["country_code"].isin(selected_countries)].copy()
            if hist_sub.empty:
                st.info("Seçili ülkeler ve araç kategorisi için tarihsel EV parkı verisi bulunmuyor.")
            else:
                hist_sub["Ülke"] = hist_sub["country_code"].map(
                    lambda c: (bundle.country_meta.get(c) or {}).get("name") or c
                )
                fig_hs = px.line(
                    hist_sub,
                    x="year",
                    y="value",
                    color="Ülke",
                    markers=True,
                    labels={"year": "Yıl", "value": "EV Parkı (Araç)"},
                )
                apply_plotly_theme(fig_hs, height=330)
                st.plotly_chart(fig_hs, width="stretch", theme=None, config=PLOTLY_CONFIG)

    with hist_col2:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Kamuya Açık Şarj Altyapısı Gelişimi</div>', unsafe_allow_html=True)
            st.markdown(
                '<div class="chart-subcaption">Seçili ülkeler için yavaş, hızlı ve ultra hızlı kamuya açık şarj noktaları (EVSE).</div>',
                unsafe_allow_html=True,
            )
            chg_hist = get_comparable_charging_series(bundle, geographic_level="country")
            chg_sub = chg_hist[chg_hist["country_code"].isin(selected_countries)].copy()
            if chg_sub.empty:
                st.info("Seçili ülkeler için kamuya açık şarj noktası serisi bulunmuyor.")
            else:
                chg_sub["Ülke"] = chg_sub["country_code"].map(
                    lambda c: (bundle.country_meta.get(c) or {}).get("name") or c
                )
                fig_ch = px.line(
                    chg_sub,
                    x="year",
                    y="value",
                    color="Ülke",
                    markers=True,
                    labels={"year": "Yıl", "value": "Şarj Noktası (EVSE)"},
                )
                apply_plotly_theme(fig_ch, height=330)
                st.plotly_chart(fig_ch, width="stretch", theme=None, config=PLOTLY_CONFIG)

    # Doğrulanmış Ulusal Kayıt Detayları (DE, GB, FR)
    _render_national_registers(bundle)

    # --------------------------------------------------------------------------
    # 7. Opsiyonel Küresel Görünüm: Siemens eMobility Kamu Proje Referansları
    # --------------------------------------------------------------------------
    with st.expander("Siemens eMobility Kamu Proje Referansları (Opsiyonel Küresel Görünüm)", expanded=False):
        siemens_df = build_siemens_project_table(bundle)
        if siemens_df.empty:
            st.info("Doğrulanmış Siemens kamu proje referansı bulunmuyor.")
        else:
            st.caption(
                "Yalnızca kamuya açık resmi Siemens basın bültenleri ve referans duyurularından derlenmiştir; eksiksiz müşteri portföyü veya gelir göstergesi değildir."
            )
            sf1, sf2 = st.columns(2, gap="medium")
            with sf1:
                status_opts = ["Tümü"] + sorted(siemens_df["project_status"].dropna().unique().tolist())
                sel_status = st.selectbox(
                    "Proje Durumu",
                    options=status_opts,
                    format_func=lambda s: "Tümü" if s == "Tümü" else _STATUS_LABELS_TR.get(s, s),
                    key="gm_siemens_status",
                )
            with sf2:
                sc_opts = ["Tümü"] + sorted(siemens_df["country_code"].dropna().unique().tolist())
                sel_s_cc = st.selectbox("Referans Ülkesi", options=sc_opts, key="gm_siemens_country")

            s_view = siemens_df.copy()
            if sel_status != "Tümü":
                s_view = s_view[s_view["project_status"] == sel_status]
            if sel_s_cc != "Tümü":
                s_view = s_view[s_view["country_code"] == sel_s_cc]

            show_cols = pd.DataFrame(
                {
                    "Ülke": s_view["country_name"] + " (" + s_view["country_code"] + ")",
                    "Müşteri / Ortak": s_view["customer_or_partner"],
                    "Proje Segmenti": s_view["role_type"].map(lambda r: _ROLE_LABELS_TR.get(str(r), str(r))),
                    "Teknoloji ve Kapsam": s_view["scope_summary"],
                    "Açıklanan Şarj Noktası": s_view["reported_charging_points"].map(_fmt_int),
                    "Proje Durumu": s_view["project_status"].map(lambda p: _STATUS_LABELS_TR.get(str(p), str(p))),
                    "Duyuru Tarihi": s_view["published_at"],
                    "Resmi Kaynak": s_view["source_url"],
                }
            )
            st.dataframe(
                show_cols,
                width="stretch",
                hide_index=True,
                column_config={"Resmi Kaynak": st.column_config.LinkColumn("Resmi Kaynak")},
            )

    # --------------------------------------------------------------------------
    # 8. Ayrıştırılmış Projeksiyonlar & Makro Bölge Özeti + Kaynak Güncelliği
    # --------------------------------------------------------------------------
    with st.expander("Metodoloji, Makro Bölge Toplamları, Projeksiyonlar ve Veri Güncelliği", expanded=False):
        st.markdown(
            "- **Kaynak Önceliği:** EV parkı ve yeni tescillerde Avrupa ülkeleri için resmi ulusal kayıtları derleyen `Eurostat` önceliklidir; küresel kapsamda `IEA` kullanılır ve çakışan kaynaklar asla toplanmaz.\n"
            "- **Birim Ayrımı:** `Yeni EV Satışları` (`IEA`), `Yeni EV Tescilleri` (`Eurostat`) ve `EV Parkı` ayrı tutulur. Şarj altyapısında istasyon, cihaz (`Birleşik Krallık evci9001`), şarj noktası (`EVSE`) ve EPDK soketleri karıştırılmaz.\n"
            "- **Almanya BNetzA Notu:** BNetzA kayıtlarındaki kurulum yılına göre dağılım yalnızca bugün aktif olan cihazların kuruluş yıllarını gösterir; tarihsel ulusal seri olarak yorumlanmaz.\n"
            "- **Otomatik Güncelleme Durumu:** Zamanlanmış bulut iş akışı (`global-data-updates.yml`) varsayılan olarak kapalıdır ve uzaktan etkinleştirilmemiştir; tüm grafikler yerelde doğrulanmış son anlık görüntülerden üretilir."
        )

        proj_df = get_iea_projections_table(bundle, vehicle_category=selected_cat, powertrain=selected_pt)
        if not proj_df.empty:
            st.markdown("**IEA 2035 Senaryo Projeksiyonları (Tarihsel Gözlemlerden Ayrıdır)**")
            p_show = proj_df[proj_df["metric_name"].str.startswith("ev_stock__")].head(20)[
                ["geographic_id", "observation_period", "metric_name", "vehicle_scope", "metric_value", "unit"]
            ].rename(
                columns={
                    "geographic_id": "Ülke / Makro Bölge",
                    "observation_period": "Hedef Yıl",
                    "metric_name": "Senaryo Ölçütü",
                    "vehicle_scope": "Araç Kapsamı",
                    "metric_value": "Projeksiyon Değeri",
                    "unit": "Birim",
                }
            )
            st.dataframe(p_show, width="stretch", hide_index=True)

        readiness_view = pd.DataFrame(
            [
                {
                    "Kaynak": _SOURCE_DISPLAY_NAMES.get(f["source_id"], f["source_id"]),
                    "Durum": f["status_label"],
                    "Son Gözlem": f["latest_observation_date"] or "—",
                    "Not": f["details"],
                }
                for f in bundle.freshness_rows
            ]
        )
        st.markdown("**Veri Kaynağı Güncellik Özeti**")
        st.dataframe(readiness_view, width="stretch", hide_index=True)
