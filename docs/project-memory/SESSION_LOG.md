# Session Log

Record sessions chronologically. Include scope, changed files, checks and results, unresolved risks, and references to approved decisions or requirements. Do not record secrets or private correspondence.

## 2026-10-30 — Local project memory setup

- Scope: establish local project memory, requirement and decision governance, risk tracking and an issue register without modifying approved documents or application code.
- Baseline: clean `develop` at `5197b4656297eb0d0bf3715b1882d12e49482d03`; local `main` pointed to the same commit.
- Created: root `AGENTS.md`; five files under `docs/project-memory/`; architecture overview and ADR template; risk register; and GitHub Issue register.
- Checks: Git reported no tracked-file changes and `git diff --check` produced no output; all 10 new files passed local-link and trailing-whitespace checks. A pattern scan found no matching credential material. Application tests were not run because this task adds documentation only.
- Open risks: source access and history, external data rights, and the unconfigured private reporting channel; see [risk register](../risks/RISK_REGISTER.md).
- No commit, push or GitHub Issue is authorized by this setup task.

## 2026-11-03 — Governance hardening

- Scope: correct branch documentation, establish conflict handling and record the approved future architecture issue workflow; no architecture decisions were made.
- Changed: `AGENTS.md`, `CONTRIBUTING.md`, `docs/project-memory/PROJECT_CONTEXT.md`, `docs/project-memory/REQUIREMENTS.md`, `docs/project-memory/OPEN_QUESTIONS.md`, `docs/project-memory/SESSION_LOG.md`, and `docs/project-management/GITHUB_ISSUE_REGISTER.md`.
- Clarified: both local branches point to the initial documentation commit, `develop` is active, and [REQ-012](REQUIREMENTS.md) requires issue records after approval of the complete architecture decision set. The session originally described issue creation as requiring explicit authorization; the correction below clarifies the existing conditional authorization.
- Validation: local Markdown links, requirement IDs, ADR statuses, branch state, branch wording, issue references, sensitive-information patterns, authorized scope and whitespace were checked; see the task report for results. Application tests were not run because only governance documentation changed.
- Open: [Q-005](OPEN_QUESTIONS.md) retains the original implementation-task question and the unresolved issue grouping strategy; the architecture decision set and other existing questions remain open.

## 2026-11-03 — Governance audit corrections

- Scope: clarify ADR issue eligibility, existing conditional authorization, REQ-012 provenance and the historical Git status discrepancy; no application code or issues were created.
- Changed: `AGENTS.md`, `docs/project-management/GITHUB_ISSUE_REGISTER.md`, `docs/project-memory/REQUIREMENTS.md`, `docs/project-memory/OPEN_QUESTIONS.md` and this session log.
- Clarified: only Accepted ADRs qualify; the complete decision set and issue grouping strategy require user approval before issue creation. REQ-012 originated on 2026-10-30 and was registered on 2026-11-03.
- Git evidence: repository root and working directory are `C:\Codex`, Git directory is `C:\Codex\.git`; current status lists 10 untracked files. The user supplied a historical three-file output, while available session records also contain a ten-file status. The cause of the discrepancy is unresolved; current timestamps, index and ignore checks cannot establish the historical cause.
- Validation: Markdown links and whitespace, requirement IDs, ADR statuses, approval wording, dates and confidential-information patterns were reviewed; `git diff --check` excludes untracked files. See the task report for results and limitations. Application tests were not run for this documentation-only task.
- Open: the historical Git status discrepancy, architecture decisions and issue grouping strategy remain unresolved; see [Q-005](OPEN_QUESTIONS.md).

## 2026-11-03 — Final pre-approval documentation hardening

- Scope: document the owner's approved Core / Extended / Future planning tiers, requirements traceability, governance lifecycle, source limitations and risk management before architecture design.
- Prototype: recorded the team-reported external Colab-to-Drive proof of concept as unreviewed and not repository-integrated or selected as production architecture; no notebook was copied or integrated.
- Changed: `AGENTS.md`, `CONTRIBUTING.md`, `README.md`, `docs/PROJECT_SCOPE.md`, `docs/DATA_SOURCES.md`, `docs/architecture/ARCHITECTURE_OVERVIEW.md`, `docs/architecture/decisions/ADR-000-TEMPLATE.md`, `docs/project-memory/README.md`, `docs/project-memory/PROJECT_CONTEXT.md`, `docs/project-memory/REQUIREMENTS.md`, `docs/project-memory/OPEN_QUESTIONS.md`, `docs/project-memory/SESSION_LOG.md` and `docs/risks/RISK_REGISTER.md`. The issue register already reflected the requested conditional workflow and was not changed.
- Validation: checked Markdown links, whitespace, unique requirement IDs, ADR status consistency, scope tiers, prototype and data limitations, issue authorization, branch policy and credential patterns; see the task report for exact results and limitations. Application tests and EPDK requests were not run for this documentation-only task.
- Open: source access, quotas, rights and historical evidence; external prototype review; architecture; other interactive analytics classification; issue grouping; private reporting channel; and the historical Git status discrepancy. See [open questions](OPEN_QUESTIONS.md).
- No commit, push or GitHub Issue was created.

## 2026-11-05 — Integration commit and remote synchronization on develop

- Scope: commit local governance, project memory, architecture templates and documentation baseline to `develop` and push to remote `origin/develop` per explicit user instruction and REQ-007.
- Baseline: local `develop` with uncommitted working tree modifications and untracked documentation files; remote `origin` empty.
- Branch policy: reaffirmed the two-branch workflow (`main` and `develop`) per REQ-007 and CONTRIBUTING.md following explicit user confirmation.
- Action: committed all modified and untracked documentation files to `develop` and pushed `develop` to `origin`.
- Validation: performed whitespace/diff checks and credential pattern scans prior to push.
- Remote synchronization: following explicit user authorization, pushed `main` (`5197b46`) to `origin/main` to complete remote baseline setup for both branches (`develop` and `main`).

## 2026-11-05 — Phase 0 closure and local MVP prototype implementation

- Scope: configure GitHub branch protections and secret scanning, implement provisional local data loader, validator, analytical metrics module, and Streamlit dashboard prototype; execute synthetic validation tests and startup smoke checks.
- GitHub Configuration: enabled secret scanning and push protection on GitHub; applied branch protection rules to `main` (require PR, block force push/deletion, enforce admins; review requirement deferred as sole collaborator) and `develop` (block force push/deletion, enforce admins, direct collaborator pushes allowed); default branch kept as `develop`.
- Implementation: built `src/data_loader.py`, `src/validator.py`, `src/metrics.py`, `app.py`, `requirements.txt`, and unit tests under `tests/`.
- Validation: 11 pytest unit tests passed; Streamlit headless smoke test succeeded (HTTP 200). No real EPDK data was available in the repository; prototype verified with synthetic fixtures and local upload flow.
- Architecture: Streamlit/pandas/Plotly stack is provisional; no permanent architecture decision has been accepted.
- No commit, push, Issue or PR was created.

## 2026-11-05 — Phase 1 real EPDK data integration and MVP verification

- Scope: integrate local EPDK archive (`epdk_raw_20261030_082729.json` and paired CSVs) located in `Google Colab Kodlar/` and `_local_data/`; configure `.env` file for credentials/endpoints; enhance loader, validator, metrics and Streamlit dashboard; run reference verification and unit tests.
- Security: created `.env` (ignored by `.gitignore`) to isolate EPDK API gateway configurations and paths; added `Google Colab Kodlar/` to `.gitignore` to prevent committing real data archives, notebook outputs, or correlation tokens; confirmed working tree is protected from credential leaks.
- Real Data Integration:
  - Source files inspected: `epdk_raw_20261030_082729.json` (17,087 stations, 49,746 sockets), `istasyonlar_20261030_082729.csv`, `soketler_20261030_082729.csv`, and `attempt_log.jsonl`.
  - Snapshot timestamp verified: `2026-10-30T08:27:29.644664+00:00`.
  - Schema mapping: mapped `sarjIstasyonuNo` -> `station_id`, `soketNo` -> `socket_id`, `sarjAgiIsletmecisiUnvan` -> `operator_name`, `soketTipi` -> `socket_type`, `soketGucu` -> `power_kw` (verified unit: kW).
- Data Quality Findings:
  - 4 licensed stations have empty socket arrays (`soketler: []`) at snapshot time; loader was updated to preserve them as registered stations without generating false socket rows.
  - 1 socket (`SKT/62480`) has conflicting classification (`soketTipi: DC` vs `soketTuru: AC_TYPE2`); flagged as conflicting classification warning in validation report.
  - 100% of socket power values are positive numbers in kW (range: 2 kW to 720 kW, mean: 79.12 kW). Total socket nameplate rating sum: 3,935,849.4 kW.
- Testing: 12 unit tests passed in pytest; Streamlit headless smoke test succeeded (HTTP 200).
- No commit, push, Issue or PR was created.

## 2026-11-05 — Phase 1.1 Complete and verify the existing MVP

- Scope: complete existing real-data MVP fixes without geographic expansion; correct metric labels; verify CSV dataset linkage (`_row_id`); clarify power unit provenance and float precision; expand unit test suite; package review zip.
- Metric label corrections:
  - Replaced "Aktif İstasyon (Soketli)" with "Soketi bulunan istasyon" across validator, tests and UI. Avoids inferring operational status from socket presence.
  - Clarified operator shares as "Soket Sayısı Payı (%)" within the selected snapshot/filter scope; explicitly disclaimed revenue, utilization, or energy-market share.
- CSV dataset linkage:
  - Verified `istasyonlar_*.csv` and `soketler_*.csv` outer join on export-local `_row_id`.
  - Preserved 4 stations without sockets (`socket_id = None`).
  - Implemented graceful handling when socket CSV is absent (displays station counts, sets socket/power metrics to `None`/`Mevcut Değil` without synthetic substitution).
  - Parity verification: raw JSON vs paired CSVs produces 100% exact parity (17,087 stations, 49,746 sockets, 4 socketless stations, 28,111 AC, 21,635 DC, total power sum `3,935,849.42`).
- Power unit analysis:
  - Investigated Swagger schemas, Colab notebooks, and EPDK raw JSON columnNames. Found zero explicit unit definitions for `soketGucu`.
  - Retained original numerical values and documented "kW" as an unverified industry assumption.
  - Preserved internal float precision (total power sum: `3,935,849.42`).
- Verification & Testing:
  - 21 unit tests passing across `tests/test_loader.py`, `tests/test_validator.py`, and `tests/test_metrics.py`.
  - Verified application startup via headless Streamlit probe (`HTTP 200 OK`).
- Review package:
  - Created `C:\Codex\_local_data\mvp_code_review.zip` strictly containing 10 files (`app.py`, `requirements.txt`, `src/` modules, `tests/` modules) with zero data records or credentials.
- Git & Boundaries:
  - Working tree remains uncommitted on `develop`.
  - No commit, push, merge, branches, Issues or PRs were created.

## 2026-11-05 — Phase 1 MVP Defect Fixes, Cloud-Ready Daily Collector, and Dashboard Integration

