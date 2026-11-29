import pandas as pd
import pytest

from src.archive import history


def write_day(root, day, station_ids, counts):
    (root / "daily").mkdir(exist_ok=True)
    pd.DataFrame({
        "station_id": station_ids, "socket_count": counts, "ac_socket_count": counts,
        "dc_socket_count": 0, "total_power_kw": 22,
    }).to_csv(root / "daily" / f"{day}.csv.gz", index=False)


def test_outer_join_preserves_additions_and_absences(tmp_path):
    write_day(tmp_path, "2026-11-25", ["001", "B", "C"], [4, 8, 2])
    write_day(tmp_path, "2026-11-27", ["001", "B", "D"], [6, 8, 4])
    comparison = history.compare_days("2026-11-25", "2026-11-27", tmp_path).set_index("station_id")
    assert comparison["socket_count_change"].to_dict() == {"001": 2, "B": 0, "C": -2, "D": 4}
    assert comparison.loc["C", "observation_status"] == "Son gözlemde görünmüyor"
    assert comparison.loc["D", "observation_status"] == "Yeni görüldü"
    assert comparison["operator_name_old"].isna().all()
    assert not comparison.attrs["checksum_verified"]


def test_duplicate_station_ids_are_rejected(tmp_path):
    write_day(tmp_path, "2026-11-25", ["A", "A"], [1, 1])
    with pytest.raises(ValueError, match="unique"):
        history.read_day("2026-11-25", tmp_path)


def test_missing_days_remain_missing_not_zero(tmp_path):
    write_day(tmp_path, "2026-11-25", ["A"], [1])
    write_day(tmp_path, "2026-11-27", ["A"], [2])
    pd.DataFrame({"date": ["2026-11-25", "2026-11-27"], "station_count": [1, 1], "socket_count": [1, 2]}).to_csv(tmp_path / "daily_totals.csv", index=False)
    series = history.daily_series(tmp_path)
    assert len(series) == 3
    assert pd.isna(series.iloc[1]["station_count"])
    assert not series.iloc[1]["observation_available"]
    with pytest.raises(FileNotFoundError):
        history.compare_days("2026-11-25", "2026-11-26", tmp_path)


def test_dates_must_be_increasing(tmp_path):
    with pytest.raises(ValueError, match="earlier"):
        history.compare_days("2026-11-27", "2026-11-25", tmp_path)
