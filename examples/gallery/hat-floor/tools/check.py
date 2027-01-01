"""Checks the floor in the video: no gap, no overlap, one group of each size for every hat, and a real slide.

python tools/check.py   (needs nothing but Python; about a second)"""
import cmath
import math
from collections import Counter, defaultdict

from hats import H3, HAT, R3, W, corners, floor, groups, inside

f, g = floor(3), groups(3)
print(len(f), "hats,", sum(t[2] for t in f), "of them flipped")

# The hats are made of kites, six round each point of a triangle grid. Find that grid from the first hat ...
turn = 1j * math.pi / 3


def kites(c, phase, step):
    """The kites of the first hat, if the grid has a point at `c`: probe each one near, in the middle and far out."""
    spots = [(c + step * (u + v * W), k) for u in range(-3, 4) for v in range(-3, 4) for k in range(6)]
    probe = [[inside(HAT, z + r * cmath.exp(1j * (phase + 0.1) + k * turn)) for r in (0.3, 1.0, 1.7)] for z, k in spots]
    return sum(p[1] for p in probe) if all(len(set(p)) == 1 for p in probe) else 0


origin, phase, step = next(
    (c, phase, step)
    for phase, step in ((0, 2j * R3), (math.pi / 6, 2 * R3))
    for c in (i / 2 + 1j * j * H3 for i in range(-8, 13) for j in range(-8, 9))
    if kites(c, phase, step) == 8
)
# ... then count every kite of every hat on it.
covered = Counter()
for t in f:
    outline = corners(t)
    m = (sum(outline) / 13 - origin) / step
    v0 = m.imag / H3
    u0 = m.real - v0 / 2
    mine = [
        (u, v, k)
        for u in range(math.floor(u0) - 2, math.ceil(u0) + 3)
        for v in range(math.floor(v0) - 2, math.ceil(v0) + 3)
        for k in range(6)
        if inside(outline, origin + step * (u + v * W) + 0.95 * cmath.exp(1j * phase + k * turn))
    ]
    assert len(mine) == 8, "a hat is eight whole kites"
    covered.update(mine)
assert len(covered) == 8 * len(f) and max(covered.values()) == 1, "two hats overlap"
print(len(covered), "kites, each covered once")

# The outline of the floor is one closed loop, so there is no hole inside it.
ends = Counter()
for u, v, k in covered:
    c, d = origin + step * (u + v * W), cmath.exp(1j * phase + k * turn)
    a, b = cmath.exp(-turn / 2), cmath.exp(turn / 2)
    p = [(round(z.real * 50), round(z.imag * 50)) for z in (c, c + R3 * d * a, c + 2 * d, c + R3 * d * b)]
    ends.update(frozenset(e) for e in zip(p, p[1:] + p[:1]))
rim = defaultdict(list)
for e, n in ends.items():
    if n == 1:
        a, b = e
        rim[a].append(b)
        rim[b].append(a)
start = next(iter(rim))
seen, todo = {start}, [start]
while todo:
    for z in rim[todo.pop()]:
        if z not in seen:
            seen.add(z)
            todo.append(z)
assert len(seen) == len(rim), "the floor has a hole"
print("no hole")

# Groups inside groups.
assert len(g) == len(f) and all(len(x) == 4 for x in g)
for k, name in enumerate(("small groups", "bigger groups", "giant groups")):
    home = {}
    for x in g:
        assert home.setdefault(x[k], x[k + 1]) == x[k + 1], "a group lies in one bigger group"
    print(len(home), name, "of", len({x[k][0] for x in g}), "kinds; every hat is in exactly one")

# The slide of chapter 4 lands one small group on another.
old, new = [54, 55, 56, 57], [8, 9, 10, 11]
assert len({g[i][0] for i in old}) == len({g[i][0] for i in new}) == 1
middle = lambda rows: sum(sum(corners(f[i])) for i in rows) / 13 / len(rows)
slide = middle(new) - middle(old)
spots = lambda rows, d=0: sorted((round(z.real * 50), round(z.imag * 50)) for i in rows for z in (c + d for c in corners(f[i])))
assert spots(old, slide) == spots(new)
print(f"the small group lands on its twin, {abs(slide):.1f} away")
