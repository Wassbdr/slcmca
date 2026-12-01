"""Common causes, joint repair and rule export."""

import json
import math
import random
import shutil
import subprocess
from itertools import product
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from slacheck.availability import AvailabilityTopology, CommonCause, check_availability
from slacheck.check_input import load_check_input
from slacheck.cli import app
from slacheck.interop import RuleFormat, export_rules
from slacheck.repair import apply_repair, joint_repair, repair_options

REPO = Path(__file__).resolve().parents[1]
SHOP = REPO / "examples" / "shop.yaml"
ZONES = REPO / "examples" / "shop-zones.yaml"
runner = CliRunner()


def brute_force(topology, target):
    """Cheapest repair of the documented form, by trying every selection."""
    best = min(
        (level - topology.availability[name]
         for name, level in check_availability(topology, target).thresholds_pct.items()
         if level is not None and level > topology.availability[name]),
        default=math.inf,
    )
    options = repair_options(topology, target)
    names = list(options)
    for pick in product(*([None, *options[name]] for name in names)):
        availability = dict(topology.availability)
        availability.update({n: v for n, v in zip(names, pick, strict=True) if v is not None})
        cost = math.fsum(availability[n] - topology.availability[n] for n in names)
        changed = AvailabilityTopology(
            topology.entrypoint, availability, topology.edges, topology.common_causes,
        )
        if cost < best and check_availability(changed, target).feasible:
            best = cost
    return best


def random_topology(rng, series):
    names = [f"s{i}" for i in range(rng.randint(3, 6))]
    edges = [
        (names[rng.randrange(i)], name, "conjunctive" if series or rng.random() < 0.6
         else "disjunctive")
        for i, name in enumerate(names) if i
    ]
    availability = {name: rng.choice((99.5, 99.9, 99.95, 99.99)) for name in names}
    return AvailabilityTopology(names[0], availability, edges)


@pytest.mark.parametrize("series", [True, False])
def test_joint_repair_matches_exhaustive_search(series):
    rng = random.Random(7 if series else 11)
    compared = 0
    for _ in range(40):
        topology = random_topology(rng, series)
        target = rng.choice((99.5, 99.9, 99.95, 99.99))
        repair = joint_repair(topology, target)
        reference = brute_force(topology, target)
        if check_availability(topology, target).feasible:
            assert repair is not None and not repair.changes
            continue
        if math.isinf(reference):
            assert repair is None
            continue
        assert repair is not None and repair.optimal
        assert repair.cost == pytest.approx(reference, rel=1e-9, abs=1e-12)
        assert check_availability(apply_repair(topology, repair), target).feasible
        compared += 1
    assert compared >= 10


def test_joint_repair_on_shop_needs_three_services():
    topology, _ = load_check_input(SHOP)
    repair = joint_repair(topology, 99.97)
    assert repair is not None
    assert [(c.service, c.required_pct) for c in repair.changes] == [
        ("cart", 99.995), ("catalog", 99.995), ("payment", 99.995),
    ]
    assert joint_repair(topology, 99.999) is None


def test_joint_repair_respects_costs():
    topology = AvailabilityTopology(
        "a", {"a": 99.9, "b": 99.9}, [("a", "b", "conjunctive")],
    )
    cheap_b = joint_repair(topology, 99.85, {"a": 5.0, "b": 1.0})
    assert cheap_b is not None and [c.service for c in cheap_b.changes] == ["b"]
    with pytest.raises(ValueError, match="improvement cost"):
        joint_repair(topology, 99.85, {"a": 1.0})


def test_common_cause_matches_state_enumeration():
    availability = {"api": 99.99, "db-a": 99.9, "db-b": 99.9}
    edges = [("api", "db-a", "disjunctive"), ("api", "db-b", "disjunctive")]
    zone = CommonCause("zone-a", 99.95, ("db-a", "db-b"))
    shared = check_availability(AvailabilityTopology("api", availability, edges, (zone,)), 99.95)
    own = 0.999 / 0.9995
    expected = 0.9999 * 0.9995 * (1 - (1 - own) ** 2)
    assert shared.achievable_pct == pytest.approx(100 * expected, abs=1e-10)
    assert shared.independent_achievable_pct == pytest.approx(
        100 * 0.9999 * (1 - 0.001 ** 2), abs=1e-10,
    )
    assert not shared.feasible
    assert shared.independent_achievable_pct >= 99.95


def test_common_cause_threshold_restores_feasibility():
    topology, target = load_check_input(ZONES)
    result = check_availability(topology, target)
    assert not result.feasible
    level = result.cause_thresholds_pct["zone-a"]
    assert level is not None
    members = {"db-primary", "db-replica"}
    own = {
        name: topology.availability[name] / topology.common_causes[0].availability_pct
        for name in members
    }
    raised = AvailabilityTopology(
        topology.entrypoint,
        {name: value if name not in members else own[name] * level
         for name, value in topology.availability.items()},
        topology.edges,
        (CommonCause("zone-a", level, tuple(sorted(members))),),
    )
    assert check_availability(raised, target).achievable_pct == pytest.approx(target, abs=1e-9)


