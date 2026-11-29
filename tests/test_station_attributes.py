"""Tests for the source fields retained in the station dimension."""

import pandas as pd
import pytest

from src.archive.daily_archive import DIM_COLUMNS, build_station_attributes
from src.data_loader import normalize_schema
from src.validator import validate_charging_dataset

RETAINED = [
    "service_type",
    "brand",
    "is_green_station",
    "distribution_company_license_no",
    "distribution_company",
]


def payload_row(**overrides):
    row = {
        "sarjIstasyonuNo": "ŞRJ/1",
        "sarjIstasyonuAdi": "Test İstasyonu",
        "sarjIstasyonuIsletmecisi": "Gerçek Kişi Adı",
        "sarjAgiIsletmecisiLisansNo": "ŞH/1",
        "sarjAgiIsletmecisiUnvan": "ZES DİJİTAL TİCARET ANONİM ŞİRKETİ",
        "adres": "Bir Mahallesi Melikgazi / KAYSERİ",
        "hizmetSekli": "HALKA_ACIK",
        "marka": "zes",
        "olumluGorusVerenDagitimSirketiLisansNo": "ED/1",
        "olumluGorusVerenDagitimSirketiLisansUnvani": "Başkent Elektrik Dağıtım Anonim Şirketi",
        "enlem": 38.7,
        "boylam": 35.5,
        "yesilSarjIstasyonuMu": "EVET",
        "dagitimSirketiOlumluGorusBelgeNumarasi": "B-1",
        "soketNo": "1",
        "soketTipi": "DC",
        "soketTuru": "CCS2",
        "soketGucu": 180,
    }
    row.update(overrides)
    return row


def attributes_from(rows):
    frame, _ = normalize_schema(pd.DataFrame(rows))
    frame, _ = validate_charging_dataset(frame)
    return build_station_attributes(frame)


def test_retained_fields_reach_the_dimension():
    attributes = attributes_from([payload_row()]).iloc[0]
    assert attributes["service_type"] == "HALKA_ACIK"
    assert attributes["brand"] == "zes"
    assert attributes["is_green_station"] == "EVET"
    assert attributes["distribution_company"] == "Başkent Elektrik Dağıtım Anonim Şirketi"
    assert attributes["distribution_company_license_no"] == "ED/1"


def test_values_are_stored_as_the_source_gives_them():
    """No mapping to booleans or title case; the archive records what was published."""
    attributes = attributes_from([payload_row(hizmetSekli="OZEL", yesilSarjIstasyonuMu="HAYIR", marka="VOLTRUN")]).iloc[0]
    assert attributes["service_type"] == "OZEL"
    assert attributes["is_green_station"] == "HAYIR"
    assert attributes["brand"] == "VOLTRUN"


def test_the_personal_data_field_is_still_not_among_the_attributes():
    attributes = attributes_from([payload_row()])
    assert "sarjIstasyonuIsletmecisi" not in attributes.columns
    assert not attributes.apply(lambda col: col.astype(str).str.contains("Gerçek Kişi", na=False).any()).any()


def test_the_document_number_is_deliberately_not_retained():
    """An identifier with no analytical use stays out of the dimension."""
    attributes = attributes_from([payload_row()])
    assert "dagitimSirketiOlumluGorusBelgeNumarasi" not in attributes.columns
    assert not (attributes == "B-1").any().any()


def test_a_payload_without_the_new_fields_still_builds():
    """An older or partial payload must not break the build; the columns stay empty."""
    row = payload_row()
    for key in ("hizmetSekli", "marka", "yesilSarjIstasyonuMu",
                "olumluGorusVerenDagitimSirketiLisansNo", "olumluGorusVerenDagitimSirketiLisansUnvani"):
        row.pop(key)

    attributes = attributes_from([row])
    assert len(attributes) == 1
    for column in RETAINED:
        assert column in attributes.columns
        assert pd.isna(attributes.iloc[0][column])


def test_every_retained_field_is_declared_in_the_dimension_schema():
    for column in RETAINED:
        assert column in DIM_COLUMNS


def test_two_sockets_of_one_station_do_not_duplicate_the_station():
    rows = [payload_row(soketNo="1"), payload_row(soketNo="2", soketTipi="AC", soketGucu=22)]
    attributes = attributes_from(rows)
    assert len(attributes) == 1
    assert attributes.iloc[0]["service_type"] == "HALKA_ACIK"
