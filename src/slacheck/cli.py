"""slacheck CLI (typer). Offline-first: --source fixture is the default.

Commands:
  analyze   run the pipeline and print envelope + faults (fixture or live)
  check     check a self-contained topology YAML against a target SLO (v1 and/or v2)
  export    write Sloth, Pyrra or OpenSLO documents for a feasible topology
  eval      reproduce the fault-detection table (v1 vs v2) on the injected-fault dataset
  publish   build the dashboard and push it to Datadog (live, needs dashboards_write)
  record    capture live API responses into fixtures/datadog/ (live, needs keys)
  catalog   point to the Datadog API catalog doc
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING

import typer
import yaml

from slacheck.availability import (
    AvailabilityCheck,
    ServiceImprovement,
    check_availability,
    suggest_improvements,
)
from slacheck.check_input import load_check_input
from slacheck.check_output import (
    PRECISION,
    Finding,
    OutputFormat,
    SarifLevel,
    at_least,
    at_most,
    increase,
    sarif_report,
)
from slacheck.graph.trace_import import TraceSource
from slacheck.interop import ERRORS, TOTAL, RuleFormat, export_rules
from slacheck.openslo import load_openslo_target
from slacheck.repair import Repair, apply_repair, joint_repair

if TYPE_CHECKING:
    from slacheck.models import SloValues, Verdict
    from slacheck.pipeline import AnalysisResult

app = typer.Typer(add_completion=False, help="Check service-level commitments.")

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REPO_EVAL = _REPO_ROOT / "fixtures" / "eval"
_EVAL_DATASET = _REPO_EVAL if _REPO_EVAL.is_dir() else Path(__file__).parent / "eval_fixtures"


def _apply_cost_overrides(result: AnalysisResult, path_file: Path | None) -> None:
    """Inject per-service EUR/h from a YAML override file into the path components in place.

    Datadog has no per-service cost (catalog §5); this is the only honest way to enable
    the cost SLO. File shape: ``{service_name: eur_per_hour}``.
    """
    if path_file is None:
        return
    overrides = yaml.safe_load(path_file.read_text()) or {}
    for comp in result.path:
        if comp.name in overrides:
            comp.slo = comp.slo.model_copy(update={"cost_eur_h": float(overrides[comp.name])})


def _build_target(
    max_latency_ms: float | None,
    min_availability_pct: float | None,
    max_cost_eur_h: float | None,
) -> SloValues | None:
    if max_latency_ms is None and min_availability_pct is None and max_cost_eur_h is None:
        return None
    from slacheck.models import SloValues

    return SloValues(
        response_time_ms=max_latency_ms,
        availability_pct=min_availability_pct,
        cost_eur_h=max_cost_eur_h,
    )


def _render(v: Verdict, entrypoint: str, constraint: str, paper_version: str) -> None:
    env = v.envelope
    typer.echo(f"\nEntrypoint : {entrypoint}")
    typer.echo(f"Constraint : {constraint}")
    typer.echo(f"Paper version : {paper_version}")
    label = "Topological order" if paper_version == "v2" else "Critical path"
    typer.echo(f"{label} : {' -> '.join(env.path)}")
    typer.echo("\nAchievable envelope (A*):")
    typer.echo(f"  latency      : {env.response_time_ms!r} ms")
    typer.echo(f"  availability : {env.availability_pct!r} %")
    typer.echo(f"  cost         : {env.cost_eur_h!r} EUR/h")

    if v.commit_envelope is not None:
        ce = v.commit_envelope
        typer.echo("\nSafely committable envelope (A_commit, after γ margins):")
        typer.echo(f"  latency      : {ce.response_time_ms!r} ms")
        typer.echo(f"  availability : {ce.availability_pct!r} %")
        typer.echo(f"  cost         : {ce.cost_eur_h!r} EUR/h")
    if v.weights:
        typer.echo("\nStructural weights (wᵢ):")
        for name, w in v.weights.items():
            typer.echo(f"  {name}: {w:.4f}")

    if v.faults:
        typer.secho(f"\nOVER-COMMITMENT FAULTS ({len(v.faults)}):", fg=typer.colors.RED, bold=True)
        for f in v.faults:
            typer.secho(f"  [{f.direction}/{f.metric}] {f.message}", fg=typer.colors.RED)
    else:
        typer.secho("\nNo over-commitment faults.", fg=typer.colors.GREEN)

    if v.notes:
        typer.echo("\nNotes:")
        for n in v.notes:
            typer.echo(f"  - {n}")


@app.command(name="analyze")
def analyze_cmd(
    entrypoint: str = typer.Option(..., "--entrypoint", "-e", help="Entrypoint service."),
    constraint: str = typer.Option("latency", "--constraint", "-c", help="latency | availability"),
    source: str = typer.Option("fixture", "--source", help="fixture | live | declared"),
    topology: Path | None = typer.Option(None, help="Topology YAML (for --source declared)."),
    metrics_from: str = typer.Option("fixture", help="declared source: live | fixture metrics."),
    paper_version: str = typer.Option("v1", "--paper-version", help="v1 | v2"),
    sink: str | None = typer.Option(None, "--sink", help="Optional target/sink service."),
    max_latency_ms: float | None = typer.Option(None, help="Global target: max latency (ms)."),
    min_availability_pct: float | None = typer.Option(None, help="Global target: min avail (%)."),
    max_cost_eur_h: float | None = typer.Option(None, help="Global target: max cost (EUR/h)."),
    cost_overrides: Path | None = typer.Option(None, help="YAML of per-service EUR/h (exact)."),
    pricing: Path | None = typer.Option(None, help="YAML cloud unit prices (k8s cost model)."),
    service_prefix: str | None = typer.Option(None, help="Keep only services with this prefix."),
    exclude_contains: str | None = typer.Option(None, help="Drop services whose name has this."),
    edge_overrides: Path | None = typer.Option(None, help="YAML of disjunctive groups (v2)."),
    knowledge_base: Path | None = typer.Option(None, help="YAML knowledge base / margins (v2)."),
) -> None:
    """Run the pipeline and print the envelope and any faults."""
    from slacheck.datadog.source import get_source
    from slacheck.pipeline import analyze

    src = get_source(source, topology=topology, metrics_from=metrics_from)  # type: ignore[arg-type]
    target = _build_target(max_latency_ms, min_availability_pct, max_cost_eur_h)
    svc_filter: dict | None = None
    if service_prefix or exclude_contains:
        svc_filter = {}
        if service_prefix:
            svc_filter["include_prefix"] = service_prefix
        if exclude_contains:
            svc_filter["exclude_contains"] = exclude_contains
    edges = yaml.safe_load(edge_overrides.read_text()) if edge_overrides else None
    kb = None
    if knowledge_base is not None:
        from slacheck.models import KnowledgeBase

        kb = KnowledgeBase(**yaml.safe_load(knowledge_base.read_text()))
    price = None
    if pricing is not None:
        from slacheck.models import Pricing

        price = Pricing(**yaml.safe_load(pricing.read_text()))
    result = analyze(
        src, entrypoint, constraint, target=target, sink=sink,  # type: ignore[arg-type]
        paper_version=paper_version, edge_overrides=edges, kb=kb, pricing=price,  # type: ignore[arg-type]
        service_filter=svc_filter,
    )
    _apply_cost_overrides(result, cost_overrides)
    if cost_overrides is not None and paper_version == "v1":
        # re-evaluate now that costs are present (v1 path only)
        from slacheck.envelope.faults import evaluate

        result.verdict = evaluate(result.path, target)
    _render(result.verdict, result.entrypoint, result.constraint, result.paper_version)


@app.command()
def publish(
    entrypoint: str = typer.Option(..., "--entrypoint", "-e"),
    constraint: str = typer.Option("latency", "--constraint", "-c"),
    source: str = typer.Option("live", "--source"),
    paper_version: str = typer.Option("v2", "--paper-version", help="v1 | v2"),
    sink: str | None = typer.Option(None, "--sink"),
    min_availability_pct: float | None = typer.Option(None),
    max_latency_ms: float | None = typer.Option(None),
    pricing: Path | None = typer.Option(None, help="YAML cloud unit prices (k8s cost model)."),
    service_prefix: str | None = typer.Option(None, help="Keep only services with this prefix."),
    exclude_contains: str | None = typer.Option(None, help="Drop services whose name has this."),
    title: str | None = typer.Option(None, help="Dashboard title (idempotent key)."),
    dry_run: bool = typer.Option(False, help="Build the JSON but do not push."),
) -> None:
    """Build the verdict dashboard and push it to Datadog."""
    from slacheck.dashboard.builder import build_dashboard
    from slacheck.datadog.source import get_source
    from slacheck.pipeline import analyze

    src = get_source(source)  # type: ignore[arg-type]
    target = _build_target(max_latency_ms, min_availability_pct, None)
    svc_filter: dict | None = None
    if service_prefix or exclude_contains:
        svc_filter = {}
        if service_prefix:
            svc_filter["include_prefix"] = service_prefix
        if exclude_contains:
            svc_filter["exclude_contains"] = exclude_contains
    price = None
    if pricing is not None:
        from slacheck.models import Pricing

        price = Pricing(**yaml.safe_load(pricing.read_text()))
    result = analyze(
        src, entrypoint, constraint, target=target, sink=sink,  # type: ignore[arg-type]
        paper_version=paper_version, pricing=price, service_filter=svc_filter,  # type: ignore[arg-type]
    )
    dashboard = build_dashboard(result, title=title)

    if dry_run:
        typer.echo(json.dumps(dashboard, indent=2))
        return

    from slacheck.config import Settings
    from slacheck.dashboard.publisher import publish as do_publish

    url = do_publish(dashboard, Settings())
    typer.secho(f"Published: {url}", fg=typer.colors.GREEN)


@app.command()
def record(
    out: Path = typer.Option(_REPO_ROOT / "fixtures" / "datadog", help="Output fixtures dir."),
) -> None:
    """Capture live Datadog responses into fixtures/. Resilient: records what it can,
    reports which endpoints are denied (so you know exactly which scopes to request)."""
    from slacheck.datadog.source import get_source

    src = get_source("live")
    out.mkdir(parents=True, exist_ok=True)
    captures = {
        "service_dependencies.json": lambda: src.service_dependencies(),
        "metrics_latency_p99.json": lambda: src.metric_series("latency_p99"),
        "metrics_error_rate.json": lambda: src.metric_series("error_count"),
        "metrics_request_rate.json": lambda: src.metric_series("request_count"),
        "slo_list.json": lambda: src.list_slos(),
    }
    ok, failed = 0, 0
    for name, fetch in captures.items():
        try:
            payload = fetch()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            reason = str(exc).splitlines()[0]
            typer.secho(f"SKIP {name}: {type(exc).__name__}: {reason}", fg=typer.colors.YELLOW)
            continue
        (out / name).write_text(json.dumps(payload, indent=2))
        ok += 1
        typer.secho(f"wrote {out / name}", fg=typer.colors.GREEN)

    typer.echo(f"\nCaptured {ok}/{ok + failed} endpoints.")
    if failed:
        typer.secho(
            "Some endpoints were denied: grant the app key the scopes in "
            "docs/datadog_api_catalog.md ('Access checklist') and re-run.",
            fg=typer.colors.YELLOW,
        )


@app.command()
def doctor() -> None:
    """Check that .env credentials + site are accepted by Datadog (no key is printed)."""
    from slacheck.config import Settings

    settings = Settings()
    api_state = "set" if settings.api_key else "MISSING"
    app_state = "set" if settings.app_key else "MISSING"
    typer.echo(
        f"site={settings.site}  env={settings.env}  "
        f"api_key={api_state}  app_key={app_state}"
    )

    if not settings.has_credentials:
        typer.secho(
            "Missing DD_API_KEY and/or DD_APP_KEY in .env. "
            "Read endpoints (topology, metrics, dashboards) require BOTH keys.",
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=1)

    from slacheck.datadog.live_client import LiveClient

    try:
        ok = LiveClient(settings).validate()
    except Exception as exc:  # noqa: BLE001
        typer.secho(f"Validation call failed: {exc}", fg=typer.colors.RED)
        typer.secho(
            "If this is a 403, confirm DD_SITE (EU vs US) and the app key scopes.",
            fg=typer.colors.YELLOW,
        )
        raise typer.Exit(code=1) from exc

    if ok:
        typer.secho("Credentials valid for this site.", fg=typer.colors.GREEN)
    else:
        typer.secho("API key rejected for this site: check DD_SITE.", fg=typer.colors.RED)
        raise typer.Exit(code=1)


@app.command(name="eval")
def eval_cmd(
    dataset: Path = typer.Option(_EVAL_DATASET, help="Eval dataset dir."),
    paper_version: str = typer.Option("v2", "--paper-version", help="v1 | v2"),
    both: bool = typer.Option(False, help="Show v1 and v2 side by side."),
    latex: bool = typer.Option(False, help="Emit a paper-ready LaTeX table (v1 vs v2)."),
) -> None:
    """Reproduce the paper's fault-detection Table I for v1 and/or v2."""
    from slacheck.eval.runner import format_latex, format_table, run_eval

    if not any(dataset.glob("*/*.yaml")):
        typer.secho(
            f"No scenarios under {dataset}. Pass --dataset DIR (one sub-directory per class).",
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=2)

    if latex:
        v1, v2 = run_eval(dataset, "v1"), run_eval(dataset, "v2")
        typer.echo(format_latex(v1, v2))
        return

    versions = ["v1", "v2"] if both else [paper_version]
    for ver in versions:
        report = run_eval(dataset, ver)  # type: ignore[arg-type]
        typer.echo(format_table(report, ver))
        typer.echo("")