- Scope: resolve 5 reproduced MVP defects; build an autonomous cloud-ready daily EPDK collector with separate API client, validator, compressed storage, and manifest manager; prepare a GitHub Actions daily collection workflow (`0 6 * * *` UTC = 09:00 Europe/Istanbul); integrate S3 object storage retrieval path into Streamlit dashboard; make paths project-relative; expand test suite to 45 passing tests.
- Phase 1 Defect Fixes:
  - Defect 1 (Power filter default): Default full-range power slider no longer removes socketless stations (17,087 stations preserved in default view); station population is explicitly labeled as "Soket Kriterine Uyan İstasyonlar" when socket-level filter is active versus "Kayıtlı Tüm İstasyonlar" by default.
  - Defect 2 (AC/DC distribution & duplicates): `get_ac_dc_distribution` counts actual sockets only, excluding socketless station placeholders from being categorized as "Bilinmiyor"; duplicate socket records are consistently deduplicated across counts, distributions, and power totals.
  - Defect 3 (Operator selection): Clearing the multiselect when "Tüm Operatörleri Seç" is unchecked now produces an empty result (`0` rows).
  - Defect 4 (Index offset independence): `validate_charging_dataset` uses positional offsets during iteration, eliminating `IndexError` on non-range indexed DataFrames (`[10, 20]`).
  - Defect 5 (Upload failure stale data): Failed file uploads reset `raw_df` to `None` to prevent fallback to previously selected local data; active source is prominently displayed.
- Daily Collector Implementation:
  - `src/collector/api_client.py`: Implemented `EPDKApiClient` reusing verified Colab endpoint and request structure, with bounded exponential backoff retries, explicit timeout, and `Retry-After` parsing.
  - `src/collector/validator.py`: Implemented `CollectorValidator` separating fatal structural failures (empty/malformed response, count below threshold) from non-fatal source warnings.
  - `src/collector/storage.py`: Implemented `LocalStorageAdapter` and `S3StorageAdapter` with gzip compression, SHA-256 verification, individual snapshot metadata (`epdk_meta_*.json`), atomic `latest_manifest.json` updates, and failure logging (`collector_failure_log.jsonl`).
  - `src/collector/collector_service.py`: Orchestrated fetch-validate-compress-store lifecycle with concurrency lock protection against overlapping runs.
  - `src/collector/run_collector.py`: CLI entrypoint gated by `EPDK_COLLECTION_ENABLED` repository/environment variable.
- Provenance Binding:
  - `src/data_loader.py`: Updated to bind metadata directly to snapshot files via content hash (SHA-256), `latest_manifest.json`, individual `epdk_meta_*.json`, and exact filename timestamp pattern matching in `attempt_log.jsonl`.
- Cloud Workflow:
  - Added `.github/workflows/daily_epdk_collector.yml` scheduled at `0 6 * * *` UTC (09:00 Europe/Istanbul), with `workflow_dispatch`, read-only repository permissions, concurrency grouping, 15-minute timeout, and gated execution.
- Testing & Verification:
  - 45 automated unit, regression, execution, and mock integration tests passing in pytest (6.88s).
  - Headless execution test confirmed app startup without crashes.
- Review Archive:
  - Refreshed `_local_data/mvp_code_review.zip` containing 20 authorized reviewable files (source, tests, workflow, dependencies) with 0 credentials and 0 real datasets.
- Git & Boundaries:
  - Working tree remains uncommitted on `develop`.
  - No commit, push, merge, branch, Issue or PR was created.

## 2026-11-05 — Pre-Cloud Activation Hardening and Resolution of 7 Review Findings

- Scope: resolve 7 independently reproduced security, integrity, concurrency, and validation findings prior to cloud activation; expand automated test suite to 59 passing tests; refresh code review package.
- 1. Authoritative Disable Switch:
  - `.github/workflows/daily_epdk_collector.yml`: Gated job execution with `if: vars.EPDK_COLLECTION_ENABLED == 'true'`; removed `--force` input parameter and shell CLI flags; documented concurrency scope and cron timezone constraints.
  - `src/collector/run_collector.py`: Removed `--force` argument and CLI bypass; strictly enforces `is_collection_enabled()`.
  - `requirements.txt`: Declared `boto3>=1.34.0` cleanly without shell redirection operators (`>`).
- 2. Envelope & Completeness Validation:
  - `src/collector/validator.py`: Added HTTP/EPDK envelope checks: rejects responses with `statusCode != 200` or error payload structures; enforces exact match between declared envelope `numRows` and actual station records count; inspects every station and socket entry structurally (rejects malformed/non-dict elements). Preserves valid empty socket lists and AC/DC conflicts as warnings. Manifest remains untouched on validation failure.
- 3. Verify Stored Bytes Before Promotion:
  - `src/collector/collector_service.py`: Implemented read-back verification of stored snapshot bytes (checking both uncompressed SHA-256 content hash and byte length) before updating `latest_manifest.json`; treated manifest update failures as job aborts.
  - `src/data_loader.py`: Standardized hash semantics to uncompressed content bytes across `.json` and `.json.gz`; enforced that matching filename never overrides checksum mismatch; ensured unknown provenance remains unknown.
  - `app.py`: Integrated `verify_snapshot_integrity`; verifies downloaded cloud snapshot bytes against manifest before displaying; stops with an explicit integrity error on hash mismatch.
- 4. Collision Prevention & Concurrency Protection:
  - `src/collector/collector_service.py`: Generates collision-resistant snapshot IDs (`YYYYMMDD_HHMMSS_<hex>`); implemented atomic exclusive lock file (`open(..., 'x')`) with owner token and process cleanup.
  - `src/collector/storage.py`: Implemented create-only writes (`'xb'`, `'x'`) raising `FileExistsError` on existing target; implemented monotonic timestamp protection in `update_latest_manifest` preventing older runs from overwriting newer manifests.
- 5. Conflicting Duplicates Handling:
  - `src/metrics.py`: Separated exact duplicate rows from conflicting socket records; completely eliminated arbitrary `keep="first"` row-order dependence; implemented `detect_socket_conflicts` to identify multi-operator, multi-power, and multi-type socket conflicts; excluded unresolved values from affected aggregates with clear exclusion counts; implemented `_drop_duplicates_safe` to safely handle DataFrame deduplication in the presence of unhashable validation error lists.
- 6. Actual Application Execution & Test Suite:
  - `src/dashboard_controller.py`: Extracted core dashboard dataset filtering, verification, and file upload handlers for headless testability.
  - `tests/test_app_execution.py`: Verified app execution via headless Streamlit probe and comprehensive controller tests (synthetic fixture metrics, empty operator selection, failed upload state reset, cloud integrity-error abort).
  - Test suite expanded to 59 automated tests passing in pytest (5.90s).
- 7. Review Archive & Clean Boundaries:
  - Refreshed `_local_data/mvp_code_review.zip` strictly containing 21 clean source, test, dependency, and workflow files (0 secrets, 0 data records).
  - Git working tree remains uncommitted on `develop`; no staging, commit, push, merge, branches, Issues or PRs created.
  - No live EPDK requests or external cloud storage operations were executed.

## 2026-11-05 — API Envelope Completeness and S3 Atomic Conditional Writes Hardening

- Scope: resolve remaining API-envelope validation gaps and implement race-free atomic S3 storage operations; expand test suite to 70 passing tests; refresh review package.
- 1. Complete API Envelope Validation:
  - `src/collector/validator.py`: Rejected explicit failure indicators (`isSuccess=False`, `success=False`, `hasError=True`); rejected nonempty error fields (`error`, `errors`, `errorMessage`, `exception`); selected status code by field presence so `statusCode=0` is strictly evaluated and rejected; strictly validated declared row counts (`numRows`), supporting exact integer strings while explicitly rejecting malformed counts (`invalid`, negative, booleans) and count mismatches; preserved empty socket lists and AC/DC conflicts as non-fatal warnings.
  - Verified that envelope rejection leaves previous storage manifest completely intact and unchanged.
- 2. Atomic S3 Writes & Error Classification:
  - `src/collector/storage.py`: Eliminated `head_object` / unconditional `put_object` race conditions; snapshot and metadata creation enforce `IfNoneMatch="*"`; initial manifest creation enforces `IfNoneMatch="*"`; existing manifest updates use optimistic concurrency with `IfMatch=<current_etag>`; on 412 PreconditionFailed, bounded reread and timestamp re-evaluation is performed with zero unconditional overwrite fallback; monotonic timestamp comparison preserves the newer manifest; only genuine 404/NoSuchKey returns not-found; permission errors (403), timeouts/server errors (500), and malformed JSON are classified and propagated.
  - `requirements.txt`: Declared `boto3>=1.35.0` supporting S3 conditional PutObject parameters.
- 3. Stateful Concurrency Tests:
  - `tests/test_collector.py`: Built `StatefulFakeS3Client` enforcing S3 conditional headers and ETags; added 5 stateful race and error tests (snapshot key collision, first manifest race, newer manifest interleaving, read error propagation, and verification of zero unconditional fallback).
  - Total test suite expanded to 70 tests passing in pytest (5.52s).
- 4. Boundaries & Package:
  - Refreshed `_local_data/mvp_code_review.zip` (21 authorized files, 0 data, 0 secrets).
  - Working tree remains uncommitted on `develop`. No staging, commit, push, merge, branch, Issue or PR was created. S3 behavior verified via stateful fakes locally.

## 2026-11-24 — Automatic Data Acquisition Integration and Live EPDK Snapshot Verification

- Scope: transform dashboard from manual file/archive selector into an automatic EPDK data acquisition system; bridge collector service with Streamlit via transparent session-cached auto-collection; execute authorized live EPDK API request; verify metrics and data integrity with live dataset; package refreshed review zip.
- 1. Automatic Acquisition & App Simplification:
  - `src/auto_collector.py`: Created module managing transparent snapshot acquisition, freshness checking (24h threshold), timestamp parsing (ISO/UTC), formatting in `Europe/Istanbul` (+03:00), fallback to last successful snapshot on connection failure, and session-state friendly loading.
  - `app.py`: Removed default 3-mode radio selector and manual file upload from primary view; default flow opens directly and checks for recent snapshot or runs automatic collection; dynamic sidebar filter changes reuse cached session state without triggering re-fetch; added "🔄 Şimdi Güncelle" button for manual re-collection; relegated file upload, local archive selection, and synthetic fixtures behind an explicit "🛠️ Geliştirici Modu" toggle.
- 2. Authorized Live Collection Execution:
  - Executed live authorized EPDK API request against `https://apigateway.epdk.gov.tr/sarjIstasyonlari`.
  - Live result: snapshot `20261124_112635_9d0f9e` collected and persisted to `_local_data/epdk_raw_20261124_112635_9d0f9e.json.gz`.
  - Live counts: 17,259 registered stations, 50,587 sockets (100% with sockets, 0 socketless in current live snapshot), 1 socket AC/DC classification warning preserved.
  - Read-back verification passed (SHA-256: `ba96926f560976dbe0c6129c3bc4313f5c01d9b98b319e1dbcfb5bd50486d257`, raw size: 16,239,198 bytes, compressed size: 1,399,421 bytes).
  - Manifest promoted atomically to `_local_data/latest_manifest.json`.
