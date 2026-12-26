"""Additive global EV intelligence data foundation and autonomous freshness package."""

from src.global_data.schema import (
    DATASET_FAMILIES,
    FAMILY_A_COLUMNS,
    ValidationReport,
    validate_market_macro_frame,
)
from src.global_data.policies import (
    DEFAULT_SOURCE_POLICIES,
    SourcePolicy,
    get_source_policy,
)
from src.global_data.registry import DatasetRegistry, SourceState
from src.global_data.freshness import FreshnessAssessment, assess_source_freshness
from src.global_data.coverage import compute_global_coverage_matrix
from src.global_data.forecast_lifecycle import ForecastVintage, ForecastLifecycleManager

__all__ = [
    "DATASET_FAMILIES",
    "FAMILY_A_COLUMNS",
    "ValidationReport",
    "validate_market_macro_frame",
    "DEFAULT_SOURCE_POLICIES",
    "SourcePolicy",
    "get_source_policy",
    "DatasetRegistry",
    "SourceState",
    "FreshnessAssessment",
    "assess_source_freshness",
    "compute_global_coverage_matrix",
    "ForecastVintage",
    "ForecastLifecycleManager",
]
