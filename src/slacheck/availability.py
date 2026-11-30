"""Exact availability of a typed graph, with optional common causes shared by services."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from slacheck.models import DependencyGraph

_NODE_LIMIT = 100_000


@dataclass(frozen=True)
class CommonCause:
    """A zone, node pool or other shared resource whose outage takes every member down."""

    name: str
    availability_pct: float
    members: tuple[str, ...]


@dataclass(frozen=True)
class AvailabilityTopology:
    entrypoint: str
    availability: Mapping[str, float | None]
    edges: list[tuple[str, str, str]]
    common_causes: Sequence[CommonCause] = ()

    @classmethod
    def from_dependency_graph(cls, graph: DependencyGraph) -> AvailabilityTopology:
        return cls(
            graph.entrypoint,
            {name: comp.slo.availability_pct for name, comp in graph.components.items()},
            [(e.source, e.target, e.edge_type) for e in graph.edges],
        )


@dataclass(frozen=True)
class AvailabilityCheck:
    achievable_pct: float
    target_pct: float
    feasible: bool
    thresholds_pct: dict[str, float | None]
    cause_thresholds_pct: dict[str, float | None] = field(default_factory=dict)
    independent_achievable_pct: float | None = None


@dataclass(frozen=True)
class ServiceImprovement:
    service: str
    current_pct: float
    required_pct: float
    increase_pp: float
    estimated_cost: float | None


def suggest_improvements(
    graph: DependencyGraph | AvailabilityTopology,
    result: AvailabilityCheck,
    costs_per_point: Mapping[str, float] | None = None,
) -> list[ServiceImprovement]:
    """Rank single-service repairs by supplied linear cost, or by percentage-point increase."""
    topology = (
        graph if isinstance(graph, AvailabilityTopology)
        else AvailabilityTopology.from_dependency_graph(graph)
    )
    if costs_per_point is not None:
        for name, price in costs_per_point.items():
            if name not in topology.availability:
                raise ValueError(f"remove unknown service {name!r} from the improvement costs.")
            if isinstance(price, bool) or not isinstance(price, (int, float)) or not (
                math.isfinite(price) and price >= 0
            ):
                raise ValueError(f"set the improvement cost for {name!r} to a nonnegative number.")
    if result.feasible:
        return []

    repairs = []
    for name, threshold in result.thresholds_pct.items():
        if threshold is None:
            continue
        value = topology.availability[name]
        current = _percentage(value, f"{name}.availability_pct")
        increase = threshold - current
        if increase <= 0:
            continue
        cost = None
        if costs_per_point is not None:
            if name not in costs_per_point:
                raise ValueError(f"add an improvement cost for {name!r} to the cost file.")
            cost = costs_per_point[name] * increase
            if not math.isfinite(cost):
                raise ValueError(f"lower the improvement cost for {name!r}; estimate overflow.")
        repairs.append(ServiceImprovement(name, current, threshold, increase, cost))
    return sorted(repairs, key=lambda repair: (
        repair.increase_pp if repair.estimated_cost is None else repair.estimated_cost,
        repair.increase_pp,
        repair.service,
    ))


class _DecisionDiagram:
    def __init__(self, size: int) -> None:
        self.nodes = [(size, 0, 0), (size, 1, 1)]
        self.unique: dict[tuple[int, int, int], int] = {}
        self.merged: dict[tuple[bool, int, int], int] = {}

    def node(self, variable: int, down: int, up: int) -> int:
        if down == up:
            return down
        key = (variable, down, up)
        if key in self.unique:
            return self.unique[key]
        if len(self.nodes) >= _NODE_LIMIT:
            raise ValueError(
                "availability graph exceeds the decision diagram limit; "
                "split it into smaller commitment scopes."
            )
        idx = len(self.nodes)
        self.unique[key] = idx
        self.nodes.append(key)
        return idx

    def merge(self, required: bool, a: int, b: int) -> int:
        if a > b:
            a, b = b, a
        if a == b:
            return a
        if a == 0:
            return 0 if required else b
        if a == 1:
            return b if required else 1
        key = (required, a, b)
        if key not in self.merged:
            if len(self.merged) >= _NODE_LIMIT:
                raise ValueError(
                    "availability graph exceeds the decision diagram limit; "
                    "split it into smaller commitment scopes."
                )
            va, da, ua = self.nodes[a]
            vb, db, ub = self.nodes[b]
            v = min(va, vb)
            self.merged[key] = self.node(
                v,
                self.merge(required, da if va == v else a, db if vb == v else b),
                self.merge(required, ua if va == v else a, ub if vb == v else b),
            )
        return self.merged[key]

    def group(self, required: bool, members: list[int]) -> int:
        result = int(required)
        for member in sorted(set(members), key=self.nodes.__getitem__, reverse=True):
            result = self.merge(required, result, member)
        return result

    def failure_and_slopes(self, root: int, downtime: list[float]) -> tuple[float, list[float]]:
        failure = [1.0, 0.0]
        for v, down, up in self.nodes[2:]:
            failure.append(downtime[v] * failure[down] + (1 - downtime[v]) * failure[up])
        reach = [0.0] * (root + 1)
        reach[root] = 1.0
        slopes = [0.0] * len(downtime)
        for idx in range(root, 1, -1):
            if reach[idx]:
                v, down, up = self.nodes[idx]
                mass = reach[idx]
                slopes[v] += mass * (failure[down] - failure[up])
                reach[down] += mass * downtime[v]
                reach[up] += mass * (1 - downtime[v])
        return failure[root], slopes


def _percentage(value: float | None, field: str) -> float:
    if value is None or not 0 <= value <= 100:
        raise ValueError(f"set {field} to an availability percentage between 0 and 100.")
    return value


@dataclass
class _Model:
    """Compiled failure function: one variable per reachable service, then one per cause."""

    diagram: _DecisionDiagram
    root: int
    services: list[str]
    causes: list[str]
    downtime: list[float]
    shared: list[float]

    def failure(self, downtime: Sequence[float]) -> float:
        nodes = self.diagram.nodes
        value = [1.0, 0.0]
        for v, down, up in nodes[2:self.root + 1]:
            value.append(downtime[v] * value[down] + (1 - downtime[v]) * value[up])
        return value[self.root]


def _compile(topology: AvailabilityTopology) -> _Model:
    entrypoint = topology.entrypoint
    if entrypoint not in topology.availability:
        raise ValueError(f"add entrypoint service {entrypoint!r} to components.")
    required: dict[str, list[str]] = {name: [] for name in topology.availability}
    fallback: dict[str, list[str]] = {name: [] for name in topology.availability}
    order: TopologicalSorter[str] = TopologicalSorter()
    for name in topology.availability:
        order.add(name)
    for a, b, kind in topology.edges:
        if a not in required or b not in required:
            unknown = a if a not in required else b
            raise ValueError(f"declare edge endpoint {unknown!r} in components.")
        group = required if kind == "conjunctive" else fallback
        group[a].append(b)
        order.add(a, b)
    try:
        order.prepare()
    except CycleError as exc:
        raise ValueError("remove dependency cycles from the topology before checking it.") from exc

    index: dict[str, int] = {}
    pending = [entrypoint]
    while pending:
        name = pending.pop()
        if name not in index:
            index[name] = len(index)
            pending.extend(reversed(required[name] + fallback[name]))

    causes: dict[str, int] = {}
    cause_up: list[float] = []
    exposure: dict[str, list[int]] = {name: [] for name in index}
    for cause in topology.common_causes:
        if cause.name in causes or cause.name in topology.availability:
            raise ValueError(f"give common cause {cause.name!r} a name used by nothing else.")
        up = _percentage(cause.availability_pct, f"common cause {cause.name}.availability_pct")
        if len(set(cause.members)) != len(cause.members):
            raise ValueError(f"list each member of common cause {cause.name!r} once.")
        for member in cause.members:
            if member not in topology.availability:
                raise ValueError(
                    f"declare member {member!r} of common cause {cause.name!r} in components."
                )
        members = [member for member in cause.members if member in index]
        if not members:
            continue
        causes[cause.name] = len(index) + len(causes)
        cause_up.append(up / 100)
        for member in members:
            exposure[member].append(causes[cause.name])

    downtime = []
    shared = []
    for name in index:
        percent = _percentage(topology.availability[name], f"{name}.availability_pct")
        if not exposure[name]:
            downtime.append((100 - percent) / 100)
            shared.append(1.0)
            continue
        measured = percent / 100
        factor = math.prod(cause_up[v - len(index)] for v in exposure[name])
        if measured > factor:
            raise ValueError(
                f"lower {name}.availability_pct or raise its common causes: a service cannot "
                "be more available than the resources it runs on."
            )
        downtime.append(1 - measured / factor if factor else 0.0)
        shared.append(factor)
    downtime.extend(1 - up for up in cause_up)

    diagram = _DecisionDiagram(len(downtime))
    roots: dict[str, int] = {}
    try:
        while order.is_active():
            ready = order.get_ready()
            for name in ready:
                if name not in index:
                    continue
                parts = [
                    diagram.node(index[name], 0, 1),
                    *(diagram.node(v, 0, 1) for v in exposure[name]),
                    *(roots[c] for c in required[name]),
                ]
                if fallback[name]:
                    parts.append(diagram.group(False, [roots[c] for c in fallback[name]]))
                roots[name] = diagram.group(True, parts)
            order.done(*ready)
    except RecursionError as exc:
        raise ValueError(
            "availability graph exceeds the decision diagram depth limit; "
            "split it into smaller commitment scopes."
        ) from exc
    return _Model(diagram, roots[entrypoint], list(index), list(causes), downtime, shared)


def check_availability(
    graph: DependencyGraph | AvailabilityTopology, target_pct: float,
) -> AvailabilityCheck:
    """Check entrypoint availability and return exact conditional thresholds.

    Distinct services have independent up/down states unless they share a
    common cause. Repeated references to one service use the same state. Each
    caller needs every conjunctive callee and at least one disjunctive callee
    if it has a disjunctive group.

    A common cause is one more up/down state that all its members need. Each
    declared service availability is the measured one, outages of its common
    causes included, so adding a common cause changes the correlation between
    members and not any single service availability.

    Thresholds hold all other service measurements fixed; None means the target
    cannot be met by changing that service alone. Unreachable services are not
    included. Raises ValueError for invalid inputs or excessive diagram size.
    """
    target_pct = _percentage(target_pct, "the target")
    topology = (
        graph if isinstance(graph, AvailabilityTopology)
        else AvailabilityTopology.from_dependency_graph(graph)
    )
    model = _compile(topology)
    downtime = model.downtime
    failure, slopes = model.diagram.failure_and_slopes(model.root, downtime)
    budget = (100 - target_pct) / 100
    tolerance = 8 * math.ulp(budget) if budget else 0

    def threshold(q: float, slope: float, ceiling: float) -> float | None:
        up = failure - q * slope
        down = failure + (1 - q) * slope
        if up > budget + tolerance:
            return None
        if down <= budget + tolerance:
            return 0.0
        return min(100.0 * ceiling, 100 * ceiling * (down - budget) / slope)

    count = len(model.services)
    thresholds = {
        name: threshold(q, slope, ceiling)
        for name, q, slope, ceiling in zip(
            model.services, downtime, slopes, model.shared, strict=False,
        )
    }
    cause_thresholds = {
        name: threshold(q, slope, 1.0)
        for name, q, slope in zip(model.causes, downtime[count:], slopes[count:], strict=True)
    }
    independent = None
    if model.causes:
        plain = _compile(AvailabilityTopology(
            topology.entrypoint, topology.availability, topology.edges,
        ))
        independent = 100 - 100 * plain.failure(plain.downtime)
    return AvailabilityCheck(
        achievable_pct=100 - 100 * failure,
        target_pct=target_pct,
        feasible=failure <= budget + tolerance,
        thresholds_pct=thresholds,
        cause_thresholds_pct=cause_thresholds,
        independent_achievable_pct=independent,
    )