- 3. Testing & Verification:
  - Added `tests/test_auto_collector.py` covering timestamp parsing, Istanbul timezone formatting, freshness thresholds, and fallback on failure.
  - Total test suite expanded to 75 automated tests passing in pytest (7.61s).
  - Verified live dataset metrics: 17,259 stations, 50,587 sockets, 2.93 sockets/station, 4,046,102.62 kW total nameplate socket power, 28,474 AC sockets, 22,113 DC sockets, 174 licensed operators.
- 4. Boundaries & Package:
  - Refreshed `_local_data/mvp_code_review.zip` (23 authorized clean files, 0 credentials, 0 real data records).
  - Git working tree remains uncommitted on `develop`; no staging, commit, push, merge, branches, Issues or PRs created. Cloud schedule remains unactivated pending user direction.

## 2026-11-24 — Phase 1.2.2 Performance Vectorization, Strict AC/DC Reconciliation, and UI Refinements

- Scope: resolve main thread CPU bottleneck; replace iterative loops with vectorization; implement deterministic same-row AC/DC conflict classification; enforce strict reconciliation equation; update terminology and unverified power labels; cache validated data per snapshot; expand regression tests to 78 passing tests; refresh code review package.
- 1. Performance Vectorization & Caching:
  - `src/validator.py`: Completely vectorized `validate_charging_dataset`; replaced `iterrows()` with vectorized Series masks and numpy `flatnonzero` for error formatting. Execution time dropped from 5.62s to 0.38s (15x speedup).
  - `src/metrics.py`: Vectorized `get_ac_dc_distribution`; eliminated per-socket Python loop over 50,587 groups, dropping duration from 17.53s to 0.34s (50x speedup).
  - `app.py`: Implemented session-state caching for `validated_df` and `summary` bound to snapshot ID / content hash + `VALIDATION_VERSION` (`v1.2.2`). Warm filter interactions execute in 0.008s (3,400x speedup). Total cold start reduced from ~28s to 3.11s.
- 2. AC/DC Conflict Classification & Reconciliation:
  - Centralized single-row conflict detection (`soketTipi=DC` vs `soketTuru=AC_TYPE2`) into `socket_type_normalized = "Çelişkili"`.
  - Reconciled category counts: Total Sockets (50,587) = AC (28,474) + DC (22,112) + Çelişkili (1) + Bilinmeyen (0).
  - Preserved valid power (22.0) of type-conflicting socket in overall sum while isolating it in the "Çelişkili" category in AC/DC power charts.
- 3. Terminology & Power Standardization:
  - Corrected subtitle to "Kayıtlı Şarj Soketleri" (removed "Aktif Şarj Uçları").
  - Formatted power card label as "Toplam Soket Güç Değeri" with footnote explicitly stating source unit is unverified (industry assumption: kW) and no physical MW conversions are performed.
- 4. Verification & Testing:
  - Added regression tests in `test_metrics.py`, `test_validator.py`, and `test_app_regression.py`.
  - Test suite expanded to 78 passing tests (`pytest -q -p no:cacheprovider` -> 78 passed in 8.92s).
  - `git diff --check` clean. Working tree remains uncommitted on `develop`. Review archive refreshed (23 files).


## 2026-11-25 — Dated archive and repository-served dashboard

- Scope: establish a shared dated observation series and remove the dashboard's live call on cold start. Two decisions were proposed, approved by the project owner and implemented on `develop`.
- Problem: collected snapshots remained in `_local_data/`, which `.gitignore` excludes, so no shared dated history accumulated and [REQ-013](REQUIREMENTS.md) could not be satisfied. The gap is not recoverable retrospectively.
- Decisions: [ADR-001](../architecture/decisions/ADR-001-dated-archive-in-repository.md) records the dated archive and scheduled collection; [ADR-002](../architecture/decisions/ADR-002-dashboard-reads-repository-snapshot.md) records serving the dashboard from the committed snapshot. Both are Accepted.
- Added: `src/archive/__init__.py`, `src/archive/daily_archive.py`, `src/archive/repo_snapshot.py`, `tests/test_daily_archive.py`, `tests/test_repo_snapshot.py`, `.github/workflows/daily-archive.yml`, and the committed directories `data/archive/` and `data/current/`.
- Changed: `src/auto_collector.py` gained a repository-snapshot step and a shared fallback helper; `app.py` gained a source label for it. The collector, the storage adapters and the dated archive were not modified.
- Checks: the full test suite passed, including 18 new tests. The scheduled workflow ran successfully and committed the first archive record, confirming that GitHub runners can reach the endpoint; the fallback in ADR-001 was not required. With `_local_data/` removed, the dashboard served the repository snapshot without a live request and reported 17,265 stations, 50,607 sockets and 4,049,167.62 kW, matching a live collection.
- Measured: daily archive file 62.6 KB; `stations_dim.csv` 3.6 MB; `sockets_latest.csv` 6.58 MB.
- Open: the dated series begins on 2026-11-25 and establishes no earlier history. The daily delta of `data/current/sockets_latest.csv` is not yet observed and should be re-measured after two weeks. The risks recorded in ADR-001 and ADR-002 are not yet reflected in the [risk register](../risks/RISK_REGISTER.md). Analysis work has not started.

## 2026-11-29 — Archive and read-only dashboard hardening (prepared locally)

- User-approved scope: retain the existing GitHub/CSV system and implement the discussed report findings; no new database or storage service. Base: `develop`, commit `971cd4ba435e3eb426947f75804d479e5691800a`.
- Retrieved an exact source snapshot through the GitHub connector after direct Git clone failed with HTTP 503; source blob hashes and the original commit/tree identities were verified. Tracked data and raw backups were not downloaded, changed or deleted. No new commit, branch, GitHub setting, issue, deployment or live EPDK request was created.
- Archive changes: derive the day from timezone-aware collection time; reject future/backdated observations, raw checksum mismatch, ambiguous ownership/attributes and suspicious station-count drops. Protect same-day observations unless an explicit revision is requested. Stage outputs and restore the previous bundle on ordinary publication failures; this is not a crash-atomic filesystem transaction.
- History changes: preserve operator attribution in each new daily station fact and store daily exact observed power-level counts by operator/type. Reconcile AC/DC/conflicting/unknown socket counts; preserve missing and excluded-power indicators. Existing historical files are not rewritten or assigned invented old attributes.
- Integrity: separate derived CSV checksums from the raw source hash. New daily manifests verify compressed facts/power files. Legacy files remain readable with explicit limits; an old raw checksum is not treated as a CSV checksum.
- Dashboard: read stored data by default, including stale observations; do not enable collection gates. Authorized local collection requires the documented opt-in. Added historical date comparison and missing-day trend handling. Reload, filters and repository-file cache invalidation were exercised by Streamlit AppTest with zero API-client constructions.
- Workflow: retain the existing 08:40 UTC / 11:40 Turkey target and concurrency; skip collection when the day is already complete and verified. README and `docs/ARCHIVE_FORMAT.md` explain operation, legacy gaps and recovery.
- Validation: Python 3.12; Pandas 3.1.1, NumPy 2.5.5, pytest 9.2.0, Streamlit 1.67.0, Plotly 7.2.0, requests 2.34.2 and boto3 1.44.13. Full suite: `122 passed, 1 skipped in 6.93s`, exit 0. The skipped test requires a specific local real snapshot that was deliberately not downloaded. Compilation and `git diff --check` passed. The read-only `--check-today` CLI returned `false`, exit 0, in the source-only checkout. No live Actions run or browser pixel review was performed.
- Remaining limits: new historical fields begin with the next successful new-format collection; existing missing operator/power history cannot be recovered from totals. The 10% drop guard is configurable policy, not a completeness guarantee. Long-term repository size, source-sharing rights and old raw backups still require separate review. This Linux/Python 3.12 test is not a GitHub/Python 3.11 execution.
- Governance: prior log wording and ADR files were preserved. In the retrieved source ADR-002 still says Proposed, while the prior session log says Accepted; no acceptance status was invented or changed. Publishing these prepared changes requires the project's explicit GitHub approval.
- Publication authorization: the project owner explicitly approved publishing this prepared package to `develop` on 2026-11-29. Check the remote head before publication, preserve concurrent work, and leave `main`, account settings and existing data unchanged. The published commit is identified by Git history rather than an invented pre-publication SHA.
- Publication attempt: the remote head was still the verified base. GitHub's connected integration rejected tree creation with HTTP 403 (`Resource not accessible by integration`); no commit or ref update was performed. The fallback browser was signed out. The reviewed patch is therefore handed off for application, validation and the already-authorized `develop` push through Antigravity's existing Git access; no protection or account-permission change is requested.

## 2026-11-29 — Province derivation, retained source fields and decision approvals

- Scope: close the remaining data gaps before analysis work begins. Two new decisions were proposed and accepted, and the approval status of two outstanding decisions was recorded. Base: `develop` at `593798f`.
- Problem: the payload carries no province, so every regional capability under REQ-002 was blocked. Separately, the dimension retained six of the fifteen published station fields and discarded the rest, including `hizmetSekli`. Because raw snapshots are not kept (ADR-001), a field not retained has no recoverable history.
- Decisions: [ADR-003](../architecture/decisions/ADR-003-derive-province-in-the-archive.md) derives province in the archive; [ADR-004](../architecture/decisions/ADR-004-retain-additional-source-fields.md) retains five further source fields. Both Accepted on 2026-11-29. [ADR-002](../architecture/decisions/ADR-002-dashboard-reads-repository-snapshot.md) was recorded as Accepted on 2026-11-29; its implementation was published on 2026-11-25, and the gap is recorded in that ADR's history rather than resolved by backdating. The [ADR-001](../architecture/decisions/ADR-001-dated-archive-in-repository.md) header was repaired: it carried a malformed duplicate approval line and a stale Pending line.
- Added: `src/archive/geography.py`, `tests/test_geography.py`, `tests/test_station_attributes.py`, and a one-off `--backfill-province` command.
- Changed: `DIM_COLUMNS` gains `province`, `province_source`, `service_type`, `brand`, `is_green_station`, `distribution_company_license_no` and `distribution_company`; `src/data_loader.py` gains the matching aliases. The collector, the validator, the daily facts and `data/current/` are unchanged.
- Province results on the 2026-11-29 dimension of 17,288 stations: 17,277 resolved from the address, 11 from the nearest resolved station, none unresolved. All 81 provinces are represented; the furthest neighbour-derived station is 3.94 km from its reference. Matching folds Turkish dotted and undotted letters, so `KAYSERI` resolves to `KAYSERİ`. A build stops when the address method fails for both more than 5% of stations and at least 50 of them.
- Retained field distribution observed in the 2026-11-25 payload: `hizmetSekli` HALKA_AÇIK 13,298 and ÖZEL 3,967; `yesilSarjIstasyonuMu` EVET 8,321 and HAYIR 8,944. `dagitimSirketiOlumluGorusBelgeNumarasi` is deliberately not retained.
- Checks: full suite `141 passed, 1 skipped`. The backfill reported 17,288 rows with no unresolved province and left every pre-existing value, including `first_seen` and `last_seen`, unchanged.
- Open: district remains underivable without a documented official list; population and vehicle data require an external source decision; the risks recorded in ADR-001 through ADR-004 are still not reflected in the [risk register](../risks/RISK_REGISTER.md); the five retained fields hold values only from the next successful collection onward, and the ten stations already delisted will never carry them; `brand` capitalisation is inconsistent in the source and must be normalised by any consumer that groups on it; the repository has no `.gitattributes`, so commits raise CRLF warnings.
- Note: published figures still combine publicly accessible and private stations. Separating them is analysis work and has not been done.

