"""Honest freshness assessment separating publication lag, retrieval failures, and static caches."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from src.global_data.policies import SourcePolicy
from src.global_data.registry import SourceState


@dataclass(frozen=True)
class FreshnessAssessment:
    """Explicit user- and audit-facing freshness status without misleading 'live' claims."""

    source_id: str
    category: str
    status_label: str
    ci_automation_verified: bool
    has_validated_data: bool
    latest_observation_date: Optional[str]
    last_successful_retrieval_utc: Optional[str]
    last_attempted_retrieval_utc: Optional[str]
    details: str


def _parse_obs_end_utc(obs: Optional[str]) -> Optional[datetime]:
    if not obs:
        return None
    text = str(obs).strip()
    if re.fullmatch(r"\d{4}", text):
        return datetime(int(text), 12, 31, tzinfo=timezone.utc)
    if re.fullmatch(r"\d{4}-\d{2}", text):
        year, month = map(int, text.split("-"))
        return datetime(year, month, 28, tzinfo=timezone.utc)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
    return None


def assess_source_freshness(
    policy: SourcePolicy,
    state: Optional[SourceState],
    *,
    now_utc: Optional[datetime] = None,
) -> FreshnessAssessment:
    """Evaluates source freshness honestly from policy contract and stored retrieval state."""
    now = now_utc or datetime.now(timezone.utc)
    ci_verified = policy.automation_status in ("verified_existing",)

    if policy.update_classification == "static_benchmark":
        return FreshnessAssessment(
            source_id=policy.source_id,
            category="static_research_benchmark",
            status_label="Static Research Benchmark",
            ci_automation_verified=False,
            has_validated_data=bool(state and state.sha256),
            latest_observation_date=state.latest_published_observation_date if state else None,
            last_successful_retrieval_utc=state.last_successful_retrieval_utc if state else None,
            last_attempted_retrieval_utc=state.last_attempted_retrieval_utc if state else None,
            details="Published static research benchmark; updates are not expected.",
        )

    if state is None or not state.sha256:
        if state and state.status == "fetch_failed_retained_previous":
            return FreshnessAssessment(
                source_id=policy.source_id,
                category="update_failed_no_prior_data",
                status_label="Update Failed (No Prior Snapshot)",
                ci_automation_verified=ci_verified,
                has_validated_data=False,
                latest_observation_date=None,
                last_successful_retrieval_utc=None,
                last_attempted_retrieval_utc=state.last_attempted_retrieval_utc,
                details=state.error_message or "Initial ingestion attempt failed.",
            )
        cat = "manual_or_auth_dependent" if policy.auth_required or policy.update_classification == "manual_curated_snapshot" else "not_yet_ingested"
        label = "Manual / Auth-Dependent Source (Not Yet Ingested)" if cat == "manual_or_auth_dependent" else "Not Yet Ingested"
        return FreshnessAssessment(
            source_id=policy.source_id,
            category=cat,
            status_label=label,
            ci_automation_verified=ci_verified,
            has_validated_data=False,
            latest_observation_date=None,
            last_successful_retrieval_utc=None,
            last_attempted_retrieval_utc=state.last_attempted_retrieval_utc if state else None,
            details=policy.remaining_limitations,
        )

    if state.status in ("fetch_failed_retained_previous", "validation_failed_retained_previous"):
        return FreshnessAssessment(
            source_id=policy.source_id,
            category="failed_update_using_last_valid",
            status_label="Update Failed (Serving Last Validated Dataset)",
            ci_automation_verified=ci_verified,
            has_validated_data=True,
            latest_observation_date=state.latest_published_observation_date,
            last_successful_retrieval_utc=state.last_successful_retrieval_utc,
            last_attempted_retrieval_utc=state.last_attempted_retrieval_utc,
            details=state.error_message or "Retained last validated dataset after update failure.",
        )

    obs_dt = _parse_obs_end_utc(state.latest_published_observation_date)
    if obs_dt is not None and (now - obs_dt).days > max(policy.expected_lag_days, 1):
        return FreshnessAssessment(
            source_id=policy.source_id,
            category="delayed_source_publication",
            status_label="Delayed Source Publication",
            ci_automation_verified=ci_verified,
            has_validated_data=True,
            latest_observation_date=state.latest_published_observation_date,
            last_successful_retrieval_utc=state.last_successful_retrieval_utc,
            last_attempted_retrieval_utc=state.last_attempted_retrieval_utc,
            details=f"Latest observed period ({state.latest_published_observation_date}) exceeds expected {policy.expected_lag_days}-day publication lag.",
        )

    if state.status == "unchanged_remote":
        return FreshnessAssessment(
            source_id=policy.source_id,
            category="verified_unchanged",
            status_label="Verified Current (Remote Unchanged)",
            ci_automation_verified=ci_verified,
            has_validated_data=True,
            latest_observation_date=state.latest_published_observation_date,
            last_successful_retrieval_utc=state.last_successful_retrieval_utc,
            last_attempted_retrieval_utc=state.last_attempted_retrieval_utc,
            details="Remote checksum/headers matched active validated dataset.",
        )

    if policy.auth_required or policy.update_classification == "manual_curated_snapshot":
        return FreshnessAssessment(
            source_id=policy.source_id,
            category="manual_or_auth_dependent",
            status_label="Validated Snapshot (Manual / Auth-Gated Source)",
            ci_automation_verified=ci_verified,
            has_validated_data=True,
            latest_observation_date=state.latest_published_observation_date,
            last_successful_retrieval_utc=state.last_successful_retrieval_utc,
            last_attempted_retrieval_utc=state.last_attempted_retrieval_utc,
            details="Validated local snapshot stored; upstream requires manual import or gated authentication.",
        )

    return FreshnessAssessment(
        source_id=policy.source_id,
        category="latest_official_dataset",
        status_label="Latest Validated Official Dataset",
        ci_automation_verified=ci_verified,
        has_validated_data=True,
        latest_observation_date=state.latest_published_observation_date,
        last_successful_retrieval_utc=state.last_successful_retrieval_utc,
        last_attempted_retrieval_utc=state.last_attempted_retrieval_utc,
        details="Validated dataset matches expected publication schedule.",
    )
