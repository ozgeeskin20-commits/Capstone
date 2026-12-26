"""Structured A4 PDF analytical report generator for all 11 dashboard pages.

Design guarantees:
- Consumes ONLY the active page's already-computed metrics, Plotly figures,
  summary tables, active filters, and verified notes (zero duplicate math).
- Never makes network calls, never triggers data collection, never writes to
  repository data directories.
- Fails closed on any chart rendering error (`PdfChartRenderError`) instead of
  silently returning an incomplete PDF.
- Produces clean white-background A4 reports matching the dashboard's navy
  (#102B3A) and teal (#087E89) visual language, with full Turkish Unicode
  character support, English localization when `lang == "en"`, explicit table
  row counts, and accurate `Page X / Y` footers.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.colors as pc
import plotly.graph_objects as go

from src.report_recorder import ReportCapture

ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")

# Brand palette aligned with src/ui_theme.py
NAVY = "#102B3A"
TEAL = "#087E89"
TEAL_LIGHT = "#31B5A5"
SURFACE = "#F8FAFC"
BORDER = "#CBD5E1"
BORDER_LIGHT = "#E2E8F0"
TEXT_PRIMARY = "#102B3A"
TEXT_MUTED = "#475569"

DEFAULT_MAX_TABLE_ROWS = 15
DEFAULT_MAX_TABLE_COLS = 8

_TR_SLUG_MAP = str.maketrans({
    "ç": "c", "Ç": "c", "ğ": "g", "Ğ": "g", "ı": "i", "İ": "i",
    "ö": "o", "Ö": "o", "ş": "s", "Ş": "s", "ü": "u", "Ü": "u",
})

_LABELS: Dict[str, Dict[str, str]] = {
    "tr": {
        "eyebrow": "EV INTELLIGENCE · TÜRKİYE ŞARJ PİYASASI ANALİTİĞİ",
        "generated_at": "Oluşturulma Tarihi",
        "data_period": "Veri Tarihi / Dönemi",
        "scope_filters": "Kapsam ve Seçili Filtreler",
        "kpi_section": "Temel Göstergeler",
        "insights_section": "Özet Bulgular",
        "charts_section": "Analitik Grafikler",
        "tables_section": "Özet Tablolar",
        "notes_section": "Kaynak ve Yöntem Notları",
        "page_num": "Sayfa {page} / {total}",
        "rows_truncated": "Gösterilen satır: ilk {shown} / {total} (tam tablo dashboard üzerinde görüntülenebilir)",
        "rows_all": "Gösterilen satır: {shown} / {total} (tüm satırlar)",
        "extra_cols": " (+{extra} ek sütun dashboard tablosunda)",
        "no_filters": "Filtre uygulanmadı (tüm kapsam)",
        "chart_default": "Grafik {idx}",
        "table_default": "Özet Tablo {idx}",
        "ts_suffix": "TSİ",
    },
    "en": {
        "eyebrow": "EV INTELLIGENCE · TÜRKİYE EV CHARGING MARKET ANALYTICS",
        "generated_at": "Generated On",
        "data_period": "Data Date / Period",
        "scope_filters": "Scope & Selected Filters",
        "kpi_section": "Key Indicators",
        "insights_section": "Key Findings",
        "charts_section": "Analytical Charts",
        "tables_section": "Summary Tables",
        "notes_section": "Sources & Methodology Notes",
        "page_num": "Page {page} / {total}",
        "rows_truncated": "Showing first {shown} of {total} rows (full table available in the dashboard)",
        "rows_all": "Showing all {shown} of {total} rows",
        "extra_cols": " (+{extra} additional columns in dashboard)",
        "no_filters": "No filters applied (full scope)",
        "chart_default": "Chart {idx}",
        "table_default": "Summary Table {idx}",
        "ts_suffix": "TRT",
    },
}


class PdfReportError(RuntimeError):
    """Base error raised when structured PDF report generation fails."""


class PdfChartRenderError(PdfReportError):
    """Raised when converting any Plotly chart to a static PNG image fails."""


@dataclass
class PdfReportRequest:
    """Complete, self-contained specification for rendering one page's PDF report."""

    page_id: str
    page_title: str
    lang: str
    data_period: str
    scope_filters: List[Tuple[str, str]]
    capture: ReportCapture
    methodology_notes: List[str] = field(default_factory=list)
    data_fingerprint: str = ""
    generated_at: Optional[str] = None
    max_table_rows: int = DEFAULT_MAX_TABLE_ROWS
    max_table_cols: int = DEFAULT_MAX_TABLE_COLS


def _normalize_for_hash(obj: Any) -> Any:
    """Deterministically normalizes Python/NumPy/Pandas structures for SHA-256 hashing."""
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        if pd.isna(obj):
            return "__NaN__"
        return round(obj, 8)
    if isinstance(obj, dict):
        out = {}
        for k in sorted(obj.keys(), key=str):
            ks = str(k)
            if ks == "geojson" and isinstance(obj[k], dict):
                feats = obj[k].get("features") or []
                out[ks] = {"type": obj[k].get("type"), "feature_count": len(feats)}
            else:
                out[ks] = _normalize_for_hash(obj[k])
        return out
    if isinstance(obj, (list, tuple)):
        return [_normalize_for_hash(v) for v in obj]
    # Handle NumPy arrays / scalars and pandas Series/Index cleanly without heavy copies
    if hasattr(obj, "tolist"):
        try:
            return _normalize_for_hash(obj.tolist())
        except Exception:
            pass
    if hasattr(obj, "item"):
        try:
            return _normalize_for_hash(obj.item())
        except Exception:
            pass
    return str(obj)


