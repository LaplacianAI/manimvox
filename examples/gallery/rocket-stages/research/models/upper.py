"""What flies on: the second and third stages and the ship. Its engines light 0.7 s into its clip, and the flame grows
no faster than the gap to the stage that falls away under it: to the solver a flame is as solid as any model."""
import math

import bpy
import saturn

RATE, LONG = 30, 26
bpy.context.scene.render.fps = RATE
s = saturn.upper(None)
flame = saturn.flame("flame", saturn.FOOT["second"] + 0.4, LONG, 3.6, saturn.HYDROGEN, s)
flame.animation_data_create().action = bpy.data.actions.new("Ignite")
for n in range(0, 8 * RATE + 1, 3):
    t = n / RATE
    size = 0.001 if t < 0.7 else min(1.0, 0.7 * 9.81 / 2 * t * t / LONG) * (1 + 0.03 * math.sin(n * 1.9))
    wide = 0.001 if t < 0.7 else min(1.0, 0.45 + 0.55 * (t - 0.7) / 0.8)
    flame.scale = (wide, wide, size)
    flame.keyframe_insert("scale", frame=n)
