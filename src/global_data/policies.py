"""Source-specific update policies and Update-Readiness Matrix builder.

Defines official URLs, publication frequencies, proposed check schedules, access &
licensing conditions, automation status, and remaining limitations per data source.
Never fabricates production CI status when remote workflows are unapproved/unverified.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class SourcePolicy:
    """Metadata and operational update contract for an external or national data source."""

    source_id: str
    display_name: str
    dataset_family: str
    official_source_url: str
    countries_scope: str
    temporal_resolution: str
    expected_publication_frequency: str
    proposed_check_schedule: str
    access_method: str
    update_classification: str
    auth_required: bool
    license: str
    automation_status: str
    expected_lag_days: int
    forecasting_eligibility: str
    remaining_limitations: str
    check_interval_hours: int = 168


DEFAULT_SOURCE_POLICIES: Dict[str, SourcePolicy] = {
    "epdk_daily": SourcePolicy(
        source_id="epdk_daily",
        display_name="EPDK Live Station & Socket Snapshot",
        dataset_family="market_macro",
        official_source_url="https://apigateway.epdk.gov.tr/sarjIstasyonlari",
        countries_scope="TR (national + 81 provinces)",
        temporal_resolution="daily",
        expected_publication_frequency="Daily (continuous registry updates)",
        proposed_check_schedule="Existing workflow: daily 00:23 UTC & 09:23 UTC (daily-archive.yml)",
        access_method="EPDK REST endpoint via existing GitHub Actions collector (ADR-001/ADR-002)",
        update_classification="automatic_existing_workflow",
        auth_required=False,
        license="EPDK source terms (non-commercial research notice under REQ-006)",
        automation_status="verified_existing",
        expected_lag_days=2,
        forecasting_eligibility="ineligible_short_history (requires >= 90-180 continuous days)",
        remaining_limitations="Undocumented API rate limits (HTTP 429); kW* unit caveat; observed historical gaps (e.g., 2026-12-07, 2026-12-09).",
    ),
    "epdk_monthly": SourcePolicy(
        source_id="epdk_monthly",
        display_name="EPDK Monthly Charging Service Market Report",
        dataset_family="market_macro",
        official_source_url="https://www.epdk.gov.tr/Detay/Icerik/3-0-222/enerji-donusumusarj-hizmeti-piyasasi--istatistik",
        countries_scope="TR (national)",
        temporal_resolution="monthly",
        expected_publication_frequency="Monthly (~30-45 day publication lag)",
        proposed_check_schedule="Existing workflow: daily 07:15 UTC check (monthly-market-reports.yml, opt-in var)",
        access_method="Official HTML report discovery + PDF parsing (pymupdf) with ReviewRequired quarantine",
        update_classification="automatic_existing_workflow",
        auth_required=False,
        license="EPDK public statistics notice",
        automation_status="verified_existing_opt_in",
        expected_lag_days=50,
        forecasting_eligibility="eligible_simple_baselines (ETS/Theta/ARX only; no deep learning on <36 mos)",
        remaining_limitations="22-month history (2025-01..2026-10); PDF layout shifts halt auto-merge into review_queue.json; scheduled CI opt-in disabled by default.",
    ),
    "odmd_monthly": SourcePolicy(
        source_id="odmd_monthly",
        display_name="ODMD Monthly Passenger-Car & LCV Sales Bulletin",
        dataset_family="market_macro",
        official_source_url="https://www.odmd.org.tr/web_2837_1/neuralnetwork.aspx?type=35",
        countries_scope="TR (national)",
        temporal_resolution="monthly",
        expected_publication_frequency="Monthly (~2-5 business days after month end)",
        proposed_check_schedule="Existing workflow: daily 07:15 UTC check (monthly-market-reports.yml, opt-in var)",
        access_method="Official bulletin HTML + PDF parser with YTD-vs-monthly arithmetic cross-checks",
        update_classification="automatic_existing_workflow",
        auth_required=False,
        license="ODMD public press bulletin terms",
        automation_status="verified_existing_opt_in",
        expected_lag_days=10,
        forecasting_eligibility="eligible_simple_baselines (monthly series only; never sum YTD)",
        remaining_limitations="Measures passenger-car/LCV sales, not total vehicle stock; 4 historical YTD-vs-monthly revisions preserved in quality.json.",
    ),
    "tuik_sdmx": SourcePolicy(
        source_id="tuik_sdmx",
        display_name="TÜİK Motor Vehicles Monthly Statistics (SDMX)",
        dataset_family="market_macro",
        official_source_url="https://nsiws.tuik.gov.tr/rest/",
        countries_scope="TR (national & provincial where published)",
        temporal_resolution="monthly",
        expected_publication_frequency="Monthly (~20-35 days after month end)",
        proposed_check_schedule="Monthly check on 25th at 08:00 UTC (proposed; currently EPDK relays TÜİK EV stock)",
        access_method="TÜİK Veri Portalı SDMX 2.1 REST API (OAuth2 + TR GSM SMS verification required)",
        update_classification="conditional_snapshot_or_auth",
        auth_required=True,
        license="TÜİK official statistical data reuse terms with attribution",
        automation_status="manual_or_auth_gated",
        expected_lag_days=40,
        forecasting_eligibility="eligible_simple_baselines once >= 24 verified months stored",
        remaining_limitations="Requires TR GSM SMS verification + Keycloak client credentials for direct SDMX API; headless CI portability blocked without provisioned service account.",
    ),
    "worldbank_wdi": SourcePolicy(
        source_id="worldbank_wdi",
        display_name="World Bank Open Data API v2 (Population & GDP)",
        dataset_family="macro_spatial_context",
        official_source_url="https://api.worldbank.org/v2",
        countries_scope="Global (200+ ISO economies & WB regions)",
        temporal_resolution="annual",
        expected_publication_frequency="Annual (mid-year major WDI revisions; ~1-2 yr lag)",
        proposed_check_schedule="Monthly check (`0 6 1 * *`, additive cloud workflow)",
        access_method="Open unauthenticated JSON REST API (`SP.POP.TOTL`, `NY.GDP.MKTP.CD`, `NY.GDP.PCAP.CD` + `/v2/country` metadata)",
        update_classification="automatic_open_api",
        auth_required=False,
        license="CC BY 4.0",
        automation_status="local_adapter_ready_ci_pending_approval",
        expected_lag_days=550,
        forecasting_eligibility="exogenous_denominator_only (does not contain EV counts)",
        remaining_limitations="No native EV/charger indicators in WDI v2; remote GitHub Actions workflow remains disabled pending approval.",
        check_interval_hours=720,
    ),
    "iea_global_ev": SourcePolicy(
        source_id="iea_global_ev",
        display_name="IEA Global EV Data Explorer",
        dataset_family="market_macro",
        official_source_url="https://api.iea.org/electric-vehicles",
        countries_scope="Global (~50+ countries + IEA macro regions)",
        temporal_resolution="annual",
        expected_publication_frequency="Annual (Global EV Outlook spring release)",
        proposed_check_schedule="Weekly/monthly API check (`0 6 * * 1`, additive cloud workflow)",
        access_method="Public IEA Electric Vehicles JSON API (`?year=YYYY`, historical + STEPS/CPS projections)",
        update_classification="automatic_open_api",
        auth_required=False,
        license="CC BY 4.0",
        automation_status="local_adapter_ready_ci_pending_approval",
        expected_lag_days=400,
        forecasting_eligibility="eligible_annual_diffusion_baselines alongside STEPS/APS/CPS projections (min 8 yrs)",
        remaining_limitations="Web UI protected by Cloudflare, while JSON API requires `region` or `year` parameter; projections remain strictly isolated from `historical_observed`.",
        check_interval_hours=168,
    ),
    "eurostat_ev": SourcePolicy(
        source_id="eurostat_ev",
        display_name="Eurostat Road Transport Equipment & EV Registrations",
        dataset_family="market_macro",
        official_source_url="https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/",
        countries_scope="EU27 + EFTA/EEA (NO, CH, IS, LI) + candidate/neighbor countries (e.g., TR) where reported",
        temporal_resolution="annual",
        expected_publication_frequency="Annual with periodic historical revisions",
        proposed_check_schedule="Weekly API check (`0 6 * * 1`, additive cloud workflow)",
        access_method="Eurostat Statistics API v1.0 JSON-stat 2.0 (`road_eqs_carpda`, `road_eqr_carpda`, `road_eqs_busmot`, `road_eqr_busmot`, `road_eqs_lormot`, `road_eqr_lormot`)",
        update_classification="automatic_open_api",
        auth_required=False,
        license="CC BY 4.0 (Eurostat copyright / EU open data notice)",
        automation_status="local_adapter_ready_ci_pending_approval",
        expected_lag_days=400,
        forecasting_eligibility="eligible_annual_diffusion_baselines where >= 8 continuous historical years exist",
        remaining_limitations="Covers passenger cars, buses, and lorries (>3.5t) in Europe; vehicle definitions (`stock` vs `new_registrations`) must stay separated; UK/some countries stopped reporting post-2020.",
        check_interval_hours=168,
    ),
    "uk_dft_evci": SourcePolicy(
        source_id="uk_dft_evci",
        display_name="UK Department for Transport Public EV Charging Infrastructure Statistics",
        dataset_family="market_macro",
        official_source_url="https://www.gov.uk/government/statistical-data-sets/electric-vehicle-charging-infrastructure-statistics-data-tables-evci",
        countries_scope="GB (United Kingdom national + power bands)",
        temporal_resolution="quarterly",
        expected_publication_frequency="Quarterly (January, April, July, October snapshots; published ~1 month later)",
        proposed_check_schedule="Weekly check (`0 6 * * 1`, GOV.UK Content API discovery + ODS pull)",
        access_method="GOV.UK Content API (`/api/content/...-evci`) + official ODS attachments (`evci0101`, `evci0201`, `evci9001`)",
        update_classification="automatic_open_api",
        auth_required=False,
        license="Open Government Licence v3.0 (OGL v3.0)",
        automation_status="local_adapter_ready_ci_pending_approval",
        expected_lag_days=120,
        forecasting_eligibility="eligible_quarterly_series (keep `charging_points` separate from legacy `charging_devices`)",
        remaining_limitations="DfT transitioned headline metric from `charging devices` (`evci9001`) to `EV chargers / EVSE` (`evci0101`, `evci0201`); regional EVCI0101 series starts Jan 2025.",
        check_interval_hours=168,
    ),
    "de_bnetza": SourcePolicy(
        source_id="de_bnetza",
        display_name="Germany Bundesnetzagentur Ladesaeulenregister",
        dataset_family="market_macro",
        official_source_url="https://www.bundesnetzagentur.de/DE/Fachthemen/ElektrizitaetundGas/E-Mobilitaet/start.html",
        countries_scope="DE (Germany national + 16 Bundeslaender)",
        temporal_resolution="daily",
        expected_publication_frequency="Frequent / bi-weekly register updates",
        proposed_check_schedule="Weekly check (`0 6 * * 1`, HTML link discovery + HEAD conditional check + CSV stream)",
        access_method="Official BNetzA CSV register (`Ladesaeulenregister_BNetzA_*.csv`) streamed & aggregated into national/state metrics",
        update_classification="automatic_open_api",
        auth_required=False,
        license="Datenlizenz Deutschland – Namensnennung – Version 2.0 / BNetzA official public register",
        automation_status="local_adapter_ready_ci_pending_approval",
        expected_lag_days=30,
        forecasting_eligibility="eligible_contextual_infrastructure (commissioned survival series excludes decommissioned stations)",
        remaining_limitations="Includes only charging facilities that completed BNetzA notification (`In Betrieb`); commissioning-year survival counts reflect currently active stations, not historical closures.",
        check_interval_hours=168,
    ),
    "fr_irve": SourcePolicy(
        source_id="fr_irve",
        display_name="France Base Nationale des IRVE (data.gouv.fr)",
        dataset_family="market_macro",
        official_source_url="https://www.data.gouv.fr/api/1/datasets/base-nationale-des-irve-infrastructures-de-recharge-pour-vehicules-electriques/",
        countries_scope="FR (France national)",
        temporal_resolution="daily",
        expected_publication_frequency="Daily consolidated Etalab v2.3.1 snapshot",
        proposed_check_schedule="Weekly check (`0 6 * * 1`, uData API checksum check + CSV stream aggregation)",
        access_method="data.gouv.fr uData REST API + consolidated Etalab IRVE v2.3.1 CSV stream aggregation",
        update_classification="automatic_open_api",
        auth_required=False,
        license="Licence Ouverte / Open Licence v2.0 (Etalab fr-lo)",
        automation_status="local_adapter_ready_ci_pending_approval",
        expected_lag_days=7,
        forecasting_eligibility="eligible_contextual_infrastructure (snapshot register; schema completeness varies by operator)",
        remaining_limitations="Consolidated ~120 MB CSV is streamed and summarized locally (never stored raw in Git); operator-submitted `puissance_nominale` units occasionally mix W and kW in raw edge rows and are guarded explicitly.",
        check_interval_hours=168,
    ),
    "eafo": SourcePolicy(
        source_id="eafo",
        display_name="European Alternative Fuels Observatory (EAFO)",
        dataset_family="market_macro",
        official_source_url="https://alternative-fuels-observatory.ec.europa.eu/",
        countries_scope="EU27 + UK (GB), EFTA-EEA (NO, IS, CH, LI), Türkiye (TR), neighboring partners",
        temporal_resolution="annual",
        expected_publication_frequency="Monthly vehicle flashes; quarterly/periodic infrastructure updates",
        proposed_check_schedule="Manual snapshot import only (portal gated by anti-bot challenge)",
        access_method="Portal chart CSV/XLSX exports (Drupal `form.antibot` and `403` on `/jsonapi` block unauthenticated automated polling)",
        update_classification="manual_curated_snapshot",
        auth_required=False,
        license="CC BY 4.0-equivalent (EU portal legal notice; third-party/NAP terms vary)",
        automation_status="antibot_gated_manual_fallback",
        expected_lag_days=120,
        forecasting_eligibility="eligible_macro_trend_baselines where >= 8 continuous periods exist without AFIR break",
        remaining_limitations="Live verification on 2026-12-22 confirmed `/jsonapi` returns HTTP 403 and HTML pages serve `form.antibot`; automated European data is obtained via Eurostat, UK DfT, Germany BNetzA, France IRVE, and IEA instead.",
        check_interval_hours=720,
    ),
    "siemens_refs": SourcePolicy(
        source_id="siemens_refs",
        display_name="Siemens eMobility Public Project References",
        dataset_family="commercial_references",
        official_source_url="https://press.siemens.com/global/en/rss.xml",
        countries_scope="Global (any country with verified public siemens.com / press.siemens.com references)",
        temporal_resolution="event",
        expected_publication_frequency="Irregular (press releases and case studies)",
        proposed_check_schedule="Weekly conditional RSS scan (`ETag`/`Last-Modified`) + verified curated registry",
        access_method="Verified press.siemens.com / siemens.com curated registry + automated RSS announcement detector (`candidate_announcements.json`)",
        update_classification="automatic_open_api",
        auth_required=False,
        license="Corporate copyright (attribution links & factual metadata only)",
        automation_status="local_adapter_ready_ci_pending_approval",
        expected_lag_days=90,
        forecasting_eligibility="ineligible (curated qualitative reference intelligence only)",
        remaining_limitations="Selective public announcements only; candidate RSS items require provenance review before promotion; never complete CRM or indicative of Siemens sales/revenue.",
        check_interval_hours=168,
    ),
    "urbanev": SourcePolicy(
        source_id="urbanev",
        display_name="UrbanEV Shenzhen Charging Demand Benchmark",
        dataset_family="operational_telemetry",
        official_source_url="https://doi.org/10.5061/dryad.np5hqc04z",
        countries_scope="CN (Shenzhen — 275 TAZs)",
        temporal_resolution="hourly",
        expected_publication_frequency="Static published research benchmark (2022-09-01 to 2023-02-28)",
        proposed_check_schedule="On-demand checksum verification only (static dataset; never repeated polls)",
        access_method="Dryad API v2 / HTTP download (~320-350 MB ZIP) into external/ignored research cache",
        update_classification="static_benchmark",
        auth_required=False,
        license="Public Domain (CC0)",
        automation_status="static_external_cache",
        expected_lag_days=0,
        forecasting_eligibility="eligible_level4_operational_research_only (Shenzhen benchmark; prohibited for TR)",
        remaining_limitations="Too large (~350 MB) for GitHub repo (`ADR-001`); covers Shenzhen 2022-2023 only.",
    ),
    "acn_data": SourcePolicy(
        source_id="acn_data",
        display_name="Caltech ACN-Data Workplace Charging Sessions",
        dataset_family="operational_telemetry",
        official_source_url="https://ev.caltech.edu/dataset",
        countries_scope="US (California — Caltech, JPL, Office 1)",
        temporal_resolution="event",
        expected_publication_frequency="Periodic / site-dependent workplace session telemetry (2018-2021+)",
        proposed_check_schedule="On-demand token-authenticated sync into external research cache",
        access_method="ACN-Data REST API / acnportal Python client (free API token required)",
        update_classification="conditional_snapshot_or_auth",
        auth_required=True,
        license="Open research access (verify exact CC BY 4.0 vs CC BY-NC-SA portal text before redistribution)",
        automation_status="manual_or_auth_gated",
        expected_lag_days=30,
        forecasting_eligibility="eligible_level4_operational_research_only (California workplace; prohibited for TR)",
        remaining_limitations="Token-gated API; workplace fleet behavior not generalizable to public networks; exact portal license text must be confirmed on pull.",
    ),
}


def get_source_policy(source_id: str) -> SourcePolicy:
    """Returns the registered `SourcePolicy` or raises `KeyError` cleanly."""
    if source_id not in DEFAULT_SOURCE_POLICIES:
        raise KeyError(f"Unregistered global data source: '{source_id}'")
    return DEFAULT_SOURCE_POLICIES[source_id]


def is_check_due(
    policy: SourcePolicy,
    state: Optional[Any],
    *,
    now_utc: Optional[datetime] = None,
) -> bool:
    """Returns True when a source is due for a scheduled update check based on `check_interval_hours`."""
    if policy.update_classification in ("manual_curated_snapshot", "static_benchmark"):
        return False
    if state is None or not getattr(state, "last_attempted_retrieval_utc", None):
        return True
    try:
        last_dt = datetime.fromisoformat(str(state.last_attempted_retrieval_utc))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    now = now_utc or datetime.now(timezone.utc)
    elapsed_hours = (now - last_dt).total_seconds() / 3600.0
    return elapsed_hours >= float(max(policy.check_interval_hours, 1))


def build_update_readiness_matrix(
    registry: Optional[Any] = None,
    policies: Optional[Dict[str, SourcePolicy]] = None,
    tr_data_root: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Builds the Update-Readiness Matrix combining policy contracts with local state."""
    policy_map = policies or DEFAULT_SOURCE_POLICIES
    rows: List[Dict[str, Any]] = []

    for source_id, policy in policy_map.items():
        state = registry.get_state(source_id) if registry is not None else None
        last_obs = state.latest_published_observation_date if state else None
        last_ok = state.last_successful_retrieval_utc if state else None
        last_try = state.last_attempted_retrieval_utc if state else None
        status = state.status if state else "not_yet_ingested"
        checksum = state.sha256 if state else None

        # Reflect verified existing Türkiye repository files read-only when present
        if source_id in ("epdk_daily", "epdk_monthly", "odmd_monthly") and state is None and tr_data_root is not None:
            last_obs, status = _inspect_tr_existing_observation(source_id, tr_data_root)

        row = asdict(policy)
        row.update(
            {
                "last_validated_observation_date": last_obs,
                "last_successful_retrieval_utc": last_ok,
                "last_attempted_retrieval_utc": last_try,
                "current_state_status": status,
                "current_sha256": checksum,
            }
        )
        rows.append(row)
    return rows


