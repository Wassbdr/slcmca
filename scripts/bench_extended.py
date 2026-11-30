"""Public call graphs, joint repair and common causes. Run with make bench-extended."""

from __future__ import annotations

import json
import math
import random
import statistics
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from scripts.bench import (
    SEEDS,
    Case,
    Result,
    cases,
    find_tool,
    independent,
    legacy,
    oracle,
    run_tool,
    score,
    worksheet,
)

from slacheck.availability import AvailabilityTopology, CommonCause, check_availability
from slacheck.check_output import at_most
from slacheck.models import Component, DependencyEdge, DependencyGraph, SloValues
from slacheck.repair import (
    LEVELS_PCT,
    SEARCH_LIMIT,
    apply_repair,
    joint_repair,
    repair_options,
)

PUBLIC = Path("benchmarks/public")
DERIVED = Path(".bench-data/public")
SERVICE_LEVELS = (99.9, 99.95, 99.99)
STORE_LEVELS = (99.95, 99.99, 99.995)
TARGETS = (99.0, 99.5, 99.9)
PROTOCOL_SEEDS = (1, 2, 3)
ENUMERATION_LIMIT = 50_000


def public_cases(path: Path) -> list[Case]:
    """Three seeded SLO assignments and three targets per call graph."""
    raw = yaml.safe_load(path.read_text())
    result = []
    for seed in PROTOCOL_SEEDS:
        rng = random.Random(f"{path.stem}:{seed}")
        components = {
            part["name"]: Component(name=part["name"], slo=SloValues(availability_pct=rng.choice(
                STORE_LEVELS if part["kind"] == "store" else SERVICE_LEVELS,
            )))
            for part in raw["components"]
        }
        graph = DependencyGraph(
            components=components,
            edges=[DependencyEdge(**edge) for edge in raw["edges"]],
            entrypoint=raw["entrypoint"],
        )
        result.extend(
            Case(f"{path.stem}-{seed}-{round(target * 10)}", graph, target) for target in TARGETS
        )
    return result


def series(case: Case) -> Result:
    """Every edge is required, so availability is the product over reachable services."""
    up = {
        name: part.slo.availability_pct / 100  # type: ignore[operator]
        for name, part in case.graph.components.items()
    }
    total = math.prod(up.values())
    goal = case.target / 100
    thresholds: dict[str, float | None] = {}
    for name, value in up.items():
        others = total / value
        thresholds[name] = None if others < goal else 100 * goal / others
    return Result(total < goal, thresholds)


def topology(case: Case) -> AvailabilityTopology:
    return AvailabilityTopology.from_dependency_graph(case.graph)


def worksheet_repair(case: Case) -> tuple[float, bool]:
    """Split the error budget evenly over the services and round each up to a listed level."""
    plan = topology(case)
    names = list(check_availability(plan, case.target).thresholds_pct)
    share = (100 - case.target) / len(names)
    availability = dict(plan.availability)
    cost = 0.0
    for name in names:
        current = availability[name]
        assert current is not None
        if 100 - current > share:
            level = next((x for x in LEVELS_PCT if x >= 100 - share), LEVELS_PCT[-1])
            if level > current:
                availability[name] = level
                cost += level - current
    fixed = AvailabilityTopology(plan.entrypoint, availability, plan.edges)
    return cost, check_availability(fixed, case.target).feasible


def enumerate_repair(case: Case) -> float | None:
    """Cheapest menu selection by trying every one; None when there are too many."""
    plan = topology(case)
    options = repair_options(plan, case.target)
    if math.prod(len(levels) + 1 for levels in options.values()) > ENUMERATION_LIMIT:
        return None
    names = list(options)
    best = min(
        (level - plan.availability[name]  # type: ignore[operator]
         for name, level in check_availability(plan, case.target).thresholds_pct.items()
         if level is not None),
        default=math.inf,
    )
    for pick in product(*([None, *options[name]] for name in names)):
        cost = math.fsum(
            level - plan.availability[name]  # type: ignore[operator]
            for name, level in zip(names, pick, strict=True) if level is not None
        )
        if cost >= best:
            continue
        availability = dict(plan.availability)
        availability.update({n: v for n, v in zip(names, pick, strict=True) if v is not None})
        changed = AvailabilityTopology(plan.entrypoint, availability, plan.edges)
        if check_availability(changed, case.target).feasible:
            best = cost
    return None if math.isinf(best) else best


