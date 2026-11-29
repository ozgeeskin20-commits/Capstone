# ADR-003: Derive province once in the archive rather than at read time

- **Status:** Accepted
- **Date proposed:** 2026-11-29
- **Date accepted:** 2026-11-29
- **Decision owner:** Furkan Alım
- **Related requirements:** REQ-001, REQ-002, REQ-005
- **Related ADRs:** ADR-001, which established the station dimension this extends.
- **Related GitHub Issues:** None exists.
- **Approval evidence:** Approved by Özge Eskin on 2026-11-29 in the team WhatsApp group.
- **Supersession references:** None.

## Context and problem statement

The EPDK payload carries no province field. It carries a free-form `adres` string and coordinates. Every regional capability the project has committed to — provincial and district distribution under REQ-002, and any regional comparison built on it — therefore depends on a province that must be derived before it can be used.

Nothing in the repository derives one today. The station dimension stores the address verbatim and the dashboard offers no regional view. Until a province exists as a stored field, no regional analysis can begin.

Deriving it ad hoc inside each analysis would be worse than not having it: several implementations would drift, each would have to be reviewed separately, and a figure in one view could not be reconciled with a figure in another.

## Decision drivers

- A derived field used by many consumers should be computed once, stored, and reviewable, rather than recomputed per consumer.
- REQ-005 requires that sources be documented and not assumed; a derivation must not invent a value the source does not support.
- A reader must be able to tell a value read from the source from a value inferred by us.
- The project should not acquire a network dependency, a paid geocoding service or an unsourced reference list for this.

## Alternatives considered

**A. Derive in each analysis as needed.** No schema change. Guarantees divergence between views and multiplies review effort. Rejected.

**B. External geocoding service.** Would also yield district and neighbourhood. Introduces a network dependency in the daily job, an account and a rate limit, terms-of-use questions for redistributing the result, and a per-run failure mode. Disproportionate for a field that the address already names in 99.9% of records. Rejected.

**C. Administrative boundary file and a point-in-polygon lookup.** Authoritative and would also yield district. Requires sourcing, licensing and committing a boundary dataset, and adds a geospatial dependency. Deferred: worth revisiting if district becomes a requirement.

**D. Derive from the address, with coordinates as the fallback.** Adopted below.

## Decision and rationale

Adopt alternative D, in `src/archive/geography.py`, called from the archive builder so that `province` and `province_source` become stored columns of `data/archive/stations_dim.csv`.

Two methods, in order. First, the text after the address's final `/` is taken as a candidate and accepted **only** if it matches one of the 81 official provinces; a candidate that matches nothing is rejected rather than stored, so a malformed address cannot invent a province. Comparison folds Turkish dotted and undotted letters, so a source writing `KAYSERI` resolves to `KAYSERİ`, and the canonical dotted spelling is what gets stored. Second, for the remainder, the province of the geographically nearest station already resolved by the first method.

Measured against the 2026-11-29 dimension of 17,288 stations: 17,277 resolved from the address and 11 from the nearest neighbour, with no station left unresolved. All 81 provinces are represented. The 11 are parcel-style records whose text omits the province; the furthest sits 3.94 km from its reference station, and each one's address text independently corroborates the assigned province. Coordinates are present for every station in the dimension, so the fallback has no gap to cover.

`province_source` records which method produced each value, so an analysis can exclude or weight the inferred minority and a reader can tell an inferred value from a read one. Storing the method matters more than the eleven rows it currently describes: the share is itself a data-quality measure to watch.

A guard stops the build when the address method fails for both more than 5% of stations and at least 50 of them. A change in the upstream address format would otherwise be silently absorbed by deriving thousands of provinces from neighbours, which is exactly the kind of degradation that should surface rather than resolve itself. Both conditions are required so that the guard does not misfire on small frames or as the register grows.

**District is deliberately not derived.** The text before the province is free-form and holds door numbers, site names and neighbourhood names as often as a district. Validating a candidate requires an authoritative list of districts, and the project has no documented source for one. Extracting an unvalidated district would put a field into the archive that nothing can check, which is the failure mode REQ-005 exists to prevent. District remains open and is recorded as such.

A one-off `--backfill-province` command fills the column in the existing dimension. Stations still observed daily would acquire a province on the next build in any case; the backfill also covers the ten stations that have left the register and are therefore never rebuilt. It writes only the two new columns and leaves every other value, including `first_seen` and `last_seen`, unchanged.

## Positive consequences

- Regional analysis becomes possible; it is currently blocked outright.
- One derivation, in one reviewed place, so every view reports the same provincial figures.
- No network call, no credential, no service dependency and no unsourced reference data beyond the 81 province names.
- The inferred minority is labelled and measurable rather than invisible.
- An upstream address-format change surfaces as a failed build instead of silently degraded data.

## Negative consequences and trade-offs

- The dimension gains two derived columns, so the archive now mixes observed and derived fields. `province_source` makes the distinction explicit, but the distinction now has to be respected by every consumer.
- Nearest-neighbour inference is not authoritative. It is sound where stations are dense and would be weakest for an isolated station near a provincial border — none exists in the current data, but the method does not guarantee that.
- The province list is held in code. Turkey's provinces change rarely, but a change would require a code edit.
- District remains unavailable, so district-level analysis under REQ-002 stays blocked by a separate, unresolved decision.

## Security, privacy, operational and maintenance implications

No personal data is involved: the derivation reads an address and coordinates that are already stored and already published by the source. No credential, network call or new dependency is introduced; the implementation uses pandas and numpy, both already required.

## Risks

- **A border station could be assigned the wrong province by the fallback.** Mitigation: the fallback currently covers 11 of 17,288 stations, each labelled; a consumer that cannot tolerate inference can filter on `province_source`.
- **The address format could change upstream.** Mitigation: the guard above fails the build rather than absorbing the change.
- **The province list could fall out of date.** Mitigation: a mismatch causes rejection and falls back to the neighbour method, which is visible in the source counts rather than silent.

## Implementation implications

This ADR proposes, and does not authorize: a new module `src/archive/geography.py`; two columns in `DIM_COLUMNS`; a call from `build_station_attributes`; a `--backfill-province` command; and `tests/test_geography.py`. No existing column, file or behaviour is changed, and the collector, the dated daily facts and `data/current/` are untouched.

## History

- 2026-11-29: Drafted and submitted as Proposed. Not accepted; no implementation is authorized by this document.
- 2026-11-29: Accepted following explicit project-owner approval. The implementation was published to `develop` the same day.
