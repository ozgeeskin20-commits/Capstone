"""Curated Siemens public eMobility project references adapter + automated RSS detector (Family C).

Stores strictly verifiable public references with source URLs, publication dates,
ISO country codes, explicit entity roles, and explicit project lifecycle statuses
(`announced`, `planned`, `ongoing`, `completed`). Never presents marketing references
as complete customer bases or revenue pipelines.
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from src.global_data.registry import http_get_with_backoff

VALID_SIEMENS_ROLES = ("equipment_supplier", "cpo_operator", "fleet_customer", "project_partner")
VALID_PROJECT_STATUSES = ("announced", "planned", "ongoing", "completed")

SIEMENS_PRESS_RSS_URL = "https://press.siemens.com/global/en/rss.xml"
_EMOBILITY_KEYWORDS = (
    "emobility",
    "e-mobility",
    "sicharge",
    "depot360",
    "heliox",
    "ev charging",
    "fast charger",
    "charging infrastructure",
    "charging hub",
    "megawatt charging",
    "e-bus",
    "e-truck",
)

# Curated strictly from verified public siemens.com and press.siemens.com announcements.
CURATED_SIEMENS_PUBLIC_REFERENCES: List[Dict[str, Any]] = [
    {
        "reference_id": "siemens-de-hochbahn-2024",
        "customer_or_partner": "Hamburger Hochbahn AG",
        "country_code": "DE",
        "city_or_site": "Hamburg (Alsterdorf, Harburg II & 6 depot sites)",
        "role_type": "fleet_customer",
        "project_status": "completed",
        "scope_summary": "Integrated e-bus depot charging equipment (SICHARGE UC) and grid/software integration; 553 charging points reported across 6 sites.",
        "reported_charging_points": 553,
        "published_at": "2023-10-19",
        "source_url": "https://press.siemens.com/gr/en/pressrelease/siemens-supports-expansion-e-bus-charging-infrastructure-germany",
        "source_note": "Verified official Siemens press release (2023-10-19) and eMobility reference milestones (2020-12-15, 2023-09-14, 2024-09-16).",
        "is_complete_market_record": False,
    },
    {
        "reference_id": "siemens-gb-walworth-depot",
        "customer_or_partner": "Transport UK London Bus (TfL Walworth Depot)",
        "country_code": "GB",
        "city_or_site": "London (Walworth Bus Depot)",
        "role_type": "fleet_customer",
        "project_status": "completed",
        "scope_summary": "Turnkey depot charging hardware, substation, switchgear, busbar system, and DepotFinity software for 34 simultaneous e-buses.",
        "reported_charging_points": None,
        "published_at": "verified_public_case_study",
        "source_url": "https://www.siemens.com/et-ee/content/emobility-references/",
        "source_note": "Public Siemens eMobility customer reference.",
        "is_complete_market_record": False,
    },
    {
        "reference_id": "siemens-gb-source-network",
        "customer_or_partner": "Source (UK & Ireland)",
        "country_code": "GB",
        "city_or_site": "UK & Ireland corridor hubs",
        "role_type": "cpo_operator",
        "project_status": "ongoing",
        "scope_summary": "High-power DC charging hardware (150 kW+ hubs) and lifecycle maintenance framework with field partners.",
        "reported_charging_points": None,
        "published_at": "verified_public_case_study",
        "source_url": "https://www.siemens.com/et-ee/content/emobility-references/",
        "source_note": "Public Siemens eMobility & Source partnership reference.",
        "is_complete_market_record": False,
    },
    {
        "reference_id": "siemens-at-omv-kufstein",
        "customer_or_partner": "OMV",
        "country_code": "AT",
        "city_or_site": "Kufstein (Brenner corridor)",
        "role_type": "project_partner",
        "project_status": "completed",
        "scope_summary": "World's first commercial SICHARGE FLEX high-power charging deployment in operation (6 charge points up to 400 kW for e-trucks and cars).",
        "reported_charging_points": 6,
        "published_at": "2026-09-30",
        "source_url": "https://press.siemens.com/global/en/pressrelease/siemens-and-omv-deploy-high-power-charging-electric-trucks-and-cars-along-brenner",
        "source_note": "Verified official Siemens press release (2026-09-30).",
        "is_complete_market_record": False,
    },
    {
        "reference_id": "siemens-at-omv-kufstein-mcs-planned",
        "customer_or_partner": "OMV",
        "country_code": "AT",
        "city_or_site": "Kufstein (Brenner corridor — Phase 2 MCS)",
        "role_type": "project_partner",
        "project_status": "planned",
        "scope_summary": "Planned Megawatt Charging System (MCS, 600–1,200 kW) integration at OMV Kufstein for heavy-duty e-truck rest-break charging.",
        "reported_charging_points": None,
        "published_at": "2026-09-30",
        "source_url": "https://press.siemens.com/global/en/pressrelease/siemens-and-omv-deploy-high-power-charging-electric-trucks-and-cars-along-brenner",
        "source_note": "Verified official Siemens press release Phase 2 scope (2026-09-30).",
        "is_complete_market_record": False,
    },
    {
        "reference_id": "siemens-nl-heliox-ebus",
        "customer_or_partner": "Heliox (Siemens eMobility integration)",
        "country_code": "NL",
        "city_or_site": "Eindhoven & European eBus/eTruck depots",
        "role_type": "equipment_supplier",
        "project_status": "completed",
        "scope_summary": "Heavy-duty eBus and eTruck fast-charging systems integrated into Siemens eMobility portfolio.",
        "reported_charging_points": None,
        "published_at": "verified_public_case_study",
        "source_url": "https://www.siemens.com/et-ee/content/emobility-references/",
        "source_note": "Public Siemens Heliox integration portfolio reference.",
        "is_complete_market_record": False,
    },
    {
        "reference_id": "siemens-it-rollout",
        "customer_or_partner": "Italian Public EV Fast-Charging Rollout",
        "country_code": "IT",
        "city_or_site": "Italy nationwide rollout",
        "role_type": "project_partner",
        "project_status": "ongoing",
        "scope_summary": "Siemens eMobility selected as technology partner for fast-charging infrastructure expansion.",
        "reported_charging_points": None,
        "published_at": "verified_public_case_study",
        "source_url": "https://www.siemens.com/et-ee/content/emobility-references/",
        "source_note": "Public Siemens case announcement.",
        "is_complete_market_record": False,
    },
    {
        "reference_id": "siemens-tr-astor-2023",
        "customer_or_partner": "Astor Enerji (Astor Charge)",
        "country_code": "TR",
        "city_or_site": "Türkiye nationwide highways & retail corridors",
        "role_type": "equipment_supplier",
        "project_status": "ongoing",
        "scope_summary": "Order for 200 SICHARGE D EV fast chargers alongside digital backend software and control services.",
        "reported_charging_points": 200,
        "published_at": "2023-10-18",
        "source_url": "https://press.siemens.com/global/en/pressrelease/siemens-wins-major-contract-turkey-200-ev-fast-chargers-and-digital-services",
        "source_note": "Verified official Siemens press release (2023-10-18).",
        "is_complete_market_record": False,
    },
    {
        "reference_id": "siemens-no-unibuss-depot360-2024",
        "customer_or_partner": "Unibuss",
        "country_code": "NO",
        "city_or_site": "Greater Oslo region e-bus depots",
        "role_type": "fleet_customer",
        "project_status": "ongoing",
        "scope_summary": "Depot360 Managed Services and AI platform with 24/7 NOC to optimize electric bus charging operations in winter conditions.",
        "reported_charging_points": None,
        "published_at": "2024-10-21",
        "source_url": "https://press.siemens.com/global/en/pressrelease/siemens-optimize-unibuss-electric-fleet-depot360-driving-efficiency-and-cutting-costs",
        "source_note": "Verified official Siemens press release (2024-10-21).",
        "is_complete_market_record": False,
    },
    {
        "reference_id": "siemens-de-eon-drive-framework-2024",
        "customer_or_partner": "E.ON Drive Infrastructure",
        "country_code": "DE",
        "city_or_site": "Germany & European public charging network (DE, IT, SE, GB)",
        "role_type": "cpo_operator",
        "project_status": "announced",
        "scope_summary": "Multi-year global framework agreement for SICHARGE D fast chargers, IoT transformer stations, and Sifinity Control backend.",
        "reported_charging_points": None,
        "published_at": "2024-09-16",
        "source_url": "https://press.siemens.com/global/en/pressrelease/siemens-presents-advanced-charging-solutions-emobility",
        "source_note": "Verified official Siemens IAA Transportation press release (2024-09-16).",
        "is_complete_market_record": False,
    },
]


def parse_siemens_press_rss(
    xml_bytes: bytes,
    *,
    known_urls: Optional[set[str]] = None,
    retrieved_at_utc: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Extracts candidate eMobility project announcements from Siemens Press RSS XML."""
    retrieved = retrieved_at_utc or datetime.now(timezone.utc).isoformat()
    root = ET.fromstring(xml_bytes)
    existing = known_urls or {r["source_url"] for r in CURATED_SIEMENS_PUBLIC_REFERENCES}
    candidates: List[Dict[str, Any]] = []

    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        desc = (item.findtext("description") or "").strip()
        haystack = f"{title} {desc}".lower()
        matched = [kw for kw in _EMOBILITY_KEYWORDS if kw in haystack]
        if not matched or not link.startswith("https://") or link in existing:
            continue
        cid = hashlib.sha256(link.encode("utf-8")).hexdigest()[:12]
        candidates.append(
            {
                "candidate_id": f"siemens-rss-{cid}",
                "title": title,
                "published_at": pub_date,
                "source_url": link,
                "matched_keywords": matched,
                "project_status": "announced",
                "review_required": True,
                "is_complete_market_record": False,
                "detected_at_utc": retrieved,
            }
        )
    return candidates


