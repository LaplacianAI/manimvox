"""Floors of hats, from the paper's clusters (H, T, P, F) and their supertiles (Figures 2.5 to 2.7).

The placement rules follow hatviz by Craig S. Kaplan, one of the paper's authors (BSD-3-Clause,
github.com/isohedral/hatviz). Every hat is then put on whole-number grid points, so what the video shows can be
checked exactly: `python tools/check.py` prints the checks.
"""

import cmath
import math
from collections import defaultdict

R3 = math.sqrt(3)
H3 = R3 / 2
W = cmath.exp(1j * math.pi / 3)
HAT = [
    x + 0.5 * y + 1j * H3 * y
    for x, y in (
        (0, 0),
        (-1, -1),
        (0, -2),
        (2, -2),
        (2, -1),
        (4, -2),
        (5, -1),
        (4, 0),
        (3, 0),
        (2, 2),
        (0, 3),
        (0, 2),
        (-1, 2),
    )
]  # its corners, long sides sqrt 3, short 1


# a placement is z -> a z + b, or a conj(z) + b when m is True
def mul(p, q):
    a, b, m = p
    c, d, n = q
    return (a * (c.conjugate() if m else c), a * (d.conjugate() if m else d) + b, m != n)


def put(p, z):
    return p[0] * (z.conjugate() if p[2] else z) + p[1]


def two(p1, q1, p2, q2):
    a = (q2 - p2) / (q1 - p1)
    return (a, p2 - a * p1, False)


ONE = (1 + 0j, 0j, False)


class Tile:
    def __init__(s, shape, kids=(), name=""):
        s.shape, s.kids, s.name = shape, list(kids), name

    def at(s, n, i):
        t, g = s.kids[n]
        return put(t, g.shape[i])


def hats(tile, t=ONE, out=None):
    """Every hat under `tile`, as (placement, the kind of cluster it is in, that cluster's placement)."""
    out = [] if out is None else out
    for u, g in tile.kids:
        if g is None:
            out.append((mul(t, u), tile.name, t))
        else:
            hats(g, mul(t, u), out)
    return out


def first():
    H = [0, 4, 4.5 + 1j * H3, 2.5 + 5j * H3, 1.5 + 5j * H3, -0.5 + 1j * H3]
    half = lambda a, b=0: (0.5 * a, b, False)
    pair = [(half(1, 1.5 + 1j * H3), None), (half(1 / W, 2j * H3), None)]
    return {
        "H": Tile(
            H,
            [
                (two(HAT[5], HAT[7], H[5], H[0]), None),
                (two(HAT[9], HAT[11], H[1], H[2]), None),
                (two(HAT[5], HAT[7], H[3], H[4]), None),
                (mul((1 + 0j, 2.5 + 1j * H3, False), mul((W**2, 0j, False), (0.5 + 0j, 0j, True))), None),
            ],
            "H",
        ),
        "T": Tile([0, 3, 1.5 + 3j * H3], [(half(1, 0.5 + 1j * H3), None)], "T"),
        "P": Tile([0, 4, 3 + 2j * H3, -1 + 2j * H3], pair, "P"),
        "F": Tile([0, 3, 3.5 + 1j * H3, 3 + 2j * H3, -1 + 2j * H3], pair, "F"),
    }


RULES = [
    "H",
    (0, 0, "P", 2),
    (1, 0, "H", 2),
    (2, 0, "P", 2),
    (3, 0, "H", 2),
    (4, 4, "P", 2),
    (0, 4, "F", 3),
    (2, 4, "F", 3),
    (4, 1, 3, 2, "F", 0),
    (8, 3, "H", 0),
    (9, 2, "P", 0),
    (10, 2, "H", 0),
    (11, 4, "P", 2),
    (12, 0, "H", 2),
    (13, 0, "F", 3),
    (14, 2, "F", 1),
    (15, 3, "H", 4),
    (8, 2, "F", 1),
    (17, 3, "H", 0),
    (18, 2, "P", 0),
    (19, 2, "H", 2),
    (20, 4, "F", 3),
    (20, 0, "P", 2),
    (22, 0, "H", 2),
    (23, 4, "F", 3),
    (23, 0, "F", 3),
    (16, 0, "P", 2),
    (9, 4, 0, 2, "T", 2),
    (4, 0, "F", 3),
]


def patch(s):
    out = Tile(None)
    for r in RULES:
        if r == "H":
            out.kids.append((ONE, s["H"]))
            continue
        if len(r) == 4:
            n = len(out.kids[r[0]][1].shape)
            p, q = out.at(r[0], (r[1] + 1) % n), out.at(r[0], r[1])
            g, i = s[r[2]], r[3]
        else:
            p, q = out.at(r[2], r[3]), out.at(r[0], r[1])
            g, i = s[r[4]], r[5]
        out.kids.append((two(g.shape[i], g.shape[(i + 1) % len(g.shape)], p, q), g))
    return out


def cross(p1, q1, p2, q2):
    d, e = q1 - p1, q2 - p2
    c = lambda a, b: (a.conjugate() * b).imag
    return p1 + d * c(p2 - p1, e) / c(d, e)


