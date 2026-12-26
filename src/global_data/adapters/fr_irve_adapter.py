"""France Base Nationale des IRVE adapter (data.gouv.fr uData REST API + CSV stream).

Discovers the latest consolidated Etalab v2.3.1 IRVE CSV via data.gouv.fr's open API,
streams and aggregates unique French charging stations, charging points (PDC), AC/DC
distribution, power bands, and installed capacity kW without storing raw 120 MB files in Git.
"""

from __future__ import annotations

import csv
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd
import requests

from src.global_data.registry import http_get_with_backoff
from src.global_data.schema import FAMILY_A_COLUMNS

FR_IRVE_DATASET_API = (
    "https://www.data.gouv.fr/api/1/datasets/"
    "base-nationale-des-irve-infrastructures-de-recharge-pour-vehicules-electriques/"
)


def select_irve_csv_resource(dataset_payload: Dict[str, Any]) -> Tuple[str, str, Optional[str]]:
    """Selects the latest consolidated Etalab CSV resource `(url, last_modified_date, sha1)`."""
    resources = dataset_payload.get("resources") or []
    for res in resources:
        fmt = str(res.get("format") or "").strip().lower()
        title = str(res.get("title") or "").lower()
        url = str(res.get("url") or "")
        if fmt == "csv" and "consolidation" in title and url:
            lm = str(res.get("last_modified") or dataset_payload.get("last_modified") or "")
            chk = (res.get("checksum") or {}).get("value")
            return url, lm[:10], str(chk) if chk else None
    raise ValueError("Could not locate consolidated Etalab IRVE CSV resource on data.gouv.fr.")


def _truthy(raw: str) -> bool:
    return str(raw or "").strip().lower() in ("true", "1", "oui", "vrai", "t")


def _parse_power_kw(raw: str) -> Optional[float]:
    cleaned = str(raw or "").strip().replace(",", ".")
    if not cleaned:
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if val <= 0:
        return None
    # Guard against occasional operator entries reported in Watts (> 1500) rather than silently scaling
    if val > 1500.0:
        return None
    return val


def _power_tier(kw: float) -> str:
    if kw <= 22.0:
        return "le_22kw"
    if kw < 50.0:
        return "gt_22_to_lt_50kw"
    if kw < 150.0:
        return "50_to_lt_150kw"
    return "ge_150kw"


