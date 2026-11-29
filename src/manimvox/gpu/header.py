"""The fixed WGSL header every GPU shader gets, and the byte packing of its uniform buffers (issue #77, section 4.3).

A block writes one function, `fn shade(uv: vec2<f32>) -> vec4<f32>` (premultiplied linear RGBA, uv from the top left).
The runtime adds the structs, the bindings, a fullscreen vertex stage and a fragment stage that composites the Manim
frame under or over the block's colour and encodes the result to sRGB. Nothing here imports `wgpu` or `playwright`.

Bindings, group 0: 0 `frame`, 1 `theme`, 2 `params`, 3 `manim_tex` (the Manim frame, straight sRGB RGBA, same size as
the target; only when a Manim frame is given).
"""
from __future__ import annotations

import math
import re
import struct

from ..kit.theme import DEFAULTS
from .theme import THEME_BYTES, WGSL_STRUCT, ThemeUniform

FRAME_BYTES = 48  # time, dt, res (16) | stage (16) | seed + 3 pad (16)
LAYERS = ("under", "over", "post")
UNIFORM_TYPES = {  # type -> (WGSL type, alignment, size)
    "f32": ("f32", 4, 4),
    "i32": ("i32", 4, 4),
    "vec2": ("vec2<f32>", 8, 8),
    "vec3": ("vec3<f32>", 16, 12),
    "role": ("vec4<f32>", 16, 16),  # a theme role name, packed as its linear colour
    "color": ("vec4<f32>", 16, 16),  # same as role: only a role name, never hex
}
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
F32_MAX = 3.4028234663852886e38
I32_MIN, I32_MAX = -(2**31), 2**31 - 1
_RANGED = ("f32", "i32", "vec2", "vec3")  # the types that take `min` and `max`

FRAME_STRUCT = (
    "struct Frame {\n"
    "  time: f32,\n  dt: f32,\n  res: vec2<f32>,\n"
    "  stage: vec4<f32>,\n"
    "  seed: u32,\n  _pad0: u32,\n  _pad1: u32,\n  _pad2: u32,\n}\n"
)

VERTEX_STAGE = """\
struct VsOut {
  @builtin(position) pos: vec4<f32>,
  @location(0) uv: vec2<f32>,
}

@vertex
fn vs_main(@builtin(vertex_index) i: u32) -> VsOut {
  // one triangle that covers the target; uv (0, 0) is the top left
  let p = vec2<f32>(f32((i << 1u) & 2u), f32(i & 2u));
  var o: VsOut;
  o.pos = vec4<f32>(p * 2.0 - 1.0, 0.0, 1.0);
  o.uv = vec2<f32>(p.x, 1.0 - p.y);
  return o;
}
"""

COLOR_FUNCS = """\
fn srgb_to_linear(c: vec3<f32>) -> vec3<f32> {
  return select(pow((c + 0.055) / 1.055, vec3<f32>(2.4)), c / 12.92, c <= vec3<f32>(0.04045));
}

fn linear_to_srgb(c: vec3<f32>) -> vec3<f32> {
  let x = clamp(c, vec3<f32>(0.0), vec3<f32>(1.0));
  return select(1.055 * pow(x, vec3<f32>(1.0 / 2.4)) - 0.055, x * 12.92, x <= vec3<f32>(0.0031308));
}
"""

_MANIM_TEX = "@group(0) @binding(3) var manim_tex: texture_2d<f32>;\n"


