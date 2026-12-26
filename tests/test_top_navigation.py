"""
Üst gezinme çubuğu testleri.

* Sayfa sekmeleri ve dil seçici ana alanın üstündeki çubukta yer alır.
* Normal modda sol kenar çubuğunda hiçbir öğe çizilmez.
* Gezinme değeri, sayfa sırası ve araç geçiş animasyonunun bağlandığı
  ``active_nav_page`` anahtarı değişmez.
"""

from datetime import datetime, timezone
from pathlib import Path

from src.ev_transition import build_ev_transition_html
from src.ui_theme import get_app_css
from tests.test_daily_archive import archive_env, make_payload, write_snapshot  # noqa: F401

NAV_PAGES = [
    "Genel Bakış",
    "Bölgesel Analiz",
    "Operatör Analizi",
    "Rekabet Analizi",
    "Güç ve Teknoloji",
    "İstasyon Özellikleri",
    "Türkiye Haritası",
    "Tarihsel Analiz",
    "Veri Kalitesi",
    "Yatırım Senaryoları",
    "Elektrikli Araç Pazarı",
    "Global Pazar Analizi",
    "Pazar ve Talep Tahmini",
]


def _run_app(archive_env, monkeypatch, developer_mode="false"):  # noqa: F811
    from streamlit.testing.v1 import AppTest
    from src.archive import daily_archive

    data_dir, _ = archive_env
    monkeypatch.setenv("LOCAL_DATA_DIR", str(data_dir.parent / "empty-local"))
    monkeypatch.delenv("DASHBOARD_ALLOW_LIVE_COLLECTION", raising=False)
    monkeypatch.delenv("EPDK_COLLECTION_ENABLED", raising=False)
    monkeypatch.setenv("DASHBOARD_DEVELOPER_MODE", developer_mode)
    for day, count in [(25, 20), (26, 21)]:
        write_snapshot(data_dir, make_payload(count), f"202611{day}_120000_a")
        daily_archive.build_archive(data_dir, now=datetime(2026, 11, day, 23, tzinfo=timezone.utc))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
    assert not app.exception
    return app


def test_navigation_and_language_switch_are_in_top_bar(archive_env, monkeypatch):  # noqa: F811
    app = _run_app(archive_env, monkeypatch)

    nav = app.main.radio[0]
    assert nav.key == "active_nav_page"
    assert nav.options == NAV_PAGES
    assert nav.value == "Genel Bakış"
    assert nav.proto.horizontal is True
    assert any(ctrl.key == "lang" for ctrl in app.main.get("button_group"))

    # Normal modda sol kenar çubuğu boştur
    assert len(app.sidebar.radio) == 0
    assert len(app.sidebar.get("button_group")) == 0
    assert len(app.sidebar.markdown) == 0


def test_page_change_from_top_bar_still_works(archive_env, monkeypatch):  # noqa: F811
    app = _run_app(archive_env, monkeypatch)
    app.main.radio[0].set_value("Rekabet Analizi").run()
    assert not app.exception
    assert app.session_state["active_nav_page"] == "Rekabet Analizi"


def test_developer_tools_stay_in_sidebar(archive_env, monkeypatch):  # noqa: F811
    app = _run_app(archive_env, monkeypatch, developer_mode="true")
    labels = [exp.label for exp in app.sidebar.expander]
    assert "Geliştirici Araçları" in labels
    assert app.main.radio[0].key == "active_nav_page"


def test_top_bar_css_and_transition_selector_match():
    css = get_app_css()
    assert ".st-key-app_topbar" in css
    assert "position: sticky;" in css
    assert '.st-key-active_nav_page [role="radiogroup"]' in css
    # Araç geçiş animasyonu aynı gezinme anahtarını hedefler
    assert '.st-key-active_nav_page [role="radiogroup"] label' in build_ev_transition_html()