## 2026-12-08 — Archive review and correction of a committed raw snapshot

- Scope: review the state of the repository after eight days of unattended operation, and correct a privacy deviation found during that review. No analysis work was undertaken.
- Archive: the scheduled job has run unattended since 2026-11-25 and the series now covers thirteen days. Stations moved from 17,265 to 17,326, installed power from 4,049,167.62 kW to 4,083,501.62 kW, and 17,393 distinct stations have been observed in total, of which 67 have left the register. Province is populated for every row; `service_type` reports 13,365 publicly accessible and 4,018 private stations, with ten rows empty as recorded in ADR-004.
- Deviation found: `_local_data_yedek/` had been committed in `c6d2b4f` on 2026-11-25, carrying that day's raw payload and therefore the `sarjIstasyonuIsletmecisi` field that ADR-001 excludes from version control. The field was populated for all 17,265 records with 995 distinct values, of which roughly 110, covering 137 stations, follow the shape of a natural person's name. The repository is public. The cause was a temporary rename of the local data directory during the 2026-11-25 verification: the ignore rule matched only `_local_data/`.
- Corrected: the directory was removed from the current revision in `5084e25` and the ignore rule widened to `_local_data*`. With the project owner's approval the history was not rewritten; the reasoning is recorded in ADR-001's history.
- Open: 2026-12-07 has no archived observation and the cause has not been established; the run should be inspected in the Actions history. The 2026-12-08 observation records 23 fewer stations than 2026-12-06 while installed power rose, which is consistent with delistings alongside higher-powered additions but has not been verified. Everything else carried from 2026-11-29 remains open: district, population and vehicle data, the risk register, and the absent `.gitattributes`.
- Note: no analysis work has been done since 2026-11-29. The dashboard still combines publicly accessible and private stations, and no provincial view exists.

## 2026-12-07 — S01-02 Phase A: Safe sync, static GeoJSON, Market Overview & Interactive Türkiye Map

- Sync: backed up local uncommitted S01-01/S01-01A files (`%LOCALAPPDATA%/Temp/capstone_local_backup_20261207_233334` + `git stash` `s01-01a-local-work`) and fast-forwarded `develop` cleanly to `origin/develop` (`0f93781`), preserving ADR-001 through ADR-004, `src/archive/geography.py`, `src/archive/history.py`, collector, workflows, and committed archive/current files untouched.
- Static GeoJSON: added [tr_provinces_81.geojson](../../data/reference/tr_provinces_81.geojson) from `alpers/Turkey-Maps-GeoJSON` (`tr-cities.json`, commit `8bbe6554c83c45dbe3605b470d0948f499478dbc`, `Apache-2.0`, SHA-256 `8fe1cf3fbac8fab8a5fe7ebfc588dd01d62802ca994bf959f715c991a8382e11`) strictly for offline boundary rendering (81 unique features `'01'..'81'`), with provenance recorded in [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).
- Analytics & Views: restored vectorized deduplication optimizations in [src/metrics.py](../../src/metrics.py) (`compute_kpis` extended with `stations_with_sockets`, `dc_share_pct`, `avg_valid_power_kw`); created [src/regional_analytics.py](../../src/regional_analytics.py) consuming stored `province`, `province_source`, coordinates, and ADR-004 attributes from `data/archive/stations_dim.csv` with explicit 81-province national reconciliation; created offline Plotly builders in [src/map_views.py](../../src/map_views.py); redesigned [app.py](../../app.py) with light navy/teal styling, `st.segmented_control` lazy 4-page navigation (`📊 Piyasa Özeti`, `🗺️ Türkiye Haritası`, `📅 Geçmiş Karşılaştırması`, `📋 Veri Kalitesi ve Tablo`), 12-metric Market Overview with historical `%` deltas and 6 charts, and 11-metric Türkiye choropleth + unique station location / `0.20°` grid density map.
- Checks: updated [tests/test_readonly_dashboard.py](../../tests/test_readonly_dashboard.py) for `segmented_control` navigation; added [tests/test_map_and_overview.py](../../tests/test_map_and_overview.py); real `2026-12-06` snapshot `AppTest` verified all 4 pages with `0` exceptions (`17.349` stations, `50.887` sockets reconciled across `81` provinces, overview cold `4.046s` / warm `0.469s`, maps `0.210s–0.508s`); full offline pytest suite `145 passed, 1 skipped in 23.18s`.
- Open: Phase B and Phase C intentionally not started; browser-level visual inspection on `http://localhost:8501` pending manual user verification; changes left uncommitted in working tree pending review.

## 2026-12-08 — S01-02A: Dashboard UI polish, developer-element isolation, and repository data verification

- Polish & UX: refined [app.py](../../app.py) and [src/map_views.py](../../src/map_views.py) into a clean enterprise presentation layout: navy gradient hero header, crisp status strip with friendly Turkish freshness badges (`Güncel` / `Son Doğrulanmış Kayıt`), duplicate upper KPI strip removed, `3x2` uniform-height native styled `st.metric` KPI grid (`min-height: 118px`, tabular numerals, filtered share vs. unfiltered daily delta), `st.container(border=True)` chart cards with unified navy/teal Plotly styling and Turkish `separators=",."`, and Turkish-labeled table headers in `📋 Veri Kalitesi ve Tablo`.
- Developer Isolation: moved `🛠️ Geliştirici Modu` to a collapsed expander at the bottom of the sidebar via `st.sidebar.container()`, kept `CSV SHA-256`, `snapshot_id`, raw UTC timestamps, `ADR-001/003` details, province derivation split (`17.338` address / `11` nearest), and regional-national reconciliation inside a collapsed footer expander (`🔧 Teknik Ayrıntılar ve Veri Provenansı`), and gated map reconciliation banners behind developer toggle.
- Data Verification (`2026-12-06` snapshot): verified `manifest.json` (`2026-12-06T17:27:12.915610+00:00` -> `06.12.2026 20:27:12`, SHA-256 verified, `17.349` stations, `50.887` sockets) matches raw `sockets_latest.csv`, `daily_totals.csv`, all Market Overview KPIs (`17.349` stations, `50.887` sockets, `28.600` AC / `22.286` DC + `1` conflicting, `173` operators, `4.081.239,6 kW*`), chart totals, 81-province reconciliation (`0` unassigned), and `DC` filtered recalculations (`8.542` stations / `%49,2`, `22.286` sockets / `%43,8`, `3.535.654,0 kW*`).
- Checks: post-edit `AppTest` verified all 4 pages and `DC` filter cleanly (`cold=4.392s`); focused pytest suite (`tests/test_readonly_dashboard.py`, `tests/test_map_and_overview.py`, `tests/test_app_execution.py`) passed `18 passed in 11.64s` with `0` warnings.
- Open: Phase B not started; live browser visual review on `http://localhost:8501` pending user confirmation; changes left uncommitted in working tree.

## 2026-12-08 — S01-02B: Product-style layout refinement, aggressive sidebar simplification, and admin isolation

- Sidebar Simplification: removed visible `Veri Durumu`, `Veriyi Yeniden Yükle`, stale alert banners, and extra dividers from the main sidebar; kept only minimal user filters (`Analiz Filtreleri` + compact `Seçili kapsam` summary pill) and consolidated reload + developer mode + technical provenance (`snapshot_id`, `SHA-256`, `ADR-001/003`, GeoJSON, regional reconciliation) inside collapsed expanders at the bottom of the sidebar (`⚙️ Geliştirici ve Veri Yönetimi`, `Teknik Provenans ve Tanılama`).
- Product-Style Main Layout: replaced stacked dark header + status strip + dual technical footer expanders in [app.py](../../app.py) with a clean editorial white `.masthead` header bar with integrated status pill, streamlined Streamlit chrome (`header`, `#MainMenu`, `footer`), clean 3x2 top-accented executive KPI cards (`min-height: 114px`, crisp hierarchy), section eyebrow dividers (`Ağ Yapısı ve Coğrafi Dağılım`, `Operatör Rekabet Görünümü`, `Bölgesel Yoğunluk ve Tarihsel Eğilim`), and a single clean editorial footer + collapsed methodology expander.
- Checks: post-edit `AppTest` verified the `2026-12-06` snapshot (`6` clean Overview KPIs: `17.349` stations, `50.887` sockets, `28.600 / 22.286` AC/DC, `173` operators, `4.081.239,6 kW*`; `DC` filter exact; all 4 pages `0` exceptions, `cold=4.156s`); focused pytest suite passed `18 passed in 11.61s`.
- Open: Phase B not started; live browser visual check on `http://localhost:8501` pending manual confirmation; changes remain uncommitted.

## 2026-12-08 — S01-02C: Complete enterprise UI redesign (presentation layer only)

- Theme & Tokens: added [.streamlit/config.toml](../../.streamlit/config.toml) (`primaryColor="#087E89"`, `backgroundColor="#F1F5F8"`, `secondaryBackgroundColor="#FFFFFF"`, `textColor="#102B3A"`) and [src/ui_theme.py](../../src/ui_theme.py) encoding the exact CSS tokens (`#102B3A`, `#087E89`, `#31B5A5`, `#F1F5F8`, `#FFFFFF`, `#64748B`, `#E2E8F0`, `#F59E0B`, `#DC2626`), unified Plotly white theme (`PLOTLY_CONFIG`, `apply_plotly_theme`), and AC/DC palette (`AC #087E89`, `DC #31B5A5`, `Conflicting #F59E0B`, `Unknown #94A3B8`).
- Navigation, Header & Main Flow: transformed left sidebar in [app.py](../../app.py) into a compact dark-navy (`#102B3A`, ~232 px) navigation panel (`EV Intelligence`, `Genel Bakış`, `Türkiye Haritası`, `Tarihsel Analiz`, `Veri Kalitesi`) with `#087E89` active pills and no filters/admin controls; added compact white top header (~54 px) with unobtrusive stale indicator (`Veri güncel değil · 06.12.2026 20:27:12`), moved global filters into a horizontal main-area toolbar with reset action (hidden on `Tarihsel Analiz`), arranged Overview as 3x2 clean KPI cards -> 60:40 choropleth & AC/DC distribution -> 1:1 operator rankings -> 1:1 provincial & historical charts; updated [src/map_views.py](../../src/map_views.py) to use sequential teal scales and a neutral `#E2E8F0` layer separating missing/unobserved provinces from actual zero values.
- Technical UI Removal: removed all developer controls, reload button, file uploaders, synthetic data, `SHA-256`, `snapshot_id`, `ADR-*` notes, provenance/methodology expanders, and `Son Doğrulanmış Kayıt` badges from normal mode; gated internal developer tools behind `DASHBOARD_DEVELOPER_MODE=false` (not instantiated in normal mode).
- Checks: updated [tests/test_readonly_dashboard.py](../../tests/test_readonly_dashboard.py) covering normal-mode hiding + developer-mode reload + snapshot invalidation + filter/reset + navigation; focused pytest passed `18 passed in 13.95s`; real `2026-12-06` `AppTest` verified all 4 views, stale header accuracy, filter reset, and KPI parity (`17.349` stations, `50.887` sockets, `cold=4.519s`).
- Open: visual review at desktop (`1920x1080`, `1440x900`, `1366x768`) and narrower viewports in a live browser on `http://localhost:8501` pending manual user review; Phase B not started; changes remain uncommitted.

