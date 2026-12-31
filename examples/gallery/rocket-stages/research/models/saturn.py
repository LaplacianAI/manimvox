"""A simplified Saturn V, in metres, z up, its foot at 0: what the other scripts here build their models from.

Lengths and diameters are NASA SP-4012's (vol. III, table 1-24): stages 42.1, 24.9 and 17.9 m long, 10.1, 10.1 and 6.6 m
across, 111 m in all. Each tank holds the propellant Apollo 11 carried in it (SP-4029), at the density it is stored at."""
import math

import bpy

LB = 0.45359237
LENGTH = {"first": 42.1, "second": 24.9, "third": 17.9, "unit": 0.9}
FOOT = {"first": 0.0, "second": 42.1, "third": 67.0, "unit": 84.9, "ship": 85.8}
WIDE, SLIM = 10.1 / 2, 6.6 / 2
LOADS = {  # tank: (pounds, kilograms in a cubic metre, the tank's radius, the height of its foot in the stage)
    "first fuel": (1_424_889, 810, 4.75, 6.0), "first oxygen": (3_305_786, 1141, 4.75, 20.0),
    "second oxygen": (819_050, 1141, 4.75, 3.2), "second fuel": (158_116, 70.8, 4.75, 7.8),
    "third oxygen": (192_497, 1141, 3.05, 3.6), "third fuel": (43_608, 70.8, 3.05, 6.6)}
_mats = {}


def mat(name, colour, metallic=0.0, rough=0.5, glow=0.0):
    if name not in _mats:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"].inputs
        b["Base Color"].default_value = b["Emission Color"].default_value = (*colour, 1)
        b["Metallic"].default_value, b["Roughness"].default_value = metallic, rough
        b["Emission Strength"].default_value = glow
        _mats[name] = m
    return _mats[name]


WHITE = lambda: mat("white paint", (0.78, 0.78, 0.76), 0, 0.42)
BLACK = lambda: mat("black paint", (0.015, 0.015, 0.018), 0, 0.45)
METAL = lambda: mat("nozzle", (0.22, 0.21, 0.2), 0.9, 0.38)


def node(name, parent=None):
    o = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(o)
    o.parent = parent
    return o


def lathe(name, profile, material, parent, x=0.0, y=0.0, turn=(0, 360), smooth=0.5):
    """The surface that the [radius, height] points of `profile` make as they turn about a vertical through x, y."""
    a, b = (math.radians(t) for t in turn)
    n = max(8, round(128 * (b - a) / (2 * math.pi)))
    whole = turn == (0, 360)
    ring = [a + (b - a) * k / n for k in range(n if whole else n + 1)]
    verts = [(x + r * math.cos(t), y + r * math.sin(t), z) for r, z in profile for t in ring]
    m = len(ring)
    faces = [(i * m + k, i * m + (k + 1) % m, (i + 1) * m + (k + 1) % m, (i + 1) * m + k)
             for i in range(len(profile) - 1) for k in range(m if whole else m - 1)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.materials.append(material)
    o = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(o)
    o.parent = parent
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.shade_smooth_by_angle(angle=smooth)
    o.select_set(False)
    return o


def nozzle(name, x, y, top, long, throat, mouth, parent):
    steps = [(throat + (mouth - throat) * (k / 10) ** 0.6, top - long * k / 10) for k in range(11)]
    return lathe(name, [(throat * 0.8, top + long * 0.25), *steps], METAL(), parent, x, y)


def tank(name, stage, parent):
    """A tank with round ends, as tall as its load needs at its radius."""
    pounds, density, r, foot = LOADS[name]
    z, end = FOOT[stage] + foot, r * 0.35
    tall = pounds * LB / density / (math.pi * r * r) + end * 2 / 3  # the ends hold less than a cylinder would
    dome = [(r * math.sin(t), end * (1 - math.cos(t))) for t in (math.pi / 2 * k / 12 for k in range(13))]
    profile = [(q, z + h) for q, h in dome] + [(q, z + tall - h) for q, h in reversed(dome)]
    fuel = name.endswith("fuel")
    return lathe(name.replace(" ", "_"), profile,
                 mat("fuel", (0.95, 0.36, 0.06), 0, 0.45, 0.35) if fuel else mat("oxygen", (0.98, 0.62, 0.2), 0, 0.45, 0.35),
                 parent, smooth=1.0)


def panels(stage, bands, r, parent):
    """The black quarters of the paint, a hand's breadth proud of the white."""
    for k, (low, high, turns) in enumerate(bands):
        for j, turn in enumerate(turns):
            z = FOOT[stage]
            lathe(f"{stage}_paint{k}{j}", [(r + 0.03, z + low), (r + 0.03, z + high)], BLACK(), parent, turn=turn)


def first(parent, tanks=False):
    s = node("first", parent)
    skin = node("first_skin", s)
    lathe("first_body", [(0, 3.0), (WIDE, 3.0), (WIDE, 42.0), (0, 42.0)], WHITE(), skin)
    panels("first", [(3.0, 9.0, [(0, 90), (180, 270)]), (18.5, 21.0, [(0, 360)]),
                     (34.0, 42.0, [(90, 180), (270, 360)])], WIDE, skin)
    for k in range(4):
        t = math.radians(45 + 90 * k)
        c, d = math.cos(t), math.sin(t)
        lathe(f"fairing{k}", [(0.1, 9.5), (1.3, 5.0), (1.75, 1.0), (0, 1.0)], WHITE(), skin, c * 4.6, d * 4.6)
        mesh = bpy.data.meshes.new(f"fin{k}")
        flat = [(5.6, 1.2), (8.6, 1.2), (8.6, 2.6), (5.6, 6.6)]
        side = [(-d * 0.14, c * 0.14), (d * 0.14, -c * 0.14)]
        mesh.from_pydata([(q * c + i, q * d + j, z) for i, j in side for q, z in flat], [],
                         [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)])
        mesh.materials.append(WHITE())
        o = bpy.data.objects.new(f"fin{k}", mesh)
        bpy.context.scene.collection.objects.link(o)
        o.parent = skin
        nozzle(f"engine{k}", c * 3.6, d * 3.6, 3.6, 3.6, 0.55, 1.85, s)
    nozzle("engine4", 0, 0, 3.6, 3.6, 0.55, 1.85, s)
    if tanks:
        tank("first fuel", "first", s)
        tank("first oxygen", "first", s)
    return s