def aggregate_irve_csv_lines(
    lines: Iterable[str],
    *,
    snapshot_date: str,
    source_url: str,
    dataset_version: str,
    retrieved_at_utc: Optional[str] = None,
) -> pd.DataFrame:
    """Streams Etalab IRVE CSV rows into verified French national Family A metrics."""
    retrieved = retrieved_at_utc or datetime.now(timezone.utc).isoformat()
    reader = csv.reader(lines)
    header_raw = next(reader, None)
    if not header_raw:
        raise ValueError("France IRVE CSV is empty.")
    header = [c.lstrip("\ufeff").strip() for c in header_raw]
    idx = {name: i for i, name in enumerate(header)}

    for req_col in ("id_station_itinerance", "puissance_nominale"):
        if req_col not in idx:
            raise ValueError(f"France IRVE CSV missing expected column '{req_col}'.")

    station_keys = set()
    pdc_seen = set()
    total_pdc = 0
    ac_only = 0
    dc_only = 0
    ac_dc_combo = 0
    unclassified = 0
    total_capacity_kw = 0.0
    capacity_outlier_rows = 0
    power_bands: Counter[str] = Counter()

    def _cell(row: List[str], col: str) -> str:
        pos = idx.get(col)
        if pos is None or pos >= len(row):
            return ""
        return row[pos].strip()

    for row in reader:
        if not row:
            continue
        pdc_id = _cell(row, "id_pdc_itinerance") or _cell(row, "id_pdc_local")
        if pdc_id and pdc_id.lower() != "non concerné":
            if pdc_id in pdc_seen:
                continue
            pdc_seen.add(pdc_id)

        st_id = _cell(row, "id_station_itinerance")
        if not st_id or st_id.lower() == "non concerné":
            st_id = _cell(row, "id_station_local") or f"{_cell(row, 'nom_station')}|{_cell(row, 'coordonneesXY')}"
        if st_id:
            station_keys.add(st_id)

        total_pdc += 1

        is_ac = _truthy(_cell(row, "prise_type_ef")) or _truthy(_cell(row, "prise_type_2"))
        is_dc = _truthy(_cell(row, "prise_type_combo_ccs")) or _truthy(_cell(row, "prise_type_chademo"))
        if is_ac and is_dc:
            ac_dc_combo += 1
        elif is_dc:
            dc_only += 1
        elif is_ac:
            ac_only += 1
        else:
            unclassified += 1

        raw_p = _cell(row, "puissance_nominale")
        p_kw = _parse_power_kw(raw_p)
        if p_kw is not None:
            total_capacity_kw += p_kw
            power_bands[_power_tier(p_kw)] += 1
        elif raw_p:
            try:
                if float(raw_p.replace(",", ".")) > 1500.0:
                    capacity_outlier_rows += 1
            except ValueError:
                pass

    rows: List[Dict[str, Any]] = []

    def _add(metric: str, value: float, unit: str, charging_scope: str, qflag: str = "reconciled_with_caveat") -> None:
        rows.append(
            {
                "dataset_id": "fr_irve_etalab",
                "source_id": "fr_irve",
                "country_code": "FR",
                "geographic_level": "country",
                "geographic_id": "FR",
                "observation_period": snapshot_date,
                "temporal_granularity": "daily",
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
                "license": "Licence Ouverte / Open Licence v2.0 (Etalab)",
                "dataset_version": dataset_version,
            }
        )

    _add("charging_stations", len(station_keys), "stations", "all_public", qflag="verified")
    _add("charging_points", total_pdc, "charging_points", "all_public", qflag="verified")
    _add("charging_points", ac_only, "charging_points", "public_ac")
    _add("charging_points", dc_only, "charging_points", "public_dc")
    if ac_dc_combo > 0:
        _add("charging_points", ac_dc_combo, "charging_points", "public_ac_dc_combo")
    if unclassified > 0:
        _add("charging_points", unclassified, "charging_points", "unclassified")
    _add("installed_capacity_kw", round(total_capacity_kw, 2), "kW", "all_public")
    if capacity_outlier_rows > 0:
        _add("excluded_capacity_outlier_points", capacity_outlier_rows, "charging_points", "power_gt_1500kw_excluded")

    for tier, cnt in sorted(power_bands.items()):
        _add("charging_points", cnt, "charging_points", f"power_{tier}")

    return pd.DataFrame(rows, columns=list(FAMILY_A_COLUMNS))


def fetch_fr_irve_dataset(
    *,
    timeout: float = 45.0,
    session: Optional[requests.Session] = None,
) -> Tuple[pd.DataFrame, Dict[str, Optional[str]]]:
    """Queries data.gouv.fr uData API, streams Etalab IRVE CSV, and aggregates French metrics."""
    retrieved = datetime.now(timezone.utc).isoformat()
    meta_resp = http_get_with_backoff(FR_IRVE_DATASET_API, timeout=timeout, session=session)
    csv_url, mod_date, sha1 = select_irve_csv_resource(meta_resp.json())
    snap_date = mod_date if len(mod_date) == 10 else retrieved[:10]

    sess = session or requests.Session()
    resp = sess.get(csv_url, stream=True, timeout=timeout, headers={"User-Agent": "Capstone-EV-GlobalData/1.0"})
    resp.raise_for_status()
    etag = resp.headers.get("ETag")
    last_mod = resp.headers.get("Last-Modified")

    try:
        line_iter = (raw.decode("utf-8", errors="replace") for raw in resp.iter_lines())
        df = aggregate_irve_csv_lines(
            line_iter,
            snapshot_date=snap_date,
            source_url=csv_url,
            dataset_version=f"fr-irve-{snap_date}",
            retrieved_at_utc=retrieved,
        )
    finally:
        resp.close()

    return df, {"etag": etag, "last_modified": last_mod, "sha1": sha1, "snapshot_date": snap_date}
