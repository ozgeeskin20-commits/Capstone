"""Explicit autonomous runner for S02-00A global EV data acquisition and readiness checks."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from src.global_data.adapters.de_bnetza_adapter import fetch_de_bnetza_dataset
from src.global_data.adapters.eurostat_adapter import fetch_eurostat_ev_dataset
from src.global_data.adapters.fr_irve_adapter import fetch_fr_irve_dataset
from src.global_data.adapters.iea_adapter import fetch_iea_global_ev_dataset
from src.global_data.adapters.siemens_refs_adapter import (
    CURATED_SIEMENS_PUBLIC_REFERENCES,
    detect_siemens_press_announcements,
    validate_siemens_references,
)
from src.global_data.adapters.tr_macro_adapter import project_tr_market_demo_to_family_a
from src.global_data.adapters.uk_dft_adapter import fetch_uk_dft_evci_dataset
from src.global_data.adapters.worldbank_adapter import (
    build_iso2_country_metadata,
    fetch_worldbank_country_catalog,
    fetch_worldbank_dataset,
)
from src.global_data.coverage import compute_global_coverage_matrix
from src.global_data.freshness import assess_source_freshness
from src.global_data.policies import build_update_readiness_matrix, get_source_policy, is_check_due
from src.global_data.registry import REPO_ROOT, DatasetRegistry, SourceState

ALL_AUTOMATED_GLOBAL_SOURCES: Tuple[str, ...] = (
    "worldbank_wdi",
    "iea_global_ev",
    "eurostat_ev",
    "uk_dft_evci",
    "de_bnetza",
    "fr_irve",
    "siemens_refs",
)


def _should_skip_by_schedule(
    source_id: str,
    registry: DatasetRegistry,
    *,
    respect_schedule: bool,
    now_utc: datetime,
) -> bool:
    if not respect_schedule:
        return False
    policy = get_source_policy(source_id)
    state = registry.get_state(source_id)
    return not is_check_due(policy, state, now_utc=now_utc)


def run_global_data_updates(
    *,
    global_dir: Optional[Path] = None,
    tr_repo_root: Optional[Path] = None,
    sources: Optional[Sequence[str]] = None,
    include_network: bool = False,
    respect_schedule: bool = False,
) -> Dict[str, Any]:
    """Runs local or network-enabled global EV acquisitions with full fallback and checksum tracking."""
    repo_root = Path(tr_repo_root) if tr_repo_root is not None else REPO_ROOT
    registry = DatasetRegistry(global_dir)
    now_utc = datetime.now(timezone.utc)
    selected = list(sources) if sources is not None else list(ALL_AUTOMATED_GLOBAL_SOURCES)
    summary: Dict[str, Any] = {"actions": [], "cache_key_before": registry.compute_cache_key()}

    market_demo_dir = repo_root / "data" / "market_demo"
    if (market_demo_dir / "epdk.json").exists() and (market_demo_dir / "odmd.json").exists():
        tr_df = project_tr_market_demo_to_family_a(market_demo_dir)
        summary["tr_projected_rows"] = len(tr_df)

    if "siemens_refs" in selected:
        ref_state, ref_errs = registry.commit_validated_records_json(
            "siemens_refs",
            CURATED_SIEMENS_PUBLIC_REFERENCES,
            dataset_version=f"siemens-refs-{now_utc.strftime('%Y-%m-%d')}",
            latest_observation_date="2026-09-30",
            validator=validate_siemens_references,
            now_utc=now_utc,
        )
        action_info: Dict[str, Any] = {
            "source_id": "siemens_refs",
            "status": ref_state.status,
            "rows": ref_state.row_count,
            "errors": ref_errs,
        }
        if include_network and not _should_skip_by_schedule("siemens_refs", registry, respect_schedule=respect_schedule, now_utc=now_utc):
            try:
                candidates, _ = detect_siemens_press_announcements()
                registry.save_auxiliary_json("siemens_refs", "candidate_announcements.json", candidates)
                action_info["rss_candidates_detected"] = len(candidates)
            except Exception as exc:
                action_info["rss_warning"] = str(exc)
        summary["actions"].append(action_info)

    if not include_network:
        return _finalize_summary(summary, registry, repo_root)

    for sid in selected:
        if sid == "siemens_refs":
            continue
        if _should_skip_by_schedule(sid, registry, respect_schedule=respect_schedule, now_utc=now_utc):
            summary["actions"].append({"source_id": sid, "status": "skipped_not_due"})
            continue

        try:
            if sid == "worldbank_wdi":
                catalog = fetch_worldbank_country_catalog()
                registry.save_auxiliary_json(
                    "worldbank_wdi",
                    "country_metadata.json",
                    build_iso2_country_metadata(catalog),
                )
                wb_df = fetch_worldbank_dataset()
                ver = str(wb_df["dataset_version"].iloc[0]) if not wb_df.empty else f"wb-empty-{now_utc:%Y-%m-%d}"
                st_obj, rep = registry.commit_validated_frame("worldbank_wdi", wb_df, dataset_version=ver, now_utc=now_utc)
            elif sid == "iea_global_ev":
                iea_df = fetch_iea_global_ev_dataset()
                ver = str(iea_df["dataset_version"].iloc[0]) if not iea_df.empty else f"iea-empty-{now_utc:%Y-%m-%d}"
                pub = str(iea_df["published_at"].iloc[0]) if not iea_df.empty else None
                st_obj, rep = registry.commit_validated_frame(
                    "iea_global_ev", iea_df, dataset_version=ver, published_at_utc=pub, now_utc=now_utc
                )
            elif sid == "eurostat_ev":
                eu_df, updated_ts = fetch_eurostat_ev_dataset()
                ver = str(eu_df["dataset_version"].iloc[0]) if not eu_df.empty else f"eurostat-empty-{now_utc:%Y-%m-%d}"
                st_obj, rep = registry.commit_validated_frame(
                    "eurostat_ev", eu_df, dataset_version=ver, published_at_utc=updated_ts, now_utc=now_utc
                )
            elif sid == "uk_dft_evci":
                uk_df, updated_ts = fetch_uk_dft_evci_dataset()
                ver = str(uk_df["dataset_version"].iloc[0]) if not uk_df.empty else f"uk-dft-empty-{now_utc:%Y-%m-%d}"
                st_obj, rep = registry.commit_validated_frame(
                    "uk_dft_evci", uk_df, dataset_version=ver, published_at_utc=updated_ts, now_utc=now_utc
                )
            elif sid == "de_bnetza":
                de_df, meta = fetch_de_bnetza_dataset()
                ver = str(de_df["dataset_version"].iloc[0]) if not de_df.empty else f"de-bnetza-empty-{now_utc:%Y-%m-%d}"
                st_obj, rep = registry.commit_validated_frame(
                    "de_bnetza",
                    de_df,
                    dataset_version=ver,
                    published_at_utc=meta.get("snapshot_date"),
                    etag=meta.get("etag"),
                    last_modified=meta.get("last_modified"),
                    now_utc=now_utc,
                )
            elif sid == "fr_irve":
                fr_df, meta = fetch_fr_irve_dataset()
                ver = str(fr_df["dataset_version"].iloc[0]) if not fr_df.empty else f"fr-irve-empty-{now_utc:%Y-%m-%d}"
                st_obj, rep = registry.commit_validated_frame(
                    "fr_irve",
                    fr_df,
                    dataset_version=ver,
                    published_at_utc=meta.get("snapshot_date"),
                    etag=meta.get("etag"),
                    last_modified=meta.get("last_modified"),
                    now_utc=now_utc,
                )
            else:
                raise ValueError(f"Unsupported automated global source: '{sid}'")

            summary["actions"].append(
                {
                    "source_id": sid,
                    "status": st_obj.status,
                    "rows": st_obj.row_count,
                    "countries": len(rep.countries),
                    "period_min": rep.observation_period_min,
                    "period_max": rep.observation_period_max,
                    "errors": rep.errors,
                }
            )
        except Exception as exc:
            err_state = registry.record_fetch_failure(sid, str(exc), now_utc=now_utc)
            summary["actions"].append(
                {
                    "source_id": sid,
                    "status": err_state.status,
                    "retained_rows": err_state.row_count,
                    "errors": [str(exc)],
                }
            )

    return _finalize_summary(summary, registry, repo_root)


def _finalize_summary(
    summary: Dict[str, Any],
    registry: DatasetRegistry,
    repo_root: Path,
) -> Dict[str, Any]:
    matrix = build_update_readiness_matrix(registry=registry, tr_data_root=repo_root)
    freshness = []
    for row in matrix:
        sid = row["source_id"]
        st_obj = registry.get_state(sid)
        if st_obj is None and row.get("current_state_status") == "verified_existing_repo_snapshot":
            st_obj = SourceState(
                source_id=sid,
                status="ok",
                sha256="repo_snapshot_verified",
                latest_published_observation_date=row.get("last_validated_observation_date"),
            )
        freshness.append(assess_source_freshness(get_source_policy(sid), st_obj).__dict__)
    coverage_df = compute_global_coverage_matrix(registry, tr_repo_root=repo_root)
    summary["cache_key_after"] = registry.compute_cache_key()
    summary["cache_invalidated"] = summary["cache_key_before"] != summary["cache_key_after"]
    summary["update_readiness_matrix"] = matrix
    summary["freshness_assessments"] = freshness
    summary["coverage_country_count"] = len(coverage_df)
    summary["ev_market_country_count"] = int(coverage_df["has_ev_market_data"].sum()) if not coverage_df.empty else 0
    summary["charging_infra_country_count"] = int(coverage_df["has_charging_infrastructure_data"].sum()) if not coverage_df.empty else 0
    return summary


# Backwards-compatible wrapper preserved for Phase 1 callers
def run_local_foundation_sync(
    *,
    global_dir: Optional[Path] = None,
    tr_repo_root: Optional[Path] = None,
    include_worldbank_network: bool = False,
) -> Dict[str, Any]:
    sources = ["siemens_refs", "worldbank_wdi"] if include_worldbank_network else ["siemens_refs"]
    return run_global_data_updates(
        global_dir=global_dir,
        tr_repo_root=tr_repo_root,
        sources=sources,
        include_network=include_worldbank_network,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="S02-00A Global EV Data Acquisition Runner")
    parser.add_argument(
        "--sources",
        default="siemens_refs",
        help="Comma-separated sources or 'all' (default: siemens_refs offline)",
    )
    parser.add_argument("--live", action="store_true", help="Enable live network fetching from official APIs")
    parser.add_argument("--with-worldbank", action="store_true", help="Legacy flag: include live World Bank pull")
    parser.add_argument("--respect-schedule", action="store_true", help="Skip sources whose check_interval_hours has not elapsed")
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    if args.sources.strip().lower() == "all":
        selected = list(ALL_AUTOMATED_GLOBAL_SOURCES)
    else:
        selected = [s.strip() for s in args.sources.split(",") if s.strip()]
    if args.with_worldbank and "worldbank_wdi" not in selected:
        selected.append("worldbank_wdi")

    result = run_global_data_updates(
        sources=selected,
        include_network=bool(args.live or args.with_worldbank),
        respect_schedule=args.respect_schedule,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print(
            f"Coverage countries: {result['coverage_country_count']} total | "
            f"EV market: {result['ev_market_country_count']} | "
            f"Charging infra: {result['charging_infra_country_count']}"
        )
        for act in result["actions"]:
            print(f"- action {act['source_id']}: {act['status']} (rows={act.get('rows', 0)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
