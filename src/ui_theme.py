"""
Centralized UI Design Tokens, Theme CSS, and Plotly Styling Helpers (S01-02D).
Pure presentation module — contains no business logic or external font dependencies.
"""

from typing import Any, Dict

TOKENS: Dict[str, str] = {
    "primary_navy": "#102B3A",
    "primary_teal": "#087E89",
    "secondary_teal": "#31B5A5",
    "background": "#F1F5F8",
    "surface": "#FFFFFF",
    "text_primary": "#102B3A",
    "text_secondary": "#64748B",
    "border": "#E2E8F0",
    "warning": "#F59E0B",
    "error": "#DC2626",
    "unknown": "#94A3B8",
}

AC_DC_COLOR_MAP: Dict[str, str] = {
    "AC": TOKENS["primary_teal"],
    "DC": TOKENS["secondary_teal"],
    "Çelişkili": TOKENS["warning"],
    "Bilinmiyor": TOKENS["unknown"],
}

CHOROPLETH_TEAL_SCALE = [
    "#EDF7F7",
    "#99DFD8",
    "#31B5A5",
    "#087E89",
    "#102B3A",
]

FONT_STACK = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'

PLOTLY_CONFIG: Dict[str, Any] = {
    "displaylogo": False,
    "responsive": True,
    "modeBarButtonsToRemove": [
        "lasso2d",
        "select2d",
        "autoScale2d",
        "toggleSpikelines",
        "hoverClosestCartesian",
        "hoverCompareCartesian",
    ],
}