def upper(parent, tanks=False):
    """The second and third stages, the instrument unit and the spacecraft."""
    s = node("upper", parent)
    skin, z = node("upper_skin", s), FOOT["second"]
    lathe("second_body", [(WIDE - 0.15, z + 3.0), (WIDE - 0.15, z), (WIDE, z), (WIDE, z + 23.3), (SLIM, z + 24.9)], WHITE(), skin)
    lathe("second_floor", [(0, z + 3.0), (WIDE - 0.15, z + 3.0)], METAL(), skin)
    panels("second", [(0.0, 3.6, [(0, 360)])], WIDE, skin)
    z = FOOT["third"]
    lathe("third_body", [(SLIM, z), (SLIM, z + 18.8)], WHITE(), skin)
    panels("third", [(0.0, 2.2, [(0, 360)]), (14.5, 17.9, [(0, 90), (180, 270)]), (17.9, 18.8, [(0, 360)])], SLIM, skin)
    z = FOOT["ship"]
    lathe("adapter", [(SLIM, z), (1.95, z + 8.5)], WHITE(), skin)
    lathe("service", [(1.95, z + 8.5), (1.95, z + 15.8)], mat("foil", (0.6, 0.6, 0.62), 0.85, 0.32), skin)
    lathe("capsule", [(1.95, z + 15.8), (0.35, z + 19.2), (0.33, z + 21.5), (0.33, z + 24.4), (0, z + 25.2)], WHITE(), skin)
    for k in range(4):
        t = math.radians(45 + 90 * k)
        nozzle(f"second_engine{k}", math.cos(t) * 2.7, math.sin(t) * 2.7, FOOT["second"] + 3.0, 2.8, 0.3, 1.0, s)
    nozzle("second_engine4", 0, 0, FOOT["second"] + 3.0, 2.8, 0.3, 1.0, s)
    if tanks:
        for name in ("second oxygen", "second fuel", "third oxygen", "third fuel"):
            tank(name, name.split()[0], s)
    return s


def flame(name, z, long, wide, colours, parent, glow=8):
    """An exhaust that hangs from height z: shells one in another, each fainter, so that its edge is soft. `colours` go
    from the core's to the rim's."""
    f = node(name, parent)
    f.location = (0, 0, z)
    n = 9
    for k in range(n):
        out = k / (n - 1)  # 0 is the core, 1 the rim
        at = out * (len(colours) - 1)
        a, b = colours[int(at)], colours[min(int(at) + 1, len(colours) - 1)]
        colour = tuple(p + (q - p) * (at - int(at)) for p, q in zip(a, b))
        reach, r = long * (0.45 + 0.55 * out), wide * (0.45 + 0.75 * out)
        shell = [(max(0.02, r * (0.85 + 0.5 * q) * (1 - q ** 2.5)), -reach * q) for q in (j / 28 for j in range(29))]
        m = mat(f"{name} {k}", colour, 0, 1, glow * (1 - out) ** 1.5 + glow * 0.15)
        m.node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value = 0.55 * (1 - out) ** 1.3 + 0.07
        lathe(f"{name}_{k}", shell, m, f, smooth=1.0)
    return f


KEROSENE = [(1.0, 0.86, 0.6), (1.0, 0.62, 0.22), (1.0, 0.27, 0.04)]
HYDROGEN = [(0.8, 0.9, 1.0), (0.35, 0.55, 1.0), (0.12, 0.2, 0.7)]
