"""The floor that never repeats: why the hat never repeats, in groups inside groups, on one floor of hats.

Every hat comes from tools/hats.py; tools/check.py checks that the floor has no gap and no
overlap, and that every hat is in exactly one group of each size."""
import cmath
import math
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from hats import HAT, R3, corners, floor, groups, inside, lay

from manimvox.kit import *

FLOOR = floor(3)
GROUP = groups(3)  # GROUP[i][k] is hat i's group: k = 0 small, 1 bigger, 2 giant, 3 the whole floor
HATS = np.array(lay(FLOOR, 1, R3))
MID = HATS.mean(axis=1)
MIRROR = [t[2] for t in FLOOR]
TURN = [round(math.degrees(cmath.phase(t[0])) / 60) % 3 for t in FLOOR]
W6 = cmath.exp(1j * math.pi / 3)


def mix(a, b, t):
    return interpolate_color(ManimColor(a), ManimColor(b), t)


TINTS = [ManimColor(PANEL), mix(PANEL, WARN, 0.16), mix(PANEL, BLUE, 0.16)]
KINDS = {"H": mix(PANEL, VIOLET, 0.42), "T": mix(PANEL, ERROR, 0.5), "P": mix(PANEL, OK, 0.42), "F": mix(PANEL, WARN, 0.42)}
SMALL, BIGGER, GIANT = (mix(PANEL, WARN, t) for t in (0.6, 0.34, 0.14))  # one group of each size, one inside the other


def path(z):
    """The bezier points of closed outlines: `z` is (outlines, corners) of complex numbers in scene units."""
    q = np.roll(z, -1, axis=1)
    pts = np.stack([z, z + (q - z) / 3, z + 2 * (q - z) / 3, q], axis=2).ravel()
    return np.stack([pts.real, pts.imag, np.zeros(len(pts))], axis=1)


def segs(p, q):
    pts = np.stack([p, p + (q - p) / 3, p + 2 * (q - p) / 3, q], axis=-1).ravel()
    return np.stack([pts.real, pts.imag, np.zeros(len(pts))], axis=1)


class View(VGroup):
    """Shapes of the floor seen at `u` (scene units a floor unit), with the floor point `c` at `at` on screen, and slid
    by `d` along the floor."""

    def see(self, u=0.3, c=0j, at=0j, d=0j):
        self.v = {"u": u, "c": c, "at": at, "d": d}
        return self.put()

    def on(self, z):
        v = self.v
        return v["at"] + v["u"] * (z + v["d"] - v["c"])

    def to(self, run_time=1.0, rate_func=smooth, **v):
        """Glide to another view."""
        old = {}

        def at(m, t):
            if not old:
                old.update(m.v)
            m.put(**{k: (old[k] * (v[k] / old[k]) ** t if k == "u" else old[k] + (v[k] - old[k]) * t) for k in v})

        return UpdateFromAlphaFunc(self, at, run_time=run_time, rate_func=rate_func)


class Paper(View):
    """Tiles of the floor as a few combined shapes, one a colour, so hundreds of them move as cheaply as one."""

    def __init__(self, idx, colour, line=INK, sw=1.6, **view):
        super().__init__()
        rows = {}
        for i in idx:
            rows.setdefault(colour(i).to_hex(), []).append(i)
        self.rows = [np.array(r) for r in rows.values()]
        self.add(*[VMobject().set_fill(col, 1).set_stroke(line, sw) for col in rows])
        self.see(**view)

    def put(self, **v):
        self.v.update(v)
        for m, rows in zip(self.submobjects, self.rows):
            m.set_points(path(self.on(HATS[rows])))
        return self


class Rim(View):
    """The outlines of groups of tiles, each a list of hats."""

    def __init__(self, sets, color=INK, sw=5, **view):
        super().__init__()
        ends = [rim(np.array(s), HATS[np.array(s)]) for s in sets]
        self.p, self.q = (np.concatenate([e[k] for e in ends]) for k in (0, 1))
        self.add(VMobject().set_stroke(color, sw).set_fill(opacity=0))
        self.see(**view)

    def put(self, **v):
        self.v.update(v)
        self[0].set_points(segs(self.on(self.p), self.on(self.q)))
        return self


class Slide(View):
    """The red arrow of a slide, from a point of the floor."""

    def __init__(self, start, step, sw=8, **view):
        super().__init__()
        self.start, self.sw = start, sw
        self.add(slide_arrow(0j, 1 + 0j, sw))
        self.see(**view)
        self.put(step=step)

    def put(self, **v):
        self.v.update(v)
        if "step" in self.v:
            p = self.v["at"] + self.v["u"] * (self.start - self.v["c"])
            self[0].become(slide_arrow(p, p + self.v["u"] * self.v["step"], self.sw))
        return self


def seen(u, c=0j):
    """The tiles on screen at zoom `u`, round `c`."""
    z = HATS - c
    return [i for i in range(len(FLOOR)) if np.abs(z[i].real).min() < 7.3 / u + 1 and np.abs(z[i].imag).min() < 4.15 / u + 1]


def by_size(k, rows):
    """The groups of size `k` among `rows`, each as a list of hats."""
    out = {}
    for i in rows:
        out.setdefault(GROUP[i][k], []).append(i)
    return list(out.values())


def by_kind(k):
    return lambda i: KINDS[GROUP[i][k][0]]


def middle(rows):
    z = HATS[list(rows)]
    return (z.real.min() + z.real.max()) / 2 + 1j * (z.imag.min() + z.imag.max()) / 2


def shared(rows, d):
    """The hats of a group that lie wholly inside the same group slid by `d`."""
    p, q = rim(np.array(rows), HATS[np.array(rows)])
    p, q = p + d, q + d

    def within(z):
        hit = (p.imag > z.imag) != (q.imag > z.imag)
        x = p.real + (q.real - p.real) * (z.imag - p.imag) / np.where(q.imag == p.imag, 1, q.imag - p.imag)
        return bool((hit & (z.real < x)).sum() % 2)

    return [i for i in rows if all(within(MID[i] + 0.97 * (w - MID[i])) for w in HATS[i])]