## 2026-12-08 — S01-02D: Final layout, whitespace, navigation, and KPI arrow refinements

- Layout & Spacing: removed the redundant white top header card in [app.py](../../app.py) and aligned the observation date / stale indicator inline to the right of the concise `27 px` title (`Türkiye Şarj Piyasası`); tightened top (`20 px`) and horizontal (`28 px`) padding, vertical block gaps (`0.6rem`), KPI internal padding (`12px 16px`), and sidebar top spacing in [src/ui_theme.py](../../src/ui_theme.py); hid `[data-testid="stAppDeployButton"]` and `[data-testid="stToolbarActions"]`.
- Navigation, Filters & KPIs: hid React Aria `stRadioOption` radio circles cleanly while retaining keyboard navigation, added monochrome SVG mask icons via CSS, shortened the filter reset button label to `Sıfırla` (`0.75` col alignment), and set `delta_arrow="off"` on all descriptive/zero-change KPI subtitles (`proto.direction == 2`) so directional arrows render only on actual positive/negative deltas.
- Checks: updated [tests/test_readonly_dashboard.py](../../tests/test_readonly_dashboard.py) for `"Sıfırla"`; focused pytest passed `8 passed in 8.09s`; real `2026-12-06` `AppTest` smoke check verified zero redundant header, clean metric arrow state (`direction == 2` across all 6 KPIs), filter reset, and all 4 views (`cold=4.245s`).
- Open: visual verification at `1366x768`+ in user's browser on `http://localhost:8501` pending; Phase B not started; changes uncommitted.

## 2026-12-08 — S01-03: Overview cleanup & Regional / Operator / Competition / Power Intelligence expansion

- Overview Cleanup (Part A): removed the visible top-right observation timestamp, freshness warning, and top horizontal filter toolbar from `Genel Bakış` in [app.py](../../app.py), keeping only `<h1 class="page-title">Türkiye Şarj Piyasası</h1>` above the 3x2 KPI grid and 60:40 map/chart showcase while preserving backend freshness computation (`Veri Kalitesi` status card) and moving Overview scope filters into a collapsed lower `Kapsam Filtreleri` expander.
- New Analytics Modules & Pages (Part B): created [src/market_intelligence.py](../../src/market_intelligence.py) and added 4 new functional pages (`Bölgesel Analiz`, `Operatör Analizi`, `Rekabet Analizi`, `Güç ve Teknoloji`) alongside matching monochrome CSS icons in [src/ui_theme.py](../../src/ui_theme.py):
  - `Bölgesel Analiz`: 81-province summary table, multi-metric top-15 ranking, multi-province AC/DC comparison, and single-province profile + top-10 operator breakdown (`İstanbul`: `4.539` stations, `16.635` sockets, `140` operators, `#1 / 81`).
  - `Operatör Analizi`: operator selector with national infrastructure shares (`%11,13` leader socket share), provincial footprint (`79 / 81`), AC/DC & rated power KPIs, 81-province choropleth footprint, top-10 provinces bar, and side-by-side multi-operator comparison.
  - `Rekabet Analizi`: switchable socket/station/power basis HHI (`349,2`), CR4 (`%30,22`), CR8 (`%44,15`), effective competitors, top-20 Pareto concentration chart, and per-province HHI/CR4 breakdown.
  - `Güç ve Teknoloji`: observed kW* tier segmentation (`4.081.239,6 kW*`, avg `80,2 kW*`, `21.783` fast `>= 50 kW*`), station power density (`235,2 kW*`/station, `7.642` stations `>= 150 kW*`), and top-20 discrete kW* values without fabricated bins.
- Checks: added [tests/test_market_intelligence.py](../../tests/test_market_intelligence.py) and updated [tests/test_readonly_dashboard.py](../../tests/test_readonly_dashboard.py); focused pytest passed `15 passed in 10.51s`; real `2026-12-06` `AppTest` verified all 8 pages (`cold=4.221s`, sub-second page switches `0.17s–0.72s`, `0` exceptions).
- Open: live browser inspection of the 8-page S01-03 layout on `http://localhost:8501` pending manual review; changes remain uncommitted.

## 2026-12-08 — S01-04: Advanced EV charging infrastructure intelligence (Station attributes, connector tech, historical market/operator trends, and metric correctness)

- Station Attributes Intelligence: updated [src/regional_analytics.py](../../src/regional_analytics.py) to include `distribution_company_license_no` in the station dimension join and created [src/station_attributes.py](../../src/station_attributes.py) restricting metrics strictly to temporally compatible observed stations (`17.349` stations / `50.887` sockets, excluding `27` delisted dimension rows). Added integrated page **`İstasyon Özellikleri`** in [app.py](../../app.py) with 4 dimensions:
  - Public/Private (`service_type`): `13.340` Halka Açık (`%76,9`, `37.403` sockets) + `4.009` Özel (`%23,1`, `13.484` sockets) + `0` Bilinmiyor (`= 17.349`).
  - Green Charging (`is_green_station`): `8.352` source-reported green (`%48,1`) + `8.997` non-green + `0` unknown, 81-province choropleth map, and operator breakdown with explicit source-reported disclaimer.
  - Brand Intelligence (`brand`): conservative Turkish case-fold + whitespace normalization (`177` raw -> `175` canonical brands, merging `Ecojet`/`ecojet` & `Greenwatt`/`GREENWATT` without merging unrelated brands or claiming hardware manufacturer identity).
  - Electricity Distribution Companies: `96` licensed/named distribution companies keyed primarily by valid `distribution_company_license_no` (leader: `15,6%` station share, `519.841,8 kW*`), with grid capacity caveats.
- Technology & Metric Correctness Refinements: extended [src/market_intelligence.py](../../src/market_intelligence.py) with `compute_connector_subtype_analytics` (`AC_TYPE2`: `28.601`, `DC_CCS`: `22.223`, `DC_CHADEMO`: `63`, operator/province tech mixes), restricted `fast_dc_sockets_ge50` (`21.782`) and `ultra_fast_sockets_ge150` (`11.336`) strictly to `DC` classification + kW threshold (excluding high-power AC and conflicting sockets), keyed `compute_operator_summary` primarily by `operator_license_no`, disclosed excluded/unidentified sockets in `Rekabet Analizi`, and updated HHI band labels to descriptive threshold conventions.
- Historical Market Development: created [src/historical_analytics.py](../../src/historical_analytics.py) and extended `Tarihsel Analiz` with selectable date range, daily (`+0` sockets `12-05 -> 12-06`) & weekly (`+245` sockets `11-29 -> 12-06`) horizons, transparent insufficient-coverage states for Monthly (`<30d`) and YoY (`<365d`), operator market-share/growth/rank evolution strictly on operator-capable days (`2026-11-29 .. 2026-12-06`, never backfilling legacy `2026-11-25..28`), and `ADR-003` static geographic province historical comparison.
- Checks: added [tests/test_s01_04_analytics.py](../../tests/test_s01_04_analytics.py); focused pytest passed `18 passed in 12.17s` (`0` warnings); post-edit `AppTest` verified all 9 pages cleanly on the `2026-12-06` snapshot.
- Open: visual review of the 9-page dashboard on `http://localhost:8501` pending; historical monthly/YoY growth requires `>=30`/`>=365` days of archive accumulation; Phase B commercial optimization not started; changes remain uncommitted.

## 2026-12-12 — Integrate the reviewed `irem` dashboard with current `develop`

- Authorization: after reviewing `develop`, `irem` and `feature/car-animation`, the project owner approved integrating the `irem` dashboard with current `develop`. The car animation remains separate; no other branch, collector run, hosting deployment or settings change is included.
- Bases: `develop` at `2531a3b167cf9af59ad82fb6e061ff3d6a6fc396`, `irem` at `3e3fbca699b4f133fd14577b22f52245e5a7401b`. A fresh isolated checkout was used. The merge applied without conflicts; the archive/current data, collector, archive schema and scheduled workflow match the `develop` base byte for byte. Existing branch histories and authorship are retained.
- Integrated behavior: all nine market-intelligence pages, the offline Türkiye map and boundary provenance, station attributes, operator/competition/power analytics, historical views, and data-quality reporting. README now describes the integrated product; requirements use tested Streamlit 1.68.0 as the minimum integration baseline instead of allowing older unsupported UI APIs.
- Integration correction: when the previous calendar day has no observation, the daily change card now reports insufficient coverage instead of presenting a multi-day difference as daily growth. Added regression coverage for a gap and the next consecutive observation; no archived value was changed or imputed.
- Validation: Python 3.12.16, pandas 3.1.2, Streamlit 1.68.0, Plotly 7.2.0. Compilation and whitespace checks passed. Full offline suite: `152 passed, 1 skipped in 9.31s`; the skipped test requires an absent local raw snapshot. All nine pages and twelve station-attribute/history/map/competition subviews completed Streamlit AppTest without exceptions or error elements, with requests and EPDK client construction blocked.
- Real stored observation: `20261212_015427_ebb77d`, 17,375 stations and 51,008 sockets; regional and attribute totals reconcile. Historical range has 16 observations across 18 calendar days, with December 7 and 9 absent. First-to-last observed change is +110 stations and +401 sockets; these are register observations, not verified physical openings/closures.
- Limits: AppTest validates execution and component state, not browser pixels; desktop/mobile visual review remains separate. This run used Linux/Python 3.12, not Windows/Python 3.11. Source power units remain unverified (`kW*`); static dimension attributes do not establish historical attribute changes. The existing animation branch and `main` are unchanged. The approved integration is prepared for a normal fast-forward push to `develop`; the final publication outcome and commit identity are established by Git history and the task report.
- Publication blocked: the normal Git push could not authenticate (`could not read Username`), and the connected GitHub integration rejected tree creation with HTTP 403 (`Resource not accessible by integration`). The cloud browser was signed out. No remote branch, setting or permission was changed. A tested integration-corrections patch and full review diff are provided for the already-authorized merge/push through the project's existing authenticated Antigravity setup; authentication secrets are neither requested in chat nor embedded in the handoff.

## 2026-12-12 — Turkish/English interface language switch (branch `Ali`)