def _fingerprint_chart(chart_entry: Dict[str, Any]) -> Dict[str, Any]:
    """Builds a fast, deterministic fingerprint of a Plotly figure's data, titles, and layout."""
    fig = chart_entry.get("figure")
    fig_json: Dict[str, Any] = {}
    if fig is not None and hasattr(fig, "to_plotly_json"):
        try:
            raw = fig.to_plotly_json()
            traces = []
            for tr in raw.get("data") or []:
                if not isinstance(tr, dict):
                    continue
                trace_fp = {
                    k: _normalize_for_hash(tr[k])
                    for k in (
                        "type", "name", "mode", "orientation", "x", "y", "z",
                        "values", "labels", "locations", "featureidkey",
                        "lon", "lat", "text", "zmin", "zmax", "colorscale",
                        "coloraxis", "showscale", "marker",
                    )
                    if k in tr
                }
                if "geojson" in tr and isinstance(tr["geojson"], dict):
                    trace_fp["geojson_features"] = len(tr["geojson"].get("features") or [])
                traces.append(trace_fp)
            layout = raw.get("layout") or {}
            layout_fp = {
                k: _normalize_for_hash(layout[k])
                for k in ("title", "xaxis", "yaxis", "yaxis2", "coloraxis", "barmode", "geo")
                if k in layout
            }
            fig_json = {"traces": traces, "layout": layout_fp}
        except Exception:
            fig_json = {"repr": repr(fig)}
    return {
        "title": str(chart_entry.get("title") or ""),
        "subtitle": str(chart_entry.get("subtitle") or ""),
        "figure": fig_json,
    }


def _fingerprint_table(
    table_entry: Dict[str, Any],
    max_rows: int = DEFAULT_MAX_TABLE_ROWS,
    max_cols: int = DEFAULT_MAX_TABLE_COLS,
) -> Dict[str, Any]:
    """Builds an order-preserving deterministic fingerprint of a captured DataFrame."""
    df = table_entry.get("df")
    if not isinstance(df, pd.DataFrame):
        return {"title": str(table_entry.get("title") or ""), "rows": 0}

    kept_cols = [c for c in df.columns if not _is_url_series(df[c])]
    if not kept_cols:
        kept_cols = list(df.columns)
    display_cols = kept_cols[:max_cols]
    shown = df[display_cols].head(max_rows)
    rows_fp = [
        [_normalize_for_hash(val) for val in row]
        for row in shown.itertuples(index=False, name=None)
    ]
    return {
        "title": str(table_entry.get("title") or ""),
        "subtitle": str(table_entry.get("subtitle") or ""),
        "total_rows": int(len(df)),
        "all_columns": [str(c) for c in df.columns],
        "display_columns": [str(c) for c in display_cols],
        "column_labels": {str(k): str(v) for k, v in (table_entry.get("column_labels") or {}).items()},
        "shown_rows": rows_fp,
    }


def compute_report_state_hash(
    *,
    page_id: str,
    lang: str,
    data_fingerprint: str,
    scope_filters: Sequence[Tuple[str, str]],
    metrics: Sequence[Dict[str, str]],
    charts: Optional[Sequence[Dict[str, Any]]] = None,
    tables: Optional[Sequence[Dict[str, Any]]] = None,
    narratives: Optional[Sequence[Dict[str, str]]] = None,
    notes: Optional[Sequence[str]] = None,
    methodology_notes: Optional[Sequence[str]] = None,
    chart_count: Optional[int] = None,
    table_count: Optional[int] = None,
) -> str:
    """Computes a deterministic content-aware SHA-256 hash so stale PDFs are always invalidated.

    Excludes wall-clock generation timestamps so identical report state keeps its cached PDF.
    """
    chart_fps = [_fingerprint_chart(c) for c in (charts or ())]
    table_fps = [_fingerprint_table(t) for t in (tables or ())]
    narrative_fps = [
        [str(n.get("heading") or ""), str(n.get("text") or "")]
        for n in (narratives or ())
    ]
    all_notes = [str(n) for n in (notes or ())] + [str(n) for n in (methodology_notes or ())]

    payload = {
        "page_id": page_id,
        "lang": lang,
        "data_fingerprint": data_fingerprint,
        "scope_filters": [[str(k), str(v)] for k, v in scope_filters],
        "metrics": [
            [m.get("label", ""), m.get("value", ""), m.get("delta", "")]
            for m in metrics
        ],
        "chart_count": int(chart_count) if chart_count is not None else len(chart_fps),
        "table_count": int(table_count) if table_count is not None else len(table_fps),
        "charts": chart_fps,
        "tables": table_fps,
        "narratives": narrative_fps,
        "notes": all_notes,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_pdf_filename(page_id: str, lang: str, when: Optional[datetime] = None) -> str:
    """Returns a clean, filesystem-safe PDF download filename."""
    now = when or datetime.now(ISTANBUL_TZ)
    slug = page_id.translate(_TR_SLUG_MAP).lower()
    slug = re.sub(r"[^a-z0-9]+", "_", slug).strip("_") or "rapor"
    lang_code = "en" if lang == "en" else "tr"
    return f"ev_intelligence_{slug}_{now.strftime('%Y-%m-%d')}_{lang_code}.pdf"


def format_generated_timestamp(lang: str, when: Optional[datetime] = None) -> str:
    """Formats report generation timestamp in Europe/Istanbul."""
    now = when or datetime.now(ISTANBUL_TZ)
    suffix = _LABELS["en" if lang == "en" else "tr"]["ts_suffix"]
    if lang == "en":
        return f"{now.strftime('%Y-%m-%d %H:%M')} {suffix}"
    return f"{now.strftime('%d.%m.%Y %H:%M')} {suffix}"


def _esc(text: Any) -> str:
    return html.escape(str(text) if text is not None else "", quote=True)


def _is_url_series(series: pd.Series) -> bool:
    non_null = series.dropna().astype(str).str.strip()
    if non_null.empty:
        return False
    sample = non_null.head(10)
    return bool(sample.str.startswith(("http://", "https://")).all())


def _format_cell_value(val: Any, lang: str) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)) or pd.isna(val):
        return "—"
    if isinstance(val, bool):
        if lang == "en":
            return "Yes" if val else "No"
        return "Evet" if val else "Hayır"
    if isinstance(val, int):
        s = f"{val:,}"
        return s if lang == "en" else s.replace(",", ".")
    if isinstance(val, float):
        if val.is_integer() and abs(val) >= 100:
            s = f"{int(round(val)):,}"
            return s if lang == "en" else s.replace(",", ".")
        s = f"{val:,.2f}".rstrip("0").rstrip(".")
        if lang == "en":
            return s
        return s.replace(",", "_").replace(".", ",").replace("_", ".")
    text = str(val).strip()
    if not text or text.lower() in ("nan", "none", "nat"):
        return "—"
    if len(text) > 90:
        return text[:87] + "…"
    return text


