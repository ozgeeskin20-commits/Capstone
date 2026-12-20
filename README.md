# Türkiye Electric Vehicle Charging Market Intelligence and Decision Support System

Capstone is a planned platform for reliable, reproducible and maintainable collection, processing and analysis of information about Türkiye's electric vehicle charging market. It aims to support market intelligence and informed decisions.

## Problem statement

Understanding charging infrastructure across locations, technologies and operators requires consistent data and transparent methods. Changes over time are especially difficult to interpret without comparable historical observations.

## Objectives and expected capabilities

The project owner approved the following planning tiers on 2026-11-03. Core features have first implementation priority; extended features are not prerequisites for the initial core product.

**Core:** EPDK-based data collection; monthly and yearly charging station counts; installed capacity and power-class distribution; operator comparison by installed power; and an interactive market intelligence dashboard.

**Extended:**

- Analyze infrastructure by province and district, AC/DC distribution, connectors and technical standards.
- Analyze operator market shares using clearly defined measures.
- Produce professional market intelligence reports.

No specific future feature list is approved. See the [scope](docs/PROJECT_SCOPE.md).

## Current status and planned work

The repository contains the EPDK collector, a GitHub Actions workflow that builds dated derived CSV archives, and a nine-page Streamlit dashboard integrated from the `irem` branch:

- Market overview and province-level infrastructure comparisons.
- Operator profiles, infrastructure shares and competition concentration.
- Power levels and connector technologies.
- Public/private access, source-reported green charging, brands and distribution companies.
- An offline Türkiye map, historical comparisons and data-quality reporting.

On the isolated `feature/investment-optimizer` branch, an additional **Yatırım Senaryoları** page compares budget-constrained DC socket allocations across five pilot provinces. Costs and targets are editable demo assumptions; October 2026 EPDK energy observations supply activity weights. This is target fulfillment, not profit or unmet-demand forecasting. Existing nine pages are retained; see [model, data and limitations](docs/analysis/INVESTMENT_SCENARIOS.md).

New archives preserve daily operator attribution and exact observed power levels. Earlier compact files lack that detail and cannot be reconstructed from totals. Historical operator comparisons use only compatible archive dates. Province comparisons use the stored dimension as a static geographic reference. Monthly and yearly growth remain unavailable until the archive covers the required horizons; a missing previous calendar day does not become a daily change. An observation is not an installation or closure date.

The earlier external Colab proof of concept is distinct from the repository-integrated pipeline; its historical coverage has not been established.

## Technology stack and setup

The current implementation uses Python, Pandas, Streamlit and Plotly. From the repository root:

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Install the updated requirements before opening the redesigned dashboard. Streamlit 1.68.0 is the verified integration baseline for its navigation, chart sizing and metric controls. Normal mode hides internal developer tools; set `DASHBOARD_DEVELOPER_MODE=true` only when local diagnostic controls are needed.

Pages are opened from the tab bar in the sticky top header; the left sidebar only appears in developer mode for the developer tools. The interface is Turkish by default. A `Türkçe | English` switch at the top right of the header shows an English translation of all labels, notes, charts and tables, including English number formatting; `?lang=English` opens it directly. Translations live in `src/translations_en.py`. Untranslated text falls back to Turkish, and setting `DASHBOARD_I18N_REPORT` to a file path lists missing strings.

The dashboard reads the newest stored observation by default. Stale/missing data, refreshes and the reload button do **not** enable live collection. Authorized local live collection requires both `DASHBOARD_ALLOW_LIVE_COLLECTION=true` and `EPDK_COLLECTION_ENABLED=true`; keep both unset in hosted deployments. The standalone collector retains its explicit collection gate.

The existing workflow target is 08:40 UTC (11:40 Europe/Istanbul), not 09:00. Execution is not an exact-time guarantee. A complete verified day is skipped before collection. See [archive format and operating notes](docs/ARCHIVE_FORMAT.md) for quality thresholds, revisions, historical gaps and recovery.

```sh
python -m compileall -q app.py src tests
python -m pytest -q -p no:cacheprovider
```

Tests use temporary observations and prohibit live EPDK requests. An optional real-data test is skipped when its specific local snapshot is absent.

## Repository structure

- [LICENSE](LICENSE): public license terms and required notice.
- [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [CHANGELOG.md](CHANGELOG.md): project practices.
- [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md): ownership and third-party notices.
- [docs/PROJECT_SCOPE.md](docs/PROJECT_SCOPE.md), [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md), and [docs/PRODUCT_REFERENCE.md](docs/PRODUCT_REFERENCE.md): scope, data and benchmark context.
- [Project memory index](docs/project-memory/README.md): requirements, open questions, session history, risks and issue governance.
- [Architecture overview](docs/architecture/ARCHITECTURE_OVERVIEW.md) and [ADR template](docs/architecture/decisions/ADR-000-TEMPLATE.md): decision process. Existing ADR statuses and unresolved approval records require separate review; implementation is not approval evidence.

## Data sources and limitations

The collector uses the [charging stations gateway](https://apigateway.epdk.gov.tr/sarjIstasyonlari?swagger). Market statistics and the SAİ license list remain separate source candidates. Permissions, completeness, schema, freshness and power units must not be inferred from successful requests. A single observation cannot establish historical installation counts. See [data sources](docs/DATA_SOURCES.md).

The scheduled job publishes derived records only. This does not certify older contents: `_local_data_yedek/` already contains a raw backup and needs a separate data-sharing review. No existing data or Git history is removed by these changes.

## License

This is source-available software under the [PolyForm Noncommercial License 1.0.0](LICENSE). Commercial usage is not granted by the public license; separate written permission may be granted by the relevant copyright holders. External data and materials are subject to their own rights and terms.

## Contributors

- Özge Eskin
- İrem Genç
- Nilay Dinçer
- Furkan Alim
- Mohammed Ali Chtibi
