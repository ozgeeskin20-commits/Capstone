"""Market & Demand Forecasting page (`Pazar ve Talep Tahmini` / `Market & Demand Forecasting`).

Consumes only validated local datasets (`data/market_demo/` and `data/global/`) via
signature-keyed cached loaders. Keeps dashboard rendering strictly read-only with zero live API calls.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.forecasting.evaluation import (
    ForecastRunResult,
    run_compatible_country_comparison,
    run_forecast_with_reconciliation,
)
from src.forecasting.series_catalog import (
    HORIZONS_BY_FREQ,
    ForecastSeriesSpec,
    compute_forecast_data_signature,
    compute_rolling_origin_plan,
    discover_forecast_series,
)
from src.ui_theme import PLOTLY_CONFIG, TOKENS, apply_plotly_theme

_VEHICLE_LABELS: Dict[str, str] = {
    "passenger_cars": "Binek Otomobiller",
    "buses": "Elektrikli Otobüsler",
    "trucks": "Elektrikli Kamyonlar",
    "vans_lcv": "Hafif Ticari Araçlar (Van/LCV)",
    "none": "Şarj Altyapısı ve Enerji",
}

_FREQ_LABELS: Dict[str, str] = {
    "monthly": "Aylık",
    "quarterly": "Çeyreklik",
    "annual": "Yıllık",
}

_HORIZON_UNIT_LABELS: Dict[str, str] = {
    "monthly": "Ay",
    "quarterly": "Çeyrek",
    "annual": "Yıl",
}

_TIER_LABELS: Dict[str, str] = {
    "validated": "Doğrulanmış (Arındırılmış Holdout)",
    "exploratory": "Keşifsel (Kısa Seri)",
    "ineligible": "Yetersiz",
}

_STAGE_LABELS: Dict[str, str] = {
    "historical_observed": "Gerçekleşen Gözlem",
    "unpublished_period_estimate": "Yayımlanmamış Dönem Tahmini (Nowcast)",
    "future_forecast": "Gelecek Dönem Tahmini",
    "external_projection": "Dış Kaynak Projeksiyonu (IEA)",
}


def _fmt_num(val: Optional[float], decimals: int = 0) -> str:
    if val is None or (isinstance(val, float) and not np.isfinite(val)):
        return "—"
    if decimals == 0:
        return f"{val:,.0f}".replace(",", ".")
    formatted = f"{val:,.{decimals}f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


@st.cache_data(show_spinner=False)
def _load_forecast_catalog(data_signature: str) -> List[ForecastSeriesSpec]:
    _ = data_signature
    return discover_forecast_series()


@st.cache_data(show_spinner=False)
def _run_cached_forecast(
    data_signature: str,
    series_id: str,
    horizon: int,
) -> Optional[ForecastRunResult]:
    catalog = _load_forecast_catalog(data_signature)
    spec = next((s for s in catalog if s.series_id == series_id), None)
    if spec is None:
        return None
    return run_forecast_with_reconciliation(spec, horizon, catalog)


@st.cache_data(show_spinner=False)
def _run_cached_country_comparison(
    data_signature: str,
    base_series_id: str,
    country_codes: Tuple[str, ...],
    horizon: int,
) -> pd.DataFrame:
    catalog = _load_forecast_catalog(data_signature)
    base_spec = next((s for s in catalog if s.series_id == base_series_id), None)
    if base_spec is None:
        return pd.DataFrame()
    return run_compatible_country_comparison(base_spec, country_codes, horizon, catalog)


def _build_main_forecast_figure(
    result: ForecastRunResult,
    *,
    show_iea_projections: bool = True,
) -> go.Figure:
    spec = result.spec
    fig = go.Figure()

    # 1. Historical observed values (never mixed with IEA 2035 projections)
    fig.add_trace(
        go.Scatter(
            x=spec.periods,
            y=spec.values.tolist(),
            mode="lines+markers",
            name="Gerçekleşen Gözlemler",
            line=dict(color=TOKENS["primary_navy"], width=2.4),
            marker=dict(size=6, color=TOKENS["primary_navy"]),
            hovertemplate=f"%{{x}}<br><b>%{{y:,.2f}}</b> {spec.unit}<extra>Gerçekleşen</extra>",
        )
    )

    nowcast_pts = [p for p in result.forecasts if p.observation_stage == "unpublished_period_estimate"]
    future_pts = [p for p in result.forecasts if p.observation_stage == "future_forecast"]

    def _y_val(pt: Any) -> float:
        return pt.reconciled_forecast if pt.reconciled_forecast is not None else pt.point_forecast

    # 2. Reliable 95% and 80% prediction intervals ONLY when statistically defensible
    if result.intervals_reliable and result.forecasts:
        x_pi = [spec.cutoff_period] + [p.period for p in result.forecasts]
        last_obs = float(spec.values[-1])

        if all(p.lower_95 is not None and p.upper_95 is not None for p in result.forecasts):
            y_lo95 = [last_obs] + [float(p.lower_95) for p in result.forecasts]
            y_hi95 = [last_obs] + [float(p.upper_95) for p in result.forecasts]
            fig.add_trace(
                go.Scatter(
                    x=x_pi + list(reversed(x_pi)),
                    y=y_hi95 + list(reversed(y_lo95)),
                    fill="toself",
                    fillcolor="rgba(13, 148, 136, 0.12)",
                    line=dict(color="rgba(0,0,0,0)"),
                    hoverinfo="skip",
                    name="%95 Tahmin Aralığı",
                )
            )
        if all(p.lower_80 is not None and p.upper_80 is not None for p in result.forecasts):
            y_lo80 = [last_obs] + [float(p.lower_80) for p in result.forecasts]
            y_hi80 = [last_obs] + [float(p.upper_80) for p in result.forecasts]
            fig.add_trace(
                go.Scatter(
                    x=x_pi + list(reversed(x_pi)),
                    y=y_hi80 + list(reversed(y_lo80)),
                    fill="toself",
                    fillcolor="rgba(13, 148, 136, 0.22)",
                    line=dict(color="rgba(0,0,0,0)"),
                    hoverinfo="skip",
                    name="%80 Tahmin Aralığı",
                )
            )

    # 3. Unpublished-period estimate (nowcast) separated clearly from future forecasts
    if nowcast_pts:
        x_nc = [spec.cutoff_period] + [p.period for p in nowcast_pts]
        y_nc = [float(spec.values[-1])] + [_y_val(p) for p in nowcast_pts]
        fig.add_trace(
            go.Scatter(
                x=x_nc,
                y=y_nc,
                mode="lines+markers",
                name="Yayımlanmamış Dönem Tahmini (Nowcast)",
                line=dict(color=TOKENS["warning"], width=2.3, dash="dot"),
                marker=dict(size=8, symbol="diamond", color=TOKENS["warning"]),
                hovertemplate=f"%{{x}}<br><b>%{{y:,.2f}}</b> {spec.unit}<extra>Nowcast</extra>",
            )
        )

    # 4. Future statistical forecasts
    if future_pts:
        anchor_pt = nowcast_pts[-1] if nowcast_pts else None
        anchor_x = anchor_pt.period if anchor_pt else spec.cutoff_period
        anchor_y = _y_val(anchor_pt) if anchor_pt else float(spec.values[-1])
        fig.add_trace(
            go.Scatter(
                x=[anchor_x] + [p.period for p in future_pts],
                y=[anchor_y] + [_y_val(p) for p in future_pts],
                mode="lines+markers",
                name=f"İçsel Tahmin ({result.selected_model_label})",
                line=dict(color=TOKENS["primary_teal"], width=2.6, dash="dash"),
                marker=dict(size=7, color=TOKENS["primary_teal"]),
                hovertemplate=f"%{{x}}<br><b>%{{y:,.2f}}</b> {spec.unit}<extra>Tahmin</extra>",
            )
        )

    # 5. External IEA projections kept strictly isolated from model training
    if show_iea_projections and not spec.external_projections.empty:
        proj_df = spec.external_projections.sort_values("observation_period")
        if "scenario" in proj_df.columns:
            for idx, (scen, sgrp) in enumerate(proj_df.groupby("scenario")):
                color = "#6366F1" if idx == 0 else "#8B5CF6"
                fig.add_trace(
                    go.Scatter(
                        x=sgrp["observation_period"].astype(str).tolist(),
                        y=pd.to_numeric(sgrp["metric_value"], errors="coerce").tolist(),
                        mode="markers+text",
                        name=f"IEA Dış Projeksiyon ({scen}) — Eğitim Dışı",
                        marker=dict(size=10, symbol="star-diamond", color=color),
                        text=[str(scen)] * len(sgrp),
                        textposition="top center",
                        hovertemplate=f"%{{x}} ({scen})<br><b>%{{y:,.2f}}</b> {spec.unit}<extra>IEA Projeksiyonu</extra>",
                    )
                )

    apply_plotly_theme(fig, height=390)
    fig.update_layout(
        margin=dict(l=12, r=12, t=16, b=16),
        yaxis_title=spec.unit,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    return fig


def _build_backtest_figure(result: ForecastRunResult) -> go.Figure:
    fig = go.Figure()
    bt_df = pd.DataFrame([vars(r) for r in result.backtest_rows])
    if bt_df.empty:
        apply_plotly_theme(fig, height=330)
        return fig

    sel_rows = bt_df[bt_df["model_id"] == result.selected_model_id].sort_values("target_period")
    naive_rows = bt_df[bt_df["model_id"] == "naive"].sort_values("target_period")

    if not sel_rows.empty:
        fig.add_trace(
            go.Scatter(
                x=sel_rows["target_period"],
                y=sel_rows["actual"],
                mode="lines+markers",
                name="Gerçekleşen Hedef",
                line=dict(color=TOKENS["primary_navy"], width=2.2),
                marker=dict(size=6, color=TOKENS["primary_navy"]),
            )
        )
        for split_key, label, color, dash in (
            ("selection", "Seçim Penceresi Tahmini", TOKENS["primary_teal"], "dash"),
            ("holdout", "Bağımsız Holdout Tahmini", "#0EA5E9", "solid"),
        ):
            sub = sel_rows[sel_rows["split"] == split_key]
            if not sub.empty:
                fig.add_trace(
                    go.Scatter(
                        x=sub["target_period"],
                        y=sub["predicted"],
                        mode="lines+markers",
                        name=label,
                        line=dict(color=color, width=2.1, dash=dash),
                        marker=dict(size=6, color=color),
                    )
                )

    if not naive_rows.empty:
        fig.add_trace(
            go.Scatter(
                x=naive_rows["target_period"],
                y=naive_rows["predicted"],
                mode="lines",
                name="Naive Referans",
                line=dict(color="#94A3B8", width=1.6, dash="dot"),
            )
        )

    apply_plotly_theme(fig, height=330)
    fig.update_layout(
        margin=dict(l=12, r=12, t=16, b=12),
        yaxis_title=result.spec.unit,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    return fig


def _build_export_df(result: ForecastRunResult) -> pd.DataFrame:
    spec = result.spec
    rows: List[Dict[str, Any]] = []
    for p, v in zip(spec.periods, spec.values.tolist()):
        rows.append(
            {
                "series_id": spec.series_id,
                "country_code": spec.country_code,
                "country_name": spec.country_name,
                "source_id": spec.source_id,
                "metric_id": spec.metric_id,
                "unit": spec.unit,
                "frequency": spec.frequency,
                "period": p,
                "observation_stage": "historical_observed",
                "actual_value": float(v),
                "point_forecast": None,
                "reconciled_forecast": None,
                "lower_80": None,
                "upper_80": None,
                "lower_95": None,
                "upper_95": None,
                "selected_model": result.selected_model_id,
                "evaluation_tier": result.split_plan.evaluation_tier,
                "cutoff_period": result.cutoff_period,
                "dataset_version": spec.dataset_version,
            }
        )
    for pt in result.forecasts:
        rows.append(
            {
                "series_id": spec.series_id,
                "country_code": spec.country_code,
                "country_name": spec.country_name,
                "source_id": spec.source_id,
                "metric_id": spec.metric_id,
                "unit": spec.unit,
                "frequency": spec.frequency,
                "period": pt.period,
                "observation_stage": pt.observation_stage,
                "actual_value": None,
                "point_forecast": pt.point_forecast,
                "reconciled_forecast": pt.reconciled_forecast,
                "lower_80": pt.lower_80,
                "upper_80": pt.upper_80,
                "lower_95": pt.lower_95,
                "upper_95": pt.upper_95,
                "selected_model": result.selected_model_id,
                "evaluation_tier": result.split_plan.evaluation_tier,
                "cutoff_period": result.cutoff_period,
                "dataset_version": spec.dataset_version,
            }
        )
    return pd.DataFrame(rows)


def render_forecast_page() -> None:
    """Renders the bilingual interactive Market & Demand Forecasting dashboard page."""
    data_sig = compute_forecast_data_signature()
    catalog = _load_forecast_catalog(data_sig)

    if not catalog:
        st.warning("Doğrulanmış yerel tahmin serisi bulunamadı.")
        return

    # --------------------------------------------------------------------------
    # 1. Dinamik Seri ve Ufuk Seçicileri
    # --------------------------------------------------------------------------
    country_map: Dict[str, str] = {}
    for s in catalog:
        country_map.setdefault(s.country_code, s.country_name)
    country_codes = sorted(country_map.keys(), key=lambda c: (0 if c == "TR" else 1, country_map[c]))

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([1.2, 1.2, 2.0, 0.9], gap="medium")
        with c1:
            selected_cc = st.selectbox(
                "Ülke / Piyasa",
                options=country_codes,
                index=0,
                format_func=lambda c: f"{country_map[c]} ({c})",
                key="fc_country",
            )
        cc_specs = [s for s in catalog if s.country_code == selected_cc]

        cats = []
        for s in cc_specs:
            if s.vehicle_category not in cats:
                cats.append(s.vehicle_category)
        with c2:
            selected_cat = st.selectbox(
                "Araç Kategorisi / Segment",
                options=cats,
                index=0,
                format_func=lambda k: _VEHICLE_LABELS.get(k, k),
                key="fc_vehicle_cat",
            )
        cat_specs = [s for s in cc_specs if s.vehicle_category == selected_cat]

        pts = []
        for s in cat_specs:
            if s.powertrain not in pts:
                pts.append(s.powertrain)
        with c3:
            # Show powertrain filter inline when meaningful, then exact metric/source series
            selected_pt = st.selectbox(
                "Tahmin Hedefi ve Veri Kaynağı",
                options=[s.series_id for s in cat_specs],
                index=0,
                format_func=lambda sid: (
                    lambda sp: f"{sp.metric_label} [{_FREQ_LABELS.get(sp.frequency, sp.frequency)} · {sp.powertrain}]"
                    if sp.powertrain != "none"
                    else f"{sp.metric_label} [{_FREQ_LABELS.get(sp.frequency, sp.frequency)}]"
                )(next(x for x in cat_specs if x.series_id == sid)),
                key="fc_series_id",
            )

        selected_spec = next(s for s in cat_specs if s.series_id == selected_pt)
        eligible_horizons = [
            h
            for h in HORIZONS_BY_FREQ.get(selected_spec.frequency, (1,))
            if compute_rolling_origin_plan(selected_spec.n_obs, h, selected_spec.frequency).eligible
        ]
        if not eligible_horizons:
            st.warning("Seçili seri mevcut gözlem uzunluğuyla hiçbir tahmin ufku için uygun değil.")
            return

        h_unit = _HORIZON_UNIT_LABELS.get(selected_spec.frequency, "Adım")
        with c4:
            selected_horizon = st.selectbox(
                "Tahmin Ufku",
                options=eligible_horizons,
                index=len(eligible_horizons) - 1,
                format_func=lambda h: f"{h} {h_unit}",
                key="fc_horizon",
            )

    result = _run_cached_forecast(data_sig, selected_spec.series_id, int(selected_horizon))
    if result is None:
        st.error("Tahmin çalıştırılamadı.")
        return

    # --------------------------------------------------------------------------
    # 2. Üst KPI Kartları
    # --------------------------------------------------------------------------
    last_fc = result.forecasts[-1]
    horizon_val = (
        last_fc.reconciled_forecast if last_fc.reconciled_forecast is not None else last_fc.point_forecast
    )
    last_obs_val = float(selected_spec.values[-1])
    pct_vs_cutoff = ((horizon_val - last_obs_val) / last_obs_val * 100.0) if last_obs_val > 1e-12 else None

    sel_cand = next(c for c in result.candidates if c.is_selected)
    show_decimals = 1 if selected_spec.unit in ("%", "MW") else 0

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    k1.metric(
        f"Ufuk Sonu Tahmini ({last_fc.period})",
        f"{_fmt_num(horizon_val, show_decimals)} {selected_spec.unit}",
        delta=(
            f"Son gözleme göre {'+' if pct_vs_cutoff >= 0 else ''}{pct_vs_cutoff:.1f}% ({selected_spec.periods[-1]}: {_fmt_num(last_obs_val, show_decimals)})"
            if pct_vs_cutoff is not None
            else f"Kesim: {selected_spec.periods[-1]}"
        ),
        delta_color="off",
        delta_arrow="off",
    )
    k2.metric(
        "Seçilen Tahmin Modeli",
        result.selected_model_label,
        delta=f"Ölçüt: {result.selection_criterion.upper()} · {len(result.split_plan.selection_origins)} seçim kaynağı",
        delta_color="off",
        delta_arrow="off",
    )

    if result.split_plan.has_independent_holdout and sel_cand.holdout_mae is not None:
        skill_txt = (
            f"Naive farkı: {sel_cand.skill_vs_naive_holdout * 100:+.1f}%"
            if sel_cand.skill_vs_naive_holdout is not None
            else "Holdout değerlendirmesi"
        )
        k3.metric(
            f"Bağımsız Holdout MAE (h={selected_horizon})",
            f"{_fmt_num(sel_cand.holdout_mae, 2)}",
            delta=f"{len(result.split_plan.holdout_origins)} arındırılmış kaynak · {skill_txt}",
            delta_color="off",
            delta_arrow="off",
        )
    else:
        skill_txt = (
            f"Naive farkı: {sel_cand.skill_vs_naive_selection * 100:+.1f}%"
            if sel_cand.skill_vs_naive_selection is not None
            else "Seçim penceresi"
        )
        k3.metric(
            f"Seçim Penceresi MAE (h={selected_horizon})",
            f"{_fmt_num(sel_cand.selection_mae, 2)}",
            delta=f"Keşifsel seri (holdout ayrımı yok) · {skill_txt}",
            delta_color="off",
            delta_arrow="off",
        )

    k4.metric(
        "Değerlendirme Düzeyi ve Kesim",
        _TIER_LABELS.get(result.split_plan.evaluation_tier, result.split_plan.evaluation_tier),
        delta=f"Kesim: {result.cutoff_period} ({selected_spec.n_obs} ardışık gözlem)",
        delta_color="off",
        delta_arrow="off",
    )

    # Bilimsel kapsam ve şeffaflık uyarısı
    has_nowcast = any(p.observation_stage == "unpublished_period_estimate" for p in result.forecasts)
    scope_notes = [
        f"**Kaynak:** {selected_spec.source_label} (`{selected_spec.dataset_version}`)",
        f"**Kapsam Notu:** Satışlar, araç parkı, kurulu şarj gücü ve aylık tüketim piyasa/altyapı göstergeleridir; saatlik istasyon doluluğu veya şarj seansı talebi değildir.",
        f"**Güven Aralığı Politikası:** {result.interval_note}",
    ]
    if has_nowcast:
        nc_periods = ", ".join(p.period for p in result.forecasts if p.observation_stage == "unpublished_period_estimate")
        scope_notes.append(
            f"**Yayımlanmamış Dönem Ayrımı (Nowcast):** `{nc_periods}` dönemi referans takviminde geçmiş ancak ilgili resmî bülten henüz yayımlanmadığından 'Yayımlanmamış Dönem Tahmini' olarak etiketlendi."
        )
    if result.split_plan.evaluation_tier == "exploratory":
        st.info("  \n".join(scope_notes))
    else:
        st.caption("  \n".join(scope_notes))

    # --------------------------------------------------------------------------
    # 3. Ana Zaman Serisi ve Tahmin Grafiği
    # --------------------------------------------------------------------------
    with st.container(border=True):
        hdr_col, opt_col = st.columns([3.5, 1.5], gap="medium")
        with hdr_col:
            st.markdown(
                f'<div class="chart-heading">{selected_spec.country_name} — {selected_spec.metric_label}</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="chart-subcaption">Eğitim verisi yalnızca {selected_spec.periods[0]} – {selected_spec.cutoff_period} aralığındaki gerçekleşen gözlemlerden oluşur. {result.vintage_note}</div>',
                unsafe_allow_html=True,
            )
        with opt_col:
            has_proj = not selected_spec.external_projections.empty
            show_proj = st.checkbox(
                "IEA Dış Projeksiyonunu Göster (Eğitim Dışı)",
                value=has_proj,
                disabled=not has_proj,
                key="fc_show_iea_proj",
            )
        fig_main = _build_main_forecast_figure(result, show_iea_projections=show_proj)
        st.plotly_chart(fig_main, width="stretch", theme=None, config=PLOTLY_CONFIG)

        # Tahmin noktaları özet tablosu + CSV indirme
        fc_rows = []
        for pt in result.forecasts:
            fc_val = pt.reconciled_forecast if pt.reconciled_forecast is not None else pt.point_forecast
            fc_rows.append(
                {
                    "Dönem": pt.period,
                    "Gözlem Türü": _STAGE_LABELS.get(pt.observation_stage, pt.observation_stage),
                    "Nokta Tahmin": _fmt_num(pt.point_forecast, show_decimals),
                    "Uzlaştırılmış Tahmin": _fmt_num(pt.reconciled_forecast, show_decimals)
                    if result.reconciled_applied
                    else "—",
                    "%80 Alt": _fmt_num(pt.lower_80, show_decimals) if result.intervals_reliable else "Bastırıldı",
                    "%80 Üst": _fmt_num(pt.upper_80, show_decimals) if result.intervals_reliable else "Bastırıldı",
                    "%95 Alt": _fmt_num(pt.lower_95, show_decimals) if result.intervals_reliable else "Bastırıldı",
                    "%95 Üst": _fmt_num(pt.upper_95, show_decimals) if result.intervals_reliable else "Bastırıldı",
                    "Birim": selected_spec.unit,
                }
            )
        tbl_col, dl_col = st.columns([4.2, 1.0], gap="medium")
        with tbl_col:
            st.dataframe(pd.DataFrame(fc_rows), width="stretch", hide_index=True)
        with dl_col:
            export_csv = _build_export_df(result).to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                label="Tahmin CSV İndir",
                data=export_csv,
                file_name=f"forecast_{selected_spec.country_code}_{selected_spec.metric_id}_h{selected_horizon}.csv",
                mime="text/csv",
                width="stretch",
                key="fc_download_csv",
            )

    # --------------------------------------------------------------------------
    # 4. Model Karşılaştırması ve Rolling-Origin Geriye Dönük Test
    # --------------------------------------------------------------------------
    m_col, bt_col = st.columns([1.15, 1.0], gap="medium")
    with m_col:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Aday Model Karşılaştırması</div>', unsafe_allow_html=True)
            st.markdown(
                f'<div class="chart-subcaption">Tüm adaylar aynı kronolojik kökler üzerinde karşılaştırıldı (arındırma boşluğu = {result.split_plan.purge_gap_steps} adım). {result.selection_reason}</div>',
                unsafe_allow_html=True,
            )
            cand_rows = []
            for c in result.candidates:
                cand_rows.append(
                    {
                        "Seçili": "✓" if c.is_selected else "",
                        "Model": c.model_label,
                        "Durum": "Uygun" if (c.eligible and c.selection_failed_origins == 0) else (c.ineligibility_reason or "Yakınsamadı"),
                        "Seçim MAE": _fmt_num(c.selection_mae, 2),
                        "Seçim RMSE": _fmt_num(c.selection_rmse, 2),
                        "Seçim MASE": _fmt_num(c.selection_mase, 3),
                        "Holdout MAE": _fmt_num(c.holdout_mae, 2),
                        "Holdout MASE": _fmt_num(c.holdout_mase, 3),
                    }
                )
            st.dataframe(pd.DataFrame(cand_rows), width="stretch", hide_index=True)

    with bt_col:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Kronolojik Geriye Dönük Test (Backtest)</div>', unsafe_allow_html=True)
            st.markdown(
                '<div class="chart-subcaption">Seçilen modelin geçmiş rolling-origin tahminleri Naive referansıyla birlikte gösterilir.</div>',
                unsafe_allow_html=True,
            )
            st.plotly_chart(_build_backtest_figure(result), width="stretch", theme=None, config=PLOTLY_CONFIG)

    # --------------------------------------------------------------------------
    # 5. Orantısal Alt Bileşen Uzlaştırması (AC/DC veya Yavaş/Hızlı Şarj)
    # --------------------------------------------------------------------------
    if result.reconciled_applied and result.reconciled_components:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Bileşen Toplamı Uzlaştırması (Tutarlılık Kontrolü)</div>', unsafe_allow_html=True)
            st.markdown(
                f'<div class="chart-subcaption">{result.reconciliation_note}</div>',
                unsafe_allow_html=True,
            )
            rec_rows = []
            for comp_label, pts in result.reconciled_components.items():
                for pt in pts:
                    rec_rows.append(
                        {
                            "Alt Bileşen": comp_label,
                            "Dönem": pt.period,
                            "Ham Bağımsız Tahmin": _fmt_num(pt.point_forecast, show_decimals),
                            "Uzlaştırılmış Tahmin": _fmt_num(pt.reconciled_forecast, show_decimals),
                            "Birim": selected_spec.unit,
                        }
                    )
            st.dataframe(pd.DataFrame(rec_rows), width="stretch", hide_index=True)

    # --------------------------------------------------------------------------
    # 6. Uyumlu Çoklu Ülke Tahmin Karşılaştırması
    # --------------------------------------------------------------------------
    compatible_countries = sorted(
        {
            s.country_code
            for s in catalog
            if s.source_id == selected_spec.source_id
            and s.metric_id == selected_spec.metric_id
            and s.vehicle_category == selected_spec.vehicle_category
            and s.powertrain == selected_spec.powertrain
            and s.frequency == selected_spec.frequency
            and compute_rolling_origin_plan(s.n_obs, int(selected_horizon), s.frequency).eligible
        }
    )

    with st.container(border=True):
        st.markdown('<div class="chart-heading">Uyumlu Çoklu Ülke Tahmin Karşılaştırması</div>', unsafe_allow_html=True)
        if len(compatible_countries) <= 1:
            st.caption(
                f"`{selected_spec.source_label}` yalnızca tek bir ülke ({selected_spec.country_name}) için bu frekansta veri sunmaktadır; farklı tanımlı ulusal/uluslararası seriler karşılaştırmaya zorlanmaz."
            )
        else:
            st.markdown(
                '<div class="chart-subcaption">Yalnızca aynı kaynak, metrik, araç kategorisi, güç aktarım tipi ve frekansa sahip uygun ülkeler karşılaştırılır (Kesim Dönemi = 100 endeksi).</div>',
                unsafe_allow_html=True,
            )
            default_peers = [c for c in ("TR", "DE", "GB", "NO", "NL", "FR") if c in compatible_countries][:4]
            if selected_spec.country_code not in default_peers:
                default_peers = ([selected_spec.country_code] + default_peers)[:4]

            comp_selection = st.multiselect(
                "Karşılaştırılacak Ülkeler",
                options=compatible_countries,
                default=default_peers,
                format_func=lambda c: f"{country_map.get(c, c)} ({c})",
                key="fc_comp_countries",
            )
            if comp_selection:
                comp_df = _run_cached_country_comparison(
                    data_sig,
                    selected_spec.series_id,
                    tuple(sorted(comp_selection)),
                    int(selected_horizon),
                )
                if not comp_df.empty:
                    fig_comp = go.Figure()
                    palette = [TOKENS["primary_navy"], TOKENS["primary_teal"], TOKENS["warning"], "#6366F1", "#EC4899", "#0EA5E9"]
                    for idx, (cc, grp) in enumerate(comp_df.groupby("country_code")):
                        grp = grp.sort_values("step_ahead")
                        fig_comp.add_trace(
                            go.Scatter(
                                x=[grp["cutoff_period"].iloc[0]] + grp["period"].tolist(),
                                y=[100.0] + grp["index_vs_cutoff_100"].tolist(),
                                mode="lines+markers",
                                name=f"{grp['country_name'].iloc[0]} ({cc})",
                                line=dict(color=palette[idx % len(palette)], width=2.2),
                            )
                        )
                    apply_plotly_theme(fig_comp, height=320)
                    fig_comp.update_layout(
                        margin=dict(l=12, r=12, t=12, b=12),
                        yaxis_title="Endeks (Kesim = 100)",
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
                    )
                    st.plotly_chart(fig_comp, width="stretch", theme=None, config=PLOTLY_CONFIG)

                    disp_comp = comp_df.copy()
                    disp_comp["Tahmin"] = disp_comp["forecast_value"].map(lambda v: _fmt_num(v, show_decimals))
                    disp_comp["Endeks (Kesim=100)"] = disp_comp["index_vs_cutoff_100"].map(lambda v: _fmt_num(v, 1))
                    st.dataframe(
                        disp_comp[
                            ["country_name", "cutoff_period", "period", "selected_model", "evaluation_tier", "Tahmin", "Endeks (Kesim=100)", "unit"]
                        ].rename(
                            columns={
                                "country_name": "Ülke",
                                "cutoff_period": "Kesim",
                                "period": "Tahmin Dönemi",
                                "selected_model": "Seçilen Model",
                                "evaluation_tier": "Değerlendirme",
                                "unit": "Birim",
                            }
                        ),
                        width="stretch",
                        hide_index=True,
                    )
