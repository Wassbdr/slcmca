"""Sloth, Pyrra and OpenSLO documents for a checked topology."""

from __future__ import annotations

import re
from collections.abc import Mapping
from enum import Enum
from typing import Any

from slacheck.availability import AvailabilityCheck, AvailabilityTopology

TOTAL = 'http_requests_total{{service="{service}"}}'
ERRORS = 'http_requests_total{{service="{service}",code=~"5.."}}'
ANNOTATION = "slacheck/minimum-availability-pct"


class RuleFormat(str, Enum):
    sloth = "sloth"
    pyrra = "pyrra"
    openslo = "openslo"


def objectives(topology: AvailabilityTopology, check: AvailabilityCheck) -> dict[str, float]:
    """Declared availability of each reachable service, once the commitment is feasible."""
    if not check.feasible:
        raise ValueError(
            f"target {check.target_pct:.12g}% is infeasible; repair the topology before "
            "exporting objectives."
        )
    result = {}
    for name in check.thresholds_pct:
        value = topology.availability[name]
        assert value is not None
        result[name] = float(value)
    return result


def _label(name: str) -> str:
    label = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    if not label:
        raise ValueError(f"rename service {name!r}: it needs a letter or a digit.")
    return label


def _number(value: float) -> str:
    return f"{value:.12g}"


def export_rules(
    topology: AvailabilityTopology,
    check: AvailabilityCheck,
    rule_format: RuleFormat,
    total_query: str = TOTAL,
    error_query: str = ERRORS,
    window: str = "30d",
    namespace: str = "default",
) -> dict[str, dict]:
    """One document per reachable service, keyed by file name.

    Each objective is the availability the topology declares for that service.
    The annotation carries the exact minimum that keeps the commitment feasible
    with the other services unchanged, so a later edit below it is visible in
    review. Queries are templates with a {service} placeholder.
    """
    documents: dict[str, dict] = {}
    for name, objective in objectives(topology, check).items():
        label = _label(name)
        if f"{label}.yaml" in documents:
            raise ValueError(f"rename service {name!r}: its file name {label}.yaml is taken.")
        total = total_query.format(service=name)
        errors = error_query.format(service=name)
        minimum = check.thresholds_pct[name]
        notes: Mapping[str, str] = {} if minimum is None else {ANNOTATION: _number(minimum)}
        document: dict[str, Any]
        if rule_format is RuleFormat.sloth:
            document = {
                "version": "prometheus/v1",
                "service": label,
                "slos": [{
                    "name": "availability",
                    "objective": objective,
                    "description": (
                        f"Availability of {name}, checked against a "
                        f"{_number(check.target_pct)}% commitment at {topology.entrypoint}."
                    ),
                    "sli": {"events": {
                        "error_query": f"sum(rate({errors}[{{{{.window}}}}]))",
                        "total_query": f"sum(rate({total}[{{{{.window}}}}]))",
                    }},
                    "alerting": {"name": "Availability", "annotations": {
                        key.replace("/", "_").replace("-", "_"): value
                        for key, value in notes.items()
                    }},
                }],
            }
        elif rule_format is RuleFormat.pyrra:
            document = {
                "apiVersion": "pyrra.dev/v1alpha1",
                "kind": "ServiceLevelObjective",
                "metadata": {"name": label, "namespace": namespace, "annotations": dict(notes)},
                "spec": {
                    "target": _number(objective),
                    "window": window,
                    "indicator": {"ratio": {
                        "errors": {"metric": errors}, "total": {"metric": total},
                    }},
                },
            }
        else:
            document = {
                "apiVersion": "openslo/v1",
                "kind": "SLO",
                "metadata": {"name": label, "annotations": dict(notes)},
                "spec": {
                    "service": label,
                    "indicator": {
                        "metadata": {"name": f"{label}-availability"},
                        "spec": {"ratioMetric": {
                            "counter": True,
                            "bad": {"metricSource": {
                                "type": "Prometheus", "spec": {"query": errors},
                            }},
                            "total": {"metricSource": {
                                "type": "Prometheus", "spec": {"query": total},
                            }},
                        }},
                    },
                    "timeWindow": [{"duration": window, "isRolling": True}],
                    "budgetingMethod": "Occurrences",
                    "objectives": [{"target": objective / 100}],
                },
            }
        documents[f"{label}.yaml"] = document
    return documents
