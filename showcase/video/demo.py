"""Edit the recorded CLI runs into showcase/videos/demo.mp4 and the README hero GIF."""

from __future__ import annotations

import sys

from capture import CAPTURES
from compose import Capture, Shot, card, encode_gif, encode_mp4, frames
from data import achievable, benchmark, required, shop
from theme import REPO, SHOWCASE, VIDEOS


def shots(hero: bool) -> list[Shot]:
    bench = benchmark()
    best = bench.scores["slacheck independent"]
    tools = bench.scores["Sloth"]
    _, check = shop()
    delivered = achievable(check.achievable_pct)
    payment = required(check.thresholds_pct["payment"])
    # The demo edits payment to the printed threshold; rounding up keeps it sufficient.
    assert payment == "99.975"

    cap = {name: Capture(CAPTURES, name) for name in (
        ["infeasible", "apply", "feasible"] if hero
        else ["infeasible", "json", "sarif", "sarif-read", "apply", "feasible", "zones", "workflow"]
    )}
    bad, fix, good = cap["infeasible"], cap["apply"], cap["feasible"]
    assert bad.row(f"Achievable: {delivered}%") and bad.row(f"payment: 99.95% -> {payment}%")

    verdict = bad.rows_box("^Target", "^Achievable")
    repair = bad.rows_box("^Infeasible", r"^\s+1\. payment")
    if hero:
        return [
            Shot(bad, 7.4, type_seconds=1.0, lead=0.2,
                 camera=[(2.6, verdict), (5.0, repair)],
                 highlights=[(2.2, 4.0, verdict), (4.7, 7.2, bad.box(r"1\. payment.*"))],
                 captions=[(1.7, 4.0, f"Target 99.94%, but the dependencies compose to {delivered}%"),
                           (4.6, 7.2, f"Exact threshold: payment must reach {payment}%")]),
            Shot(fix, 3.6, type_seconds=1.1, lead=0.2,
                 highlights=[(1.8, 3.4, fix.rows_box(r"^-\s+slo", r"^\+\s+slo"))],
                 captions=[(0.3, 3.4, "Apply the suggested threshold")]),
            Shot(good, 4.8, type_seconds=0.9, lead=0.2,
                 highlights=[(2.0, 4.6, good.box("^Feasible"))],
                 captions=[(1.6, 4.6, "Same command: feasible, exit 0")]),
        ]

    js, sarif, read, flow = cap["json"], cap["sarif"], cap["sarif-read"], cap["workflow"]
    zones = cap["zones"]
    shared = zones.rows_box("^Target", "^Ignoring common causes")
    return [
        Shot(None, 3.0, card=card(
            "Check an SLO against its call graph",
            ["A real run of slacheck on examples/shop.yaml", "7 services, target 99.94%"],
            kicker="slacheck",
        )),
        Shot(bad, 11.6, type_seconds=1.2, lead=0.2,
             camera=[(3.2, verdict), (7.4, repair), (11.2, None)],
             highlights=[(2.6, 6.2, verdict), (7.0, 10.6, bad.box(r"1\. payment.*"))],
             captions=[(0.2, 2.2, "Promise 99.94% for the frontend of a 7-service shop"),
                       (2.6, 6.2, f"The dependencies compose to {delivered}%: the promise cannot hold"),
                       (6.8, 10.8, f"Exact threshold: payment must reach {payment}%")]),
        Shot(js, 6.6, type_seconds=1.3, lead=0.2,
             camera=[(2.8, js.rows_box(r"^\[", r"^\]"))],
             highlights=[(3.0, 6.2, js.box(r'"required_pct".*'))],
             captions=[(0.2, 6.2, "JSON for scripts keeps full precision")]),
        Shot(sarif, 4.2, type_seconds=1.2, lead=0.2,
             highlights=[(1.9, 4.0, sarif.box(r"^exit 1"))],
             captions=[(0.2, 4.0, "SARIF for code scanning. Exit 1 fails the CI job")]),
        Shot(read, 6.6, type_seconds=1.3, lead=0.2,
             camera=[(2.6, read.rows_box("^availability", "^Top-ranked"))],
             highlights=[(2.8, 6.2, read.rows_box("^Target", "^Top-ranked"))],
             captions=[(2.2, 6.2, "One finding, with the repair in the message")]),
        Shot(fix, 5.8, type_seconds=1.3, lead=0.2,
             camera=[(2.6, fix.rows_box(r"^\$ sed", r"^\+\s+slo"))],
             highlights=[(2.6, 5.4, fix.rows_box(r"^-\s+slo", r"^\+\s+slo"))],
             captions=[(0.2, 5.4, "Apply the suggested threshold to payment")]),
        Shot(good, 6.6, type_seconds=1.0, lead=0.2,
             camera=[(2.4, good.rows_box("^Target", "^Achievable")), (4.6, None)],
             highlights=[(2.2, 4.2, good.rows_box("^Target", "^Achievable")),
                         (4.6, 6.2, good.box("^Feasible"))],
             captions=[(0.2, 1.4, "Run the same check again"),
                       (1.8, 6.2, "Feasible: 99.94% is now supported, exit 0")]),
        Shot(zones, 8.0, type_seconds=1.0, lead=0.2,
             camera=[(2.6, shared)],
             highlights=[(2.6, 7.6, shared)],
             captions=[(0.2, 1.4, "Both databases run in one zone"),
                       (2.0, 7.6, "Independent failures would pass 99.9%. The shared zone fails it")]),
        Shot(flow, 7.0, type_seconds=1.0, lead=0.2,
             camera=[(2.4, flow.rows_box(r"^\s+- uses: actions", r"upload-sarif"))],
             highlights=[(2.8, 6.6, flow.rows_box(r"uses: Wassbdr", r"upload-sarif"))],
             captions=[(0.2, 6.6, "The GitHub Action runs this check on every pull request")]),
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