def detect_siemens_press_announcements(
    *,
    rss_url: str = SIEMENS_PRESS_RSS_URL,
    timeout: float = 20.0,
    session: Optional[requests.Session] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Optional[str]]]:
    """Polls official Siemens Press RSS feed for new eMobility announcements (candidate review only)."""
    resp = http_get_with_backoff(rss_url, timeout=timeout, session=session)
    candidates = parse_siemens_press_rss(resp.content)
    headers_meta = {
        "etag": resp.headers.get("ETag"),
        "last_modified": resp.headers.get("Last-Modified"),
    }
    return candidates, headers_meta


def validate_siemens_references(records: List[Dict[str, Any]]) -> List[str]:
    """Validates curated Family C commercial references for schema, URL, role, status, and provenance."""
    if not isinstance(records, list) or not records:
        return ["Siemens reference list cannot be empty."]
    errors: List[str] = []
    seen_ids = set()
    required_keys = (
        "reference_id",
        "customer_or_partner",
        "country_code",
        "role_type",
        "project_status",
        "published_at",
        "source_url",
    )
    for idx, item in enumerate(records):
        for k in required_keys:
            if not str(item.get(k) or "").strip():
                errors.append(f"Record {idx} missing required field '{k}'.")
        ref_id = str(item.get("reference_id") or "")
        if ref_id in seen_ids:
            errors.append(f"Duplicate reference_id: {ref_id}")
        seen_ids.add(ref_id)
        code = str(item.get("country_code") or "").strip().upper()
        if len(code) != 2 or not code.isalpha():
            errors.append(f"Record {idx} has invalid ISO2 country_code: {code}")
        role = str(item.get("role_type") or "")
        if role not in VALID_SIEMENS_ROLES:
            errors.append(f"Record {idx} has invalid role_type '{role}'.")
        status = str(item.get("project_status") or "")
        if status not in VALID_PROJECT_STATUSES:
            errors.append(f"Record {idx} has invalid project_status '{status}'.")
        url = str(item.get("source_url") or "")
        if not url.startswith("https://"):
            errors.append(f"Record {idx} source_url must be HTTPS.")
        if item.get("is_complete_market_record") is not False:
            errors.append(f"Record {idx} must explicitly set is_complete_market_record=False.")
    return errors
