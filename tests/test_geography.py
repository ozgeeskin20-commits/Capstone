"""Tests for province derivation."""

import numpy as np
import pandas as pd
import pytest

from src.archive import geography
from src.archive.geography import add_province, coverage, province_from_address


def station(station_id, address, latitude, longitude):
    return {"station_id": station_id, "address": address, "latitude": latitude, "longitude": longitude}


def test_province_is_read_from_the_end_of_the_address():
    assert province_from_address("Anadolu Mahallesi No:1292 Arnavutköy / İSTANBUL") == "İSTANBUL"
    assert province_from_address("Müftü Mahallesi No:32/A Ilgın / KONYA") == "KONYA"


def test_building_number_slashes_do_not_confuse_the_split():
    """Addresses carry slashes in door numbers; only the final one separates the province."""
    assert province_from_address("4. Temmuz Mahallesi No:29/1 Karamürsel / KOCAELİ") == "KOCAELİ"
    assert province_from_address("Kazım Dirik Mahallesi 367/7 Sokağı No:14/1 Bornova / İZMİR") == "İZMİR"


def test_text_that_is_not_a_province_is_rejected_rather_than_invented():
    assert province_from_address("Camiatik Mahallesi 22 Sokağı No:7/C ( Ada: - , Pafta: - )") is None
    assert province_from_address("Bir Mahallesi / NOSUCHPLACE") is None
    assert province_from_address("no slash here at all") is None
    assert province_from_address(None) is None
    assert province_from_address(float("nan")) is None


def test_addresses_resolve_without_touching_coordinates():
    frame = pd.DataFrame(
        [
            station("A", "Bir Mahallesi Çankaya / ANKARA", 39.9, 32.8),
            station("B", "İki Mahallesi Kadıköy / İSTANBUL", 41.0, 29.0),
        ]
    )
    result = add_province(frame)
    assert list(result["province"]) == ["ANKARA", "İSTANBUL"]
    assert set(result["province_source"]) == {"address"}
    assert coverage(result) == {"address": 2, "nearest": 0, "unresolved": 0}


def test_parcel_style_address_falls_back_to_the_nearest_known_station():
    frame = pd.DataFrame(
        [
            station("A", "Bir Mahallesi Çankaya / ANKARA", 39.9000, 32.8000),
            station("B", "İki Mahallesi Kadıköy / İSTANBUL", 41.0000, 29.0000),
            station("C", "Üç Sokağı No:21 ( Ada: - , Pafta: - )", 39.9010, 32.8010),
        ]
    )
    result = add_province(frame).set_index("station_id")
    assert result.loc["C", "province"] == "ANKARA"
    assert result.loc["C", "province_source"] == "nearest"


def test_source_column_marks_which_values_were_inferred():
    """An analysis must be able to exclude inferred provinces; the label makes that possible."""
    frame = pd.DataFrame(
        [
            station("A", "Bir Mahallesi Çankaya / ANKARA", 39.9, 32.8),
            station("C", "Üç Sokağı No:21 ( Ada: - )", 39.91, 32.81),
        ]
    )
    result = add_province(frame)
    assert coverage(result) == {"address": 1, "nearest": 1, "unresolved": 0}


def test_a_widespread_address_failure_stops_the_build():
    """Thousands of neighbour-derived provinces would hide an upstream format change."""
    rows = [station(str(i), "no province here", 39.9, 32.8) for i in range(200)]
    rows.append(station("ok", "Bir Mahallesi Çankaya / ANKARA", 39.9, 32.8))
    with pytest.raises(ValueError, match="address format may have changed"):
        add_province(pd.DataFrame(rows))


def test_a_handful_of_failures_is_tolerated_rather_than_fatal():
    """The real register carries a few parcel-style addresses; those must not stop a build."""
    rows = [station(f"ok{i}", "Bir Mahallesi Çankaya / ANKARA", 39.9, 32.8) for i in range(60)]
    rows += [station(f"bad{i}", "No:21 ( Ada: - )", 39.9, 32.8) for i in range(5)]
    result = add_province(pd.DataFrame(rows))
    assert coverage(result) == {"address": 60, "nearest": 5, "unresolved": 0}


def test_station_without_coordinates_stays_unresolved_rather_than_guessed():
    frame = pd.DataFrame(
        [
            station("A", "Bir Mahallesi Çankaya / ANKARA", 39.9, 32.8),
            station("C", "Üç Sokağı No:21 ( Ada: - )", np.nan, np.nan),
        ]
    )
    result = add_province(frame).set_index("station_id")
    assert pd.isna(result.loc["C", "province"])
    assert coverage(result.reset_index())["unresolved"] == 1


def test_empty_frame_returns_the_columns_without_failing():
    result = add_province(pd.DataFrame(columns=["station_id", "address", "latitude", "longitude"]))
    assert list(geography.PROVINCE_COLUMNS) == ["province", "province_source"]
    assert result.empty
    assert "province" in result.columns


def test_undotted_spelling_resolves_to_the_canonical_name():
    """A source writing KAYSERI or AFYONKARAHISAR means the same province."""
    assert province_from_address("Bir Mahallesi Melikgazi / KAYSERI") == "KAYSERİ"
    assert province_from_address("Bir Mahallesi / AFYONKARAHISAR") == "AFYONKARAHİSAR"
    assert province_from_address("Bir Mahallesi / Istanbul") == "İSTANBUL"


def test_the_province_list_holds_the_eighty_one_provinces():
    assert len(geography.PROVINCES) == 81
    for name in ("İSTANBUL", "KAYSERİ", "ŞANLIURFA", "AFYONKARAHİSAR", "IĞDIR"):
        assert name in geography.PROVINCES
