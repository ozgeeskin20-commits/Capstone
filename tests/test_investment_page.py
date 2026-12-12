"""User-visible scenario explanations and budget/policy interactions."""
from streamlit.testing.v1 import AppTest


def _page():
    import pandas as pd
    from src.investment_page import render_investment_page
    render_investment_page(pd.DataFrame(), {"snapshot_id": "test-no-province-observation"})


def test_funded_targets_explain_identical_results_and_restore_budget_tradeoff():
    app = AppTest.from_function(_page, default_timeout=30).run()
    assert not app.exception
    app.slider(key="investment_budget").set_value(21_000_000).run()
    assert not app.exception
    assert app.metric[1].value == "20"
    assert any("iki yöntem aynı dağılıma" in info.value for info in app.info)
    assert any("1.000.000 TL" in text.value for text in app.caption)
    app.slider(key="investment_budget").set_value(10_000_000).run()
    assert not app.exception
    assert any(metric.value == "%83,3" for metric in app.metric)
    table = app.dataframe[0].value
    assert table["Model"].tolist() == [4, 4, 2, 0, 0]
    assert table["Dengeli"].tolist() == [2, 2, 2, 2, 2]
    assert any("Bursa, Kayseri" in text.value for text in app.markdown)
    # Missing observation stays missing rather than becoming a fabricated zero.
    assert app.dataframe[1].value["Mevcut halka açık DC soket"].isna().all()
    assert "xᵢ" in app.dataframe[2].value["Sembol"].tolist()


def test_policy_infeasibility_keeps_inputs_and_guidance_available():
    app = AppTest.from_function(_page, default_timeout=30).run()
    app.slider(key="investment_budget").set_value(0).run()
    app.checkbox(key="investment_minimum").check().run()
    assert not app.exception
    assert any("karşılamıyor" in w.value for w in app.warning)
    assert any("5.000.000 TL" in text.value for text in app.markdown)
    assert len(app.number_input) == 10
    # Recovery does not require a browser reload or resetting other inputs.
    app.slider(key="investment_budget").set_value(5_000_000).run()
    assert not app.exception
    assert app.dataframe[0].value["Model"].tolist() == [1, 1, 1, 1, 1]