def _sample_color(colorscale: Any, norm_val: float) -> str:
    """Maps a normalized [0, 1] value through a Plotly colorscale safely."""
    v = max(0.0, min(1.0, float(norm_val)))
    if not colorscale:
        return "#087E89"
    # Handle both [[pos, color], ...] and list-of-colors formats
    if isinstance(colorscale, (list, tuple)) and colorscale:
        if isinstance(colorscale[0], (list, tuple)) and len(colorscale[0]) == 2:
            if len(colorscale) == 1:
                return str(colorscale[0][1])
            scale = [[float(p), str(c)] for p, c in colorscale]
            if scale[0][0] == scale[-1][0]:
                return scale[0][1]
            return pc.sample_colorscale(scale, [v])[0]
        return pc.sample_colorscale(list(colorscale), [v])[0]
    return "#087E89"


def _extract_feature_key(feature: Dict[str, Any], featureidkey: str) -> Optional[str]:
    if not featureidkey or featureidkey == "id":
        val = feature.get("id")
        return str(val) if val is not None else None
    cur: Any = feature
    for part in featureidkey.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return str(cur) if cur is not None else None


def _convert_geo_for_offline_export(fig: go.Figure) -> go.Figure:
    """Converts bundled-GeoJSON Choropleth/Scattergeo maps to offline Cartesian polygons.

    Prevents Plotly/Kaleido from attempting to download `world_110m.json` from
    `cdn.plot.ly`, ensuring 100% offline, deterministic map rendering with
    exact values, colorscales, and colorbar preserved.
    """
    out = go.Figure()
    colorbar_added = False

    for trace in fig.data:
        t_type = getattr(trace, "type", "")
        if t_type == "choropleth":
            geojson = getattr(trace, "geojson", None)
            if not isinstance(geojson, dict) or "features" not in geojson:
                # No bundled geojson — fall back to original figure
                return fig
            fid_key = getattr(trace, "featureidkey", None) or "id"
            raw_locs = getattr(trace, "locations", None)
            locs = list(raw_locs) if raw_locs is not None else []
            raw_zs = getattr(trace, "z", None)
            zs = list(raw_zs) if raw_zs is not None else []
            val_by_loc: Dict[str, float] = {}
            for loc, z_val in zip(locs, zs):
                if z_val is not None and not pd.isna(z_val):
                    val_by_loc[str(loc)] = float(z_val)

            zmin = getattr(trace, "zmin", None)
            zmax = getattr(trace, "zmax", None)
            cscale = getattr(trace, "colorscale", None)
            cb_obj = getattr(trace, "colorbar", None)
            coloraxis_name = getattr(trace, "coloraxis", None)
            ca_obj = getattr(fig.layout, coloraxis_name, None) if coloraxis_name else None
            if cscale is None and ca_obj is not None:
                cscale = getattr(ca_obj, "colorscale", None)
            if zmin is None and ca_obj is not None:
                zmin = getattr(ca_obj, "cmin", None)
            if zmax is None and ca_obj is not None:
                zmax = getattr(ca_obj, "cmax", None)
            if (cb_obj is None or not cb_obj.to_plotly_json()) and ca_obj is not None:
                cb_obj = getattr(ca_obj, "colorbar", None)

            if val_by_loc:
                if zmin is None:
                    zmin = min(val_by_loc.values())
                if zmax is None:
                    zmax = max(val_by_loc.values())
            else:
                zmin, zmax = 0.0, 1.0
            span = (float(zmax) - float(zmin)) if float(zmax) > float(zmin) else 0.0

            # Normalize tuple-of-tuples colorscale into list-of-lists for Plotly Scatter
            norm_cscale = None
            if cscale is not None:
                norm_cscale = [[float(p), str(c)] for p, c in cscale] if isinstance(cscale[0], (list, tuple)) else list(cscale)

            line_cfg = getattr(getattr(trace, "marker", None), "line", None)
            line_color = getattr(line_cfg, "color", None) or "#FFFFFF"
            line_width = getattr(line_cfg, "width", None) or 0.8

            for feat in geojson.get("features", []):
                fkey = _extract_feature_key(feat, fid_key)
                if fkey not in val_by_loc:
                    continue
                norm = ((val_by_loc[fkey] - float(zmin)) / span) if span > 0 else 1.0
                fill_color = _sample_color(norm_cscale, norm)
                geom = feat.get("geometry") or {}
                gtype = geom.get("type")
                coords = geom.get("coordinates") or []
                polygons = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
                for poly in polygons:
                    if not poly:
                        continue
                    ring = poly[0]
                    if not ring:
                        continue
                    xs = [pt[0] for pt in ring]
                    ys = [pt[1] for pt in ring]
                    out.add_trace(
                        go.Scatter(
                            x=xs,
                            y=ys,
                            mode="lines",
                            fill="toself",
                            fillcolor=fill_color,
                            line=dict(color=line_color, width=float(line_width)),
                            showlegend=False,
                            hoverinfo="skip",
                        )
                    )

            showscale = getattr(trace, "showscale", None)
            if showscale is None and ca_obj is not None:
                showscale = getattr(ca_obj, "showscale", True)
            if showscale is not False and not colorbar_added and val_by_loc and norm_cscale:
                cb_dict = cb_obj.to_plotly_json() if cb_obj is not None else {}
                out.add_trace(
                    go.Scatter(
                        x=[None],
                        y=[None],
                        mode="markers",
                        marker=dict(
                            size=0.1,
                            color=[float(zmin), float(zmax)],
                            colorscale=norm_cscale,
                            cmin=float(zmin),
                            cmax=float(zmax),
                            showscale=True,
                            colorbar=cb_dict,
                        ),
                        showlegend=False,
                        hoverinfo="skip",
                    )
                )
                colorbar_added = True

        elif t_type == "scattergeo":
            raw_lons = getattr(trace, "lon", None)
            raw_lats = getattr(trace, "lat", None)
            lons = list(raw_lons) if raw_lons is not None else []
            lats = list(raw_lats) if raw_lats is not None else []
            if not lons or not lats:
                continue
            marker_json = trace.marker.to_plotly_json() if getattr(trace, "marker", None) else {}
            out.add_trace(
                go.Scatter(
                    x=lons,
                    y=lats,
                    mode=getattr(trace, "mode", "markers") or "markers",
                    name=getattr(trace, "name", None),
                    marker=marker_json,
                    text=getattr(trace, "text", None),
                    showlegend=bool(getattr(trace, "showlegend", False)),
                    hoverinfo="skip",
                )
            )

    if not out.data:
        return fig

    # Preserve title & legend from original figure; apply accurate Turkey aspect ratio (1 / cos(39 deg) ~= 1.287)
    title_obj = fig.layout.title.to_plotly_json() if getattr(fig.layout, "title", None) else {}
    legend_obj = fig.layout.legend.to_plotly_json() if getattr(fig.layout, "legend", None) else {}
    out.update_layout(
        title=title_obj,
        legend=legend_obj,
        margin=dict(t=36 if title_obj.get("text") else 12, b=12, l=12, r=70 if colorbar_added else 12),
        xaxis=dict(visible=False, showgrid=False, zeroline=False),
        yaxis=dict(visible=False, showgrid=False, zeroline=False, scaleanchor="x", scaleratio=1.287),
    )
    return out


