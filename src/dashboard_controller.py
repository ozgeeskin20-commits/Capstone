"""
Dashboard Controller Module for EPDK EV Charging Station Analytics.
Provides production state management, filtering, integrity verification,
and metric computation helpers used directly by app.py and verified by tests.
"""

import gzip
import hashlib
from typing import Dict, Any, Optional, Tuple, List
import pandas as pd

from src.metrics import compute_kpis


def filter_dataset(
    validated_df: pd.DataFrame,
    filter_all_ops: bool,
    selected_operators: List[str],
    selected_type: str,
    power_range: Tuple[float, float],
    min_power: float,
    max_power: float,
    selected_provinces: Optional[List[str]] = None,
    selected_service_types: Optional[List[str]] = None,
    selected_green: str = "Tümü",
    selected_brands: Optional[List[str]] = None,
) -> Tuple[pd.DataFrame, bool, str]:
    """
    Applies dashboard sidebar filters to validated charging dataset.
    Returns:
      (filtered_df, is_socket_filter_active, station_subtext)

    Rules:
    - Empty operator selection (filter_all_ops=False and selected_operators=[]) yields empty DataFrame (0 rows).
    - Default power slider (power_range == (min_power, max_power)) preserves all registered stations,
      including socketless stations and rows with unknown power.
    - Explicit socket-level filter (selected_type != 'Tümü' or custom power range) filters sockets
      and explicitly labels the station population as 'Soket Kriterine Uyan İstasyonlar'.
    - Station-level filters (province, service type, green declaration, brand) narrow the station
      population without changing the socket-filter label: they select which stations are in scope,
      not which sockets of a station qualify. An empty selection means "no restriction", so that a
      filter the user has not touched never silently empties the result.
    - A station-level filter whose column is absent from the data is ignored rather than treated as
      matching nothing, so an older snapshot without the ADR-004 fields still renders.
    """
    if validated_df.empty:
        return validated_df.copy(), False, "Kayıtlı Tüm İstasyonlar"

    filtered_df = validated_df.copy()

    # 1. Operator filter
    if not filter_all_ops:
        if not selected_operators:
            # Explicit empty selection yields empty result
            filtered_df = filtered_df.iloc[0:0]
        else:
            filtered_df = filtered_df[filtered_df["operator_name"].isin(selected_operators)]

    # 2. Station-level filters (ADR-003 province, ADR-004 retained source fields)
    def _restrict(column: str, values: Optional[List[str]]) -> None:
        nonlocal filtered_df
        if not values or column not in filtered_df.columns:
            return
        filtered_df = filtered_df[filtered_df[column].isin(values)]

    _restrict("province_name", selected_provinces)
    _restrict("service_type", selected_service_types)
    _restrict("brand", selected_brands)
    if selected_green and selected_green != "Tümü" and "is_green_station" in filtered_df.columns:
        filtered_df = filtered_df[filtered_df["is_green_station"] == selected_green]

    # 3. Socket-level filters
    is_type_filter_active = (selected_type != "Tümü")
    is_power_filter_active = (
        "power_kw_normalized" in validated_df.columns
        and not validated_df["power_kw_normalized"].dropna().empty
        and (power_range[0] > min_power or power_range[1] < max_power)
    )
    is_socket_filter_active = is_type_filter_active or is_power_filter_active

    if is_type_filter_active:
        filtered_df = filtered_df[filtered_df["socket_type_normalized"] == selected_type]

    if is_power_filter_active:
        filtered_df = filtered_df[
            filtered_df["power_kw_normalized"].notna()
            & (filtered_df["power_kw_normalized"] >= power_range[0])
            & (filtered_df["power_kw_normalized"] <= power_range[1])
        ]

    station_subtext = "Soket Kriterine Uyan İstasyonlar" if is_socket_filter_active else "Kayıtlı Tüm İstasyonlar"
    return filtered_df, is_socket_filter_active, station_subtext


def _label_selection(title: str, values: Optional[List[str]], max_named: int = 2) -> Optional[str]:
    """Renders one multiselect filter as 'Title: A, B' or 'Title: 5 seçim'."""
    if not values:
        return None
    if len(values) <= max_named:
        return f"{title}: {', '.join(str(v) for v in values)}"
    return f"{title}: {len(values)} seçim"


def describe_active_filters(
    selected_operators: Optional[List[str]] = None,
    selected_type: str = "Tümü",
    power_range: Optional[Tuple[float, float]] = None,
    min_power: float = 0.0,
    max_power: float = 0.0,
    selected_provinces: Optional[List[str]] = None,
    selected_service_types: Optional[List[str]] = None,
    selected_green: str = "Tümü",
    selected_brands: Optional[List[str]] = None,
) -> List[str]:
    """
    Describes the filters that currently narrow the dataset, in display order.

    Returns an empty list when the dashboard is showing the whole registry, so a
    caller can use emptiness as "no scope notice needed". Each entry is a short
    Turkish label meant for a one-line banner, not a full sentence.

    A filter counts as active only when it actually removes rows: an empty
    multiselect, 'Tümü', and a power range still at its full extent are all
    inactive. The power range is compared against the observed min/max so that a
    slider the user never touched is never reported as a restriction.
    """
    labels: List[str] = []

    operator_label = _label_selection("Operatör", selected_operators)
    if operator_label:
        labels.append(operator_label)

    province_label = _label_selection("İl", selected_provinces, max_named=3)
    if province_label:
        labels.append(province_label)

    service_label = _label_selection("Hizmet Şekli", selected_service_types)
    if service_label:
        labels.append(service_label)

    if selected_green and selected_green != "Tümü":
        labels.append(f"Yeşil Şarj: {selected_green}")

    brand_label = _label_selection("Marka", selected_brands)
    if brand_label:
        labels.append(brand_label)

    if selected_type and selected_type != "Tümü":
        labels.append(f"Akım Türü: {selected_type}")

    if power_range is not None and max_power > min_power:
        low, high = float(power_range[0]), float(power_range[1])
        if low > min_power or high < max_power:
            labels.append(f"Güç: {low:g}–{high:g} kW*")

    return labels


