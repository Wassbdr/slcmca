"""Machine-readable check reports."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from enum import Enum
from pathlib import Path
from urllib.parse import quote


class OutputFormat(str, Enum):
    text = "text"
    json = "json"
    sarif = "sarif"


PRECISION = 4


def _rounded(value: float, precision: int, rounding: str) -> Decimal:
    # Twelve decimals keep every digit the solver can vouch for and drop float noise,
    # so 99.95 stored as 99.95000000000002 does not round up to 99.9501.
    exact = Decimal(repr(value)).quantize(Decimal(1).scaleb(-12))
    return exact.quantize(Decimal(1).scaleb(-precision), rounding=rounding)


def _plain(value: Decimal) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def at_least(value: float, precision: int = PRECISION) -> str:
    """A required availability, rounded up so that the printed value still meets the target."""
    return _plain(_rounded(value, precision, ROUND_CEILING))


def at_most(value: float, precision: int = PRECISION) -> str:
    """An achievable availability, rounded down so that it is never overstated."""
    return _plain(_rounded(value, precision, ROUND_FLOOR))


def increase(current: float, required: float, precision: int = PRECISION) -> str:
    """Points from the declared value to the printed, rounded-up requirement."""
    step = _rounded(required, precision, ROUND_CEILING) - Decimal(repr(current))
    return _plain(step)


class SarifLevel(str, Enum):
    error = "error"
    warning = "warning"
    note = "note"


@dataclass(frozen=True)
class Finding:
    rule: str
    message: str


def sarif_report(
    source: Path, findings: list[Finding], level: SarifLevel = SarifLevel.error,
) -> dict:
    """Encode feasibility faults as SARIF 2.1.0 results."""
    path = source.resolve()
    try:
        uri = quote(path.relative_to(Path.cwd()).as_posix())
    except ValueError:
        uri = path.as_uri()
    rules = list(dict.fromkeys(finding.rule for finding in findings))
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "slacheck",
                "rules": [{"id": rule} for rule in rules],
            }},
            "results": [{
                "ruleId": finding.rule,
                "ruleIndex": rules.index(finding.rule),
                "level": level.value,
                "message": {"text": finding.message},
                "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": {"startLine": 1},
                }}],
            } for finding in findings],
        }],
    }