def _prepare_print_figure(figure: Any) -> Tuple[go.Figure, int, int]:
    """Clones a Plotly figure and applies print-safe white-background sizing."""
    fig = go.Figure(figure)
    has_geo = any(getattr(tr, "type", "") in ("choropleth", "scattergeo") for tr in fig.data)
    if has_geo:
        fig = _convert_geo_for_offline_export(fig)
    has_hbar = any(getattr(tr, "orientation", None) == "h" for tr in fig.data)

    raw_h = getattr(fig.layout, "height", None)
    base_h = int(raw_h) if isinstance(raw_h, (int, float)) and raw_h > 0 else 380

    if has_geo:
        export_w, export_h = 1040, 480
    elif has_hbar:
        export_w, export_h = 1000, max(440, min(640, base_h + 60))
    else:
        export_w, export_h = 1000, max(420, min(580, base_h + 50))

    fig.update_layout(
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(family="Segoe UI, Arial, DejaVu Sans, sans-serif", color=TEXT_PRIMARY, size=12),
        autosize=False,
        width=export_w,
        height=export_h,
    )
    if not has_geo:
        fig.update_xaxes(automargin=True)
        fig.update_yaxes(automargin=True)
    return fig, export_w, export_h


_KALEIDO_LOCK = threading.Lock()