def get_app_css() -> str:
    """Returns deterministic CSS implementing the refined S01-02D layout & design tokens."""
    return """
<style>
:root {
    --primary-navy: #102B3A;
    --primary-teal: #087E89;
    --secondary-teal: #31B5A5;
    --background: #F1F5F8;
    --surface: #FFFFFF;
    --text-primary: #102B3A;
    --text-secondary: #64748B;
    --border: #E2E8F0;
    --warning: #F59E0B;
    --error: #DC2626;
}

/* Base Canvas & Tightened Viewport Padding */
.stApp {
    background-color: var(--background);
    color: var(--text-primary);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 14px;
}
header[data-testid="stHeader"] {
    background: var(--surface) !important;
    height: 16px !important;
    min-height: 16px !important;
    border: none !important;
}
[data-testid="stAppDeployButton"],
[data-testid="stToolbarActions"],
#MainMenu,
footer {
    display: none !important;
}
div[data-testid="stMainBlockContainer"],
.main .block-container {
    padding: 20px 28px 20px 28px !important;
    max-width: 1480px;
}
div[data-testid="stVerticalBlock"] {
    gap: 0.6rem !important;
}

/* Dark Navy Navigation Sidebar (~224-236px on desktop, low top padding) */
@media (min-width: 768px) {
    section[data-testid="stSidebar"] {
        min-width: 224px !important;
        max-width: 236px !important;
        width: 228px !important;
    }
}
section[data-testid="stSidebar"] {
    background-color: var(--primary-navy) !important;
    border-right: 1px solid #0B1E29;
}
[data-testid="stSidebarHeader"] {
    padding: 6px 12px 0 12px !important;
    min-height: 22px !important;
    height: auto !important;
    margin-bottom: 0 !important;
}
[data-testid="stSidebarUserContent"],
section[data-testid="stSidebar"] .block-container {
    padding: 4px 12px 14px 12px !important;
}
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3,
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] span,
section[data-testid="stSidebar"] label {
    color: #E2E8F0;
}

.sidebar-wordmark {
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 6px 10px 12px 10px;
    margin-bottom: 10px;
    border-bottom: 1px solid rgba(255, 255, 255, 0.12);
}
.sidebar-wordmark-dot {
    width: 9px;
    height: 9px;
    border-radius: 2px;
    background-color: var(--secondary-teal);
    flex-shrink: 0;
}
.sidebar-wordmark-text {
    font-size: 15px;
    font-weight: 700;
    letter-spacing: -0.01em;
    color: #FFFFFF !important;
}

/* Sidebar Navigation (React Aria stRadioGroup: Hide Circles & Preserve Keyboard Accessibility) */
section[data-testid="stSidebar"] [data-testid="stRadioGroup"],
section[data-testid="stSidebar"] [role="radiogroup"] {
    display: flex;
    flex-direction: column;
    gap: 4px;
}
section[data-testid="stSidebar"] [data-testid="stRadioOption"] {
    width: 100%;
    padding: 9px 12px !important;
    margin: 0 !important;
    border-radius: 6px !important;
    background-color: transparent;
    cursor: pointer;
    transition: background-color 0.15s ease, color 0.15s ease;
}
section[data-testid="stSidebar"] [data-testid="stRadioOption"]:hover {
    background-color: rgba(255, 255, 255, 0.08);
}
/* Active nav state across React Aria data-selected / checked radio */
section[data-testid="stSidebar"] [data-selected="true"] [data-testid="stRadioOption"],
section[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked),
section[data-testid="stSidebar"] [role="radiogroup"] > div:has(input:checked) [data-testid="stRadioOption"] {
    background-color: var(--primary-teal) !important;
}
section[data-testid="stSidebar"] [data-selected="true"] [data-testid="stRadioOption"] p,
section[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) p,
section[data-testid="stSidebar"] [role="radiogroup"] > div:has(input:checked) p {
    color: #FFFFFF !important;
    font-weight: 600 !important;
}
section[data-testid="stSidebar"] [data-testid="stRadioOption"] p {
    font-size: 13.5px;
    color: #CBD5E1 !important;
    margin: 0;
    line-height: 1.3;
}
/* Hide default radio button dot completely */
section[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:first-child {
    display: none !important;
    width: 0 !important;
    height: 0 !important;
}
/* Subtle monochrome inline icons per navigation item */
section[data-testid="stSidebar"] [data-testid="stRadioOption"] p::before {
    content: "";
    display: inline-block;
    width: 14px;
    height: 14px;
    margin-right: 9px;
    vertical-align: -2px;
    background-color: currentColor;
    opacity: 0.88;
    -webkit-mask-size: contain;
    mask-size: contain;
    -webkit-mask-repeat: no-repeat;
    mask-repeat: no-repeat;
}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(1) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Crect x='3' y='3' width='7' height='9' rx='1'/%3E%3Crect x='14' y='3' width='7' height='5' rx='1'/%3E%3Crect x='14' y='12' width='7' height='9' rx='1'/%3E%3Crect x='3' y='16' width='7' height='5' rx='1'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Crect x='3' y='3' width='7' height='9' rx='1'/%3E%3Crect x='14' y='3' width='7' height='5' rx='1'/%3E%3Crect x='14' y='12' width='7' height='9' rx='1'/%3E%3Crect x='3' y='16' width='7' height='5' rx='1'/%3E%3C/svg%3E");
}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(2) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cline x1='18' y1='20' x2='18' y2='10'/%3E%3Cline x1='12' y1='20' x2='12' y2='4'/%3E%3Cline x1='6' y1='20' x2='6' y2='14'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cline x1='18' y1='20' x2='18' y2='10'/%3E%3Cline x1='12' y1='20' x2='12' y2='4'/%3E%3Cline x1='6' y1='20' x2='6' y2='14'/%3E%3C/svg%3E");
}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(3) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M3 21h18'/%3E%3Cpath d='M5 21V7l8-4v18'/%3E%3Cpath d='M19 21V11l-6-4'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M3 21h18'/%3E%3Cpath d='M5 21V7l8-4v18'/%3E%3Cpath d='M19 21V11l-6-4'/%3E%3C/svg%3E");
}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(4) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M21.21 15.89A10 10 0 1 1 8 2.83'/%3E%3Cpath d='M22 12A10 10 0 0 0 12 2v10z'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M21.21 15.89A10 10 0 1 1 8 2.83'/%3E%3Cpath d='M22 12A10 10 0 0 0 12 2v10z'/%3E%3C/svg%3E");
}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(5) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpolygon points='13 2 3 14 12 14 11 22 21 10 12 10 13 2'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpolygon points='13 2 3 14 12 14 11 22 21 10 12 10 13 2'/%3E%3C/svg%3E");
}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(6) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M12 2L2 7l10 5 10-5-10-5z'/%3E%3Cpath d='M2 17l10 5 10-5'/%3E%3Cpath d='M2 12l10 5 10-5'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M12 2L2 7l10 5 10-5-10-5z'/%3E%3Cpath d='M2 17l10 5 10-5'/%3E%3Cpath d='M2 12l10 5 10-5'/%3E%3C/svg%3E");
}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(7) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpolygon points='1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpolygon points='1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6'/%3E%3C/svg%3E");
}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(8) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpolyline points='22 12 18 12 15 21 9 3 6 12 2 12'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpolyline points='22 12 18 12 15 21 9 3 6 12 2 12'/%3E%3C/svg%3E");
}
section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(9) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M9 11l3 3L22 4'/%3E%3Cpath d='M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M9 11l3 3L22 4'/%3E%3Cpath d='M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11'/%3E%3C/svg%3E");
}

section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(10) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Ccircle cx='12' cy='12' r='9'/%3E%3Ccircle cx='12' cy='12' r='5'/%3E%3Ccircle cx='12' cy='12' r='1'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Ccircle cx='12' cy='12' r='9'/%3E%3Ccircle cx='12' cy='12' r='5'/%3E%3Ccircle cx='12' cy='12' r='1'/%3E%3C/svg%3E");
}

section[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(11) p::before {
    -webkit-mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M3 17l6-6 4 4 8-8'/%3E%3Cpath d='M14 7h7v7'/%3E%3C/svg%3E");
    mask-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2'%3E%3Cpath d='M3 17l6-6 4 4 8-8'/%3E%3Cpath d='M14 7h7v7'/%3E%3C/svg%3E");
}

/* Grafik tıklama ipucu: ekrandaki küçük, soluk yardımcı not. */
.chart-click-hint {
    font-size: 11.5px;
    line-height: 1.4;
    color: var(--text-secondary);
    opacity: 0.85;
    margin: 2px 0 0 0;
}

/* ==========================================================================
   Yüzen Kapsam Sıfırlama Düğmesi: filtre etkinken görünür, ekranın sağ alt
   köşesine sabitlenir. Kapsam bandı sayfanın başındadır; filtre bir grafiğe
   tıklanarak kurulduğunda kullanıcı sayfanın ortasındadır ve bandı görmek için
   yukarı kaydırmak zorunda kalır. Bu düğme kaydırmadan bağımsız erişilebilir.
   ========================================================================== */
/* Üst çubukta olduğu gibi, Streamlit anahtarlı kapsayıcıyı kendi yüksekliğinde
   bir sarmalayıcıya koyar; sabit konum bu yüzden sarmalayıcıya uygulanır. */
[data-testid="stLayoutWrapper"]:has(> .st-key-scope_float),
.st-key-scope_float:not([data-testid="stLayoutWrapper"] > .st-key-scope_float) {
    position: fixed;
    right: 22px;
    bottom: 22px;
    width: auto !important;
    z-index: 995;
}
.st-key-scope_float button {
    border-radius: 999px;
    border: 1px solid var(--primary-teal);
    background: var(--primary-teal);
    padding: 9px 20px;
    box-shadow: 0 8px 22px rgba(16, 43, 58, 0.30);
}
.st-key-scope_float button:hover,
.st-key-scope_float button:focus {
    background: var(--primary-navy);
    border-color: var(--primary-navy);
}
.st-key-scope_float button p {
    color: #FFFFFF !important;
    font-weight: 600;
    font-size: 13.5px;
    white-space: nowrap;
}
/* Dar ekranlarda içeriğin üstüne binmemesi için ortalanır ve küçülür. */
@media (max-width: 640px) {
    [data-testid="stLayoutWrapper"]:has(> .st-key-scope_float),
    .st-key-scope_float:not([data-testid="stLayoutWrapper"] > .st-key-scope_float) {
        right: 12px;
        bottom: 12px;
    }
    .st-key-scope_float button { padding: 7px 14px; }
    .st-key-scope_float button p { font-size: 12.5px; }
}

/* ==========================================================================
   Üst Gezinme Çubuğu: tam genişlik beyaz başlık, marka, dil seçici ve
   yatay metin sekmeleri (aktif sayfada turkuaz alt çizgi). Kaydırırken üstte kalır.
   ========================================================================== */
/* Streamlit, anahtarlı kapsayıcıyı kendi yüksekliğindeki bir sarmalayıcıya koyar;
   yapışkan konum bu yüzden sarmalayıcıya uygulanır. */
[data-testid="stLayoutWrapper"]:has(> .st-key-app_topbar),
.st-key-app_topbar:not([data-testid="stLayoutWrapper"] > .st-key-app_topbar) {
    position: sticky;
    top: 0;
    z-index: 990;
    background-color: var(--surface);
    /* Beyaz zemini içerik kenarlarının dışına, tam ekran genişliğine taşır */
    box-shadow: 0 0 0 100vmax var(--surface), 0 1px 0 100vmax var(--border);
    clip-path: inset(0 -100vmax -1px -100vmax);
    margin: -20px 0 4px 0;
}
.st-key-app_topbar {
    padding: 6px 0 0 0;
    gap: 2px !important;
}
.st-key-app_topbar div[data-testid="stHorizontalBlock"] {
    gap: 12px;
}
.topbar-brand {
    display: flex;
    align-items: center;
    gap: 10px;
    min-height: 34px;
    white-space: nowrap;
    overflow: hidden;
}
.topbar-brand-mark {
    width: 12px;
    height: 12px;
    border-radius: 3px;
    background: linear-gradient(135deg, var(--secondary-teal) 0%, var(--primary-teal) 100%);
    flex-shrink: 0;
}
.topbar-brand-name {
    font-size: 17px;
    font-weight: 700;
    letter-spacing: -0.015em;
    color: var(--text-primary);
}
.topbar-brand-divider {
    width: 1px;
    height: 18px;
    background-color: var(--border);
    flex-shrink: 0;
}
.topbar-brand-tagline {
    font-size: 13px;
    font-weight: 500;
    color: var(--text-secondary);
    overflow: hidden;
    text-overflow: ellipsis;
}

/* Dil seçici: üst çubukta sağa yaslı, kompakt iki parçalı düğme */
.st-key-app_topbar .st-key-lang {
    display: flex;
    justify-content: flex-end;
}
.st-key-app_topbar .st-key-lang [data-testid="stButtonGroup"] {
    margin: 0 !important;
    padding: 0 !important;
    border: none !important;
}
.st-key-app_topbar .st-key-lang [role="radiogroup"],
.st-key-app_topbar .st-key-lang [data-testid="stButtonGroup"] > div {
    display: flex !important;
    flex-direction: row !important;
    flex-wrap: nowrap !important;
    gap: 0 !important;
    justify-content: flex-end;
}
.st-key-app_topbar .st-key-lang button {
    min-height: 30px !important;
    padding: 2px 12px !important;
    background-color: var(--surface) !important;
    border: 1px solid var(--border) !important;
    flex: 0 0 auto !important;
}
.st-key-app_topbar .st-key-lang button p {
    font-size: 12.5px !important;
    font-weight: 500 !important;
    color: var(--text-secondary) !important;
}
.st-key-app_topbar .st-key-lang button:hover {
    background-color: #F1F5F8 !important;
}
.st-key-app_topbar .st-key-lang button[kind="segmented_controlActive"],
.st-key-app_topbar .st-key-lang button[aria-checked="true"],
.st-key-app_topbar .st-key-lang button[aria-pressed="true"] {
    background-color: var(--primary-teal) !important;
    border-color: var(--primary-teal) !important;
}
.st-key-app_topbar .st-key-lang button[kind="segmented_controlActive"] p,
.st-key-app_topbar .st-key-lang button[aria-checked="true"] p,
.st-key-app_topbar .st-key-lang button[aria-pressed="true"] p {
    color: #FFFFFF !important;
    font-weight: 600 !important;
}

/* Sayfa sekmeleri: yatay, simgesiz metin; dar ekranda ikinci satıra geçer.
   DOM: radiogroup > div[data-selected] > label[stRadioOption] > (gizli input, daire, metin) */
.st-key-active_nav_page {
    width: 100% !important;
}
.st-key-active_nav_page [data-testid="stRadio"] {
    width: 100%;
}
.st-key-active_nav_page [role="radiogroup"] {
    display: flex !important;
    flex-direction: row !important;
    flex-wrap: wrap !important;
    gap: 0 2px !important;
    width: 100%;
}
.st-key-active_nav_page [role="radiogroup"] > div {
    flex: 0 0 auto;
    margin: 0 !important;
    border-bottom: 2px solid transparent;
    transition: border-color 0.15s ease, background-color 0.15s ease;
}
.st-key-active_nav_page [data-testid="stRadioOption"] {
    margin: 0 !important;
    padding: 8px 11px 10px 11px !important;
    border-radius: 6px 6px 0 0;
    cursor: pointer;
}
.st-key-active_nav_page [role="radiogroup"] > div:hover {
    background-color: #F4F7FA;
}
/* Varsayılan radyo dairesini gizle (klavye erişimi gizli input ile korunur) */
.st-key-active_nav_page [data-testid="stRadioOption"] > div > div:first-child {
    display: none !important;
}
.st-key-active_nav_page [data-testid="stRadioOption"] p {
    font-size: 13.5px;
    font-weight: 500;
    color: var(--text-secondary);
    white-space: nowrap;
    margin: 0;
    line-height: 1.3;
    transition: color 0.15s ease;
}
.st-key-active_nav_page [role="radiogroup"] > div:hover p {
    color: var(--text-primary);
}
.st-key-active_nav_page [role="radiogroup"] > div[data-selected="true"],
.st-key-active_nav_page [role="radiogroup"] > div:has(input:checked) {
    border-bottom-color: var(--primary-teal);
}
.st-key-active_nav_page [role="radiogroup"] > div[data-selected="true"] p,
.st-key-active_nav_page [role="radiogroup"] > div:has(input:checked) p {
    color: var(--primary-teal);
    font-weight: 600;
}
/* Orta genişlikte (dizüstü) 11 sekmenin tek satıra sığması için sıkılaştırma */
@media (max-width: 1420px) {
    .st-key-active_nav_page [data-testid="stRadioOption"] {
        padding: 8px 8px 10px 8px !important;
    }
    .st-key-active_nav_page [data-testid="stRadioOption"] p {
        font-size: 13px;
    }
}

/* Odak/basılı durumda Streamlit'in gri dolgusu ve çerçevesi kullanılmaz.
   Klavyede ok tuşları seçimi değiştirdiği için turkuaz alt çizgi odak göstergesidir. */
.st-key-active_nav_page [data-testid="stRadioOption"],
.st-key-active_nav_page [data-testid="stRadioOption"][data-focused="true"],
.st-key-active_nav_page [data-testid="stRadioOption"][data-focus-visible="true"],
.st-key-active_nav_page [data-testid="stRadioOption"][data-hovered="true"],
.st-key-active_nav_page [data-testid="stRadioOption"][data-pressed="true"] {
    background-color: transparent !important;
    outline: none !important;
    box-shadow: none !important;
}

/* Single Compact Title Row (Replaces Redundant White Header Card) */
.title-row {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px 16px;
    margin: 0 0 6px 0;
}
.page-title {
    font-size: 27px;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: var(--text-primary);
    margin: 0;
    line-height: 1.2;
}
.obs-meta {
    font-size: 12.5px;
    color: var(--text-secondary);
    font-variant-numeric: tabular-nums;
    display: inline-flex;
    align-items: center;
    gap: 8px;
}
.stale-inline {
    color: #B45309;
    font-weight: 600;
    display: inline-flex;
    align-items: center;
    gap: 5px;
}
.stale-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background-color: var(--warning);
    display: inline-block;
}

/* Chart Section Typography */
.chart-heading {
    font-size: 16px;
    font-weight: 600;
    color: var(--text-primary);
    margin: 0 0 2px 0;
    line-height: 1.25;
}
.chart-subcaption {
    font-size: 12.5px;
    color: var(--text-secondary);
    margin: 0 0 4px 0;
}

/* Filter Toolbar & Surface Containers */
div[data-testid="stVerticalBlockBorderWrapper"] {
    background-color: var(--surface);
    border: 1px solid var(--border) !important;
    border-radius: 10px !important;
    box-shadow: 0 1px 2px rgba(16, 43, 58, 0.04), 0 2px 6px rgba(16, 43, 58, 0.03) !important;
    padding: 10px 14px !important;
}

/* Compact Balanced KPI Cards */
div[data-testid="stMetric"] {
    background-color: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 16px;
    min-height: 92px;
    box-shadow: 0 1px 2px rgba(16, 43, 58, 0.04), 0 2px 6px rgba(16, 43, 58, 0.03);
}
div[data-testid="stMetric"] label[data-testid="stMetricLabel"] {
    font-size: 12.5px;
    font-weight: 600;
    color: var(--text-secondary);
    margin-bottom: 2px;
}
div[data-testid="stMetric"] div[data-testid="stMetricValue"] {
    font-size: clamp(22px, 1.8vw, 28px);
    font-weight: 700;
    color: var(--text-primary);
    font-variant-numeric: tabular-nums;
    line-height: 1.18;
    white-space: normal;
    overflow-wrap: anywhere;
}
/* Streamlit truncates metric text by default; allow the card to grow instead. */
div[data-testid="stMetric"] [data-testid="stMarkdownContainer"],
div[data-testid="stMetric"] [data-testid="stMarkdownContainer"] p {
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: clip !important;
    overflow-wrap: anywhere;
}
div[data-testid="stMetric"] div[data-testid="stMetricDelta"] {
    font-size: 12px;
    font-weight: 500;
    margin-top: 2px;
    color: var(--text-secondary);
}

/* Responsive Narrower Screens */
@media (max-width: 1100px) {
    div[data-testid="stMainBlockContainer"],
    .main .block-container {
        padding: 16px 18px 18px 18px !important;
    }
    .page-title {
        font-size: 24px;
    }
    div[data-testid="stMetric"] div[data-testid="stMetricValue"] {
        font-size: 22px;
    }
}
</style>
"""


def apply_plotly_theme(fig: Any, height: int = 330) -> Any:
    """Applies uniform enterprise white background, subtle gridlines, and typography."""
    fig.update_layout(
        height=height,
        margin=dict(t=8, b=8, l=6, r=10),
        separators=",.",
        font=dict(family=FONT_STACK, size=12.5, color=TOKENS["text_primary"]),
        paper_bgcolor=TOKENS["surface"],
        plot_bgcolor=TOKENS["surface"],
        xaxis=dict(
            automargin=True,
            gridcolor=TOKENS["border"],
            linecolor=TOKENS["border"],
            zerolinecolor=TOKENS["border"],
            tickfont=dict(size=11.5, color=TOKENS["text_secondary"]),
        ),
        yaxis=dict(
            automargin=True,
            gridcolor=TOKENS["border"],
            linecolor=TOKENS["border"],
            zerolinecolor=TOKENS["border"],
            tickfont=dict(size=11.5, color=TOKENS["text_secondary"]),
        ),
    )
    return fig
