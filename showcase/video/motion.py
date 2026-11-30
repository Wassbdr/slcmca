"""Explainer and results animations (Manim Community 0.19.0).

    manim render -r 1920,1080 --fps 30 showcase/video/motion.py Explainer
    manim render -r 1920,1080 --fps 30 showcase/video/motion.py Results

Every number is computed from examples/shop.yaml or read from benchmarks/.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from data import LABELS, benchmark, digits, shop  # noqa: E402
from manim import (  # noqa: E402
    DOWN,
    LEFT,
    RIGHT,
    UP,
    Arrow,
    Create,
    DashedLine,
    FadeIn,
    FadeOut,
    GrowFromEdge,
    Indicate,
    Rectangle,
    RoundedRectangle,
    Scene,
    Text,
    Transform,
    VGroup,
    Write,
    config,
    register_font,
)
from theme import ACCENT, BAD, BG, FONTS, INK, LINE, MONO, MUTED, OK, PANEL, REPO, ROOT, SANS, WARN  # noqa: E402

config.background_color = BG
TARGET = 99.94
POSITIONS = {
    "frontend": (-2.2, 2.6), "catalog": (-4.7, 0.7), "cart": (-2.2, 0.7),
    "checkout": (0.3, 0.7), "db-primary": (-5.85, -1.3), "db-replica": (-3.55, -1.3),
    "payment": (0.3, -1.3),
}


def sans(text: str, size: float = 30, color: str = INK, weight: str = "NORMAL") -> Text:
    return Text(text, font=SANS, font_size=size, color=color, weight=weight)


def mono(text: str, size: float = 26, color: str = INK) -> Text:
    return Text(text, font=MONO, font_size=size, color=color)


class Branded(Scene):
    def construct(self) -> None:
        with register_font(str(FONTS / "IBMPlexSans-Regular.ttf")), \
                register_font(str(FONTS / "IBMPlexSans-SemiBold.ttf")), \
                register_font(str(FONTS / "IBMPlexMono-Regular.ttf")):
            self.story()

    def story(self) -> None:
        raise NotImplementedError

    def caption(self, text: str, previous: Text | None = None) -> Text:
        line = sans(text, 32).move_to((0, -3.35, 0))
        if previous is None:
            self.play(FadeIn(line, shift=0.15 * UP), run_time=0.5)
        else:
            self.play(FadeOut(previous, shift=0.15 * UP), FadeIn(line, shift=0.15 * UP),
                      run_time=0.5)
        return line

    def end_card(self, title: str, lines: list[str], kicker: str, hold: float) -> None:
        self.play(*[FadeOut(m) for m in self.mobjects], run_time=0.6)
        head = sans(title, 48, weight="SEMIBOLD")
        rule = Rectangle(width=1.0, height=0.05, color=ACCENT, fill_opacity=1, stroke_width=0)
        body = VGroup(*[sans(line, 32) for line in lines]).arrange(DOWN, aligned_edge=LEFT, buff=0.3)
        block = VGroup(mono(kicker, 24, ACCENT), head, rule, body).arrange(
            DOWN, aligned_edge=LEFT, buff=0.4,
        ).move_to((0, 0.4, 0)).to_edge(LEFT, buff=1.2)
        foot = mono(REPO, 26, MUTED).to_edge(LEFT, buff=1.2).to_edge(DOWN, buff=0.9)
        self.play(FadeIn(block, shift=0.2 * UP), FadeIn(foot), run_time=0.8)
        self.wait(hold)


class Explainer(Branded):
    def story(self) -> None:
        topology, check = shop(TARGET)
        up = {name: value / 100 for name, value in topology.availability.items()}
        pair = 1 - (1 - up["db-primary"]) * (1 - up["db-replica"])
        total = (up["frontend"] * up["catalog"] * pair * up["cart"] * up["checkout"]
                 * up["payment"])
        assert digits(100 * total) == digits(check.achievable_pct) == "99.9150209983"
        payment = check.thresholds_pct["payment"]
        assert payment is not None and digits(payment) == "99.9749877465"
        alone = [name for name, value in check.thresholds_pct.items() if value is None]

        # 1. The question.
        question = sans(f"frontend promises {TARGET}% availability", 50, weight="SEMIBOLD")
        sub = sans("Whether it can depends on every service a request touches.", 32, MUTED)
        opening = VGroup(question, sub).arrange(DOWN, buff=0.45)
        self.play(Write(question), run_time=1.4)
        self.play(FadeIn(sub, shift=0.15 * UP), run_time=0.6)
        self.wait(2.2)
        self.play(FadeOut(opening), run_time=0.6)

        # 2. The real topology of examples/shop.yaml.
        boxes, labels, values = {}, {}, {}
        for name, (x, y) in POSITIONS.items():
            box = RoundedRectangle(width=2.15, height=1.0, corner_radius=0.14, color=LINE,
                                   fill_color=PANEL, fill_opacity=1, stroke_width=2.5)
            box.move_to((x, y, 0))
            labels[name] = mono(name, 20).move_to((x, y + 0.2, 0))
            values[name] = mono(f"{digits(topology.availability[name])}%", 20, ACCENT)
            values[name].move_to((x, y - 0.22, 0))
            boxes[name] = box
        arrows = {}
        for source, target, kind in topology.edges:
            start, end = boxes[source].get_bottom(), boxes[target].get_top()
            if kind == "disjunctive":
                arrows[source, target] = DashedLine(start, end, color=WARN, stroke_width=3,
                                                    dash_length=0.12)
            else:
                arrows[source, target] = Arrow(start, end, color=MUTED, stroke_width=3, buff=0.05,
                                               tip_length=0.2, max_tip_length_to_length_ratio=0.5)
        file = mono("examples/shop.yaml", 22, MUTED).to_corner(UP + LEFT, buff=0.45)
        note = self.caption("Seven services, each with a measured availability")
        self.play(FadeIn(file), *[FadeIn(boxes[n]) for n in boxes],
                  *[FadeIn(labels[n]) for n in boxes], run_time=1.0)
        self.play(*[Create(a) for a in arrows.values()], run_time=1.2)
        self.play(*[FadeIn(values[n], shift=0.1 * UP) for n in boxes], run_time=0.8)
        self.wait(3.4)

        panel = RoundedRectangle(width=5.3, height=5.8, corner_radius=0.16, color=LINE,
                                 fill_color=PANEL, fill_opacity=1, stroke_width=2)
        panel.move_to((4.3, 0.45, 0))
        heading = sans("Availability along the call paths", 24, MUTED)
        heading.move_to(panel.get_top() + 0.45 * DOWN)
        self.play(FadeIn(panel), FadeIn(heading), run_time=0.6)

        def row(index: float, left: str, right: str, color: str = INK, size: int = 20) -> VGroup:
            y = panel.get_top()[1] - 1.15 - 0.62 * index
            a = mono(left, size, MUTED).move_to((panel.get_left()[0] + 0.3, y, 0), aligned_edge=LEFT)
            b = mono(right, size, color).move_to((panel.get_right()[0] - 0.3, y, 0),
                                               aligned_edge=RIGHT)
            return VGroup(a, b)

        # 3. Redundant pair.
        note = self.caption("Either database is enough: both must be down to fail", note)
        redundant = [arrows["catalog", "db-primary"], arrows["catalog", "db-replica"]]
        self.play(*[Indicate(boxes[n], color=WARN, scale_factor=1.06)
                    for n in ("db-primary", "db-replica")],
                  *[a.animate.set_stroke(width=5) for a in redundant], run_time=1.2)
        r0 = row(0, "1 - 0.001 x 0.001", f"{digits(100 * pair)}%", WARN)
        self.play(FadeIn(r0, shift=0.1 * UP), run_time=0.7)
        self.wait(2.6)

        # 4. Required calls multiply.
        note = self.caption("Required calls multiply: one failure fails the request", note)
        chain = ["payment", "checkout", "cart", "catalog", "frontend"]
        running = pair
        rows = [r0]
        for index, name in enumerate(chain, 1):
            running *= up[name]
            line = row(index, f"x {name}", f"{digits(100 * running)}%",
                       INK if name != "frontend" else ACCENT)
            rows.append(line)
            self.play(Indicate(boxes[name], color=ACCENT, scale_factor=1.06),
                      FadeIn(line, shift=0.1 * UP), run_time=0.75)
            self.wait(0.35)
        self.wait(2.2)

        # 5. The promise the dependencies cannot support.
        note = self.caption(f"The graph delivers {digits(check.achievable_pct)}%, not {TARGET}%",
                            note)
        verdict = row(6.6, f"target {TARGET}%", "infeasible", BAD)
        self.play(boxes["frontend"].animate.set_stroke(BAD, width=5),
                  rows[-1][1].animate.set_color(BAD), FadeIn(verdict), run_time=1.0)
        self.wait(4.0)

        # 6. Exact threshold of each service.
        note = self.caption("slacheck solves, per service, the minimum that makes it feasible",
                            note)
        heading2 = sans("Minimum with the others unchanged", 20, MUTED).move_to(heading)
        self.play(FadeOut(VGroup(*rows, verdict)), Transform(heading, heading2), run_time=0.7)
        tags = []
        for index, name in enumerate(alone):
            line = row(index * 0.82, name, "not repairable alone", MUTED, 17)
            tags.append(line)
            self.play(Indicate(boxes[name], color=MUTED, scale_factor=1.04),
                      FadeIn(line, shift=0.1 * UP), run_time=0.42)
        self.wait(0.8)
        fix = row(len(alone) * 0.82 + 0.25, "payment", f"{digits(payment)}%", OK)
        new_value = mono(f"{digits(payment)}%", 16, OK).move_to(values["payment"])
        self.play(boxes["payment"].animate.set_stroke(OK, width=5),
                  Transform(values["payment"], new_value), FadeIn(fix, shift=0.1 * UP),
                  run_time=1.0)
        self.wait(3.2)
        note = self.caption(
            f"With payment at {digits(payment)}%, {TARGET}% is feasible", note)
        self.play(boxes["frontend"].animate.set_stroke(OK, width=5),
                  run_time=0.9)
        self.wait(4.5)

        # 7. Headline result.
        bench = benchmark()
        best, tools = bench.scores["slacheck independent"], bench.scores["Sloth"]
        self.end_card(
            f"{best.found}/{best.infeasible} infeasible commitments found",
            [f"{best.false_positives} false positives, "
             f"{best.thresholds}/{best.thresholds_total} exact thresholds",
             f"Sloth, Pyrra and OpenSLO oslo: {tools.found}/{tools.infeasible}",
             f"{bench.graphs} seeded graphs, checked against exhaustive enumeration"],
            "make bench", 5.0,
        )


class Results(Branded):
    def story(self) -> None:
        bench = benchmark()
        extended = json.loads((ROOT / "benchmarks/extended.json").read_text())
        public: dict[str, list[int]] = {}
        for entry in extended["public"]:
            score = public.setdefault(entry["method"], [0, 0, 0])
            score[0] += entry["found"]
            score[1] += entry["infeasible"]
            score[2] += entry["false_positives"]
        methods = ["slacheck independent", "Hand error budget", "Sloth", "Pyrra", "OpenSLO"]

        title = sans("Infeasible commitments found", 44, weight="SEMIBOLD")
        title.to_corner(UP + LEFT, buff=0.7)
        setup = mono(f"make bench: {bench.graphs} synthetic graphs, "
                     f"{bench.scores['Sloth'].infeasible} infeasible", 24, MUTED)
        setup.next_to(title, DOWN, aligned_edge=LEFT, buff=0.25)
        self.play(FadeIn(title, shift=0.15 * UP), FadeIn(setup), run_time=0.8)

        left, full = -3.4, 7.6

        def chart(scores: dict[str, tuple[int, int, int]]) -> tuple[VGroup, list, list]:
            static, bars, notes = VGroup(), [], []
            for index, name in enumerate(methods):
                found, total, false = scores[name]
                y = 1.3 - 0.93 * index
                label = sans(LABELS[name], 28).move_to((left - 0.3, y, 0), aligned_edge=RIGHT)
                track = Rectangle(width=full, height=0.62, color=PANEL, fill_opacity=1,
                                  stroke_width=0).move_to((left, y, 0), aligned_edge=LEFT)
                static.add(label, track)
                color = ACCENT if name == "slacheck independent" else MUTED
                width = full * found / total
                bar = Rectangle(width=max(width, 0.01), height=0.62, color=color, fill_opacity=1,
                                stroke_width=0).move_to((left, y, 0), aligned_edge=LEFT)
                text = f"{found}/{total}" + (
                    f", {false} false positives" if name in methods[:2] else "")
                note = mono(text, 24, INK if found else BAD)
                note.move_to((left + 0.25, y, 0), aligned_edge=LEFT)
                if found:
                    note.set_color(BG)
                bars.append(bar if found else None)
                notes.append(note)
            return static, bars, notes

        synthetic = {
            name: (bench.scores[name].found, bench.scores[name].infeasible,
                   bench.scores[name].false_positives)
            for name in methods
        }
        static, bars, notes = chart(synthetic)
        self.play(FadeIn(static), run_time=0.7)
        for bar, note in zip(bars, notes, strict=True):
            if bar is not None:
                self.play(GrowFromEdge(bar, LEFT), run_time=0.7)
            self.play(FadeIn(note), run_time=0.3)
        line = self.caption("Sloth, Pyrra and OpenSLO check one objective at a time")
        self.wait(5.0)

        graphs = sum({e["dataset"]: e["graphs"] for e in extended["public"]}.values())
        setup2 = mono(f"make bench-extended: {graphs} public call graphs, "
                      f"{public['Sloth'][1]} infeasible", 24, MUTED).move_to(setup, aligned_edge=LEFT)
        shown = VGroup(static, *[b for b in bars if b is not None], *notes)
        static2, bars2, notes2 = chart({name: tuple(public[name]) for name in methods})
        self.play(FadeOut(shown), Transform(setup, setup2), run_time=0.7)
        self.play(FadeIn(static2), run_time=0.5)
        for bar, note in zip(bars2, notes2, strict=True):
            if bar is not None:
                self.play(GrowFromEdge(bar, LEFT), run_time=0.6)
            self.play(FadeIn(note), run_time=0.25)
        line = self.caption("Same result on graphs the author did not write", line)
        self.wait(5.0)

        best = bench.scores["slacheck independent"]
        self.end_card(
            f"{best.found}/{best.infeasible} synthetic, "
            f"{public['slacheck independent'][0]}/{public['slacheck independent'][1]} public",
            [f"{best.false_positives + public['slacheck independent'][2]} false positives, "
             f"{best.thresholds}/{best.thresholds_total} exact synthetic thresholds",
             "Online Boutique, DeathStarBench, Train Ticket,", "Sock Shop and the Alibaba traces"],
            "make bench && make bench-extended", 4.5,
        )
