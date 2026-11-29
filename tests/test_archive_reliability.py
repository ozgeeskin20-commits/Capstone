"""Regression tests exercise production functions, not copied excerpts."""

import gzip
import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from src.archive import daily_archive as archive, history
from src.validator import validate_charging_dataset
from tests.test_daily_archive import archive_env, make_payload, write_snapshot


def build(data_dir, day=26, **kwargs):
    return archive.build_archive(data_dir, now=datetime(2026, 11, day, 23, tzinfo=timezone.utc), **kwargs)


def test_observation_date_survives_midnight_build(archive_env):
    data_dir, out_dir = archive_env
    write_snapshot(data_dir, make_payload(20), "20261125_205800_before_midnight")
    result = build(data_dir)
    assert result["date"] == "2026-11-25"
    assert (out_dir / "daily" / "2026-11-25.csv.gz").exists()
    assert not (out_dir / "daily" / "2026-11-26.csv.gz").exists()


def test_istanbul_next_day_is_derived_from_observation(archive_env):
    data_dir, _ = archive_env
    write_snapshot(data_dir, make_payload(20), "20261125_210100_after_midnight")
    assert build(data_dir)["date"] == "2026-11-26"


@pytest.mark.parametrize("timestamp", [None, "not-a-time", "2026-11-25T20:58:00", "2026-12-25T20:58:00Z"])
def test_invalid_or_future_timestamp_does_not_publish(archive_env, timestamp):
    data_dir, out_dir = archive_env
    write_snapshot(data_dir, make_payload(20), "20261125_120000_a")
    path = data_dir / "latest_manifest.json"
    meta = json.loads(path.read_text())
    meta["timestamp_utc"] = timestamp
    path.write_text(json.dumps(meta))
    with pytest.raises(ValueError):
        build(data_dir)
    assert not (out_dir / "daily_totals.csv").exists()


def test_operator_history_is_kept_per_day(archive_env):
    data_dir, out_dir = archive_env
    payload = make_payload(20)
    write_snapshot(data_dir, payload, "20261125_120000_a")
    build(data_dir, 25)
    payload["data"][1]["sarjAgiIsletmecisiUnvan"] = "Changed operator"
    payload["data"][1]["sarjAgiIsletmecisiLisansNo"] = "CHANGED"
    payload["data"][1]["soketler"][0]["soketGucu"] = 240
    write_snapshot(data_dir, payload, "20261126_120000_b")
    build(data_dir)
    old = history.read_day("2026-11-25", out_dir).set_index("station_id")
    new = history.read_day("2026-11-26", out_dir).set_index("station_id")
    assert old.loc["1", "operator_name"] == "Operator 1"
    assert new.loc["1", "operator_name"] == "Changed operator"
    powers = history.read_power_day("2026-11-26", out_dir)
    assert ((powers["operator_license_no"] == "CHANGED") & (powers["power_kw"] == 240)).any()
    assert not (history.read_power_day("2026-11-25", out_dir)["power_kw"] == 240).any()


def test_backdated_build_preserves_dimension_and_totals(archive_env):
    data_dir, out_dir = archive_env
    write_snapshot(data_dir, make_payload(20), "20261126_120000_b")
    build(data_dir)
    before = (out_dir / "stations_dim.csv").read_bytes()
    write_snapshot(data_dir, make_payload(20), "20261125_120000_a")
    with pytest.raises(ValueError, match="Backdated"):
        build(data_dir)
    assert (out_dir / "stations_dim.csv").read_bytes() == before


def test_dimension_itself_rejects_a_regressing_last_seen(tmp_path):
    dim = tmp_path / "dim.csv"
    attributes = pd.DataFrame([{"station_id": "001", "operator_name": "A"}])
    archive.update_dimension(attributes, "2026-11-26", dim).to_csv(dim, index=False)
    with pytest.raises(ValueError, match="last_seen"):
        archive.update_dimension(attributes, "2026-11-25", dim)