def bigger(p):
    e = p.at
    b1, b2 = e(8, 2), e(21, 2)
    rb = b1 + W**-2 * (b2 - b1)
    p72, p252 = e(7, 2), e(25, 2)
    ll = cross(b1, rb, e(6, 2), p72)
    w = (e(6, 2) - ll) / W
    H = [ll, b1, b1 + w, e(14, 2)]
    w /= W
    H += [H[3] - w, e(6, 2)]
    b = H[1] + H[4] - H[5]
    c = b + (H[2] - b) / W

    def make(shape, idx):
        m = sum(shape) / len(shape)
        return Tile([z - m for z in shape], [((t[0], t[1] - m, t[2]), g) for t, g in (p.kids[i] for i in idx)])

    return {
        "H": make(H, (0, 9, 16, 27, 26, 6, 1, 8, 10, 15)),
        "P": make([p72, p72 + b1 - ll, b1, ll], (7, 2, 3, 4, 28)),
        "F": make([b2, e(24, 2), e(25, 0), p252, p252 + ll - b1], (21, 20, 22, 23, 24, 25)),
        "T": make([b, c, H[2]], (11,)),
    }


def floor(level, parts=False):
    """The hats of `H` after `level` rounds, as (a, b, mirrored) in the paper's lengths 1 and sqrt 3. The first 4, 25
    and 169 are the earlier rounds'. With `parts`, also each hat's cluster: (kind, a number per cluster)."""
    s = first()
    for _ in range(level):
        s = bigger(patch(s))
    pl = hats(s["H"])
    a0, b0, _ = next(t for t, _, _ in pl if not t[2])
    out, kinds, ids = {}, {}, {}  # clusters that share an edge both bring the hats on it (Figure 2.8): keep one of each
    for (a, b, m), kind, c in pl:
        a, b = a / a0, (b - b0) / a0
        z = sum(put((a, b, m), h) for h in HAT)
        k = (round(z.real * 10), round(z.imag * 10), m)
        ck = (kind, round(c[1].real * 100), round(c[1].imag * 100), round(cmath.phase(c[0]) * 100))
        if k not in out:
            out[k], kinds[k] = (a, b, m), (kind, ids.setdefault(ck, len(ids)))
    return (list(out.values()), list(kinds.values())) if parts else list(out.values())


def groups(level):
    """For each hat of `floor(level)`, in the same order, its group at every size from the smallest to the whole floor:
    a list of (kind, id). A hat that two neighbouring groups both bring counts for the first, at every size."""
    s = first()
    for _ in range(level):
        s = bigger(patch(s))
        for k, g in s.items():
            g.name = k
    out, _t0 = {}, None

    def walk(tile, t, trail, names):
        for n, (u, g) in enumerate(tile.kids):
            if g is not None:
                walk(g, mul(t, u), trail + (n,), names + (g.name,))
                continue
            a, b, m = mul(t, u)
            z = sum(put((a, b, m), h) for h in HAT)
            out.setdefault(
                (round(z.real * 10), round(z.imag * 10), m), [(names[k], trail[:k]) for k in range(len(trail), -1, -1)]
            )

    f = hats(s["H"])
    a0, b0, _ = next(t for t, _, _ in f if not t[2])
    walk(s["H"], (1 / a0, -b0 / a0, False), (), ("H",))
    return list(out.values())


def corners(t):
    return [put(t, z) for z in HAT]


def sides():
    """(direction 0..11 of 30 degrees, kind) round the hat, the double side as two short ones: kind 0 short, 1 long."""
    out = []
    for p, q in zip(HAT, HAT[1:] + HAT[:1]):
        d = q - p
        n = abs(d)
        k = round(math.degrees(cmath.phase(d)) / 30) % 12
        out += [(k, 1)] if abs(n - R3) < 1e-6 else [(k, 0)] * round(n)
    return out


def tile(a, b):
    """The corners of Tile(a, b): 14 of them, the first at 0."""
    z, out = 0j, []
    for k, long in sides():
        out.append(z)
        z += (b if long else a) * cmath.exp(1j * math.pi * k / 6)
    assert abs(z) < 1e-9
    return out


def lay(f, a, b):
    """Every hat of floor `f` redrawn as Tile(a, b) and kept joined to its neighbours: one list of 14 corners a hat.
    The hat nearest the middle stays where it is. Linear in a and b, so a squash can be drawn from lay(1, 0), lay(0, 1)."""
    key = lambda z: (round(z.real * 1e4), round(z.imag * 1e4))
    turn = lambda t, z: put((t[0], 0j, t[2]), z)
    base, T, by, cs = tile(1, R3), tile(a, b), defaultdict(list), []
    for i, t in enumerate(f):
        A = put(t, HAT[0])
        c = [key(A + turn(t, z)) for z in base]
        cs.append(c)
        for j, k in enumerate(c):
            by[k].append((i, j))
    m = sum(sum(corners(t)) for t in f) / (13 * len(f))
    s = min(range(len(f)), key=lambda i: abs(put(f[i], HAT[0]) - m))
    pos, todo = {s: 0j}, [s]
    while todo:
        i = todo.pop()
        for j, k in enumerate(cs[i]):
            for i2, j2 in by[k]:
                w = pos[i] + turn(f[i], T[j]) - turn(f[i2], T[j2])
                if i2 not in pos:
                    pos[i2] = w
                    todo.append(i2)
                else:
                    assert abs(pos[i2] - w) < 1e-6, "the squashed floor does not close"
    return [[pos[i] + turn(t, z) for z in T] for i, t in enumerate(f)]


def inside(P, z):
    c = False
    for p, q in zip(P, P[1:] + P[:1]):
        if (p.imag > z.imag) != (q.imag > z.imag) and z.real < (q.real - p.real) * (z.imag - p.imag) / (
            q.imag - p.imag
        ) + p.real:
            c = not c
    return c
