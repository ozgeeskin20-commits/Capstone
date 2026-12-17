"""Orchestrator for atomic ODMD + EPDK monthly report updates under `data/market_demo/`.

Usage:
    python -m src.market_reports.updater [--dry-run] [--no-network] [--source all|odmd|epdk]
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.market_reports import ReviewRequired
from src.market_reports.epdk_collector import (
    discover_epdk_reports,
    download_epdk_pdf,
    extract_epdk_observations,
    merge_epdk_observations,
)
from src.market_reports.odmd_collector import (
    discover_odmd_reports,
    download_odmd_pdf,
    extract_odmd_observations,
    merge_odmd_observations,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data" / "market_demo"


def compute_quality_report(
    odmd_records: List[Dict[str, Any]],
    epdk_records: List[Dict[str, Any]],
    review_items: List[Dict[str, Any]],
    prepared_date: Optional[str] = None,
    scheduled_updates_enabled: bool = False,
    last_update_status: str = "no_new_data",
) -> Dict[str, Any]:
    """Recomputes ODMD YTD-vs-monthly cross-checks while preserving source numbers unmodified."""
    monthly_by_ym = {
        str(r["period_end"])[:7]: r for r in odmd_records if r.get("period_type") == "monthly"
    }
    ytd_by_ym = {
        str(r["period_end"])[:7]: r for r in odmd_records if r.get("period_type") == "ytd"
    }

    matched = 0
    differences: List[List[Any]] = []
    for ym in sorted(ytd_by_ym.keys()):
        year, month = map(int, ym.split("-"))
        if month == 1:
            continue
        prev_ym = f"{year:04d}-{month - 1:02d}"
        if prev_ym not in ytd_by_ym or ym not in monthly_by_ym:
            continue
        ytd_diff = int(ytd_by_ym[ym]["bev_sales"]) - int(ytd_by_ym[prev_ym]["bev_sales"])
        reported_monthly = int(monthly_by_ym[ym]["bev_sales"])
        if ytd_diff == reported_monthly:
            matched += 1
        else:
            differences.append([ym, ytd_diff, reported_monthly])

    return {
        "odmd_reports": len(monthly_by_ym),
        "observations": len(odmd_records),
        "review_count": len(review_items),
        "cross_checks": matched,
        "cross_check_differences": differences,
        "epdk_months": len(epdk_records),
        "prepared_date": prepared_date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "scheduled_updates_enabled": bool(scheduled_updates_enabled),
        "last_update_status": last_update_status,
        "dashboard_modified": False,
    }


def write_review_queue(data_dir: Path, review_items: List[Dict[str, Any]]) -> Path:
    """Atomically writes `review_queue.json` without touching verified dataset files."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    target = data_dir / "review_queue.json"
    content = (json.dumps(review_items, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with tempfile.TemporaryDirectory(prefix="market-review-stage-", dir=data_dir) as stage_dir:
        tmp = Path(stage_dir) / "review_queue.json"
        tmp.write_bytes(content)
        if tmp.read_bytes() != content:
            raise ValueError("İnceleme kuyruğu geçici dosya doğrulaması başarısız.")
        os.replace(tmp, target)
    return target


def write_market_demo_bundle(
    data_dir: Path,
    odmd_records: List[Dict[str, Any]],
    epdk_records: List[Dict[str, Any]],
    quality: Dict[str, Any],
    review_items: List[Dict[str, Any]],
) -> None:
    """Stages and atomically replaces `data/market_demo/` JSON outputs with rollback on error."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    payloads: Dict[Path, bytes] = {
        data_dir / "odmd.json": (json.dumps(odmd_records, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        data_dir / "epdk.json": (json.dumps(epdk_records, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        data_dir / "quality.json": (json.dumps(quality, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    }
    if review_items:
        payloads[data_dir / "review_queue.json"] = (
            json.dumps(review_items, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")

    with tempfile.TemporaryDirectory(prefix="market-demo-stage-", dir=data_dir) as stage_dir:
        stage = Path(stage_dir)
        staged: Dict[Path, Path] = {}
        for idx, (target, content) in enumerate(payloads.items()):
            tmp = stage / f"out-{idx}.json"
            tmp.write_bytes(content)
            if tmp.read_bytes() != content:
                raise ValueError(f"Geçici dosya geri okuma doğrulaması başarısız: {target.name}")
            staged[target] = tmp

        previous = {target: target.read_bytes() if target.exists() else None for target in payloads}
        replaced: List[Path] = []
        try:
            for target, tmp in staged.items():
                os.replace(tmp, target)
                replaced.append(target)
        except Exception:
            for target in reversed(replaced):
                orig = previous[target]
                if orig is None:
                    target.unlink(missing_ok=True)
                else:
                    target.write_bytes(orig)
            raise


def run_update(
    data_dir: Path = DEFAULT_DATA_DIR,
    source: str = "all",
    dry_run: bool = False,
    no_network: bool = False,
    scheduled_updates_enabled: Optional[bool] = None,
) -> Dict[str, Any]:
    """Runs one controlled update cycle for ODMD and/or EPDK monthly reports."""
    data_dir = Path(data_dir)
    existing_odmd = json.loads((data_dir / "odmd.json").read_text(encoding="utf-8"))
    existing_epdk = json.loads((data_dir / "epdk.json").read_text(encoding="utf-8"))
    existing_quality = json.loads((data_dir / "quality.json").read_text(encoding="utf-8"))

    if scheduled_updates_enabled is not None:
        resolved_scheduled = bool(scheduled_updates_enabled)
    elif "MARKET_REPORTS_ENABLED" in os.environ:
        resolved_scheduled = os.environ["MARKET_REPORTS_ENABLED"].strip().lower() == "true"
    else:
        resolved_scheduled = bool(existing_quality.get("scheduled_updates_enabled", False))

    incoming_odmd: List[Dict[str, Any]] = []
    incoming_epdk: List[Dict[str, Any]] = []
    review_items: List[Dict[str, Any]] = []

    if not no_network:
        known_odmd_months = {str(r["period_end"])[:7] for r in existing_odmd if r.get("period_type") == "monthly"}
        known_epdk_months = {
            str(r["month"]) for r in existing_epdk if r.get("energy_mwh") is not None
        }

        if source in ("all", "odmd"):
            try:
                for item in discover_odmd_reports():
                    ym = f"{item['year']:04d}-{item['month']:02d}"
                    if ym in known_odmd_months:
                        continue
                    try:
                        pdf_bytes, _ = download_odmd_pdf(item["source_url"])
                        incoming_odmd.extend(extract_odmd_observations(pdf_bytes, item["title"], item["source_url"]))
                    except (ReviewRequired, OSError, RuntimeError) as exc:
                        review_items.append({"source": "odmd", "month": ym, "url": item["source_url"], "reason": str(exc)})
            except OSError as exc:
                review_items.append({"source": "odmd", "stage": "discover", "reason": str(exc)})

        if source in ("all", "epdk"):
            try:
                for item in discover_epdk_reports():
                    if item["period"] in known_epdk_months:
                        continue
                    try:
                        pdf_bytes, _ = download_epdk_pdf(item["source_url"])
                        incoming_epdk.extend(extract_epdk_observations(pdf_bytes, item["period"], item["source_url"]))
                    except (ReviewRequired, OSError, RuntimeError) as exc:
                        review_items.append({"source": "epdk", "period": item["period"], "url": item["source_url"], "reason": str(exc)})
            except OSError as exc:
                review_items.append({"source": "epdk", "stage": "discover", "reason": str(exc)})

    merged_odmd, odmd_reviews, odmd_added = merge_odmd_observations(existing_odmd, incoming_odmd)
    merged_epdk, epdk_reviews, epdk_added = merge_epdk_observations(existing_epdk, incoming_epdk)
    review_items.extend(odmd_reviews)
    review_items.extend(epdk_reviews)

    changed = (odmd_added > 0) or (epdk_added > 0)
    if changed and review_items:
        last_update_status = "updated_with_reviews"
    elif changed:
        last_update_status = "updated"
    elif review_items:
        last_update_status = "review_required"
    else:
        last_update_status = "no_new_data"

    quality = compute_quality_report(
        merged_odmd,
        merged_epdk,
        review_items,
        prepared_date=existing_quality.get("prepared_date") if not changed else None,
        scheduled_updates_enabled=resolved_scheduled,
        last_update_status=last_update_status,
    )

    review_written = False
    if changed and not dry_run:
        write_market_demo_bundle(data_dir, merged_odmd, merged_epdk, quality, review_items)
        review_written = bool(review_items)
    elif review_items and not dry_run:
        # Preserve review candidates even when no new verified dataset rows were added;
        # verified odmd.json, epdk.json, and quality.json stay untouched.
        write_review_queue(data_dir, review_items)
        review_written = True

    return {
        "updated": changed and not dry_run,
        "odmd_added": odmd_added,
        "epdk_added": epdk_added,
        "review_count": len(review_items),
        "review_written": review_written,
        "scheduled_updates_enabled": resolved_scheduled,
        "last_update_status": last_update_status,
        "cross_checks": quality["cross_checks"],
        "cross_check_differences": quality["cross_check_differences"],
        "dry_run": dry_run,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Update ODMD & EPDK monthly report datasets under data/market_demo/.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--source", choices=["all", "odmd", "epdk"], default="all")
    parser.add_argument("--dry-run", action="store_true", help="Validate and report without writing files.")
    parser.add_argument("--no-network", action="store_true", help="Skip remote discovery/downloads (verify local bundle only).")
    args = parser.parse_args()

    result = run_update(data_dir=args.data_dir, source=args.source, dry_run=args.dry_run, no_network=args.no_network)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