def point_value_by_index(values: List[Any]):
    """Resolves a clicked chart point through its position in the plotted order.

    Bars are labelled with shortened operator names, so the label carried by a
    click cannot be matched back to the data; the position can. A point whose
    index falls outside the plotted values resolves to None rather than raising,
    because a figure can hold traces this mapping does not describe.
    """
    labels = [str(value) for value in values]

    def resolve(point: Dict[str, Any]) -> Optional[str]:
        index = point.get("point_index", point.get("point_number"))
        if not isinstance(index, int) or isinstance(index, bool):
            return None
        if not 0 <= index < len(labels):
            return None
        return labels[index]

    return resolve


def point_value_by_location(code_to_name: Dict[Any, Any]):
    """Resolves a clicked choropleth region through its province code.

    A choropleth draws a grey base layer for all 81 provinces beneath the
    observed one, so a position within a trace is ambiguous where the code is
    not. Codes are zero-padded on both sides so that 6 and '06' agree.
    """
    lookup = {str(code).zfill(2): str(name) for code, name in code_to_name.items()}

    def resolve(point: Dict[str, Any]) -> Optional[str]:
        location = point.get("location")
        if location is None:
            return None
        return lookup.get(str(location).zfill(2))

    return resolve


def selected_filter_values(
    event: Optional[Dict[str, Any]],
    resolve,
    allowed: Optional[List[str]] = None,
) -> List[str]:
    """
    Turns a Plotly selection event into the values a scope filter should hold.

    Values outside `allowed` are dropped rather than written, so clicking a
    province with no observed infrastructure, or the grey base layer of a map,
    leaves the scope alone instead of emptying every page. Duplicates are
    removed and the clicked order is kept. An empty result means the caller
    should not write at all: an unrecognised click must not clear a filter the
    user set deliberately.
    """
    points = (((event or {}).get("selection") or {}).get("points")) or []
    permitted = None if allowed is None else {str(value) for value in allowed}
    picked: List[str] = []
    for point in points:
        if not isinstance(point, dict):
            continue
        value = resolve(point)
        if value is None or value in picked:
            continue
        if permitted is not None and value not in permitted:
            continue
        picked.append(value)
    return picked


def toggle_filter_values(
    current: Optional[List[str]],
    picked: List[str],
) -> Optional[List[str]]:
    """
    Works out what a filter should hold after a chart click.

    Clicking the same thing twice undoes it. Once a click has narrowed the page,
    the chart that was clicked usually collapses to the single bar that was
    chosen, so that bar is the nearest thing to hand when the user wants out
    again — closer than the control that set it, which may be screens away.

    Returns None when nothing should be written, so an unresolved click leaves a
    deliberate selection alone; an empty list means clear the filter.
    """
    if not picked:
        return None
    if [str(value) for value in (current or [])] == picked:
        return []
    return picked


def verify_snapshot_integrity(raw_bytes: bytes, expected_sha256: Optional[str]) -> Tuple[bool, Optional[str]]:
    """
    Verifies downloaded/stored snapshot bytes against the expected uncompressed SHA-256 hash.
    Decompresses gzip streams before hashing to standardize content semantics.
    """
    if not raw_bytes:
        return False, "Snapshot bytes are empty."

    try:
        if raw_bytes.startswith(b"\x1f\x8b"):
            uncompressed = gzip.decompress(raw_bytes)
        else:
            uncompressed = raw_bytes
    except Exception as e:
        return False, f"Decompression error: {e}"

    computed_sha = hashlib.sha256(uncompressed).hexdigest()

    if expected_sha256:
        if computed_sha != expected_sha256:
            return False, (
                f"Checksum mismatch: computed SHA-256 ({computed_sha[:12]}...) "
                f"does not match manifest ({expected_sha256[:12]}...)."
            )

    return True, None


def handle_file_upload(file_obj, loader_fn) -> Tuple[Optional[pd.DataFrame], Dict[str, Any], Optional[str]]:
    """
    Safely processes an uploaded file.
    If parsing fails, returns (None, {}, error_message) ensuring no fallback to stale data.
    """
    if file_obj is None:
        return None, {}, None

    try:
        df, mappings = loader_fn(file_obj, filename_hint=getattr(file_obj, "name", "upload"))
        return df, mappings, None
    except Exception as e:
        # Crucial: Clears DataFrame completely on upload failure
        return None, {}, str(e)
