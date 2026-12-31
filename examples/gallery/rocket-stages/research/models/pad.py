"""A launch pad: a platform the rocket stands on, and a red tower beside it."""
import bpy
import saturn
from mathutils import Matrix, Vector


def box(name, at, size, material, parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at)
    o = bpy.context.object
    o.name, o.scale = name, size
    o.data.materials.append(material)
    o.parent = parent
    return o


def bar(a, b, thick, material, parent):
    a, b = Vector(a), Vector(b)
    o = box("bar", (0, 0, 0), (thick, thick, (b - a).length), material, parent)
    o.matrix_world = Matrix.LocRotScale((a + b) / 2, (b - a).to_track_quat("Z", "Y"), (thick, thick, (b - a).length))


grey = saturn.mat("concrete", (0.13, 0.13, 0.135), 0, 0.85)
dark = saturn.mat("steel", (0.07, 0.07, 0.075), 0.4, 0.6)
red = saturn.mat("tower", (0.42, 0.05, 0.03), 0.1, 0.55)
pad = saturn.node("pad")
box("platform", (4, 0, -5.5), (40, 26, 7), dark, pad)
box("mound", (4, 0, -10.5), (52, 40, 3), grey, pad)
for k in range(3):  # what holds it until it goes
    box(f"post{k}", (-7.6 + 15.2 * (k == 1), (k == 2) * 7.6, -0.6), (1.4, 1.4, 3), dark, pad)
tower, x, half, tall = saturn.node("tower", pad), 17.0, 4.2, 116
corners = [(x + i * half, j * half) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
for c in corners:
    bar((*c, -2), (*c, tall), 0.8, red, tower)
for f in range(12):
    low, high = f * tall / 12, (f + 1) * tall / 12
    for a, b in zip(corners, corners[1:] + corners[:1]):
        bar((*a, high), (*b, high), 0.5, red, tower)
        bar((*a, low), (*b, high), 0.35, red, tower)
for z in (30, 58, 79, 97):
    bar((x - half, 0, z), (x - half - (6.5 if z < 60 else 8), 0, z), 1.1, red, tower)
bar((x, 0, tall), (x, 0, tall + 9), 0.35, red, tower)
