"""Why nebulae glow: one hydrogen atom's round trip, from the Orion Nebula and back.

The nebula behind the opening, chapter 1, chapter 5 and the ending is the experimental GPU block nebula-bg, its
frames rendered by tools/nebula_frames.py on the renderer `manimvox gpu status` picks (build/nebula/*.jpg), and
played here as an ImageMobject whose pixels change every frame. It is an illustration, and says so on screen.
"""
from pathlib import Path

from PIL import Image

from manimvox.kit import *

FRAMES = Path(__file__).resolve().parent.parent / "build" / "nebula"
FPS = 30
F = np.array([1.1, 0.35, 0.0])  # the Trapezium, in the opening framing
ATOM = np.array([0.0, -0.25, 0.0])
RINGS = (0.75, 1.35, 1.95)
# the energy staircase: level -> (x0, x1, y); level 1 is the ground, the 2 -> 1 step is the tall one
LEVELS = {3: (-1.6, 0.6, 1.55), 2: (-3.8, -1.6, 0.15), 1: (-6.0, -3.8, -2.0)}


# ------------------------------------------------------------------ the GPU nebula
def nebula(zoom):
    """The nebula-bg frames, full frame, playing at 30 frames a second (forwards, then backwards) while on stage.
    `zoom` (a ValueTracker) scales it about F, so the view can push into the Trapezium and back."""
    files = sorted(FRAMES.glob("*.jpg"))
    if not files:
        raise RuntimeError("no nebula frames: run  uv run python tools/nebula_frames.py build/nebula 0 60")

    def frame(i):
        return np.array(Image.open(files[i]).convert("RGBA"))

    img = ImageMobject(frame(0)).set_z_index(-10)
    w, h = config.frame_width + 0.05, config.frame_height + 0.05
    img.stretch_to_fit_width(w).stretch_to_fit_height(h).move_to(ORIGIN)
    img.t, img.i = 0.0, 0

    def tick(m, dt):
        m.t += dt
        n = len(files)
        k = int(m.t * FPS) % (2 * n - 2)
        i = k if k < n else 2 * n - 2 - k
        if i != m.i:
            m.pixel_array = frame(i)
            m.i = i
        z = zoom.get_value()
        m.stretch_to_fit_width(w * z).stretch_to_fit_height(h * z).move_to(F + (ORIGIN - F) * z)

    img.add_updater(tick)
    return img


def zoomed(group, zoom):
    """Keep `group` (stars) scaled about F with the nebula."""
    home = group.copy()
    group.add_updater(lambda m: m.become(home.copy().scale(zoom.get_value(), about_point=F)))
    return group


def sky():
    """Faint stars and the four bright stars of the Trapezium at F."""
    rng = np.random.default_rng(7)
    dots = VGroup()
    for _ in range(150):
        x, y = rng.uniform(-7.1, 7.1), rng.uniform(-4.0, 4.0)
        r = rng.uniform(0.006, 0.026)
        dots.add(Dot([x, y, 0], radius=r, color=INK).set_opacity(rng.uniform(0.25, 0.85)))
    trap = VGroup()
    for dx, dy in ((-0.26, 0.15), (0.2, 0.24), (0.28, -0.12), (-0.12, -0.22)):
        p = F + np.array([dx, dy, 0])
        trap.add(VGroup(Dot(p, radius=0.15, color=INK).set_opacity(0.06), Dot(p, radius=0.09, color=INK).set_opacity(0.1),
                         Dot(p, radius=0.045, color=INK)))
    return dots.set_z_index(-9), trap.set_z_index(-9)


def soft(colour, w, h, at, peak=0.16, layers=6, angle=0.0):
    """A soft patch of light: concentric ellipses whose opacities add up to `peak` at the centre."""
    g = VGroup(*[Ellipse(width=w * (1 - i / layers), height=h * (1 - i / layers)).set_stroke(width=0)
                 .set_fill(colour, peak / layers) for i in range(layers)])
    return g.rotate(angle).move_to(at).set_z_index(-7)


