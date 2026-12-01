"""Least-cost set of service availability changes that makes a target feasible."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from slacheck.availability import AvailabilityTopology, _compile, _percentage, check_availability

if TYPE_CHECKING:
    from slacheck.models import DependencyGraph

LEVELS_PCT = (99.0, 99.5, 99.9, 99.95, 99.99, 99.995, 99.999)
SEARCH_LIMIT = 200_000
_UNITS_PER_POINT = 1000


@dataclass(frozen=True)
class ServiceChange:
    service: str
    current_pct: float
    required_pct: float
    increase_pp: float
    cost: float


@dataclass(frozen=True)
class Repair:
    changes: list[ServiceChange]
    cost: float
    achievable_pct: float
    target_pct: float
    evaluations: int
    optimal: bool = True
    # No repair of this form costs less. Equal to cost when optimal is True.
    lower_bound: float = -1.0

    def __post_init__(self) -> None:
        if self.lower_bound < 0:
            object.__setattr__(self, "lower_bound", self.cost)


def repair_options(
    topology: AvailabilityTopology, target_pct: float, levels_pct: Sequence[float] = LEVELS_PCT,
) -> dict[str, list[float]]:
    """Availabilities each reachable service may move to, in increasing order.

    A service may move to any listed level above its current availability. A
    member of a common cause cannot exceed the availability of that cause.
    """
    _percentage(target_pct, "the target")
    model = _compile(topology)
    options = {}
    for name, ceiling in zip(model.services, model.shared, strict=True):
        current = _percentage(topology.availability[name], f"{name}.availability_pct")
        values = {level for level in levels_pct if current < level <= 100 * ceiling}
        options[name] = sorted(values)
    return options


def joint_repair(
    graph: DependencyGraph | AvailabilityTopology,
    target_pct: float,
    costs_per_point: Mapping[str, float] | None = None,
    levels_pct: Sequence[float] = LEVELS_PCT,
    search_limit: int = SEARCH_LIMIT,
) -> Repair | None:
    """Joint change of service availabilities that meets the target at least cost.

    A repair either moves one service to its exact single-service threshold,
    or moves any number of services to levels from repair_options(). The cost
    of a change is its increase in percentage points times the service cost per
    point (1 when no costs are given).

    When every reachable service is required and costs fall on a 0.001 point
    grid, the optimum comes from a dynamic programme over total cost. Other
    topologies use branch and bound over the compiled failure function. When
    that finishes within search_limit evaluations the result is a proven
    optimum and optimal is True; otherwise the cheapest repair found so far is
    returned with optimal False and lower_bound set to a cost that no repair of
    this form can beat. Returns None when no repair of this form meets the
    target, and an empty repair when the target is already met.
    """
    topology = (
        graph if isinstance(graph, AvailabilityTopology)
        else AvailabilityTopology.from_dependency_graph(graph)
    )
    target_pct = _percentage(target_pct, "the target")
    model = _compile(topology)
    budget = (100 - target_pct) / 100
    budget += 8 * math.ulp(budget) if budget else 0
    options = repair_options(topology, target_pct, levels_pct)
    current = [
        _percentage(topology.availability[name], f"{name}.availability_pct")
        for name in model.services
    ]
    price = []
    for name in model.services:
        value = 1.0 if costs_per_point is None else costs_per_point.get(name)
        if value is None:
            raise ValueError(f"add an improvement cost for {name!r} to the cost file.")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (
            math.isfinite(value) and value >= 0
        ):
            raise ValueError(f"set the improvement cost for {name!r} to a nonnegative number.")
        price.append(float(value))

    def own_downtime(i: int, pct: float) -> float:
        if model.shared[i] == 1.0:
            return (100 - pct) / 100
        return max(0.0, 1 - pct / 100 / model.shared[i])

    # Per service: (downtime, cost, availability) choices, cheapest first; index 0 keeps it.
    menu = [
        [(model.downtime[i], 0.0, current[i])] + [
            (own_downtime(i, level), price[i] * (level - current[i]), level)
            for level in options[name]
        ]
        for i, name in enumerate(model.services)
    ]
    downtime = list(model.downtime)
    start = model.failure(downtime)
    if start <= budget:
        return Repair([], 0.0, 100 - 100 * start, target_pct, 1)

    def result(
        picked: Sequence[int], evaluations: int, optimal: bool, floor: float = -1.0,
    ) -> Repair:
        after = list(model.downtime)
        for i, k in enumerate(picked):
            after[i] = menu[i][k][0]
        changes = [
            ServiceChange(model.services[i], current[i], menu[i][k][2],
                          menu[i][k][2] - current[i], menu[i][k][1])
            for i, k in enumerate(picked) if k
        ]
        changes.sort(key=lambda change: change.service)
        return Repair(
            changes, math.fsum(change.cost for change in changes),
            100 - 100 * model.failure(after), target_pct, evaluations, optimal, floor,
        )

    def cheaper(first: Repair | None, second: Repair | None) -> Repair | None:
        if first is None or second is None:
            return first or second
        low, high = sorted((first, second), key=lambda repair: repair.cost)
        if low.optimal and high.optimal:
            return low
        floor = min(first.lower_bound, second.lower_bound)
        return replace(low, optimal=low.cost <= floor, lower_bound=min(floor, low.cost))

    # One service moved to its exact threshold.
    single: Repair | None = None
    thresholds = check_availability(topology, target_pct).thresholds_pct
    for i, name in enumerate(model.services):
        level = thresholds[name]
        if level is None or level <= current[i]:
            continue
        # The threshold is rounded to a double; step up until the check accepts it.
        trial = list(downtime)
        for _ in range(64):
            trial[i] = own_downtime(i, level)
            if model.failure(trial) <= budget:
                break
            level = math.nextafter(level, math.inf)
        else:
            continue
        cost = price[i] * (level - current[i])
        if single is None or cost < single.cost:
            single = Repair(
                [ServiceChange(name, current[i], level, level - current[i], cost)],
                cost, target_pct, target_pct, 1,
            )

    best_downtime = list(downtime)
    for i, choices in enumerate(menu):
        best_downtime[i] = choices[-1][0]
    if model.failure(best_downtime) > budget:
        return single

    series = _series_repair(model.failure, menu, budget, bool(topology.common_causes))
    if series is not None:
        return cheaper(single, result(*series, True))

    # A change of downtime d lowers the failure probability by at most d (multilinear,
    # every slope in [0, 1]), so the cheapest cost per unit of downtime bounds the rest.
    gain = [choices[0][0] - choices[-1][0] for choices in menu]
    rate = [
        min((cost / (choices[0][0] - q) for q, cost, _ in choices[1:] if choices[0][0] > q),
            default=math.inf)
        for choices in menu
    ]
    order = sorted(
        (i for i in range(len(menu)) if len(menu[i]) > 1 and gain[i] > 0),
        key=lambda i: (rate[i], -gain[i], model.services[i]),
    )

    def bound(position: int, needed: float) -> float:
        """Least cost for the services from position on to remove `needed` failure mass."""
        total = 0.0
        for i in sorted(order[position:], key=rate.__getitem__):
            if needed <= 0:
                break
            take = min(needed, gain[i])
            total += take * rate[i]
            needed -= take
        return math.inf if needed > 1e-18 else total

    # Incumbent: start from every service at its top level, then undo the most
    # expensive steps that the target does not need.
    pick = [len(choices) - 1 for choices in menu]
    downtime = list(best_downtime)
    evaluations = 2
    steps = sorted(
        ((menu[i][k][1], i, k) for i in order for k in range(len(menu[i]) - 1)),
        key=lambda step: (-(menu[step[1]][-1][1] - step[0]), model.services[step[1]], step[2]),
    )
    moved = True
    while moved:
        moved = False
        for _, i, k in steps:
            if k >= pick[i]:
                continue
            before = downtime[i]
            downtime[i] = menu[i][k][0]
            evaluations += 1
            if model.failure(downtime) <= budget:
                pick[i], moved = k, True
            else:
                downtime[i] = before
    best = math.fsum(menu[i][k][1] for i, k in enumerate(pick))
    best_pick = list(pick)
    pick = [0] * len(menu)
    downtime = list(model.downtime)
    exhausted = False

    def search(position: int, cost: float) -> None:
        nonlocal best, best_pick, evaluations, exhausted
        if exhausted or cost >= best:
            return
        if evaluations >= search_limit:
            exhausted = True
            return
        evaluations += 1
        failure = model.failure(downtime)
        if failure <= budget:
            best, best_pick = cost, list(pick)
            return
        if position == len(order) or cost + bound(position, failure - budget) >= best:
            return
        i = order[position]
        for k in range(len(menu[i]) - 1, -1, -1):
            q, extra, _ = menu[i][k]
            pick[i], downtime[i] = k, q
            search(position + 1, cost + extra)
        pick[i], downtime[i] = 0, menu[i][0][0]

    root = min(bound(0, start - budget), best)
    search(0, 0.0)
    floor = root if exhausted else -1.0
    return cheaper(single, result(best_pick, evaluations, not exhausted, floor))


def _series_repair(
    failure: Callable[[list[float]], float],
    menu: Sequence[Sequence[tuple[float, float, float]]],
    budget: float,
    shared: bool,
) -> tuple[list[int], int] | None:
    """Optimal menu selection when failure is 1 - prod(1 - downtime), else None.

    Multiple-choice knapsack over integer cost units of 0.001 point: for each
    total cost, the largest reachable sum of log availability.
    """
    if shared:
        return None
    base = [choices[0][0] for choices in menu]
    probes = [base, [choices[-1][0] for choices in menu]] + [
        [q if j != i else menu[i][-1][0] for j, q in enumerate(base)] for i in range(len(menu))
    ]
    if any(
        not math.isclose(failure(p), 1 - math.prod(1 - q for q in p), rel_tol=1e-9, abs_tol=1e-15)
        for p in probes
    ) or len({failure([0.5 if j == i else 0.0 for j in range(len(menu))])
              for i in range(len(menu))} | {0.5}) != 1:
        return None
    weights = []
    for choices in menu:
        units = [cost * _UNITS_PER_POINT for _, cost, _ in choices]
        if any(abs(u - round(u)) > 1e-6 for u in units):
            return None
        weights.append([round(u) for u in units])
    gains = [[math.log1p(-q) - math.log1p(-choices[0][0]) for q, _, _ in choices]
             for choices in menu]
    need = math.log1p(-budget) - math.fsum(math.log1p(-q) for q in base)
    top = sum(w[-1] for w in weights)
    reach = [0.0] + [-math.inf] * top
    chosen = []
    for w, g in zip(weights, gains, strict=True):
        after = list(reach)
        choice = [0] * (top + 1)
        for k in range(1, len(w)):
            for cost in range(w[k], top + 1):
                value = reach[cost - w[k]] + g[k]
                if value > after[cost]:
                    after[cost], choice[cost] = value, k
        reach = after
        chosen.append(choice)
    evaluations = len(probes) + len(menu)
    for total in range(top + 1):
        if reach[total] < need - 1e-12:
            continue
        pick = [0] * len(menu)
        cost = total
        for i in range(len(menu) - 1, -1, -1):
            pick[i] = chosen[i][cost]
            cost -= weights[i][pick[i]]
        evaluations += 1
        if failure([menu[i][k][0] for i, k in enumerate(pick)]) <= budget:
            return pick, evaluations
    return None


def apply_repair(topology: AvailabilityTopology, repair: Repair) -> AvailabilityTopology:
    """The topology with every change of the repair applied."""
    availability = dict(topology.availability)
    for change in repair.changes:
        availability[change.service] = change.required_pct
    return AvailabilityTopology(
        topology.entrypoint, availability, topology.edges, topology.common_causes,
    )