def repair_rows(name: str, group: list[Case]) -> dict:
    solved = proven = optimal = enumerated = sheet_feasible = cheaper = worse = 0
    ratios = []
    gaps = []
    for case in group:
        plan = topology(case)
        repair = joint_repair(plan, case.target)
        sheet_cost, sheet_ok = worksheet_repair(case)
        sheet_feasible += sheet_ok
        if repair is None:
            continue
        assert check_availability(apply_repair(plan, repair), case.target).feasible
        solved += 1
        proven += repair.optimal
        if not repair.optimal:
            gaps.append(100 * (repair.cost - repair.lower_bound) / repair.cost)
        reference = enumerate_repair(case)
        if reference is not None and repair.optimal:
            enumerated += 1
            optimal += math.isclose(repair.cost, reference, rel_tol=1e-9, abs_tol=1e-12)
        if sheet_ok:
            ratios.append(sheet_cost / repair.cost)
            cheaper += repair.cost < sheet_cost - 1e-12
            worse += repair.cost > sheet_cost + 1e-12
    return {
        "dataset": name, "cases": len(group), "solved": solved, "enumerated": enumerated,
        "optimal": optimal, "proven": proven, "worse": worse,
        "worksheet_feasible": sheet_feasible, "cheaper": cheaper,
        "ratio": statistics.median(ratios) if ratios else None,
        "largest_gap_pct": max(gaps) if gaps else None,
    }


def correlated() -> dict:
    """A redundant pair in one zone: same service availabilities, opposite verdicts."""
    availability = {"api": 99.99, "db-a": 99.9, "db-b": 99.9}
    edges = [("api", "db-a", "disjunctive"), ("api", "db-b", "disjunctive")]
    zone = CommonCause("zone-a", 99.95, ("db-a", "db-b"))
    shared = check_availability(AvailabilityTopology("api", availability, edges, (zone,)), 99.95)
    states = math.fsum(
        (0.9999 if api else 1e-4) * (0.9995 if z else 5e-4)
        * math.prod((0.999 / 0.9995) if up else (1 - 0.999 / 0.9995) for up in (a, b))
        for api, z, a, b in product((False, True), repeat=4)
        if api and z and (a or b)
    )
    return {
        "target": 99.95,
        "independent": shared.independent_achievable_pct,
        "common_cause": shared.achievable_pct,
        "enumerated": 100 * states,
        "feasible": shared.feasible,
    }


