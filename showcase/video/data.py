"""Numbers shown in the media, read from benchmarks/results.md and the shipped example."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from theme import ROOT

METHODS = ["slacheck independent", "Hand error budget", "slacheck v2", "Sloth", "Pyrra", "OpenSLO"]
LABELS = {
    "slacheck independent": "slacheck",
    "Hand error budget": "Hand worksheet",
    "slacheck v2": "slacheck paper v2",
    "Sloth": "Sloth",
    "Pyrra": "Pyrra",
    "OpenSLO": "OpenSLO oslo",
}


@dataclass
class Score:
    found: int = 0
    infeasible: int = 0
    false_positives: int = 0
    thresholds: int = 0
    thresholds_total: int = 0


@dataclass
class Benchmark:
    scores: dict[str, Score]
    graphs: int
    hardware: str
    cli_ms: dict[str, tuple[str, str]]  # method -> (held-out median, held-out max), as printed
    cli_all: list[str] = field(default_factory=list)  # slacheck CLI max per split


def benchmark(path: Path = ROOT / "benchmarks/results.md") -> Benchmark:
    section, hardware, graphs = "", "", 0
    scores = {name: Score() for name in METHODS}
    cli: dict[str, tuple[str, str]] = {}
    cli_all: list[str] = []
    for line in path.read_text().splitlines():
        if line.startswith("CPU:"):
            hardware = line
        elif line.startswith("## "):
            section = line[3:]
        elif section in ("Development", "Held-out") and line[:1].isdigit() and "graphs" in line:
            graphs += int(line.split()[0])
        elif line.startswith("| ") and section in ("Development", "Held-out"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if cells[0] not in scores or "/" not in cells[1]:
                continue
            score = scores[cells[0]]
            found, infeasible = map(int, cells[1].split("/"))
            score.found += found
            score.infeasible += infeasible
            score.false_positives += int(cells[3])
            if "/" in cells[4]:
                matched, total = map(int, cells[4].split("/"))
                score.thresholds += matched
                score.thresholds_total += total
        elif line.startswith("| ") and section == "Runtime":
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if "/" in cells[-1]:
                median, worst = (part.strip() for part in cells[-1].split("/"))
                cli[cells[0]] = (median, worst)
                if cells[0] == "slacheck independent CLI":
                    cli_all = [cell.split("/")[1].strip() for cell in cells[2:]]
    result = Benchmark(scores, graphs, hardware, cli)
    result.cli_all = cli_all
    return result


def shop(target: float = 99.94):
    """The shipped shop example and its exact check."""
    from slacheck.availability import check_availability
    from slacheck.check_input import load_check_input

    topology, _ = load_check_input(ROOT / "examples/shop.yaml")
    return topology, check_availability(topology, target)


def digits(value: float) -> str:
    """A declared percentage, as written in the topology file."""
    return f"{value:.12g}"


def required(value: float) -> str:
    """A threshold the way the CLI prints it: four decimals, rounded up."""
    from slacheck.check_output import at_least

    return at_least(value)


def achievable(value: float) -> str:
    """A delivered availability the way the CLI prints it: four decimals, rounded down."""
    from slacheck.check_output import at_most

    return at_most(value)
