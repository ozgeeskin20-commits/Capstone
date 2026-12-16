"""Tests for period entry/exit analysis over the dated archive."""

import pandas as pd
import pytest

from src.station_lifecycle import (
    ATTRIBUTE_COLUMNS,
    available_days,
    compute_period_lifecycle,
    station_power_tier,
)

DAYS = ["2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28"]


def write_day(daily_dir, day, rows):
    """Writes one day's station facts the way the archive builder does."""
    frame = pd.DataFrame(
        rows,
        columns=["station_id", "socket_count", "ac_socket_count", "dc_socket_count", "total_power_kw"],
    )
    frame.to_csv(daily_dir / f"{day}.csv.gz", index=False, compression="gzip")


def station(station_id, first_seen, last_seen, province="KAYSERİ", operator="A Enerji", service="HALKA_ACIK"):
    return {
        "station_id": station_id,
        "station_name": f"İstasyon {station_id}",
        "operator_name": operator,
        "province": province,
        "service_type": service,
        "is_green_station": "EVET",
        "brand": "a",
        "first_seen": first_seen,
        "last_seen": last_seen,
    }


@pytest.fixture
def archive(tmp_path):
    """
    A four-day archive.

    S1, S2  present from the first day   -> opening population, never 'added'
    S3      appears on day 2             -> an entry
    S4      appears on day 3             -> an entry
    S5      present day 1, gone after    -> an exit
    """
    daily = tmp_path / "daily"
    daily.mkdir()

    write_day(daily, DAYS[0], [("S1", 2, 1, 1, 100.0), ("S2", 1, 1, 0, 22.0), ("S5", 2, 0, 2, 360.0)])
    write_day(daily, DAYS[1], [("S1", 2, 1, 1, 100.0), ("S2", 1, 1, 0, 22.0), ("S3", 4, 0, 4, 720.0)])
    write_day(daily, DAYS[2], [("S1", 2, 1, 1, 100.0), ("S2", 1, 1, 0, 22.0), ("S3", 4, 0, 4, 720.0),
                               ("S4", 1, 1, 0, 11.0)])
    write_day(daily, DAYS[3], [("S1", 2, 1, 1, 100.0), ("S2", 1, 1, 0, 22.0), ("S3", 4, 0, 4, 720.0),
                               ("S4", 1, 1, 0, 11.0)])

    dim = pd.DataFrame(
        [
            station("S1", DAYS[0], DAYS[3]),
            station("S2", DAYS[0], DAYS[3], province="ANKARA"),
            station("S3", DAYS[1], DAYS[3], operator="B Şarj"),
            station("S4", DAYS[2], DAYS[3], province="ANKARA", service="OZEL"),
            station("S5", DAYS[0], DAYS[0]),
        ],
        columns=ATTRIBUTE_COLUMNS,
    )
    return daily, dim


def run(archive, start, end):
    daily, dim = archive
    return compute_period_lifecycle(start, end, dim_df=dim, daily_dir=daily)


def test_available_days_are_sorted(archive):
    daily, _ = archive
    assert available_days(daily) == DAYS


def test_opening_population_is_not_counted_as_added(archive):
    """Stations present on the archive's first day were not built that day."""
    result = run(archive, DAYS[0], DAYS[3])
    summary = result["summary"]
    assert summary["baseline_excluded"] == 3  # S1, S2, S5
    assert summary["added_count"] == 2  # only S3 and S4
    assert set(result["added"]["station_id"]) == {"S3", "S4"}


def test_station_still_present_on_the_last_day_is_not_an_exit(archive):
    result = run(archive, DAYS[0], DAYS[3])
    assert result["summary"]["removed_count"] == 1
    assert list(result["removed"]["station_id"]) == ["S5"]


