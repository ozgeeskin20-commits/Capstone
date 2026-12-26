"""
Tests for turning a chart click into a scope filter.

The risk here is not a crash but a wrong narrowing: a click that resolves to the
wrong operator, or that empties every page because the user happened to hit a
province with no infrastructure. Those read as data problems rather than as
interface bugs, so the mapping is pinned down here rather than left to the eye.
"""

import pytest

from src.dashboard_controller import (
    point_value_by_index,
    point_value_by_location,
    selected_filter_values,
)

OPERATORS = ["ZES DİJİTAL TİCARET ANONİM ŞİRKETİ", "Trugo", "Voltrun"]
CODES = {"34": "İstanbul", "6": "Ankara", "29": "Gümüşhane"}


def _event(*points):
    return {"selection": {"points": list(points)}}


# ------------------------------------------------------------------------------
# Resolving a clicked point
# ------------------------------------------------------------------------------
def test_index_resolver_returns_the_full_value_not_the_drawn_label():
    """Bars show shortened operator names; the filter needs the real one."""
    resolve = point_value_by_index(OPERATORS)
    assert resolve({"point_index": 0}) == "ZES DİJİTAL TİCARET ANONİM ŞİRKETİ"


def test_index_resolver_accepts_either_index_key():
    resolve = point_value_by_index(OPERATORS)
    assert resolve({"point_number": 1}) == "Trugo"
    assert resolve({"point_index": 1}) == "Trugo"


@pytest.mark.parametrize("point", [{}, {"point_index": None}, {"point_index": "1"}, {"point_index": -1}, {"point_index": 99}])
def test_index_resolver_rejects_anything_it_cannot_place(point):
    """A figure can hold traces this mapping does not describe."""
    assert point_value_by_index(OPERATORS)(point) is None


def test_index_resolver_rejects_booleans():
    """True is an int in Python and would silently resolve to the second bar."""
    assert point_value_by_index(OPERATORS)({"point_index": True}) is None


def test_location_resolver_pads_codes_on_both_sides():
    resolve = point_value_by_location(CODES)
    assert resolve({"location": "34"}) == "İstanbul"
    assert resolve({"location": "06"}) == "Ankara"
    assert resolve({"location": 6}) == "Ankara"


def test_location_resolver_rejects_unknown_or_absent_codes():
    resolve = point_value_by_location(CODES)
    assert resolve({"location": "99"}) is None
    assert resolve({}) is None


# ------------------------------------------------------------------------------
# Turning a selection into filter values
# ------------------------------------------------------------------------------
def test_click_yields_the_clicked_value():
    event = _event({"point_index": 1})
    assert selected_filter_values(event, point_value_by_index(OPERATORS), OPERATORS) == ["Trugo"]


def test_multiple_points_keep_click_order_without_duplicates():
    event = _event({"point_index": 2}, {"point_index": 0}, {"point_index": 2})
    assert selected_filter_values(event, point_value_by_index(OPERATORS), OPERATORS) == [
        "Voltrun",
        "ZES DİJİTAL TİCARET ANONİM ŞİRKETİ",
    ]


def test_value_outside_the_allowed_set_is_dropped():
    """
    Clicking a province the current data has no rows for must not be written.

    The map's grey base layer covers all 81 provinces, so this is reachable with
    an ordinary click, and writing it would empty every page at once.
    """
    event = _event({"location": "29"})
    allowed = ["İstanbul", "Ankara"]
    assert selected_filter_values(event, point_value_by_location(CODES), allowed) == []


def test_allowed_none_permits_everything():
    event = _event({"location": "29"})
    assert selected_filter_values(event, point_value_by_location(CODES), None) == ["Gümüşhane"]


@pytest.mark.parametrize("event", [None, {}, {"selection": {}}, {"selection": {"points": []}}, {"selection": {"points": None}}])
def test_empty_or_malformed_events_write_nothing(event):
    """
    An empty result tells the caller not to write.

    Streamlit replays the stored selection on every rerun, so an event that
    resolves to nothing must leave a filter the user set deliberately alone
    rather than clearing it.
    """
    assert selected_filter_values(event, point_value_by_index(OPERATORS), OPERATORS) == []


