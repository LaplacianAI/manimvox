"""One frame of a GPU block as an episode in this project would show it (issue #77 section 9.1; experimental,
feature "gpu"): the project's theme and ground, the block (the project's own copy first, then the bundled one) with
the given uniform values at full opacity, and post.gpu's effects, on post.gpu's renderer. It is the "write the
shader, look, fix" loop for agents, without a Manim render. There is no Manim picture: a post layer reads the
ground alone."""
from __future__ import annotations

import re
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
    own: bool  # True when it is the project's own copy, in its blocks/ folder
    note: str = ""  # something the render would do differently, such as post.gpu being off


FINAL_FPS = 30  # a final render's frame rate (runner.py), so frame.dt in a preview is what the render sees


_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")


def _number(text: str) -> int | float:
    """A plain decimal number; ValueError for anything else (no underscores, nan or inf)."""
    text = text.strip()
    if not _NUMBER.fullmatch(text):
        raise ValueError(text)
    return float(text) if any(c in text for c in ".eE") else int(text)


def parse_values(items: list[str] | None) -> dict[str, float | str | list]:
    """NAME=VALUE strings as uniform values: a number; numbers separated by commas for a vec2 or vec3 (0.5,0.5);
    else the text (a theme role name, such as accent)."""
    values: dict[str, float | str | list] = {}
    for item in items or ():
        name, eq, text = item.partition("=")
        if not eq or not name.strip():
            raise ValueError(f"a value is NAME=VALUE, such as hue=accent or center=0.5,0.5, got {item!r}")
        text = text.strip()
        if "," in text:  # a vector: every part must be a number
            parts = text.split(",")
            bad = next((p for p in parts if not _NUMBER.fullmatch(p.strip())), None)
            if bad is not None:
                raise ValueError(f"{name.strip()}: {bad.strip()!r} in {text!r} is not a number; a vector is numbers "
                                 "separated by commas, such as 0.5,0.5")
            values[name.strip()] = [_number(p) for p in parts]
            continue
        try:
            values[name.strip()] = _number(text)
        except ValueError:
            values[name.strip()] = text
    return values


def default_path(root: Path, block: str, time: float, values: dict | None = None, seed: int = 1) -> Path:
    """build/gpu_preview/<block>@<time>s.png, with a short hash of the values and seed when any is given, so two
    previews with different values never share a file."""
    t = repr(float(time)).removesuffix(".0")  # every digit, so two times never share a file
    tag = ""
    if values or seed != 1:
        import hashlib
        import json

        key = json.dumps([values or {}, seed], sort_keys=True)
        tag = "-" + hashlib.sha256(key.encode()).hexdigest()[:8]
    return Path(root) / PREVIEWS / f"{block}@{t}s{tag}.png"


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
    time = float(time) + 0.0  # -0.0 is 0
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
    out = Path(out) if out is not None else default_path(project.root, block, time, values, seed)
    if out.suffix.lower() not in Image.registered_extensions():  # before any renderer opens, not after the frame
        raise ValueError(f"{out}: give the image a file type Pillow writes, such as .png")
    # what a render would draw: with post.gpu off, it draws no effects (nor the layer: see the note)
    effects = project.post.gpu.effects if project.post.gpu.enabled else {}
    found, backend = select(project.post.gpu.renderer)
    try:
        drawing = Drawing([Layer(block, 0.0, start, True, seed)], theme, backend, roots, (w, h),
                          project.post.gpu.text, effects)
        px = drawing.frame(float(time), 1 / FINAL_FPS)
    finally:
        close_quietly(backend)
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(px).save(out)  # (h, w, 3) uint8: RGB
    adapter = getattr(backend, "adapter", "") or found.adapter
    own = b.path.resolve().parent == (project.root / "blocks").resolve()
    note = ("" if project.post.gpu.enabled else
            'post.gpu is off in series.json, so draft and render draw no GPU layers or effects yet, and this preview '
            'leaves its effects out; set "post": {"gpu": {"enabled": true}} to use them')
    return Preview(out, found.id, adapter, data.get("layer", "under"), b.path, own, note)
