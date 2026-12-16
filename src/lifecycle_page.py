"""
Period entry and exit section for the Historical Analysis page.

Answers: in a chosen date range, how many stations entered the register, how
many left, and what capacity the entering stations brought. Read-only; every
figure comes from the dated archive.
"""

from typing import Any, Dict

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.station_lifecycle import available_days, compute_period_lifecycle
from src.ui_theme import PLOTLY_CONFIG, TOKENS, apply_plotly_theme


def _num(value: Any, suffix: str = "") -> str:
    """Formats a number Turkish-style, or an em dash when there is none."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "—"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int):
        return f"{value:,}".replace(",", ".") + suffix
    return f"{value:,.1f}".replace(",", "@").replace(".", ",").replace("@", ".") + suffix


def _bar(frame: pd.DataFrame, label_col: str, title: str, color: str, height: int = 320) -> go.Figure:
    """One horizontal bar chart of station counts, largest at the top."""
    data = frame.head(10).iloc[::-1]
    fig = go.Figure(
        go.Bar(
            x=data["Istasyon"],
            y=data[label_col].astype(str),
            orientation="h",
            marker_color=color,
            text=data["Istasyon"],
            textposition="outside",
            hovertemplate="%{y}<br>%{x} istasyon<extra></extra>",
        )
    )
    fig.update_layout(title=title, xaxis_title="İstasyon sayısı", yaxis_title=None)
    apply_plotly_theme(fig, height=height)
    return fig


def _tier_chart(frame: pd.DataFrame) -> go.Figure:
    """Power tiers keep their natural order, lowest tier first."""
    fig = go.Figure(
        go.Bar(
            x=frame["Güç Segmenti"].astype(str),
            y=frame["Istasyon"],
            marker_color=TOKENS["primary_teal"],
            text=frame["Istasyon"],
            textposition="outside",
            hovertemplate="%{x}<br>%{y} istasyon<extra></extra>",
        )
    )
    fig.update_layout(
        title="Döneme giren istasyonların güç dağılımı",
        xaxis_title=None,
        yaxis_title="İstasyon sayısı",
    )
    apply_plotly_theme(fig, height=320)
    return fig


def render_lifecycle_section(dim_df: pd.DataFrame = None) -> None:
    """Renders the period entry/exit section. Safe to call with no archive."""
    st.markdown("#### Dönem İçi Giriş ve Çıkış Analizi")
    st.caption(
        "Seçilen tarih aralığında sicile giren ve sicilden çıkan istasyonlar. "
        "Kaynak kurulum tarihi yayınlamadığı için bu bilgi yalnızca kendi günlük arşivimizden üretilebiliyor."
    )

    days = available_days()
    if len(days) < 2:
        st.info("Bu analiz için arşivde en az iki gözlem günü gerekiyor.")
        return

    col_start, col_end = st.columns(2)
    with col_start:
        start_date = st.selectbox(
            "Başlangıç", options=days, index=0, key="lifecycle_start",
        )
    with col_end:
        later = [d for d in days if d >= start_date]
        end_date = st.selectbox(
            "Bitiş", options=later, index=len(later) - 1, key="lifecycle_end",
        )

    result = compute_period_lifecycle(start_date, end_date, dim_df=dim_df)
    summary: Dict[str, Any] = result["summary"]
    added = result["added"]

    if summary["baseline_excluded"]:
        st.caption(
            f"Arşivin ilk günü ({summary['archive_start']}) itibarıyla sicilde bulunan "
            f"{_num(summary['baseline_excluded'])} istasyon bu sayımın dışında tutuldu: "
            "bunlar döneme giren istasyonlar değil, gözleme başladığımızdaki mevcut durum."
        )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Sicile giren istasyon", _num(summary["added_count"]))
    k2.metric("Sicilden çıkan istasyon", _num(summary["removed_count"]))
    k3.metric("Net değişim", f"{summary['net_change']:+d}".replace("+", "+"))
    k4.metric("Giren kapasite", _num(summary["added_total_power_kw"], " kW"))

    if summary["added_count"] == 0:
        st.info("Seçilen aralıkta sicile giren istasyon gözlenmedi.")
        return

    p1, p2, p3, p4 = st.columns(4)
    p1.metric("En düşük güç", _num(summary["power_min_kw"], " kW"))
    p2.metric("En yüksek güç", _num(summary["power_max_kw"], " kW"))
    p3.metric("Medyan güç", _num(summary["power_median_kw"], " kW"))
    p4.metric("Ortalama güç", _num(summary["power_mean_kw"], " kW"))

    st.caption(
        f"Giren istasyonlarda toplam {_num(summary['added_socket_count'])} soket var, "
        f"bunun {_num(summary['added_dc_socket_count'])} tanesi DC. "
        f"Aralıkta {_num(summary['observed_days_in_range'])} gözlem günü bulunuyor."
    )

    st.plotly_chart(
        _tier_chart(result["by_power_tier"]), width="stretch", theme=None, config=PLOTLY_CONFIG
    )

    tab_op, tab_prov, tab_service, tab_list = st.tabs(
        ["Operatöre göre", "İle göre", "Hizmet şekline göre", "İstasyon listesi"]
    )

    with tab_op:
        st.plotly_chart(
            _bar(result["by_operator"], "Operatör", "Döneme en çok istasyon ekleyen operatörler",
                 TOKENS["primary_teal"]),
            width="stretch", theme=None, config=PLOTLY_CONFIG,
        )
        st.dataframe(result["by_operator"], width="stretch", hide_index=True)

    with tab_prov:
        st.plotly_chart(
            _bar(result["by_province"], "İl", "Döneme en çok istasyon eklenen iller",
                 TOKENS.get("accent_alt", TOKENS["primary_teal"])),
            width="stretch", theme=None, config=PLOTLY_CONFIG,
        )
        st.dataframe(result["by_province"], width="stretch", hide_index=True)

    with tab_service:
        st.dataframe(result["by_service_type"], width="stretch", hide_index=True)
        st.caption(
            "Halka kapalı istasyonlar yalnızca kendi filolarına hizmet veriyor; "
            "pazar yorumu yaparken bu ayrımı göz önünde bulundurun."
        )

    with tab_list:
        columns = [c for c in
                   ["station_id", "station_name", "province", "operator_name", "service_type",
                    "total_power_kw", "socket_count", "dc_socket_count", "power_tier", "first_seen"]
                   if c in added.columns]
        table = added[columns].sort_values("first_seen", ascending=False)
        st.dataframe(table, width="stretch", hide_index=True)
        st.caption(
            "`first_seen` kurulum tarihi değil, istasyonun arşivimizde ilk göründüğü gündür."
        )

    if summary["removed_count"]:
        with st.expander(f"Sicilden çıkan {_num(summary['removed_count'])} istasyon"):
            removed = result["removed"]
            cols = [c for c in
                    ["station_id", "station_name", "province", "operator_name",
                     "total_power_kw", "first_seen", "last_seen"]
                    if c in removed.columns]
            st.dataframe(
                removed[cols].sort_values("last_seen", ascending=False),
                width="stretch", hide_index=True,
            )
            st.caption(
                "Bu istasyonlar arşivin son gününde sicilde görünmüyor. "
                "Kaynak bir kaydı neden yayınlamayı bıraktığını açıklamıyor."
            )
