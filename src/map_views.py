"""
Interactive Offline-Capable Türkiye Map Builders (Phase A).

Renders:
1. 81-province choropleth map using the verified bundled Apache-2.0 GeoJSON asset
   (`data/reference/tr_provinces_81.geojson`, derived from alpers/Turkey-Maps-GeoJSON).
2. Unique station location map (1 marker per station_id) and optional lightweight
   grid density overlay using Plotly Geo projections with zero external tile calls.

Geometry is used strictly for visualization and never alters archive province assignments.
"""

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from src.regional_analytics import PROVINCE_CODE_TO_NAME
from src.ui_theme import CHOROPLETH_TEAL_SCALE, FONT_STACK, TOKENS


GEOJSON_PROVENANCE: Dict[str, str] = {
    "source_repo": "alpers/Turkey-Maps-GeoJSON",
    "source_url": "https://raw.githubusercontent.com/alpers/Turkey-Maps-GeoJSON/8bbe6554c83c45dbe3605b470d0948f499478dbc/tr-cities.json",
    "commit_sha": "8bbe6554c83c45dbe3605b470d0948f499478dbc",
    "sha256": "8fe1cf3fbac8fab8a5fe7ebfc588dd01d62802ca994bf959f715c991a8382e11",
    "license": "Apache-2.0",
    "retrieval_date": "2026-12-07",
}

CHOROPLETH_METRICS: Dict[str, Dict[str, str]] = {
    "Benzersiz Soket Sayısı": {"col": "unique_sockets", "fmt": ",.0f", "unit": "soket"},
    "Kayıtlı İstasyon Sayısı": {"col": "unique_stations", "fmt": ",.0f", "unit": "istasyon"},
    "AC Soket Sayısı": {"col": "ac_socket_count", "fmt": ",.0f", "unit": "AC soket"},
    "DC Soket Sayısı": {"col": "dc_socket_count", "fmt": ",.0f", "unit": "DC soket"},
    "DC Soket Payı (%)": {"col": "dc_share_pct", "fmt": ".2f", "unit": "%"},
    "Kayıtta Görülen Operatör Sayısı": {"col": "operator_count", "fmt": ",.0f", "unit": "operatör"},
    "Toplam Anma Gücü (kW*)": {"col": "total_socket_power_kw", "fmt": ",.1f", "unit": "kW*"},
    "İstasyon Başına Ort. Soket": {"col": "sockets_per_station", "fmt": ".2f", "unit": "soket/ist."},
    "Geçerli Soket Ort. Gücü (kW*)": {"col": "avg_valid_power_kw", "fmt": ".2f", "unit": "kW*"},
    "Ulusal Altyapı Payı — Soket (%)": {"col": "socket_share_national_pct", "fmt": ".2f", "unit": "%"},
    "Seçili Operatör Varlığı (Soket)": {"col": "operator_sockets", "fmt": ",.0f", "unit": "soket"},
}


def get_turkey_geojson_path() -> Path:
    repo_root = Path(__file__).resolve().parent.parent
    return repo_root / "data" / "reference" / "tr_provinces_81.geojson"


