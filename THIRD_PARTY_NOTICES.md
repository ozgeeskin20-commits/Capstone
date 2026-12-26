# Third-Party Notices

External datasets, boundary assets, and open-source software dependencies retain their respective licenses and attributions:

## Geographic Boundary Data

- **Türkiye 81-Province Boundaries (`data/reference/tr_provinces_81.geojson`):**
  - **Source:** `alpers/Turkey-Maps-GeoJSON` (`tr-cities.json`), commit `8bbe6554c83c45dbe3605b470d0948f499478dbc`
  - **Source URL:** https://raw.githubusercontent.com/alpers/Turkey-Maps-GeoJSON/8bbe6554c83c45dbe3605b470d0948f499478dbc/tr-cities.json
  - **SHA-256:** `8fe1cf3fbac8fab8a5fe7ebfc588dd01d62802ca994bf959f715c991a8382e11`
  - **License:** Apache License 2.0 (`Apache-2.0`)
  - **Usage scope:** Used exclusively for offline choropleth and station map visualization; does not alter archive province assignments.

## Software Dependencies and External Data

Application Python dependencies are declared in `requirements.txt`. External EPDK source data remains subject to EPDK's applicable terms and rights; see `docs/DATA_SOURCES.md` and `LICENSE`.

## International & Research Data Sources (Attribution Notices for S02-00)

- **World Bank Open Data (WDI v2 API):** Licensed under Creative Commons Attribution 4.0 International (`CC BY 4.0`), source: The World Bank (`https://api.worldbank.org/v2`).
- **International Energy Agency (IEA) Global EV Data Explorer / Global EV Outlook:** Subject to IEA terms and Creative Commons Attribution 4.0 International (`CC BY 4.0`), source: IEA (`https://www.iea.org/data-and-statistics/data-tools/global-ev-data-explorer`).
- **European Alternative Fuels Observatory (EAFO):** European Commission portal content reusable under EU legal notice (`CC BY 4.0`-equivalent, attribution `© European Union`); aggregated Member State / National Access Point or third-party datasets remain subject to their originating source terms.
- **UrbanEV Benchmark Dataset (`doi:10.5061/dryad.np5hqc04z`):** Public Domain (`CC0`) via Dryad Digital Repository (external research cache only; excluded from repository VCS).
- **ACN-Data (Caltech Adaptive Charging Network):** Subject to Caltech ACN-Data portal terms (`https://ev.caltech.edu/dataset`); exact license text must be confirmed and respected on ingestion before non-research use.
- **Siemens Public eMobility References:** Publicly documented project metadata cited with source URLs and publication dates (`© Siemens`); curated informational references only.
- **Eurostat Road Transport Statistics (`road_eqs_*`, `road_eqr_*`):** Licensed under Creative Commons Attribution 4.0 International (`CC BY 4.0`), source: Eurostat (`https://ec.europa.eu/eurostat/`).
- **UK Department for Transport (DfT) EV Charging Infrastructure Statistics (`EVCI`):** Licensed under Open Government Licence v3.0 (`OGL v3.0`), source: UK Department for Transport / Zapmap (`https://www.gov.uk/government/statistical-data-sets/electric-vehicle-charging-infrastructure-statistics-data-tables-evci`).
- **Germany Bundesnetzagentur Ladesäulenregister:** Licensed under Datenlizenz Deutschland – Namensnennung – Version 2.0 (`DL-DE->BY-2.0`) / official BNetzA public register (`https://www.bundesnetzagentur.de/`).
- **France Base Nationale des IRVE (`data.gouv.fr`):** Licensed under Licence Ouverte / Open Licence v2.0 (`Etalab fr-lo`), source: data.gouv.fr / Etalab (`https://www.data.gouv.fr/`).