def _ensure_kaleido_sync_server(force_restart: bool = False) -> None:
    """Starts (or cleanly restarts) Kaleido's reusable sync browser server."""
    try:
        import kaleido

        if force_restart:
            stop_fn = getattr(kaleido, "stop_sync_server", None)
            if callable(stop_fn):
                try:
                    stop_fn(silence_warnings=True)
                except Exception:
                    pass
        start_fn = getattr(kaleido, "start_sync_server", None)
        if callable(start_fn):
            start_fn(silence_warnings=True)
    except Exception:
        pass


def _export_plotly_png_once(fig: go.Figure, width: int, height: int, scale: int) -> bytes:
    """Exports a single Plotly figure to PNG bytes using Kaleido's sync server when available."""
    try:
        import kaleido

        calc_fn = getattr(kaleido, "calc_fig_sync", None)
        if callable(calc_fn):
            return calc_fn(
                fig.to_plotly_json(),
                opts={"format": "png", "width": width, "height": height, "scale": scale},
            )
    except ImportError:
        pass
    return fig.to_image(format="png", width=width, height=height, scale=scale)


def render_plotly_to_png(
    figure: Any,
    title: str = "",
    scale: int = 2,
) -> bytes:
    """Converts a Plotly figure to crisp PNG bytes via Kaleido; thread-safe & fail-closed.

    Serializes browser access with `_KALEIDO_LOCK` and performs one clean browser-server
    restart retry if a stale/crashed headless browser causes a transient failure.
    """
    fig, width, height = _prepare_print_figure(figure)
    last_exc: Optional[Exception] = None
    with _KALEIDO_LOCK:
        for attempt in range(2):
            try:
                _ensure_kaleido_sync_server(force_restart=(attempt == 1))
                png_bytes = _export_plotly_png_once(fig, width=width, height=height, scale=scale)
                if (
                    isinstance(png_bytes, (bytes, bytearray))
                    and len(png_bytes) >= 256
                    and bytes(png_bytes).startswith(b"\x89PNG\r\n\x1a\n")
                ):
                    return bytes(png_bytes)
                last_exc = PdfChartRenderError(f"Grafik geçerli PNG çıktısı üretmedi ({title or 'Plotly'}).")
            except Exception as exc:
                last_exc = exc

    label = title or "Plotly"
    if isinstance(last_exc, PdfChartRenderError):
        raise last_exc
    raise PdfChartRenderError(f"Grafik PNG dönüşümü başarısız ({label}): {last_exc}") from last_exc


def _build_kpi_html(metrics: Sequence[Dict[str, str]], labels: Dict[str, str]) -> str:
    if not metrics:
        return ""
    # Group into balanced rows of 3 (or 2 when 2/4 metrics so cards stay wide and even)
    cols = 2 if len(metrics) in (2, 4) else 3
    rows_html: List[str] = []
    for start in range(0, len(metrics), cols):
        chunk = list(metrics[start : start + cols])
        cells: List[str] = []
        width_pct = round(100.0 / cols, 2)
        for item in chunk:
            delta_html = (
                f'<div class="kpi-delta">{_esc(item["delta"])}</div>'
                if item.get("delta")
                else ""
            )
            cells.append(
                f'<td class="kpi-cell" style="width:{width_pct}%;">'
                f'<div class="kpi-card">'
                f'<div class="kpi-label">{_esc(item.get("label", ""))}</div>'
                f'<div class="kpi-value">{_esc(item.get("value", "-"))}</div>'
                f"{delta_html}"
                f"</div></td>"
            )
        while len(cells) < cols:
            cells.append(f'<td class="kpi-cell kpi-empty" style="width:{width_pct}%;"></td>')
        rows_html.append(f'<table class="kpi-row"><tr>{"".join(cells)}</tr></table>')

    return (
        f'<div class="section-heading">{_esc(labels["kpi_section"])}</div>'
        + "".join(rows_html)
    )


def _build_narratives_html(narratives: Sequence[Dict[str, str]], labels: Dict[str, str]) -> str:
    if not narratives:
        return ""
    parts: List[str] = []
    seen = set()
    for item in narratives:
        text = (item.get("text") or "").strip()
        heading = (item.get("heading") or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        h_html = f'<div class="insight-title">{_esc(heading)}</div>' if heading else ""
        parts.append(f'<div class="insight-box">{h_html}<p class="insight-text">{_esc(text)}</p></div>')
    if not parts:
        return ""
    return f'<div class="section-heading">{_esc(labels["insights_section"])}</div>' + "".join(parts)


def _build_table_html(
    table_entry: Dict[str, Any],
    idx: int,
    lang: str,
    labels: Dict[str, str],
    max_rows: int,
    max_cols: int,
) -> str:
    df: pd.DataFrame = table_entry["df"]
    col_labels: Dict[str, str] = table_entry.get("column_labels") or {}
    total_rows = len(df)
    if total_rows == 0:
        return ""

    # Filter out raw URL columns (which distort PDF table widths) while preserving data columns
    kept_cols = [c for c in df.columns if not _is_url_series(df[c])]
    if not kept_cols:
        kept_cols = list(df.columns)
    extra_cols = max(0, len(kept_cols) - max_cols)
    display_cols = kept_cols[:max_cols]

    shown_df = df[display_cols].head(max_rows)
    shown_rows = len(shown_df)

    title = table_entry.get("title") or labels["table_default"].format(idx=idx)
    subtitle = table_entry.get("subtitle") or ""
    if total_rows > shown_rows:
        row_note = labels["rows_truncated"].format(shown=shown_rows, total=total_rows)
    else:
        row_note = labels["rows_all"].format(shown=shown_rows, total=total_rows)
    if extra_cols > 0:
        row_note += labels["extra_cols"].format(extra=extra_cols)

    headers = "".join(
        f"<th>{_esc(col_labels.get(str(col), str(col)))}</th>"
        for col in display_cols
    )
    body_rows: List[str] = []
    for r_idx, (_, row) in enumerate(shown_df.iterrows()):
        row_cls = " alt" if r_idx % 2 == 1 else ""
        tds = "".join(
            f"<td>{_esc(_format_cell_value(row[col], lang))}</td>"
            for col in display_cols
        )
        body_rows.append(f'<tr class="data-row{row_cls}">{tds}</tr>')

    sub_html = f'<div class="block-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        f'<div class="table-block">'
        f'<div class="block-title">{_esc(title)}</div>'
        f"{sub_html}"
        f'<div class="table-meta">{_esc(row_note)}</div>'
        f'<table class="data-table">'
        f"<thead><tr>{headers}</tr></thead>"
        f'<tbody>{"".join(body_rows)}</tbody>'
        f"</table>"
        f"</div>"
    )