@app.command()
def check(
    topology: Path = typer.Argument(
        ..., exists=True, dir_okay=False, help="Topology or OpenSLO YAML."
    ),
    slo: float | None = typer.Option(None, "--slo", help="Target availability (%), e.g. 99.9."),
    max_latency_ms: float | None = typer.Option(None, help="Target max end-to-end latency (ms)."),
    max_cost_eur_h: float | None = typer.Option(None, help="Target max cost (EUR/h)."),
    method: str | None = typer.Option(
        None, "--method", "--paper-version", help="exact (default) | v1 | v2",
    ),
    both: bool = typer.Option(False, help="Run v1 (baseline) and v2 (full method) in turn."),
    independent: bool = typer.Option(
        False, "--independent", help="Deprecated alias for --method exact."
    ),
    graph_file: Path | None = typer.Option(
        None, "--graph", exists=True, dir_okay=False, help="Topology YAML for an OpenSLO input."
    ),
    slo_name: str | None = typer.Option(None, help="Select an SLO in an OpenSLO bundle."),
    output_format: OutputFormat = typer.Option(OutputFormat.text, "--format", help="Report type."),
    sarif_level: SarifLevel = typer.Option(
        SarifLevel.error, "--sarif-level",
        help="Severity of SARIF results. The exit code does not change."),
    precision: int = typer.Option(
        PRECISION, "--precision", min=0, max=12,
        help="Decimals of a percentage in text and SARIF. Requirements round up, "
             "achievable values round down. JSON is never rounded."),
    improvement_costs: Path | None = typer.Option(
        None, exists=True, dir_okay=False, help="YAML mapping of service to cost per point."
    ),
    want_joint: bool = typer.Option(
        False, "--joint-repair", help="Also report a least-cost repair across several services."
    ),
) -> None:
    """Check a declared topology, or an OpenSLO availability target with --graph.

    By default, check availability with independent service states and no safety margins.
    Command-line targets override targets in the input. Exits 1 when the last check finds a fault.
    """
    if slo_name is not None and graph_file is None:
        raise typer.BadParameter("--slo-name requires OpenSLO YAML with --graph.")
    if method not in (None, "exact", "v1", "v2"):
        raise typer.BadParameter("Use --method exact, v1 or v2.")
    if (independent and (both or method in ("v1", "v2"))) or (both and method == "exact"):
        raise typer.BadParameter("Use --method exact or paper methods, not both.")
    exact = not both and method in (None, "exact")
    if improvement_costs is not None and not exact:
        raise typer.BadParameter("--improvement-costs requires the exact method.")
    if want_joint and not exact:
        raise typer.BadParameter("--joint-repair requires the exact method.")
    if exact:
        if max_latency_ms is not None or max_cost_eur_h is not None:
            raise typer.BadParameter("The exact method checks only availability; use --method v2.")
        try:
            graph, goal_pct = load_check_input(graph_file or topology)
            if graph_file is not None:
                goal_pct = _openslo_availability(topology, slo_name, graph.entrypoint)
            if slo is not None:
                goal_pct = slo
            if goal_pct is None:
                raise ValueError("Pass --slo or set global_target.availability_pct.")
            result = check_availability(graph, goal_pct)
            costs = _read_improvement_costs(improvement_costs)
            repairs = suggest_improvements(graph, result, costs)
            joint = (
                joint_repair(graph, goal_pct, costs)
                if want_joint and not result.feasible else None
            )
        except (ValueError, OSError, yaml.YAMLError) as exc:
            raise typer.BadParameter(str(exc)) from exc
        if output_format is OutputFormat.text:
            _render_independent_check(result, repairs, precision)
            if want_joint and not result.feasible:
                _render_joint_repair(joint, precision)
        elif output_format is OutputFormat.json:
            report = {"model": "independent", **asdict(result), "improvements": [
                asdict(repair) for repair in repairs
            ]}
            if want_joint:
                report["joint_repair"] = None if joint is None else asdict(joint)
            _write_check_json(graph.entrypoint, result.feasible, [report])
        else:
            findings = (
                [] if result.feasible
                else [_availability_finding(result, repairs, precision)]
            )
            typer.echo(json.dumps(sarif_report(topology, findings, sarif_level), indent=2))
        if not result.feasible:
            raise typer.Exit(code=1)
        return

    from slacheck.envelope.faults import evaluate as evaluate_v1
    from slacheck.envelope.v2.evaluate_v2 import evaluate_v2
    from slacheck.eval.runner import load_scenario
    from slacheck.models import SloValues

    try:
        sc = load_scenario(graph_file or topology)
        paper_graph = sc["graph"]
        target = sc["target"]
        if graph_file is not None:
            target = (target or SloValues()).model_copy(
                update={"availability_pct": _openslo_availability(
                    topology, slo_name, paper_graph.entrypoint,
                )}
            )
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
        raise typer.BadParameter(
            f"Could not load check input: {exc}. See examples/shop.yaml for the topology format."
        ) from exc
    overrides = {
        "availability_pct": slo,
        "response_time_ms": max_latency_ms,
        "cost_eur_h": max_cost_eur_h,
    }
    overrides = {k: v for k, v in overrides.items() if v is not None}
    if overrides:
        target = (target or SloValues()).model_copy(update=overrides)

    if target is not None and output_format is OutputFormat.text:
        typer.echo(f"Target Global-SLO : {target.model_dump(exclude_none=True)}")

    reports = []
    findings = []
    for ver in ["v1", "v2"] if both else [method or "v2"]:
        if ver == "v1":
            path = [paper_graph.components[n] for n in paper_graph.topological_order()]
            verdict = evaluate_v1(path, target)
            if sc["strategies"]:
                verdict.notes.append(
                    f"v1 has no reconfiguration model: {len(sc['strategies'])} elasticity "
                    "strategy(ies) in this file were not checked."
                )
        else:
            verdict = evaluate_v2(
                paper_graph, target, sc["kb"], sc["strategies"], sc["target_slos"]
            )
        if output_format is OutputFormat.text:
            typer.secho(f"\n=== {ver} ===", bold=True)
            _render(verdict, paper_graph.entrypoint, "availability", ver)
        elif output_format is OutputFormat.json:
            reports.append({"model": ver, "feasible": verdict.feasible, **verdict.model_dump()})
        else:
            findings.extend(
                Finding(f"{ver}.{fault.metric}.{fault.direction}", fault.message)
                for fault in verdict.faults
            )
    if output_format is OutputFormat.json:
        _write_check_json(paper_graph.entrypoint, verdict.feasible, reports)
    elif output_format is OutputFormat.sarif:
        typer.echo(json.dumps(sarif_report(topology, findings, sarif_level), indent=2))
    if not verdict.feasible:
        raise typer.Exit(code=1)


