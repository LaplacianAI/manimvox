"""Recorded camera shakes for a shot's `handheld` move (issue #107): how a real camera moved in someone's hand, on a
walk or in a car, from Camera Shakify's CC0 data (shakes.json, which names its source).

Each recording has six channels: the camera's shift along its own right, up and back in metres, then its turn about
those axes in radians. In the file each channel is about its own mean, so a shake never moves the framing, and holds
whole numbers of `unit`; an empty one stays still. The last frame leads back to the first, so a long move loops."""
from __future__ import annotations

import functools
import json
import math
from pathlib import Path

DATA = Path(__file__).with_name("shakes.json")
DEFAULT = "closeup"
SHAKES = {  # gentlest first
    "faint": "barely there, a camera held almost still",
    "wedding": "a smooth hand, drifting slowly",
    "closeup": "a careful hand on a close-up, slow and small",
    "spaceship": "a steady rumble, as in a cockpit",
    "car": "out of a car's window, jolts from the road",
    "walk": "footsteps, the camera bobbing and swaying",
    "run": "running with the camera, hard and quick",
    "investigation": "a searching look around, large slow sweeps",
    "bike": "a bike on gravel, violent rattling",
}
DISTANCE = 3.0  # metres from the subject the recordings are taken as shot at: a shot's models can be any real size


@functools.cache
def _recordings() -> tuple[float, dict[str, list[list[float]]]]:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    return data["fps"], {k: [[v * data["unit"] for v in ch] for ch in s["channels"]]
                         for k, s in data["shakes"].items()}


def shake_at(name: str, seconds: float) -> list[float]:
    """The recording `seconds` after it starts, looped: [right, up, back] as shares of the camera's distance, then
    the turns about those axes in degrees. By time and smooth between its frames (Catmull-Rom), so any frame rate
    sees the same shake."""
    fps, recordings = _recordings()
    k = math.floor(seconds * fps)
    u = seconds * fps - k
    out = []
    for axis, ch in enumerate(recordings[name]):
        if not ch:
            out.append(0.0)
            continue
        a, b, c, d = (ch[(k + j) % len(ch)] for j in (-1, 0, 1, 2))
        v = b + u * (c - a + u * (2 * a - 5 * b + 4 * c - d + u * (3 * (b - c) + d - a))) / 2
        out.append(v / DISTANCE if axis < 3 else math.degrees(v))
    return out