def test_relative_count_drop_preserves_previous_bundle(archive_env):
    data_dir, out_dir = archive_env
    write_snapshot(data_dir, make_payload(100), "20261125_120000_a")
    build(data_dir, 25)
    before = (out_dir / "daily_totals.csv").read_bytes()
    write_snapshot(data_dir, make_payload(86), "20261126_120000_b")
    with pytest.raises(ValueError, match="quality threshold"):
        build(data_dir)
    assert (out_dir / "daily_totals.csv").read_bytes() == before
    assert not (out_dir / "daily" / "2026-11-26.csv.gz").exists()


def test_conflicting_unknown_and_duplicate_sockets_are_order_independent():
    rows = [
        {"station_id": "001", "socket_id": "A", "socket_type": "DC", "socket_sub_type": "AC_TYPE2", "power_kw": 22},
        {"station_id": "001", "socket_id": "B", "socket_type": "Unknown", "power_kw": 30},
        {"station_id": "001", "socket_id": "C", "socket_type": "AC", "power_kw": 11},
        {"station_id": "001", "socket_id": "C", "socket_type": "AC", "power_kw": 22},
    ]
    frame, _ = validate_charging_dataset(pd.DataFrame(rows + rows[:1]))
    forward = archive.build_station_facts(frame)
    reverse = archive.build_station_facts(frame.iloc[::-1])
    pd.testing.assert_frame_equal(forward, reverse)
    row = forward.iloc[0]
    assert row["socket_count"] == 3
    assert row["ac_socket_count"] == 1
    assert row["dc_socket_count"] == 0
    assert row["conflicting_socket_count"] == 1
    assert row["unknown_socket_count"] == 1
    assert row["excluded_power_socket_count"] == 1
    assert row["total_power_kw"] == 52


def test_raw_checksum_mismatch_is_rejected(archive_env):
    data_dir, out_dir = archive_env
    write_snapshot(data_dir, make_payload(20), "20261125_120000_a")
    source = next(data_dir.glob("*.json.gz"))
    source.write_bytes(gzip.compress(b'{"data":[]}'))
    with pytest.raises(ValueError, match="checksum"):
        build(data_dir)
    assert not out_dir.exists()


def test_idempotent_bundle_and_guard_detect_tampering(archive_env):
    data_dir, out_dir = archive_env
    write_snapshot(data_dir, make_payload(20), "20261125_120000_a")
    result = build(data_dir, 25)
    path = out_dir / "daily" / "2026-11-25.csv.gz"
    before = path.read_bytes()
    build(data_dir, 25)
    assert path.read_bytes() == before
    assert archive.archive_is_complete("2026-11-25")
    path.write_bytes(before + b"tampered")
    assert not archive.archive_is_complete("2026-11-25")
    with pytest.raises(ValueError, match="checksum"):
        history.read_day("2026-11-25", out_dir)
    assert result["current_snapshot"]["csv_sha256"]


def test_publish_error_rolls_back_previous_bundle(archive_env, monkeypatch):
    data_dir, out_dir = archive_env
    write_snapshot(data_dir, make_payload(20), "20261125_120000_a")
    build(data_dir, 25)
    before = (out_dir / "daily_totals.csv").read_bytes()
    current_before = archive.repo_snapshot.SNAPSHOT_PATH.read_bytes()
    write_snapshot(data_dir, make_payload(21), "20261126_120000_b")
    original_replace = archive.os.replace

    def fail_totals(source, target):
        if target == archive.TOTALS_PATH:
            raise OSError("simulated publication failure")
        return original_replace(source, target)

    monkeypatch.setattr(archive.os, "replace", fail_totals)
    with pytest.raises(OSError, match="simulated"):
        build(data_dir)
    assert (out_dir / "daily_totals.csv").read_bytes() == before
    assert archive.repo_snapshot.SNAPSHOT_PATH.read_bytes() == current_before
    assert not (out_dir / "daily" / "2026-11-26.csv.gz").exists()
