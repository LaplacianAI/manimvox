"""What the launch's clouds come off, after film of real ones: the exhaust strikes the pad under the engines, a trench
throws it out low on both sides, and it rolls along the ground and rises only once it is clear of the rocket. Each puff
is a flat disc that leaves the pad's edge and runs out slower and slower, then starts again; the smoke they leave is
what is seen. The fire at the pad and in the mouths of the trench lights the clouds from inside."""
import math
import random

import bpy
import saturn

RATE, LAST, OUT, TRIP = 30, 12, 76, 1.3
random.seed(4)
bpy.context.scene.render.fps = RATE
top = saturn.node("blast")
dark = saturn.mat("scorched", (0.05, 0.045, 0.04), 0, 0.9)
fire = saturn.mat("fire", (1.0, 0.56, 0.18), 0, 1, 170)
glow = saturn.mat("glow", (1.0, 0.4, 0.09), 0, 1, 75)
lights = saturn.node("lights", top)
saturn.lathe("splash", [(0, -1.2), (6, -1.35), (11, -1.85), (0, -1.95)], fire, lights)
for side in (-1, 1):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(4 + side * 30, 0, -11.2))
    o = bpy.context.object
    o.name, o.scale, o.parent = f"mouth{side}", (18, 13, 0.8), lights
    o.data.materials.append(glow)
clouds = saturn.node("clouds", top)
clip = bpy.data.actions.new("Blast")
puffs = []
for k in range(34):
    size = random.uniform(2.6, 4.6)
    puff = saturn.lathe(f"puff{k}", [(0, 0.2), (size, 0.2), (size, 0), (0, 0)], dark, clouds)
    puff.animation_data_create().action = clip
    lean = 0.28 + random.gauss(0, 0.3)  # a little to the back, so the clouds do not veil the rocket
    puffs.append((puff, lean if k % 2 else math.pi - lean, OUT * random.uniform(0.7, 1.0), k / 34 * TRIP))
for n in range(0, LAST * RATE + 1, 2):
    for puff, way, far, late in puffs:
        q = ((n / RATE + late) % TRIP) / TRIP
        r = 25 + (far - 25) * (1 - (1 - q) ** 2)
        if n / RATE < 0.9:  # the first of it has yet to get that far
            r = min(r, 25 + (far - 25) * n / RATE / 0.9)
        puff.location = (4 + r * math.cos(way), r * math.sin(way), -11.0)
        puff.keyframe_insert("location", frame=n)