def by_turn(i):
    return ManimColor(FLIPPED) if MIRROR[i] else TINTS[TURN[i]]


def rim(rows, z):
    """The outer edges of a set of tiles, as (p, q) lists: an edge two of them share is inside."""
    k = lambda w: (round(w.real * 1e3), round(w.imag * 1e3))
    count, ends = Counter(), {}
    for r in range(len(rows)):
        for j in range(14):
            p, q = z[r][j], z[r][(j + 1) % 14]
            e = tuple(sorted((k(p), k(q))))
            count[e] += 1
            ends[e] = (p, q)
    out = [ends[e] for e, n in count.items() if n == 1]
    return np.array([p for p, _ in out]), np.array([q for _, q in out])


def poly(pts, fill=PANEL, line=INK, sw=2.5, op=1.0):
    return Polygon(*[[z.real, z.imag, 0] for z in pts], fill_color=fill, fill_opacity=op, stroke_color=line, stroke_width=sw)


def strip(*lines, at=ORIGIN, pad=0.28):
    """Type on its own piece of paper, so it reads over a floor. Lines are mobjects."""
    g = VGroup(*lines).arrange(DOWN, buff=0.16)
    return VGroup(box(g.width + 2 * pad + 0.2, g.height + 2 * pad, fill=PANEL, stroke=LINE), g).move_to(at)


def slide_arrow(p, q, sw=7):
    return Arrow([p.real, p.imag, 0], [q.real, q.imag, 0], buff=0, color=SLIDE, stroke_width=sw, tip_length=0.28,
                 max_stroke_width_to_length_ratio=20, max_tip_length_to_length_ratio=0.4)


def pt(z):
    return np.array([z.real, z.imag, 0.0])


