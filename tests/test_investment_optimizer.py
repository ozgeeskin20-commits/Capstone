"""Independent enumeration checks for integer optimization and scenario limits."""
from itertools import product
from random import Random

import pytest

from src.investment_optimizer import (
    ProvinceScenario, balanced_allocation, budget_sensitivity, solve_allocation,
)
from src.investment_page import load_pilot_reference


def _pilot():
    reference, _ = load_pilot_reference()
    return [ProvinceScenario(r.province_code, r.province_name, int(r.energy_mwh))
            for r in reference.itertuples(index=False)]


def test_demo_reference_and_known_allocation():
    pilot = _pilot()
    assert sum(p.energy_mwh for p in pilot) == 47900
    result = solve_allocation(pilot, 10_000_000)
    assert result.sockets == (4, 4, 2, 0, 0)
    assert result.spent_try == 10_000_000
    assert result.score_pct == pytest.approx(83.31106471816284)
    assert balanced_allocation(pilot, 10_000_000).sockets == (2, 2, 2, 2, 2)
    assert balanced_allocation(pilot, 10_000_000).score_pct == 50


def test_policy_zero_budget_and_full_targets():
    pilot = _pilot()
    assert solve_allocation(pilot, 0).sockets == (0,) * 5
    assert solve_allocation(pilot, 5_000_000, minimum=1).sockets == (1,) * 5
    assert solve_allocation(pilot, 30_000_000).spent_try == 20_000_000
    assert solve_allocation(pilot, 30_000_000).score_pct == 100
    with pytest.raises(ValueError, match="karşılamıyor"):
        solve_allocation(pilot, 4_900_000, minimum=1)


def test_exact_result_against_independent_exhaustive_search():
    rng = Random(724)
    for _ in range(70):
        provinces = [ProvinceScenario(str(i), str(i), rng.randint(0, 100),
                                      rng.randint(1, 6) * 100_000, rng.randint(1, 4))
                     for i in range(4)]
        budget = rng.randint(0, 25) * 100_000
        minimum = rng.choice([0, 1])
        if sum(p.cost_try * minimum for p in provinces) > budget:
            continue
        result = solve_allocation(provinces, budget, minimum)
        candidates = []
        for counts in product(*(range(minimum, p.target + 1) for p in provinces)):
            spent = sum(p.cost_try * n for p, n in zip(provinces, counts))
            if spent <= budget:
                reward = sum(p.energy_mwh * n / p.target for p, n in zip(provinces, counts))
                candidates.append((reward, spent))
        best_reward = max(reward for reward, _ in candidates)
        cheapest = min(spent for reward, spent in candidates if abs(reward - best_reward) < 1e-9)
        assert result.score_pct == pytest.approx(100 * best_reward / sum(p.energy_mwh for p in provinces))
        assert result.spent_try == cheapest
        baseline = balanced_allocation(provinces, budget, minimum)
        assert baseline.spent_try <= budget
        assert baseline.score_pct <= result.score_pct + 1e-9


@pytest.mark.parametrize("budget", [-1, 1, 50_100_000, True, 100000.0])
def test_money_is_not_silently_rounded(budget):
    with pytest.raises(ValueError):
        solve_allocation(_pilot(), budget)


@pytest.mark.parametrize("field,value", [("cost_try", 0), ("cost_try", 123456),
                                        ("target", 0), ("target", 1.5),
                                        ("target", 21), ("energy_mwh", -1)])
def test_invalid_province_inputs(field, value):
    arguments = dict(code="34", name="İstanbul", energy_mwh=50, cost_try=100000, target=4)
    arguments[field] = value
    with pytest.raises(ValueError):
        solve_allocation([ProvinceScenario(**arguments)], 1000000)


def test_zero_weight_does_not_waste_budget_on_tied_objective():
    provinces = [ProvinceScenario("a", "a", 1, 100000, 1),
                 ProvinceScenario("b", "b", 0, 100000, 1)]
    assert solve_allocation(provinces, 200000).sockets == (1, 0)
    assert solve_allocation(provinces, 200000, minimum=1).sockets == (1, 1)
    with pytest.raises(ValueError):
        solve_allocation([provinces[0], provinces[0]], 200000)


def test_sensitivity_retains_infeasible_points_and_exact_policy_boundary():
    pilot = _pilot()
    rows = budget_sensitivity(pilot, 4_900_000, minimum=1)
    by_budget = {r["budget_try"]: r for r in rows}
    assert by_budget[4_900_000]["score_pct"] is None
    assert by_budget[5_000_000]["sockets"] == 5
    assert by_budget[5_000_000]["score_pct"] == 25
    assert by_budget[20_000_000]["score_pct"] == 100
    scores = [r["score_pct"] for r in rows if r["score_pct"] is not None]
    assert scores == sorted(scores)


def test_sensitivity_uses_current_costs_and_never_exceeds_supported_budget():
    provinces = [ProvinceScenario("a", "a", 10, 10_000_000, 20)]
    rows = budget_sensitivity(provinces, 10_500_000)
    by_budget = {r["budget_try"]: r for r in rows}
    assert by_budget[10_500_000]["sockets"] == 1
    assert max(by_budget) == 50_000_000
    assert by_budget[50_000_000]["score_pct"] == 25