def _openslo_availability(path: Path, name: str | None, entrypoint: str) -> float:
    goal = load_openslo_target(path, name)
    if entrypoint != goal.service:
        raise ValueError(f"set the topology entrypoint to {goal.service!r} (spec.service).")
    return goal.availability_pct


def _read_improvement_costs(path: Path | None) -> dict[str, float] | None:
    if path is None:
        return None
    costs = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(costs, dict):
        raise ValueError("use a YAML mapping of service names to costs per percentage point.")
    return costs


def _write_check_json(entrypoint: str, feasible: bool, reports: list[dict]) -> None:
    typer.echo(json.dumps({
        "schema_version": 1, "entrypoint": entrypoint, "feasible": feasible, "checks": reports,
    }, indent=2))


def _availability_finding(
    result: AvailabilityCheck, repairs: list[ServiceImprovement], precision: int = PRECISION,
) -> Finding:
    message = (
        f"Target {result.target_pct:.12g}% exceeds achievable availability "
        f"{at_most(result.achievable_pct, precision)}%."
    )
    if repairs:
        first = repairs[0]
        message += (
            f" Top-ranked repair: improve {first.service} to "
            f"{at_least(first.required_pct, precision)}%."
        )
    else:
        message += " No single-service improvement can meet this target."
    return Finding("availability.infeasible", message)


