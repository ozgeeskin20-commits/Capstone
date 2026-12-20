"""
Elektrikli Araç Şarj Geçişi Animasyon Bileşeni.

Streamlit `st.tabs` sekme (sayfa) geçişlerinde tam ekran SVG animasyonu oynatır:
- Yalnızca farklı bir sekmeye geçerken tetiklenir (aynı sekme, filtre veya grafik
  güncellemelerinde çalışmaz).
- Veri yeniden yükleme veya yeniden çekme tetiklemez; istemci tarafında çalışır.
- Tıklama veya `Escape` tuşu ile atlanabilir; `prefers-reduced-motion` destekler.
"""

import streamlit.components.v1 as components


DEFAULT_TRANSITION_DURATION_MS = 3200


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="tr">
<head><meta charset="utf-8"></head>
<body>
<script>
(function () {
  "use strict";

  const INITIAL_DURATION_MS = __DURATION_MS__;
  const OVERLAY_ID = "ev-charging-transition-overlay";
  const STYLE_ID = "ev-charging-transition-style";
  const CONTROLLER_KEY = "__evChargingTransitionController";

  let parentWin;
  let doc;
  try {
    parentWin = window.parent;
    doc = parentWin.document;
    if (!doc || !doc.body || !doc.head) return;
  } catch (_err) {
    // Cross-origin ortamlarda üst belgeye erişilemez; sessizce çık.
    return;
  }

  function ensureStyles() {
    if (doc.getElementById(STYLE_ID)) return;
    const style = doc.createElement("style");
    style.id = STYLE_ID;
    style.textContent = `
      #${OVERLAY_ID} {
        position: fixed;
        inset: 0;
        z-index: 999999;
        display: none;
        align-items: center;
        justify-content: center;
        padding: 16px;
        cursor: pointer;
        user-select: none;
        background:
          radial-gradient(circle at 72% 34%, rgba(31, 119, 180, 0.28), transparent 54%),
          radial-gradient(circle at 24% 76%, rgba(34, 197, 94, 0.16), transparent 48%),
          radial-gradient(circle at 82% 80%, rgba(255, 127, 14, 0.12), transparent 42%),
          rgba(15, 23, 42, 0.93);
        backdrop-filter: blur(8px);
        -webkit-backdrop-filter: blur(8px);
        opacity: 0;
        transition: opacity 140ms ease-out;
        font-family: "Source Sans Pro", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      }
      #${OVERLAY_ID}.ev-visible {
        display: flex;
        opacity: 1;
      }
      #${OVERLAY_ID} .ev-stage {
        width: min(1040px, 96vw);
        max-height: 88vh;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 10px;
      }
      #${OVERLAY_ID} .ev-brand-pill {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 6px 14px;
        border-radius: 999px;
        background: rgba(248, 249, 250, 0.08);
        border: 1px solid rgba(147, 197, 253, 0.24);
        color: #e2e8f0;
        font-size: 12px;
        font-weight: 600;
        letter-spacing: 0.04em;
      }
      #${OVERLAY_ID} .ev-brand-dot {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: #22c55e;
        box-shadow: 0 0 8px rgba(34, 197, 94, 0.85);
      }
      #${OVERLAY_ID} svg {
        width: 100%;
        height: auto;
        max-height: 76vh;
        display: block;
        border-radius: 16px;
        box-shadow: 0 24px 60px rgba(2, 6, 23, 0.55);
        border: 1px solid rgba(148, 163, 184, 0.18);
        background: linear-gradient(180deg, #0b1324 0%, #0f172a 72%, #111c33 100%);
      }
      #${OVERLAY_ID} text {
        font-family: "Source Sans Pro", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        text-anchor: middle;
      }
      @media (max-width: 640px) {
        #${OVERLAY_ID} {
          padding: 10px;
        }
        #${OVERLAY_ID} .ev-brand-pill {
          font-size: 11px;
          padding: 5px 12px;
        }
      }
      @media (prefers-reduced-motion: reduce) {
        #${OVERLAY_ID} {
          transition: none;
        }
      }
    `;
    doc.head.appendChild(style);
  }

  function buildOverlayElement() {
    const existing = doc.getElementById(OVERLAY_ID);
    if (existing) existing.remove();

    const overlay = doc.createElement("div");
    overlay.id = OVERLAY_ID;
    overlay.tabIndex = -1;
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", "Sayfa geçiş animasyonu");
    overlay.setAttribute("aria-hidden", "true");

    overlay.innerHTML = `
      <div class="ev-stage">
        <div class="ev-brand-pill">
          <span class="ev-brand-dot"></span>
          <span>EPDK Elektrikli Mobilite &amp; Şarj Altyapısı Analitiği</span>
        </div>
        <svg viewBox="0 0 800 450" xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid meet">
          <defs>
            <linearGradient id="ev-car-boya" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stop-color="#5eead4"/>
              <stop offset="0.5" stop-color="#14b8a6"/>
              <stop offset="1" stop-color="#0f766e"/>
            </linearGradient>
            <linearGradient id="ev-car-cam" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stop-color="#7dd3fc"/>
              <stop offset="1" stop-color="#cbd5e1"/>
            </linearGradient>
            <linearGradient id="ev-bolt-grad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stop-color="#fde047"/>
              <stop offset="1" stop-color="#ff7f0e"/>
            </linearGradient>
            <linearGradient id="ev-headlight-beam" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stop-color="#fef9c3" stop-opacity="0.34"/>
              <stop offset="1" stop-color="#fef9c3" stop-opacity="0"/>
            </linearGradient>
            <filter id="ev-green-glow" x="-30%" y="-30%" width="160%" height="160%">
              <feGaussianBlur stdDeviation="3" result="blur"/>
              <feMerge>
                <feMergeNode in="blur"/>
                <feMergeNode in="SourceGraphic"/>
              </feMerge>
            </filter>
          </defs>

          <!-- Arka plan yıldızlar ve sürdürülebilir enerji ufuk çizgisi -->
          <circle cx="90" cy="70" r="2" fill="#e2e8f0" opacity="0.85"/>
          <circle cx="170" cy="112" r="1.4" fill="#93c5fd" opacity="0.65"/>
          <circle cx="260" cy="40" r="2" fill="#e2e8f0" opacity="0.85"/>
          <circle cx="420" cy="90" r="2" fill="#93c5fd" opacity="0.75"/>
          <circle cx="515" cy="54" r="1.5" fill="#86efac" opacity="0.7"/>
          <circle cx="740" cy="60" r="2" fill="#e2e8f0" opacity="0.85"/>

          <!-- Yol ve şarj alanı zemini -->
          <rect x="-2000" y="360" width="4800" height="90" fill="#0b1220" opacity="0.75"/>
          <rect x="-2000" y="360" width="4800" height="6" fill="#334155"/>
          <line x1="30" y1="378" x2="770" y2="378" stroke="#1e293b" stroke-width="2" stroke-dasharray="16 14"/>
          <rect x="240" y="357" width="280" height="3" rx="1.5" fill="#22c55e" opacity="0.45"/>

          <!-- Şarj İstasyonu: hedef dashboard sayfasını gösterir -->
          <g id="ev-station">
            <rect x="646" y="102" width="56" height="8" rx="4" fill="#1e293b" stroke="#1f77b4" stroke-width="2"/>
            <rect id="ev-station-led" x="656" y="104" width="36" height="4" rx="2" fill="#1f77b4"/>
            <rect x="590" y="110" width="168" height="250" rx="18" fill="#1e293b" stroke="#1f77b4" stroke-width="4"/>
            <rect x="600" y="123" width="148" height="126" rx="10" fill="#020617" stroke="#334155" stroke-width="1.5"/>

            <text x="674" y="138" fill="#64748b" font-size="9" font-weight="700" letter-spacing="1.4">HEDEF SAYFA</text>
            <text id="ev-target-title" x="674" y="156" fill="#93c5fd" font-size="13" font-weight="600"></text>
            <text id="ev-charge-pct" x="674" y="201" fill="#ffffff" font-size="30" font-weight="700">%20</text>

            <rect x="630" y="213" width="88" height="22" rx="5" fill="none" stroke="#e2e8f0" stroke-width="2"/>
            <rect x="719" y="219" width="5" height="10" rx="1.5" fill="#e2e8f0"/>
            <rect id="ev-battery-fill" x="634" y="217" width="16" height="14" rx="2" fill="#22c55e"/>

            <path id="ev-station-bolt" d="M681 267 L656 307 H673 L664 342 L695 295 H677 L689 267 Z" fill="url(#ev-bolt-grad)"/>
            <text x="674" y="352" fill="#94a3b8" font-size="8.5" font-weight="600" letter-spacing="1.6">DC HIZLI ŞARJ</text>
          </g>

          <!-- Elektrikli Araç ve Yolcular -->
          <g id="ev-car">
            <ellipse cx="174" cy="160" rx="154" ry="8" fill="#020617" opacity="0.45"/>
            <g id="ev-car-body">
              <path d="M332 82 L412 68 L412 114 L332 98 Z" fill="url(#ev-headlight-beam)"/>
              <path d="M12 128 C8 122 8 100 14 88 C20 74 36 66 62 61 C88 28 118 11 168 11 C214 11 244 28 276 62 C306 66 327 74 335 88 C341 99 340 118 332 126 Q328 130 318 130 H297 A35 35 0 0 0 227 130 H110 A35 35 0 0 0 40 130 H18 Q14 130 12 128 Z" fill="url(#ev-car-boya)"/>
              <path d="M76 61 C99 33 125 19 168 19 C208 19 235 34 260 61 Q263 65 256 65 H80 Q73 65 76 61 Z" fill="url(#ev-car-cam)"/>

              <!-- Yolcular -->
              <path d="M107 65 Q109 49 128 49 Q147 49 149 65 Z" fill="#f59e0b"/>
              <rect x="124" y="42" width="8" height="8" fill="#d6a57c"/>
              <ellipse cx="129" cy="36" rx="10" ry="11" fill="#d6a57c"/>
              <path d="M118 37 Q115 22 130 23 Q141 24 139 34 Q129 28 123 31 Q121 34 118 37 Z" fill="#3f2a20"/>

              <path d="M188 65 Q190 49 209 49 Q228 49 230 65 Z" fill="#f43f5e"/>
              <rect x="205" y="42" width="8" height="8" fill="#a9714b"/>
              <ellipse cx="210" cy="36" rx="10" ry="11" fill="#a9714b"/>
              <path d="M199 37 Q196 22 211 23 Q222 24 220 34 Q210 28 204 31 Q202 34 199 37 Z" fill="#111827"/>

              <!-- Cam direği, yansıma, ayna -->
              <path d="M163 19 H172 L175 65 H166 Z" fill="#0f172a"/>
              <path d="M232 33 L214 63 H225 L240 40 Z" fill="#ffffff" opacity="0.3"/>
              <path d="M76 61 C99 33 125 19 168 19 C208 19 235 34 260 61" fill="none" stroke="#0f172a" stroke-width="3"/>
              <path d="M250 62 Q252 52 266 55 Q270 62 262 66 H252 Z" fill="#1e293b"/>

              <!-- Kapı çizgileri, kulplar, alt etek, ışıklar ve şarj portu -->
              <path d="M96 68 Q92 96 112 118 M171 66 V118 M247 67 Q250 94 232 118" fill="none" stroke="#0f766e" stroke-width="1.5"/>
              <rect x="118" y="77" width="22" height="3.5" rx="1.75" fill="#ccfbf1"/>
              <rect x="194" y="77" width="22" height="3.5" rx="1.75" fill="#ccfbf1"/>
              <path d="M111 118 H226 Q224 124 223 130 H114 Q113 123 111 118 Z" fill="#1e293b"/>
              <path d="M112 108 H229" stroke="#ccfbf1" stroke-width="2" stroke-linecap="round"/>
              <path d="M315 80 Q329 83 335 93" fill="none" stroke="#fef9c3" stroke-width="4" stroke-linecap="round"/>
              <path d="M14 91 Q18 81 30 76" fill="none" stroke="#ef4444" stroke-width="4" stroke-linecap="round"/>
              <circle id="ev-car-port" cx="305" cy="92" r="7" fill="#0f172a" stroke="#22c55e" stroke-width="2.5"/>
              <text x="170" y="100" fill="#ffffff" font-size="12" font-weight="600" letter-spacing="4">ELECTRIC</text>
            </g>

            <!-- Arka ve Ön Tekerlekler -->
            <g class="ev-wheel">
              <circle cx="75" cy="130" r="30" fill="#020617" stroke="#475569" stroke-width="2"/>
              <circle cx="75" cy="130" r="21" fill="#334155" stroke="#cbd5e1" stroke-width="2.5"/>
              <g stroke="#e2e8f0" stroke-width="4.5" stroke-linecap="round">
                <path d="M75 126 L75 112" transform="rotate(0 75 130)"/>
                <path d="M75 126 L75 112" transform="rotate(72 75 130)"/>
                <path d="M75 126 L75 112" transform="rotate(144 75 130)"/>
                <path d="M75 126 L75 112" transform="rotate(216 75 130)"/>
                <path d="M75 126 L75 112" transform="rotate(288 75 130)"/>
              </g>
              <circle cx="75" cy="130" r="5" fill="#14b8a6"/>
            </g>
            <g class="ev-wheel">
              <circle cx="262" cy="130" r="30" fill="#020617" stroke="#475569" stroke-width="2"/>
              <circle cx="262" cy="130" r="21" fill="#334155" stroke="#cbd5e1" stroke-width="2.5"/>
              <g stroke="#e2e8f0" stroke-width="4.5" stroke-linecap="round">
                <path d="M262 126 L262 112" transform="rotate(0 262 130)"/>
                <path d="M262 126 L262 112" transform="rotate(72 262 130)"/>
                <path d="M262 126 L262 112" transform="rotate(144 262 130)"/>
                <path d="M262 126 L262 112" transform="rotate(216 262 130)"/>
                <path d="M262 126 L262 112" transform="rotate(288 262 130)"/>
              </g>
              <circle cx="262" cy="130" r="5" fill="#14b8a6"/>
            </g>
          </g>

          <!-- Şarj Kablosu -->
          <path id="ev-cable" d="M592 285 C560 370 505 355 485 292" pathLength="1" stroke="#22c55e" stroke-width="7" fill="none" stroke-linecap="round" stroke-dasharray="1" stroke-dashoffset="1" filter="url(#ev-green-glow)"/>

          <!-- Alt Durum ve Atla Bilgisi -->
          <text id="ev-status-msg" x="400" y="408" fill="#f8fafc" font-size="21" font-weight="600"></text>
          <text x="400" y="434" fill="#94a3b8" font-size="12.5">Atlamak için tıklayın veya Esc tuşuna basın</text>
        </svg>
      </div>
    `;

    doc.body.appendChild(overlay);
    return overlay;
  }

  function cleanTabLabel(rawText) {
    const collapsed = (rawText || "").replace(/\s+/g, " ").trim();
    const stripped = collapsed.replace(/^[\p{Extended_Pictographic}\uFE0F\u200D\s]+/u, "").trim();
    return stripped || collapsed || "Dashboard";
  }

  function wrapTitleLines(title) {
    const clean = cleanTabLabel(title);
    if (clean.length <= 17) return [clean];

    const words = clean.split(" ");
    if (words.length === 1) {
      return [clean.slice(0, 17), clean.slice(17, 34)];
    }

    let bestSplit = 1;
    let bestDiff = Infinity;
    for (let i = 1; i < words.length; i += 1) {
      const left = words.slice(0, i).join(" ");
      const right = words.slice(i).join(" ");
      const diff = Math.abs(left.length - right.length);
      if (diff < bestDiff) {
        bestDiff = diff;
        bestSplit = i;
      }
    }
    const line1 = words.slice(0, bestSplit).join(" ");
    const line2 = words.slice(bestSplit).join(" ");
    return [line1, line2];
  }

  function renderStationTitle(titleEl, rawTitle) {
    const lines = wrapTitleLines(rawTitle);
    const maxLen = Math.max(...lines.map((l) => l.length));
    const fontSize = lines.length === 1 && maxLen <= 14 ? 14.5 : maxLen <= 19 ? 12.5 : 11;
    titleEl.setAttribute("font-size", String(fontSize));

    while (titleEl.firstChild) {
      titleEl.removeChild(titleEl.firstChild);
    }

    if (lines.length === 1) {
      titleEl.setAttribute("y", "162");
      titleEl.textContent = lines[0];
      return;
    }

    titleEl.setAttribute("y", "153");
    lines.forEach((line, idx) => {
      const tspan = doc.createElementNS("http://www.w3.org/2000/svg", "tspan");
      tspan.setAttribute("x", "674");
      tspan.setAttribute("dy", idx === 0 ? "0" : "15");
      tspan.textContent = line;
      titleEl.appendChild(tspan);
    });
  }

  function mountController(durationMs) {
    ensureStyles();
    const overlay = buildOverlayElement();

    const carEl = overlay.querySelector("#ev-car");
    const bodyEl = overlay.querySelector("#ev-car-body");
    const wheelEls = overlay.querySelectorAll(".ev-wheel");
    const cableEl = overlay.querySelector("#ev-cable");
    const titleEl = overlay.querySelector("#ev-target-title");
    const pctEl = overlay.querySelector("#ev-charge-pct");
    const fillEl = overlay.querySelector("#ev-battery-fill");
    const msgEl = overlay.querySelector("#ev-status-msg");
    const ledEl = overlay.querySelector("#ev-station-led");
    const portEl = overlay.querySelector("#ev-car-port");

    const state = {
      durationMs: Math.max(400, Number(durationMs) || INITIAL_DURATION_MS),
      isAnimating: false,
      rafId: 0,
      bypassIntercept: false,
      pressedTab: null,
      pendingTab: null,
      pendingTabIndex: -1,
      pendingLabel: "",
      activeSkipClickHandler: null,
      activeKeydownHandler: null,
    };

    const clamp01 = (v) => Math.min(1, Math.max(0, v));
    const range01 = (t, start, end) => (end <= start ? 1 : clamp01((t - start) / (end - start)));

    function drawFrame(elapsedMs) {
      const total = state.durationMs;
      const tArrive = total * (1000 / 3200);
      const tPlug = total * (1300 / 3200);
      const tChargeEnd = total * (2300 / 3200);
      const tUnplug = total * (2500 / 3200);

      const arrive = 1 - Math.pow(1 - range01(elapsedMs, 0, tArrive), 3);
      const depart = Math.pow(range01(elapsedMs, tUnplug, total), 3);
      const x = -420 + 600 * arrive + 1100 * depart;

      carEl.setAttribute("transform", `translate(${x} 200)`);

      const isMoving = elapsedMs < tArrive || elapsedMs > tUnplug;
      const bounceY = isMoving ? Math.sin(elapsedMs / 70) * 1 : 0;
      bodyEl.setAttribute("transform", `translate(0 ${bounceY})`);

      wheelEls.forEach((wheel, idx) => {
        const cx = idx === 0 ? 75 : 262;
        wheel.setAttribute("transform", `rotate(${x * 1.9} ${cx} 130)`);
      });

      const cableProgress = range01(elapsedMs, tArrive, tPlug) - range01(elapsedMs, tChargeEnd, tUnplug);
      cableEl.style.strokeDashoffset = String(1 - cableProgress);
      cableEl.style.opacity = cableProgress > 0.01 ? "1" : "0";

      const chargeProgress = range01(elapsedMs, tPlug, tChargeEnd);
      const pct = Math.round(20 + 80 * chargeProgress);
      pctEl.textContent = `%${pct}`;
      fillEl.setAttribute("width", String(16 + 64 * chargeProgress));

      if (elapsedMs < tArrive) {
        msgEl.textContent = "İstasyona yaklaşılıyor";
        ledEl.setAttribute("fill", "#1f77b4");
        portEl.setAttribute("stroke", "#22c55e");
      } else if (elapsedMs < tPlug) {
        msgEl.textContent = "Şarj kablosu bağlanıyor";
        ledEl.setAttribute("fill", "#ff7f0e");
        portEl.setAttribute("stroke", "#ff7f0e");
      } else if (elapsedMs < tChargeEnd) {
        msgEl.textContent = "Şarj ediliyor";
        ledEl.setAttribute("fill", "#22c55e");
        portEl.setAttribute("stroke", "#22c55e");
      } else {
        msgEl.textContent = "Şarj tamamlandı";
        ledEl.setAttribute("fill", "#22c55e");
        portEl.setAttribute("stroke", "#22c55e");
      }
    }

    function cleanupActiveRun() {
      if (state.rafId) {
        parentWin.cancelAnimationFrame(state.rafId);
        state.rafId = 0;
      }
      if (state.activeSkipClickHandler) {
        overlay.removeEventListener("click", state.activeSkipClickHandler);
        state.activeSkipClickHandler = null;
      }
      if (state.activeKeydownHandler) {
        doc.removeEventListener("keydown", state.activeKeydownHandler, true);
        state.activeKeydownHandler = null;
      }
    }

    const NAV_ITEM_SELECTOR = '.st-key-active_nav_page [role="radiogroup"] label';

    function resolveTargetTab() {
      if (state.pendingTab && doc.contains(state.pendingTab)) {
        return state.pendingTab;
      }
      const options = Array.from(doc.querySelectorAll(NAV_ITEM_SELECTOR));
      if (state.pendingTabIndex >= 0 && state.pendingTabIndex < options.length) {
        return options[state.pendingTabIndex];
      }
      if (state.pendingLabel) {
        return options.find((t) => cleanTabLabel(t.innerText || t.textContent) === state.pendingLabel) || null;
      }
      return null;
    }

    function finishTransition() {
      if (!state.isAnimating) return;
      cleanupActiveRun();
      const targetTab = resolveTargetTab();

      state.isAnimating = false;
      state.pendingTab = null;
      state.pendingTabIndex = -1;
      state.pendingLabel = "";

      overlay.classList.remove("ev-visible");
      overlay.style.display = "none";
      overlay.setAttribute("aria-hidden", "true");

      if (targetTab) {
        try {
          state.bypassIntercept = true;
          const commonInit = { bubbles: true, cancelable: true, view: parentWin };
          if (typeof parentWin.PointerEvent === "function") {
            targetTab.dispatchEvent(new parentWin.PointerEvent("pointerdown", { ...commonInit, pointerId: 1, pointerType: "mouse", isPrimary: true, button: 0, buttons: 1 }));
          }
          targetTab.dispatchEvent(new parentWin.MouseEvent("mousedown", { ...commonInit, button: 0, buttons: 1 }));
          if (typeof parentWin.PointerEvent === "function") {
            targetTab.dispatchEvent(new parentWin.PointerEvent("pointerup", { ...commonInit, pointerId: 1, pointerType: "mouse", isPrimary: true, button: 0, buttons: 0 }));
          }
          targetTab.dispatchEvent(new parentWin.MouseEvent("mouseup", { ...commonInit, button: 0, buttons: 0 }));
          targetTab.click();
          if (typeof targetTab.focus === "function") {
            targetTab.focus({ preventScroll: true });
          }
        } finally {
          state.bypassIntercept = false;
        }
        parentWin.requestAnimationFrame(() => {
          try {
            parentWin.dispatchEvent(new Event("resize"));
          } catch (_err) {
            // Yoksay
          }
        });
      }
    }

    function startTransition(tabElement, tabIndex, rawLabel) {
      cleanupActiveRun();

      state.isAnimating = true;
      state.pendingTab = tabElement;
      state.pendingTabIndex = tabIndex;
      state.pendingLabel = cleanTabLabel(rawLabel);

      renderStationTitle(titleEl, rawLabel);
      drawFrame(0);

      overlay.style.display = "flex";
      overlay.setAttribute("aria-hidden", "false");
      overlay.classList.add("ev-visible");
      if (typeof overlay.focus === "function") {
        overlay.focus({ preventScroll: true });
      }

      state.activeSkipClickHandler = function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        finishTransition();
      };
      state.activeKeydownHandler = function (ev) {
        if (ev.key === "Escape") {
          ev.preventDefault();
          ev.stopPropagation();
          finishTransition();
        }
      };

      overlay.addEventListener("click", state.activeSkipClickHandler);
      doc.addEventListener("keydown", state.activeKeydownHandler, true);

      const startTime = parentWin.performance.now();
      function step(now) {
        if (!state.isAnimating) return;
        const elapsed = Math.max(0, now - startTime);
        if (elapsed >= state.durationMs) {
          finishTransition();
          return;
        }
        drawFrame(elapsed);
        state.rafId = parentWin.requestAnimationFrame(step);
      }
      state.rafId = parentWin.requestAnimationFrame(step);
    }

    function findTargetTabFromEvent(event) {
      const target = event.target;
      if (!target || typeof target.closest !== "function") return null;
      return target.closest(NAV_ITEM_SELECTOR);
    }

    function isNavOptionSelected(optionEl) {
      if (!optionEl) return false;
      if (
        optionEl.getAttribute("aria-checked") === "true" ||
        optionEl.getAttribute("aria-selected") === "true"
      ) {
        return true;
      }
      const radioInput = optionEl.querySelector('input[type="radio"]');
      if (radioInput && (radioInput.checked || radioInput.getAttribute("aria-checked") === "true")) {
        return true;
      }
      return false;
    }

    function shouldInterceptTab(tab) {
      if (!tab) return false;
      // Aynı aktif sayfaya tıklandıysa animasyonu tetikleme.
      if (isNavOptionSelected(tab)) return false;
      // Erişilebilirlik: hareket azaltma tercihinde doğrudan sayfa geçişi yap.
      if (parentWin.matchMedia && parentWin.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        return false;
      }
      return true;
    }

    function blockEvent(event) {
      event.preventDefault();
      event.stopPropagation();
      if (typeof event.stopImmediatePropagation === "function") {
        event.stopImmediatePropagation();
      }
    }

    function onDocumentPointerDown(event) {
      if (state.bypassIntercept) return;
      if (event.button !== undefined && event.button !== 0) return;
      const tab = findTargetTabFromEvent(event);
      if (!shouldInterceptTab(tab)) return;
      state.pressedTab = tab;
      blockEvent(event);
    }

    function onDocumentPointerUp(event) {
      if (state.bypassIntercept) return;
      const tab = findTargetTabFromEvent(event);
      if (state.pressedTab && tab === state.pressedTab) {
        blockEvent(event);
        return;
      }
      state.pressedTab = null;
    }

    function onDocumentClick(event) {
      if (state.bypassIntercept) return;
      const tab = findTargetTabFromEvent(event);
      const wasPressed = state.pressedTab && tab === state.pressedTab;
      state.pressedTab = null;

      if (!wasPressed && !shouldInterceptTab(tab)) return;
      if (!shouldInterceptTab(tab)) return;

      blockEvent(event);

      const radiogroup = tab.closest('[role="radiogroup"]');
      const allOptions = radiogroup ? Array.from(radiogroup.querySelectorAll("label")) : [];
      const tabIndex = allOptions.indexOf(tab);
      const rawLabel = tab.innerText || tab.textContent || "";

      startTransition(tab, tabIndex, rawLabel);
    }

    doc.addEventListener("pointerdown", onDocumentPointerDown, true);
    doc.addEventListener("mousedown", onDocumentPointerDown, true);
    doc.addEventListener("pointerup", onDocumentPointerUp, true);
    doc.addEventListener("mouseup", onDocumentPointerUp, true);
    doc.addEventListener("click", onDocumentClick, true);

    return {
      // Denetleyiciyi kuran bileşen iframe'i. Streamlit bu iframe'i sayfa
      // değişiminde yeniden oluşturursa eski dinleyiciler çalışmaz hâle gelir.
      ownerFrame: parentWin === window ? null : window.frameElement,
      setDuration(nextMs) {
        const parsed = Number(nextMs);
        if (Number.isFinite(parsed) && parsed >= 400) {
          state.durationMs = parsed;
        }
      },
      destroy() {
        cleanupActiveRun();
        state.isAnimating = false;
        state.pressedTab = null;
        doc.removeEventListener("pointerdown", onDocumentPointerDown, true);
        doc.removeEventListener("mousedown", onDocumentPointerDown, true);
        doc.removeEventListener("pointerup", onDocumentPointerUp, true);
        doc.removeEventListener("mouseup", onDocumentPointerUp, true);
        doc.removeEventListener("click", onDocumentClick, true);
        const existingOverlay = doc.getElementById(OVERLAY_ID);
        if (existingOverlay) existingOverlay.remove();
        const existingStyle = doc.getElementById(STYLE_ID);
        if (existingStyle) existingStyle.remove();
      },
    };
  }

  const existingController = parentWin[CONTROLLER_KEY];
  // Mevcut denetleyici yalnızca onu kuran iframe hâlâ sayfadaysa yeniden kullanılır.
  // Streamlit bileşen iframe'ini yeniden oluşturduğunda eski iframe'in olay
  // dinleyicileri tarayıcı tarafından artık çağrılmaz; bu durumda yeniden kurulur.
  const ownerFrame = existingController ? existingController.ownerFrame : null;
  const ownerAlive = !!ownerFrame && ownerFrame.isConnected === true;
  if (existingController && ownerAlive && doc.getElementById(OVERLAY_ID)) {
    existingController.setDuration(INITIAL_DURATION_MS);
    return;
  }

  if (existingController && typeof existingController.destroy === "function") {
    try {
      existingController.destroy();
    } catch (_err) {
      // Eski iframe bağlamı kapanmış olabilir; kalıntıları elle temizle.
    }
  }
  const staleOverlay = doc.getElementById(OVERLAY_ID);
  if (staleOverlay) staleOverlay.remove();
  const staleStyle = doc.getElementById(STYLE_ID);
  if (staleStyle) staleStyle.remove();

  parentWin[CONTROLLER_KEY] = mountController(INITIAL_DURATION_MS);
})();
</script>
</body>
</html>
"""


def build_ev_transition_html(duration_ms: int = DEFAULT_TRANSITION_DURATION_MS) -> str:
    """
    EV şarj geçiş animasyonu için bağımsız HTML/CSS/SVG/JS belgesi üretir.

    Args:
        duration_ms: Toplam geçiş animasyonu süresi (milisaniye). Varsayılan 3200 ms.
    """
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, int) or duration_ms <= 0:
        raise ValueError("duration_ms pozitif bir tam sayı olmalıdır.")
    return _HTML_TEMPLATE.replace("__DURATION_MS__", str(duration_ms))


def render_ev_tab_transition(
    duration_ms: int = DEFAULT_TRANSITION_DURATION_MS,
    enabled: bool = True,
) -> None:
    """
    Streamlit dashboard ana sayfa geçişlerine (`active_nav_page` sol menü) EV şarj animasyonunu entegre eder.

    Sayfa içeriğini veya veri akışını değiştirmez; yalnızca istemci tarafında
    farklı bir ana sayfaya tıklandığında görsel geçiş katmanını oynatır.
    """
    if not enabled:
        return
    html_payload = build_ev_transition_html(duration_ms=duration_ms)
    components.html(html_payload, height=0, width=0)
