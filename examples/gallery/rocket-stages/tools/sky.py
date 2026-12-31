"""The sky behind the separation shot: stars, and the edge of the Earth before dawn, as far below eye level as it is from
68 km up (8.3 degrees), about where Apollo's first stage was dropped (NASA). An illustration, not a photograph.

    blender -b --factory-startup --python tools/sky.py
"""
import math
from pathlib import Path

import bpy
import numpy as np

W, H, UP = 8192, 4096, 68.0
dip = math.degrees(math.acos(6371 / (6371 + UP)))
rng = np.random.default_rng(11)
rows = (np.arange(H) + 0.5) / H * 180 - 90 + dip  # degrees above the edge, from the bottom row up
sky = np.zeros((H, 3))
air = np.where(rows > 0, np.exp(-np.maximum(rows, 0) / 0.55), 0)[:, None]
haze = np.where(rows > 0, np.exp(-np.maximum(rows, 0) / 2.4), 0)[:, None]
sky += air * [0.30, 0.52, 0.95] * 1.1 + haze * [0.012, 0.045, 0.14]
glow = np.exp(-((rows - 0.12) / 0.16) ** 2)[:, None] * [1.0, 0.55, 0.22] * 0.55
sea = np.where(rows <= 0, np.exp(rows / 3.2), 0)[:, None] * [0.010, 0.030, 0.075] + np.where(rows <= 0, 1, 0)[:, None] * [0.0012, 0.003, 0.008]
picture = np.repeat((sky + glow + sea)[:, None, :], W, axis=1).astype(np.float32)
# cloud on the sea: a few sizes of soft noise, drawn out along the horizon
low = int(np.searchsorted(rows, 0))
cloud = np.zeros((low, W))
for size in (6, 12, 24, 48):
    grid = rng.random((size * 2 + 1, size * 8 + 1))
    grid[:, -1] = grid[:, 0]
    y, x = np.linspace(0, size * 2, low, endpoint=False), np.linspace(0, size * 8, W, endpoint=False)
    y0, x0 = y.astype(int), x.astype(int)
    fy, fx = ((v - v.astype(int)) for v in (y, x))
    fy, fx = (3 * fy ** 2 - 2 * fy ** 3)[:, None], 3 * fx ** 2 - 2 * fx ** 3
    a = grid[y0][:, x0] * (1 - fx) + grid[y0][:, x0 + 1] * fx
    b = grid[y0 + 1][:, x0] * (1 - fx) + grid[y0 + 1][:, x0 + 1] * fx
    cloud += (a * (1 - fy) + b * fy) * 6 / size
cloud = np.clip((cloud - cloud.mean()) * 2.2, 0, 1)
picture[:low] *= (1 + 1.6 * cloud[..., None]).astype(np.float32)
n = 5200
height = np.degrees(np.arcsin(rng.uniform(math.sin(math.radians(-dip + 1.5)), 1, n)))
y = np.clip(((height + 90) / 180 * H).astype(int), 0, H - 1)
x = rng.integers(0, W, n)
light = (rng.pareto(1.6, n) * 0.07 + 0.05).clip(0, 2.5)
tint = np.array([[0.75, 0.85, 1.0], [1.0, 1.0, 1.0], [1.0, 0.88, 0.72]])[rng.integers(0, 3, n)]
picture[y, x] += (light[:, None] * tint).astype(np.float32)
out = Path("research/assets/sky.exr").resolve()
out.parent.mkdir(parents=True, exist_ok=True)
image = bpy.data.images.new("sky", W, H, float_buffer=True)
image.colorspace_settings.name = "Linear Rec.709"
image.pixels.foreach_set(np.dstack([picture, np.ones((H, W), np.float32)]).ravel())
s = bpy.context.scene.render.image_settings
s.file_format, s.color_depth, s.exr_codec, s.color_mode = "OPEN_EXR", "16", "DWAA", "RGB"
bpy.context.scene.view_settings.view_transform = "Raw"
image.save_render(str(out), scene=bpy.context.scene)
print("saved", out, out.stat().st_size)