def test_unresolvable_points_do_not_clear_a_deliberate_filter():
    event = _event({"point_index": 404}, {"curve_number": 0})
    assert selected_filter_values(event, point_value_by_index(OPERATORS), OPERATORS) == []


def test_non_dict_points_are_skipped():
    event = {"selection": {"points": ["nonsense", {"point_index": 0}]}}
    assert selected_filter_values(event, point_value_by_index(OPERATORS), OPERATORS) == [
        "ZES DİJİTAL TİCARET ANONİM ŞİRKETİ"
    ]


def test_grouped_bar_traces_share_one_index_mapping():
    """
    A grouped AC/DC bar draws one trace per current type over the same provinces.

    Both traces follow the province order, so a click on either resolves to the
    same province; this is what lets one mapping serve the whole figure.
    """
    provinces = ["İstanbul", "Ankara", "İzmir"]
    resolve = point_value_by_index(provinces)
    ac_click = _event({"curve_number": 0, "point_index": 2})
    dc_click = _event({"curve_number": 1, "point_index": 2})
    assert selected_filter_values(ac_click, resolve, provinces) == ["İzmir"]
    assert selected_filter_values(dc_click, resolve, provinces) == ["İzmir"]


# ------------------------------------------------------------------------------
# Clicking the same thing twice undoes it
# ------------------------------------------------------------------------------
from src.dashboard_controller import toggle_filter_values  # noqa: E402


def test_first_click_sets_the_filter():
    assert toggle_filter_values([], ["Ankara"]) == ["Ankara"]
    assert toggle_filter_values(None, ["Ankara"]) == ["Ankara"]


def test_clicking_the_same_value_again_clears_it():
    """
    The undo route nearest to hand.

    After a click the chart usually collapses to the single bar that was chosen,
    so that bar is closer than the control that set the filter.
    """
    assert toggle_filter_values(["Ankara"], ["Ankara"]) == []


def test_clicking_a_different_value_replaces_rather_than_clears():
    assert toggle_filter_values(["Ankara"], ["İzmir"]) == ["İzmir"]


def test_repeat_click_matches_only_on_the_whole_selection():
    """A click on one of several selected values narrows to it, it does not clear."""
    assert toggle_filter_values(["Ankara", "İzmir"], ["Ankara"]) == ["Ankara"]
    assert toggle_filter_values(["Ankara", "İzmir"], ["Ankara", "İzmir"]) == []


def test_order_matters_so_a_reordered_selection_is_a_new_one():
    assert toggle_filter_values(["Ankara", "İzmir"], ["İzmir", "Ankara"]) == ["İzmir", "Ankara"]


def test_nothing_picked_writes_nothing():
    """None means leave the filter alone; an empty list would clear it."""
    assert toggle_filter_values(["Ankara"], []) is None


def test_current_values_are_compared_as_text():
    """Session state can hold values that are not str after a manual selection."""
    assert toggle_filter_values([34], ["34"]) == []


# ------------------------------------------------------------------------------
# The on-screen hint must not reach a printed report
# ------------------------------------------------------------------------------
from src.report_recorder import ReportCapture  # noqa: E402


def test_click_hint_is_kept_out_of_the_report():
    """
    A printed report has nothing to click, so the hint would be noise in it.

    The hint is rendered as HTML carrying a class the recorder ignores; this
    pins that down, because the hint sits beside source notes that must keep
    reaching the report.
    """
    capture = ReportCapture(page_id="Genel Bakış")
    capture.record_text(
        "markdown",
        '<div class="chart-click-hint">Tıklayınca sayfa o kapsama daralır.</div>',
    )
    capture.record_text("caption", "Kaynak: EPDK · Operatör yüzdeleri pazar payı değildir.")

    assert not any("Tıklayınca" in note for note in capture.notes)
    assert any("Kaynak: EPDK" in note for note in capture.notes)
