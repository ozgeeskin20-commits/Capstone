"""Germany Bundesnetzagentur (BNetzA) Ladesaeulenregister adapter.

Discovers the latest official CSV register from BNetzA, checks conditional HTTP headers,
streams the CSV without storing the ~60 MB raw register in Git, and aggregates verified
German national charging station, charging point, AC/DC, power class, and capacity
metrics into canonical Family A records.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urljoin

import pandas as pd
import requests

from src.global_data.registry import http_get_with_backoff
from src.global_data.schema import FAMILY_A_COLUMNS

BNETZA_START_URL = "https://www.bundesnetzagentur.de/DE/Fachthemen/ElektrizitaetundGas/E-Mobilitaet/start.html"
_CSV_LINK_RE = re.compile(r'href="([^"]*Ladesaeulenregister_BNetzA_(\d{4}-\d{2}-\d{2})\.csv)"', re.I)


def discover_bnetza_csv_url(html_text: str) -> Tuple[str, str]:
    """Extracts `(csv_url, snapshot_date)` from the official BNetzA E-Mobility HTML page."""
    matches = _CSV_LINK_RE.findall(html_text or "")
    if not matches:
        raise ValueError("Could not locate BNetzA Ladesaeulenregister CSV link on start page.")
    # Pick the latest dated register link if multiple appear
    rel_or_abs, date_str = max(matches, key=lambda m: m[1])
    return urljoin(BNETZA_START_URL, rel_or_abs), date_str


def _parse_german_float(raw: str) -> Optional[float]:
    cleaned = str(raw or "").strip().replace(".", "").replace(",", ".") if ("," in str(raw or "") and "." in str(raw or "")) else str(raw or "").strip().replace(",", ".")
    if not cleaned:
        return None
    try:
        val = float(cleaned)
        return val if val >= 0 else None
    except ValueError:
        return None


def _power_tier(kw: float) -> str:
    if kw <= 22.0:
        return "le_22kw"
    if kw < 50.0:
        return "gt_22_to_lt_50kw"
    if kw < 150.0:
        return "50_to_lt_150kw"
    return "ge_150kw"


def aggregate_bnetza_csv_lines(
    lines: Iterable[str],
    *,
    snapshot_date: str,
    source_url: str,
    dataset_version: str,
    retrieved_at_utc: Optional[str] = None,
) -> pd.DataFrame:
    """Streams BNetzA CSV lines into verified German national Family A metrics."""
    retrieved = retrieved_at_utc or datetime.now(timezone.utc).isoformat()
    reader = csv.reader(lines, delimiter=";")

    header: Optional[List[str]] = None
    for row in reader:
        if row and row[0].lstrip("\ufeff").strip() == "Ladeeinrichtungs-ID":
            header = [c.lstrip("\ufeff").strip() for c in row]
            break
    if header is None:
        raise ValueError("BNetzA CSV header row ('Ladeeinrichtungs-ID') not found.")

    idx = {name: i for i, name in enumerate(header)}
    required_cols = ("Ladeeinrichtungs-ID", "Status", "Art der Ladeeinrichtung", "Anzahl Ladepunkte", "Nennleistung Ladeeinrichtung [kW]")
    missing = [c for c in required_cols if c not in idx]
    if missing:
        raise ValueError(f"BNetzA CSV missing expected columns: {missing}")

    active_station_ids = set()
    total_points = 0
    total_capacity_kw = 0.0
    ac_points = 0
    dc_points = 0
    unclassified_points = 0
    normal_stations = 0
    fast_stations = 0
    power_band_points: Counter[str] = Counter()
    commissioning_years: Counter[str] = Counter()
    commissioning_points: Counter[str] = Counter()

    for row in reader:
        if not row or len(row) <= idx["Nennleistung Ladeeinrichtung [kW]"]:
            continue
        status = row[idx["Status"]].strip()
        if status and status != "In Betrieb":
            continue
        sid = row[idx["Ladeeinrichtungs-ID"]].strip()
        if not sid or sid in active_station_ids:
            continue
        active_station_ids.add(sid)

        art = row[idx["Art der Ladeeinrichtung"]].strip().lower()
        if "schnell" in art:
            fast_stations += 1
        elif "normal" in art:
            normal_stations += 1

        pts_val = _parse_german_float(row[idx["Anzahl Ladepunkte"]])
        n_pts = int(round(pts_val)) if pts_val is not None else 0
        total_points += n_pts

        cap_val = _parse_german_float(row[idx["Nennleistung Ladeeinrichtung [kW]"]])
        if cap_val is not None:
            total_capacity_kw += cap_val

        # Commissioning date (DD.MM.YYYY) -> active-register survival count by year
        if "Inbetriebnahmedatum" in idx and len(row) > idx["Inbetriebnahmedatum"]:
            dt_str = row[idx["Inbetriebnahmedatum"]].strip()
            m_yr = re.search(r"(\d{4})$", dt_str)
            if m_yr:
                commissioning_years[m_yr.group(1)] += 1
                commissioning_points[m_yr.group(1)] += n_pts

        # Individual connector points 1..6 for AC/DC and power classes
        counted_connector_pts = 0
        for slot in range(1, 7):
            t_col = f"Steckertypen{slot}"
            p_col = f"Nennleistung Stecker{slot}"
            if t_col not in idx or len(row) <= idx[t_col]:
                continue
            ctype = row[idx[t_col]].strip().upper()
            p_kw = _parse_german_float(row[idx[p_col]]) if (p_col in idx and len(row) > idx[p_col]) else None
            if not ctype and p_kw is None:
                continue
            counted_connector_pts += 1
            if "DC" in ctype:
                dc_points += 1
            elif "AC" in ctype:
                ac_points += 1
            elif "schnell" in art:
                dc_points += 1
            elif "normal" in art:
                ac_points += 1
            else:
                unclassified_points += 1

            if p_kw is not None and p_kw > 0:
                power_band_points[_power_tier(p_kw)] += 1

        # Guard if `Anzahl Ladepunkte` exceeds parsed connector slots
        if n_pts > counted_connector_pts:
            rem = n_pts - counted_connector_pts
            if "schnell" in art:
                dc_points += rem
            elif "normal" in art:
                ac_points += rem
            else:
                unclassified_points += rem

    rows: List[Dict[str, Any]] = []

    def _add(
        *,
        period: str,
        granularity: str,
        metric: str,
        value: float,
        unit: str,
        charging_scope: str,
        qflag: str = "verified",
    ) -> None:
        rows.append(
            {
                "dataset_id": "de_bnetza_ladesaeulenregister",
                "source_id": "de_bnetza",
                "country_code": "DE",
                "geographic_level": "country",
                "geographic_id": "DE",
                "observation_period": period,
                "temporal_granularity": granularity,
                "metric_name": metric,
                "metric_value": float(value),
                "unit": unit,
                "vehicle_scope": "none",
                "charging_scope": charging_scope,
                "observation_type": "historical_observed",
                "source_url": source_url,
                "retrieved_at": retrieved,
                "published_at": snapshot_date,
                "quality_flag": qflag,
                "license": "Datenlizenz Deutschland 2.0 / BNetzA",
                "dataset_version": dataset_version,
            }
        )

    _add(period=snapshot_date, granularity="daily", metric="charging_stations", value=len(active_station_ids), unit="stations", charging_scope="all_public")
    _add(period=snapshot_date, granularity="daily", metric="charging_stations", value=normal_stations, unit="stations", charging_scope="normal_charging")
    _add(period=snapshot_date, granularity="daily", metric="charging_stations", value=fast_stations, unit="stations", charging_scope="fast_charging")
    _add(period=snapshot_date, granularity="daily", metric="charging_points", value=total_points, unit="charging_points", charging_scope="all_public")
    _add(period=snapshot_date, granularity="daily", metric="charging_points", value=ac_points, unit="charging_points", charging_scope="public_ac")
    _add(period=snapshot_date, granularity="daily", metric="charging_points", value=dc_points, unit="charging_points", charging_scope="public_dc")
    if unclassified_points > 0:
        _add(period=snapshot_date, granularity="daily", metric="charging_points", value=unclassified_points, unit="charging_points", charging_scope="unclassified", qflag="reconciled_with_caveat")
    _add(period=snapshot_date, granularity="daily", metric="installed_capacity_kw", value=round(total_capacity_kw, 2), unit="kW", charging_scope="all_public")

    for tier, count in sorted(power_band_points.items()):
        _add(period=snapshot_date, granularity="daily", metric="charging_points", value=count, unit="charging_points", charging_scope=f"power_{tier}")

    snapshot_year = int(snapshot_date[:4])
    for yr_str, st_cnt in sorted(commissioning_years.items()):
        if yr_str.isdigit() and 2005 <= int(yr_str) <= snapshot_year:
            _add(
                period=yr_str,
                granularity="annual",
                metric="active_commissioned_charging_points",
                value=commissioning_points[yr_str],
                unit="charging_points",
                charging_scope="commissioned_that_year_still_active",
                qflag="reconciled_with_caveat",
            )
            _add(
                period=yr_str,
                granularity="annual",
                metric="active_commissioned_stations",
                value=st_cnt,
                unit="stations",
                charging_scope="commissioned_that_year_still_active",
                qflag="reconciled_with_caveat",
            )

    return pd.DataFrame(rows, columns=list(FAMILY_A_COLUMNS))


def fetch_de_bnetza_dataset(
    *,
    timeout: float = 40.0,
    session: Optional[requests.Session] = None,
) -> Tuple[pd.DataFrame, Dict[str, Optional[str]]]:
    """Discovers, streams, and aggregates the official Germany BNetzA charging register."""
    retrieved = datetime.now(timezone.utc).isoformat()
    page_resp = http_get_with_backoff(BNETZA_START_URL, timeout=timeout, session=session)
    csv_url, snapshot_date = discover_bnetza_csv_url(page_resp.text)

    sess = session or requests.Session()
    resp = sess.get(csv_url, stream=True, timeout=timeout, headers={"User-Agent": "Capstone-EV-GlobalData/1.0"})
    resp.raise_for_status()
    etag = resp.headers.get("ETag")
    last_mod = resp.headers.get("Last-Modified")

    try:
        line_iter = (raw.decode("utf-8", errors="replace") for raw in resp.iter_lines())
        df = aggregate_bnetza_csv_lines(
            line_iter,
            snapshot_date=snapshot_date,
            source_url=csv_url,
            dataset_version=f"de-bnetza-{snapshot_date}",
            retrieved_at_utc=retrieved,
        )
    finally:
        resp.close()

    return df, {"etag": etag, "last_modified": last_mod, "snapshot_date": snapshot_date}
