"""Lightweight, zero-overhead per-page content recorder for PDF report generation.

Captures references to the active page's ALREADY-COMPUTED KPIs, Plotly figures,
summary DataFrames, headings, narratives, and notes during normal Streamlit
rendering without executing any secondary calculations, image conversions,
or network calls.
"""

from __future__ import annotations

import html
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

_TAG_RE = re.compile(r"<[^>]+>")
_HEADING_DIV_RE = re.compile(
    r'<div[^>]+class=["\'][^"\']*(?:chart-heading|section-label)[^"\']*["\'][^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
_SUBCAPTION_DIV_RE = re.compile(
    r'<div[^>]+class=["\'][^"\']*chart-subcaption[^"\']*["\'][^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
_BOLD_HEADING_RE = re.compile(r"^\*\*([^*]{3,140})\*\*$")
_IGNORE_HTML_CLASSES = (
    "scope-banner",
    "title-row",
    "page-title",
    "sidebar-wordmark",
    "sidebar-lang-label",
    "ev-transition",
    # Etkileşim ipucu yalnızca ekranda anlamlıdır; basılı raporda tıklanacak bir şey yok.
    "chart-click-hint",
)


_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def _strip_html(raw: str) -> str:
    text = _TAG_RE.sub(" ", raw)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    return " ".join(html.unescape(text).split())


def _extract_column_labels(column_config: Any) -> Dict[str, str]:
    labels: Dict[str, str] = {}
    if not isinstance(column_config, dict):
        return labels
    for col, cfg in column_config.items():
        if not isinstance(col, str):
            continue
        if isinstance(cfg, str) and cfg.strip():
            labels[col] = cfg.strip()
        elif isinstance(cfg, dict):
            lbl = cfg.get("label")
            if isinstance(lbl, str) and lbl.strip():
                labels[col] = lbl.strip()
    return labels


@dataclass
class ReportCapture:
    """In-memory snapshot of one rendered dashboard page's analytical elements."""

    page_id: str
    metrics: List[Dict[str, str]] = field(default_factory=list)
    charts: List[Dict[str, Any]] = field(default_factory=list)
    tables: List[Dict[str, Any]] = field(default_factory=list)
    narratives: List[Dict[str, str]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    _pending_heading: str = ""
    _pending_subcaption: str = ""
    _seen_notes: set = field(default_factory=set)

    def record_metric(self, label: Any, value: Any, delta: Any = None) -> None:
        lbl = _strip_html(str(label)) if label is not None else ""
        val = _strip_html(str(value)) if value is not None else "-"
        dlt = _strip_html(str(delta)) if delta is not None else ""
        if not lbl:
            return
        self.metrics.append({"label": lbl, "value": val, "delta": dlt})

    def record_text(self, kind: str, body: Any) -> None:
        if not isinstance(body, str):
            return
        raw = body.strip()
        if not raw or "<style" in raw.lower() or "<script" in raw.lower():
            return
        if any(cls in raw for cls in _IGNORE_HTML_CLASSES):
            return

        # 1. Explicit HTML chart/section headings & subcaptions
        heading_match = _HEADING_DIV_RE.search(raw)
        if heading_match:
            self._pending_heading = _strip_html(heading_match.group(1))
            self._pending_subcaption = ""
            return
        sub_match = _SUBCAPTION_DIV_RE.search(raw)
        if sub_match:
            self._pending_subcaption = _strip_html(sub_match.group(1))
            return

        # 2. Markdown subheadings (`### ...` or standalone `**Heading**`)
        if kind in ("header", "subheader", "title"):
            self._pending_heading = _strip_html(raw.lstrip("# "))
            self._pending_subcaption = ""
            return
        if raw.startswith("### ") or raw.startswith("## "):
            self._pending_heading = _strip_html(raw.lstrip("# "))
            self._pending_subcaption = ""
            return
        bold_match = _BOLD_HEADING_RE.fullmatch(raw)
        if bold_match:
            self._pending_heading = _strip_html(bold_match.group(1))
            self._pending_subcaption = ""
            return

        clean = _strip_html(raw)
        if not clean:
            return
        # Skip purely decorative one-line scope notes already carried in report metadata
        if "padding-top:" in raw and ("Son doğrulanan veri" in clean or "Last verified data" in clean):
            return

        if kind in ("caption", "info", "warning"):
            if clean not in self._seen_notes:
                self._seen_notes.add(clean)
                self.notes.append(clean)
            return

        if kind == "write":
            # Narrative sentences (e.g., EV Market insights or investment rationale)
            heading = self._pending_heading
            self.narratives.append({"heading": heading, "text": clean})
            if heading:
                self._pending_heading = ""
            return

        # Multi-bullet markdown blocks (e.g., methodology bullets in expanders)
        if kind == "markdown" and (raw.startswith("- ") or "\n- " in raw):
            for line in raw.splitlines():
                stripped = line.strip()
                if stripped.startswith("- "):
                    stripped = stripped[2:].strip()
                elif stripped.startswith("* "):
                    stripped = stripped[2:].strip()
                line_clean = _strip_html(stripped)
                if line_clean and line_clean not in self._seen_notes:
                    self._seen_notes.add(line_clean)
                    self.notes.append(line_clean)

    def record_plotly(self, figure: Any) -> None:
        if figure is None:
            return
        title = self._pending_heading
        if not title:
            try:
                layout_title = getattr(getattr(figure, "layout", None), "title", None)
                t_text = getattr(layout_title, "text", None)
                if isinstance(t_text, str) and t_text.strip():
                    title = _strip_html(t_text)
            except Exception:
                title = ""
        subtitle = self._pending_subcaption
        self.charts.append({
            "title": title,
            "subtitle": subtitle,
            "figure": figure,
        })
        self._pending_heading = ""
        self._pending_subcaption = ""

    def record_dataframe(self, data: Any, column_config: Any = None) -> None:
        if data is None:
            return
        try:
            import pandas as pd
        except Exception:
            return

        df = getattr(data, "data", data)
        if not isinstance(df, pd.DataFrame) or df.empty:
            return

        # Skip pure math-notation tutorial legend on Investment Scenarios page
        col_set = set(map(str, df.columns))
        if col_set == {"Sembol", "Anlamı", "Rolü"} or col_set == {"Symbol", "Meaning", "Role"}:
            self._pending_heading = ""
            self._pending_subcaption = ""
            return

        self.tables.append({
            "title": self._pending_heading,
            "subtitle": self._pending_subcaption,
            "df": df.copy(),
            "column_labels": _extract_column_labels(column_config),
        })
        self._pending_heading = ""
        self._pending_subcaption = ""


_LOCAL = threading.local()


def begin_capture(page_id: str) -> ReportCapture:
    """Starts a fresh capture for the current thread's active dashboard page."""
    capture = ReportCapture(page_id=page_id)
    _LOCAL.capture = capture
    return capture


def get_active_capture() -> Optional[ReportCapture]:
    """Returns the currently active ReportCapture, or None when not recording."""
    return getattr(_LOCAL, "capture", None)


def end_capture() -> Optional[ReportCapture]:
    """Stops recording and returns the completed ReportCapture."""
    capture = getattr(_LOCAL, "capture", None)
    _LOCAL.capture = None
    return capture
