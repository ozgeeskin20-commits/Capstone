"""Exact, bounded integer allocation of scenario DC-socket investment targets.

Energy weights describe observed activity, not unmet demand or financial returns.
All money is integer TRY; no costs are rounded by the solver.
"""
from dataclasses import dataclass
from math import lcm
from numbers import Integral

MONEY_UNIT = 100_000
MAX_BUDGET = 50_000_000


@dataclass(frozen=True)
class ProvinceScenario:
    code: str
    name: str
    energy_mwh: int
    cost_try: int = 1_000_000
    target: int = 4


@dataclass(frozen=True)
class Allocation:
    sockets: tuple[int, ...]
    spent_try: int
    score_pct: float


def _integer(value):
    return isinstance(value, Integral) and not isinstance(value, bool)


def _validate(provinces, budget, minimum):
    if not 1 <= len(provinces) <= 10:
        raise ValueError("Senaryo 1–10 il içermelidir.")
    if not _integer(budget) or not 0 <= budget <= MAX_BUDGET or budget % MONEY_UNIT:
        raise ValueError("Bütçe 0–50 milyon TL arasında, 100.000 TL'nin katı olmalıdır.")
    if not _integer(minimum) or minimum not in (0, 1):
        raise ValueError("İl başına asgari soket 0 veya 1 olmalıdır.")
    if len({p.code for p in provinces}) != len(provinces):
        raise ValueError("İl kodları benzersiz olmalıdır.")
    for p in provinces:
        if not _integer(p.target) or not 1 <= p.target <= 20:
            raise ValueError("İl hedefi 1–20 tam sayı soket olmalıdır.")
        if not _integer(p.cost_try) or p.cost_try <= 0 or p.cost_try % MONEY_UNIT:
            raise ValueError("Maliyet pozitif ve 100.000 TL'nin katı olmalıdır.")
        if not _integer(p.energy_mwh) or p.energy_mwh < 0:
            raise ValueError("Faaliyet ağırlığı için enerji negatif olmayan tam sayı olmalıdır.")
    if not sum(p.energy_mwh for p in provinces):
        raise ValueError("Toplam faaliyet ağırlığı sıfır olamaz.")
    if sum(p.cost_try * minimum for p in provinces) > budget:
        raise ValueError("Bütçe her ile en az 1 soket koşulunu karşılamıyor.")


def _result(provinces, counts):
    return Allocation(
        tuple(counts),
        sum(p.cost_try * x for p, x in zip(provinces, counts)),
        100 * sum(p.energy_mwh * x / p.target for p, x in zip(provinces, counts))
        / sum(p.energy_mwh for p in provinces),
    )


def solve_allocation(provinces, budget, minimum=0):
    """Exact bounded-knapsack DP; objective ties prefer lower total cost.

    LCM-scaled integer rewards avoid floating-point comparison in optimization.
    For identical reward and cost, input order determines a stable allocation.
    """
    provinces = tuple(provinces)
    _validate(provinces, budget, minimum)
    scale = lcm(*(p.target for p in provinces))
    states = {0: (0, ())}
    capacity = budget // MONEY_UNIT
    for p in provinces:
        updated = {}
        unit_cost = p.cost_try // MONEY_UNIT
        reward = p.energy_mwh * (scale // p.target)
        for spent, (score, counts) in states.items():
            for x in range(minimum, min(p.target, (capacity - spent) // unit_cost) + 1):
                new_spent = spent + unit_cost * x
                candidate = (score + reward * x, counts + (x,))
                if new_spent not in updated or candidate[0] > updated[new_spent][0]:
                    updated[new_spent] = candidate
        states = updated
    spent, (_, counts) = max(states.items(), key=lambda pair: (pair[1][0], -pair[0]))
    return _result(provinces, counts)


def balanced_allocation(provinces, budget, minimum=0):
    """Feasible baseline: repeatedly fill the lowest fulfilled target first."""
    provinces = tuple(provinces)
    _validate(provinces, budget, minimum)
    counts = [minimum] * len(provinces)
    remaining = budget - sum(p.cost_try * minimum for p in provinces)
    while True:
        candidates = [i for i, p in enumerate(provinces)
                      if counts[i] < p.target and p.cost_try <= remaining]
        if not candidates:
            break
        i = min(candidates, key=lambda i: (counts[i] / provinces[i].target, i))
        counts[i] += 1
        remaining -= provinces[i].cost_try
    return _result(provinces, counts)


def budget_sensitivity(provinces, current_budget, minimum=0):
    """Solve the same scenario at sampled budgets; infeasible points stay missing.

    Includes the selected budget, minimum-policy cost and full-target cost when
    within the supported range. No interpolation or demand forecast is produced.
    """
    provinces = tuple(provinces)
    # Validate inputs without requiring the current budget to fund the policy.
    _validate(provinces, current_budget, 0)
    if not _integer(minimum) or minimum not in (0, 1):
        raise ValueError("İl başına asgari soket 0 veya 1 olmalıdır.")
    full_cost = sum(p.cost_try * p.target for p in provinces)
    policy_cost = sum(p.cost_try * minimum for p in provinces)
    upper = min(MAX_BUDGET, max(current_budget, full_cost))
    step = max(1, (upper // MONEY_UNIT + 24) // 25) * MONEY_UNIT
    budgets = set(range(0, upper + 1, step)) | {current_budget, upper}
    budgets.update(x for x in (policy_cost, full_cost) if x <= upper)
    rows = []
    for budget in sorted(budgets):
        if budget < policy_cost:
            rows.append({"budget_try": budget, "score_pct": None, "sockets": None})
        else:
            result = solve_allocation(provinces, budget, minimum)
            rows.append({"budget_try": budget, "score_pct": result.score_pct,
                         "sockets": sum(result.sockets)})
    return rows
