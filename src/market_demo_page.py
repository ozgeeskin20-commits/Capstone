"""Read-only ODMD-EPDK EV Market Demo page — rich executive layout without overlapping labels.

Rules enforced:
- Uses only local static JSON files under `data/market_demo/` (no live downloads or API calls).
- Main screen uses single-month (`monthly`) ODMD observations only; cumulative YTD is never summed.
- Keeps ODMD passenger-car sales distinct from EPDK/TUIK vehicle stock.
- Never fills missing EPDK months (e.g. 2026-11) with zeros or carries forward prior months.
- Shows a one-line consistency notice on the main screen and preserves all four `quality.json`
  differences unmodified inside the collapsed "Veriler ve açıklamalar" section.
- Preserves official EPDK report units (MW, MWh) distinct from live API unverified `kW*`.
- National-level only and independent of sidebar station/operator/province/power filters.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.ui_theme import PLOTLY_CONFIG, TOKENS, apply_plotly_theme

MARKET_DEMO_DIR = Path(__file__).resolve().parents[1] / "data" / "market_demo"


def _fmt_int(value: Any) -> str:
    if value is None or pd.isna(value):
        return "-"
    return f"{int(round(float(value))):,}".replace(",", ".")


def _fmt_float(value: Any, decimals: int = 1) -> str:
    if value is None or pd.isna(value):
        return "-"
    formatted = f"{float(value):,.{decimals}f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


def load_market_demo_data(data_dir: Optional[Path] = None) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """Loads local ODMD, EPDK, and quality JSON files without network access."""
    root = Path(data_dir) if data_dir is not None else MARKET_DEMO_DIR
    odmd_raw = json.loads((root / "odmd.json").read_text(encoding="utf-8"))
    epdk_raw = json.loads((root / "epdk.json").read_text(encoding="utf-8"))
    quality = json.loads((root / "quality.json").read_text(encoding="utf-8"))

    odmd_df = pd.DataFrame(odmd_raw)
    if odmd_df.empty or not {"period_end", "period_type", "bev_sales", "total_car_sales"}.issubset(odmd_df.columns):
        raise ValueError("ODMD aylık rapor veri dosyası beklenen sütunları içermiyor.")
    odmd_df["month"] = odmd_df["period_end"].astype(str).str.slice(0, 7)
    odmd_df = odmd_df.sort_values(["month", "period_type"]).reset_index(drop=True)

    epdk_df = pd.DataFrame(epdk_raw)
    if epdk_df.empty or not {"month", "sockets", "ac", "dc", "power_mw", "energy_mwh", "ev_stock"}.issubset(epdk_df.columns):
        raise ValueError("EPDK aylık rapor veri dosyası beklenen sütunları içermiyor.")
    epdk_df = epdk_df.sort_values("month").reset_index(drop=True)

    return odmd_df, epdk_df, quality


def filter_odmd_series(
    odmd_df: pd.DataFrame,
    period_type: str,
    start_month: str,
    end_month: str,
) -> pd.DataFrame:
    """Filters ODMD records strictly by a single period_type ('monthly' or 'ytd') and month range."""
    if period_type not in ("monthly", "ytd"):
        raise ValueError("period_type yalnızca 'monthly' veya 'ytd' olabilir.")
    if start_month > end_month:
        raise ValueError("Başlangıç ayı bitiş ayından sonra olamaz.")
    subset = odmd_df[
        (odmd_df["period_type"] == period_type)
        & (odmd_df["month"] >= start_month)
        & (odmd_df["month"] <= end_month)
    ].copy()
    return subset.sort_values("month").reset_index(drop=True)


def build_epdk_comparison(
    odmd_df: pd.DataFrame,
    epdk_df: pd.DataFrame,
    start_month: str,
    end_month: str,
) -> pd.DataFrame:
    """Aligns single-month ODMD sales with EPDK monthly infrastructure & consumption.

    Uses ONLY `monthly` ODMD observations. Months without EPDK observations remain NaN
    (never zero-filled or forward-filled).
    """
    monthly_odmd = filter_odmd_series(odmd_df, "monthly", start_month, end_month)
    epdk_cols = ["month", "ev_stock", "sockets", "ac", "dc", "power_mw", "energy_mwh", "source_report", "source_url"]
    epdk_sub = epdk_df[[c for c in epdk_cols if c in epdk_df.columns]].rename(
        columns={"source_url": "epdk_source_url"}
    )
    merged = monthly_odmd.merge(epdk_sub, on="month", how="left")
    return merged.sort_values("month").reset_index(drop=True)


def _style_monthly_chart(fig: go.Figure, y_title: str, y2_title: Optional[str] = None) -> None:
    """Applies clean spacing, non-overlapping angled month ticks, and top horizontal legend."""
    apply_plotly_theme(fig, height=360)
    layout_kwargs: Dict[str, Any] = {
        "margin": dict(t=46, b=62, l=58, r=58 if y2_title else 20),
        "legend": dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="left",
            x=0,
            font=dict(size=12),
        ),
        "xaxis": dict(
            type="category",
            title=dict(text="Ay", standoff=10),
            tickangle=-45,
            automargin=True,
            tickfont=dict(size=11),
        ),
        "yaxis": dict(
            title=dict(text=y_title, standoff=8),
            automargin=True,
        ),
    }
    if y2_title:
        layout_kwargs["yaxis2"] = dict(
            title=dict(text=y2_title, standoff=8),
            overlaying="y",
            side="right",
            showgrid=False,
            automargin=True,
        )
    fig.update_layout(**layout_kwargs)


def _build_insight_sentences(comp_df: pd.DataFrame) -> str:
    """Returns at most two verifiable factual sentences about observed changes in the selected range."""
    first_odmd = comp_df.iloc[0]
    last_odmd = comp_df.iloc[-1]
    if len(comp_df) >= 2:
        s1 = (
            f"Seçili aralıkta aylık saf elektrikli otomobil satışı {first_odmd['month']} ayında "
            f"{_fmt_int(first_odmd['bev_sales'])} adet iken {last_odmd['month']} ayında "
            f"{_fmt_int(last_odmd['bev_sales'])} adet (satış payı %{_fmt_float(last_odmd['bev_share_reported_pct'], 1)}) olarak gerçekleşmiştir."
        )
    else:
        s1 = (
            f"{last_odmd['month']} ayında {_fmt_int(last_odmd['bev_sales'])} adet saf elektrikli otomobil satılmış "
            f"ve toplam otomobil satışları içindeki payı %{_fmt_float(last_odmd['bev_share_reported_pct'], 1)} olmuştur."
        )

    epdk_valid = comp_df.dropna(subset=["sockets"])
    if len(epdk_valid) >= 2:
        e_first = epdk_valid.iloc[0]
        e_last = epdk_valid.iloc[-1]
        s2 = (
            f"Aynı dönemde EPDK verisi bulunan aylarda toplam ticari şarj soketi sayısı "
            f"{e_first['month']} ({_fmt_int(e_first['sockets'])}) ile {e_last['month']} ({_fmt_int(e_last['sockets'])}) arasında "
            f"{_fmt_int(e_last['sockets'] - e_first['sockets'])} adet artmıştır."
        )
    elif len(epdk_valid) == 1:
        e_only = epdk_valid.iloc[0]
        s2 = f"{e_only['month']} ayında EPDK kayıtlarında {_fmt_int(e_only['sockets'])} adet ticari şarj soketi yer almaktadır."
    else:
        s2 = "Seçili aralıkta eşleşen EPDK aylık soket gözlemi bulunmamaktadır."
    return f"{s1} {s2}"


def render_market_demo_page(data_dir: Optional[Path] = None) -> None:
    """Renders the rich, non-overlapping executive ODMD-EPDK EV Market Demo page."""
    try:
        odmd_df, epdk_df, quality = load_market_demo_data(data_dir)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        st.error(f"ODMD-EPDK aylık rapor verisi yüklenemedi: {exc}")
        return

    available_months = sorted(odmd_df.loc[odmd_df["period_type"] == "monthly", "month"].dropna().unique().tolist())
    if not available_months:
        st.warning("Görüntülenecek ay bulunamadı.")
        return

    # 1. Filtre çubuğu (diğer sayfalarla uyumlu dropdown + hızlı dönem seçimi)
    with st.container(border=True):
        f1, f2, f3 = st.columns([1.2, 1.2, 1.6], gap="medium")
        start_month = f1.selectbox(
            "Başlangıç ayı",
            options=available_months,
            index=0,
            key="market_demo_start_month",
        )
        valid_end_months = [m for m in available_months if m >= start_month]
        end_month = f2.selectbox(
            "Bitiş ayı",
            options=valid_end_months,
            index=len(valid_end_months) - 1,
            key="market_demo_end_month",
        )
        scheduled_enabled = bool(quality.get("scheduled_updates_enabled", False))
        prepared_date = str(quality.get("prepared_date") or "-")
        review_count = int(quality.get("review_count") or 0)
        review_queue_path = (Path(data_dir) if data_dir is not None else MARKET_DEMO_DIR) / "review_queue.json"
        if review_queue_path.exists():
            try:
                queued = json.loads(review_queue_path.read_text(encoding="utf-8"))
                if isinstance(queued, list):
                    review_count = max(review_count, len(queued))
            except (OSError, json.JSONDecodeError):
                pass
        scheduler_label = (
            "Otomatik kontrol: Etkin"
            if scheduled_enabled
            else "Otomatik kontrol: Kapalı"
        )
        review_suffix = f" · İnceleme bekleyen rapor: {review_count}" if review_count > 0 else ""
        scope_note = (
            f"Ulusal aylık ODMD ve EPDK raporları · İstasyon filtrelerinden bağımsızdır · "
            f"{scheduler_label} · Son doğrulanan veri: {prepared_date}{review_suffix}"
        )
        f3.markdown(
            f"<div style='padding-top:26px; font-size:12px; color:#64748B;'>{scope_note}</div>",
            unsafe_allow_html=True,
        )

    comp_df = build_epdk_comparison(odmd_df, epdk_df, start_month, end_month)
    if comp_df.empty:
        st.warning("Seçilen aralıkta ODMD gözlemi bulunamadı.")
        return

    latest = comp_df.iloc[-1]
    latest_month = str(latest["month"])
    yoy_val = latest.get("bev_yoy_calculated_pct")
    yoy_str = f"%{_fmt_float(yoy_val, 1)}" if pd.notna(yoy_val) else "-"
    if pd.notna(yoy_val) and float(yoy_val) > 0:
        yoy_str = f"+{yoy_str}"

    epdk_valid = comp_df.dropna(subset=["sockets"])
    latest_epdk = epdk_valid.iloc[-1] if not epdk_valid.empty else None

    # 2. Özet KPI Kartları (4 kart: Satış, Pay, Yıllık Değişim, EPDK Ticari Soket)
    k1, k2, k3, k4 = st.columns(4, gap="medium")
    k1.metric(
        "Saf Elektrikli Otomobil Satışı",
        f"{_fmt_int(latest['bev_sales'])} adet",
        delta=f"Ay: {latest_month} · ODMD",
        delta_color="off",
        delta_arrow="off",
    )
    k2.metric(
        "Elektrikli Otomobil Satış Payı",
        f"%{_fmt_float(latest['bev_share_reported_pct'], 1)}",
        delta=f"Ay: {latest_month} · Toplam: {_fmt_int(latest['total_car_sales'])} otomobil",
        delta_color="off",
        delta_arrow="off",
    )
    k3.metric(
        "Geçen Yılın Aynı Ayına Göre",
        yoy_str,
        delta=f"Ay: {latest_month} · Önceki yıl: {_fmt_int(latest.get('previous_year_bev_sales'))} adet",
        delta_color="off",
        delta_arrow="off",
    )
    if latest_epdk is not None:
        k4.metric(
            "Toplam Ticari Şarj Soketi",
            f"{_fmt_int(latest_epdk['sockets'])} adet",
            delta=f"Ay: {latest_epdk['month']} · AC {_fmt_int(latest_epdk['ac'])} / DC {_fmt_int(latest_epdk['dc'])}",
            delta_color="off",
            delta_arrow="off",
        )
    else:
        k4.metric(
            "Toplam Ticari Şarj Soketi",
            "-",
            delta="Seçili aralıkta EPDK verisi yok",
            delta_color="off",
            delta_arrow="off",
        )

    # 3. Üst Grafik Satırı: Aylık Satışlar & Satış Payı (%)
    g1, g2 = st.columns(2, gap="medium")
    with g1:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Aylık Saf Elektrikli Otomobil Satışları</div>', unsafe_allow_html=True)
            fig_sales = go.Figure()
            fig_sales.add_bar(
                x=comp_df["month"],
                y=comp_df["bev_sales"],
                name="Güncel Ay (BEV)",
                marker_color=TOKENS["primary_teal"],
                hovertemplate="Ay: %{x}<br>Satış: %{y:,.0f} adet<extra></extra>",
            )
            fig_sales.add_trace(go.Scatter(
                x=comp_df["month"],
                y=comp_df["previous_year_bev_sales"],
                mode="lines+markers",
                name="Önceki Yıl Aynı Ay",
                line=dict(color=TOKENS["primary_navy"], width=2, dash="dot"),
                marker=dict(size=5),
                hovertemplate="Ay: %{x}<br>Önceki Yıl: %{y:,.0f} adet<extra></extra>",
            ))
            _style_monthly_chart(fig_sales, y_title="Otomobil Satışı (adet)")
            st.plotly_chart(fig_sales, width="stretch", theme=None, config=PLOTLY_CONFIG)

    with g2:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Elektrikli Otomobil Satış Payı (%)</div>', unsafe_allow_html=True)
            fig_share = go.Figure()
            fig_share.add_trace(go.Scatter(
                x=comp_df["month"],
                y=comp_df["bev_share_reported_pct"],
                mode="lines+markers",
                name="BEV Satış Payı (%)",
                fill="tozeroy",
                fillcolor="rgba(49, 181, 165, 0.14)",
                line=dict(color=TOKENS["secondary_teal"], width=2.5),
                marker=dict(size=6, color=TOKENS["primary_teal"]),
                hovertemplate="Ay: %{x}<br>Satış Payı: %{y:.1f}%<extra></extra>",
            ))
            _style_monthly_chart(fig_share, y_title="Satış Payı (%)")
            st.plotly_chart(fig_share, width="stretch", theme=None, config=PLOTLY_CONFIG)

    # 4. Alt Grafik Satırı: EPDK Ticari Soket (AC/DC) & Enerji Tüketimi (MWh) / Kurulu Güç (MW)
    e1, e2 = st.columns(2, gap="medium")
    with e1:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">Toplam Ticari Şarj Soketi Sayısı (AC / DC)</div>', unsafe_allow_html=True)
            fig_sockets = go.Figure()
            fig_sockets.add_bar(
                x=comp_df["month"],
                y=comp_df["ac"],
                name="AC Soket",
                marker_color=TOKENS["primary_teal"],
                hovertemplate="Ay: %{x}<br>AC Soket: %{y:,.0f} adet<extra></extra>",
            )
            fig_sockets.add_bar(
                x=comp_df["month"],
                y=comp_df["dc"],
                name="DC Soket",
                marker_color=TOKENS["secondary_teal"],
                hovertemplate="Ay: %{x}<br>DC Soket: %{y:,.0f} adet<extra></extra>",
            )
            _style_monthly_chart(fig_sockets, y_title="Ticari Soket Sayısı (adet)")
            fig_sockets.update_layout(barmode="stack")
            st.plotly_chart(fig_sockets, width="stretch", theme=None, config=PLOTLY_CONFIG)

    with e2:
        with st.container(border=True):
            st.markdown('<div class="chart-heading">EPDK Aylık Enerji Tüketimi (MWh) ve Kurulu Güç (MW)</div>', unsafe_allow_html=True)
            fig_energy = go.Figure()
            fig_energy.add_bar(
                x=comp_df["month"],
                y=comp_df["energy_mwh"],
                name="Enerji Tüketimi (MWh)",
                marker_color=TOKENS["primary_teal"],
                hovertemplate="Ay: %{x}<br>Tüketim: %{y:,.1f} MWh<extra></extra>",
            )
            fig_energy.add_trace(go.Scatter(
                x=comp_df["month"],
                y=comp_df["power_mw"],
                mode="lines+markers",
                name="Kurulu Güç (MW)",
                yaxis="y2",
                connectgaps=False,
                line=dict(color=TOKENS["warning"], width=2.5),
                marker=dict(size=6),
                hovertemplate="Ay: %{x}<br>Kurulu Güç: %{y:,.0f} MW<extra></extra>",
            ))
            _style_monthly_chart(fig_energy, y_title="Tüketim (MWh)", y2_title="Kurulu Güç (MW)")
            st.plotly_chart(fig_energy, width="stretch", theme=None, config=PLOTLY_CONFIG)

    # Kaynak son ayları farklıysa kısa not
    epdk_valid_months = comp_df.loc[comp_df["sockets"].notna(), "month"].tolist()
    if epdk_valid_months and epdk_valid_months[-1] != latest_month:
        st.caption(
            f"Not: ODMD son gözlemi {latest_month}, EPDK son gözlemi {epdk_valid_months[-1]} ayına aittir; "
            "EPDK verisi olmayan aylar grafiklerde boş bırakılmıştır."
        )

    # 5. Bu veriler ne söylüyor? (en fazla 2 cümle)
    with st.container(border=True):
        st.markdown('<div class="chart-heading">Bu veriler ne söylüyor?</div>', unsafe_allow_html=True)
        st.write(_build_insight_sentences(comp_df))

    # Tek satırlık kaynak tutarlılığı notu
    diffs = quality.get("cross_check_differences", [])
    if diffs:
        diff_months_text = ", ".join(str(row[0]) for row in diffs)
        st.caption(
            f"Kaynak tutarlılığı notu: {len(diffs)} ayda ({diff_months_text}) ardışık YTD farkı ile "
            "rapordaki tek aylık satış arasında fark vardır; kaynak sayıları değiştirilmemiştir (ayrıntılar aşağıdadır)."
        )

    # 6. Kapalı "Veriler ve açıklamalar" bölümü
    with st.expander("Veriler ve açıklamalar", expanded=False):
        scheduler_status_line = (
            "- **Zamanlayıcı Durumu:** Aylık ODMD/EPDK rapor kontrol otomasyonu kayıtlı durumda etkindir; zamanlayıcının açık olması son kontrolün yeni veri eklediği veya hatasız tamamlandığı anlamına gelmez.\n"
            if scheduled_enabled
            else "- **Zamanlayıcı Durumu:** Aylık ODMD/EPDK rapor kontrol otomasyonu kayıtlı durumda kapalıdır.\n"
        )
        last_update_line = (
            f"- **Son Doğrulanan Güncelleme:** Depodaki doğrulanmış aylık veri paketi tarihi **{prepared_date}**."
            + (
                f" İnceleme kuyruğunda **{review_count}** rapor kaydı bulunmaktadır; eski doğrulanmış veriler korunmaktadır.\n"
                if review_count > 0
                else " Yeni rapor doğrulandıkça yalnızca ilgili aylık kayıtlar güncellenir.\n"
            )
        )
        st.markdown(
            "- **Kapsam:** Bu sayfa yalnızca ulusal ODMD ve EPDK aylık rapor verilerini gösterir; yan menüdeki istasyon, operatör, il veya güç filtrelerinden bağımsızdır ve il/operatör bazında dağıtılmaz.\n"
            "- **Gösterge Ayrımı:** ODMD otomobil satışı aylık yeni otomobil satışını, EPDK raporundaki araç stoku (TÜİK) ise toplam kayıtlı elektrikli araç parkını gösterir; aynı gösterge değildir.\n"
            "- **Birim Ayrımı:** EPDK aylık raporlarındaki kurulu güç (**MW**) ve aylık enerji tüketimi (**MWh**) resmî rapor birimleridir; canlı API'deki doğrulanmamış **kW*** etiketiyle karıştırılmamalıdır.\n"
            + scheduler_status_line
            + last_update_line
        )

        if diffs:
            st.markdown(f"**Dönemsel kaynak tutarlılığı farkları ({len(diffs)} ay)**")
            diff_df = pd.DataFrame(
                [
                    {
                        "Ay": row[0],
                        "Ardışık YTD Farkı": row[1],
                        "Rapordaki Aylık BEV Satışı": row[2],
                        "Fark (YTD - Aylık)": row[1] - row[2],
                    }
                    for row in diffs
                ]
            )
            st.dataframe(diff_df, width="stretch", hide_index=True)

        st.markdown("**Seçili aralık veri tablosu ve resmî PDF kaynakları**")
        table_df = comp_df[
            [
                "month",
                "bev_sales",
                "total_car_sales",
                "bev_share_reported_pct",
                "bev_yoy_calculated_pct",
                "sockets",
                "ac",
                "dc",
                "power_mw",
                "energy_mwh",
                "ev_stock",
                "source_url",
                "epdk_source_url",
            ]
        ].rename(columns={
            "month": "Ay",
            "bev_sales": "ODMD BEV Satış",
            "total_car_sales": "ODMD Toplam Otomobil",
            "bev_share_reported_pct": "BEV Payı (%)",
            "bev_yoy_calculated_pct": "Yıllık Değişim (%)",
            "sockets": "EPDK Toplam Soket",
            "ac": "EPDK AC",
            "dc": "EPDK DC",
            "power_mw": "EPDK Kurulu Güç (MW)",
            "energy_mwh": "EPDK Tüketim (MWh)",
            "ev_stock": "EPDK/TÜİK EV Stoku",
            "source_url": "ODMD PDF",
            "epdk_source_url": "EPDK PDF",
        })
        st.dataframe(
            table_df,
            width="stretch",
            hide_index=True,
            column_config={
                "ODMD PDF": st.column_config.LinkColumn("ODMD PDF", display_text="ODMD Raporu"),
                "EPDK PDF": st.column_config.LinkColumn("EPDK PDF", display_text="EPDK Raporu"),
            },
        )
        st.download_button(
            "Seçili veriyi CSV indir",
            data=table_df.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"odmd_epdk_monthly_{start_month}_{end_month}.csv",
            mime="text/csv",
            key="market_demo_csv_download",
        )
