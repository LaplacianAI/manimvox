"""Why rockets drop their stages: one Saturn V, as a budget of kilograms. The script is ep01_rocket_stages.md; every
figure is in FACTS.md. The realistic shots are shots/liftoff.json, inside.json and letgo.json."""

from manimvox.kit import *

# The rocket in metres, as NASA SP-4012 has it: each part's outline as (radius, height), from the bottom up
FIRST = [(5.05, 0), (5.05, 42.1)]
SECOND = [(5.05, 42.1), (5.05, 65.4), (3.3, 67.0)]
THIRD = [(3.3, 67.0), (3.3, 85.8)]
SHIP = [(3.3, 85.8), (1.95, 94.3), (1.95, 101.6), (0.35, 105.0), (0.33, 110.2), (0, 111)]
# and its tanks, as tall as the propellant in them needs: (radius, bottom, top)
TANKS = {"first": [(4.75, 6.0, 18.4), (4.75, 20.0, 39.7)], "second": [(4.75, 45.3, 51.0), (4.75, 51.2, 66.0)],
         "third": [(3.05, 70.6, 74.0), (3.05, 74.2, 84.4)]}
PAD, FULL = 2938, 111  # tonnes at ignition, metres tall


class Rocket(VGroup):
    """The drawn rocket: `.parts` by stage (an outline each) and `.tanks` by stage, `tall` units high."""

    def __init__(self, tall=6.2, color=INK, tanks=True):
        super().__init__()
        self.k, self.tall = tall / FULL, tall
        self.parts = {n: self.outline(p, color) for n, p in
                      (("first", FIRST), ("second", SECOND), ("third", THIRD), ("ship", SHIP))}
        for k in (-1, 1):  # its fins
            fin = Polygon(*(self.at(k * r, h) for r, h in ((5.05, 6.6), (8.6, 2.6), (8.6, 0.4), (5.05, 0.4))))
            self.parts["first"].add(fin.set_stroke(color, 2).set_fill(color, 0.06))
        self.tanks = {n: VGroup(*[self.tank(*t) for t in ts]) for n, ts in TANKS.items()} if tanks else {}
        self.add(*self.tanks.values(), *self.parts.values())

    def at(self, r, h):
        return [r * self.k, (h - FULL / 2) * self.k, 0]

    def outline(self, profile, color):
        right = [self.at(r, h) for r, h in profile]
        left = [self.at(-r, h) for r, h in reversed(profile)]
        return VGroup(Polygon(*right, *left).set_stroke(color, 2).set_fill(color, 0.06))

    def tank(self, r, low, high):
        t = RoundedRectangle(width=2 * r * self.k, height=(high - low) * self.k, corner_radius=min(r, (high - low) / 2) * self.k * 0.5)
        return t.move_to(self.at(0, (low + high) / 2)).set_stroke(width=0).set_fill(ACCENT, 1)

    def upper(self):
        return VGroup(*[g[n] for g in (self.tanks, self.parts) for n in ("second", "third", "ship") if n in g])

    def lower(self):
        return VGroup(*[g["first"] for g in (self.tanks, self.parts) if "first" in g])


