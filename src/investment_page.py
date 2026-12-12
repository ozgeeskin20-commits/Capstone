"""Read-only scenario allocation; no demand or financial forecasting."""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.investment_optimizer import (
    ProvinceScenario, balanced_allocation, budget_sensitivity, solve_allocation,
)
from src.regional_analytics import compute_province_summary
from src.station_attributes import normalize_service_type
from src.ui_theme import PLOTLY_CONFIG, TOKENS, apply_plotly_theme

REFERENCE_DIR = Path(__file__).resolve().parents[1] / "data" / "reference"


def load_pilot_reference():
    frame = pd.read_csv(REFERENCE_DIR / "investment_pilot_energy_2026_10.csv",
                        dtype={"province_code": str})
    source = json.loads((REFERENCE_DIR / "investment_pilot_source.json").read_text(encoding="utf-8"))
    if frame["province_code"].duplicated().any() or frame["energy_mwh"].sum() != source["pilot_total_mwh"]:
        raise ValueError("Pilot kaynak tablosu toplamı veya il kodları doğrulanamadı.")
    return frame, source


def _money(value):
    return f"{value:,.0f}".replace(",", ".") + " TL"


def _decimal(value, decimals=1):
    return f"{value:,.{decimals}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _render_method():
    with st.expander("Modeli adım adım anla: semboller ve kısıtlar"):
        st.write("Soru: Seçtiğim bütçe ve soket hedefleriyle hangi illere kaç ek DC soket ayırabilirim?")
        st.dataframe(pd.DataFrame([
            ("i", "İl indeksi; İstanbul, Ankara, İzmir, Bursa veya Kayseri.", "Sabit küme"),
            ("xᵢ", "i iline eklenecek DC soket adedi; model bunu seçer.", "Karar değişkeni"),
            ("Tᵢ", "i ili için girdiğiniz ek soket hedefi; mevcut soket sayısı veya ölçülmüş açık değildir.", "Senaryo girdisi"),
            ("cᵢ", "i ilinde bir ek soketin varsayılan toplam yatırım maliyeti, TL.", "Senaryo girdisi"),
            ("B", "Toplam kullanılabilir yatırım bütçesi, TL.", "Senaryo girdisi"),
            ("wᵢ", "İlin Ekim tüketimi / beş ilin toplam tüketimi; ağırlıkların toplamı 1.", "Gözlenen faaliyet ağırlığı"),
            ("m", "Alt sınır: kutu kapalıysa 0, 'Her ile en az 1 soket' açıksa 1.", "Politika seçimi"),
            ("Σᵢ", "İşlemi beş il için yapıp sonuçları topla.", "Toplam sembolü"),
            ("max", "Kısıtlara uyan dağıtımlar içinde amaç değerini en büyük yap.", "Amaç"),
            ("ℤ", "Tam sayılar kümesi; soket adedi kesirli olamaz.", "Sayı türü"),
            ("xᵢ / Tᵢ", "O ilin ek soket hedefinin karşılanan kısmı; 0 ile 1 arasında.", "Hedef oranı"),
            ("≤ ve ∈", "'Küçük veya eşit' ve 'kümenin elemanı'.", "İşaretler"),
        ], columns=["Sembol", "Anlamı", "Rolü"]), hide_index=True, width="stretch")
        st.markdown("**Amaç: ağırlıklı hedef karşılama oranını artır.**")
        st.latex(r"\max \sum_i w_i \frac{x_i}{T_i}")
        st.write("Hedefinin yarısını karşılayan bir ilin katkısı, o ilin ağırlığının yarısıdır. "
                 "İstanbul'un ağırlığı yaklaşık %51,5 ise 4 hedefin 2'si yaklaşık 25,7 puan katkı verir. "
                 "Ekrandaki toplam skor, bu katkıların toplamının 100 ile çarpımıdır; kâr veya müşteri kapsaması değildir.")
        st.markdown("**1. Bütçe kısıtı:** tüm illerin maliyet toplamı bütçeyi aşamaz.")
        st.latex(r"\sum_i c_i x_i \le B")
        st.write("Örneğin 10 milyon TL bütçe ve her yerde 1 milyon TL/soket maliyet varsa toplam en fazla 10 soket alınabilir.")
        st.markdown("**2. İl sınırları:** asgari koşulu sağla ve seçilen hedefi aşma.")
        st.latex(r"m \le x_i \le T_i \quad \text{her il için}")
        st.write("Tᵢ = 4 ise o ile en çok 4 soket verilir. m = 0 olduğunda bazı iller sıfır alabilir; "
                 "m = 1 seçilirse beş ilin her biri en az bir soket almalıdır. Bütçe buna yetmezse çözüm yoktur.")
        st.markdown("**3. Tam sayı koşulu:** 2,5 soket seçilemez.")
        st.latex(r"x_i \in \mathbb{Z}")
        st.caption("Hedefler pozitiftir; x alt sınır nedeniyle negatif olamaz. "
                   "Model seçimi tam dinamik programlamayla yapılır; aynı skorda daha düşük harcama tercih edilir.")


