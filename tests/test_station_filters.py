"""Tests for the station-level dashboard filters (province, service type, green, brand)."""

import pandas as pd
import pytest

from src.dashboard_controller import filter_dataset

MIN_POWER = 11.0
MAX_POWER = 360.0


def socket(station_id, province, service, green, brand, power, s_type="DC", operator="A Enerji"):
    return {
        "station_id": station_id,
        "socket_id": f"{station_id}-1",
        "operator_name": operator,
        "province_name": province,
        "service_type": service,
        "is_green_station": green,
        "brand": brand,
        "socket_type_normalized": s_type,
        "power_kw_normalized": power,
    }


@pytest.fixture
def dataset():
    return pd.DataFrame(
        [
            socket("S1", "İstanbul", "HALKA_ACIK", "EVET", "zes", 180.0),
            socket("S2", "İstanbul", "OZEL", "HAYIR", "Trugo", 22.0, s_type="AC"),
            socket("S3", "Ankara", "HALKA_ACIK", "HAYIR", "zes", 360.0),
            socket("S4", "Kayseri", "OZEL", "EVET", "VOLTUP", 11.0, s_type="AC"),
        ]
    )


def run(dataset, **kwargs):
    defaults = dict(
        validated_df=dataset,
        filter_all_ops=True,
        selected_operators=[],
        selected_type="Tümü",
        power_range=(MIN_POWER, MAX_POWER),
        min_power=MIN_POWER,
        max_power=MAX_POWER,
    )
    defaults.update(kwargs)
    return filter_dataset(**defaults)[0]


def test_no_selection_leaves_everything_in_scope(dataset):
    """An untouched filter must never narrow the result."""
    assert len(run(dataset)) == 4
    assert len(run(dataset, selected_provinces=[], selected_service_types=[], selected_brands=[])) == 4


def test_province_filter(dataset):
    result = run(dataset, selected_provinces=["İstanbul"])
    assert set(result["station_id"]) == {"S1", "S2"}


def test_several_provinces_are_combined(dataset):
    result = run(dataset, selected_provinces=["Ankara", "Kayseri"])
    assert set(result["station_id"]) == {"S3", "S4"}


def test_service_type_separates_public_from_private(dataset):
    """The distinction that keeps private fleet stations out of a market figure."""
    public = run(dataset, selected_service_types=["HALKA_ACIK"])
    assert set(public["station_id"]) == {"S1", "S3"}

    private = run(dataset, selected_service_types=["OZEL"])
    assert set(private["station_id"]) == {"S2", "S4"}


def test_green_filter(dataset):
    assert set(run(dataset, selected_green="EVET")["station_id"]) == {"S1", "S4"}
    assert set(run(dataset, selected_green="HAYIR")["station_id"]) == {"S2", "S3"}
    assert len(run(dataset, selected_green="Tümü")) == 4


def test_brand_filter(dataset):
    assert set(run(dataset, selected_brands=["zes"])["station_id"]) == {"S1", "S3"}


def test_filters_combine(dataset):
    result = run(dataset, selected_provinces=["İstanbul"], selected_service_types=["HALKA_ACIK"])
    assert set(result["station_id"]) == {"S1"}


def test_station_filters_combine_with_socket_filters(dataset):
    result = run(dataset, selected_service_types=["HALKA_ACIK"], selected_type="DC")
    assert set(result["station_id"]) == {"S1", "S3"}

    result = run(dataset, selected_service_types=["OZEL"], selected_type="DC")
    assert result.empty


def test_station_filters_do_not_change_the_socket_filter_label(dataset):
    """Selecting a province narrows which stations are in scope, not which sockets qualify."""
    _, socket_active, subtext = filter_dataset(
        validated_df=dataset,
        filter_all_ops=True,
        selected_operators=[],
        selected_type="Tümü",
        power_range=(MIN_POWER, MAX_POWER),
        min_power=MIN_POWER,
        max_power=MAX_POWER,
        selected_provinces=["İstanbul"],
    )
    assert socket_active is False
    assert subtext == "Kayıtlı Tüm İstasyonlar"


def test_missing_column_is_ignored_rather_than_emptying_the_result():
    """An older snapshot without the ADR-004 fields must still render."""
    older = pd.DataFrame(
        [
            {
                "station_id": "S1",
                "socket_id": "S1-1",
                "operator_name": "A Enerji",
                "socket_type_normalized": "DC",
                "power_kw_normalized": 180.0,
            }
        ]
    )
    result = run(older, selected_service_types=["HALKA_ACIK"], selected_provinces=["İstanbul"])
    assert len(result) == 1


def test_unknown_value_selects_nothing_rather_than_everything(dataset):
    assert run(dataset, selected_provinces=["Yok Böyle Bir İl"]).empty