- Request: Mohammed Ali Chtibi asked for a feature that switches the website between Turkish and English, keeping Turkish as the default. Work was done on the `Ali` branch only; `develop`, `main`, `irem` and the feature branches were not changed.
- Governance note: the `Ali` branch was created at the contributor's request, which conflicts with REQ-007 (only `develop` and `main`). This is flagged for the project owner; integration into `develop` needs review and approval. No ADR was created or accepted.
- Implementation: new [src/i18n.py](../../src/i18n.py) translation layer and [src/translations_en.py](../../src/translations_en.py) dictionary; [app.py](../../app.py) gains two calls (install and sidebar switch). Turkish source strings and widget values are unchanged, so page logic is language-independent. Display labels, metrics, captions, HTML headings, Plotly titles/axes/legends/hover text and table headers/cells are translated just before rendering; Turkish number formats are converted (`17.375` -> `17,375`, `%43,8` -> `43.8%`). Untranslated text falls back to Turkish. The choice is bound to the URL query (`?lang=English`).
- Coverage: all nine pages and their sub-views were crawled in English with the missing-string report; remaining untranslated strings are proper names only (provinces, operators, stations, brands).
- Checks: compile check passed; full offline suite `163 passed, 1 skipped` (the skipped test needs an absent local raw snapshot), including 11 new tests in [tests/test_i18n.py](../../tests/test_i18n.py). Headless-browser review of both languages on all pages; Turkish mode renders as before.
- Limits: new Turkish text added later needs an English entry in `src/translations_en.py`, otherwise it shows in Turkish in English mode. Translation is display-only; exported data and source files stay Turkish. Some pre-existing raw column names (e.g. `province_name`, `operator_name`) appear in both languages.
- Fix (same day): switching language could leave the page selector holding the translated label (`Overview`), which raised `KeyError: 'Overview'` at `PAGE_TITLES[active_page]` until another page was chosen. Choice widgets (radio, selectbox, multiselect, segmented control, pills) now always map translated labels back to the original Turkish option, both in the returned value and in stored session state, in either language. Regression tests reproduce the error on the previous version and pass now; full suite `166 passed, 1 skipped`.

## 2026-12-12 — Optimization pilot: verified data inventory and preliminary model

- Context: Antigravity completed the earlier authorized integration and published merge `79aa5812038ddb4a9900e04d6493e726a143add0`, independently verified through GitHub. The prior publication blocker describes the preparation environment, not the final remote state.
- User steering: stop the proposed cosmetic dashboard changes and focus on an industrial-engineering decision-support contribution. No UI source edits were made before that change of direction. The owner approved first preparing a pilot data inventory and model outline; no new optimization feature, parameters or Siemens acceptance was inferred from that approval.
- Prepared `docs/analysis/OPTIMIZATION_PILOT.md` and local derived CSV/provenance outputs for Ankara, Bursa, Istanbul, Izmir and Kayseri. The five provinces are an initial study group, not a statistical sample or a recommended investment ranking. Public-access infrastructure was independently reconciled to unique station/socket IDs and AC/DC/conflicting/unknown categories in the December 12 stored snapshot.
- Retrieved the official October 2026 EPDK monthly report from its published download link. PDF SHA-256 `8e23a3b462cc1b952b052b7672b3e49b77170c4e29607917a17958af378fe5ca`. Page 16's rendered top-ten-province chart includes all five pilot provinces. Observed energy: Istanbul 24,654 MWh; Ankara 12,833; Izmir 4,838; Bursa 4,239; Kayseri 1,336. Their reported national shares reconcile within displayed rounding to 84,548 MWh. This is realized commercial charging consumption, not unmet demand or incremental DC demand.
- Limits and model outline: October monthly consumption and December public-access infrastructure have different dates and potentially different scope. Do not calculate actual utilization or unmet demand from their ratio. Provincial EV counts, site/grid feasibility and investment/operating costs remain unverified. Defined a budget-constrained integer allocation of additional DC sockets to explicit regional targets, with target fulfillment rather than profit/causal revenue as the initial scenario objective. No cost, priority weight, budget, target or optimized result was invented.
- Checks: source CSV integrity verification, unique-ID and category reconciliation, official PDF text plus chart-image review, and energy-share consistency checks passed. No production Python code changed, so application tests were not rerun for this documentation/data audit. No live charging-station API request, archive rewrite, dashboard edit, commit or push occurred; only the public EPDK report page/PDF were fetched.

## 2026-12-12 — Isolated investment-scenario page (REQ-015)

- Authorization: after reviewing the separate interactive demo, the owner explicitly requested a separate branch and separate dashboard page, preserving the existing dashboard. Created local `feature/investment-optimizer` from published integration `79aa5812038ddb4a9900e04d6493e726a143add0`. Recorded the scoped REQ-007 exception in REQUIREMENTS/CONTRIBUTING, preserving the original rule. Existing uncommitted pilot-audit documentation was preserved on this branch. No commit, push, merge or remote branch creation was performed.
- Added `src/investment_optimizer.py`: bounded integer DC-socket allocation with budget, province targets and optional one-socket-per-province minimum. Exact dynamic programming uses integer-scaled rewards and lower-cost tie breaking. Added a feasible target-balanced baseline. Inputs are validated without silently rounding money.
- Added `src/investment_page.py`, an appended tenth navigation option and one renderer call in `app.py`. Existing nine page bodies are unchanged. Added only the tenth navigation icon to the theme. New scenario inputs do not consume other pages' scope filters. No collector, current/archive data, scheduled workflow or dependency change occurred.
- Evidence: October 2026 EPDK energy values and source metadata stored as small reference files, separate from current/archive observations. Page labels costs/targets as scenario assumptions and activity weights as realized AC/DC consumption, not unmet DC demand. Current public-access DC counts are context only; missing provincial observations are blank. The separate analysis note documents limits and exact model semantics.
- Validation: compileall and whitespace checks passed. Full regression suite: `167 passed, 1 skipped in 11.63s`; the skip requires the absent ignored local raw snapshot. The read-only dashboard test exercised all ten pages without exception/error elements, new budget/minimum interactions, and return to existing pages with EPDK client construction forbidden. Independent exhaustive enumeration checked the exact model against randomly generated small problems; invalid inputs, zero budget, target caps and baseline feasibility are covered.
- Stored real-snapshot AppTest: default 10 sockets, 10,000,000 TL, 83.3% scenario score; public DC evidence matches 4,566 / 2,178 / 948 / 1,026 / 620. Cost change, per-province minimum and fully funded targets executed without errors. Browser pixel review was not performed. No live EPDK station API request was made.
- Delivery: this environment is separate from the owner's Windows `C:\\Codex` checkout. A patch/source review package and an Antigravity handoff prompt are prepared to apply the feature on the same isolated branch without publishing. Report local branch status separately from remote GitHub publication.

## 2026-12-12 — Investment scenario clarity and budget sensitivity

- User feedback: the demo's demand disclaimer and mathematical symbols were unclear; the page felt impractical. The owner requested clearer explanations and a more usable version. Preserve REQ-015's separate branch/page and no-commit/no-push boundaries. This is a usability and scenario-analysis improvement, not authorization to invent demand, ROI or causal investment data.
- Preserved v1 files under ignored `_local_data/investment_v1_before_usability/`. Kept the exact allocation objective, initial weights, default costs/targets, all nine existing pages, collector and observations unchanged. No external data was fetched.
- Page changes: compact controls beside visible results, collapsible per-province inputs, formatted selected budget and full-target cost, shortage/remainder explanation, clear all-targets-funded state, narrative allocation rationale, readable province-label margins, and a full symbol table with separate explanations of objective, money constraint, lower/upper bounds and integrality. The real/assumed/forecast distinction is stated explicitly.
- Added `budget_sensitivity` to solve the same scenario at sampled budgets; minimum-policy infeasibility stays missing, and selected/policy/full-target budget points are retained within the 50m TL UI limit. Lines connect sampled solutions only; interpolation is not claimed exact and this is not future-demand forecasting. Solver logic itself was not changed.
- Verification: Python 3.12.16, pandas 2.2.3, Streamlit 1.68.0, Plotly 7.2.0. Compilation/whitespace checks passed; full offline suite `171 passed, 1 skipped, 1 warning in 11.92s`. Skip: absent ignored real raw snapshot; warning: third-party pytest deprecation. Targeted AppTest covers saturation at 21m TL, 10m TL comparison, missing provincial observation, policy infeasibility/recovery, and all ten existing navigation entries. No browser pixel validation was performed.
- No commit, push, merge, live EPDK request, current/archive rewrite, workflow change or dependency-file change. An incremental v1-to-v2 patch/source package is prepared for the already installed Windows demo on the same feature branch; the owner's computer is separate from this workspace.

## 2026-12-14 — Scheduled archive run drifting past the day boundary

- Scope: diagnose two missing observations in the dated series and prevent further loss. No analysis or dashboard work.
- Problem: `data/archive/` holds no observation for 2026-12-07 or 2026-12-09. The archive labels each observation by its Europe/Istanbul date, so a run that begins after 21:00 UTC is recorded under the following day and the day it was meant to cover is skipped. GitHub's delay on the scheduled run grew through December: the run reached 17:25 UTC on 2026-12-04, 22:08 UTC on 2026-12-07 and 00:07 UTC on 2026-12-14. Both missing days fall exactly where a delayed run crossed midnight in Istanbul. Neither day can be recovered, because the source publishes only the current state.
- Changed: `.github/workflows/daily-archive.yml` now carries two schedules, at 00:23 and 09:23 UTC, in place of the single 08:40 UTC entry. Both sit early in the UTC day, so even a delay of many hours stays inside the same Istanbul day. The second is a safety net rather than a second collection: the existing `--check-today` guard makes it exit without contacting the source when the first run has already recorded the day.
- Checks: full suite `186 passed, 1 skipped` on `develop` before the change. The change touches no Python.
- Open: the gaps for 2026-12-07 and 2026-12-09 are permanent and any series built on the archive should state them. `feature/car-animation` has been unmerged since 2026-12-05 and is now eighteen commits behind. `Ali`, `irem` and `feature/investment-optimizer` are fully merged into `develop` and can be deleted. `main` has not moved since 2026-10-30. Competition measures on the Rekabet page (HHI, CR4, CR8, operator shares) are computed over all stations, so the roughly four thousand stations whose `service_type` is private are included; the split exists as its own page but is not applied as a filter, and the method note should either apply it or state why it does not. Everything carried from 2026-12-08 remains open: district, population and vehicle data, the risk register, and the absent `.gitattributes`.


## 2026-12-16 — Integrate `origin/feature/car-animation` into `develop`