def _meets(achievable_pct: float, target_pct: float) -> bool:
    budget = (100 - target_pct) / 100
    return (100 - achievable_pct) / 100 <= budget + 8 * math.ulp(budget)


def _render_joint_repair(repair: Repair | None, precision: int = PRECISION) -> None:
    if repair is None:
        typer.echo("No joint repair from the listed levels can meet this target.")
        return
    if repair.optimal:
        typer.echo("Joint repair (minimum total cost):")
    else:
        gap = 100 * (repair.cost - repair.lower_bound) / repair.cost
        typer.echo(
            f"Joint repair (best found, not proven minimal; any repair costs at least "
            f"{repair.lower_bound:.4g}, gap {gap:.1f}%):"
        )
    for change in repair.changes:
        typer.echo(
            f"  {change.service}: {change.current_pct:.12g}% -> "
            f"{at_least(change.required_pct, precision)}% "
            f"(+{increase(change.current_pct, change.required_pct, precision)} points)"
        )
    typer.echo(
        f"  cost {repair.cost:.4g}; achievable {at_most(repair.achievable_pct, precision)}%"
    )


def _render_independent_check(
    result: AvailabilityCheck, repairs: list[ServiceImprovement], precision: int = PRECISION,
) -> None:
    if result.independent_achievable_pct is None:
        typer.echo("Model: independent service states, no margins.")
    else:
        typer.echo("Model: declared common causes, no margins.")
    typer.echo(f"Target: {result.target_pct:.12g}%")
    typer.echo(f"Achievable: {at_most(result.achievable_pct, precision)}%")
    if result.independent_achievable_pct is not None:
        ignored = result.independent_achievable_pct
        verdict = "feasible" if _meets(ignored, result.target_pct) else "infeasible"
        typer.echo(f"Ignoring common causes: {at_most(ignored, precision)}% ({verdict})")
    typer.echo("Minimum availability, other services unchanged:")
    for name, threshold in result.thresholds_pct.items():
        value = (
            "not repairable alone" if threshold is None
            else f"{at_least(threshold, precision)}%"
        )
        typer.echo(f"  {name}: {value}")
    if result.cause_thresholds_pct:
        typer.echo("Minimum availability of each common cause:")
        for name, threshold in result.cause_thresholds_pct.items():
            value = (
                "not repairable alone" if threshold is None
                else f"{at_least(threshold, precision)}%"
            )
            typer.echo(f"  {name}: {value}")
    typer.echo("Feasible" if result.feasible else "Infeasible")
    if repairs:
        priced = repairs[0].estimated_cost is not None
        ranking = "estimated cost" if priced else "smallest increase"
        typer.echo(f"Single-service repairs, by {ranking}:")
        for i, repair in enumerate(repairs, 1):
            estimate = repair.estimated_cost
            price = f"; cost {estimate:.4g}" if estimate is not None else ""
            typer.echo(
                f"  {i}. {repair.service}: {repair.current_pct:.12g}% -> "
                f"{at_least(repair.required_pct, precision)}% "
                f"(+{increase(repair.current_pct, repair.required_pct, precision)} points"
                f"{price})"
            )
    elif not result.feasible:
        typer.echo("No single-service improvement can meet this target.")


