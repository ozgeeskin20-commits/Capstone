"""
Arayüz dil desteği (Türkçe / English) testleri.

* Türkçe varsayılan dildir ve metinler hiç değişmeden geçer.
* İngilizce görünümde metinler, sayı biçimleri ve grafik etiketleri çevrilir.
* Widget değerleri (sayfa adları) dilden bağımsız kalır.
"""

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import pytest

from src import i18n
from src.translations_en import EXACT, PATTERNS, TEMPLATES
from tests.test_daily_archive import archive_env, make_payload, write_snapshot  # noqa: F401


@pytest.fixture
def english(monkeypatch):
    monkeypatch.setattr(i18n, "get_language", lambda: "en")


@pytest.fixture
def turkish(monkeypatch):
    monkeypatch.setattr(i18n, "get_language", lambda: "tr")


def test_turkish_is_default_and_passes_text_through(turkish):
    assert i18n.DEFAULT_LANG == "tr"
    text = "Kayıtlı İstasyon Sayısı"
    assert i18n.translate(text) is text
    fig = go.Figure(go.Bar(x=["Halka Açık"], y=[1], name="Özel"))
    assert i18n.translate_figure(fig) is fig


def test_exact_translation(english):
    assert i18n.translate("Kayıtlı İstasyon Sayısı") == "Registered Stations"
    assert i18n.translate("Genel Bakış") == "Overview"


def test_registry_and_power_assumption_translations(english):
    assert i18n.translate("Kayıtta Görülen Operatör Sayısı") == "Operators Observed in the Registry"
    assert i18n.translate("İlde Kayıtta Görülen Operatör Sayısı") == "Operators Observed in the Province Registry"
    assert i18n.translate("3 kayıtta görülen operatör") == "3 operators observed in the registry"
    caption = ("Kaynak API yanıtında birim açıkça belirtilmemiştir; kW sektör kabulü olarak kullanılmıştır. "
               "kW* şebeke bağlantı kapasitesi değildir.")
    assert i18n.translate(caption) == (
        "The source API response does not explicitly state the unit; kW is used as an industry convention. "
        "kW* is not grid connection capacity."
    )


def test_template_converts_turkish_number_format(english):
    assert i18n.translate("İstasyon başına ort. 2,94 soket") == "Avg. 2.94 sockets per station"
    assert i18n.translate("+16 (+%0,09) son günde") == "+16 (+0.09%) in the last day"
    assert i18n.translate("Pay: %76,7 · 37.393 soket") == "Share: 76.7% · 37,393 sockets"
    assert i18n.translate("%30,09") == "30.09%"
    assert i18n.translate("4.083.401,0 kW*") == "4,083,401.0 kW*"


def test_dates_are_not_mangled(english):
    assert i18n.translate("12.12.2026 04:54:27") == "12.12.2026 04:54:27"
    assert i18n.translate("2026-12-11") == "2026-12-11"


def test_pattern_keeps_proper_names(english):
    assert i18n.translate("İstanbul — Önde Gelen Operatörler") == "İstanbul — Leading Operators"


def test_html_tags_are_preserved(english):
    html = '<div class="chart-heading">İl Bazlı Soket Dağılımı</div>'
    assert i18n.translate(html) == '<div class="chart-heading">Sockets by Province</div>'


def test_untranslated_text_falls_back_to_turkish(english):
    assert i18n.translate("ZES DİJİTAL TİCARET ANONİM ŞİRKETİ") == "ZES DİJİTAL TİCARET ANONİM ŞİRKETİ"


def test_figure_translation_returns_translated_copy(english):
    fig = go.Figure(go.Bar(x=["Halka Açık", "Özel"], y=[3, 1], name="Tür",
                           hovertemplate="İl: %{x}<br>Soket Sayısı: %{y}<extra></extra>"))
    fig.update_layout(title_text="İl Bazlı Soket Dağılımı", yaxis_title="Soket Sayısı")
    out = i18n.translate_figure(fig)
    assert out is not fig
    assert list(out.data[0].x) == ["Public", "Private"]
    assert out.data[0].name == "Type"
    assert out.data[0].hovertemplate == "Province: %{x}<br>Socket Count: %{y}<extra></extra>"
    assert out.layout.title.text == "Sockets by Province"
    assert out.layout.yaxis.title.text == "Socket Count"
    assert out.layout.separators == ".,"
    # Orijinal figür değişmez
    assert list(fig.data[0].x) == ["Halka Açık", "Özel"]


def test_dataframe_translation_does_not_modify_original(english):
    df = pd.DataFrame({"Erişim Türü": ["Halka Açık", "Özel"], "İstasyon": [3, 1]})
    kwargs = {}
    out = i18n._translate_dataframe_args(df, kwargs)
    assert list(out["Erişim Türü"]) == ["Public", "Private"]
    assert list(df["Erişim Türü"]) == ["Halka Açık", "Özel"]
    assert kwargs["column_config"]["Erişim Türü"] == "Access Type"


def test_dictionary_is_well_formed():
    for key, value in EXACT.items():
        assert key == key.strip() and value
    for key, value in TEMPLATES.items():
        assert key.count("{") == value.count("{"), key
    for src, dst in PATTERNS:
        assert src.startswith("^") and src.endswith("$")