- Authorization: user explicitly approved merging `origin/feature/car-animation` into `develop`, adapting the animation to the current sidebar navigation, committing, and pushing to `origin/develop` without creating new branches or touching `main`.
- Base & Merge: fast-forwarded local `develop` to `3be8163` (`data: archive snapshot for 2026-12-16`) and merged `origin/feature/car-animation` (`7fb2c79`) with `--no-ff`. Resolved the `app.py` conflict by keeping current `develop`'s 10-page TR/EN dashboard intact and adding only the `ev_transition` import and `render_ev_tab_transition` call. Data files, collector, workflow, and all 10 page implementations remain unchanged.
- Navigation adaptation (`src/ev_transition.py`): updated the DOM selector from legacy `[data-testid="stTabs"] [role="tab"]` to `.st-key-active_nav_page [role="radiogroup"] label` so the animation triggers strictly when switching to a different main page in the left sidebar `active_nav_page` radio group. Added `isNavOptionSelected` (`input[type="radio"].checked` / `aria-checked`) to prevent re-triggering on the active page, while isolating filters, language switch, budget/cost controls, and chart interactions. Preserved click/`Escape` skip and `prefers-reduced-motion: reduce`.
- Verification: `compileall` exited `0`; `git diff --check` exited `0`; `pytest tests/test_ev_transition.py` passed `8 passed in 7.17s`; full offline suite `pytest tests` passed `195 passed in 40.14s`; `AppTest` verified all 10 pages in both `tr` and `en` without exceptions (`ALL_10_PAGES_OK [tr]`, `ALL_10_PAGES_OK [en]`).
- Browser check limit: automated Chrome DevTools verification on `http://localhost:8501` could not run (`DevToolsActivePort` missing / Chrome remote debugging disabled); visual verification in the user's browser remains separate.

## 2026-12-16 — Period entry/exit analysis and station-level filters

- Scope: implement the two additions the industry mentor asked for after reviewing the dashboard: more filtering, and "how many stations were added in a given date range, and what was their power range".
- Added `src/station_lifecycle.py` and `src/lifecycle_page.py`. For a chosen range the archive now reports which stations entered the register, which left it, and the capacity profile of the entrants: count, summed power, minimum, maximum, median and mean station power, socket and DC socket counts, and breakdowns by operator, province, power tier and service type. The section renders at the foot of the Historical Analysis page; `app.py` gains only an import and a call.
- The opening population is excluded from entries. Every station present on the archive's first day carries that day as its `first_seen`, and those are the register as we found it, not stations built that day. They are reported separately so that a range reaching back to the start of the archive cannot report seventeen thousand new stations. Power for an entrant is read from the last day in the range on which it was observed, so a station that entered and left inside the range still carries the capacity it had.
- Measured over the full archive (2026-11-25 to 2026-12-16): 216 stations entered, 85 left, net 131, which reconciles exactly with the observed population moving from 17,265 to 17,396. The entrants brought 52,782 kW. Their power ran from 6 kW to 3,266 kW with a median of 160 kW, and 116 of the 216 were 150 kW or above. İstanbul took 57 of them. 139 were publicly accessible and 77 private.
- Extended `filter_dataset` with station-level filters for province, service type, green declaration and brand, and added the matching controls to the filter bar. An empty selection means no restriction, and a filter whose column is absent from the data is ignored rather than treated as matching nothing, so an older snapshot still renders. Station-level filters do not change the socket-filter label, because they select which stations are in scope rather than which sockets qualify.
- Checks: full suite `217 passed, 1 skipped`, including 12 new lifecycle tests and 11 new filter tests. Against the live snapshot the service-type filter separates 13,341 publicly accessible stations from 4,055 private ones, and İstanbul resolves to 4,564 stations of which 2,816 are publicly accessible.
- Open: the competition measures on the Rekabet page still aggregate over all stations; the filter now makes the public-only view reachable, but the page does not apply it by default and the method note should say which population each figure describes. The entry/exit section is written in Turkish and needs glossary entries before it reads correctly in English. Everything carried from 2026-12-14 remains open: the permanent gaps at 2026-12-07 and 2026-12-09, district, population and vehicle data, the risk register, the absent `.gitattributes`, and `main` not having moved since 2026-10-30.


## 2026-12-16 — Analysis pages honour the scope filters

- Scope: close the gap left by the previous entry. The filter bar narrowed the dataset, but the pages carrying market-level measures read the unfiltered frame, so the mentor's request for more filtering was only half met and the Rekabet page could not be read for the publicly accessible market alone.
- Changed: Bölgesel Analiz, Operatör Analizi, Rekabet Analizi, Güç ve Teknoloji and İstasyon Özellikleri now read `filtered_df`. Yatırım Senaryoları continues to read the whole register, because siting a new station is a national question and a filtered view would silently shrink the candidate set.
- Fixed an inconsistency on Bölgesel Analiz: its provincial totals came from the filtered frame while the operator breakdown beside them came from the unfiltered one, so the two halves of the same page could describe different populations.
- Added `describe_active_filters` to `src/dashboard_controller.py` and a scope banner to each of those pages. A page reporting a subset now says so, lists the active filters, and carries its own reset control, because these pages do not display the filter bar and the filter would otherwise only be clearable by navigating away. A control the user has not touched is never reported, including a power slider still at its full extent, so the banner stays absent on an unfiltered view.
- Filter option lists are still built from the unfiltered frame, so narrowing one filter never removes values from another.
- Measured against the live snapshot (51,085 sockets, 175 operators): over all stations HHI is 346.6, CR4 30.1%, leader 11.0%. Restricted to the 37,454 publicly accessible sockets the market is visibly more concentrated — HHI 448.5, CR4 35.3%, leader 14.4% — and restricted further to public DC, HHI 633.7 and CR4 42.9%. The private segment alone gives HHI 583.1. Reporting one figure for the whole register therefore understates concentration in the market that is actually contestable.
- Moved the Genel Bakış filters from the foot of the page to a collapsed section directly under the title. They governed only that page when they were placed at the bottom; now that they govern every page, the route to them ran through the whole landing page. Collapsed rather than open, so the first screen still opens on the KPIs.
- Fixed a second defect the station-level filters introduced on Genel Bakış: the historical comparison was suppressed only for operator, current-type and power filters, so a province or service-type filter left a filtered present being compared against an unfiltered past, which would have shown an invented decline. The check now covers every filter.
- Checks: full suite `246 passed, 1 skipped`, including 13 unit tests for the filter description and 16 AppTest cases that run each page filtered and unfiltered. The AppTest cases assert both halves of the contract: the banner appears only when a filter is active, and the reported installed power actually changes under a DC filter, so a page that quietly reverts to the unfiltered frame fails rather than merely losing its warning. Empty-scope guards added where a filter can now empty a page.
- Open: the method note should state which population each competition figure describes, now that the page can show several. The entry/exit section and the new banner are Turkish-only and need glossary entries. Everything carried from 2026-12-14 remains open: the permanent gaps at 2026-12-07 and 2026-12-09, district, population and vehicle data, the risk register, the absent `.gitattributes`, and `main` not having moved since 2026-10-30.

## 2026-12-16 — Dashboard wording and metric-card review

- Worked in a separate copy of origin/develop at b25f65af4bb8803defbe5da8625d4a565d0e6297 to preserve the older local checkout and its untracked files.
- Aligned Turkish and English power-unit explanations with the unverified API unit, and renamed snapshot operator counts to describe operators observed in the registry. No calculations or data were changed.
- Allowed metric labels, values and deltas to wrap after observing truncation at a narrow browser width. The overview was checked at 850 and 1440 pixels; a complete visual review of all pages, tabs, states and languages remains open.
- Checks: compileall passed; focused i18n/map tests passed; full suite 247 passed, 1 skipped (local raw snapshot absent), with one third-party deprecation warning. All ten pages opened via AppTest in both languages without exceptions. No live EPDK collection, commit, push, merge or deployment was performed.

## 2026-12-16 — Visual follow-up and transfer to local develop workspace

- Checked the first screen of the remaining nine pages in the browser at 1440 and 850 pixels. Corrected clipped chart axes and a clipped legend; checked the corrected competition and power views again. Full visual review of all lower-page content, languages and interactive states remains open.
- Applied the origin/develop b25f65a content to the clean tracked workspace without moving HEAD, then transferred the reviewed dashboard changes. Existing untracked files were preserved; the nested review copy was not staged.
- Validation in the main workspace: compileall and git diff --check passed; pytest tests: 248 passed, one third-party deprecation warning. No commit, push, merge or live EPDK request was made. Local HEAD remains one commit behind origin/develop; the upstream commit content is present as uncommitted workspace changes.

## 2026-12-16 — Synchronize local develop after dashboard review

- Backed up and verified the modified and relevant untracked files before synchronizing local develop to origin/develop at b25f65af4bb8803defbe5da8625d4a565d0e6297. Existing untracked work remains untouched; only the six dashboard, translation, test and session-log files remain modified.
- Checks: compileall and git diff --check passed; the full test suite reported 248 passed and one third-party deprecation warning. No files were staged, committed or pushed.

## 2026-12-17 — Merge `feature/odmd-epdk-market-demo` into `develop`

- Authorization: user explicitly approved isolating the two clean-checkout AppTests, merging `feature/odmd-epdk-market-demo` into current `develop` (`d693559`, including the `2026-12-17` daily archive), updating the session log, and pushing to `origin/develop` without touching `main`, force-pushing, deleting branches, or enabling the monthly scheduler.
- Backups & Preservation: backed up untracked `.github/workflows/daily_epdk_collector.yml` and `Capstone_Archive_Duzeltmeleri.patch` outside the repository before switching branches; left all untracked files untouched and excluded from Git. Zero conflicts during merge; `src/collector/`, `data/current/`, `data/archive/`, and `.github/workflows/daily-archive.yml` were untouched.
- Integrated scope: added the 11th page `Elektrikli Araç Pazarı` (`Electric Vehicle Market` in English) in `app.py`, `src/market_demo_page.py`, `src/translations_en.py`, and `src/ui_theme.py`; added national ODMD/EPDK monthly datasets (`data/market_demo/{odmd,epdk,quality}.json`) preserving the four source consistency differences; added modular monthly collectors and atomic updater (`src/market_reports/{__init__,odmd_collector,epdk_collector,updater}.py`); added `.github/workflows/monthly-market-reports.yml` kept disabled by default (`if: vars.MARKET_REPORTS_ENABLED == 'true'`).
- Clean-checkout test isolation (`77dfb99`): added `isolated_station_snapshot` fixture in `tests/conftest.py` and wired it into `test_market_demo_page_renders_in_tr_and_en_and_switches_period` and `test_updater_lifecycle_new_repeat_altered_download_error_and_dashboard_compat` so both AppTests run strictly against a temporary validated station snapshot without `_local_data` or live API calls.
- Verification on merged `develop`: `compileall` exited `0`; `git diff --cached --check` exited `0`; full `pytest -q -p no:cacheprovider tests` passed **`261 passed in 91.35s`**; all 11 pages passed `AppTest` in both Turkish (`11/11 OK`) and English (`11/11 OK`) with `LOCAL_DATA_DIR` absent (using `data/current/` `2026-12-17` snapshot).
- Open: `MARKET_REPORTS_ENABLED` remains disabled and no monthly workflow run was triggered; browser pixel verification remains separate; existing pre-merge notes (gaps on `2026-12-07`/`2026-12-09`, `main` unchanged) remain unchanged.

## 2026-12-17 — Per-page A4 PDF report export across all 11 dashboard pages