def _build_notes_html(
    capture_notes: Sequence[str],
    methodology_notes: Sequence[str],
    labels: Dict[str, str],
) -> str:
    combined: List[str] = []
    seen_norm = set()
    for note in list(capture_notes) + list(methodology_notes):
        cleaned = " ".join(str(note).replace("**", "").replace("`", "").split()).strip()
        if not cleaned:
            continue
        key = cleaned.lower()[:60]
        if key in seen_norm:
            continue
        seen_norm.add(key)
        combined.append(cleaned)
    if not combined:
        return ""
    lis = "".join(f"<li>{_esc(n)}</li>" for n in combined)
    return (
        f'<table class="notes-card"><tr><td class="notes-card-td">'
        f'<div class="notes-title">{_esc(labels["notes_section"])}</div>'
        f'<ul class="notes-list">{lis}</ul>'
        f"</td></tr></table>"
    )


_PDF_CSS = f"""
body {{
    font-family: sans-serif;
    color: {TEXT_PRIMARY};
    font-size: 9.2pt;
    line-height: 1.42;
    margin: 0;
    padding: 0;
}}
.report-header {{
    border-bottom: 2pt solid {TEAL};
    padding-bottom: 8pt;
    margin-bottom: 10pt;
}}
.eyebrow {{
    font-size: 7.5pt;
    font-weight: bold;
    color: {TEAL};
    letter-spacing: 0.6pt;
    margin-bottom: 3pt;
}}
.report-title {{
    font-size: 17pt;
    font-weight: bold;
    color: {NAVY};
    margin: 0;
    line-height: 1.2;
}}
.meta-box {{
    background-color: {SURFACE};
    border: 0.75pt solid {BORDER};
    border-left: 3pt solid {TEAL};
    padding: 7pt 10pt;
    margin-bottom: 12pt;
    page-break-inside: avoid;
}}
.meta-table {{
    width: 100%;
    border-collapse: collapse;
}}
.meta-table td {{
    padding: 2pt 4pt;
    vertical-align: top;
    font-size: 8.4pt;
}}
.meta-key {{
    width: 28%;
    font-weight: bold;
    color: {NAVY};
}}
.meta-val {{
    width: 72%;
    color: {TEXT_MUTED};
}}
.section-heading {{
    font-size: 11.2pt;
    font-weight: bold;
    color: {NAVY};
    border-bottom: 0.75pt solid {BORDER_LIGHT};
    padding-bottom: 3pt;
    margin-top: 12pt;
    margin-bottom: 7pt;
    page-break-after: avoid;
}}
.kpi-row {{
    width: 100%;
    border-collapse: separate;
    border-spacing: 6pt 0;
    margin: 0 -6pt 6pt -6pt;
    page-break-inside: avoid;
}}
.kpi-cell {{
    vertical-align: top;
    padding: 0;
}}
.kpi-card {{
    background-color: #FFFFFF;
    border: 0.75pt solid {BORDER_LIGHT};
    border-top: 2pt solid {TEAL};
    padding: 7pt 8pt;
}}
.kpi-label {{
    font-size: 7.8pt;
    color: {TEXT_MUTED};
    margin-bottom: 3pt;
    line-height: 1.25;
}}
.kpi-value {{
    font-size: 13pt;
    font-weight: bold;
    color: {NAVY};
    line-height: 1.18;
    margin-bottom: 2pt;
}}
.kpi-delta {{
    font-size: 7.4pt;
    color: {TEAL};
    line-height: 1.25;
}}
.insight-box {{
    background-color: {SURFACE};
    border: 0.75pt solid {BORDER_LIGHT};
    border-left: 2.5pt solid {NAVY};
    padding: 7pt 10pt;
    margin-bottom: 8pt;
    page-break-inside: avoid;
}}
.insight-title {{
    font-size: 9.2pt;
    font-weight: bold;
    color: {NAVY};
    margin-bottom: 3pt;
}}
.insight-text {{
    margin: 0;
    font-size: 8.6pt;
    color: {TEXT_PRIMARY};
}}
.chart-card {{
    width: 100%;
    border-collapse: collapse;
    margin-bottom: 10pt;
    page-break-inside: avoid;
}}
.chart-card-td {{
    border: 0.75pt solid {BORDER_LIGHT};
    background-color: #FFFFFF;
    padding: 8pt 9pt;
    vertical-align: top;
}}
.block-title {{
    font-size: 9.8pt;
    font-weight: bold;
    color: {NAVY};
    margin-bottom: 2pt;
}}
.block-sub {{
    font-size: 7.9pt;
    color: {TEXT_MUTED};
    margin-bottom: 5pt;
}}
.chart-img {{
    display: block;
    margin: 4pt auto 0 auto;
}}
.table-block {{
    margin-bottom: 11pt;
}}
.table-meta {{
    font-size: 7.6pt;
    color: {TEXT_MUTED};
    margin-bottom: 4pt;
}}
.data-table {{
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: 7.5pt;
}}
.data-table th {{
    background-color: {NAVY};
    color: #FFFFFF;
    font-weight: bold;
    text-align: left;
    padding: 4.5pt 5pt;
    border: 0.5pt solid {NAVY};
    line-height: 1.2;
}}
.data-table td {{
    padding: 4pt 5pt;
    border: 0.5pt solid {BORDER_LIGHT};
    vertical-align: top;
    line-height: 1.25;
    word-wrap: break-word;
}}
.data-table tr.alt td {{
    background-color: {SURFACE};
}}
.notes-card {{
    width: 100%;
    border-collapse: collapse;
    margin-top: 10pt;
    page-break-inside: avoid;
}}
.notes-card-td {{
    background-color: {SURFACE};
    border: 0.75pt solid {BORDER};
    padding: 8pt 10pt;
}}
.notes-title {{
    font-size: 9.4pt;
    font-weight: bold;
    color: {NAVY};
    margin-bottom: 4pt;
}}
.notes-list {{
    margin: 0;
    padding-left: 14pt;
    font-size: 7.9pt;
    color: {TEXT_MUTED};
}}
.notes-list li {{
    margin-bottom: 2.5pt;
    line-height: 1.35;
}}
"""