@app.command()
def export(
    topology: Path = typer.Argument(..., exists=True, dir_okay=False, help="Topology YAML."),
    rule_format: RuleFormat = typer.Option(..., "--format", help="Target tool."),
    output: Path = typer.Option(..., "--output", file_okay=False, help="Directory to write."),
    slo: float | None = typer.Option(None, "--slo", help="Target availability (%)."),
    repair: bool = typer.Option(
        False, "--repair", help="Apply the joint repair when the target is infeasible."
    ),
    total_query: str = typer.Option(TOTAL, help="Request counter; {service} is replaced."),
    error_query: str = typer.Option(ERRORS, help="Error counter; {service} is replaced."),
    window: str = typer.Option("30d", help="SLO window for Pyrra and OpenSLO."),
    namespace: str = typer.Option("default", help="Namespace of the Pyrra objects."),
) -> None:
    """Write one Sloth, Pyrra or OpenSLO document per service of a feasible topology.

    Exits 1 without writing when the target is infeasible, unless --repair is given.
    """
    try:
        graph, goal_pct = load_check_input(topology)
        if slo is not None:
            goal_pct = slo
        if goal_pct is None:
            raise ValueError("Pass --slo or set global_target.availability_pct.")
        result = check_availability(graph, goal_pct)
        if not result.feasible and repair:
            fix = joint_repair(graph, goal_pct)
            if fix is None:
                raise ValueError("no joint repair from the listed levels meets this target.")
            for change in fix.changes:
                typer.echo(
                    f"repair: {change.service} {change.current_pct:.12g}% -> "
                    f"{at_least(change.required_pct)}%", err=True,
                )
            graph = apply_repair(graph, fix)
            result = check_availability(graph, goal_pct)
        if not result.feasible:
            typer.echo(
                f"Target {result.target_pct:.12g}% exceeds achievable availability "
                f"{at_most(result.achievable_pct)}%. Nothing written; pass --repair or fix the "
                "topology.", err=True,
            )
            raise typer.Exit(code=1)
        documents = export_rules(
            graph, result, rule_format, total_query, error_query, window, namespace,
        )
    except (ValueError, KeyError, IndexError, OSError, yaml.YAMLError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    output.mkdir(parents=True, exist_ok=True)
    for name, document in documents.items():
        (output / name).write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    typer.echo(f"Wrote {len(documents)} {rule_format.value} documents to {output}")


@app.command("import-trace")
def import_trace(
    export: Path = typer.Argument(..., exists=True, dir_okay=False, help="Saved trace or metrics."),
    source: TraceSource = typer.Option(..., "--source", help="Export format."),
    entrypoint: str | None = typer.Option(None, help="Root service of the commitment scope."),
) -> None:
    """Write a topology YAML from OTLP, Jaeger, or Tempo service graph data."""
    from slacheck.graph.trace_import import load_trace_graph

    try:
        graph = load_trace_graph(export, source, entrypoint)
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(yaml.safe_dump({
        "entrypoint": graph.entrypoint,
        "components": [
            {"name": service, "slo": {"availability_pct": None}} for service in graph.components
        ],
        "edges": [edge.model_dump() for edge in graph.edges],
    }, sort_keys=False), nl=False)


@app.command()
def catalog() -> None:
    """Where to read what Datadog exposes for slacheck."""
    typer.echo("See docs/datadog_api_catalog.md: endpoints, metric→SLO conversions, and gaps.")


if __name__ == "__main__":
    app()
