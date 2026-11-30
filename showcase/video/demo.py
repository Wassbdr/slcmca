"""Edit the recorded CLI runs into showcase/videos/demo.mp4 and the README hero GIF."""

from __future__ import annotations

import sys

from capture import CAPTURES
from compose import Capture, Shot, card, encode_gif, encode_mp4, frames
from data import benchmark, digits, shop
from theme import REPO, SHOWCASE, VIDEOS


def shots(hero: bool) -> list[Shot]:
    bench = benchmark()
    best = bench.scores["slacheck independent"]
    tools = bench.scores["Sloth"]
    _, check = shop()
    achievable = digits(check.achievable_pct)
    payment = digits(check.thresholds_pct["payment"])
    assert payment == "99.9749877465"

    cap = {name: Capture(CAPTURES, name) for name in (
        ["infeasible", "apply", "feasible"] if hero
        else ["infeasible", "json", "sarif", "sarif-read", "apply", "feasible", "zones", "workflow"]
    )}
    bad, fix, good = cap["infeasible"], cap["apply"], cap["feasible"]
    assert bad.row(f"Achievable: {achievable}%") and bad.row(f"payment: 99.95% -> {payment}%")

    verdict = bad.rows_box("^Target", "^Achievable")
    repair = bad.rows_box("^Infeasible", r"^\s+1\. payment")
    if hero:
        return [
            Shot(bad, 7.6, type_seconds=1.2, lead=0.3,
                 camera=[(3.0, verdict), (5.2, repair)],
                 highlights=[(2.6, 4.2, verdict), (4.9, 7.4, bad.box(r"1\. payment.*"))],
                 captions=[(1.9, 4.2, f"Target 99.94%, but the dependencies compose to {achievable}%"),
                           (4.8, 7.4, f"Exact threshold: payment must reach {payment}%")]),
            Shot(fix, 3.8, type_seconds=1.3, lead=0.3,
                 highlights=[(2.1, 3.6, fix.rows_box(r"^-\s+slo", r"^\+\s+slo"))],
                 captions=[(0.4, 3.6, "Apply the suggested threshold")]),
            Shot(good, 5.2, type_seconds=1.0, lead=0.3,
                 camera=[(2.6, good.rows_box(r"^\$ slacheck", r"^\$\s*$"))],
                 highlights=[(2.8, 5.0, good.box("^Feasible"))],
                 captions=[(2.0, 5.0, "Same command: feasible, exit 0")]),
        ]

    js, sarif, read, flow = cap["json"], cap["sarif"], cap["sarif-read"], cap["workflow"]
    zones = cap["zones"]
    shared = zones.rows_box("^Target", "^Ignoring common causes")
    return [
        Shot(None, 3.4, card=card(
            "Check an SLO against its call graph",
            ["A real run of slacheck on examples/shop.yaml", "7 services, target 99.94%"],
            kicker="slacheck",
        )),
        Shot(bad, 14.5, type_seconds=1.8,
             camera=[(4.4, verdict), (9.4, repair), (14.0, None)],
             highlights=[(3.9, 8.0, verdict), (9.0, 13.2, bad.box(r"1\. payment.*"))],
             captions=[(0.4, 2.9, "Promise 99.94% for the frontend of a 7-service shop"),
                       (3.6, 8.0, f"The dependencies compose to {achievable}%: the promise cannot hold"),
                       (8.8, 13.4, f"Exact threshold: payment must reach {payment}%")]),
        Shot(js, 8.2, type_seconds=2.0,
             camera=[(3.6, js.rows_box(r"^\[", r"^\]"))],
             highlights=[(4.2, 7.6, js.box(r'"required_pct".*'))],
             captions=[(0.4, 7.7, "The same verdict as JSON, for scripts")]),
        Shot(sarif, 5.4, type_seconds=2.0,
             highlights=[(3.2, 5.0, sarif.box(r"^exit 1"))],
             captions=[(0.4, 5.0, "SARIF for code scanning. Exit 1 fails the CI job")]),
        Shot(read, 8.2, type_seconds=2.0,
             camera=[(3.6, read.rows_box("^availability", "^repair: improve"))],
             highlights=[(4.0, 7.7, read.rows_box("^Target", "^repair: improve"))],
             captions=[(3.4, 7.7, "One finding, with the repair in the message")]),
        Shot(fix, 7.4, type_seconds=2.0,
             camera=[(3.4, fix.rows_box(r"^\$ sed", r"^\+\s+slo"))],
             highlights=[(3.6, 6.9, fix.rows_box(r"^-\s+slo", r"^\+\s+slo"))],
             captions=[(0.4, 6.9, "Apply the suggested threshold to payment")]),
        Shot(good, 9.0, type_seconds=1.6,
             camera=[(3.4, good.rows_box("^Target", "^Achievable")), (6.2, None)],
             highlights=[(3.2, 5.6, good.rows_box("^Target", "^Achievable")),
                         (6.2, 8.5, good.box("^Feasible"))],
             captions=[(0.4, 2.6, "Run the same check again"),
                       (3.2, 8.5, "Feasible: 99.94% is now supported, exit 0")]),
        Shot(zones, 9.6, type_seconds=1.6,
             camera=[(3.4, shared)],
             highlights=[(3.8, 9.1, shared)],
             captions=[(0.4, 3.0, "Both databases run in one zone"),
                       (3.6, 9.1, "Independent failures would pass 99.9%. The shared zone fails it")]),
        Shot(flow, 8.4, type_seconds=1.4,
             camera=[(3.0, flow.rows_box(r"^\s+- uses: actions", r"upload-sarif"))],
             highlights=[(3.6, 7.9, flow.rows_box(r"uses: Wassbdr", r"upload-sarif"))],
             captions=[(0.4, 7.9, "The GitHub Action runs this check on every pull request")]),
        Shot(None, 5.0, card=card(
            f"{best.found}/{best.infeasible} infeasible commitments found",
            [f"{best.false_positives} false positives, "
             f"{best.thresholds}/{best.thresholds_total} exact thresholds",
             f"Sloth, Pyrra and OpenSLO oslo: {tools.found}/{tools.infeasible}",
             f"{bench.graphs} seeded graphs, checked against exhaustive enumeration"],
            kicker="make bench", footer=REPO,
        )),
    ]


def main(targets: list[str]) -> None:
    if not targets or "demo" in targets:
        size, fps = (1920, 1080), 30
        encode_mp4(frames(shots(False), size, fps), VIDEOS / "demo.mp4", size, fps)
    if not targets or "hero" in targets:
        size, fps = (1280, 720), 12
        encode_gif(frames(shots(True), size, fps, fade=0.35), SHOWCASE / "demo.gif", size, fps)


if __name__ == "__main__":
    main(sys.argv[1:])
