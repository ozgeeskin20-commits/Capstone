"""
Tests for describe_active_filters, the scope banner shown on analysis pages.

The banner is the only thing standing between a filtered page and a reader who
believes they are looking at the whole Turkish market, so the cases that matter
most here are the negative ones: an untouched control must never be reported as
a restriction, or the warning becomes noise and stops being read.
"""

from src.dashboard_controller import describe_active_filters


MIN_POWER = 6.0
MAX_POWER = 3266.0


def _describe(**overrides):
    kwargs = dict(
        selected_operators=[],
        selected_type="Tümü",
        power_range=(MIN_POWER, MAX_POWER),
        min_power=MIN_POWER,
        max_power=MAX_POWER,
        selected_provinces=[],
        selected_service_types=[],
        selected_green="Tümü",
        selected_brands=[],
    )
    kwargs.update(overrides)
    return describe_active_filters(**kwargs)


def test_untouched_filters_describe_nothing():
    """Default state must yield no labels, so no page shows a scope warning."""
    assert _describe() == []


def test_full_width_power_range_is_not_a_restriction():
    """A slider still spanning the observed range has not narrowed anything."""
    assert _describe(power_range=(MIN_POWER, MAX_POWER)) == []


def test_narrowed_power_range_is_reported():
    labels = _describe(power_range=(150.0, 500.0))
    assert labels == ["Güç: 150–500 kW*"]


def test_power_range_reported_when_only_one_end_moves():
    assert _describe(power_range=(50.0, MAX_POWER)) == [f"Güç: 50–{MAX_POWER:g} kW*"]
    assert _describe(power_range=(MIN_POWER, 150.0)) == [f"Güç: {MIN_POWER:g}–150 kW*"]


def test_degenerate_power_bounds_never_report():
    """When every socket shares one power value the slider cannot restrict."""
    assert _describe(power_range=(50.0, 50.0), min_power=50.0, max_power=50.0) == []


def test_current_type_reported_only_when_not_all():
    assert _describe(selected_type="Tümü") == []
    assert _describe(selected_type="DC") == ["Akım Türü: DC"]


def test_green_reported_only_when_not_all():
    assert _describe(selected_green="Tümü") == []
    assert _describe(selected_green="EVET") == ["Yeşil Şarj: EVET"]


def test_short_selection_is_named():
    assert _describe(selected_service_types=["OZEL"]) == ["Hizmet Şekli: OZEL"]
    assert _describe(selected_operators=["ZES", "Trugo"]) == ["Operatör: ZES, Trugo"]


def test_long_selection_is_counted_not_listed():
    """A banner must stay one line, so many values collapse to a count."""
    assert _describe(selected_operators=["A", "B", "C"]) == ["Operatör: 3 seçim"]


def test_provinces_name_up_to_three():
    assert _describe(selected_provinces=["İSTANBUL", "ANKARA", "İZMİR"]) == [
        "İl: İSTANBUL, ANKARA, İZMİR"
    ]
    assert _describe(selected_provinces=["İSTANBUL", "ANKARA", "İZMİR", "BURSA"]) == [
        "İl: 4 seçim"
    ]


def test_labels_keep_control_order():
    """Order follows the filter bar so a reader can map a label to a control."""
    labels = _describe(
        selected_operators=["ZES"],
        selected_provinces=["İSTANBUL"],
        selected_service_types=["HALKA_ACIK"],
        selected_green="EVET",
        selected_brands=["Marka A"],
        selected_type="DC",
        power_range=(50.0, 150.0),
    )
    assert labels == [
        "Operatör: ZES",
        "İl: İSTANBUL",
        "Hizmet Şekli: HALKA_ACIK",
        "Yeşil Şarj: EVET",
        "Marka: Marka A",
        "Akım Türü: DC",
        "Güç: 50–150 kW*",
    ]


def test_none_values_are_tolerated():
    """Session state can hand back None for a control never rendered."""
    assert describe_active_filters() == []
    assert _describe(selected_operators=None, selected_provinces=None) == []
    assert _describe(power_range=None) == []


def test_public_only_scope_is_describable():
    """The case the competition page was changed for: public-market-only view."""
    assert _describe(selected_service_types=["HALKA_ACIK"]) == [
        "Hizmet Şekli: HALKA_ACIK"
    ]