def cover(opacity):
    return Rectangle(width=config.frame_width + 0.2, height=config.frame_height + 0.2, stroke_width=0,
                     fill_color=BG, fill_opacity=opacity).set_z_index(-8)


# ------------------------------------------------------------------ pieces of the atom
def photon(colour, length=1.3, cycles=4):
    """A short wave packet along +x, centred on the origin."""
    def f(t):
        env = np.sin(np.pi * (t + length / 2) / length)
        return np.array([t, 0.13 * env * np.sin(2 * np.pi * cycles * t / length), 0])
    return ParametricFunction(f, t_range=[-length / 2, length / 2, 0.01]).set_stroke(colour, 4)


def sent(colour, start, direction, dist=3.0, run_time=1.2):
    """A photon leaving `start` along `direction`: the animations to show it travel and fade."""
    d = np.array(direction, dtype=float)
    d = d / np.linalg.norm(d)
    p = photon(colour).rotate(np.arctan2(d[1], d[0])).move_to(start)
    return p, [Create(p, run_time=0.4), p.animate(run_time=run_time).shift(d * dist).set_stroke(opacity=0)]


def staircase():
    steps, labels = VGroup(), VGroup()
    for lvl, (x0, x1, y) in LEVELS.items():
        steps.add(Line([x0, y, 0], [x1, y, 0]).set_stroke(INK, 4))
        labels.add(T(f"level {lvl}", 18, MUTED).next_to(Line([x0, y, 0], [x1, y, 0]), DOWN, buff=0.15))
    risers = VGroup(*[DashedLine([LEVELS[k][0], LEVELS[k][2], 0], [LEVELS[k][0], LEVELS[k - 1][2], 0],
                                 dash_length=0.08).set_stroke(LINE, 2) for k in (3, 2)])
    return steps, labels, risers


def on(lvl, frac=0.5):
    x0, x1, y = LEVELS[lvl]
    return np.array([x0 + (x1 - x0) * frac, y + 0.12, 0])


