"""Tests for the modular EV charging transition component."""

import pytest

from src.ev_transition import (
    DEFAULT_TRANSITION_DURATION_MS,
    build_ev_transition_html,
    render_ev_tab_transition,
)


def test_default_duration_is_3200_ms():
    assert DEFAULT_TRANSITION_DURATION_MS == 3200
    html = build_ev_transition_html()
    assert "INITIAL_DURATION_MS = 3200;" in html


def test_duration_is_configurable():
    html = build_ev_transition_html(duration_ms=2400)
    assert "INITIAL_DURATION_MS = 2400;" in html


@pytest.mark.parametrize("bad_value", [0, -100, True, "3200"])
def test_invalid_duration_raises_value_error(bad_value):
    with pytest.raises(ValueError):
        build_ev_transition_html(duration_ms=bad_value)


def test_html_contains_required_story_accessibility_and_cleanup():
    html = build_ev_transition_html()
    # Hedef ana gezinme kontrolü (active_nav_page sol menü st.radio) ve aynı sayfa koruması
    assert '.st-key-active_nav_page [role="radiogroup"] label' in html
    assert 'input[type="radio"]' in html
    assert 'radioInput.checked' in html
    assert 'aria-checked' in html
    assert 'pointerdown' in html
    assert 'pointerup' in html
    # Eski st.tabs seçicisi veya genel filtre radyoları hedeflenmemeli
    assert '[data-testid="stTabs"]' not in html
    # Erişilebilirlik: prefers-reduced-motion
    assert "prefers-reduced-motion: reduce" in html
    # Atla mekanizması: tıklama ve Escape
    assert "Escape" in html
    assert "Atlamak için tıklayın veya Esc tuşuna basın" in html
    # Zamanlayıcı ve listener temizliği
    assert "cancelAnimationFrame" in html
    assert "removeEventListener" in html
    # Araç, tekerlekler, kablo, batarya ve yolcular
    assert 'id="ev-car"' in html
    assert 'class="ev-wheel"' in html
    assert 'id="ev-cable"' in html
    assert 'id="ev-battery-fill"' in html
    assert 'id="ev-target-title"' in html
    # Referans dosyadaki sahte kartlar/sayfalar dahil edilmemeli
    assert "Aktif istasyon" not in html
    assert "486 kWh" not in html


def test_render_ev_tab_transition_can_be_disabled(monkeypatch):
    called = []
    monkeypatch.setattr("src.ev_transition.components.html", lambda *a, **kw: called.append(True))
    render_ev_tab_transition(enabled=False)
    assert called == []
    render_ev_tab_transition(duration_ms=3200, enabled=True)
    assert called == [True]


def test_controller_is_remounted_when_its_iframe_is_replaced():
    """Streamlit bileşen iframe'ini yeniden oluşturunca animasyon yeniden kurulmalı.

    Hata kaydı: denetleyici, onu kuran iframe kaldırıldıktan sonra da yeniden
    kullanılıyordu; ölü iframe'in dinleyicileri çağrılmadığı için animasyon
    yalnızca ilk iki sayfa geçişinde oynuyordu.
    """
    html = build_ev_transition_html()
    assert "ownerFrame: parentWin === window ? null : window.frameElement" in html
    assert "ownerFrame.isConnected === true" in html
    assert "existingController && ownerAlive && doc.getElementById(OVERLAY_ID)" in html
