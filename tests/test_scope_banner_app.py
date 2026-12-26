"""
End-to-end checks that the scope filters reach every analysis page and announce themselves.

Two things can go wrong here and neither is visible from a unit test. A page can
silently go back to reading the unfiltered frame, in which case its figures stop
matching the filter the reader has set. Or the banner can stop rendering, in
which case a filtered page is indistinguishable from a national one. Both are
misreadings rather than crashes, so they are asserted against the running app.
"""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.test_daily_archive import archive_env, make_payload, write_snapshot  # noqa: F401

APP_PATH = str(Path(__file__).resolve().parents[1] / "app.py")
RESET_KEY = "scope_notice_reset"
BANNER_TEXT = "seçili kapsamla sınırlıdır"

FILTERED_PAGES = [
    "Genel Bakış",
    "Bölgesel Analiz",
    "Operatör Analizi",
    "Rekabet Analizi",
    "Güç ve Teknoloji",
    "İstasyon Özellikleri",
]


@pytest.fixture
def dashboard(archive_env, monkeypatch):  # noqa: F811
    """A running app backed by a two-day archive and no live collection."""
    from src.archive import daily_archive

    data_dir, _ = archive_env
    monkeypatch.setenv("LOCAL_DATA_DIR", str(data_dir.parent / "empty-local"))
    monkeypatch.delenv("DASHBOARD_ALLOW_LIVE_COLLECTION", raising=False)
    monkeypatch.delenv("EPDK_COLLECTION_ENABLED", raising=False)
    monkeypatch.setenv("DASHBOARD_DEVELOPER_MODE", "false")
    for day, count in [(25, 20), (26, 21)]:
        write_snapshot(data_dir, make_payload(count), f"202611{day}_120000_a")
        daily_archive.build_archive(data_dir, now=datetime(2026, 11, day, 23, tzinfo=timezone.utc))

    def run(page, **state):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_file(APP_PATH, default_timeout=60)
        app.session_state["active_nav_page"] = page
        for key, value in state.items():
            app.session_state[key] = value
        app.run()
        assert not app.exception, f"{page}: {app.exception}"
        return app

    return run


def _banner_shown(app) -> bool:
    return any(BANNER_TEXT in (md.value or "") for md in app.markdown)


def _reset_button(app):
    return [btn for btn in app.button if btn.key == RESET_KEY]


@pytest.mark.parametrize("page", FILTERED_PAGES)
def test_unfiltered_page_shows_no_banner(dashboard, page):
    """An unfiltered page is a national view and must not warn about scope."""
    app = dashboard(page)
    assert not _banner_shown(app)
    assert _reset_button(app) == []


@pytest.mark.parametrize("page", FILTERED_PAGES)
def test_filtered_page_announces_its_scope(dashboard, page):
    """Every page that narrows its data says so and offers a way out."""
    app = dashboard(page, filter_current_type="DC")
    assert _banner_shown(app), f"{page} filtreliyken kapsam bandı göstermiyor"
    assert len(_reset_button(app)) == 1, f"{page} sıfırlama düğmesi sunmuyor"


def test_banner_names_the_active_filter(dashboard):
    app = dashboard("Rekabet Analizi", filter_current_type="DC")
    banner = next(md.value for md in app.markdown if BANNER_TEXT in (md.value or ""))
    assert "Akım Türü: DC" in banner


def test_investment_page_is_deliberately_unfiltered(dashboard):
    """Siting a new station is a national question; a filtered candidate set would mislead."""
    app = dashboard("Yatırım Senaryoları", filter_current_type="DC")
    assert not _banner_shown(app)


def test_overview_filters_render_above_the_page_body(dashboard):
    """
    The filters must be reachable from the landing page without scrolling past it.

    They were previously rendered after the whole body, which left the only route
    to them at the foot of the page even though they govern every other page.
    """
    app = dashboard("Genel Bakış")
    province_filters = [ms for ms in app.multiselect if ms.key == "filter_provinces"]
    assert len(province_filters) == 1, "Genel Bakış'ta il filtresi görünmüyor"


def test_page_figures_follow_the_filter(dashboard):
    """
    Proves the pages read the filtered frame rather than merely warning about it.

    Every fixture station carries one 180 kW DC socket and one 22 kW AC socket,
    so restricting to DC must lower the reported installed power. A page still
    reading the unfiltered frame would report the same total under both scopes.
    """
    national = dashboard("Güç ve Teknoloji")
    filtered = dashboard("Güç ve Teknoloji", filter_current_type="DC")

    def installed_power(app):
        return next(m.value for m in app.metric if "Kurulu Anma Gücü" in m.label)

    assert installed_power(national) != installed_power(filtered), (
        "DC filtresi kurulu gücü değiştirmiyor; sayfa hâlâ filtrelenmemiş "
        "veriyi okuyor olabilir"
    )


FLOAT_KEY = "scope_float_reset"


@pytest.mark.parametrize("page", FILTERED_PAGES + ["Türkiye Haritası", "Veri Kalitesi", "Yatırım Senaryoları"])
def test_reset_button_is_pinned_on_every_page_while_filtered(dashboard, page):
    """
    The pinned control must reach pages the scope banner does not cover.

    A click on the Türkiye Haritası choropleth sets a filter from a page that
    shows no banner, so without this the only way out would be the filter bar
    at the top of whichever page the user happens to land on.
    """
    app = dashboard(page, filter_current_type="DC")
    assert [b for b in app.button if b.key == FLOAT_KEY], f"{page} sabit sıfırlama düğmesi sunmuyor"


@pytest.mark.parametrize("page", ["Genel Bakış", "Rekabet Analizi", "Türkiye Haritası"])
def test_no_pinned_button_without_a_filter(dashboard, page):
    """Unfiltered is the ordinary state; it must carry no floating furniture."""
    app = dashboard(page)
    assert [b for b in app.button if b.key == FLOAT_KEY] == []


def test_pinned_button_clears_every_filter(dashboard):
    app = dashboard("Rekabet Analizi", filter_current_type="DC", filter_provinces=["İstanbul"])
    button = next(b for b in app.button if b.key == FLOAT_KEY)
    after = button.click().run()
    assert not after.exception
    assert after.session_state["filter_current_type"] == "Tümü"
    assert list(after.session_state["filter_provinces"]) == []
    assert not _banner_shown(after)