def _validate_uniforms(uniforms: list[dict]) -> None:
    seen = set()
    for u in uniforms:
        name, typ = u.get("name"), u.get("type")
        if not isinstance(name, str) or not _NAME.match(name):
            raise ValueError(f"uniform name must match {_NAME.pattern}, got {name!r}")
        if name in seen:
            raise ValueError(f"uniform {name!r} is declared twice")
        if typ not in UNIFORM_TYPES:
            raise ValueError(f"uniform {name!r}: type {typ!r} is not one of {', '.join(UNIFORM_TYPES)}")
        if typ in ("role", "color") and "default" in u and not (
                isinstance(u["default"], str) and u["default"] in DEFAULTS):
            raise ValueError(f"uniform {name!r}: default {u['default']!r} is not a theme role "
                             f"(one of {', '.join(DEFAULTS)})")
        for key in ("min", "max"):
            if key in u:
                if typ not in _RANGED:
                    raise ValueError(f"uniform {name!r}: {key} only applies to f32, i32, vec2 and vec3, not {typ}")
                if not _is_number(u[key]):
                    raise ValueError(f"uniform {name!r}: {key} must be a finite number, got {u[key]!r}")
                try:
                    _f32(u[key], key)
                except ValueError as e:
                    raise ValueError(f"uniform {name!r}: {e}") from None
        if "min" in u and "max" in u and u["min"] > u["max"]:
            raise ValueError(f"uniform {name!r}: min {u['min']!r} is above max {u['max']!r}")
        seen.add(name)