def _render_evidence(enriched_df, snapshot_meta, reference, source):
    with st.expander("Gözlenen veri ile varsayım arasındaki fark"):
        st.markdown(
            f"**Gözlenen veri:** [EPDK Ekim 2026 aylık raporu]({source['url']}), "
            f"sayfa {source['pdf_page']}; gerçekleşen AC/DC toplam enerji tüketimi.\n\n"
            "**Varsayım:** girdiğiniz bütçe, soket maliyeti ve il hedefleri. Başlangıç değerleri gerçek teklif veya kapasite açığı değildir.\n\n"
            "**Tahmin edilmeyen:** gelecekteki müşteri sayısı, şarj ihtiyacı, ek yatırımın getireceği tüketim ve kâr."
        )
        public = enriched_df.loc[enriched_df.get("service_type", pd.Series(index=enriched_df.index, dtype=str))
                                 .map(normalize_service_type).eq("Halka Açık")]
        summary = compute_province_summary(public, include_all_provinces=False)
        dc_by_code = (summary.set_index("province_code")["dc_socket_count"].to_dict()
                      if not summary.empty else {})
        evidence = pd.DataFrame({
            "İl": reference["province_name"],
            "Ekim tüketimi (MWh)": reference["energy_mwh"].map(lambda v: _decimal(v, 0)),
            "Beş il içindeki ağırlık": (100 * reference["energy_mwh"] / source["pilot_total_mwh"]).map(lambda v: f"%{_decimal(v)}"),
            "Mevcut halka açık DC soket": reference["province_code"].map(dc_by_code).astype("Int64"),
        })
        st.dataframe(evidence, hide_index=True, width="stretch")
        st.caption(f"Altyapı gözlemi: {snapshot_meta.get('snapshot_id', 'Kimlik yok')}. "
                   "Beş il toplamı 47.900 MWh; ağırlıklar Türkiye geneli pazar payı değildir. "
                   "Altyapı ile tüketim dönemi/kapsamı farklıdır; mevcut DC sayısı yalnızca bağlamdır. "
                   "Gözlem olmayan il boş kalır. Bu tablodan kapasite açığı veya kullanım oranı hesaplanmaz.")