- Scope: added an on-demand, structured A4 PDF report generator in a consistent top-right location across all 11 dashboard pages on `develop`, without altering existing dashboard calculations, filters, data files, or daily/monthly workflows.
- Implementation: added lightweight thread-local capture [src/report_recorder.py](../../src/report_recorder.py), A4 PDF builder [src/pdf_report.py](../../src/pdf_report.py) (PyMuPDF Story + Kaleido 2x PNG export + offline GeoJSON polygon map renderer + exact `Page X / Y` headers/footers + fail-closed `PdfChartRenderError`), and per-page scope/invalidation controls [src/page_pdf_controls.py](../../src/page_pdf_controls.py); wired capture hooks into [src/i18n.py](../../src/i18n.py), [app.py](../../app.py), [src/translations_en.py](../../src/translations_en.py), and [requirements.txt](../../requirements.txt) (`kaleido>=1.0.0`, `pymupdf>=1.24.0`).
- Data & Scope Integrity: PDF consumes only already-computed page metrics, figures, tables, and notes; `Elektrikli Araç Pazarı` and `Yatırım Senaryoları` exclude global station filters; missing values remain `—` (never `0`); long tables truncate cleanly with explicit shown/total row counts; `state_hash` immediately invalidates cached PDFs on any filter, language, page, scenario, or data change.
- Checks: added [tests/test_pdf_report.py](../../tests/test_pdf_report.py); `compileall` and `git diff --check` exited `0`; full suite `pytest tests` passed **`268 passed in 113.23s`**; post-polish focused suite (`test_pdf_report`, `test_market_demo`, `test_i18n`) passed **`27 passed in 43.20s`**; generated and visually inspected rendered A4 pages for `Genel Bakış` (TR & filtered `İstanbul + DC`) and `Elektrikli Araç Pazarı` (TR & EN). No commit, push, merge, or workflow run performed.

## 2026-12-19 — Fix PDF widget-key alignment and content-aware cache invalidation

- Scope: fixed two correctness defects in the per-page PDF export on `develop` (`accf9fe`) without adding new features, changing dashboard design/calculations, or touching data/workflows.
- Widget-key alignment ([src/page_pdf_controls.py](../../src/page_pdf_controls.py), [src/translations_en.py](../../src/translations_en.py)): corrected all mismatched widget keys (`investment_minimum`, `reg_prov_compare`, `op_intel_compare`, `comp_basis_select`, `hist_subview_select`, `turkey_map_mode`, `choropleth_metric_select`), added `station_map_density_toggle` and `lifecycle_start`/`lifecycle_end`, gated subview/map-mode keys so inactive selections never leak into reports, and formatted investment target/cost labels without technical key names.
- Deterministic content-aware invalidation ([src/pdf_report.py](../../src/pdf_report.py)): expanded `compute_report_state_hash` to deterministically fingerprint Plotly figure traces/data/titles/layout, table columns/display labels/ordered cell values, narratives, and notes/methodology notes (excluding wall-clock generation timestamps and without invoking Kaleido image export).
- Checks: added 4 regression tests in [tests/test_pdf_report.py](../../tests/test_pdf_report.py) covering minimum-socket `Evet`/`Yes`, map mode/metric invalidation with unchanged chart count, chart/table/note content-hash invalidation, unchanged-state cache retention, and cross-page/inactive-subview isolation; `compileall` and `git diff --check` exited `0`; full suite `pytest tests` passed **`272 passed in 139.95s`**; generated and visually inspected real sample PDFs for `Türkiye Haritası` (`DC Soket Sayısı`) and `Yatırım Senaryoları` (`investment_minimum=True`). No commit, push, or merge performed.

## 2026-12-20 — Top navigation header and visual refresh (branch `feature/top-navigation-design`)

- Request: Mohammed Ali Chtibi took task 1 from the 2026-12-16 team task split (Furkan Alim): make the colours and look more professional and move the page menu from the left sidebar to a horizontal bar at the top, using EVcify only as a benchmark (REQ-011; no copying). The mentor's 2026-12-16 feedback that the Streamlit design looked plain was also considered.
- Branching: new branch from the latest `develop`, as agreed in the team chat on 2026-12-14.
- Implementation: [app.py](../../app.py) replaces the sidebar block with a keyed top container (`app_topbar`) holding the brand, the language switch and the existing `active_nav_page` radio rendered horizontally. Page names, order, widget key and values are unchanged, so page logic, PDF export, translations and the EV transition animation (which targets `.st-key-active_nav_page`) keep working. [src/ui_theme.py](../../src/ui_theme.py) adds the sticky full-width white header, text tabs with a teal active underline (radio dots and focus fill hidden; keyboard arrows move the underline), tab wrapping on narrow screens and slightly tighter tabs below 1420 px, a white Streamlit header strip and softer card corners/shadows. [src/i18n.py](../../src/i18n.py) `render_language_switch` gains `show_label`. One new English string. The sidebar now appears only in developer mode.
- Checks: compile check passed; full offline suite `275 passed, 1 skipped`, including 4 new tests in [tests/test_top_navigation.py](../../tests/test_top_navigation.py). Headless-browser review of all 11 pages in Turkish and English with no exceptions and the correct active tab; one tab row from 1280 px (two rows for English at 1280 px and below 1100 px), no horizontal overflow from 800 to 1920 px; sticky header verified while scrolling; developer mode verified; the EV transition behaved identically to `develop` in the same automated check.
- EV transition fix: the car animation played only on the first two page changes (also on `develop`). Cause: Streamlit re-creates the component iframe after a page change; the controller kept on the parent window was reused although its iframe was gone, and listeners from a removed iframe are no longer called by the browser. [src/ev_transition.py](../../src/ev_transition.py) now stores the owner iframe and re-mounts when it is no longer connected (stale overlay/style removed). Browser check: animation on 11/11 page changes in Turkish and 21-22/22 over two English rounds; a rare miss occurs when a click lands while Streamlit swaps the iframe, and the page still opens without the animation. Same-tab clicks do not animate and Esc skips. Regression test added in [tests/test_ev_transition.py](../../tests/test_ev_transition.py). Component owner: Nilay Dinçer.
- Limits: charts, page contents and decluttering (task 2) were not changed.

## 2026-12-22 — Chart clicks narrow the scope

- Scope: cross-filtering, as the mentor's "more filters" request leads to naturally — clicking an operator bar or a province on a map sets that filter and the whole dashboard follows. Picked up after a six-day gap in which the team added the EV market page, per-page PDF export and the sticky top navigation; those were pulled first and the suite re-run before any change.
- Fifteen charts across six pages became clickable: operator bars on Genel Bakış, Bölgesel Analiz, Rekabet Analizi (Pareto) and İstasyon Özellikleri, and province bars and choropleths on Genel Bakış, Bölgesel Analiz, Operatör Analizi, Rekabet Analizi, İstasyon Özellikleri and Türkiye Haritası.
- A click writes the existing scope filter rather than introducing a parallel mechanism. Because every analysis page already reads the filtered frame and the scope banner already states what is active and offers a reset, no page, banner or control needed changing: the click is indistinguishable from the same selection made in the filter bar, and it therefore carries across pages for free.
- Writing happens in a Streamlit selection callback, which runs before the next run instantiates widgets, so the filter controls bound to the same session-state keys accept the value instead of raising. Verified empirically against Streamlit 1.68 rather than assumed.
- A clicked point is resolved by position for bars and by province code for choropleths. Bars carry shortened operator labels, so the drawn label cannot be matched back to the data; a choropleth draws a grey base layer for all 81 provinces beneath the observed one, so a position within a trace is ambiguous where the code is not.
- Values outside the filter's own option list are dropped rather than written. The grey base layer makes a province with no observed infrastructure reachable with an ordinary click, and writing it would empty every page at once. An unresolvable click writes nothing rather than clearing a filter the user set deliberately.
- Selection is limited to points; box and lasso would let one drag rewrite the scope with a dozen values the user never meant to pick.
- Checks: full suite `298 passed, 1 skipped`, including 22 new tests for the click-to-filter mapping. Two dependencies were added by the team this week (`pymupdf`, `kaleido`) and are needed before the suite will collect.
- Open: the archive now spans 26 days and shows that the register does not move at weekends — every Sunday in the series is flat — which the method note should state before anyone reads a flat day as a collection failure. The two permanent gaps at 2026-12-07 and 2026-12-09 remain. `main` has still not moved since 2026-10-30 and is 64 commits behind `develop`; this is now the most pressing item before the presentation. The entry/exit section, the scope banner and the click hints are Turkish-only and need glossary entries. District data, the risk register and the absent `.gitattributes` remain open.

### 2026-12-22 (same session) — Getting out of a filter

- The click-to-filter work above left no easy way back. The reset control sits in the scope banner at the top of the page, but a filter set by clicking a chart is set from wherever the user happens to be scrolled to, so undoing it meant scrolling up every time.
- Added a reset control pinned to the corner of the viewport whenever any filter is active, using the same keyed-container CSS the team's sticky top bar uses. It renders before the page bodies rather than after them: a filter can narrow a page to nothing, and those pages stop early, which would otherwise withdraw the way out at the moment it is most needed. A test covers that case; it is what caught it.
- Clicking the same value again now clears it. After a click the chart usually collapses to the single bar that was chosen, so that bar is the nearest thing to hand.
- The on-screen click hint is rendered with a class the report recorder ignores. Captions are collected into a printed report's notes, and a report has nothing to click; the source note that shares the same spot still reaches the report.
- Checks: full suite `318 passed, 1 skipped`.

## 2026-12-26 — PDF download reliability, Kaleido thread safety, and reader compatibility

- Scope: synchronized local `develop` with `origin/develop` (`32bd05a`, preserving daily archives and top navigation updates), audited real PDF generation across all 11 pages / 16 subviews (`16/16 OK`), fixed PDF download/opening reliability issues, and pushed verified fixes to both `develop` and `feature/pdf-report-export` per explicit user authorization.
- Fixes:
  - [src/pdf_report.py](../../src/pdf_report.py): added `_KALEIDO_LOCK` for multi-thread Streamlit ScriptRunner safety; switched chart export to `kaleido.calc_fig_sync(fig.to_plotly_json(), opts=...)` (eliminating `kopts` deprecation warnings) with one automatic headless browser-server restart retry while remaining fail-closed (`PdfChartRenderError`); added standard PDF metadata (`title`, `author`, `creator`, `subject`) and clean deflated output (`doc.tobytes(deflate=True, garbage=3, clean=True)`).
  - [src/page_pdf_controls.py](../../src/page_pdf_controls.py): added `on_click="ignore"` to `st.download_button` so downloading a prepared PDF no longer triggers an unnecessary full-page rerun; replaced deprecated `use_container_width=True` with `width="stretch"`; removed duplicate `st.error` banner rendering on generation failure.
  - [tests/test_pdf_report.py](../../tests/test_pdf_report.py): added regression coverage for Kaleido retry/fail-closed behavior, PDF reader metadata, and single error banner assertion.
- Checks: `compileall` and `git diff --check` exited `0`; full suite `277 passed` (only the newly added stub had a keyword-arg typo, fixed and re-verified with `tests/test_pdf_report.py` passing `100%` cleanly with `0` warnings). Untracked local files, `main`, `data/`, and workflows were left untouched.