class Ep01(Episode):
    EP = 1
    TITLE = "Why nebulae glow"
    TAGLINE = "Nothing in a nebula is burning. So why does it glow?"
    NCHAP = 5
    CHROME = ()

    def title(self, text, entrance=blur_in):
        t = T(text, 34, INK, BOLD)
        t.move_to([-6.4 + t.width / 2, 2.75, 0])
        return t, entrance(t)

    def takeaway(self, text, y=-2.9, x=0.0, max_w=11.0, size=26):
        return P(text, size, INK, max_w=max_w, weight=BOLD, align="center").move_to([x, y, 0])

    def build(self):
        zoom = ValueTracker(1.0)
        neb = nebula(zoom)
        stars, trap = sky()
        zoomed(stars, zoom)
        zoomed(trap, zoom)
        shade = cover(0.0)
        tag = note("illustration: drawn by a GPU shader (nebula-bg), not a photograph")
        tag.move_to([6.5 - tag.width / 2, -3.3, 0])

        # ---------------------------------------------------------- opening: the cold open
        self.add(neb, stars, trap, shade)
        self.say("This is the Orion Nebula, about fifteen hundred light-years away: a cloud of gas, glowing red "
                 "around four young stars.",
                 FadeIn(tag), Indicate(trap, color=INK, scale_factor=1.3), run_time=1.6)
        q = P("Nothing here is burning. So why does it glow?", 34, INK, max_w=10, weight=BOLD,
              align="center").move_to([0, -1.9, 0])
        self.say("Nothing in it is burning. And it isn't just a mirror for starlight either; the light comes from "
                 "the gas itself.", words_in(q), run_time=2.2)
        self.beat()
        self.intro("So why does it glow? Follow one atom of that gas through a single trip, and you'll be able to "
                   "explain the colour of the whole cloud: first the stars, then the atom, then the light it "
                   "gives back.", question="Nothing here is burning. So why does it glow?", card=False, leave=[q])

        # ---------------------------------------------------------- 1 the light from the stars
        self.chapter("The light from the stars", card=False, keep=[neb, stars, trap, shade, tag])
        t1, t1_in = self.title("The light from the stars", blur_in)
        trap_lbl = chip("the Trapezium", INK, 18)
        self.say("At the heart of the nebula sit four massive, young stars, called the Trapezium.",
                 t1_in, zoom.animate.set_value(2.6), shade.animate.set_fill(opacity=0.25), run_time=2.4)
        trap_lbl.next_to(trap, DOWN, buff=0.35)
        self.play(FadeIn(trap_lbl, shift=UP * 0.2), FadeOut(t1), run_time=0.8)
        waves = VGroup(*[Circle(radius=0.3).set_stroke(VIOLET, 3, 0.9).move_to(trap) for _ in range(3)])
        uv_lbl = chip("ultraviolet", VIOLET, 18).move_to([-4.2, 1.9, 0])
        self.say("Stars this hot pour out ultraviolet: light with waves too short for our eyes to see.",
                 LaggedStart(*[w.animate.scale(14).set_stroke(opacity=0) for w in waves], lag_ratio=0.3),
                 FadeIn(uv_lbl), run_time=3.0)
        hollow = soft(BG, 5.2, 3.6, trap.get_center(), peak=0.6, layers=8)
        temp = chip("about 10,000 K", WARN, 18).move_to(trap.get_center() + np.array([2.9, 1.2, 0]))
        self.say("That ultraviolet is strong enough to carve a hollow in the nebula, and it heats the gas around "
                 "the stars to about ten thousand kelvin.",
                 FadeIn(hollow), FadeIn(temp, shift=DOWN * 0.2), run_time=2.0)
        gas = chip("mostly hydrogen", ACCENT, 18).move_to([-4.0, -1.2, 0])
        self.say("And most of that gas is hydrogen, the simplest atom there is.", FadeIn(gas, scale=1.1))
        tk1 = self.takeaway("The stars shine ultraviolet into a cloud of hydrogen.", y=-2.45)
        self.say("So the stars are shining invisible light into a cloud of hydrogen.", FadeIn(tk1, shift=UP * 0.2))
        self.beat()

        # ---------------------------------------------------------- 2 one atom
        self.chapter("One atom", bridge="But what does invisible light do to an atom?",
                     transition=iris(trap.get_center()), entrance=words_in, number=False)
        zoom.set_value(1.0)
        shade.set_fill(opacity=0.0)
        proton = Dot(ATOM, radius=0.2, color=ORANGE)
        electron = Dot(ATOM + RIGHT * RINGS[0], radius=0.09, color=INK)
        p_lbl = T("proton", 18, ORANGE).next_to(proton, DOWN, buff=0.2)
        e_lbl = T("electron", 18, INK).next_to(electron, RIGHT, buff=0.15)
        self.say("Here is one hydrogen atom: a single proton, and a single electron bound to it.",
                 GrowFromCenter(proton), FadeIn(electron, scale=0.5), FadeIn(p_lbl), FadeIn(e_lbl), run_time=1.2)
        rings = VGroup(*[Circle(radius=r).set_stroke(LINE, 2).move_to(ATOM) for r in RINGS])
        nums = VGroup(*[T(str(i + 1), 18, MUTED).move_to(ATOM + np.array([r * 0.72, r * 0.72, 0]) + UR * 0.14)
                        for i, r in enumerate(RINGS)])
        simple = note("a simplified picture: the levels are real, the rings are not")
        self.steps("The electron can't have just any energy. It can only sit on certain levels, which we'll draw as "
                   "rings. This is a simplified picture, but the levels are real.",
                   [FadeOut(e_lbl), [Create(rings), FadeIn(nums)], FadeIn(simple)])
        self.say("Left alone, it rests on the lowest one.", Indicate(electron, color=INK, scale_factor=1.6))
        uv, _ = sent(VIOLET, ATOM + LEFT * 5.5, RIGHT, dist=5.5 - RINGS[0], run_time=1.4)
        ion = chip("ionised", VIOLET, 18).move_to(ATOM + LEFT * 2.9 + UP * 1.2)
        with self.narrate("Now an ultraviolet photon arrives, and it carries so much energy that the electron is torn "
                          "away completely. The atom is ionised: a proton, alone."):
            self.play(Create(uv, run_time=0.4))
            self.play(uv.animate.move_to(electron).set_stroke(opacity=0.2), run_time=1.6, rate_func=linear)
            self.play(electron.animate.move_to([7.6, 4.4, 0]), FadeOut(uv), run_time=0.9, rate_func=rush_into)
            self.play(FadeIn(ion, shift=DOWN * 0.15), run_time=0.6)
        rng = np.random.default_rng(3)
        field = VGroup()
        while len(field) < 26:
            p = np.array([rng.uniform(-6.2, 6.2), rng.uniform(-3.0, 2.8), 0])
            if np.linalg.norm(p - ATOM) > 2.4:
                field.add(Dot(p, radius=rng.uniform(0.07, 0.12), color=ORANGE).set_opacity(0.55))
        self.say("Near a hot star, this is the normal state. At any moment, most of the atoms there have lost their "
                 "electron.", LaggedStart(*[FadeIn(d, scale=0.4) for d in field], lag_ratio=0.08), run_time=2.6)
        tk2 = self.takeaway("Ultraviolet strips hydrogen to a bare proton.", y=2.7)
        self.say("So the starlight leaves the gas full of bare protons, and free electrons.",
                 FadeIn(tk2, shift=UP * 0.2))
        self.beat()

        # ---------------------------------------------------------- 3 the fall
        self.chapter("The fall", bridge="But a bare proton doesn't stay bare for long.", transition="dip",
                     card=False, keep=[proton, p_lbl, rings, nums])
        t3, t3_in = self.title("The fall", lambda m: slot([T("The catch", 34, MUTED, BOLD)], m))
        free = Dot([6.4, 2.6, 0], radius=0.09, color=INK)
        pull = always_redraw(lambda: DashedLine(proton.get_center(), free.get_center(), dash_length=0.1)
                             .set_stroke(MUTED, 1.5, 0.6))
        self.add(free, pull)
        self.say("A bare proton has a positive charge, and it pulls hard on any free electron that passes.",
                 t3_in, free.animate.move_to([3.6, 1.4, 0]), run_time=2.4)
        landing = ATOM + np.array([RINGS[2] * np.cos(0.6), RINGS[2] * np.sin(0.6), 0])
        self.say("Sooner or later one is caught, and it can land high, on an upper level.",
                 free.animate.move_to(landing), run_time=1.6)
        self.remove(pull)
        self.play(Flash(landing, color=INK, line_length=0.25, num_lines=10), FadeOut(t3), run_time=0.6)
        steps, s_lbls, risers = staircase()
        self.say("From there it falls down the levels, like a ball down a staircase.",
                 ReplacementTransform(rings, steps), ReplacementTransform(nums, s_lbls), FadeIn(risers),
                 FadeOut(proton), FadeOut(p_lbl), free.animate.move_to(on(3, 0.6)), run_time=1.8)
        red, red_go = sent(ACCENT, [LEVELS[3][0], (LEVELS[3][2] + LEVELS[2][2]) / 2, 0], UR, dist=4.5)
        vio, vio_go = sent(VIOLET, [LEVELS[2][0], (LEVELS[2][2] + LEVELS[1][2]) / 2, 0], UR, dist=6.0)
        with self.narrate("And every step down gives out one photon of light. The size of the step sets the photon's "
                          "colour."):
            self.play(free.animate(path_arc=0.8).move_to(on(2, 0.6)), red_go[0], run_time=0.7)
            self.play(red_go[1], run_time=1.4)
            self.play(free.animate(path_arc=0.8).move_to(on(1, 0.6)), vio_go[0], run_time=0.7)
            self.play(vio_go[1], run_time=1.4)
        fast = chip("each drop: about a hundred-millionth of a second", INK, 18).move_to([2.6, -1.4, 0])
        self.say("Each drop takes about a hundred-millionth of a second.", FadeIn(fast, shift=UP * 0.15))
        self.remove(red, vio)
        cyc_c = np.array([4.3, 0.45, 0])
        words = ["whole", "stripped", "caught", "falling"]
        spots = [UP, RIGHT, DOWN, LEFT]
        cyc = VGroup(*[T(wd, 20, INK if wd == "whole" else MUTED).move_to(cyc_c + s * 1.35) for wd, s in zip(words, spots)])
        arcs = VGroup(*[CurvedArrow(cyc_c + spots[i] * 1.35 + (spots[(i + 1) % 4] - spots[i]) * 0.28,
                                    cyc_c + spots[(i + 1) % 4] * 1.35 - (spots[(i + 1) % 4] - spots[i]) * 0.28,
                                    angle=-PI / 3, tip_length=0.15).set_stroke(MUTED, 2).set_fill(MUTED)
                        for i in range(4)])
        self.say("Then the atom is whole again, until the next ultraviolet photon strips it, and the trip starts "
                 "over.", FadeOut(fast), FadeIn(cyc), Create(arcs), run_time=2.2)
        box_c = np.array([3.4, -1.9, 0])
        inn = arrow(box_c + LEFT * 2.2, box_c + LEFT * 0.35, color=VIOLET)
        dot = Dot(box_c, radius=0.14, color=ORANGE)
        out = arrow(box_c + RIGHT * 0.35, box_c + RIGHT * 2.2, color=ACCENT)
        fl = T("fluorescence", 20, INK, BOLD).next_to(dot, DOWN, buff=0.35)
        self.say("So the gas takes in light we can't see and gives it back as light we can. That swap is called "
                 "fluorescence.", Create(inn), FadeIn(dot), Create(out), FadeIn(fl), run_time=2.0)
        tk3 = self.takeaway("Invisible light in. Visible light out.", y=2.75, x=3.2, max_w=6.2)
        self.say("Invisible light in. Visible light out.", FadeIn(tk3, shift=UP * 0.2))
        self.beat()

        # ---------------------------------------------------------- 4 why red
        self.chapter("Why red", bridge="But which colour comes out?", transition=whip(RIGHT), card=False,
                     keep=[steps, s_lbls, risers, free])
        t4 = T("Why red", 34, INK, BOLD)
        t4.move_to([6.4 - t4.width / 2, 2.75, 0])
        ground = T("level 1 (ground)", 18, MUTED).move_to(s_lbls[2])
        down1 = arrow(np.array([LEVELS[2][0] + 0.35, LEVELS[2][2] - 0.1, 0]), np.array([LEVELS[2][0] + 0.35, LEVELS[1][2] + 0.1, 0]),
                      color=VIOLET)
        uv_t = T("ultraviolet: invisible", 18, VIOLET).next_to(down1, RIGHT, buff=0.2)
        self.steps("It depends on where the fall ends. A step that lands on the ground level gives out ultraviolet "
                   "again, invisible to us.",
                   [[FadeIn(t4), FadeOut(free)], accent_word(t4, "red"),
                    [ReplacementTransform(s_lbls[2], ground), Create(down1), FadeIn(uv_t)]])
        down2 = arrow(np.array([LEVELS[3][0] + 0.35, LEVELS[3][2] - 0.1, 0]), np.array([LEVELS[3][0] + 0.35, LEVELS[2][2] + 0.1, 0]),
                      color=INK)
        vis_t = T("visible", 18, INK).next_to(down2, RIGHT, buff=0.2)
        self.say("But a step that lands on level two gives out visible light.", Create(down2), FadeIn(vis_t))
        # the visible strip: violet to red, a dim band with hydrogen's line on it
        x0, x1, y = -5.6, 5.6, -2.95
        cols = [VIOLET, BLUE, TEAL, OK, WARN, ORANGE, ERROR, ACCENT]
        band = VGroup()
        n = 70
        for i in range(n):
            a = i / (n - 1) * (len(cols) - 1)
            c = interpolate_color(ManimColor(cols[int(a)]), ManimColor(cols[min(int(a) + 1, len(cols) - 1)]), a % 1)
            band.add(Rectangle(width=(x1 - x0) / n + 0.01, height=0.32, stroke_width=0, fill_color=c,
                               fill_opacity=0.22).move_to([x0 + (i + 0.5) * (x1 - x0) / n, y, 0]))
        ends = VGroup(T("violet", 16, MUTED).next_to(band, DOWN, buff=0.08).align_to(band, LEFT),
                      T("red", 16, MUTED).next_to(band, DOWN, buff=0.08).align_to(band, RIGHT))
        line_x = x0 + (656 - 400) / 300 * (x1 - x0)  # placed by wavelength on a violet-to-red strip
        hline = Line([line_x, y - 0.22, 0], [line_x, y + 0.22, 0]).set_stroke(ACCENT, 7)
        nm = T("656 nm", 20, ACCENT, BOLD).next_to(hline, UP, buff=0.12)
        start = [LEVELS[3][0] + 0.35, (LEVELS[3][2] + LEVELS[2][2]) / 2, 0]
        ph = photon(ACCENT).move_to(start)
        with self.narrate("And the step from level three to level two gives red light, at a wavelength of six hundred "
                          "fifty-six nanometres."):
            self.play(down2[0].animate.set_color(ACCENT), vis_t.animate.set_color(ACCENT), Create(ph),
                      FadeIn(band), FadeIn(ends), run_time=0.9)
            self.play(ph.animate.move_to(hline).set_stroke(opacity=0.3), run_time=1.6, rate_func=smooth)
            self.play(FadeOut(ph), Create(hline), FadeIn(nm, shift=DOWN * 0.1), run_time=0.7)
        ha = chip("hydrogen-alpha", ACCENT, 20).move_to([line_x - 0.3, -1.6, 0])
        self.say("It has a name: hydrogen-alpha. And it's the strongest visible light hydrogen makes.",
                 FadeIn(ha, shift=UP * 0.15))
        tk4 = self.takeaway("That is why clouds of glowing hydrogen look red.", y=1.3, x=3.4, max_w=5.6)
        self.say("That is why clouds of glowing hydrogen look red. The red of the Orion Nebula is this one step, from "
                 "three to two.", FadeIn(tk4, shift=UP * 0.2), Indicate(down2, color=ACCENT), run_time=1.6)
        self.beat()

        # ---------------------------------------------------------- 5 other colours, and back out
        self.chapter("Other colours, and back out", bridge="So is all of it red?", transition="blur",
                     entrance=letters_in, number=False)
        h_atom = VGroup(Dot(radius=0.18, color=ORANGE), Circle(radius=0.6).set_stroke(ACCENT, 3))
        o_atom = VGroup(Dot(radius=0.22, color=MUTED), Circle(radius=0.6).set_stroke(TEAL, 3),
                        Circle(radius=0.95).set_stroke(TEAL, 2, 0.5))
        pair = VGroup(VGroup(h_atom, T("hydrogen", 18, ACCENT).next_to(h_atom, DOWN, buff=0.4)),
                      VGroup(o_atom, T("oxygen", 18, TEAL).next_to(o_atom, DOWN, buff=0.25))).arrange(RIGHT, buff=2.4)
        pair.move_to([0, 0.2, 0])
        self.say("Not quite. Other atoms near the stars are stripped and caught too, and give back colours of their "
                 "own.", FadeIn(pair[0]), FadeIn(pair[1], shift=LEFT * 0.3), run_time=1.6)
        self.add(neb, stars, trap, shade)
        shade.set_fill(opacity=1.0)
        patch = VGroup(soft(TEAL, 4.6, 2.6, [-3.4, 1.3, 0], peak=0.3, layers=8),
                       soft(TEAL, 2.6, 1.6, [-2.8, 1.6, 0], peak=0.2, layers=6))
        hub = note("in Hubble's image of the Orion Nebula: orange = hydrogen, green = oxygen")
        hub.move_to([0, -2.85, 0])
        with self.narrate("In Hubble's image of the Orion Nebula, the green marks oxygen."):
            self.play(FadeOut(pair), shade.animate.set_fill(opacity=0.25), FadeIn(patch), FadeIn(tag),
                      run_time=1.2)
            self.play(FadeIn(hub), run_time=0.6)
        haze = VGroup(soft(BLUE, 5.0, 1.8, [3.8, -1.4, 0], peak=0.28, layers=8, angle=0.3),
                      soft(BLUE, 2.6, 1.0, [4.4, -1.1, 0], peak=0.16, layers=6, angle=0.3))
        dust = VGroup()
        panel = box(4.2, 2.2, fill=PANEL, stroke=LINE).move_to([3.8, 1.6, 0])
        ray = arrow(panel.get_left() + RIGHT * 0.3, panel.get_center() + LEFT * 0.2, color=INK)
        grains = VGroup(*[Dot(panel.get_center() + np.array([dx, dy, 0]), radius=0.05, color=MUTED)
                          for dx, dy in ((0, 0), (0.25, 0.3), (0.3, -0.25), (-0.1, 0.35), (0.1, -0.35))])
        blues = VGroup(*[arrow(panel.get_center() + v * 0.45, panel.get_center() + v * 1.25, color=BLUE)
                         for v in (UR * 0.75, RIGHT, DR * 0.75, UP * 0.9)])
        size = T("dust grains: 10 to 100 nm across", 16, MUTED).next_to(panel, DOWN, buff=0.12)
        dust.add(panel, ray, grains, blues, size)
        self.say("Blue at the edges of some clouds is something else: dust. Grains a few dozen nanometres across "
                 "scatter blue starlight more than red.",
                 FadeOut(hub), FadeIn(haze), FadeIn(panel), Create(ray), FadeIn(grains), FadeIn(size),
                 LaggedStart(*[Create(b) for b in blues], lag_ratio=0.2), run_time=2.6)
        refl = chip("reflection nebula: starlight scattered by dust", BLUE, 18).move_to([0, -2.6, 0])
        ple_box = box(3.0, 1.9, fill=PANEL, stroke=LINE).move_to([-4.3, -1.3, 0])
        rng = np.random.default_rng(11)
        ple = VGroup(*[VGroup(Dot(radius=0.2, color=BLUE).set_opacity(0.18), Dot(radius=0.05, color=INK))
                       .move_to(ple_box.get_center() + np.array([rng.uniform(-1.0, 1.0), rng.uniform(-0.45, 0.6), 0]))
                       for _ in range(7)])
        ple_t = T("the Pleiades (illustration)", 15, MUTED).next_to(ple_box, DOWN, buff=0.1)
        self.say("A cloud that shines only that way is called a reflection nebula, like the blue haze around the "
                 "Pleiades.", FadeIn(refl), FadeIn(ple_box), FadeIn(ple), FadeIn(ple_t), FadeOut(patch), run_time=1.8)
        therm = VGroup(RoundedRectangle(width=0.36, height=3.0, corner_radius=0.18).set_stroke(INK, 2),
                       Circle(radius=0.32).set_stroke(INK, 2))
        therm[1].next_to(therm[0], DOWN, buff=-0.12)
        therm.move_to([-3.6, 0.6, 0])
        mark = Line(therm[0].get_right() + LEFT * 0.05, therm[0].get_right() + RIGHT * 0.35).shift(UP * 0.6)
        mark.set_stroke(WARN, 3)
        k25 = T("about 25,000 K", 20, WARN, BOLD).next_to(mark, RIGHT, buff=0.12)
        hot = P("hotter: the glowing gas outshines the dust", 18, INK, max_w=3.6).next_to(k25, DOWN, aligned_edge=LEFT)
        fill = RoundedRectangle(width=0.22, height=2.4, corner_radius=0.11).set_stroke(width=0).set_fill(ACCENT, 1)
        fill.move_to(therm[0]).align_to(therm[0], DOWN).shift(UP * 0.08)
        self.say("Around stars hotter than about twenty-five thousand kelvin, there's so much ultraviolet that the "
                 "glowing gas outshines the dust.",
                 FadeOut(dust), FadeOut(ple_box), FadeOut(ple), FadeOut(ple_t), FadeOut(refl),
                 FadeIn(therm), GrowFromEdge(fill, DOWN), Create(mark), FadeIn(k25), FadeIn(hot), run_time=2.4)
        self.say("In Orion, the red glow of hydrogen wins.",
                 FadeOut(VGroup(therm, mark, k25, hot, fill)), FadeOut(haze), shade.animate.set_fill(opacity=0.0),
                 run_time=1.6)
        self.beat()

        # ---------------------------------------------------------- ending: back on the nebula
        self.clear(keep=[neb, stars, trap, shade, tag])
        centre = Dot(F + np.array([-0.9, -0.7, 0]), radius=0.06, color=ACCENT)
        glow = Dot(centre.get_center(), radius=0.3, color=ACCENT).set_opacity(0.2)
        red2, red2_go = sent(ACCENT, centre.get_center(), LEFT + DOWN * 0.2, dist=3.4, run_time=1.6)
        nm2 = chip("656 nm", ACCENT, 18).next_to(centre, DOWN, buff=0.3)
        with self.narrate("So this is what we were looking at: not fire, and not a mirror."):
            self.play(FadeIn(centre), FadeIn(glow), run_time=0.6)
            self.play(red2_go[0], run_time=0.4)
            self.play(red2_go[1], FadeIn(nm2), run_time=1.6)
        rng = np.random.default_rng(5)
        many = VGroup(*[Dot([rng.uniform(-6.6, 6.6), rng.uniform(-3.3, 3.0), 0], radius=0.025, color=ACCENT)
                        .set_opacity(rng.uniform(0.4, 0.9)) for _ in range(160)])
        with self.narrate("Countless atoms, each stripped by starlight, each catching an electron and letting it fall, "
                          "each giving back hydrogen's red."):
            self.play(FadeOut(centre), FadeOut(glow), FadeOut(nm2),
                      LaggedStart(*[FadeIn(d, scale=0.3) for d in many], lag_ratio=0.02), run_time=3.6)
            self.play(FadeOut(many), shade.animate.set_fill(opacity=0.55), run_time=1.6)
        self.remove(red2)
        # Kit workaround: outro() clears everything on the stage, and keep= places the answer outside a kept
        # mobject's box, which a full-frame picture leaves no room for. The kit never clears its own chrome, so the
        # nebula joins it for the outro and stays behind the answer and the end card.
        self._chrome += [neb, stars, trap, shade]
        self.outro([], "Next time you see a red nebula, you're seeing one step down a staircase, repeated in countless "
                       "atoms.",
                   answer="It glows because starlight strips its hydrogen, and each electron that's caught falls from "
                          "level 3 to level 2, giving out red light at 656 nm.",
                   answer_tts="It glows because starlight strips its hydrogen, and each electron that's caught falls "
                              "from level three to two, giving out red light at six hundred fifty-six nanometres.",
                   end=["One step down a staircase, in countless atoms.",
                        "Sources: OpenStax Astronomy 2e, chapters 5 and 20 · NASA Hubble, Messier 42"])
