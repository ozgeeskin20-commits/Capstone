# ADR-005: Additive Global EV Intelligence Data Foundation and Autonomous Freshness Architecture

- **Status:** Proposed
- **Date proposed:** 2026-12-17
- **Date accepted:** Pending until explicitly approved by the project owner.
- **Decision owner:** Unassigned (pending project-owner review).
- **Related requirements:** REQ-001, REQ-003, REQ-004, REQ-005, REQ-006, REQ-008, REQ-009, REQ-010
- **Related ADRs:** ADR-001, ADR-002, ADR-003, ADR-004
- **Related GitHub Issues:** None exists.
- **Approval evidence:** Pending explicit project-owner approval.
- **Supersession references:** None.

## Context and problem statement

The platform currently provides daily station/socket infrastructure monitoring and monthly ODMD/EPDK market reporting for Türkiye (`ADR-001` through `ADR-004`). Extending the platform toward an internationally scalable EV charging market intelligence and forecasting foundation creates five engineering constraints:

1. **Non-restricted global coverage without arbitrary prioritization:** Geographic coverage must include all countries supported by verified, accessible, and legally usable international datasets organized by ISO 3166-1 codes and geographic regions, without AHP, TOPSIS, or weighted country-prioritization scoring.
2. **Heterogeneous granularity and definitions:** Macro annual/monthly market series (`IEA`, `EAFO`, `EPDK`, `ODMD`, `TÜİK`), high-frequency operational telemetry (`UrbanEV`, `ACN-Data`), curated commercial project references (`Siemens eMobility`), and macroeconomic denominators (`World Bank`) differ in frequency, entity definitions (`sockets` vs `recharging_points`, `sales` vs `stock`), and geographic scope. Merging them indiscriminately corrupts analytical totals.
3. **Preservation of existing Türkiye pipelines:** Existing EPDK live collection (`daily-archive.yml`), ODMD/EPDK monthly collection (`monthly-market-reports.yml`), historical archives (`data/archive/`), current snapshots (`data/current/`), and dashboard pages must remain completely intact and unmodified.
4. **Autonomous, PC-independent freshness and resilience:** Dashboard rendering must never issue live external API requests (`ADR-002`). Ingestion adapters must verify remote changes before downloading, validate schemas and invariants before replacing active datasets, preserve the last valid dataset on failure, record version revisions and failures, and report honest freshness states.
5. **Forecast lifecycle and large-file hygiene:** Multi-hundred-megabyte research benchmarks (`UrbanEV` ~320–350 MB) must stay out of Git, and forecasting pipelines must enforce frequency-appropriate model gates, preserve forecast vintages, and detect accuracy deterioration rather than retraining on every UI rerun.

## Decision drivers

- Preserve all existing team architecture decisions (`ADR-001`–`ADR-004`) and `REQ-006` licensing guardrails.
- Enforce mathematical and semantic separation across dataset families and temporal granularities.
- Support self-updating analytics via deterministic checksum/version cache keys and forecast vintage monitoring.
- Keep GitHub repositories lightweight and developer-PC-independent.

## Alternatives considered

1. **Single monolithic global database or mixed multi-frequency table:** Rejected because mixing annual IEA rows, monthly ODMD/EPDK series, and 5-minute Shenzhen zone metrics creates unit ambiguity and double-counting risks.
2. **Pre-filtering global coverage to a fixed pilot list via AHP/TOPSIS:** Rejected per revised requirements; country analytical capabilities must be derived automatically from verified dataset availability.
3. **On-demand API fetching inside Streamlit:** Rejected because it violates `ADR-002`, degrades latency, risks rate limiting, and breaks reproducibility.

## Decision and rationale

Adopt an **additive, adapter-based global data architecture (`src/global_data/`)** logically partitioned into four independent dataset families:

- **Family A (`market_macro`):** Standardized 19-field schema (`dataset_id`, `source_id`, `country_code`, `geographic_level`, `geographic_id`, `observation_period`, `temporal_granularity`, `metric_name`, `metric_value`, `unit`, `vehicle_scope`, `charging_scope`, `observation_type`, `source_url`, `retrieved_at`, `published_at`, `quality_flag`, `license`, `dataset_version`) keeping `historical_observed`, `source_projection`, `internal_forecast`, and `user_scenario` strictly separated, and isolating ISO countries (`geographic_level="country"`) from macro-aggregates (`geographic_level="macro_region"`).
- **Family B (`operational_telemetry`):** Isolated schemas/caches for sub-daily and session benchmarks (`UrbanEV`, `ACN-Data`) kept outside Git under `.gitignore`d local research directories or S3-compatible object storage.
- **Family C (`commercial_references`):** Structured public Siemens eMobility reference metadata (`customer_or_partner`, `role_type`, `country_code`, `published_at`, `source_url`) explicitly labeled as curated public examples rather than complete CRM or share data.
- **Family D (`macro_spatial_context`):** Exogenous denominators (`World Bank SP.POP.TOTL`, `NY.GDP.MKTP.CD`, `NY.GDP.PCAP.CD`) used strictly for population/economic normalization matching target years.

Analytical coverage levels (**Level 1 Global Market Intelligence** through **Level 5 Türkiye Detailed Intelligence**) are computed dynamically from validated manifests present on disk.

Every source defines an explicit `SourcePolicy` (official URL, publication frequency, check schedule, access method, automation classification, licensing conditions), writes atomically with SHA-256 checksums and revision history, retains the last validated dataset if checks or network pulls fail, and tracks forecast-vintage staleness/deterioration metadata.

## Positive consequences

- Global benchmarking across all supported ISO countries without redesigning application pipelines.
- Full traceability of source updates, failures, delayed publications, and model vintages.
- Zero disruption to existing Türkiye collectors, archives, tests, or workflows.

## Negative consequences and trade-offs

- Introduces an additional manifest/registry layer and adapter maintenance per external format change.
- Semi-automated sources (`IEA` gated `.Stat` CSV, `EAFO` chart exports, `TÜİK` SMS-gated SDMX) require explicit manual/CI-secret workflows rather than assuming unauthenticated automated polling.

## Security, privacy, operational and maintenance implications

- No API keys, OAuth tokens, or personal credentials may be stored in Git.
- Normal dashboard views read local manifests and cached artifacts with zero live external calls.
- Any future GitHub Actions automation workflow for open global sources (`World Bank`, link/manifest verification) must remain strictly opt-in behind repository variables (`GLOBAL_DATA_UPDATES_ENABLED=true`) and requires separate owner approval before deployment.

## Risks

- **Schema drift or silent unit changes in upstream portals:** Mitigated by strict fail-closed validation and retaining the last validated snapshot with failure records.
- **Misinterpreting foreign operational data as Turkish demand:** Mitigated by family separation, dataset geography tags, and forecasting eligibility gates.

## Implementation implications

Phase 1 implements only the local `src/global_data/` foundation (`schema.py`, `policies.py`, `registry.py`, `coverage.py`, `freshness.py`, `forecast_lifecycle.py`, feasible offline/API adapters, and offline unit tests). Forecast model training, global UI pages, and remote CI workflow activation remain deferred pending subsequent approval.

## History

- 2026-12-17: Initial Proposed ADR drafted for S02-00 Phase 1 investigation and local foundation design. Marked `Proposed` pending explicit project-owner review and acceptance.