def _inspect_tr_existing_observation(source_id: str, repo_root: Path) -> tuple[Optional[str], str]:
    import json

    try:
        if source_id == "epdk_daily":
            manifest = Path(repo_root) / "data" / "current" / "manifest.json"
            if manifest.exists():
                payload = json.loads(manifest.read_text(encoding="utf-8"))
                ts = str(payload.get("timestamp_utc") or "")
                return ts[:10] if ts else None, "verified_existing_repo_snapshot"
        elif source_id == "epdk_monthly":
            epdk_file = Path(repo_root) / "data" / "market_demo" / "epdk.json"
            if epdk_file.exists():
                rows = json.loads(epdk_file.read_text(encoding="utf-8"))
                months = sorted(str(r.get("month")) for r in rows if r.get("month"))
                return (months[-1] if months else None), "verified_existing_repo_snapshot"
        elif source_id == "odmd_monthly":
            odmd_file = Path(repo_root) / "data" / "market_demo" / "odmd.json"
            if odmd_file.exists():
                rows = json.loads(odmd_file.read_text(encoding="utf-8"))
                periods = sorted(str(r.get("period_end"))[:7] for r in rows if r.get("period_end"))
                return (periods[-1] if periods else None), "verified_existing_repo_snapshot"
    except Exception:
        return None, "inspection_error"
    return None, "not_found_in_workspace"
