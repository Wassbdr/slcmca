"""Build the poster, the README diagram, video stills and metadata from measured results."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent / "video"))

from data import LABELS, METHODS, Benchmark, achievable, benchmark, digits, required, shop  # noqa: E402
from theme import (  # noqa: E402
    ACCENT,
    BAD,
    BG,
    INK,
    LINE,
    MONO,
    MUTED,
    OK,
    PANEL,
    REPO,
    ROOT,
    SANS,
    SHOWCASE,
    STILLS,
    WARN,
    register_matplotlib_fonts,
)

TARGET = 99.94
CHECK = f"slacheck check examples/shop.yaml --slo {TARGET}"
POSITIONS = {
    "frontend": (3.1, 6.6), "catalog": (1.6, 4.6), "cart": (3.1, 4.6), "checkout": (4.6, 4.6),
    "db-primary": (0.9, 2.6), "db-replica": (2.3, 2.6), "payment": (4.6, 2.6),
}
# Still frame time in seconds, and caption, per asset.
MEDIA = {
    "showcase/demo.gif": (None, "gif",
                          "slacheck rejects a 99.94% target on the shop example and names "
                          "the fix."),
    "showcase/videos/demo.mp4": (9.0, "video",
                                 "A real CLI run: infeasible target, JSON and SARIF output, "
                                 "fix, pass."),
    "showcase/videos/explainer.mp4": (35.0, "video",
                                      "How availability composes along call paths and where the "
                                      "exact thresholds come from."),
    "showcase/videos/results.mp4": (25.0, "video",
                                    "Infeasible commitments found by slacheck, a hand worksheet, "
                                    "Sloth, Pyrra and OpenSLO, and what slacheck adds on the "
                                    "public graphs."),
}
CAPTIONS = {
    "showcase/poster.png": "Poster with the headline benchmark result.",
    "showcase/how-it-works.png": "The shop example, its achievable availability and thresholds.",
}


def poster(bench: Benchmark) -> None:
    fig = plt.figure(figsize=(12.8, 7.2), dpi=100, facecolor=BG)
    fig.text(0.07, 0.86, "slacheck", fontsize=44, weight="semibold", color=INK, family=SANS)
    fig.text(0.07, 0.785, "Find availability commitments the call graph cannot keep",
             fontsize=21, color=MUTED, family=SANS)
    ax = fig.add_axes((0.25, 0.27, 0.68, 0.43))
    ax.set_facecolor(BG)
    possible = bench.scores[METHODS[0]].infeasible
    found = [bench.scores[name].found for name in METHODS]
    ax.barh(range(len(METHODS)), [possible] * len(METHODS), color=PANEL, height=0.62)
    ax.barh(range(len(METHODS)), found, height=0.62,
            color=[ACCENT, *([MUTED] * (len(METHODS) - 1))])
    for row, name in enumerate(METHODS):
        score = bench.scores[name]
        text = f"{score.found}/{possible}"
        if score.found:
            text += f", {score.false_positives} false positives"
        ax.text(0.6, row, text, va="center", fontsize=14, family=MONO,
                color=BG if score.found else BAD)
    ax.set_yticks(range(len(METHODS)), [LABELS[name] for name in METHODS], fontsize=15,
                  color=INK, family=SANS)
    ax.invert_yaxis()
    ax.set_xlim(0, possible)
    ax.spines[["top", "right", "bottom", "left"]].set_visible(False)
    ax.tick_params(axis="both", length=0, pad=10)
    ax.set_xticks([])
    best = bench.scores[METHODS[0]]
    fig.text(0.07, 0.165, f"{best.thresholds}/{best.thresholds_total} exact thresholds, "
             f"{bench.graphs} seeded graphs, exhaustive oracle", fontsize=18, weight="semibold",
             color=INK, family=SANS)
    fig.text(0.07, 0.095, "make bench", fontsize=14, color=ACCENT, family=MONO)
    fig.text(0.93, 0.095, REPO, fontsize=14, color=MUTED, family=MONO, ha="right")
    fig.savefig(SHOWCASE / "poster.png", dpi=100)
    plt.close(fig)


def diagram() -> None:
    topology, check = shop(TARGET)
    payment = check.thresholds_pct["payment"]
    assert payment is not None
    fig = plt.figure(figsize=(14, 7.6), dpi=100, facecolor=BG)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 7.6)
    ax.axis("off")

    def box(x: float, y: float, w: float, h: float, edge: str = LINE) -> None:
        ax.add_patch(FancyBboxPatch(
            (x - w / 2, y - h / 2), w, h, boxstyle="round,pad=0,rounding_size=0.1",
            facecolor=PANEL, edgecolor=edge, linewidth=1.8))

    ax.text(0.35, 7.15, "examples/shop.yaml", color=MUTED, family=MONO, fontsize=12)
    for source, target, kind in topology.edges:
        (x0, y0), (x1, y1) = POSITIONS[source], POSITIONS[target]
        redundant = kind == "disjunctive"
        ax.add_patch(FancyArrowPatch(
            (x0, y0 - 0.45), (x1, y1 + 0.45), arrowstyle="-|>", mutation_scale=14,
            color=WARN if redundant else MUTED, linewidth=1.8,
            linestyle=(0, (4, 3)) if redundant else "solid"))
    for name, (x, y) in POSITIONS.items():
        edge = {"frontend": BAD, "payment": OK}.get(name, LINE)
        box(x, y, 1.3, 0.9, edge)
        ax.text(x, y + 0.17, name, color=INK, family=MONO, fontsize=11, ha="center", va="center")
        ax.text(x, y - 0.2, f"{digits(topology.availability[name])}%", color=ACCENT, family=MONO,
                fontsize=11, ha="center", va="center")
    ax.plot([0.5, 1.0], [1.35, 1.35], color=MUTED, linewidth=1.8)
    ax.text(1.15, 1.35, "required call", color=MUTED, family=SANS, fontsize=12, va="center")
    ax.plot([2.9, 3.4], [1.35, 1.35], color=WARN, linewidth=1.8, linestyle=(0, (4, 3)))
    ax.text(3.55, 1.35, "either one is enough", color=MUTED, family=SANS, fontsize=12, va="center")

    steps = [
        ("1  Compile the call graph", ["One decision diagram for the entrypoint.",
                                       "A shared service is one variable, counted once."], INK),
        ("2  Evaluate it exactly", [f"achievable  {achievable(check.achievable_pct)}%",
                                    f"target      {TARGET}%   infeasible"], BAD),
        ("3  Solve each service's threshold", [f"payment     {required(payment)}%",
                                               "six others  not repairable alone"], OK),
        ("4  Report", ["text, JSON, SARIF for code scanning,",
                       "Sloth, Pyrra and OpenSLO objectives"], INK),
    ]
    for index, (title, lines, color) in enumerate(steps):
        y = 6.45 - 1.72 * index
        box(10.0, y, 7.2, 1.42)
        ax.text(6.75, y + 0.38, title, color=INK, family=SANS, fontsize=15, weight="semibold",
                va="center")
        for offset, line in enumerate(lines):
            mono = index in (1, 2)
            ax.text(6.75, y - 0.05 - 0.36 * offset, line, family=MONO if mono else SANS,
                    color=MUTED if not mono or (index, offset) == (2, 1)
                    else color if offset == 0 else INK,
                    fontsize=12.5, va="center")
        if index:
            ax.add_patch(FancyArrowPatch((10.0, y + 1.01), (10.0, y + 0.73), arrowstyle="-|>",
                                         mutation_scale=13, color=MUTED, linewidth=1.6))
    ax.add_patch(FancyArrowPatch((5.4, 6.45), (6.35, 6.45), arrowstyle="-|>", mutation_scale=16,
                                 color=ACCENT, linewidth=2))
    fig.savefig(SHOWCASE / "how-it-works.png", dpi=100)
    plt.close(fig)


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:format=duration", "-of", "json", str(path)],
        check=True, capture_output=True, text=True).stdout
    data = json.loads(out)
    return {"width": data["streams"][0]["width"], "height": data["streams"][0]["height"],
            "duration_s": round(float(data["format"]["duration"]), 1)}


def media() -> None:
    STILLS.mkdir(exist_ok=True)
    entries = []
    for name, (still_at, kind, caption) in MEDIA.items():
        path = ROOT / name
        if not path.exists():
            continue
        entry = {"path": name, "kind": kind, **probe(path),
                 "size_bytes": path.stat().st_size, "caption": caption}
        entries.append(entry)
        if still_at is not None:
            still = STILLS / f"{path.stem}.png"
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-ss", str(still_at), "-i", str(path),
                 "-frames:v", "1", "-vf", "scale=1280:720", str(still)], check=True)
            entries.append({"path": str(still.relative_to(ROOT)), "kind": "image", "width": 1280,
                            "height": 720, "duration_s": 0, "size_bytes": still.stat().st_size,
                            "caption": f"Still frame of {path.name}."})
    for name, caption in CAPTIONS.items():
        path = ROOT / name
        width, height = (int(v * 100) for v in plt.imread(path).shape[1::-1])
        entries.append({"path": name, "kind": "image", "width": width // 100,
                        "height": height // 100, "duration_s": 0,
                        "size_bytes": path.stat().st_size, "caption": caption})
    (SHOWCASE / "media.json").write_text(json.dumps({"media": entries}, indent=2) + "\n")


def write_metadata(bench: Benchmark) -> None:
    path = SHOWCASE / "showcase.json"
    role = json.loads(path.read_text())["role"]
    best = bench.scores["slacheck independent"]
    slowest = max(float(part) for part in bench.cli_all)
    structure = "72 synthetic graphs, six seeds, separate held-out family, exhaustive oracle."
    doc = {
        "slug": "slacheck",
        "title": "slacheck: availability commitments for distributed applications",
        "tagline": "Check an availability objective and find the smallest single-service repair.",
        "problem": "A service-level objective can exceed what its required dependencies deliver.",
        "approach": (
            "A reduced decision diagram evaluates required and alternative dependencies, "
            "counts each shared service once and solves the minimum conditional thresholds."
        ),
        "stack": ["Python", "Pydantic", "Typer", "OpenSLO", "OpenTelemetry", "GitHub Actions"],
        "demo": {
            "gif": "showcase/demo.gif",
            "mp4": "showcase/videos/demo.mp4",
            "poster": "showcase/poster.png",
            "kind": "live",
            "caption": "Check an infeasible shop objective, apply the suggested threshold, pass.",
        },
        "reproduce": ["python -m pip install .", CHECK, "make bench", "make showcase"],
        "results": [
            {"label": "Infeasible commitments detected",
             "value": f"{best.found}/{best.infeasible}",
             "command": "make bench", "setup": structure},
            {"label": "False positives", "value": str(best.false_positives),
             "command": "make bench", "setup": structure},
            {"label": "Conditional thresholds matched", "value": str(best.thresholds),
             "command": "make bench", "setup": structure},
            {"label": "Slowest 200-service CLI run", "value": f"{slowest:.2f} ms",
             "command": "make bench",
             "setup": f"Two graphs, seven serial runs each. {bench.hardware}"},
        ],
        "limits": [
            "Distinct services fail independently unless a common cause is declared.",
            "Trace imports do not infer redundancy or local service availability.",
            "Joint repair chooses from a fixed list of availability levels.",
        ],
        "role": role,
        "repo": "https://github.com/Wassbdr/slacheck",
    }
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    register_matplotlib_fonts()
    results = benchmark()
    poster(results)
    diagram()
    media()
    write_metadata(results)