def test_service_cannot_exceed_its_common_cause():
    topology = AvailabilityTopology(
        "a", {"a": 99.99}, [], (CommonCause("zone", 99.9, ("a",)),),
    )
    with pytest.raises(ValueError):
        check_availability(topology, 99.0)


def test_cli_reports_wrong_independent_verdict_and_joint_repair():
    text = runner.invoke(app, ["check", str(ZONES)])
    assert text.exit_code == 1
    assert "Achievable: 99.865%" in text.output
    assert "Ignoring common causes: 99.9149% (feasible)" in text.output
    report = runner.invoke(app, ["check", str(SHOP), "--slo", "99.97", "--joint-repair",
                                 "--format", "json"])
    joint = json.loads(report.output)["checks"][0]["joint_repair"]
    assert joint["optimal"] and len(joint["changes"]) == 3


@pytest.mark.parametrize("rule_format", list(RuleFormat))
def test_export_writes_one_document_per_service(rule_format, tmp_path):
    out = tmp_path / rule_format.value
    done = runner.invoke(app, ["export", str(SHOP), "--format", rule_format.value,
                               "--output", str(out)])
    assert done.exit_code == 0, done.output
    files = sorted(out.glob("*.yaml"))
    assert len(files) == 7
    payment = yaml.safe_load((out / "payment.yaml").read_text())
    objective = {
        RuleFormat.sloth: lambda d: d["slos"][0]["objective"],
        RuleFormat.pyrra: lambda d: float(d["spec"]["target"]),
        RuleFormat.openslo: lambda d: 100 * d["spec"]["objectives"][0]["target"],
    }[rule_format](payment)
    assert objective == pytest.approx(99.95)
    tool = {"sloth": "sloth", "pyrra": "pyrra", "openslo": "oslo"}[rule_format.value]
    executable = shutil.which(str(REPO / ".bench-tools" / tool)) or shutil.which(tool)
    if executable is None:
        return
    rules = tmp_path / "rules"
    rules.mkdir()
    for file in files:
        command = {
            "sloth": ["validate", "-i", str(file)],
            "pyrra": ["generate", f"--config-files={file}", f"--prometheus-folder={rules}"],
            "oslo": ["validate", "-f", str(file)],
        }[tool]
        run = subprocess.run([executable, *command], capture_output=True, text=True, check=False)
        assert run.returncode == 0, run.stdout + run.stderr
    if tool == "pyrra":
        assert len(list(rules.glob("*.yaml"))) == 7


def test_export_refuses_infeasible_target_unless_repaired(tmp_path):
    refused = runner.invoke(app, ["export", str(SHOP), "--slo", "99.94", "--format", "sloth",
                                  "--output", str(tmp_path / "no")])
    assert refused.exit_code == 1 and not (tmp_path / "no").exists()
    fixed = runner.invoke(app, ["export", str(SHOP), "--slo", "99.94", "--repair", "--format",
                                "pyrra", "--output", str(tmp_path / "yes")])
    assert fixed.exit_code == 0
    payment = yaml.safe_load((tmp_path / "yes" / "payment.yaml").read_text())
    assert float(payment["spec"]["target"]) == pytest.approx(99.9749877465, abs=1e-9)


def test_export_rejects_colliding_file_names():
    topology = AvailabilityTopology(
        "a.b", {"a.b": 99.9, "a_b": 99.9}, [("a.b", "a_b", "conjunctive")],
    )
    with pytest.raises(ValueError, match="rename"):
        export_rules(topology, check_availability(topology, 99.0), RuleFormat.sloth)


def test_search_limit_reports_best_found_with_a_lower_bound():
    rng = random.Random(7)
    availability = {"api": 99.99}
    edges = []
    for i in range(6):
        availability[f"mid{i}"] = rng.choice([99.5, 99.9, 99.95])
        edges.append(("api", f"mid{i}", "conjunctive"))
        for side in "ab":
            availability[f"store{i}{side}"] = rng.choice([99.0, 99.5, 99.9])
            edges.append((f"mid{i}", f"store{i}{side}", "disjunctive"))
    topology = AvailabilityTopology("api", availability, edges)
    target = 99.9
    proven = joint_repair(topology, target)
    limited = joint_repair(topology, target, search_limit=20)
    assert proven is not None and proven.optimal and proven.lower_bound == proven.cost
    assert limited is not None and not limited.optimal
    assert 0 < limited.lower_bound <= proven.cost <= limited.cost
    assert check_availability(apply_repair(topology, limited), target).feasible