def render_investment_page(enriched_df, snapshot_meta):
    st.caption("Bütçe dağıtım senaryosu · 5 pilot il · Ek DC soket")
    st.write("**Bu bütçeyle hangi il hedeflerine ne kadar yatırım ayırabilirim?**")
    st.caption("Hedefleri ve maliyetleri siz belirlersiniz. Model, geçmiş tüketim ağırlıklarıyla bu hedefler arasında "
               "dağıtım yapar; gelecekteki talebi veya kârı hesaplamaz. Diğer sayfalardaki filtreler bu senaryoyu etkilemez.")
    try:
        reference, source = load_pilot_reference()
    except (OSError, ValueError, KeyError) as exc:
        st.error(f"Pilot referans verisi okunamadı: {exc}")
        return

    controls, output = st.columns([1, 2], gap="large")
    with controls:
        with st.container(border=True):
            st.subheader("Senaryoyu ayarla")
            budget = st.slider("Toplam bütçe (TL)", 0, 50_000_000, 10_000_000,
                               step=500_000, key="investment_budget")
            st.markdown(f"**Seçilen bütçe: {_money(budget)}**")
            minimum = int(st.checkbox("Her ile en az 1 soket", key="investment_minimum"))
            with st.expander("İl hedefleri ve maliyetleri", expanded=False):
                st.caption("Demo başlangıcı: il başına 4 ek soket, soket başına 1.000.000 TL. "
                           "Hedefler ölçülmüş ihtiyaç değildir; maliyetler teklif değildir.")
                scenarios = []
                for row in reference.itertuples(index=False):
                    st.markdown(f"**{row.province_name}** · ağırlık %{_decimal(100 * row.energy_mwh / source['pilot_total_mwh'])}")
                    cc, tc = st.columns(2)
                    cost = cc.number_input("Soket maliyeti (TL)", min_value=100_000,
                                           max_value=10_000_000, value=1_000_000,
                                           step=100_000, key=f"investment_cost_{row.province_code}")
                    target = tc.number_input("Ek soket hedefi", min_value=1, max_value=20,
                                             value=4, step=1, key=f"investment_target_{row.province_code}")
                    st.caption(f"Bir soket: {_money(cost)} · {target} soket hedefi: {_money(cost * target)}")
                    scenarios.append(ProvinceScenario(row.province_code, row.province_name,
                                                      int(row.energy_mwh), cost, target))
            full_cost = sum(p.cost_try * p.target for p in scenarios)
            policy_cost = sum(p.cost_try * minimum for p in scenarios)
            st.metric("Tüm seçili hedeflerin maliyeti", _money(full_cost))
            if budget < full_cost:
                st.caption(f"Bütün hedeflere ulaşmak için eksik bütçe: {_money(full_cost - budget)}.")
            else:
                st.caption("Bütçe bütün seçili hedefleri karşılıyor. Daha fazla bütçe bu hedeflerin üstüne soket eklemez.")
            if minimum:
                st.caption(f"Her ile bir soket koşulunun asgari maliyeti: {_money(policy_cost)}.")

    with output:
        try:
            result = solve_allocation(scenarios, budget, minimum)
            baseline = balanced_allocation(scenarios, budget, minimum)
        except ValueError as exc:
            st.warning(str(exc))
            st.write(f"Bu seçimin gerektirdiği asgari bütçe: **{_money(policy_cost)}**. "
                     "Bütçeyi artırabilir veya her ile en az bir soket koşulunu kapatabilirsiniz.")
        else:
            st.subheader("Bütçenin karşılığı")
            a, b, c = st.columns(3)
            a.metric("Önerilen ek DC soket", str(sum(result.sockets)))
            b.metric("Kullanılan bütçe", _money(result.spent_try))
            delta = result.score_pct - baseline.score_pct
            c.metric("Ağırlıklı hedef karşılama", f"%{_decimal(result.score_pct)}",
                     delta=f"{_decimal(delta)} puan dengeli dağıtıma göre",
                     delta_color="normal" if delta > 0.00001 else "off",
                     help="İl hedeflerini geçmiş enerji tüketimiyle ağırlıklandırır; gerçek talep veya kâr değildir.")
            st.caption(f"Kalan bütçe: {_money(budget - result.spent_try)}.")
            if all(x == p.target for p, x in zip(scenarios, result.sockets)):
                st.info("Bütün seçili hedefler karşılandı. Bu yüzden iki yöntem aynı dağılıma ulaşıyor. "
                        "Bütçeyi azaltarak hangi hedeflerin önce karşılandığını görebilirsiniz.")
            elif abs(delta) < 0.00001:
                st.info("Bu ayarlarda iki yöntem aynı hedef skorunu veriyor; dağılımlar yine de farklı olabilir.")
            else:
                st.write(f"Modelin hedef skoru **%{_decimal(result.score_pct)}**, dengeli yöntemin skoru "
                         f"**%{_decimal(baseline.score_pct)}**. Fark yalnızca tanımlı hedef ölçütüne aittir.")
            fig = go.Figure()
            names = [p.name for p in scenarios]
            for label, allocation, color in [
                ("Dengeli dağıtım", baseline, "#94A3B8"),
                ("Model önerisi", result, TOKENS["primary_teal"]),
            ]:
                fig.add_bar(name=label, y=names, x=allocation.sockets, orientation="h",
                            marker_color=color, text=allocation.sockets, textposition="outside",
                            cliponaxis=False,
                            hovertemplate="%{y}<br>Ek DC soket: %{x}<extra>%{fullData.name}</extra>")
            apply_plotly_theme(fig, height=390)
            fig.update_layout(barmode="group", xaxis_title="Ek DC soket adedi", yaxis_title=None,
                              margin=dict(l=85, r=40, t=40, b=55),
                              legend=dict(orientation="h", x=0, y=1.15))
            fig.update_xaxes(dtick=1, range=[0, max(1, max(result.sockets + baseline.sockets)) * 1.18])
            fig.update_yaxes(autorange="reversed", automargin=True)
            st.plotly_chart(fig, width="stretch", theme=None, config=PLOTLY_CONFIG)
            st.dataframe(pd.DataFrame({
                "İl": names,
                "Hedef": [p.target for p in scenarios],
                "Dengeli": baseline.sockets,
                "Model": result.sockets,
                "Hedef karşılandı": [f"%{_decimal(100 * x / p.target)}" for p, x in zip(scenarios, result.sockets)],
                "Model harcaması": [_money(p.cost_try * x) for p, x in zip(scenarios, result.sockets)],
            }), hide_index=True, width="stretch")
            with st.expander("Bu dağılım neden önerildi?"):
                st.write("Her ek soket, o ilin hedefinin bir bölümünü karşılar. Model bu katkıyı "
                         "ilin geçmiş tüketim ağırlığı ve soket maliyetiyle birlikte değerlendirir. "
                         "Aynı maliyet ve hedefte, ağırlığı büyük il öncelik kazanır. "
                         "Hedef üst sınırına gelince başka illere geçilir. Asgari koşul açıksa önce bütün illerin alt sınırı sağlanır.")
                omitted = [p.name for p, x in zip(scenarios, result.sockets) if x == 0]
                if omitted:
                    st.write("Bu senaryoda sıfır alan iller: **" + ", ".join(omitted) +
                             "**. Bu illerde gerçek ihtiyaç olmadığı sonucu çıkarılamaz; sonuç seçtiğiniz amaç ve kısıtlara bağlıdır.")
                st.caption("Dengeli yöntem, hedefinin en azını karşılamış ve bütçesi bir sokete yeten ile sırayla soket ekler. "
                           "Eşitlikte tabloda önce gelen il seçilir. İki yöntemin harcaması ve soket adedi farklı olabilir.")

    with st.expander("Bütçe değişirse sonuç nasıl değişir?", expanded=False):
        sensitivity = pd.DataFrame(budget_sensitivity(scenarios, budget, minimum))
        sensitivity["budget_million"] = sensitivity["budget_try"] / 1_000_000
        curve = go.Figure(go.Scatter(x=sensitivity["budget_million"], y=sensitivity["score_pct"],
                                    mode="lines+markers", connectgaps=False,
                                    line_color=TOKENS["primary_teal"],
                                    hovertemplate="Bütçe: %{x:.1f} milyon TL<br>Hedef skoru: %{y:.1f}%<extra></extra>"))
        curve.add_vline(x=budget / 1_000_000, line_dash="dot", line_color="#64748B")
        apply_plotly_theme(curve, height=280)
        curve.update_layout(xaxis_title="Bütçe (milyon TL)", yaxis_title="Ağırlıklı hedef skoru (%)",
                            margin=dict(l=65, r=20, t=15, b=55))
        curve.update_yaxes(range=[0, 105])
        st.plotly_chart(curve, width="stretch", theme=None, config=PLOTLY_CONFIG)
        st.caption("Aynı maliyet, hedef ve asgari koşullarla seçili bütçe noktaları yeniden çözülür. "
                   "Çizgi noktalar arasında görsel bir bağlantıdır; çözülmemiş ara bütçeler için kesin skor ifade etmez. "
                   "Asgari koşula yetmeyen bütçeler boş bırakılır. Gelecek zaman veya talep tahmini değildir.")

    _render_evidence(enriched_df, snapshot_meta, reference, source)
    _render_method()
