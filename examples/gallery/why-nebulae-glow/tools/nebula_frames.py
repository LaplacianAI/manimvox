"""Render the nebula's frames for this video on the GPU, in this project's theme.

    uv run python tools/nebula_frames.py OUT_DIR START END [--size 1920x1080] [--fps 30] [--renderer auto]
                                         [--zoom 1] [--fly-to Z --fly-time S] [--time-offset T]

Opens the renderer the GPU probe picks once (manimvox.gpu.probe.select, as `manimvox gpu status` reports it), then
draws one JPEG per frame of shaders/orion.wgsl, a raymarched emission nebula, for the times START..END seconds.
`--zoom` magnifies the view about the Trapezium. `--fly-to Z --fly-time S` zooms from `--zoom` to Z over the first S
seconds with Manim's `smooth` easing, the same curve the episode's own zoom uses, so the stars drawn by Manim and the
GPU's gas stay in step. `--time-offset` shifts the gas's own slow motion, so one clip can continue another.
The frames are a pure function of time and seed: a frame renders the same every run on the same renderer.
Needs the experimental feature "gpu" (on in series.json).
"""
from __future__ import annotations

import argparse
import json
import sys
import time as clock
from pathlib import Path

from manim.utils.rate_functions import smooth
from PIL import Image, ImageFilter

from manimvox.experimental import require
from manimvox.gpu.backend import GpuLayer
from manimvox.gpu.probe import close_quietly, select
from manimvox.gpu.theme import ThemeUniform
from manimvox.kit.theme import Theme

HERE = Path(__file__).resolve().parent.parent
SHADER = HERE / "shaders" / "orion.wgsl"
FX, FY = 0.5773, 0.45625  # the Trapezium in uv: scene point (1.1, 0.35) on Manim's 14.22 x 8 frame
UNIFORMS = (
    {"name": "zoom", "type": "f32", "default": 1.0, "min": 1.0, "max": 8.0},
    {"name": "fx", "type": "f32", "default": FX, "min": 0.0, "max": 1.0},
    {"name": "fy", "type": "f32", "default": FY, "min": 0.0, "max": 1.0},
    {"name": "exposure", "type": "f32", "default": 1.2, "min": 0.1, "max": 8.0},
)


def main(argv: list[str]) -> int:
    a = argparse.ArgumentParser()
    a.add_argument("out")
    a.add_argument("start", type=float)
    a.add_argument("end", type=float)
    a.add_argument("--fps", type=int, default=30)
    a.add_argument("--size", default="1920x1080")
    a.add_argument("--renderer", default="auto")
    a.add_argument("--zoom", type=float, default=1.0)
    a.add_argument("--fly-to", type=float)
    a.add_argument("--fly-time", type=float, default=0.0)
    a.add_argument("--time-offset", type=float, default=0.0)
    o = a.parse_args(argv)
    require("gpu", HERE)
    w, h = (int(v) for v in o.size.split("x"))
    theme = ThemeUniform.from_theme(Theme.from_dict(json.loads((HERE / "series.json").read_text())["theme"]))
    shader = SHADER.read_text(encoding="utf-8")
    out = Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    found, be = select(o.renderer)
    try:
        print(f"renderer: {found.id} ({be.adapter})", flush=True)
        n0, n1 = round(o.start * o.fps), round(o.end * o.fps)
        t_start = clock.perf_counter()
        for n in range(n0, n1):
            t = n / o.fps
            z = o.zoom
            if o.fly_to is not None:
                a_ = 1.0 if o.fly_time <= 0 else min(1.0, t / o.fly_time)
                z = o.zoom + (o.fly_to - o.zoom) * smooth(a_)
            layer = GpuLayer(shader, "under", UNIFORMS, {"zoom": z}, seed=1)
            data = be.render([layer], theme, (w, h), time=t + o.time_offset)
            # a light blur takes out the raymarch's sampling grain; the gas is soft anyway
            img = Image.frombytes("RGBA", (w, h), data).convert("RGB").filter(ImageFilter.GaussianBlur(0.8))
            img.save(out / f"{n:05d}.jpg", quality=92)
        took = clock.perf_counter() - t_start
    finally:
        close_quietly(be)
    print(f"wrote {n1 - n0} frames to {out} in {took:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