class Ep01(Episode):
    EP = 1
    TITLE = "Why rockets drop their stages"
    TAGLINE = "One rocket, on a budget of kilograms"
    NCHAP = 0
    CHROME = ()
    question = "Why does a rocket throw so much of itself away?"

    def point(self, text, at, to):
        """A name beside the thing and a line to it, both Manim's."""
        t = T(text, 26, INK, BOLD).move_to(at)
        side = LEFT if to[0] < at[0] else RIGHT
        return VGroup(t, Line(t.get_edge_center(side) + side * 0.12, to, stroke_width=2.5, color=INK))

    def small(self, text):
        return T(text, 19, MUTED).move_to([0, -3.2, 0])

    def build(self):
        self.opening()
        self.inside()
        self.letting_go()
        self.two_flights()
        self.ending()

    def opening(self):
        lift = self.shot("liftoff")
        about = P("A simplified model, built to NASA's dimensions. The numbers are Apollo 11's.", 18, INK, max_w=3.6)
        about.move_to([-6.4 + about.width / 2, 2.7, 0])
        self.add(about)
        self.wait(0.2)  # lit from the first frame, the smoke would have been burning before it: a lopsided cloud
        self.say("This rocket weighs nearly three thousand tonnes.", lift.mark("ignite"))
        self.say("Less than a twentieth of that can reach orbit.")
        r = Rocket().move_to([-4.2, 0, 0])
        self.play(lift.hide(run_time=0.8), FadeOut(about, run_time=0.4), FadeIn(r, run_time=0.8))
        gone = [m for n in ("third", "second", "first") for m in (r.parts[n], r.tanks[n])]
        self.say("The rest is burned, or dropped, on the way up.",
                 LaggedStart(*[m.animate.set_opacity(0.13) for m in gone], lag_ratio=0.12),
                 r.parts["ship"].animate.set_fill(INK, 1), run_time=2.4)
        q = P(self.question, 46, INK, max_w=7.6, weight=BOLD).move_to([2.0, 0.2, 0])
        self.say(self.question, words_in(q))
        self.beat()
        self.play(FadeOut(q, run_time=0.4), FadeOut(r, run_time=0.4))

    def inside(self):
        look = self.shot("inside", shown=False)
        names = VGroup(self.point("fuel", [-3.4, 0.2, 0], [-0.45, 0.2, 0]), self.point("oxygen", [3.4, -0.46, 0], [0.45, -0.46, 0]),
                       self.point("oxygen", [3.4, -1.5, 0], [0.45, -1.5, 0]), self.point("fuel", [-3.4, -2.75, 0], [-0.45, -2.75, 0]))
        with self.narrate("Look inside, and it is nearly all tanks."):
            self.play(look.show(run_time=0.6))
            self.wait(1.7)
            self.play(look.mark("seen"), FadeIn(names, run_time=0.6))
        self.beat(1.3)
        r = Rocket().move_to([-4.6, 0, 0])
        squares = VGroup(*[Square(0.4).set_stroke(width=0).set_fill(ACCENT if k < 92 else INK, 1) for k in range(100)])
        squares.arrange_in_grid(10, 10, buff=0.1).move_to([0.1, 0, 0])
        for k, s in enumerate(squares):  # filled from the bottom, as a tank is
            s.move_to(squares.get_corner(DL) + [0.2 + 0.5 * (k % 10), 0.2 + 0.5 * (k // 10), 0])
        self.play(look.hide(run_time=0.6), FadeOut(names, run_time=0.4), FadeIn(r, run_time=0.6))
        big = VGroup(T("92%", 84, ACCENT, BOLD), T("propellant", 28, INK)).arrange(DOWN, aligned_edge=LEFT, buff=0.2).move_to([4.6, 0.9, 0])
        self.say("Of every hundred kilograms on the pad, ninety-two are propellant.",
                 LaggedStart(*[FadeIn(s, shift=UP * 0.1) for s in squares[:92]], lag_ratio=0.02), FadeIn(big), run_time=2.8)
        rest = VGroup(T("8%", 48, INK, BOLD), T("everything else", 24, MUTED)).arrange(DOWN, aligned_edge=LEFT, buff=0.15)
        rest.next_to(big, DOWN, buff=0.8, aligned_edge=LEFT)
        self.say("The engines, the walls and the spacecraft itself share the other eight.",
                 LaggedStart(*[FadeIn(s) for s in squares[92:]], lag_ratio=0.1), FadeIn(rest))
        self.play(FadeOut(squares), FadeOut(big), FadeOut(rest), run_time=0.4)
        a, b = T("more propellant", 38, ACCENT, BOLD).move_to([1.6, 1.5, 0]), T("more weight", 38, INK, BOLD).move_to([1.6, -1.5, 0])
        there = CurvedArrow(a.get_right() + [0.2, 0, 0], b.get_right() + [0.55, 0, 0], angle=-1.9, color=MUTED, stroke_width=4)
        back = CurvedArrow(b.get_left() + [-0.55, 0, 0], a.get_left() + [-0.2, 0, 0], angle=-1.9, color=MUTED, stroke_width=4)
        self.steps("That is the trap. Propellant is heavy, so a rocket burns fuel to lift its own fuel.",
                   [FadeIn(a), [Create(there), FadeIn(b)], Create(back)], lead=1.2)
        self.beat()
        self.play(*[FadeOut(m) for m in (a, b, there, back)], run_time=0.4)
        self.rocket = r

    def letting_go(self):
        r = self.rocket
        left = ValueTracker(1.0)
        tanks = r.tanks["first"]
        floors = [(t.get_bottom()[1], t.height, t.width, t.get_center()[0]) for t in tanks]

        def drained():
            out = VGroup()
            for low, high, wide, x in floors:
                h = max(high * left.get_value(), 0.01)
                out.add(Rectangle(width=wide, height=h).set_stroke(width=0).set_fill(ACCENT, 1).move_to([x, low + h / 2, 0]))
            return out
        level = always_redraw(drained)
        clock = always_redraw(lambda: T("{}:{:02d}".format(*divmod(round(162 * (1 - left.get_value())), 60)), 72, INK, BOLD)
                              .move_to([0.6, 0.9, 0]))
        burned = always_redraw(lambda: T(f"{round(2114 * (1 - left.get_value()), -1):,.0f} tonnes burned", 34, ACCENT, BOLD)
                               .move_to([0.6, -0.3, 0]))
        self.remove(tanks)
        r.remove(tanks)
        self.add(level, clock, burned)
        with self.narrate("In two minutes and forty-two seconds, the first stage burns two thousand one hundred tonnes.") as dur:
            self.play(left.animate.set_value(0.0), run_time=dur, rate_func=linear)
        for m in (level, clock, burned):
            m.clear_updaters()
        self.remove(level)
        dead = VGroup(T("130 tonnes", 60, INK, BOLD), T("of empty metal", 30, MUTED)).arrange(DOWN, aligned_edge=LEFT, buff=0.2)
        dead.move_to([0.6, -1.9, 0])
        pull = Line(dead.get_left() + [-0.2, 0, 0], r.parts["first"].get_right() + [0.15, 0, 0], stroke_width=2.5, color=INK)
        self.say("What is left of it is a hundred and thirty tonnes of empty metal.", FadeOut(clock), FadeOut(burned),
                 r.parts["first"].animate.set_fill(INK, 0.35), FadeIn(dead), Create(pull))
        drop = self.shot("letgo", shown=False)
        self.say("Keep it, and every engine above has to push it too.", drop.show(run_time=0.7),
                 *[FadeOut(m, run_time=0.5) for m in (r, dead, pull)])
        with self.narrate("So the rocket lets go."):
            self.wait(0.75)
            self.play(drop.mark("letgo"))
        self.beat(1.6)
        r = Rocket().move_to([-4.6, 0, 0])
        ghost = r.lower()
        ghost.set_opacity(0.0)
        r.parts["first"].set_stroke(MUTED, 2, 0.7)
        self.play(drop.hide(run_time=0.7), FadeIn(r, run_time=0.7))
        part = VGroup(T("22%", 84, OK, BOLD), T("of what left the ground", 30, INK)).arrange(DOWN, aligned_edge=LEFT, buff=0.2)
        part.move_to([1.2, 0.8, 0])
        fell = P("The empty stage coasts to 115 km, then falls into the Atlantic, 660 km from the pad.", 24, MUTED, max_w=6.4)
        fell.next_to(part, DOWN, buff=1.0, aligned_edge=LEFT)
        self.say("What flies on weighs less than a quarter of what left the ground.", FadeIn(part), FadeIn(fell))
        self.beat()
        self.clear(how="blur")

    def two_flights(self):
        rows = {}
        for name, y in (("keeps", 0.55), ("drops", -2.05)):
            small = Rocket(tall=2.3).move_to([-5.6, y, 0])
            says = T("keeps every empty tank" if name == "keeps" else "drops each empty stage", 24, INK, BOLD)
            says.move_to([0, y + 0.75, 0]).align_to([-4.6, 0, 0], LEFT)
            rows[name] = (small, says, y)
        self.say("How much does that buy? Take one rocket and one load of fuel, and fly it twice.",
                 *[FadeIn(m) for s, t, _ in rows.values() for m in (s, t)])
        rule = T("speed gained  =  exhaust speed  ×  ln( mass before ÷ mass after )", 28, INK).move_to([0, 2.75, 0])
        rule[-24:-1].set_color(OK)
        self.say("The speed it gains depends on how many times lighter it gets.", FadeIn(rule))
        unit, x0 = 0.62, -4.6
        x = x0 + 9.5 * unit  # where orbit is

        def bar(y, speed, color):
            b = Rectangle(width=speed * unit, height=0.42).set_stroke(width=0).set_fill(color, 1)
            return b.move_to([x0 + speed * unit / 2, y - 0.35, 0])
        paper = self.small("On paper: one exhaust speed for every stage, without gravity or air.").shift(DOWN * 0.1)
        out = {}
        for name, speed, lighter, line in (
                ("keeps", 8.1, "10.5 times lighter", "Keep every empty tank, and it ends about ten times lighter. On paper, that is eight kilometres a second."),
                ("drops", 11.5, "3.6 × 3.0 × 2.7 times lighter",
                 "Drop each one as it empties, and the count starts again, three times over. That makes eleven and a half.")):
            _, says, y = rows[name]
            b = bar(y, speed, MUTED if name == "keeps" else OK)
            n = T(f"{speed} km/s", 26, BG, BOLD).move_to([x0 + 1.05, b.get_y(), 0])
            how = T(lighter, 22, OK).move_to(says).align_to([x + 0.35, 0, 0], LEFT)
            self.steps(line, [FadeIn(how), [GrowFromEdge(b, LEFT), FadeIn(n), *([FadeIn(paper)] if name == "keeps" else [])]])
            out[name] = VGroup(rows[name][0], says, how, b, n)
        need = DashedLine([x, 1.75, 0], [x, -2.75, 0], color=WARN, stroke_width=3)
        sign = T("orbit: about 9.5 km/s", 22, WARN, BOLD).next_to(need, UP, buff=0.12)
        self.say("Reaching orbit takes about nine and a half, once gravity and air have had their share.", Create(need), FadeIn(sign))
        self.say("Same rocket, same fuel. Only one of them gets there.", out["keeps"].animate.set_opacity(0.22))
        self.beat()
        self.clear(how="blur")

    def ending(self):
        r = Rocket().move_to([-4.2, 0, 0])
        for n in ("first", "second", "third"):
            r.parts[n].set_fill(INK, 0).set_stroke(MUTED, 2, 0.8)
            r.tanks[n].set_opacity(0)
        r.parts["ship"].set_fill(INK, 1)
        q = P(self.question, 32, MUTED, max_w=6.4)
        q.move_to([-1.6 + q.width / 2, 1.6, 0])
        self.say("So why does a rocket throw so much of itself away?", FadeIn(r), FadeIn(q))
        a = P("Because whatever it keeps, it has to keep lifting.", 46, INK, max_w=7.6, weight=BOLD)
        a.next_to(q, DOWN, buff=0.6, aligned_edge=LEFT)
        self.say("Because whatever it keeps, it has to keep lifting.", words_in(a))
        self.beat(1.5)
        src = VGroup(*[T(s, 18, MUTED) for s in (
            "Apollo 11's weights, burn and heights: NASA SP-4029. Dimensions and thrust: NASA SP-4012.",
            "Rocket equation: NASA Glenn. Speed for orbit: Dresia et al., 2020 (arXiv 2009.01664).",
            "Rocket, pad and sky made for this video; rendered with Blender. Made with manimvox.")])
        fit(src.arrange(DOWN, aligned_edge=LEFT, buff=0.16), 8.0, 2)
        src.move_to([-1.6 + src.width / 2, -2.4, 0])
        self.play(LaggedStart(*[FadeIn(s) for s in src], lag_ratio=0.2), run_time=1.0)
        self.wait(3.5)
        self.play(*[FadeOut(m) for m in self.stage()], run_time=0.8)