class Ep01(Episode):
    EP = 1
    TITLE = "The floor that never repeats"
    TAGLINE = "One shape that covers a floor forever"
    NCHAP = 4
    CHROME = ()

    def title(self, text, how=words_in, at=None):
        """A chapter's name on a strip of paper, top left, for its first line only."""
        t = T(text, 36, INK, BOLD)
        s = strip(t)
        s.move_to([-6.4 + s.width / 2, 2.65, 0]) if at is None else s.move_to(at)
        s.set_z_index(20)
        return s, AnimationGroup(FadeIn(s[0], run_time=0.4), how(t))

    def build(self):
        self.opening()
        self.repeat()
        self.hat()
        self.cover()
        self.never()
        self.ending()

    # ------------------------------------------------------------------ opening
    def opening(self):
        start = int(np.argmin(np.abs(MID - MID.mean())))
        c = MID[start]
        order = sorted(range(len(FLOOR)), key=lambda i: abs(MID[i] - c))
        plain = lambda i: ManimColor(PANEL)
        big = {"u": 0.95, "c": c}
        first = [Paper([i], plain, sw=4, **big) for i in order[:14]]
        self.add(first[0])
        # the first neighbours that touch the hat arrive from outside, turning as they come
        def arrive(p, k, rt):
            z0 = complex(p.get_center()[0], p.get_center()[1])
            far = z0 / max(abs(z0), 0.1) * 11
            base = dict(p.v)

            def go(m, t):
                turn = cmath.exp(1j * 0.9 * (1 - t) * (-1) ** k)
                m.put(**base)
                for s in m.submobjects:
                    w = (s.points[:, 0] + 1j * s.points[:, 1] - z0) * turn + z0 + far * (1 - t)
                    s.points[:, 0], s.points[:, 1] = w.real, w.imag

            return UpdateFromAlphaFunc(p, go, introducer=True, run_time=rt, rate_func=smooth)

        self.say("David Smith likes to explore shapes, and see how they fit together.", arrive(first[1], 1, 1.8), run_time=1.8)
        with self.narrate("He kept adding copies of this one. Every copy found a place. But he could not find a pattern that repeated.") as dur:
            small = {"u": 0.5, "c": c}
            self.play(*[p.to(u=0.5, run_time=1.0) for p in first[:2]], run_time=1.0)
            for p in first[2:]:
                p.put(**small)
            each = max(0.2, (dur * 0.56 - 1.6) / 12)
            self.play(LaggedStart(*[arrive(p, k, each * 3) for k, p in enumerate(first[2:])], lag_ratio=0.33),
                      run_time=each * 14)
            rest = seen(0.3, c=c)
            done = set(order[:14])
            far = sorted((i for i in rest if i not in done), key=lambda i: abs(MID[i] - c))
            rings = [far[k:k + 14] for k in range(0, len(far), 14)]
            papers = [Paper(r, plain, sw=2, u=0.3, c=c) for r in rings]
            self.play(*[p.to(u=0.3, run_time=0.8) for p in first], run_time=0.8)
            self.play(LaggedStart(*[FadeIn(p) for p in papers], lag_ratio=0.35), run_time=1.3)
            tinted = Paper(rest, lambda i: TINTS[TURN[i]], sw=2, u=0.3, c=c)
            self.play(FadeIn(tinted), run_time=0.8)
            self.remove(*first, *papers)
        self.beat()
        self.home = c
        q = T("Can one shape cover a floor forever, without the pattern ever repeating?", 24, MUTED, max_w=10.6)
        plate = box(11.6, 2.35, fill=PANEL, stroke=LINE).move_to([0, 1.75, 0])
        q.move_to([0, 1.05, 0])
        who = strip(T("From “An aperiodic monotile” by Smith, Myers, Kaplan and Goodman-Strauss, 2024  ·  CC BY 4.0", 17, MUTED)).move_to([0, -3.05, 0])
        self.play(FadeIn(plate), run_time=0.4)
        self.play(FadeIn(q), FadeIn(who), run_time=0.4)
        self.intro("So, can one shape cover a floor forever, without the pattern ever repeating? "
                   "The answer is yes. And you can see why without any maths.",
                   question="Can one shape cover a floor forever, without the pattern ever repeating?",
                   card=False, leave=(plate, q, who))

    # ------------------------------------------------------------------ 1
    def repeat(self):
        self.chapter("What a repeat is", card=False, transition=whip(LEFT))
        s = 0.62
        e1, e2 = s * R3 * (1 + 0j), s * R3 * W6
        hexa = np.array([s * cmath.exp(1j * math.pi * (k / 3 + 1 / 6)) for k in range(6)])
        cells = [u * e1 + v * e2 for u in range(-13, 14) for v in range(-6, 7)]
        cells = [z for z in cells if abs(z.real) < 8 and abs(z.imag) < 5]
        ground = VGroup(*[VMobject().set_points(path(np.array([z + hexa for z in cells])))
                          .set_fill(TINTS[1], 1).set_stroke(INK, 2)])
        self.play(FadeIn(ground), run_time=0.4)
        patch_ = [z for z in cells if abs(z + 1.1) < 2.25]
        sheet = Circle(radius=2.95).set_fill(PANEL, 0.45).set_stroke(SLIDE, 2).move_to([-1.1, 0, 0])
        trace = VMobject().set_points(path(np.array([z + hexa for z in patch_]))).set_stroke(SLIDE, 5).set_fill(opacity=0)
        paper = VGroup(sheet, trace)
        ttl, enter = self.title("What a repeat is", words_in)
        self.steps("Start with an ordinary floor. Lay tracing paper on top, and copy every line.",
                   [enter, FadeIn(sheet, shift=DOWN * 0.4), Create(trace)], run_time=1.6)
        step = 2 * e1
        dot = Dot([-1.1, 0, 0], color=SLIDE, radius=0.1).set_z_index(3)
        base = min(patch_, key=lambda z: abs(z + 1.1))
        dot.move_to(pt(base))
        arr = slide_arrow(base, base + step)
        name = strip(T("the floor repeats", 30, SLIDE, BOLD)).next_to(arr, DOWN, buff=0.75)
        with self.narrate("Now slide the paper a little. Every line matches again. "
                          "When that happens, we say the floor repeats.") as dur:
            self.play(FadeOut(ttl), FadeIn(dot), run_time=0.4)
            self.play(paper.animate.shift(pt(step)), run_time=1.8)
            self.play(Indicate(trace, color=SLIDE, scale_factor=1.0), run_time=0.6)
            self.wait(max(0.1, dur * 0.62 - 2.8))
            self.play(Create(arr), run_time=0.7)
            self.play(FadeIn(name), run_time=0.5)
        # the same bricks, in a jumble and in rows
        self.clear(how="blur")
        rng, w, h = random.Random(5), 18, 8
        rows = [[x, y, 0] for y in range(h) for x in range(0, w, 2)]
        grid = {(x + d, y): k for k, (x, y, _) in enumerate(rows) for d in (0, 1)}
        jumble = [list(r) for r in rows]
        for _ in range(6000):
            x, y = rng.randrange(w - 1), rng.randrange(h - 1)
            k = grid[x, y]
            jx, jy, up = jumble[k]
            if (jx, jy) != (x, y):
                continue
            m = grid[(x + 1, y)] if up else grid[(x, y + 1)]
            if m == k or jumble[m] != ([x + 1, y, 1] if up else [x, y + 1, 0]):
                continue
            jumble[k], jumble[m] = ([x, y, 0], [x, y + 1, 0]) if up else ([x, y, 1], [x + 1, y, 1])
            for t in (k, m):
                a, b, v = jumble[t]
                grid[a, b] = grid[(a, b + 1) if v else (a + 1, b)] = t
        g = 0.62

        def brick(x, y, up, k):
            bw, bh = (g, 2 * g) if up else (2 * g, g)
            return Rectangle(width=bw, height=bh, fill_color=TINTS[k % 3], fill_opacity=1, stroke_color=INK, stroke_width=2.5) \
                .move_to([(x - w / 2) * g + bw / 2, (y - h / 2) * g + bh / 2 - 0.35, 0])

        tints = [rng.randrange(3) for _ in rows]
        bricks = VGroup(*[brick(*j, c) for j, c in zip(jumble, tints)])
        neat = [brick(*r, c) for r, c in zip(rows, tints)]
        cap1 = T("a jumble that never repeats", 28, INK, BOLD).move_to([0, 2.65, 0])
        cap2 = T("neat rows: now it repeats", 28, INK, BOLD).move_to([0, 2.65, 0])
        with self.narrate("You can lay bricks in a jumble that never repeats. "
                          "But you can also lay them in neat rows, and then they do.") as dur:
            self.play(FadeIn(bricks), FadeIn(cap1), run_time=0.7)
            self.wait(max(0.1, dur * 0.5 - 0.7))
            self.play(LaggedStart(*[Transform(b, n) for b, n in zip(bricks, neat)], lag_ratio=0.01),
                      Succession(FadeOut(cap1, run_time=0.4), Wait(0.5), FadeIn(cap2, run_time=0.5)), run_time=1.8)
        self.clear(how="down")
        hole = DashedVMobject(poly([0.72 * (z - np.mean(HAT)) - 0.7j for z in HAT], op=0, line=MUTED, sw=4), num_dashes=70)
        ask = T("?", 80, MUTED, BOLD).move_to([0.1, -0.75, 0])
        want = T("a shape that gives you no choice", 32, INK, BOLD).move_to([0, 2.55, 0])
        with self.narrate("We want a shape that gives you no choice. However you lay it, the floor never repeats."):
            self.play(Create(hole), FadeIn(ask), run_time=1.2)
            self.play(FadeIn(want), run_time=0.6)
        self.beat()
        self.play(FadeOut(hole), FadeOut(ask), FadeOut(want), run_time=0.4)
        # 20,426 tiles, one small square each, then two
        n, cols = 20426, 226
        rows_n = math.ceil(n / cols)
        pal = np.array([[int(ManimColor(c).to_hex()[i:i + 2], 16) for i in (1, 3, 5)] for c in (TINTS[1], TINTS[2], mix(PANEL, WARN, 0.45), mix(PANEL, BLUE, 0.45), mix(PANEL, VIOLET, 0.35), PANEL)])
        img = np.zeros((rows_n * 6, cols * 6, 4), dtype=np.uint8)
        nrng = np.random.default_rng(2)
        for k in range(n):
            y, x = divmod(k, cols)
            img[y * 6:y * 6 + 6, x * 6:x * 6 + 6] = [*pal[nrng.integers(len(pal))], 255]
        heap = ImageMobject(img).set_resampling_algorithm(RESAMPLING_ALGORITHMS["nearest"])
        heap.width = 11.6
        heap.move_to([0, -0.75, 0])
        big = T("20,426 tiles", 54, INK, BOLD).move_to([0, 2.55, 0])
        ber = T("Robert Berger, 1966", 24, MUTED).move_to([0, 1.9, 0])
        phi = (1 + 5 ** 0.5) / 2
        w36 = cmath.exp(1j * math.pi / 5)
        kite = poly([1.45 * z for z in (0, phi / w36, phi, phi * w36)], TINTS[1], sw=3)
        dart = poly([1.45 * z for z in (0, phi / w36, 1, phi * w36)], TINTS[2], sw=3)
        two_ = VGroup(kite, dart).arrange(RIGHT, buff=1.4).move_to([0, -0.7, 0])
        big2 = T("2 tiles", 54, INK, BOLD).move_to(big)
        pen = T("Roger Penrose and others", 24, MUTED).move_to(ber)
        with self.narrate("The first answer needed more than twenty thousand different tiles. Later, people got it down to two.") as dur:
            self.play(FadeIn(ber), FadeIn(heap), run_time=0.8)
            self.wait(max(0.1, dur * 0.28 - 0.8))
            self.play(FadeIn(big, scale=1.15), run_time=0.6)
            self.wait(max(0.1, dur * 0.36 - 0.6))
            self.play(FadeOut(heap, scale=0.2), FadeOut(big), FadeOut(ber), run_time=0.5)
            self.play(FadeIn(two_, scale=0.8), FadeIn(big2), FadeIn(pen), run_time=0.6)
        one = T("1 tile?", 54, INK, BOLD).move_to(big)
        hole = hole.copy()
        self.say("But could just one be enough?", FadeOut(two_), FadeOut(big2), FadeOut(pen), FadeIn(one), Create(hole))
        self.hole, self.one = hole, one

    # ------------------------------------------------------------------ 2
    def hat(self):
        self.chapter("Meet the hat", card=False, keep=(self.hole,), transition="blur")
        u, mid = 0.72, complex(np.mean(HAT))
        at = -0.7j
        put_ = lambda z: at + u * (z - mid)
        centre = 6 + 4j * R3  # a point of the grid where six kites meet
        kites = []
        for i in range(-6, 7):
            for j in range(-6, 7):
                c = centre + 2 * R3 * 1j * (i + j * W6)
                for k in range(6):
                    d = cmath.exp(1j * math.pi * k / 3)
                    k4 = [c, c + R3 * d * cmath.exp(-1j * math.pi / 6), c + 2 * d, c + R3 * d * cmath.exp(1j * math.pi / 6)]
                    if abs(put_(c + d).real) < 7.8 and abs(put_(c + d).imag) < 4.8:
                        kites.append((inside(HAT, c + d), [put_(z) for z in k4]))
        mine = [k for inn, k in kites if inn]
        assert len(mine) == 8
        mine.sort(key=lambda k: np.mean(k).real - 0.4 * np.mean(k).imag)
        grid = VMobject().set_points(path(np.array([k for _, k in kites]))).set_stroke(LINE, 1.8).set_fill(opacity=0)
        tiles = VGroup(*[poly(k, mix(PANEL, WARN, 0.3), INK, 1.5) for k in mine])
        body = poly([put_(z) for z in HAT], TINTS[1], INK, 6)
        ttl, enter = self.title("Meet the hat", letters_in)
        with self.narrate("This is the hat. It is made of eight small kites, joined together.") as dur:
            self.play(enter, FadeIn(grid), run_time=1.0)
            self.wait(max(0.1, dur * 0.25 - 1.0))
            self.play(LaggedStart(*[FadeIn(k, scale=0.7) for k in tiles], lag_ratio=0.5), run_time=max(1.6, dur * 0.42))
            self.play(FadeOut(tiles), FadeIn(body), FadeOut(self.hole), run_time=0.8)
        # flipped hats
        c = self.home
        ground = Paper(seen(0.3, c=c), by_turn, sw=2, u=0.3, c=c)
        self.play(FadeOut(VGroup(grid, ttl)), run_time=0.4)
        plate = box(5.6, 5.2, fill=PANEL, stroke=LINE).move_to([-3.6, -0.1, 0])
        left = pt(-3.6 + 0.35j)
        start = body.copy().move_to(left).scale(0.95)
        words = T("the same shape, flipped", 24, FLIPPED, BOLD).move_to([-3.6, -2.2, 0])

        def flip(m, t):
            k = math.cos(math.pi * t)
            m.become(start).stretch(k if abs(k) > 0.02 else 0.02, 0, about_point=left)
            m.set_fill(FLIPPED if t > 0.5 else TINTS[1], 1).set_z_index(3)

        self.remove(body)
        body.set_z_index(3)
        self.add(body)
        with self.narrate("Some hats in the floor are flipped over, like a pancake. We will colour those blue. "
                          "By long tradition, a flipped shape still counts as the same shape.") as dur:
            self.play(FadeIn(ground), FadeIn(plate), body.animate.move_to(left).scale(0.95), run_time=0.9)
            self.play(UpdateFromAlphaFunc(body, flip), run_time=1.5)
            self.wait(max(0.1, dur * 0.58 - 2.4))
            self.play(FadeIn(words), run_time=0.6)
        self.beat()
        self.ground = ground
        self.say("So what is special about it? Look at how the hats gather into groups.", FadeOut(VGroup(plate, words)), FadeOut(body))

    # ------------------------------------------------------------------ 3
    def cover(self):
        self.chapter("Groups inside groups", card=False, keep=(self.ground,))
        c, show = self.home, seen(0.3, self.home)
        sorted_ = Paper(show, by_kind(0), sw=1.2, u=0.3, c=c)
        rims = Rim(by_size(0, show), sw=5, u=0.3, c=c)
        key = VGroup(*[Square(0.42).set_fill(KINDS[k], 1).set_stroke(INK, 2.5) for k in "HFPT"]).arrange(RIGHT, buff=0.22)
        key = strip(VGroup(key, T("4 kinds of group", 26, INK, BOLD)).arrange(RIGHT, buff=0.35)).move_to([0, -3.0, 0]).set_z_index(9)
        ttl, enter = self.title("Groups inside groups", blur_in)
        with self.narrate("Here is the floor again, sorted into small groups. There are only four kinds, one for each colour.") as dur:
            self.play(enter, run_time=0.7)
            self.play(FadeIn(sorted_), run_time=0.9)
            self.play(FadeIn(rims), run_time=0.7)
            self.wait(max(0.1, dur * 0.55 - 2.3))
            self.play(FadeIn(key), run_time=0.5)
        self.remove(self.ground)
        self.play(FadeOut(VGroup(sorted_, rims, ttl, key)), run_time=0.5)
        # small groups, one bigger group
        m25, m169, m1156 = (middle(range(n)) for n in (25, 169, 1156))
        v = {"u": 0.235, "c": m25, "at": -0.35j}
        pieces = VGroup(*[VGroup(Paper(g, by_kind(0), sw=1.4, **v), Rim([g], sw=4.5, **v)) for g in by_size(0, range(25))])
        edge = Rim([range(25)], sw=9, **v)
        cap = lambda words: strip(T(words, 30, INK, BOLD)).move_to([-4.75, 2.75, 0]).set_z_index(9)
        c1, c2, c3 = cap("a bigger group"), cap("a giant group"), cap("bigger still")
        with self.narrate("Small groups join to make a bigger group.") as dur:
            self.play(LaggedStart(*[FadeIn(p, shift=(pt(v["at"]) - p.get_center()) * 0.4) for p in pieces], lag_ratio=0.2),
                      run_time=max(1.6, dur * 0.6))
            self.play(Create(edge), FadeIn(c1), run_time=0.9)
        # bigger groups, one giant group; giant groups, one bigger still
        a, ar = Paper(range(169), by_kind(1), sw=1.2, **v), Rim(by_size(1, range(169)), sw=6, **v)
        with self.narrate("Bigger groups join to make a giant one. And it never stops. However big a group is, there is always a bigger one.") as dur:
            under = self.stage()
            self.play(FadeIn(a), FadeIn(ar), FadeOut(c1), run_time=0.6)
            self.remove(*under)
            self.play(a.to(u=0.1, c=m169), ar.to(u=0.1, c=m169), run_time=1.5)
            ae = Rim([range(169)], sw=9, u=0.1, c=m169, at=v["at"])
            self.play(Create(ae), FadeIn(c2), run_time=0.7)
            self.wait(max(0.1, dur * 0.46 - 2.8))
            w = {"u": 0.1, "c": m169, "at": v["at"]}
            b, br = Paper(range(1156), by_kind(2), sw=0.7, **w), Rim(by_size(2, range(1156)), sw=5, **w)
            self.play(FadeIn(b), FadeIn(br), FadeOut(c2), run_time=0.6)
            self.remove(a, ar, ae)
            self.play(b.to(u=0.042, c=m1156, at=0j), br.to(u=0.042, c=m1156, at=0j), run_time=1.6)
            self.play(FadeIn(c3), run_time=0.4)
        self.beat()
        self.play(FadeOut(VGroup(b, br, c3)), run_time=0.4)
        # one hat and its three groups
        h = 55  # in the small group that the next chapter slides
        mine = [[i for i in range(1156) if GROUP[i][k] == GROUP[h][k]] for k in range(3)]
        v = {"u": 0.62, "c": middle(mine[0]), "at": 1.5 + 0.35j}
        base = Paper(range(169), lambda i: ManimColor(PANEL), sw=1.6, **v)
        me = Paper([h], lambda i: ManimColor(PICKED), sw=2, **v)
        steps = [(mine[0], SMALL, 0.62, "1 small group"), (mine[1], BIGGER, 0.21, "1 bigger group"), (mine[2], GIANT, 0.088, "1 giant group")]
        fills = [Paper(rows, lambda i, tint=tint: tint, sw=1.4, **v) for rows, tint, _, _ in steps]
        edges = [Rim([rows], sw=sw, **v) for (rows, *_), sw in zip(steps, (8, 7, 6))]
        names = VGroup(*[strip(T(t, 28, INK, BOLD), pad=0.2) for *_, t in steps])
        for n, y in zip(names, (1.9, 0.8, -0.3)):
            n.move_to([-4.85, y, 0]).set_z_index(9)
        one_hat = strip(T("1 hat", 28, PICKED, BOLD), pad=0.2).move_to([-4.85, 3.0, 0]).set_z_index(9)
        never = strip(T("never two of one size", 23, SLIDE, BOLD), pad=0.16).move_to([-4.7, -1.5, 0]).set_z_index(9)
        for k, f_ in enumerate(fills):
            f_.set_z_index(3 - k)
        for e in edges:
            e.set_z_index(5)
        me.set_z_index(6)
        alive = [base, me]
        with self.narrate("Now pick any hat. It has one small group, one bigger group, and one giant group. "
                          "It is never in two groups of the same size.") as dur:
            self.play(FadeIn(base), FadeIn(me), FadeIn(one_hat), run_time=0.6)
            t = 0.6
            for k, (mark, (rows, _, u, _)) in enumerate(zip((0.16, 0.34, 0.47), steps)):
                self.wait(max(0.05, dur * mark - t))
                t = max(t + 0.05, dur * mark)
                if k:
                    self.play(*[m.to(u=u, c=middle(rows)) for m in alive], run_time=0.8)
                    for m in (fills[k], edges[k]):
                        m.put(u=u, c=middle(rows))
                    t += 0.8
                self.play(FadeIn(fills[k]), FadeIn(edges[k]), FadeIn(names[k]), run_time=0.5)
                t += 0.5
                alive += [fills[k], edges[k]]
            self.wait(max(0.05, dur * 0.74 - t))
            self.play(FadeIn(never), run_time=0.5)
        trust = strip(T("Taken on trust here: proved in the paper, Sections 4 and 5", 22, INK, BOLD)).move_to([1.5, -3.1, 0]).set_z_index(9)
        self.say("The paper proves that every floor of hats works this way. That proof is long, so we will trust it.", FadeIn(trust))
        self.beat()
        with self.narrate("So why does that stop the floor from repeating?"):
            pass

    # ------------------------------------------------------------------ 4
    def never(self):
        self.chapter("The group that is too big", card=False, transition="blur")
        a, twin, giant = [54, 55, 56, 57], [8, 9, 10, 11], list(range(169))
        d = complex(MID[twin].mean() - MID[a].mean())  # tools/check.py: this slide lands `a` on `twin` exactly
        c = (middle(a) + middle(twin)) / 2
        v = {"u": 0.34, "c": c, "at": -0.3j}
        show = seen(0.34, c)
        ground = Paper(show, lambda i: TINTS[TURN[i]], sw=1.4, **v)
        rims = Rim(by_size(0, show), sw=5, **v)
        red = Rim(by_size(0, show), color=SLIDE, sw=5, **v)
        arrow = Slide(complex(MID[a].mean()), d, sw=11, **v).set_z_index(8)
        ttl, enter = self.title("The group that is too big", words_in)
        say_ = strip(T("Let us pretend: this slide is a repeat", 24, SLIDE, BOLD)).set_z_index(9)
        say_.move_to([6.7 - say_.width / 2, 2.75, 0])
        with self.narrate("Let us pretend the floor does repeat. Then there is a slide that makes every line match again. Say it is this long.") as dur:
            self.play(FadeIn(ground), enter, run_time=0.9)
            self.wait(max(0.1, dur * 0.62 - 0.9))
            self.play(FadeOut(ttl), FadeIn(arrow, shift=RIGHT * 0.5), FadeIn(say_), run_time=0.9)
        with self.narrate("If every line matches, then every group must land exactly on another group of the same size.") as dur:
            self.play(FadeIn(rims), run_time=0.8)
            self.wait(max(0.1, dur * 0.35 - 0.8))
            self.play(FadeIn(red), run_time=0.4)
            self.play(red.to(at=v["at"] + 0.13 + 0.16j), run_time=0.9)
        dim = Rectangle(width=15, height=9, stroke_width=0, fill_color=BG, fill_opacity=0.62).set_z_index(2)
        old = VGroup(Paper(a, lambda i: SMALL, sw=2, **v), Rim([a], sw=7, **v)).set_z_index(3)
        new = VGroup(Paper(twin, lambda i: BIGGER, sw=2, **v), Rim([twin], sw=7, **v)).set_z_index(3)
        go = Rim([a], color=SLIDE, sw=9, **v).set_z_index(7)
        l1, l2 = (strip(T(t, 24, INK, BOLD), pad=0.18).set_z_index(9) for t in ("old place", "new place"))
        l1.next_to(old, DOWN, buff=0.2)
        l2.next_to(new, DOWN, buff=0.2)
        with self.narrate("A small group can do that. It moves right off its old place, and lands on a group just like it.") as dur:
            self.play(FadeIn(dim), FadeOut(red), FadeIn(old), FadeIn(go), run_time=0.7)
            self.wait(max(0.1, dur * 0.28 - 0.7))
            self.play(go.to(d=d), FadeIn(l1), run_time=1.6)
            self.wait(max(0.1, dur * 0.3 - 1.6))
            self.play(FadeIn(new), FadeIn(l2), run_time=0.6)
        # the same slide, a giant group
        g = {"u": 0.088, "c": middle(giant) + d / 2, "at": -0.6j}
        big = Paper(giant, lambda i: SMALL if i in a else GIANT, sw=1.2, **v)
        edge = Rim([giant], sw=8, **v).set_z_index(3)
        move = Rim([giant], color=SLIDE, sw=9, **v).set_z_index(7)
        o1 = strip(T("old place", 26, INK, BOLD), pad=0.18).set_z_index(9)
        o2 = strip(T("new place", 26, SLIDE, BOLD), pad=0.18).set_z_index(9)
        o1.move_to([-5.3, -0.4, 0])
        o2.move_to([5.4, -0.4, 0])
        with self.narrate("Now try a giant group, with the same slide. It is so big that it hardly moves. "
                          "It is still lying on most of its old place.") as dur:
            self.play(FadeIn(big), FadeOut(VGroup(ground, rims, dim, old, new, go, l1, l2)), run_time=0.5)
            self.add(edge)
            self.play(big.to(**{k: g[k] for k in ("u", "c", "at")}), edge.to(**{k: g[k] for k in ("u", "c", "at")}),
                      arrow.to(**{k: g[k] for k in ("u", "c", "at")}), run_time=1.5)
            self.wait(max(0.1, dur * 0.36 - 2.0))
            move.put(**g)
            self.play(FadeIn(move), FadeIn(o1), run_time=0.3)
            self.play(move.to(d=d), run_time=1.4)
            self.play(FadeIn(o2), run_time=0.4)
        scene = VGroup(big, edge, move, arrow, o1, o2, say_)
        self.play(FadeOut(scene), run_time=0.4)
        # a rug, pushed one step
        planks = VGroup(*[Rectangle(width=15, height=0.8, fill_color=mix(PANEL2, WARN, 0.1 + 0.05 * (k % 3)), fill_opacity=1, stroke_color=LINE, stroke_width=2)
                          .move_to([0, -4 + 0.8 * k, 0]) for k in range(11)])
        joints = VGroup(*[Line([x, -4.4 + 0.8 * k, 0], [x, -3.6 + 0.8 * k, 0], color=LINE, stroke_width=2)
                          for k in range(11) for x in (-6.1 + 2.3 * (k % 3), -0.4 + 1.7 * (k % 2), 4.9 - 1.2 * (k % 4))])
        rw, rh = 9.0, 5.2

        def rug():
            r = lambda w, h, col, sw=3: Rectangle(width=w, height=h, fill_color=col, fill_opacity=1, stroke_color=INK, stroke_width=sw)
            fringe = VGroup(*[Line([s * rw / 2, y, 0], [s * (rw / 2 + 0.28), y, 0], color=INK, stroke_width=3)
                              for s in (-1, 1) for y in np.linspace(-rh / 2 + 0.15, rh / 2 - 0.15, 22)])
            rows = VGroup(*[Square(0.95, fill_color=mix(PANEL, WARN, 0.45), fill_opacity=1, stroke_color=INK, stroke_width=2).rotate(PI / 4).move_to([x, 0, 0]) for x in (-2.7, 0, 2.7)])
            return VGroup(fringe, r(rw, rh, mix(PANEL, TEAL, 0.55)), r(rw - 0.7, rh - 0.7, mix(PANEL, TEAL, 0.22)), rows)

        carpet = rug().move_to([-0.6, 0, 0])
        was = DashedVMobject(Rectangle(width=rw, height=rh, stroke_color=INK, stroke_width=6), num_dashes=70).move_to([-0.6, 0, 0]).set_z_index(5)
        over = Rectangle(width=rw - 1.2, height=rh, stroke_width=0, fill_color=SLIDE, fill_opacity=0.26).move_to([0, 0, 0]).set_z_index(4)
        both = strip(T("still the same floor", 30, SLIDE, BOLD)).set_z_index(9)
        push = slide_arrow(-6.9 + 0j, -5.55 + 0j, 12).set_z_index(6)
        with self.narrate("It is like pushing a huge rug one step. It has moved, but it still covers almost the same floor.") as dur:
            self.play(FadeIn(planks), FadeIn(joints), FadeIn(carpet), run_time=0.7)
            self.play(FadeIn(push), run_time=0.3)
            self.add(was)
            self.play(carpet.animate.shift(RIGHT * 1.2), push.animate.shift(RIGHT * 1.2), run_time=1.3)
            self.wait(max(0.1, dur * 0.56 - 2.3))
            self.play(FadeIn(over), FadeIn(both), run_time=0.7)
        self.clear(how="blur")
        # the hats in both
        mid_ = shared(giant, d)
        hot = Paper(mid_, lambda i: mix(PANEL, SLIDE, 0.5), sw=1.2, **g).set_z_index(2)
        n1 = strip(T("old giant group", 25, INK, BOLD), pad=0.16).move_to([-5.1, -0.4, 0]).set_z_index(9)
        n2 = strip(T("new giant group", 25, SLIDE, BOLD), pad=0.16).move_to([5.1, -0.4, 0]).set_z_index(9)
        no = strip(T("in two giant groups at once: can never happen", 30, SLIDE, BOLD)).move_to([0, 2.95, 0]).set_z_index(10)
        with self.narrate("So look at the hats in the middle. They would be in the old giant group, and in the new one too. "
                          "Two groups of the same size. And that can never happen.") as dur:
            big.put(**g)
            self.play(FadeIn(big), FadeIn(edge), FadeIn(move), run_time=0.6)
            self.play(FadeIn(hot), run_time=0.7)
            self.wait(max(0.1, dur * 0.26 - 1.3))
            self.play(FadeIn(n1), Indicate(edge, color=INK, scale_factor=1.0), run_time=0.7)
            self.wait(max(0.1, dur * 0.2 - 0.7))
            self.play(FadeIn(n2), run_time=0.5)
            self.wait(max(0.1, dur * 0.28 - 0.5))
            self.play(FadeIn(no, scale=0.95), run_time=0.5)
        self.beat()
        # a longer slide, a bigger group
        far = d / abs(d) * 58
        z = {"u": 0.037, "c": middle(range(1156)) + far / 2, "at": 0.5 - 0.35j}
        arrow = Slide(middle(giant) - 15, d, sw=11, **g).set_z_index(8)
        whole = Paper(range(1156), lambda i: GIANT if i < 169 else ManimColor(PANEL), sw=0.7, **g)
        wedge, wmove = Rim([range(1156)], sw=7, **g).set_z_index(3), Rim([range(1156)], color=SLIDE, sw=8, **g).set_z_index(7)
        whot = Paper(shared(list(range(1156)), far), lambda i: mix(PANEL, SLIDE, 0.5), sw=0.7, **z).set_z_index(2)
        t1 = strip(T("a longer slide", 28, SLIDE, BOLD)).move_to([-4.9, 2.85, 0]).set_z_index(9)
        t2 = strip(T("a bigger group: stuck again", 28, INK, BOLD)).set_z_index(9)
        t2.move_to([-6.7 + t2.width / 2, 2.85, 0])
        with self.narrate("Would a longer slide help? No. There is always a bigger group, and it gets stuck in the same way.") as dur:
            self.play(FadeOut(VGroup(hot, n1, n2, no)), FadeIn(arrow), FadeIn(t1), run_time=0.5)
            self.play(move.to(d=far), arrow.to(step=far), run_time=max(1.2, dur * 0.2))
            self.play(FadeIn(whole), FadeOut(move), FadeOut(big), FadeOut(t1), run_time=0.4)
            self.add(wedge)
            self.play(*[m.to(**z) for m in (whole, wedge, edge, arrow)], run_time=1.5)
            wmove.put(**z)
            self.add(wmove)
            self.play(wmove.to(d=far), FadeIn(t2), run_time=1.2)
            self.play(FadeIn(whot), run_time=0.5)
        self.clear(how="blur")
        # the slide breaks
        c0 = self.home
        ground = Paper(seen(0.3, c=c0), by_turn, sw=2, u=0.3, c=c0)
        p, q = -4.2 - 0.9j, 4.0 + 0.8j
        whole = slide_arrow(p, q, 14).set_z_index(4)
        m = (p + q) / 2
        h1 = Line(pt(p), pt(m - 0.12)).set_stroke(SLIDE, 14).set_z_index(4)
        h2 = slide_arrow(m + 0.12, q, 14).set_z_index(4)
        self.play(FadeIn(ground), Create(whole), run_time=0.7)
        with self.narrate("So no slide works. The hats can never repeat.") as dur:
            self.wait(dur * 0.15)
            self.remove(whole)
            self.add(h1, h2)
            self.play(Rotate(h1, -0.35, about_point=pt(p)), Rotate(h2, -0.35, about_point=pt(q)), run_time=0.5)
            self.play(FadeOut(h1, shift=DOWN * 1.2), FadeOut(h2, shift=DOWN * 1.2), run_time=0.6)
            self.play(FadeIn(strip(T("The hats can never repeat", 46, INK, BOLD), pad=0.4).set_z_index(9), scale=0.95), run_time=0.6)
        self.beat()
        self.clear(how="blur")

    # ------------------------------------------------------------------ ending
    def ending(self):
        # a small patch and its nearest twin, found on the floor itself
        key = lambda t, d=0j: (round(t[0].real * 10), round(t[0].imag * 10), t[2], round((t[1] + d).real * 20), round((t[1] + d).imag * 20))
        where = {key(t): i for i, t in enumerate(FLOOR)}
        a, b = 145, 42
        d = FLOOR[b][1] - FLOOR[a][1]
        real = np.array([sum(corners(t)) / 13 for t in FLOOR])
        patch_ = np.array([i for i in range(len(FLOOR)) if abs(real[i] - real[a]) < 7])
        twin = np.array([where[key(FLOOR[i], d)] for i in patch_])  # a KeyError here would mean it is no twin
        assert len(patch_) == 10
        c = (MID[a] + MID[b]) / 2
        u = 0.27
        show = seen(u, c=c)
        ground = Paper(show, by_turn, sw=1.8, u=u, c=c)
        self.play(FadeIn(ground), run_time=0.6)
        lines = lambda rows, op: VMobject().set_points(path(u * (HATS[rows] - c))).set_stroke(SLIDE, 4.5).set_fill(PANEL, op)
        small = lines(patch_, 0.35)
        step = pt(u * (MID[twin[0]] - MID[patch_[0]]))
        sheet = lines(np.array(sorted(set().union(show, *[seen(u, c + w) for w in (9, -9, 9j, -9j, 9 + 9j, -9 + 9j, 9 - 9j, -9 - 9j)]))), 0.0).set_stroke(width=3)
        # slides that do land one hat on another of the same turn, and so look close
        same = [FLOOR[i][1] - FLOOR[a][1] for i in range(len(FLOOR)) if not FLOOR[i][2] and abs(FLOOR[i][0] - FLOOR[a][0]) < 1e-6]
        tries = sorted((w for w in same if 5 < abs(w) < 13), key=abs)
        t1 = min(tries, key=lambda w: abs(w - 7))
        t2 = min(tries, key=lambda w: abs(w - (3 - 8j)))
        land = strip(T("a small piece: a twin", 26, SLIDE, BOLD)).move_to([-4.3, 2.65, 0]).set_z_index(9)
        miss = strip(T("the whole floor: never", 26, SLIDE, BOLD)).move_to([-4.3, 2.65, 0]).set_z_index(9)
        with self.narrate("Back to the floor we started with. Slide a small piece, and you can find its twin. "
                          "But slide the whole floor, and it never matches.") as dur:
            self.wait(dur * 0.12)
            self.play(FadeIn(small), run_time=0.5)
            self.play(small.animate.shift(step), run_time=1.6)
            self.play(FadeIn(land), run_time=0.4)
            self.wait(max(0.1, dur * 0.5 - dur * 0.12 - 2.5))
            self.play(FadeOut(small), FadeOut(land), FadeIn(sheet), run_time=0.5)
            self.play(sheet.animate.shift(pt(u * t1)), run_time=1.0)
            self.play(FadeIn(miss), run_time=0.3)
            self.play(sheet.animate.shift(pt(u * (t2 - t1))), run_time=1.0)
        self.say("Can one shape cover a floor forever, without the pattern ever repeating?", FadeOut(sheet), FadeOut(miss))
        self.play(FadeOut(ground), run_time=0.4)
        low = Paper([i for i in show if (u * (HATS[i] - c)).imag.max() < 0.35], by_turn, sw=1.8, u=u, c=c)
        credit = strip(T("“An aperiodic monotile”, Smith, Myers, Kaplan, Goodman-Strauss, 2024  ·  CC BY 4.0", 16, INK),
                       T("Floor built with the rules of hatviz, © 2023 Craig S. Kaplan, BSD-3-Clause", 16, MUTED), pad=0.16).move_to([0, -1.55, 0]).set_z_index(9)
        self.play(FadeIn(low), FadeIn(credit), run_time=0.6)
        self.question = "Can one shape cover a floor forever,\nwithout the pattern ever repeating?"
        self.outro([], "The authors have put a hat floor online that you can play with. See if you can find a repeat.",
                   next_title="cs.uwaterloo.ca/~csk/hat", next_label="TRY",
                   answer="Yes. The hat does it,\nbecause for every slide you try,\nthere is a group too big to move that way.",
                   answer_tts="Yes. The hat does it, because for every slide you try, there is a group too big to move that way.",
                   keep=[low, credit])
