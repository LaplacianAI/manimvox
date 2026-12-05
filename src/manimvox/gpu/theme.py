"""Theme roles packed into the `Theme` uniform of the GPU shader contract (issue #77, sections 4.3 and 5).

Colours go from sRGB hex to linear floats once, here on the CPU. Every role in `kit.theme.DEFAULTS` is packed, in the
order of `DEFAULTS`, so a shader reads `theme.violet` or `theme.code_bg` with no colour of its own.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from ..kit.theme import DEFAULTS, Theme

ROLES: tuple[str, ...] = tuple(DEFAULTS)
GROUND_KIND_IDS = {"none": 0, "solid": 1, "grain": 2, "grid": 3, "paper": 4}  # `theme.ground_kind` in WGSL
FRAME_HEIGHT = 8.0  # Manim's frame in scene units: 8 high, 16:9
FRAME_WIDTH = FRAME_HEIGHT * 16 / 9
THEME_BYTES = (len(ROLES) + 2) * 16  # one vec4 a role, then calm/stroke/ground_kind/ground_amount, then bg_luma + pad


def srgb_to_linear(c: float) -> float:
    """One sRGB channel, 0..1, to linear light."""
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear(hx: str) -> tuple[float, float, float]:
    """`#RRGGBB` to linear (r, g, b), each 0..1. Raises ValueError for anything else."""
    s = str(hx).strip()
    if len(s) != 7 or s[0] != "#":
        raise ValueError(f"colour must be #RRGGBB, got {hx!r}")
    try:
        r, g, b = (int(s[i:i + 2], 16) / 255 for i in (1, 3, 5))
    except ValueError as e:
        raise ValueError(f"colour must be #RRGGBB, got {hx!r}") from e
    return srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b)


def luminance(rgb: tuple[float, float, float]) -> float:
    """Relative luminance of a linear colour (Rec. 709 weights)."""
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def stage_rect(frame_w: float = FRAME_WIDTH, frame_h: float = FRAME_HEIGHT) -> tuple[float, float, float, float]:
    """The kit's safe stage as (u0, v0, u1, v1): left, top, right and bottom in uv, v growing downward from the top."""
    from ..kit.episode import STAGE

    x0, y0, x1, y1 = STAGE  # scene units, y up
    return ((x0 + frame_w / 2) / frame_w, (frame_h / 2 - y1) / frame_h,
            (x1 + frame_w / 2) / frame_w, (frame_h / 2 - y0) / frame_h)


@dataclass(frozen=True)
class ThemeUniform:
    """Everything the `Theme` struct holds. `colors` are linear RGBA, one per role, alpha 1."""

    colors: dict[str, tuple[float, float, float, float]]
    calm: float
    stroke: float
    ground_kind: int
    ground_amount: float
    bg_luma: float  # luminance of `bg`: 0 dark, 1 light; additive glows are wrong on a light background
    stage: tuple[float, float, float, float]  # the safe rectangle in uv; goes into the Frame struct, not Theme

    @classmethod
    def from_theme(cls, theme: Theme) -> ThemeUniform:
        """Pack a kit `Theme`. Raises ValueError when a role is not a #RRGGBB colour."""
        colors = {}
        for role in ROLES:
            try:
                colors[role] = (*hex_to_linear(theme.roles[role]), 1.0)
            except ValueError as e:
                raise ValueError(f"theme role {role!r}: {e}") from e
        ground = theme.ground or {}
        kind = ground.get("kind", "none")
        if kind not in GROUND_KIND_IDS:
            raise ValueError(f"theme ground kind {kind!r} is not one of {', '.join(GROUND_KIND_IDS)}")
        return cls(colors, 1.0 if theme.style == "calm" else 0.0, float(theme.stroke_scale), GROUND_KIND_IDS[kind],
                   float(ground.get("amount", 0.0)), luminance(colors["bg"][:3]), stage_rect())

    def color(self, role: str) -> tuple[float, float, float, float]:
        """The linear colour of a role. Raises ValueError for a name the theme does not have."""
        if role not in self.colors:
            raise ValueError(f"unknown theme role {role!r}; roles are {', '.join(ROLES)}")
        return self.colors[role]

    def pack(self) -> bytes:
        """The `Theme` uniform buffer, std140-compatible: 16 vec4 colours, then 8 floats (288 bytes)."""
        out = b"".join(struct.pack("<4f", *self.colors[r]) for r in ROLES)
        out += struct.pack("<2f I f", self.calm, self.stroke, self.ground_kind, self.ground_amount)
        out += struct.pack("<4f", self.bg_luma, 0.0, 0.0, 0.0)
        assert len(out) == THEME_BYTES
        return out


WGSL_STRUCT = (
    "struct Theme {\n"
    + "".join(f"  {r}: vec4<f32>,\n" for r in ROLES)
    + "  calm: f32,\n  stroke: f32,\n  ground_kind: u32,\n  ground_amount: f32,\n  bg_luma: f32,\n"
    "  _pad0: f32,\n  _pad1: f32,\n  _pad2: f32,\n}\n"
)
