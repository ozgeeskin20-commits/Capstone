# Daily archive: format, comparison and recovery

This hardening keeps GitHub Actions + CSV/Pandas + Streamlit. It adds no database, storage account or paid service. The two-branch workflow and existing ADR statuses are unchanged.

## Observation date

The date comes from the collector manifest's timezone-aware collection timestamp converted to Europe/Istanbul, not the build time. Missing, malformed, timezone-free and future timestamps are rejected. Builds older than the latest archived day are rejected to protect `last_seen`; a historical rebuild must be performed separately in date order.

## Files and compatibility

| Path | Grain and purpose |
| --- | --- |
| `daily/YYYY-MM-DD.csv.gz` | One row per station observed that day: socket counts, numeric power sum, quality counters and that day's operator license/title. |
| `power/YYYY-MM-DD.csv.gz` | Counts by observed operator, normalized AC/DC/conflicting/unknown type and exact numeric source power value; missing/ambiguous power remains NA. |
| `daily/YYYY-MM-DD.manifest.json` | Observation time, source identity, compressed file hashes and row counts for daily and power files. |
| `stations_dim.csv` | Latest attributes and first/last observed dates, not a versioned attribute history. |
| `daily_totals.csv` | One summary per observed day, with unknown/conflicting counts and source identity. |
| `../current/sockets_latest.csv` and `manifest.json` | Latest socket-level observation and derived CSV integrity metadata. |

The first five station fact columns remain compatible. New files append `conflicting_socket_count`, `unknown_socket_count`, `excluded_power_socket_count`, `missing_power_socket_count`, `operator_license_no` and `operator_name`.

`socket_count = ac_socket_count + dc_socket_count + conflicting_socket_count + unknown_socket_count`

Identical duplicates count once. Conflicting types are a separate category. Conflicting numeric powers are excluded from sums and counted separately. A socket claimed by multiple stations, or conflicting station attributes within an observation, prevents publication rather than choosing an arbitrary row. Socketless stations are retained.

Names containing `_kw` are preserved for compatibility; the source unit is not verified. There is no MW conversion or physical commissioning claim. Missing power is not measured zero: sums cover known unambiguous numeric values, with missing/excluded counts alongside them.

Legacy daily files remain readable but are marked as lacking checksums. Legacy current manifests are structurally/count validated and cannot claim checksum verification. Old operator history or power levels are not filled using today's data. Existing historical files are not rewritten; new fields begin with the next successful new-format observation.

## Validation and same-day policy

The raw JSON checksum is checked before derivation. New current CSVs carry their own `csv_sha256` and byte count. `source_sha256` identifies the raw JSON, a different object.

Existing collector validation is retained. Archive publication additionally compares station count with the previous observed day. `MAX_STATION_DROP_FRACTION` defaults to `0.10`: larger drops are held for review and the previous bundle is retained. This configurable engineering threshold is not proof of completeness or physical closures; investigate the source before adjusting it.

A different source observation for an existing day is rejected unless an operator explicitly uses `python -m src.archive.daily_archive --allow-revision`. Inspect and publish the complete revision together; Git versions retain the previous bundle. Same-source rebuilds produce deterministic dated gzip files.

`python -m src.archive.daily_archive --check-today` is read-only. It prints `true` only when today's dated files, hashes/counts and current CSV verify. The workflow checks it before collection. This is not a cross-machine distributed lock: scheduled/manual workflow runs share the existing concurrency group; independent writers must not target the same checkout.

## Read-only dashboard and historical comparison

The dashboard defaults to reading stored observations, including stale data. It does not enable live collection, even when refresh is clicked or no file exists. Both documented live opt-in flags are required for authorized local collection. New repository files invalidate cached session data; freshness is based on observation time.

The historical tab uses an outer join on stable station ID. New and no-longer-observed IDs are retained. A missing calendar day is NA, not zero. The comparison covers all stations; current-observation sidebar filters are explicitly not applied. Legacy operator fields remain missing. Observation dates are not installation/closure dates, and history before collection began cannot be recovered from the current snapshot.

## Publication, recovery and remaining limits

All outputs are staged and read back before publication. Ordinary replacement errors roll back already replaced files. Individual replacements are atomic, not a filesystem-wide crash-atomic transaction. The workflow publishes the completed archive/current bundle in one Git commit. New-format current CSVs with mismatched manifests are rejected.

After a process/power interruption, preserve the failed bundle for diagnosis and restore both `data/archive/` and `data/current/` from the same last successful Git commit in a separate clean checkout. Verify hashes/counts before replacing deployed data. Never combine files from different commits or relabel yesterday's data to fill a gap.

The existing 11:40 Turkey-time target is unchanged. This work does not publish code, change account settings, clean old raw backups or rewrite Git history. Pilot the format and monitor missing days, packed repository growth and backup/restore. The old 23 MB/year estimate covers only compact daily facts, not the whole repository or a reliability guarantee.
