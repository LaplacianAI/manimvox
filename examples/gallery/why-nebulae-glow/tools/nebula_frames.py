"""Render frames of the nebula-bg GPU block for this video, in this project's theme.

    uv run python tools/nebula_frames.py OUT_DIR START END [--fps 30] [--size 960x540] [--renderer auto]

Opens the renderer the GPU probe picks once (manimvox.gpu.probe.select, as `manimvox gpu status` reports it), then
draws one JPEG per frame for the times START..END seconds. The shader is a pure function of time and seed, so frame
N is the same on every run on the same renderer. Needs the experimental feature "gpu" (on in series.json).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image

from manimvox.experimental import require
from manimvox.gpu.backend import GpuLayer
from manimvox.gpu.probe import close_quietly, select
from manimvox.gpu.spike import block_layer
from manimvox.gpu.theme import ThemeUniform
from manimvox.kit.theme import Theme

HERE = Path(__file__).resolve().parent.parent
VALUES = {"intensity": 0.45, "hue": "accent", "drift": 0.35}  # hydrogen red, a slow drift


def main(argv: list[str]) -> int:
    a = argparse.ArgumentParser()
    a.add_argument("out")
    a.add_argument("start", type=float)
    a.add_argument("end", type=float)
    a.add_argument("--fps", type=int, default=30)
    a.add_argument("--size", default="960x540")
    a.add_argument("--renderer", default="auto")
    o = a.parse_args(argv)
    require("gpu", HERE)
    w, h = (int(v) for v in o.size.split("x"))
    base = block_layer("nebula-bg")
    layer = GpuLayer(base.shader, base.layer, base.uniforms, VALUES, seed=base.seed)
    theme = ThemeUniform.from_theme(Theme.from_dict(json.loads((HERE / "series.json").read_text())["theme"]))
    out = Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    found, be = select(o.renderer)
    try:
        print(f"renderer: {found.id} ({be.adapter})", flush=True)
        n0, n1 = round(o.start * o.fps), round(o.end * o.fps)
        for n in range(n0, n1):
            data = be.render([layer], theme, (w, h), time=n / o.fps)
            Image.frombytes("RGBA", (w, h), data).convert("RGB").save(out / f"{n:05d}.jpg", quality=92)
    finally:
        close_quietly(be)
    print(f"wrote {n1 - n0} frames to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