def generate_pdf_report(
    request: PdfReportRequest,
    chart_renderer: Callable[[Any, str], bytes] = render_plotly_to_png,
) -> bytes:
    """Renders a complete A4 analytical PDF report and returns verified `%PDF-` bytes.

    Fails closed (`PdfChartRenderError` / `PdfReportError`) if any chart image
    cannot be rendered or if PyMuPDF cannot produce valid PDF bytes.
    """
    try:
        import pymupdf
    except ImportError as exc:
        raise PdfReportError("PDF oluşturmak için PyMuPDF (pymupdf) paketi gereklidir.") from exc

    lang = "en" if request.lang == "en" else "tr"
    labels = _LABELS[lang]
    generated_at = request.generated_at or format_generated_timestamp(lang)

    # 1. Render EVERY captured Plotly figure first (fail-closed: zero silent skips)
    rendered_charts: List[Tuple[str, str, str, bytes]] = []
    for idx, chart in enumerate(request.capture.charts, start=1):
        title = chart.get("title") or labels["chart_default"].format(idx=idx)
        subtitle = chart.get("subtitle") or ""
        png_bytes = chart_renderer(chart["figure"], title)
        if not isinstance(png_bytes, (bytes, bytearray)) or not bytes(png_bytes).startswith(b"\x89PNG\r\n\x1a\n"):
            raise PdfChartRenderError(f"Geçersiz PNG grafik çıktısı ({title}).")
        rendered_charts.append((f"chart_{idx}.png", title, subtitle, bytes(png_bytes)))

    # 2. Build structured HTML sections
    if request.scope_filters:
        filter_summary = " · ".join(f"{k}: {v}" for k, v in request.scope_filters)
    else:
        filter_summary = labels["no_filters"]

    meta_html = (
        '<div class="meta-box"><table class="meta-table">'
        f'<tr><td class="meta-key">{_esc(labels["generated_at"])}</td><td class="meta-val">{_esc(generated_at)}</td></tr>'
        f'<tr><td class="meta-key">{_esc(labels["data_period"])}</td><td class="meta-val">{_esc(request.data_period)}</td></tr>'
        f'<tr><td class="meta-key">{_esc(labels["scope_filters"])}</td><td class="meta-val">{_esc(filter_summary)}</td></tr>'
        "</table></div>"
    )

    kpi_html = _build_kpi_html(request.capture.metrics, labels)
    narratives_html = _build_narratives_html(request.capture.narratives, labels)

    charts_html = ""
    if rendered_charts:
        from PIL import Image

        blocks = []
        max_w_pt = 496.0
        max_h_pt = 250.0
        for fname, title, subtitle, png_bytes in rendered_charts:
            with Image.open(io.BytesIO(png_bytes)) as img:
                iw, ih = img.size
            ratio = (ih / iw) if iw > 0 else 0.5
            disp_w = max_w_pt
            disp_h = disp_w * ratio
            if disp_h > max_h_pt:
                disp_h = max_h_pt
                disp_w = disp_h / ratio if ratio > 0 else max_w_pt
            sub_html = f'<div class="block-sub">{_esc(subtitle)}</div>' if subtitle else ""
            blocks.append(
                f'<table class="chart-card"><tr><td class="chart-card-td">'
                f'<div class="block-title">{_esc(title)}</div>'
                f"{sub_html}"
                f'<img class="chart-img" src="{fname}" width="{disp_w:.1f}" height="{disp_h:.1f}" />'
                f"</td></tr></table>"
            )
        charts_html = f'<div class="section-heading">{_esc(labels["charts_section"])}</div>' + "".join(blocks)

    tables_html = ""
    if request.capture.tables:
        t_blocks = [
            _build_table_html(
                tbl,
                idx=idx,
                lang=lang,
                labels=labels,
                max_rows=request.max_table_rows,
                max_cols=request.max_table_cols,
            )
            for idx, tbl in enumerate(request.capture.tables, start=1)
        ]
        t_blocks = [b for b in t_blocks if b]
        if t_blocks:
            tables_html = f'<div class="section-heading">{_esc(labels["tables_section"])}</div>' + "".join(t_blocks)

    notes_html = _build_notes_html(request.capture.notes, request.methodology_notes, labels)

    full_html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
        '<div class="report-header">'
        f'<div class="eyebrow">{_esc(labels["eyebrow"])}</div>'
        f'<h1 class="report-title">{_esc(request.page_title)}</h1>'
        "</div>"
        f"{meta_html}"
        f"{kpi_html}"
        f"{narratives_html}"
        f"{charts_html}"
        f"{tables_html}"
        f"{notes_html}"
        "</body></html>"
    )

    # 3. Render HTML + embedded PNG archive to A4 pages via PyMuPDF Story
    mediabox = pymupdf.paper_rect("a4")  # 595 x 842 pt
    page1_rect = pymupdf.Rect(38, 36, mediabox.width - 38, mediabox.height - 46)
    next_rect = pymupdf.Rect(38, 52, mediabox.width - 38, mediabox.height - 46)

    with tempfile.TemporaryDirectory(prefix="ev-pdf-stage-") as stage_dir:
        stage_path = Path(stage_dir)
        for fname, _, _, png_bytes in rendered_charts:
            (stage_path / fname).write_bytes(png_bytes)

        archive = pymupdf.Archive(str(stage_path))
        story = pymupdf.Story(html=full_html, user_css=_PDF_CSS, archive=archive)

        raw_buf = io.BytesIO()
        writer = pymupdf.DocumentWriter(raw_buf)

        def _rectfn(rect_num: int, filled: Any) -> Tuple[Any, Any, Any]:
            if rect_num >= 40:
                raise PdfReportError("PDF sayfa sınırı (40 sayfa) aşıldı.")
            rect = page1_rect if rect_num == 0 else next_rect
            return mediabox, rect, None

        story.write(writer, _rectfn)
        writer.close()

    # 4. Pass 2: stamp crisp running header (pages 2+) and exact `Page X / Y` footer on all pages
    doc = pymupdf.open(stream=raw_buf.getvalue(), filetype="pdf")
    total_pages = len(doc)
    if total_pages == 0:
        raise PdfReportError("PDF boş sayfa üretti.")

    hf_css = (
        f"body {{ font-family: sans-serif; font-size: 7.5pt; color: {TEXT_MUTED}; margin: 0; }}"
        f"table {{ width: 100%; border-collapse: collapse; }}"
        f".r {{ text-align: right; color: {NAVY}; font-weight: bold; }}"
    )
    for i, page in enumerate(doc, start=1):
        if i >= 2:
            # Running header rule + text
            page.draw_line(
                pymupdf.Point(38, 42),
                pymupdf.Point(mediabox.width - 38, 42),
                color=(0.886, 0.910, 0.941),
                width=0.6,
            )
            hdr_rect = pymupdf.Rect(38, 22, mediabox.width - 38, 41)
            hdr_html = (
                f"<table><tr>"
                f"<td>EV Intelligence · {_esc(request.page_title)}</td>"
                f'<td class="r">{_esc(request.data_period)}</td>'
                f"</tr></table>"
            )
            page.insert_htmlbox(hdr_rect, hdr_html, css=hf_css)

        # Running footer rule + exact page number
        footer_y = mediabox.height - 34
        page.draw_line(
            pymupdf.Point(38, footer_y),
            pymupdf.Point(mediabox.width - 38, footer_y),
            color=(0.886, 0.910, 0.941),
            width=0.6,
        )
        ftr_rect = pymupdf.Rect(38, footer_y + 3, mediabox.width - 38, mediabox.height - 14)
        page_label = labels["page_num"].format(page=i, total=total_pages)
        ftr_html = (
            f"<table><tr>"
            f"<td>EV Intelligence · {_esc(request.page_title)}</td>"
            f'<td class="r">{_esc(page_label)}</td>'
            f"</tr></table>"
        )
        page.insert_htmlbox(ftr_rect, ftr_html, css=hf_css)

    doc.set_metadata({
        "title": request.page_title,
        "author": "EV Intelligence",
        "creator": "EV Intelligence Dashboard",
        "subject": request.data_period,
    })
    final_bytes = doc.tobytes(deflate=True, garbage=3, clean=True)
    doc.close()

    if not final_bytes.startswith(b"%PDF-"):
        raise PdfReportError("Üretilen PDF çıktısı geçerli `%PDF-` başlığı taşımıyor.")
    return final_bytes