def load_and_validate_turkey_geojson(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Loads and validates the bundled 81-province GeoJSON file.

    Verifies SHA-256 (for the bundled asset), 81 unique province codes ('01'..'81'),
    and non-empty polygon geometries. Assigns zero-padded `id` on each feature for
    deterministic Plotly matching.
    """
    target = Path(path) if path is not None else get_turkey_geojson_path()
    raw_bytes = target.read_bytes()
    if path is None:
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        if actual_sha != GEOJSON_PROVENANCE["sha256"]:
            raise ValueError(
                f"GeoJSON checksum mismatch: expected {GEOJSON_PROVENANCE['sha256'][:12]}, got {actual_sha[:12]}"
            )

    geojson = json.loads(raw_bytes.decode("utf-8"))
    if geojson.get("type") != "FeatureCollection":
        raise ValueError("GeoJSON root must be a FeatureCollection.")

    features = geojson.get("features", [])
    if len(features) != 81:
        raise ValueError(f"Expected 81 province features in GeoJSON, found {len(features)}.")

    seen_codes = set()
    for feat in features:
        props = feat.get("properties") or {}
        num = props.get("number")
        if num is None:
            raise ValueError("GeoJSON feature missing properties.number.")
        code = f"{int(num):02d}"
        if code not in PROVINCE_CODE_TO_NAME:
            raise ValueError(f"Unexpected province code in GeoJSON: {code}")
        geom = feat.get("geometry") or {}
        if geom.get("type") not in ("Polygon", "MultiPolygon") or not geom.get("coordinates"):
            raise ValueError(f"Invalid geometry for province {code}.")
        feat["id"] = code
        props["province_code"] = code
        props["canonical_name"] = PROVINCE_CODE_TO_NAME[code]
        seen_codes.add(code)

    if len(seen_codes) != 81:
        raise ValueError(f"Expected 81 unique province codes, got {len(seen_codes)}.")

    return geojson


def build_province_choropleth(
    province_df: pd.DataFrame,
    geojson: Dict[str, Any],
    metric_label: str,
    metric_col: str,
    compact: bool = False,
) -> go.Figure:
    """Builds an 81-province choropleth map distinguishing missing/unobserved provinces from actual zero values."""
    all_codes = sorted(PROVINCE_CODE_TO_NAME.keys())
    plot_df = province_df.copy()
    plot_df["province_code"] = plot_df["province_code"].astype(str).str.zfill(2)
    plot_df[metric_col] = pd.to_numeric(plot_df[metric_col], errors="coerce")

    # Distinguish unobserved/missing scope rows (gray) from observed rows including actual 0 (lightest teal)
    if "has_observed_infrastructure" in plot_df.columns:
        observed_mask = plot_df["has_observed_infrastructure"].astype(bool) & plot_df[metric_col].notna()
        if metric_col == "avg_valid_power_kw" and "unique_sockets" in plot_df.columns:
            observed_mask = observed_mask & (pd.to_numeric(plot_df["unique_sockets"], errors="coerce").fillna(0) > 0)
    else:
        observed_mask = plot_df[metric_col].notna()
    obs_df = plot_df.loc[observed_mask].copy()

    fig = go.Figure()
    # Base neutral layer for all 81 provinces (explicitly marks missing/unobserved regions)
    fig.add_trace(
        go.Choropleth(
            geojson=geojson,
            locations=all_codes,
            z=[0] * len(all_codes),
            featureidkey="id",
            text=[PROVINCE_CODE_TO_NAME[c] for c in all_codes],
            colorscale=[[0, "#E2E8F0"], [1, "#E2E8F0"]],
            showscale=False,
            marker_line_color="#FFFFFF",
            marker_line_width=0.8,
            hovertemplate="<b>%{text}</b><br>İl Kodu: %{location}<br>Veri: Gözlem yok<extra></extra>",
        )
    )

    if not obs_df.empty:
        px_fig = px.choropleth(
            obs_df,
            geojson=geojson,
            locations="province_code",
            featureidkey="id",
            color=metric_col,
            hover_name="province_name",
            hover_data={
                "province_code": True,
                metric_col: True,
                "unique_stations": True,
                "unique_sockets": True,
                "dc_share_pct": ":.1f",
            }
            if not compact and "unique_stations" in obs_df.columns and "dc_share_pct" in obs_df.columns
            else {"province_code": True, metric_col: True},
            color_continuous_scale=CHOROPLETH_TEAL_SCALE,
            labels={
                "province_code": "İl Kodu",
                metric_col: metric_label,
                "unique_stations": "İstasyon",
                "unique_sockets": "Soket",
                "dc_share_pct": "DC Payı (%)",
            },
        )
        for tr in px_fig.data:
            tr.update(marker_line_color="#FFFFFF", marker_line_width=0.8)
            fig.add_trace(tr)
        fig.update_layout(coloraxis=px_fig.layout.coloraxis)

    fig.update_geos(
        fitbounds="locations",
        visible=False,
        projection_type="mercator",
        bgcolor=TOKENS["surface"],
    )
    fig.update_layout(
        margin=dict(t=6, b=6, l=0, r=0),
        height=350 if compact else 500,
        separators=",.",
        font=dict(family=FONT_STACK, size=12.5, color=TOKENS["text_primary"]),
        coloraxis_colorbar=dict(
            title=dict(text=metric_label, side="right"),
            thickness=12,
            len=0.76,
        ),
        paper_bgcolor=TOKENS["surface"],
        plot_bgcolor=TOKENS["surface"],
    )
    return fig


def build_station_location_map(
    station_df: pd.DataFrame,
    geojson: Dict[str, Any],
    show_density: bool = False,
) -> go.Figure:
    """
    Builds an offline-capable station location map (1 point per unique station)
    overlaid on the bundled 81-province GeoJSON boundaries.
    """
    all_codes = sorted(PROVINCE_CODE_TO_NAME.keys())
    fig = go.Figure()

    # Static 81-province outline layer (zero external tile requests)
    fig.add_trace(
        go.Choropleth(
            geojson=geojson,
            locations=all_codes,
            z=[0] * len(all_codes),
            featureidkey="id",
            colorscale=[[0, "#f8fafc"], [1, "#f8fafc"]],
            showscale=False,
            marker_line_color="#cbd5e1",
            marker_line_width=0.8,
            hoverinfo="skip",
        )
    )

    if not station_df.empty:
        if show_density:
            # Lightweight 0.20-degree spatial grid aggregation (~22 km cells)
            grid = station_df.copy()
            grid["_glat"] = (grid["latitude"] * 5.0).round() / 5.0
            grid["_glon"] = (grid["longitude"] * 5.0).round() / 5.0
            cells = (
                grid.groupby(["_glat", "_glon"], as_index=False)
                .agg(
                    station_count=("station_id", "count"),
                    socket_count=("socket_count", "sum"),
                )
            )
            fig.add_trace(
                go.Scattergeo(
                    lon=cells["_glon"],
                    lat=cells["_glat"],
                    mode="markers",
                    name="Yoğunluk Hücresi",
                    marker=dict(
                        size=(cells["socket_count"].clip(lower=1) ** 0.42 * 3.2).clip(lower=6, upper=28),
                        color=cells["socket_count"],
                        colorscale=[[0, "#99DFD8"], [0.5, TOKENS["primary_teal"]], [1, TOKENS["primary_navy"]]],
                        showscale=True,
                        colorbar=dict(title="Hücre Soket", thickness=12, len=0.72),
                        opacity=0.72,
                        line=dict(width=0.4, color="#ffffff"),
                    ),
                    customdata=cells[["station_count", "socket_count"]].to_numpy(),
                    hovertemplate=(
                        "<b>0.20° Izgara Hücresi</b><br>"
                        "İstasyon Sayısı: %{customdata[0]:,}<br>"
                        "Soket Sayısı: %{customdata[1]:,}<extra></extra>"
                    ),
                )
            )
        else:
            # Color by DC presence: DC-only / Karma (AC+DC) / AC-only / Soketsiz
            has_dc = station_df["dc_socket_count"] > 0
            has_ac = station_df["ac_socket_count"] > 0
            cats = pd.Series("Soketsiz / Diğer", index=station_df.index)
            cats[has_ac & ~has_dc] = "Yalnız AC"
            cats[has_dc & ~has_ac] = "Yalnız DC"
            cats[has_ac & has_dc] = "Karma (AC + DC)"

            palette = {
                "Yalnız AC": TOKENS["primary_teal"],
                "Yalnız DC": TOKENS["secondary_teal"],
                "Karma (AC + DC)": TOKENS["primary_navy"],
                "Soketsiz / Diğer": TOKENS["unknown"],
            }
            for cat, color in palette.items():
                sub = station_df[cats == cat]
                if sub.empty:
                    continue
                custom = sub[
                    [
                        "province_name",
                        "province_source",
                        "operator_name",
                        "socket_count",
                        "ac_socket_count",
                        "dc_socket_count",
                        "total_power_kw",
                        "service_type",
                        "is_green_station",
                    ]
                ].to_numpy()
                fig.add_trace(
                    go.Scattergeo(
                        lon=sub["longitude"],
                        lat=sub["latitude"],
                        mode="markers",
                        name=f"{cat} ({len(sub):,})",
                        text=sub["station_name"],
                        customdata=custom,
                        marker=dict(
                            size=5,
                            color=color,
                            opacity=0.78,
                            line=dict(width=0.3, color="#ffffff"),
                        ),
                        hovertemplate=(
                            "<b>%{text}</b><br>"
                            "İl: %{customdata[0]}<br>"
                            "Operatör: %{customdata[2]}<br>"
                            "Soket: %{customdata[3]} (AC: %{customdata[4]} / DC: %{customdata[5]})<br>"
                            "Anma Gücü: %{customdata[6]:,.1f} kW*<br>"
                            "Hizmet Şekli: %{customdata[7]} | Yeşil İstasyon: %{customdata[8]}"
                            "<extra></extra>"
                        ),
                    )
                )

    fig.update_geos(
        fitbounds="locations",
        visible=False,
        projection_type="mercator",
        bgcolor=TOKENS["surface"],
    )
    fig.update_layout(
        margin=dict(t=8, b=8, l=0, r=0),
        height=500,
        separators=",.",
        font=dict(family=FONT_STACK, size=12.5, color=TOKENS["text_primary"]),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0),
        paper_bgcolor=TOKENS["surface"],
        plot_bgcolor=TOKENS["surface"],
    )
    return fig
