"""The whole rocket as it lifts off: it climbs at 1.55 m/s2, as its thrust (33.36 MN, SP-4012) and its weight on the pad
(2,938 t, SP-4029) give, from 1.5 s in, and its flame grows as it leaves the pad."""
import math

import bpy
import saturn

RATE, HOLD, CLIMB, LAST = 30, 1.5, 1.55, 12
bpy.context.scene.render.fps = RATE
rocket = saturn.node("rocket")
s = saturn.first(rocket)
saturn.upper(rocket)
flame = saturn.flame("flame", 0.6, 60, 5.4, saturn.KEROSENE, s, glow=95)
clip = bpy.data.actions.new("Launch")  # one action for them all, or each would be an animation of its own
for o in (rocket, flame):
    o.animation_data_create().action = clip
for n in range(0, LAST * RATE + 1, 3):
    up = 0.5 * CLIMB * max(0.0, n / RATE - HOLD) ** 2
    rocket.location.z = up
    rocket.keyframe_insert("location", frame=n)
    # no longer than the room there is under it, and never quite still
    flame.scale = (1, 1, min(1.0, (up + 6) / 60) * (1 + 0.05 * math.sin(n * 1.7)))
    flame.keyframe_insert("scale", frame=n)
