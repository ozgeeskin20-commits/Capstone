"""Forecast vintage tracking, cache invalidation, and accuracy deterioration detection.

Prepares Phase 2 forecasting pipelines to:
- Retrain only when underlying validated data checksums/versions change (never on UI reruns).
- Preserve historical forecast vintages for reproducibility and backtesting audits.
- Block publication and alert administrators when candidate model error deteriorates.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.global_data.registry import SourceState, _atomic_write_json


@dataclass
class ForecastVintage:
    """Immutable metadata record for one validated forecast vintage."""

    forecast_vintage_id: str
    source_id: str
    country_code: str
    target_metric: str
    temporal_granularity: str
    model_name: str
    trained_on_dataset_version: str
    trained_on_sha256: str
    trained_on_period_max: Optional[str]
    backtest_mae: float
    baseline_mae: float
    backtest_smape: Optional[float]
    status: str  # active | superseded | blocked_deterioration
    created_at_utc: str
    notes: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "ForecastVintage":
        return cls(**{k: v for k, v in payload.items() if k in cls.__dataclass_fields__})


def evaluate_accuracy_deterioration(
    candidate_mae: float,
    baseline_mae: float,
    *,
    previous_vintage: Optional[ForecastVintage] = None,
    max_baseline_ratio: float = 1.05,
    max_vintage_degradation_ratio: float = 1.20,
) -> Tuple[bool, str]:
    """Detects whether a candidate model fails baseline skill or degrades sharply vs prior vintage."""
    if candidate_mae < 0 or baseline_mae < 0:
        return True, "MAE metrics cannot be negative."
    if baseline_mae > 0 and candidate_mae > baseline_mae * max_baseline_ratio:
        return (
            True,
            f"Candidate MAE ({candidate_mae:.4f}) exceeds naive baseline ({baseline_mae:.4f}) by >{(max_baseline_ratio - 1)*100:.0f}%.",
        )
    if previous_vintage is not None and previous_vintage.backtest_mae > 0:
        if candidate_mae > previous_vintage.backtest_mae * max_vintage_degradation_ratio:
            return (
                True,
                f"Candidate MAE ({candidate_mae:.4f}) deteriorated >{(max_vintage_degradation_ratio - 1)*100:.0f}% vs previous vintage ({previous_vintage.backtest_mae:.4f}).",
            )
    return False, "Validation passed."


class ForecastLifecycleManager:
    """Manages persisted forecast vintages and retrain/publication triggers."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir)

    def _series_file(self, source_id: str, country_code: str, target_metric: str) -> Path:
        safe_metric = target_metric.replace("/", "_")
        return self.root_dir / "forecasts" / source_id / country_code / f"{safe_metric}_vintages.json"

    def list_vintages(self, source_id: str, country_code: str, target_metric: str) -> List[ForecastVintage]:
        path = self._series_file(source_id, country_code, target_metric)
        if not path.exists():
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [ForecastVintage.from_dict(item) for item in raw]

    def get_active_vintage(self, source_id: str, country_code: str, target_metric: str) -> Optional[ForecastVintage]:
        vintages = self.list_vintages(source_id, country_code, target_metric)
        for v in reversed(vintages):
            if v.status == "active":
                return v
        return None

    def needs_retrain(
        self,
        source_state: Optional[SourceState],
        country_code: str,
        target_metric: str,
    ) -> bool:
        """Returns True only when validated source data changed relative to the active forecast vintage."""
        if source_state is None or not source_state.sha256 or not source_state.dataset_version:
            return False
        active = self.get_active_vintage(source_state.source_id, country_code, target_metric)
        if active is None:
            return True
        return (
            active.trained_on_sha256 != source_state.sha256
            or active.trained_on_dataset_version != source_state.dataset_version
        )

    def publish_vintage(
        self,
        candidate: ForecastVintage,
        *,
        max_baseline_ratio: float = 1.05,
        max_vintage_degradation_ratio: float = 1.20,
    ) -> Tuple[bool, str]:
        """Validates backtest accuracy against baseline & prior vintage before activating."""
        vintages = self.list_vintages(candidate.source_id, candidate.country_code, candidate.target_metric)
        active_prior = self.get_active_vintage(candidate.source_id, candidate.country_code, candidate.target_metric)

        deteriorated, reason = evaluate_accuracy_deterioration(
            candidate.backtest_mae,
            candidate.baseline_mae,
            previous_vintage=active_prior,
            max_baseline_ratio=max_baseline_ratio,
            max_vintage_degradation_ratio=max_vintage_degradation_ratio,
        )

        target = self._series_file(candidate.source_id, candidate.country_code, candidate.target_metric)
        if deteriorated:
            blocked = ForecastVintage(
                **{**candidate.to_dict(), "status": "blocked_deterioration", "notes": reason}
            )
            vintages.append(blocked)
            _atomic_write_json(target, [v.to_dict() for v in vintages])
            return False, reason

        for v in vintages:
            if v.status == "active":
                v.status = "superseded"
        activated = ForecastVintage(**{**candidate.to_dict(), "status": "active"})
        vintages.append(activated)
        _atomic_write_json(target, [v.to_dict() for v in vintages])
        return True, reason
