import json
from pathlib import Path

import pytest
from jsonschema import Draft7Validator
from typer.testing import CliRunner

from slacheck.cli import app

_SARIF_SCHEMA = Path(__file__).with_name("sarif-schema-2.1.0.json")


@pytest.fixture
def topology(tmp_path):
    path = tmp_path / "shop graph.yaml"
    path.write_text(
        "entrypoint: web\n"
        "global_target: {availability_pct: 99.85}\n"
        "components:\n"
        "  - {name: web, slo: {availability_pct: 99.9}}\n"
        "  - {name: db, slo: {availability_pct: 99.91}}\n"
        "edges:\n"
        "  - {source: web, target: db}\n"
    )
    return path


def test_json_reports_conditional_repairs(topology):
    run = CliRunner().invoke(app, ["check", str(topology), "--format", "json"])
    assert run.exit_code == 1
    report = json.loads(run.stdout)
    assert report["schema_version"] == 1
    assert report["entrypoint"] == "web"
    assert not report["feasible"]
    exact, = report["checks"]
    assert exact["model"] == "independent"
    assert exact["achievable_pct"] == pytest.approx(99.9 * 0.9991)
    assert [repair["service"] for repair in exact["improvements"]] == ["web", "db"]
    web = exact["improvements"][0]
    assert web["required_pct"] == pytest.approx(99.85 / 0.9991)
    assert web["increase_pp"] == pytest.approx(99.85 / 0.9991 - 99.9)
    assert web["estimated_cost"] is None


def test_rank_costed_repairs_and_validate_cost_coverage(topology, tmp_path):
    path = tmp_path / "costs.yaml"
    commands = [
        "check", str(topology), "--format", "json",
        "--improvement-costs", str(path),
    ]
    path.write_text("web: 5\ndb: 1\n")
    run = CliRunner().invoke(app, commands)
    assert run.exit_code == 1
    repairs = json.loads(run.stdout)["checks"][0]["improvements"]
    db, web = repairs
    assert [db["service"], web["service"]] == ["db", "web"]
    assert db["estimated_cost"] < web["estimated_cost"]

    path.write_text("web: 5\n")
    run = CliRunner().invoke(app, commands)
    assert run.exit_code == 2
    assert "add an improvement cost for 'db'" in run.output


def test_sarif_has_encoded_source_path_and_actionable_repair(topology, monkeypatch):
    monkeypatch.chdir(topology.parent)
    run = CliRunner().invoke(
        app, ["check", topology.name, "--format", "sarif"],
    )
    assert run.exit_code == 1
    report = json.loads(run.stdout)
    assert report["version"] == "2.1.0"
    checked, = report["runs"]
    issue, = checked["results"]
    rule, = checked["tool"]["driver"]["rules"]
    assert rule["id"] == issue["ruleId"] == "availability.infeasible"
    location = issue["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "shop%20graph.yaml"
    assert "improve web" in issue["message"]["text"]
    assert issue["level"] == "error"


def test_sarif_level_changes_severity_but_not_exit_code(topology):
    run = CliRunner().invoke(
        app, ["check", str(topology), "--format", "sarif", "--sarif-level", "warning"],
    )
    assert run.exit_code == 1
    assert json.loads(run.stdout)["runs"][0]["results"][0]["level"] == "warning"


def test_feasible_sarif_has_no_results(topology):
    run = CliRunner().invoke(
        app, ["check", str(topology), "--format", "sarif", "--slo", "99.8"],
    )
    assert run.exit_code == 0, run.output
    assert json.loads(run.stdout)["runs"][0]["results"] == []


@pytest.mark.parametrize(
    ("options", "exit_code"),
    [([], 1), (["--slo", "99.8"], 0), (["--method", "v2"], 1), (["--both"], 1)],
)
def test_sarif_matches_official_schema(topology, options, exit_code):
    run = CliRunner().invoke(app, ["check", str(topology), "--format", "sarif", *options])
    assert run.exit_code == exit_code, run.output
    schema = json.loads(_SARIF_SCHEMA.read_text(encoding="utf-8"))
    Draft7Validator(schema).validate(json.loads(run.stdout))


def test_legacy_both_can_emit_json(topology):
    run = CliRunner().invoke(app, ["check", str(topology), "--both", "--format", "json"])
    assert run.exit_code == 1
    report = json.loads(run.stdout)
    assert [check["model"] for check in report["checks"]] == ["v1", "v2"]
    assert report["checks"][-1]["faults"]


def test_text_rounds_in_the_safe_direction_and_json_does_not():
    shop = Path(__file__).resolve().parents[1] / "examples" / "shop.yaml"
    text = CliRunner().invoke(app, ["check", str(shop), "--slo", "99.94"]).output
    assert "Achievable: 99.915%" in text
    assert "payment: 99.95% -> 99.975% (+0.025 points)" in text
    more = CliRunner().invoke(
        app, ["check", str(shop), "--slo", "99.94", "--precision", "10"]).output
    assert "payment: 99.95% -> 99.9749877465% (+0.0249877465 points)" in more
    report = json.loads(CliRunner().invoke(
        app, ["check", str(shop), "--slo", "99.94", "--format", "json"]).stdout)
    exact = report["checks"][0]["thresholds_pct"]["payment"]
    assert 99.9749877464 < exact < 99.975
    sarif = json.loads(CliRunner().invoke(
        app, ["check", str(shop), "--slo", "99.94", "--format", "sarif"]).stdout)
    message = sarif["runs"][0]["results"][0]["message"]["text"]
    assert "achievable availability 99.915%" in message and "payment to 99.975%" in message


@pytest.mark.parametrize(("value", "up", "down"), [
    (99.9749877465, "99.975", "99.9749"),
    (99.9150209983, "99.9151", "99.915"),
    (99.95000000000002, "99.95", "99.95"),
    (100.0, "100", "100"),
])
def test_rounding_helpers(value, up, down):
    from slacheck.check_output import at_least, at_most

    assert at_least(value) == up
    assert at_most(value) == down