def main() -> None:
    datasets = {
        name: [c for path in sorted(root.glob("*.yaml")) for c in public_cases(path)]
        for name, root in (("Applications", PUBLIC), ("Alibaba traces", DERIVED))
    }
    graphs = {
        "Applications": len(list(PUBLIC.glob("*.yaml"))),
        "Alibaba traces": len(list(DERIVED.glob("*.yaml"))),
    }
    if not graphs["Alibaba traces"]:
        raise SystemExit("run python -m scripts.public_topologies --alibaba first.")
    tools = {tool: find_tool(tool) for tool in ("sloth", "pyrra", "oslo")}
    methods = {"slacheck independent": independent, "slacheck v2": legacy,
               "Hand error budget": worksheet}
    labels = {"sloth": "Sloth", "pyrra": "Pyrra", "oslo": "OpenSLO"}
    report: dict = {"public": [], "repair": [], "correlated": correlated()}
    lines = [
        "# Public call graphs, joint repair and common causes",
        "",
        "Regenerate with `make bench-extended`. Protocol and sources: [README](README.md).",
        "",
        "## Public call graphs",
        "",
        "Call graphs not written by the author. Each graph gets three seeded SLO assignments",
        "and three targets (99%, 99.5%, 99.9%). Every call is required, so the reference",
        "verdict and thresholds are the closed-form product over reachable services.",
        "",
    ]
    with TemporaryDirectory() as tmp:
        (Path(tmp) / "rules").mkdir()
        for name, group in datasets.items():
            truth = [series(case) for case in group]
            infeasible = sum(result.infeasible for result in truth)
            lines += [f"### {name}", "",
                      f"{graphs[name]} graphs, {len(group)} commitments, "
                      f"{infeasible} infeasible.", "",
                      "| Method | Recall | Precision | False positives | Thresholds matched |",
                      "| --- | ---: | ---: | ---: | ---: |"]
            rows = {label: [run(case) for case in group] for label, run in methods.items()}
            for tool, executable in tools.items():
                if executable:
                    rows[labels[tool]] = [
                        run_tool(tool, executable, Path(tmp), case)[0] for case in group
                    ]
            for label, predictions in rows.items():
                tp, fp, matched, total = score(truth, predictions)
                precision = f"{tp}/{tp + fp}" if tp + fp else "n/a"
                exact = f"{matched}/{total}" if label == "slacheck independent" else "not computed"
                lines.append(f"| {label} | {tp}/{infeasible} | {precision} | {fp} | {exact} |")
                report["public"].append({
                    "dataset": name, "method": label, "found": tp, "infeasible": infeasible,
                    "false_positives": fp, "graphs": graphs[name], "commitments": len(group),
                    "thresholds": matched if exact != "not computed" else None,
                    "thresholds_total": total if exact != "not computed" else None,
                })
            lines.append("")

    synthetic = [
        case for split, seeds in SEEDS.items() for seed in seeds for case in cases(split, seed)
    ]
    synthetic = [case for case in synthetic if oracle(case).infeasible]
    groups = {"Synthetic": synthetic}
    for name, group in datasets.items():
        groups[name] = [case for case in group if series(case).infeasible]
    lines += [
        "## Joint repair",
        "",
        "Infeasible commitments only. A repair moves one service to its exact threshold, or",
        f"any number of services to levels in {', '.join(f'{x:g}%' for x in LEVELS_PCT)}.",
        "The solver minimises the summed increase in percentage points. The worksheet",
        "splits the error budget evenly and rounds each short service up to a listed level.",
        "Proven minimal: the dynamic programme applied, or the branch and bound finished",
        f"within {SEARCH_LIMIT} evaluations. Otherwise the repair is the best found within",
        "that limit, and the gap is (cost - lower bound) / cost, where no repair from the",
        "menu costs less than the lower bound. Equal to",
        "enumeration: solver cost equals the cheapest selection found by trying every one,",
        f"on the cases with at most {ENUMERATION_LIMIT} selections.",
        "",
        "| Dataset | Infeasible | Solver repairs | Proven minimal | Best found, largest gap | "
        "Equal to enumeration | Worksheet repairs that work | Solver cheaper | Solver dearer | "
        "Median worksheet cost / solver cost |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, group in groups.items():
        row = repair_rows(name, group)
        report["repair"].append(row)
        ratio = "n/a" if row["ratio"] is None else f"{row['ratio']:.2f}"
        unproven = (
            "0" if row["largest_gap_pct"] is None
            else f"{row['solved'] - row['proven']}, gap up to {row['largest_gap_pct']:.1f}%"
        )
        lines.append(
            f"| {name} | {row['cases']} | {row['solved']}/{row['cases']} | "
            f"{row['proven']}/{row['solved']} | {unproven} | "
            f"{row['optimal']}/{row['enumerated']} | "
            f"{row['worksheet_feasible']}/{row['cases']} | "
            f"{row['cheaper']}/{row['worksheet_feasible']} | "
            f"{row['worse']}/{row['worksheet_feasible']} | {ratio} |"
        )
    case = report["correlated"]
    lines += [
        "",
        "Solver repairs below the infeasible count mean no selection from the menu meets the",
        "target. The cost ratio covers the cases where the worksheet repair works.",
        "",
        "## Common cause",
        "",
        "An API in front of two redundant databases at 99.9% each, both in one zone at 99.95%.",
        f"Target {case['target']:g}%. The service availabilities are the same in both rows.",
        "",
        "| Model | Achievable | Verdict |",
        "| --- | ---: | --- |",
        f"| Independent service states | {at_most(case['independent'])}% | feasible |",
        f"| Shared zone | {at_most(case['common_cause'])}% | "
        f"{'feasible' if case['feasible'] else 'infeasible'} |",
        f"| Enumeration of the 16 states | {at_most(case['enumerated'])}% | "
        f"{'feasible' if case['enumerated'] >= case['target'] else 'infeasible'} |",
        "",
        "Percentages are rounded down to four decimals; `extended.json` keeps every digit.",
        "The shared-zone value and the enumeration differ by less than 1e-9 points.",
        "",
    ]
    assert case["independent"] >= case["target"] > case["common_cause"]
    assert abs(case["common_cause"] - case["enumerated"]) < 1e-9
    Path("benchmarks/extended.md").write_text("\n".join(lines))
    Path("benchmarks/extended.json").write_text(json.dumps(report, indent=2) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
