"""Canonical schemas, ISO/regional grouping helpers, and validators for global EV datasets.

Separates four independent dataset families:
- market_macro: Annual/monthly market stock, sales, and charging infrastructure (19-field contract).
- operational_telemetry: Sub-daily / session-level charging telemetry (UrbanEV, ACN-Data).
- commercial_references: Curated public project and customer references (Siemens eMobility).
- macro_spatial_context: Exogenous population/GDP denominators (World Bank WDI) and boundaries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

DATASET_FAMILIES: Tuple[str, ...] = (
    "market_macro",
    "operational_telemetry",
    "commercial_references",
    "macro_spatial_context",
)

FAMILY_A_COLUMNS: Tuple[str, ...] = (
    "dataset_id",
    "source_id",
    "country_code",
    "geographic_level",
    "geographic_id",
    "observation_period",
    "temporal_granularity",
    "metric_name",
    "metric_value",
    "unit",
    "vehicle_scope",
    "charging_scope",
    "observation_type",
    "source_url",
    "retrieved_at",
    "published_at",
    "quality_flag",
    "license",
    "dataset_version",
)

GEOGRAPHIC_LEVELS: Tuple[str, ...] = ("country", "macro_region", "province_iso2", "subnational", "taz", "site")
TEMPORAL_GRANULARITIES: Tuple[str, ...] = ("annual", "quarterly", "monthly", "daily", "hourly", "5min", "event")
OBSERVATION_TYPES: Tuple[str, ...] = (
    "historical_observed",
    "source_projection",
    "internal_forecast",
    "user_scenario",
)
QUALITY_FLAGS: Tuple[str, ...] = (
    "verified",
    "reconciled_with_caveat",
    "review_required",
    "missing_gap",
    "external_context",
)

_PERIOD_PATTERNS: Dict[str, re.Pattern[str]] = {
    "annual": re.compile(r"^\d{4}$"),
    "quarterly": re.compile(r"^\d{4}-Q[1-4]$"),
    "monthly": re.compile(r"^\d{4}-(0[1-9]|1[0-2])$"),
    "daily": re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$"),
}
_ISO2_RE = re.compile(r"^[A-Z]{2}$")
_MACRO_CODE_RE = re.compile(r"^[A-Z0-9_]{2,12}$")

# Standard UN/WB geographic region buckets keyed by ISO 3166-1 alpha-2 when known;
# unknown valid ISO2 codes remain dynamically accepted under "Other / Dynamic ISO Region".
_COUNTRY_REGIONS: Dict[str, str] = {
    "TR": "Europe & Central Asia",
    "DE": "Europe & Central Asia",
    "GB": "Europe & Central Asia",
    "FR": "Europe & Central Asia",
    "IT": "Europe & Central Asia",
    "ES": "Europe & Central Asia",
    "NL": "Europe & Central Asia",
    "NO": "Europe & Central Asia",
    "SE": "Europe & Central Asia",
    "DK": "Europe & Central Asia",
    "FI": "Europe & Central Asia",
    "BE": "Europe & Central Asia",
    "AT": "Europe & Central Asia",
    "CH": "Europe & Central Asia",
    "PL": "Europe & Central Asia",
    "PT": "Europe & Central Asia",
    "IE": "Europe & Central Asia",
    "GR": "Europe & Central Asia",
    "CZ": "Europe & Central Asia",
    "HU": "Europe & Central Asia",
    "RO": "Europe & Central Asia",
    "BG": "Europe & Central Asia",
    "HR": "Europe & Central Asia",
    "SK": "Europe & Central Asia",
    "SI": "Europe & Central Asia",
    "EE": "Europe & Central Asia",
    "LV": "Europe & Central Asia",
    "LT": "Europe & Central Asia",
    "LU": "Europe & Central Asia",
    "MT": "Europe & Central Asia",
    "CY": "Europe & Central Asia",
    "IS": "Europe & Central Asia",
    "LI": "Europe & Central Asia",
    "UA": "Europe & Central Asia",
    "US": "North America",
    "CA": "North America",
    "MX": "Latin America & Caribbean",
    "BR": "Latin America & Caribbean",
    "CL": "Latin America & Caribbean",
    "CO": "Latin America & Caribbean",
    "CR": "Latin America & Caribbean",
    "CN": "East Asia & Pacific",
    "JP": "East Asia & Pacific",
    "KR": "East Asia & Pacific",
    "AU": "East Asia & Pacific",
    "NZ": "East Asia & Pacific",
    "TH": "East Asia & Pacific",
    "ID": "East Asia & Pacific",
    "MY": "East Asia & Pacific",
    "SG": "East Asia & Pacific",
    "VN": "East Asia & Pacific",
    "IN": "South Asia",
    "AE": "Middle East & North Africa",
    "SA": "Middle East & North Africa",
    "MA": "Middle East & North Africa",
    "IL": "Middle East & North Africa",
    "JO": "Middle East & North Africa",
    "ZA": "Sub-Saharan Africa",
    "RU": "Europe & Central Asia",
    "UZ": "Europe & Central Asia",
    "KH": "East Asia & Pacific",
    "LA": "East Asia & Pacific",
    "PH": "East Asia & Pacific",
    "NP": "South Asia",
    "UY": "Latin America & Caribbean",
    "AR": "Latin America & Caribbean",
    "SC": "Sub-Saharan Africa",
}

_NAME_TO_ISO2: Dict[str, Tuple[str, str]] = {
    "TURKEY": ("TR", "country"),
    "TURKIYE": ("TR", "country"),
    "TÜRKIYE": ("TR", "country"),
    "GERMANY": ("DE", "country"),
    "UNITED KINGDOM": ("GB", "country"),
    "UK": ("GB", "country"),
    "FRANCE": ("FR", "country"),
    "ITALY": ("IT", "country"),
    "SPAIN": ("ES", "country"),
    "NETHERLANDS": ("NL", "country"),
    "NORWAY": ("NO", "country"),
    "SWEDEN": ("SE", "country"),
    "DENMARK": ("DK", "country"),
    "FINLAND": ("FI", "country"),
    "BELGIUM": ("BE", "country"),
    "AUSTRIA": ("AT", "country"),
    "SWITZERLAND": ("CH", "country"),
    "POLAND": ("PL", "country"),
    "PORTUGAL": ("PT", "country"),
    "IRELAND": ("IE", "country"),
    "GREECE": ("GR", "country"),
    "EL": ("GR", "country"),
    "CZECHIA": ("CZ", "country"),
    "CZECH REPUBLIC": ("CZ", "country"),
    "HUNGARY": ("HU", "country"),
    "ROMANIA": ("RO", "country"),
    "BULGARIA": ("BG", "country"),
    "CROATIA": ("HR", "country"),
    "SLOVAKIA": ("SK", "country"),
    "SLOVENIA": ("SI", "country"),
    "ESTONIA": ("EE", "country"),
    "LATVIA": ("LV", "country"),
    "LITHUANIA": ("LT", "country"),
    "LUXEMBOURG": ("LU", "country"),
    "MALTA": ("MT", "country"),
    "CYPRUS": ("CY", "country"),
    "ICELAND": ("IS", "country"),
    "LIECHTENSTEIN": ("LI", "country"),
    "UKRAINE": ("UA", "country"),
    "RUSSIA": ("RU", "country"),
    "UZBEKISTAN": ("UZ", "country"),
    "USA": ("US", "country"),
    "UNITED STATES": ("US", "country"),
    "CANADA": ("CA", "country"),
    "MEXICO": ("MX", "country"),
    "BRAZIL": ("BR", "country"),
    "CHILE": ("CL", "country"),
    "COLOMBIA": ("CO", "country"),
    "COSTA RICA": ("CR", "country"),
    "ARGENTINA": ("AR", "country"),
    "URUGUAY": ("UY", "country"),
    "SEYCHELLES": ("SC", "country"),
    "CHINA": ("CN", "country"),
    "JAPAN": ("JP", "country"),
    "KOREA": ("KR", "country"),
    "SOUTH KOREA": ("KR", "country"),
    "REPUBLIC OF KOREA": ("KR", "country"),
    "AUSTRALIA": ("AU", "country"),
    "NEW ZEALAND": ("NZ", "country"),
    "THAILAND": ("TH", "country"),
    "INDONESIA": ("ID", "country"),
    "MALAYSIA": ("MY", "country"),
    "SINGAPORE": ("SG", "country"),
    "VIETNAM": ("VN", "country"),
    "VIET NAM": ("VN", "country"),
    "CAMBODIA": ("KH", "country"),
    "LAO PDR": ("LA", "country"),
    "PHILIPPINES": ("PH", "country"),
    "INDIA": ("IN", "country"),
    "NEPAL": ("NP", "country"),
    "UNITED ARAB EMIRATES": ("AE", "country"),
    "SAUDI ARABIA": ("SA", "country"),
    "ISRAEL": ("IL", "country"),
    "JORDAN": ("JO", "country"),
    "MOROCCO": ("MA", "country"),
    "SOUTH AFRICA": ("ZA", "country"),
    "EUROPE": ("EUROPE", "macro_region"),
    "EU27": ("EU27", "macro_region"),
    "EU27_2020": ("EU27", "macro_region"),
    "EUROPEAN UNION": ("EU27", "macro_region"),
    "EA19": ("EA19", "macro_region"),
    "EA20": ("EA20", "macro_region"),
    "REST OF THE WORLD": ("ROW", "macro_region"),
    "WORLD": ("WORLD", "macro_region"),
    "ADVANCED ECONOMIES": ("ADV_ECON", "macro_region"),
    "DEVELOPING ECONOMIES EXCL. CHINA": ("DEV_EX_CN", "macro_region"),
    "ASIA PACIFIC": ("ASIA_PACIFIC", "macro_region"),
    "LATIN AMERICA": ("LATAM", "macro_region"),
    "AFRICA": ("AFRICA", "macro_region"),
    "SOUTHEAST ASIA": ("SE_ASIA", "macro_region"),
    "MIDDLE EAST AND CASPIAN": ("MEA_CASPIAN", "macro_region"),
}


def resolve_country_identifier(raw_label: str) -> Tuple[str, str]:
    """Maps a country/region label or ISO2 code to `(code, geographic_level)`.

    Preserves non-country macro-regions (`EU27`, `EUROPE`, `ROW`, `WORLD`) strictly as
    `macro_region` so they cannot be double-counted alongside ISO countries.
    """
    cleaned = " ".join(str(raw_label or "").strip().split())
    if not cleaned:
        raise ValueError("Country or region label cannot be empty.")
    upper = cleaned.upper()
    if upper in _NAME_TO_ISO2:
        return _NAME_TO_ISO2[upper]
    if _ISO2_RE.fullmatch(upper):
        return upper, "country"
    # Unknown regional label keeps deterministic macro code without inventing an ISO country.
    slug = re.sub(r"[^A-Z0-9]+", "_", upper).strip("_")[:12] or "UNKNOWN"
    return slug, "macro_region"


def get_geographic_region(
    country_code: str,
    fallback_region: Optional[str] = None,
    *,
    country_metadata: Optional[Dict[str, Dict[str, str]]] = None,
) -> str:
    """Returns a standardized geographic region name using verified metadata when available."""
    code = str(country_code or "").strip().upper()
    if country_metadata and code in country_metadata:
        meta_region = " ".join(str(country_metadata[code].get("region") or "").split())
        if meta_region and meta_region.lower() != "aggregates":
            return meta_region
    if fallback_region and str(fallback_region).strip():
        return " ".join(str(fallback_region).split())
    if code in _COUNTRY_REGIONS:
        return _COUNTRY_REGIONS[code]
    return "Other / Unclassified Region"


@dataclass
class ValidationReport:
    """Result of validating a normalized dataset against Family A invariants."""

    valid: bool
    row_count: int = 0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    countries: List[str] = field(default_factory=list)
    observation_period_min: Optional[str] = None
    observation_period_max: Optional[str] = None
    units_by_metric: Dict[str, List[str]] = field(default_factory=dict)


def _extract_period_year(period: str) -> Optional[int]:
    match = re.match(r"^(\d{4})", str(period or "").strip())
    return int(match.group(1)) if match else None


def validate_market_macro_frame(
    df: pd.DataFrame,
    *,
    allow_signed_metrics: Sequence[str] = (),
    now_utc: Optional[datetime] = None,
) -> ValidationReport:
    """Validates a Family A (`market_macro`) DataFrame against the 19-field contract."""
    errors: List[str] = []
    warnings: List[str] = []

    missing_cols = [col for col in FAMILY_A_COLUMNS if col not in df.columns]
    if missing_cols:
        return ValidationReport(
            valid=False,
            row_count=len(df),
            errors=[f"Missing required canonical columns: {', '.join(missing_cols)}"],
        )

    if df.empty:
        return ValidationReport(valid=False, row_count=0, errors=["Dataset contains zero rows."])

    # Non-null metadata checks on required provenance/identifier columns
    required_non_empty = (
        "dataset_id",
        "source_id",
        "country_code",
        "geographic_level",
        "geographic_id",
        "observation_period",
        "temporal_granularity",
        "metric_name",
        "unit",
        "vehicle_scope",
        "charging_scope",
        "observation_type",
        "source_url",
        "retrieved_at",
        "quality_flag",
        "license",
        "dataset_version",
    )
    for col in required_non_empty:
        s = df[col].astype(str).str.strip()
        if df[col].isna().any() or (s == "").any() or (s.str.lower() == "nan").any():
            errors.append(f"Column '{col}' contains missing or blank values.")

    # Enum checks
    bad_geo = set(df["geographic_level"].dropna().astype(str)) - set(GEOGRAPHIC_LEVELS)
    if bad_geo:
        errors.append(f"Invalid geographic_level values: {sorted(bad_geo)}")

    bad_gran = set(df["temporal_granularity"].dropna().astype(str)) - set(TEMPORAL_GRANULARITIES)
    if bad_gran:
        errors.append(f"Invalid temporal_granularity values: {sorted(bad_gran)}")

    bad_obs_type = set(df["observation_type"].dropna().astype(str)) - set(OBSERVATION_TYPES)
    if bad_obs_type:
        errors.append(f"Invalid observation_type values: {sorted(bad_obs_type)}")

    bad_qflag = set(df["quality_flag"].dropna().astype(str)) - set(QUALITY_FLAGS)
    if bad_qflag:
        errors.append(f"Invalid quality_flag values: {sorted(bad_qflag)}")

    # ISO country code check when geographic_level == "country"
    country_rows = df[df["geographic_level"] == "country"]
    if not country_rows.empty:
        bad_iso = country_rows[~country_rows["country_code"].astype(str).str.fullmatch(_ISO2_RE)]
        if not bad_iso.empty:
            samples = sorted(bad_iso["country_code"].astype(str).unique())[:5]
            errors.append(f"Non-ISO2 country_code for country-level rows: {samples}")

    macro_rows = df[df["geographic_level"] == "macro_region"]
    if not macro_rows.empty:
        bad_macro = macro_rows[~macro_rows["country_code"].astype(str).str.fullmatch(_MACRO_CODE_RE)]
        if not bad_macro.empty:
            errors.append("Invalid macro_region code format in country_code.")

    # Metric value check: must be numeric and never NaN (missing values cannot be invented or zero-filled)
    numeric_vals = pd.to_numeric(df["metric_value"], errors="coerce")
    if numeric_vals.isna().any():
        bad_count = int(numeric_vals.isna().sum())
        errors.append(f"Column 'metric_value' has {bad_count} missing or non-numeric entries.")
    else:
        signed_set = set(allow_signed_metrics)
        neg_mask = (numeric_vals < 0) & (~df["metric_name"].isin(signed_set))
        if neg_mask.any():
            bad_metrics = sorted(df.loc[neg_mask, "metric_name"].unique())
            errors.append(f"Negative values found for non-signed metrics: {bad_metrics}")

    # Observation period format & future historical guard (dynamic relative to current UTC year)
    current_year = (now_utc or datetime.now(timezone.utc)).year
    for gran, group in df.groupby("temporal_granularity"):
        pattern = _PERIOD_PATTERNS.get(str(gran))
        if pattern is not None:
            bad_periods = group[~group["observation_period"].astype(str).str.fullmatch(pattern)]
            if not bad_periods.empty:
                samples = sorted(bad_periods["observation_period"].astype(str).unique())[:5]
                errors.append(f"Malformed observation_period for granularity '{gran}': {samples}")

    hist_rows = df[df["observation_type"] == "historical_observed"]
    if not hist_rows.empty:
        hist_years = hist_rows["observation_period"].astype(str).map(_extract_period_year)
        if hist_years.dropna().gt(current_year).any():
            errors.append("Historical observations contain future periods relative to current UTC year.")

    # Unit consistency per (source_id, metric_name)
    units_by_metric: Dict[str, List[str]] = {}
    for (src_id, metric_name), group in df.groupby(["source_id", "metric_name"]):
        unique_units = sorted(group["unit"].dropna().astype(str).unique().tolist())
        units_by_metric[f"{src_id}:{metric_name}"] = unique_units
        if len(unique_units) > 1:
            errors.append(
                f"Inconsistent units for '{src_id}:{metric_name}': {unique_units}"
            )

    # Duplicate key detection
    key_cols = [
        "dataset_id",
        "source_id",
        "country_code",
        "geographic_level",
        "geographic_id",
        "observation_period",
        "temporal_granularity",
        "metric_name",
        "vehicle_scope",
        "charging_scope",
        "observation_type",
        "dataset_version",
    ]
    dup_count = int(df.duplicated(subset=key_cols).sum())
    if dup_count > 0:
        errors.append(f"Found {dup_count} duplicate canonical records on composite key.")

    # Frequency mixing notice inside a single source batch
    if df["temporal_granularity"].nunique() > 1:
        warnings.append(
            f"Multiple temporal granularities present ({sorted(df['temporal_granularity'].unique())}); keep separated in aggregations."
        )

    country_list = sorted(
        df.loc[df["geographic_level"] == "country", "country_code"].astype(str).unique().tolist()
    )
    periods = sorted(df["observation_period"].astype(str).unique().tolist())

    return ValidationReport(
        valid=len(errors) == 0,
        row_count=len(df),
        errors=errors,
        warnings=warnings,
        countries=country_list,
        observation_period_min=periods[0] if periods else None,
        observation_period_max=periods[-1] if periods else None,
        units_by_metric=units_by_metric,
    )