def test_language_switch_translates_dashboard(archive_env, monkeypatch):
    """app.py İngilizceye geçince etiketler çevrilir, sayfa değerleri aynı kalır."""
    from streamlit.testing.v1 import AppTest
    from src.archive import daily_archive

    data_dir, _ = archive_env
    monkeypatch.setenv("LOCAL_DATA_DIR", str(data_dir.parent / "empty-local"))
    monkeypatch.delenv("DASHBOARD_ALLOW_LIVE_COLLECTION", raising=False)
    monkeypatch.delenv("EPDK_COLLECTION_ENABLED", raising=False)
    monkeypatch.setenv("DASHBOARD_DEVELOPER_MODE", "false")
    for day, count in [(25, 20), (26, 21)]:
        write_snapshot(data_dir, make_payload(count), f"202611{day}_120000_a")
        daily_archive.build_archive(data_dir, now=datetime(2026, 11, day, 23, tzinfo=timezone.utc))

    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
    assert not app.exception
    assert app.session_state[i18n.LANG_KEY] == "tr"
    assert any(metric.label == "Kayıtlı İstasyon Sayısı" for metric in app.metric)

    switch = next(ctrl for ctrl in app.get("button_group") if "en" in ctrl.options or "English" in ctrl.options)
    switch.set_value("en").run()
    assert not app.exception
    assert app.session_state[i18n.LANG_KEY] == "en"
    assert any(metric.label == "Registered Stations" for metric in app.metric)
    # Görünen etiketler İngilizce, uygulamanın kullandığı değer Türkçe kalır
    assert "Competition Analysis" in app.radio[0].options
    assert app.session_state["active_nav_page"] == "Genel Bakış"

    # Başka bir sayfa doğrudan İngilizce açılabilir
    page = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30)
    page.session_state[i18n.LANG_KEY] = "en"
    page.session_state["active_nav_page"] = "Rekabet Analizi"
    page.run()
    assert not page.exception
    assert any(metric.label == "CR4 (Top 4 Operators)" for metric in page.metric)


def test_choice_widget_returns_original_value_for_translated_label(english):
    """Dil değişiminde gelen çevrilmiş etiket ("Overview") orijinal değere döner."""
    options = ["Genel Bakış", "Bölgesel Analiz"]
    fake_radio = lambda label, options, **kw: "Overview"  # noqa: E731
    assert i18n._choice_call(fake_radio, 0, ("Gezinme", options), {}) == "Genel Bakış"
    fake_multi = lambda label, options, **kw: ["Regional Analysis"]  # noqa: E731
    assert i18n._choice_call(fake_multi, 0, ("Gezinme", options), {}) == ["Bölgesel Analiz"]


@pytest.mark.parametrize("lang", ["tr", "en"])
def test_stale_translated_page_value_does_not_crash(archive_env, monkeypatch, lang):
    """Hata kaydı: dil değişiminde sayfa değeri 'Overview' kalınca KeyError oluşuyordu."""
    from streamlit.testing.v1 import AppTest
    from src.archive import daily_archive

    data_dir, _ = archive_env
    monkeypatch.setenv("LOCAL_DATA_DIR", str(data_dir.parent / "empty-local"))
    monkeypatch.delenv("DASHBOARD_ALLOW_LIVE_COLLECTION", raising=False)
    monkeypatch.delenv("EPDK_COLLECTION_ENABLED", raising=False)
    monkeypatch.setenv("DASHBOARD_DEVELOPER_MODE", "false")
    for day, count in [(25, 20), (26, 21)]:
        write_snapshot(data_dir, make_payload(count), f"202611{day}_120000_a")
        daily_archive.build_archive(data_dir, now=datetime(2026, 11, day, 23, tzinfo=timezone.utc))

    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30)
    app.session_state[i18n.LANG_KEY] = lang
    app.session_state["active_nav_page"] = "Overview"
    app.run()
    assert not app.exception
    assert app.session_state["active_nav_page"] == "Genel Bakış"


def test_investment_page_and_future_fallback_translations(monkeypatch):
    from src.i18n import translate

    monkeypatch.setattr("src.i18n.get_language", lambda: "en")
    assert translate("Yatırım Senaryoları", lang="en") == "Investment Scenarios"
    assert translate("Seçilen bütçe: 10.000.000 TL", lang="en") == "Selected budget: 10,000,000 TRY"
    assert translate("**İstanbul** · ağırlık %51,5", lang="en") == "**İstanbul** · weight 51.5%"
    # Unseen future develop label uses domain glossary fallback + number formatting
    fallback = translate("Günlük Ultra-Hızlı Soket Dağılımı: 1.250", lang="en")
    assert "Daily" in fallback and "Ultra-Fast" in fallback and "Socket" in fallback and "1,250" in fallback
    # Uppercase company names remain unchanged
    assert translate("ÖRNEK ENERJİ ANONİM ŞİRKETİ", lang="en") == "ÖRNEK ENERJİ ANONİM ŞİRKETİ"