def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _f32(x, what: str = "value") -> float:
    """A finite number that fits a float32, as a float. Raises ValueError otherwise."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise ValueError(f"{what} must be a number, got {x!r}")  # noqa: TRY004 - callers promise ValueError
    try:
        f = float(x)
    except OverflowError:
        raise ValueError(f"{what} {x!r} is too large for a 32-bit float") from None
    if not math.isfinite(f):
        raise ValueError(f"{what} must be finite, got {x!r}")
    if abs(f) > F32_MAX:
        raise ValueError(f"{what} {x!r} is too large for a 32-bit float (limit {F32_MAX:.4g})")
    return f


def _in_range(u: dict, x: float) -> None:
    lo, hi = u.get("min"), u.get("max")
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        span = f"{lo if lo is not None else '-inf'} to {hi if hi is not None else 'inf'}"
        raise ValueError(f"{x:g} is outside the allowed range {span}")


def _layout(uniforms: list[dict]) -> tuple[list[tuple[dict, int]], int]:
    """Byte offset of every uniform in the `Params` struct and the struct's size (a multiple of 16)."""
    offset, out = 0, []
    for u in uniforms:
        _, align, size = UNIFORM_TYPES[u["type"]]
        offset = -(-offset // align) * align
        out.append((u, offset))
        offset += size
    return out, max(16, -(-offset // 16) * 16)


def params_struct(uniforms: list[dict]) -> str:
    """The WGSL `Params` struct for a block's `uniforms` (an empty list gets one padding vec4)."""
    _validate_uniforms(uniforms)
    if not uniforms:
        return "struct Params {\n  _pad: vec4<f32>,\n}\n"
    return "struct Params {\n" + "".join(f"  {u['name']}: {UNIFORM_TYPES[u['type']][0]},\n" for u in uniforms) + "}\n"


def params_size(uniforms: list[dict]) -> int:
    """Size in bytes of the `Params` buffer for these uniforms."""
    _validate_uniforms(uniforms)
    return _layout(uniforms)[1]


def pack_params(uniforms: list[dict], values: dict | None = None, theme: ThemeUniform | None = None) -> bytes:
    """Pack `Params`. A missing value takes the uniform's `default`; a `role` or `color` value is a theme role name.

    Raises ValueError for an unknown name, a bad value (not a number, nan or inf, too large for float32 or int32,
    outside the uniform's `min`/`max`, which are enforced and never clamped), a role that is not in the theme, or a
    role without a theme.
    """
    _validate_uniforms(uniforms)
    values = dict(values or {})
    unknown = set(values) - {u["name"] for u in uniforms}
    if unknown:
        raise ValueError(f"unknown uniform(s) {', '.join(sorted(unknown))}")
    placed, size = _layout(uniforms)
    buf = bytearray(size)
    for u, off in placed:
        name, typ = u["name"], u["type"]
        v = values.get(name, u.get("default"))
        try:
            if typ == "f32":
                f = _f32(v)
                _in_range(u, f)
                struct.pack_into("<f", buf, off, f)
            elif typ == "i32":
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    raise ValueError(f"needs an integer, got {v!r}")
                if isinstance(v, float) and not (math.isfinite(v) and v.is_integer()):
                    raise ValueError(f"needs an integer, got {v!r}")
                if not I32_MIN <= v <= I32_MAX:
                    raise ValueError(f"{v!r} does not fit a 32-bit integer")
                _in_range(u, v)
                struct.pack_into("<i", buf, off, int(v))
            elif typ in ("vec2", "vec3"):
                n = 2 if typ == "vec2" else 3
                if isinstance(v, (str, bytes)) or not hasattr(v, "__len__") or len(v) != n:
                    raise ValueError(f"needs {n} numbers")
                xs = [_f32(x, "component") for x in v]
                for x in xs:
                    _in_range(u, x)
                struct.pack_into(f"<{n}f", buf, off, *xs)
            else:
                if not isinstance(v, str):
                    raise ValueError("needs a theme role name")
                if theme is None:
                    raise ValueError("needs a theme to resolve the role")
                struct.pack_into("<4f", buf, off, *theme.color(v))
        except (TypeError, ValueError, OverflowError, struct.error) as e:
            raise ValueError(f"uniform {name!r} ({typ}): {e}") from e
    return bytes(buf)


def pack_frame(time: float, dt: float, res: tuple[int, int], stage: tuple[float, float, float, float],
               seed: int = 0) -> bytes:
    """The `Frame` uniform buffer (48 bytes). `time` comes only from here and `seed` is the only source of randomness."""
    if not 0 <= seed < 2**32:
        raise ValueError(f"seed must fit an unsigned 32-bit integer, got {seed}")
    out = struct.pack("<2f 2f 4f I 3I", time, dt, float(res[0]), float(res[1]), *stage, seed, 0, 0, 0)
    assert len(out) == FRAME_BYTES
    return out


def header(uniforms: list[dict] | None = None, with_manim: bool = False) -> str:
    """Structs, bindings and colour helpers, without a vertex or fragment stage."""
    text = FRAME_STRUCT + WGSL_STRUCT + params_struct(uniforms or [])
    text += "@group(0) @binding(0) var<uniform> frame: Frame;\n@group(0) @binding(1) var<uniform> theme: Theme;\n"
    text += "@group(0) @binding(2) var<uniform> params: Params;\n"
    if with_manim:
        text += _MANIM_TEX
    return text + "\n" + COLOR_FUNCS


def build_shader(body: str, layer: str = "under", uniforms: list[dict] | None = None, with_manim: bool = False) -> str:
    """The whole module: header, the block's `shade`, the vertex stage and a compositing `fs_main`.

    `under`: the block, then the Manim frame over it. `over`: the Manim frame, then the block over it. `post`: the
    block's `shade` result replaces the frame (it reads `manim_tex` itself; needs a Manim frame). Without a Manim
    frame the block's colour is the output. The output is straight-alpha sRGB, ready to read back as RGBA8.
    """
    if layer not in LAYERS:
        raise ValueError(f"layer must be one of {', '.join(LAYERS)}, got {layer!r}")
    if layer == "post" and not with_manim:
        raise ValueError("a post layer reads the Manim frame, so one must be given")
    if "fn shade(" not in body:
        raise ValueError("the shader must define fn shade(uv: vec2<f32>) -> vec4<f32>")
    if layer == "post":
        comp = "  let c = layer;\n"
    elif with_manim:
        comp = ("  let t = textureLoad(manim_tex, vec2<i32>(in.pos.xy), 0);\n"
                "  let manim = vec4<f32>(srgb_to_linear(t.rgb) * t.a, t.a);\n"
                + ("  let c = manim + layer * (1.0 - manim.a);\n" if layer == "under"
                   else "  let c = layer + manim * (1.0 - layer.a);\n"))
    else:
        comp = "  let c = layer;\n"
    frag = ("\n@fragment\nfn fs_main(in: VsOut) -> @location(0) vec4<f32> {\n"
            "  let layer = shade(in.uv);\n" + comp +
            "  let a = max(c.a, 1e-6);\n"
            "  return vec4<f32>(linear_to_srgb(select(vec3<f32>(0.0), c.rgb / a, c.a > 0.0)), clamp(c.a, 0.0, 1.0));\n}\n")
    return header(uniforms, with_manim) + "\n" + VERTEX_STAGE + "\n" + body.rstrip() + "\n" + frag


assert THEME_BYTES % 16 == 0
