# ADR-004: Retain five further source fields in the station dimension

- **Status:** Accepted
- **Date proposed:** 2026-11-29
- **Date accepted:** 2026-11-29
- **Decision owner:** Furkan Alım
- **Related requirements:** REQ-001, REQ-002, REQ-005, REQ-013
- **Related ADRs:** ADR-001, which established the dimension; ADR-003, which adds a derived column to it.
- **Related GitHub Issues:** None exists.
- **Approval evidence:** Approved by Özge Eskin on 2026-11-29 in the team WhatsApp group.
- **Supersession references:** None.

## Context and problem statement

The payload publishes fifteen station fields. The dimension retains six of them, excludes one on privacy grounds, and silently discards the rest. An inspection of the 2026-11-25 snapshot shows what is being discarded:

| Field | Observed values |
|---|---|
| `hizmetSekli` | HALKA_AÇIK 13,298; ÖZEL 3,967 |
| `yesilSarjIstasyonuMu` | EVET 8,321; HAYIR 8,944 |
| `marka` | commercial brand, long tail: zes 1,896; Trugo 1,445; VOLTRUN 1,190; eşarj 765; … |
| `olumluGorusVerenDagitimSirketiLisansUnvani` | distribution company: Boğaziçi 2,692; Başkent 2,406; İstanbul Anadolu Yakası 1,731; … |
| `olumluGorusVerenDagitimSirketiLisansNo` | the same company's licence number |
| `dagitimSirketiOlumluGorusBelgeNumarasi` | per-station document number |

The first of these is not an enhancement but a correctness problem. 23% of stations are not publicly accessible. Every station count, operator share and concentration measure the project currently reports mixes publicly accessible stations with private ones, which do not compete in the same market. A reader cannot tell this from the output, and the figures cannot be separated after the fact because the distinguishing field is not stored.

The second point is the one that makes this urgent rather than optional. The archive records only what is written to it. A field not retained today has no history tomorrow, and the raw snapshots are deliberately not kept (ADR-001). Every day these fields go unretained is a day for which they can never be reconstructed — the same reasoning that justified the archive itself.

## Decision drivers

- A reported market figure should describe one market; mixing public and private stations means it does not.
- Retention is irreversible in one direction only: a field kept can be ignored later, a field discarded cannot be recovered.
- REQ-002 asks for analysis by technical attribute, and REQ-013 for change over time; both are served by attributes that already exist in the source and cost nothing to obtain.
- Repository growth must stay proportionate to the value retained.
- Privacy limits already established by ADR-001 must not be relaxed.

## Alternatives considered

**A. Retain nothing further.** No schema change, no growth. Leaves the public/private defect in place and permanently forgoes the history. Rejected.

**B. Retain everything the payload offers.** Simple rule, no judgement needed. Includes a per-station document number with no analytical use, which adds rows of identifier to every future revision of the dimension for nothing. Rejected on proportionality.

**C. Retain the five fields with analytical use; exclude the document number.** Adopted below.

**D. Retain the fields as daily facts rather than dimension attributes.** Correct if the values changed often; a station moving between public and private would then be visible as an event. These attributes change rarely, and the daily facts file is written per day, so this would multiply size for a transition that is unlikely to be frequent. Rejected for now; revisit if transitions are observed.

## Decision and rationale

Adopt alternative C. `service_type`, `brand`, `is_green_station`, `distribution_company_license_no` and `distribution_company` become columns of `data/archive/stations_dim.csv`, mapped through the existing alias table in `src/data_loader.py` so that nothing else in the pipeline changes.

`dagitimSirketiOlumluGorusBelgeNumarasi` is not retained: it identifies a document, supports no analysis the project plans, and would grow the dimension for no return.

Values are stored exactly as published. `service_type` keeps `HALKA_AÇIK` and `ÖZEL`; `is_green_station` keeps `EVET` and `HAYIR` rather than becoming a boolean. The archive records what the source said; interpretation belongs to the analysis, and a mapping applied at write time cannot be undone by a later reader who disagrees with it.

`brand` is the commercial brand, not the hardware manufacturer: the legal entity `ZES DİJİTAL TİCARET ANONİM ŞİRKETİ` publishes the brand `zes`. It is retained because it gives readable labels and reveals where one licence holder operates under more than one brand, not because it says anything about equipment supply. Its capitalisation is inconsistent in the source, so any grouping on it must normalise case; this is recorded as an open item rather than fixed at write time, for the reason above.

## Positive consequences

- Public and private stations can be separated, so market and concentration figures can describe one market and say which.
- Four further analysis dimensions become available at no collection cost: green status, brand, and the distribution company by name and licence.
- The history of all five begins now rather than whenever they are next considered.
- No change to collection, validation, the daily facts, `data/current/` or the dashboard.

## Negative consequences and trade-offs

- The dimension grows by roughly 1 MB, which is also the size of each future revision's delta in the worst case.
- Existing rows gain these columns only when a station is next observed. The ten stations that have already left the register will never carry them, because the raw snapshots they appeared in are not retained. This gap is permanent and should be stated wherever those rows are used.
- Retaining `service_type` makes an existing defect visible rather than fixing it: the dashboard's current figures still mix the two until the analysis is changed to separate them. That change is not proposed here.
- Five more columns is five more things a consumer may misread, `brand` in particular.

## Security, privacy, operational and maintenance implications

None of the five fields can carry a natural person's name. `sarjIstasyonuIsletmecisi` remains excluded and the test suite continues to assert that neither it nor its values appear in the archive. No credential, network call or dependency is introduced.

## Risks

- **`brand` may be read as the equipment manufacturer.** It is not. Mitigation: documented here and in the data dictionary; the field is named `brand`, not `manufacturer`.
- **A station may move between public and private without the archive recording the transition.** Mitigation: the dimension reflects the latest observation; if transitions prove frequent, alternative D becomes the better design and this ADR should be revisited.
- **Inconsistent capitalisation in `brand` could fragment a grouping.** Mitigation: recorded as an open item; normalisation belongs to the analysis layer.

## Implementation implications

This ADR proposes, and does not authorize: five alias entries in `src/data_loader.py`, five entries in `DIM_COLUMNS`, and `tests/test_station_attributes.py`. No existing column is changed or removed, and no other module is touched.

## History

- 2026-11-29: Drafted and submitted as Proposed. Not accepted; no implementation is authorized by this document.
- 2026-11-29: Accepted following explicit project-owner approval. The implementation was published to `develop` the same day. The retained fields carry values from the next successful collection onward.
