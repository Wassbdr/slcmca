"""Explainer and results animations (Manim Community 0.19.0).

    manim render -r 1920,1080 --fps 30 showcase/video/motion.py Explainer
    manim render -r 1920,1080 --fps 30 showcase/video/motion.py Results

Every number is computed from examples/shop.yaml or read from benchmarks/.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from data import LABELS, achievable, benchmark, digits, required, shop  # noqa: E402
from manim import (  # noqa: E402
    DOWN,
    LEFT,
    RIGHT,
    UP,
    AnimationGroup,
    Arrow,
    Create,
    DashedLine,
    Dot,
    FadeIn,
    FadeOut,
    Flash,
    GrowFromEdge,
    Line,
    Rectangle,
    RoundedRectangle,
    Scene,
    ShowPassingFlash,
    Succession,
    Text,
    Transform,
    ValueTracker,
    VGroup,
    Write,
    always_redraw,
    config,
    register_font,
    smooth,
    there_and_back,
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
        # The old line leaves before the new one enters, so two captions never overlap.
        if previous is not None:
            self.play(FadeOut(previous), run_time=0.25)
        self.play(FadeIn(line, shift=0.15 * UP), run_time=0.35)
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
        from slacheck.availability import AvailabilityTopology, check_availability
        from slacheck.check_input import load_check_input

        topology, check = shop(TARGET)
        up = {name: value / 100 for name, value in topology.availability.items()}
        pair = 1 - (1 - up["db-primary"]) * (1 - up["db-replica"])
        total = (up["frontend"] * up["catalog"] * pair * up["cart"] * up["checkout"]
                 * up["payment"])
        assert abs(100 * total - check.achievable_pct) < 1e-9
        assert achievable(check.achievable_pct) == "99.915"
        payment = check.thresholds_pct["payment"]
        assert payment is not None and required(payment) == "99.975"
        alone = [name for name, value in check.thresholds_pct.items() if value is None]

        def perfect(name: str) -> float:
            """What the graph delivers when one service never fails."""
            best = AvailabilityTopology(
                topology.entrypoint, {**topology.availability, name: 100.0}, topology.edges)
            return check_availability(best, TARGET).achievable_pct

        zoned, _ = load_check_input(ROOT / "examples/shop-zones.yaml")
        zone = zoned.common_causes[0]
        zone_check = check_availability(zoned, 99.9)
        assert not zone_check.feasible and zone_check.independent_achievable_pct >= 99.9

        # 1. The question.
        question = sans(f"frontend promises {TARGET}% availability", 50, weight="SEMIBOLD")
        sub = sans("Whether it can depends on every service a request touches.", 32, MUTED)
        opening = VGroup(question, sub).arrange(DOWN, buff=0.45)
        self.play(Write(question), run_time=1.2)
        self.play(FadeIn(sub, shift=0.15 * UP), run_time=0.5)
        self.wait(1.6)
        self.play(FadeOut(opening), run_time=0.5)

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
                  *[FadeIn(labels[n]) for n in boxes], run_time=0.8)
        self.play(*[Create(a) for a in arrows.values()], run_time=0.9)
        self.play(*[FadeIn(values[n], shift=0.1 * UP) for n in boxes], run_time=0.6)
        self.wait(1.4)

        # Panel: the running product as a number and as a level against the target.
        panel = RoundedRectangle(width=5.3, height=5.8, corner_radius=0.16, color=LINE,
                                 fill_color=PANEL, fill_opacity=1, stroke_width=2)
        panel.move_to((4.3, 0.45, 0))
        px0, px1 = panel.get_left()[0] + 0.4, panel.get_right()[0] - 0.4
        ptop = panel.get_top()[1]
        heading = sans("What frontend delivers", 24, MUTED).move_to((px0, ptop - 0.45, 0),
                                                                    aligned_edge=LEFT)
        low, high = 99.88, 100.0
        gauge_y = ptop - 2.05

        def at(pct: float) -> float:
            return px0 + (px1 - px0) * (min(max(pct, low), high) - low) / (high - low)

        level = ValueTracker(100.0)
        state = {"color": ACCENT}
        track = Rectangle(width=px1 - px0, height=0.34, color=BG, fill_opacity=1, stroke_width=0)
        track.move_to((px0, gauge_y, 0), aligned_edge=LEFT)
        fill = always_redraw(lambda: Rectangle(
            width=max(at(level.get_value()) - px0, 0.01), height=0.34, color=state["color"],
            fill_opacity=1, stroke_width=0).move_to((px0, gauge_y, 0), aligned_edge=LEFT))
        readout = always_redraw(lambda: mono(
            f"{math.floor(level.get_value() * 1e4) / 1e4:.4f}%", 36, state["color"],
        ).move_to((px0, ptop - 1.2, 0), aligned_edge=LEFT))
        tick = Line((at(TARGET), gauge_y - 0.3, 0), (at(TARGET), gauge_y + 0.3, 0),
                    color=INK, stroke_width=3)
        tick_label = mono(f"target {TARGET}%", 18, INK).next_to(tick, DOWN, buff=0.1)
        scale = VGroup(
            mono(f"{low}%", 15, MUTED).move_to((px0, gauge_y - 0.42, 0), aligned_edge=LEFT),
            mono("100%", 15, MUTED).move_to((px1, gauge_y - 0.42, 0), aligned_edge=RIGHT),
        )
        self.play(FadeIn(panel), FadeIn(heading), FadeIn(track), FadeIn(scale), run_time=0.5)
        self.add(fill, readout)
        self.play(Create(tick), FadeIn(tick_label), run_time=0.5)

        def row(index: float, left: str, right: str, color: str = INK, size: int = 19) -> VGroup:
            y = gauge_y - 1.1 - 0.44 * index
            a = mono(left, size, MUTED).move_to((px0, y, 0), aligned_edge=LEFT)
            b = mono(right, size, color).move_to((px1, y, 0), aligned_edge=RIGHT)
            return VGroup(a, b)

        def pulse(name: str, color: str = ACCENT):
            """Outline a service for a moment; its label stays readable."""
            return boxes[name].animate(rate_func=there_and_back).set_stroke(color, width=6)

        def flow(child: str, parent: str, color: str = ACCENT, run_time: float = 0.7):
            """A token carries a child's availability up its edge to the caller."""
            dot = Dot(boxes[child].get_top(), radius=0.09, color=color)
            trail = Line(boxes[child].get_top(), boxes[parent].get_bottom(), color=color,
                         stroke_width=6)
            return AnimationGroup(
                ShowPassingFlash(trail, time_width=0.6),
                Succession(FadeIn(dot, run_time=0.05),
                           dot.animate(run_time=run_time - 0.15).move_to(
                               boxes[parent].get_bottom()),
                           FadeOut(dot, run_time=0.1)),
                run_time=run_time,
            )

        # 3. Redundant pair as one parallel block.
        note = self.caption("Either database is enough: both must be down to fail", note)
        block = RoundedRectangle(width=4.85, height=1.45, corner_radius=0.2, color=WARN,
                                 stroke_width=3).move_to((-4.7, -1.3, 0))
        block_label = mono(f"parallel  1 - {1 - up['db-primary']:.4f} x {1 - up['db-replica']:.4f}", 18, WARN).next_to(block, DOWN,
                                                                               buff=0.12)
        self.play(Create(block), FadeIn(block_label), run_time=0.8)
        rows = [row(0, "either database", f"{achievable(100 * pair)}%", WARN)]
        self.play(flow("db-primary", "catalog", WARN), flow("db-replica", "catalog", WARN),
                  level.animate.set_value(100 * pair), FadeIn(rows[0], shift=0.1 * UP),
                  run_time=0.9)
        self.wait(1.6)

        # 4. Required calls multiply: the product drops with every service on the path.
        note = self.caption("Required calls multiply: one failure fails the request", note)
        running = pair
        steps = [("catalog", None), ("payment", None), ("checkout", "payment"), ("cart", None),
                 ("frontend", "checkout")]
        for index, (name, child) in enumerate(steps, 1):
            running *= up[name]
            line = row(index, f"x {name} {digits(topology.availability[name])}%",
                       f"{achievable(100 * running)}%")
            rows.append(line)
            moves = [flow(child, name)] if child else []
            if name == "frontend":
                moves += [flow("catalog", name), flow("cart", name)]
            self.play(*moves, pulse(name),
                      level.animate.set_value(100 * running), FadeIn(line, shift=0.1 * UP),
                      run_time=0.9)
            self.wait(0.2)
        self.wait(0.8)

        # 5. The promise the dependencies cannot support.
        note = self.caption(
            f"The graph delivers {achievable(check.achievable_pct)}%, not {TARGET}%", note)
        state["color"] = BAD
        verdict = mono("infeasible", 20, BAD).move_to((px1, ptop - 1.2, 0), aligned_edge=RIGHT)
        self.play(boxes["frontend"].animate.set_stroke(BAD, width=5),
                  rows[-1][1].animate.set_color(BAD), FadeIn(verdict), run_time=0.8)
        self.wait(2.4)

        # 6. Exact threshold of each service: raise one service, watch the level.
        note = self.caption("Make one service perfect: is that enough to reach the target", note)
        heading2 = sans("One service at 100%", 24, MUTED).move_to(
            heading, aligned_edge=LEFT)
        self.play(FadeOut(VGroup(*rows)), FadeOut(heading), run_time=0.3)
        self.play(FadeIn(heading2), run_time=0.3)
        tags = []
        for index, name in enumerate(alone):
            line = row(index * 0.8, name, f"{achievable(perfect(name))}%  short", MUTED, 17)
            tags.append(line)
            self.play(boxes[name].animate.set_stroke(INK, width=4),
                      level.animate.set_value(perfect(name)), FadeIn(line, shift=0.1 * UP),
                      run_time=0.45)
            self.play(boxes[name].animate.set_stroke(LINE, width=2.5),
                      level.animate.set_value(100 * total), run_time=0.3)
        self.wait(0.6)
        note = self.caption("payment can: slacheck solves the exact minimum it needs", note)
        dial = ValueTracker(topology.availability["payment"])
        x, y = POSITIONS["payment"]
        live = always_redraw(lambda: mono(
            f"{math.ceil(dial.get_value() * 1e4 - 1e-7) / 1e4:.4f}%", 20, OK,
        ).move_to((x, y - 0.22, 0)))
        self.remove(values["payment"])
        self.add(live)
        state["color"] = OK
        fix = row(len(alone) * 0.8 + 0.2, "payment", f"{required(payment)}%  enough", OK, 19)
        self.play(boxes["payment"].animate.set_stroke(OK, width=5),
                  dial.animate.set_value(payment), level.animate.set_value(TARGET),
                  FadeOut(verdict), run_time=2.2, rate_func=smooth)
        feasible = mono("feasible", 20, OK).move_to(verdict, aligned_edge=RIGHT)
        self.play(FadeIn(fix, shift=0.1 * UP), FadeIn(feasible),
                  flow("payment", "checkout", OK), run_time=0.7)
        self.play(flow("checkout", "frontend", OK),
                  boxes["frontend"].animate.set_stroke(OK, width=5), run_time=0.7)
        self.wait(2.6)

        # 7. Common cause: one zone takes both databases down at once.
        note = self.caption("Now put both databases in one zone", note)
        zone_low = 99.85
        heading3 = sans("Target 99.9%", 24, MUTED).move_to(
            heading, aligned_edge=LEFT)
        gone = VGroup(*tags, fix, feasible, tick, tick_label, scale, heading2, track)
        self.remove(fill, readout, live)
        frozen = VGroup(fill.copy(), readout.copy())
        self.add(frozen)
        new_values = {
            name: mono(f"{digits(zoned.availability[name])}%", 20, ACCENT).move_to(
                values[name] if name != "payment" else (x, y - 0.22, 0))
            for name in ("db-primary", "db-replica", "payment")
        }
        self.remove(values["db-primary"], values["db-replica"])
        zone_box = RoundedRectangle(width=4.85, height=1.45, corner_radius=0.2, color=ACCENT,
                                    stroke_width=3).move_to(block)
        zone_label = mono(f"{zone.name}  {digits(zone.availability_pct)}%", 18, ACCENT).move_to(
            block_label)
        file2 = mono("examples/shop-zones.yaml", 22, MUTED).move_to(file, aligned_edge=LEFT)
        self.play(FadeOut(gone), FadeOut(frozen), run_time=0.3)

        def bar(index: int, label: str, pct: float, color: str, word: str) -> VGroup:
            by = ptop - 1.5 - 1.75 * index
            width = (px1 - px0) * (pct - zone_low) / (100 - zone_low)
            return VGroup(
                mono(label, 19, MUTED).move_to((px0, by + 0.5, 0), aligned_edge=LEFT),
                mono(f"{achievable(pct)}%  {word}", 19, color).move_to((px1, by + 0.5, 0),
                                                                      aligned_edge=RIGHT),
                Rectangle(width=px1 - px0, height=0.34, color=BG, fill_opacity=1,
                          stroke_width=0).move_to((px0, by, 0), aligned_edge=LEFT),
                Rectangle(width=width, height=0.34, color=color, fill_opacity=1,
                          stroke_width=0).move_to((px0, by, 0), aligned_edge=LEFT),
            )

        goal_x = px0 + (px1 - px0) * (99.9 - zone_low) / (100 - zone_low)
        free = bar(0, "independent", zone_check.independent_achievable_pct, OK, "passes")
        tied = bar(1, "shared zone", zone_check.achievable_pct, BAD, "fails")
        goal = VGroup(*[
            Line((goal_x, ptop - 1.5 - 1.75 * i - 0.3, 0), (goal_x, ptop - 1.5 - 1.75 * i + 0.3, 0),
                 color=INK, stroke_width=3)
            for i in range(2)
        ])
        goal_label = mono("target 99.9%", 18, INK).next_to(goal, DOWN, buff=0.1)
        # The panel is rebuilt in one move, right after the old one is gone.
        self.play(FadeIn(heading3), Create(goal), FadeIn(goal_label), FadeIn(free[:3]),
                  GrowFromEdge(free[3], LEFT), Transform(file, file2),
                  *[FadeIn(v) for v in new_values.values()],
                  boxes["payment"].animate.set_stroke(LINE, width=2.5),
                  boxes["frontend"].animate.set_stroke(LINE, width=2.5),
                  Transform(block, zone_box), Transform(block_label, zone_label), run_time=0.9)
        self.wait(0.8)
        note = self.caption("A zone outage takes both down at once: the fallback is gone", note)
        down = [boxes["db-primary"], boxes["db-replica"]]
        self.play(Flash(block.get_center(), color=BAD, line_length=0.5, flash_radius=2.6,
                        num_lines=16),
                  block.animate.set_stroke(BAD, width=5), block_label.animate.set_color(BAD),
                  *[b.animate.set_stroke(BAD, width=5).set_fill(BAD, opacity=0.25) for b in down],
                  run_time=0.7)
        self.play(flow("db-primary", "catalog", BAD), flow("db-replica", "catalog", BAD),
                  boxes["catalog"].animate.set_stroke(BAD, width=5), run_time=0.7)
        self.play(flow("catalog", "frontend", BAD),
                  boxes["frontend"].animate.set_stroke(BAD, width=5),
                  FadeIn(tied[:3]), GrowFromEdge(tied[3], LEFT), run_time=0.9)
        self.wait(1.2)
        both = 100 * (1 - zoned.availability["db-primary"] / 100) * (
            1 - zoned.availability["db-replica"] / 100)
        odds = VGroup(
            mono("both databases down", 19, MUTED),
            mono(f"independent  {both:.4f}%", 19, OK),
            mono(f"one zone     {100 - zone.availability_pct:.2f}% or more", 19, BAD),
        ).arrange(DOWN, aligned_edge=LEFT, buff=0.16).move_to((px0, ptop - 4.75, 0),
                                                             aligned_edge=LEFT)
        self.play(FadeIn(odds, shift=0.1 * UP), run_time=0.6)
        note = self.caption("Assuming independence would have approved this promise", note)
        self.wait(3.4)

        # 8. Headline result.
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
        self.wait(3.0)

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
        line = self.caption("Sloth, Pyrra and oslo still check one objective at a time", line)
        self.wait(3.0)

        # The worksheet matches the recall here, so show what the exact checker adds.
        ours, sheet = public["slacheck independent"], public["Hand error budget"]
        assert ours[0] == sheet[0] == ours[1]
        matched = sum(e["thresholds"] for e in extended["public"]
                      if e["method"] == "slacheck independent")
        asked = sum(e["thresholds_total"] for e in extended["public"]
                    if e["method"] == "slacheck independent")
        repairs = [r for r in extended["repair"] if r["dataset"] != "Synthetic"]
        cases = sum(r["worksheet_feasible"] for r in repairs)
        cheaper = sum(r["cheaper"] for r in repairs)
        ratios = " and ".join(f"{r['ratio']:.2f}x" for r in repairs)
        zone = extended["correlated"]
        title2 = sans("What slacheck adds on the public graphs", 44, weight="SEMIBOLD")
        title2.move_to(title, aligned_edge=LEFT)
        setup3 = mono(f"The hand worksheet also finds {sheet[0]}/{sheet[1]}", 24, MUTED)
        setup3.move_to(setup, aligned_edge=LEFT)
        shown2 = VGroup(static2, *[b for b in bars2 if b is not None], *notes2)
        self.play(FadeOut(shown2), FadeOut(title), FadeOut(setup), FadeOut(line), run_time=0.5)
        self.play(FadeIn(title2, shift=0.15 * UP), FadeIn(setup3), run_time=0.6)

        def card(index: int, head: str, figure: str, ours_text: str, theirs: str) -> VGroup:
            y = 1.25 - 1.45 * index
            box = RoundedRectangle(width=12.6, height=1.2, corner_radius=0.14, color=LINE,
                                   fill_color=PANEL, fill_opacity=1, stroke_width=2)
            box.move_to((0, y, 0))
            edge = Rectangle(width=0.08, height=0.8, color=ACCENT, fill_opacity=1, stroke_width=0)
            edge.move_to((-6.05, y, 0))
            return VGroup(
                box, edge,
                sans(head, 28, weight="SEMIBOLD").move_to((-5.75, y + 0.24, 0), aligned_edge=LEFT),
                sans(theirs, 22, MUTED).move_to((-5.75, y - 0.26, 0), aligned_edge=LEFT),
                mono(figure, 34, ACCENT).move_to((5.9, y + 0.2, 0), aligned_edge=RIGHT),
                mono(ours_text, 20, INK).move_to((5.9, y - 0.28, 0), aligned_edge=RIGHT),
            )

        cards = [
            card(0, "Exact threshold for every service", f"{matched}/{asked}",
                 "match the closed form", "The worksheet gives a verdict only"),
            card(1, "Cheaper joint repair", f"{cheaper}/{cases}",
                 f"worksheet costs {ratios} (median)",
                 "Both repairs work"),
            card(2, "Shared zones", f"{achievable(zone['common_cause'])}%",
                 f"independent: {achievable(zone['independent'])}%, passes {zone['target']}%",
                 "Two databases in one zone"),
        ]
        for item in cards:
            self.play(FadeIn(item[:4], shift=0.2 * RIGHT), run_time=0.45)
            self.play(Write(item[4]), FadeIn(item[5]), run_time=0.6)
            self.wait(1.5)
        line = self.caption("Same recall as the worksheet, plus thresholds, repair and zones")
        self.wait(2.5)

        best = bench.scores["slacheck independent"]
        self.end_card(
            f"{best.found}/{best.infeasible} synthetic, "
            f"{public['slacheck independent'][0]}/{public['slacheck independent'][1]} public",
            [f"{best.false_positives + public['slacheck independent'][2]} false positives",
             f"{best.thresholds + matched}/{best.thresholds_total + asked} exact thresholds",
             "Online Boutique, DeathStarBench, Train Ticket,", "Sock Shop and the Alibaba traces"],
            "make bench && make bench-extended", 4.5,
        )