def test_counts_reconcile_with_the_observed_population(archive):
    """Opening count plus entries minus exits must equal the closing count."""
    daily, dim = archive
    opening = len(pd.read_csv(daily / f"{DAYS[0]}.csv.gz"))
    closing = len(pd.read_csv(daily / f"{DAYS[3]}.csv.gz"))
    summary = run(archive, DAYS[0], DAYS[3])["summary"]
    assert opening + summary["added_count"] - summary["removed_count"] == closing


def test_power_profile_of_entering_stations(archive):
    summary = run(archive, DAYS[0], DAYS[3])["summary"]
    assert summary["added_total_power_kw"] == pytest.approx(731.0)  # 720 + 11
    assert summary["power_min_kw"] == pytest.approx(11.0)
    assert summary["power_max_kw"] == pytest.approx(720.0)
    assert summary["added_socket_count"] == 5
    assert summary["added_dc_socket_count"] == 4


def test_a_narrower_range_reports_only_its_own_entries(archive):
    result = run(archive, DAYS[2], DAYS[3])
    assert result["summary"]["added_count"] == 1
    assert list(result["added"]["station_id"]) == ["S4"]
    assert result["summary"]["removed_count"] == 0


def test_power_comes_from_the_last_day_the_station_was_seen(tmp_path):
    """A station that entered and left inside the range keeps the capacity it had."""
    daily = tmp_path / "daily"
    daily.mkdir()
    write_day(daily, DAYS[0], [("S1", 1, 1, 0, 22.0)])
    write_day(daily, DAYS[1], [("S1", 1, 1, 0, 22.0), ("S9", 2, 0, 2, 180.0)])
    write_day(daily, DAYS[2], [("S1", 1, 1, 0, 22.0)])

    dim = pd.DataFrame(
        [station("S1", DAYS[0], DAYS[2]), station("S9", DAYS[1], DAYS[1])],
        columns=ATTRIBUTE_COLUMNS,
    )
    result = compute_period_lifecycle(DAYS[0], DAYS[2], dim_df=dim, daily_dir=daily)

    assert result["summary"]["added_count"] == 1
    assert result["summary"]["removed_count"] == 1
    assert result["added"].iloc[0]["total_power_kw"] == pytest.approx(180.0)


def test_breakdowns_group_the_entering_stations(archive):
    result = run(archive, DAYS[0], DAYS[3])
    operators = result["by_operator"].set_index("Operatör")["Istasyon"]
    assert operators["B Şarj"] == 1
    assert operators["A Enerji"] == 1

    provinces = result["by_province"].set_index("İl")["Istasyon"]
    assert provinces["ANKARA"] == 1

    services = result["by_service_type"].set_index("Hizmet Şekli")["Istasyon"]
    assert services["HALKA_ACIK"] == 1
    assert services["OZEL"] == 1


def test_power_tiers_keep_their_order(archive):
    tiers = run(archive, DAYS[0], DAYS[3])["by_power_tier"]
    assert list(tiers["Güç Segmenti"]) == ["≤ 22 kW", "≥ 500 kW"]
    assert tiers["Istasyon"].sum() == 2


def test_station_power_tier_boundaries():
    assert station_power_tier(22.0) == "≤ 22 kW"
    assert station_power_tier(22.1) == "> 22 – < 50 kW"
    assert station_power_tier(50.0) == "50 – < 150 kW"
    assert station_power_tier(150.0) == "150 – < 500 kW"
    assert station_power_tier(500.0) == "≥ 500 kW"
    assert station_power_tier(None) == "Güç Bilgisi Yok"


def test_missing_archive_returns_empty_result(tmp_path):
    empty = tmp_path / "nothing"
    result = compute_period_lifecycle(DAYS[0], DAYS[1], dim_df=pd.DataFrame(), daily_dir=empty)
    assert result["summary"]["added_count"] == 0
    assert result["added"].empty


def test_reversed_range_returns_nothing_rather_than_failing(archive):
    result = run(archive, DAYS[3], DAYS[0])
    assert result["summary"]["added_count"] == 0
