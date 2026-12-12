"""One frame of a GPU block as an episode in this project would show it (issue #77 section 9.1; experimental,
feature "gpu"): the project's theme and ground, the block (the project's own copy first, then the bundled one) with
the given uniform values at full opacity, and post.gpu's effects, on post.gpu's renderer. It is the "write the
shader, look, fix" loop for agents, without a Manim render. There is no Manim picture: a post layer reads the
ground alone."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

PREVIEWS = Path("build") / "gpu_preview"


@dataclass(frozen=True)
class Preview:
    path: Path  # the PNG
    renderer: str  # the renderer id it was drawn on, such as wgpu:metal#apple-m1
    adapter: str  # the device, its type and API
    layer: str  # under, over or post
    source: Path  # the block's folder: the project's copy or the bundled one


FINAL_FPS = 30  # a final render's frame rate (runner.py), so frame.dt in a preview is what the render sees


def _number(text: str) -> int | float:
    try:
        return int(text)
    except ValueError:
        return float(text)


def parse_values(items: list[str] | None) -> dict[str, float | str | list]:
    """NAME=VALUE strings as uniform values: a number; numbers separated by commas for a vec2 or vec3 (0.5,0.5);
    else the text (a theme role name, such as accent)."""
    values: dict[str, float | str | list] = {}
    for item in items or ():
        name, eq, text = item.partition("=")
        if not eq or not name.strip():
            raise ValueError(f"a value is NAME=VALUE, such as hue=accent or center=0.5,0.5, got {item!r}")
        text = text.strip()
        try:
            values[name.strip()] = [_number(p) for p in text.split(",")] if "," in text else _number(text)
        except ValueError:
            values[name.strip()] = text
    return values


def default_path(root: Path, block: str, time: float) -> Path:
    t = repr(float(time)).removesuffix(".0")  # every digit, so two times never share a file
    return Path(root) / PREVIEWS / f"{block}@{t}s.png"


def preview_block(root: Path, block: str, time: float = 4.0, values: dict | None = None, seed: int = 1,
                  size: tuple[int, int] = (1280, 720), out: Path | None = None) -> Preview:
    """Draw `block` at `time` seconds into the PNG `out` (default build/gpu_preview/<block>@<time>s.png in the
    project at `root`). Raises ValueError for a block, value, time or size the render would refuse, and
    BackendUnavailable when no renderer works or the shader does not compile (its message says which)."""
    from PIL import Image

    from ..blocks import blocks_path
    from ..experimental import require
    from ..kit.gpu import RESERVED, _block, _check_values
    from ..kit.theme import Theme
    from ..project import load_project
    from .compose import Drawing
    from .probe import close_quietly, select
    from .timeline import Layer

    require("gpu", root)
    project = load_project(root)
    if not (time >= 0 and time < 1e6):
        raise ValueError(f"time must be from 0 seconds, got {time!r}")
    w, h = size
    if not (16 <= w <= 4096 and 16 <= h <= 4096):
        raise ValueError(f"size must be from 16x16 to 4096x4096, got {w}x{h}")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2 ** 32:
        raise ValueError(f"seed must be a whole number from 0 to 4294967295, got {seed!r}")
    roots = [d for d in (project.root / "blocks", blocks_path()) if d.is_dir()]
    b, data = _block(block, roots)
    uniforms = list(data.get("uniforms", ()))
    if values and set(values) & RESERVED:
        raise ValueError(f"{min(set(values) & RESERVED)!r} is not a uniform value; the GPU verbs use it")
    start = {u["name"]: u["default"] for u in uniforms if "default" in u}
    start.update(values or {})
    theme = Theme.from_dict(project.theme)
    _check_values(uniforms, start, theme)
    out = Path(out) if out is not None else default_path(project.root, block, time)
    found, backend = select(project.post.gpu.renderer)
    try:
        drawing = Drawing([Layer(block, 0.0, start, True, seed)], theme, backend, roots, (w, h),
                          project.post.gpu.text, project.post.gpu.effects)
        px = drawing.frame(float(time), 1 / FINAL_FPS)
    finally:
        close_quietly(backend)
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(px).save(out)  # (h, w, 3) uint8: RGB
    adapter = getattr(backend, "adapter", "") or found.adapter
    return Preview(out, found.id, adapter, data.get("layer", "under"), b.path)
