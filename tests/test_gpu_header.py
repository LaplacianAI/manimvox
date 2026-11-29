"""GPU spike, no adapter needed: theme packing, WGSL header generation and uniform buffer packing (issue #77)."""
import struct
import subprocess
import sys

import pytest

from manimvox.gpu import header, theme
from manimvox.kit.theme import DEFAULTS, Theme


def _theme(**kw):
    return Theme.from_dict(kw)


def test_every_role_is_packed_in_order():
    t = theme.ThemeUniform.from_theme(_theme())
    assert list(t.colors) == list(DEFAULTS) == list(theme.ROLES)
    assert "code_bg" in t.colors
    assert all(c[3] == 1.0 for c in t.colors.values())


def test_linear_conversion_known_values():
    assert theme.hex_to_linear("#000000") == (0.0, 0.0, 0.0)
    assert theme.hex_to_linear("#FFFFFF") == pytest.approx((1.0, 1.0, 1.0))
    r, g, b = theme.hex_to_linear("#808080")
    assert r == g == b == pytest.approx(0.2158605, abs=1e-6)
    assert theme.srgb_to_linear(0.02) == pytest.approx(0.02 / 12.92)  # the linear segment


@pytest.mark.parametrize("bad", ["", "red", "#FFF", "#GGGGGG", "112233", "#1122334"])
def test_bad_colour_is_refused(bad):
    with pytest.raises(ValueError, match="#RRGGBB"):
        theme.hex_to_linear(bad)


def test_bad_theme_role_names_the_role():
    th = _theme()
    th.roles["violet"] = "purple"
    with pytest.raises(ValueError, match="role 'violet'"):
        theme.ThemeUniform.from_theme(th)


def test_theme_colours_follow_the_theme():
    t = theme.ThemeUniform.from_theme(_theme(accent="#FF0000"))
    assert t.color("accent")[:3] == pytest.approx((1.0, 0.0, 0.0))
    assert t.color("bg")[:3] == pytest.approx(theme.hex_to_linear(DEFAULTS["bg"]))
    with pytest.raises(ValueError, match="unknown theme role"):
        t.color("magenta")


def test_calm_stroke_and_ground():
    std = theme.ThemeUniform.from_theme(_theme())
    assert (std.calm, std.stroke, std.ground_kind, std.ground_amount) == (0.0, 1.0, 0, 0.0)
    calm = theme.ThemeUniform.from_theme(_theme(style="calm", ground={"kind": "grain", "amount": 0.5}))
    assert calm.calm == 1.0
    assert calm.stroke == pytest.approx(0.6)
    assert calm.ground_kind == theme.GROUND_KIND_IDS["grain"]
    assert calm.ground_amount == pytest.approx(0.5)


def test_ground_kinds_match_the_project_parser():
    from manimvox.project import parse_ground

    for kind, ident in theme.GROUND_KIND_IDS.items():
        if kind != "none":
            g = parse_ground({"kind": kind, "amount": 0.3})
            assert theme.ThemeUniform.from_theme(_theme(ground=g)).ground_kind == ident


def test_background_luminance_dark_and_light():
    dark = theme.ThemeUniform.from_theme(_theme())
    light = theme.ThemeUniform.from_theme(_theme(bg="#FFFFFF"))
    assert dark.bg_luma < 0.05
    assert light.bg_luma == pytest.approx(1.0)


def test_stage_rect_is_the_safe_stage_in_uv():
    u0, v0, u1, v1 = theme.stage_rect()
    assert (u0, u1) == pytest.approx((0.5 - 6.6 / theme.FRAME_WIDTH, 0.5 + 6.6 / theme.FRAME_WIDTH))
    assert (v0, v1) == pytest.approx(((4.0 - 3.15) / 8, (4.0 + 3.45) / 8))
    assert 0 < u0 < u1 < 1 and 0 < v0 < v1 < 1


def test_theme_buffer_size_and_content():
    t = theme.ThemeUniform.from_theme(_theme(style="calm"))
    buf = t.pack()
    assert len(buf) == theme.THEME_BYTES == 288 and len(buf) % 16 == 0
    for i, role in enumerate(theme.ROLES):
        assert struct.unpack_from("<4f", buf, i * 16) == pytest.approx(t.colors[role])
    off = len(theme.ROLES) * 16
    calm, stroke, kind, amount, luma = struct.unpack_from("<2f I 2f", buf, off)
    assert (calm, kind, amount) == (1.0, 0, 0.0)
    assert stroke == pytest.approx(0.6) and luma == pytest.approx(t.bg_luma)


def test_wgsl_theme_struct_lists_every_role_once():
    s = theme.WGSL_STRUCT
    for role in theme.ROLES:
        assert s.count(f"  {role}: vec4<f32>,") == 1
    assert "ground_kind: u32" in s and "bg_luma: f32" in s


def test_frame_buffer_is_48_bytes_and_padded():
    buf = header.pack_frame(1.5, 0.04, (1280, 720), (0.1, 0.2, 0.9, 0.8), seed=7)
    assert len(buf) == header.FRAME_BYTES == 48
    assert struct.unpack("<2f 2f 4f I 3I", buf) == pytest.approx(
        (1.5, 0.04, 1280.0, 720.0, 0.1, 0.2, 0.9, 0.8, 7, 0, 0, 0))
    with pytest.raises(ValueError, match="seed"):
        header.pack_frame(0, 0, (1, 1), (0, 0, 1, 1), seed=-1)


def test_frame_struct_matches_the_buffer():
    s = header.FRAME_STRUCT
    for name in ("time: f32", "dt: f32", "res: vec2<f32>", "stage: vec4<f32>", "seed: u32"):
        assert name in s


UNIFORMS = [
    {"name": "intensity", "type": "f32", "default": 0.6},
    {"name": "hue", "type": "role", "default": "violet"},
    {"name": "drift", "type": "f32", "default": 0.2},
    {"name": "offset", "type": "vec2", "default": [1, 2]},
    {"name": "dir", "type": "vec3", "default": [0, 1, 0]},
    {"name": "steps", "type": "i32", "default": 3},
]


def test_params_layout_follows_wgsl_alignment():
    placed, size = header._layout(UNIFORMS)
    assert [(u["name"], off) for u, off in placed] == [
        ("intensity", 0), ("hue", 16), ("drift", 32), ("offset", 40), ("dir", 48), ("steps", 60)]
    assert size == 64 == header.params_size(UNIFORMS)
    assert header.params_size([]) == 16


def test_params_pack_defaults_values_and_roles():
    th = theme.ThemeUniform.from_theme(_theme())
    buf = header.pack_params(UNIFORMS, {"intensity": 0.9, "hue": "accent"}, th)
    assert len(buf) == 64
    assert struct.unpack_from("<f", buf, 0)[0] == pytest.approx(0.9)
    assert struct.unpack_from("<4f", buf, 16) == pytest.approx(th.color("accent"))
    assert struct.unpack_from("<f", buf, 32)[0] == pytest.approx(0.2)
    assert struct.unpack_from("<2f", buf, 40) == (1.0, 2.0)
    assert struct.unpack_from("<3f", buf, 48) == (0.0, 1.0, 0.0)
    assert struct.unpack_from("<i", buf, 60)[0] == 3


@pytest.mark.parametrize("values, match", [
    ({"nope": 1}, "unknown uniform"),
    ({"hue": "magenta"}, "unknown theme role"),
    ({"hue": "#FF00FF"}, "unknown theme role"),
    ({"intensity": "loud"}, "intensity"),
    ({"offset": [1]}, "needs 2 numbers"),
    ({"steps": 1.5}, "integer"),
])
def test_params_pack_refuses_bad_values(values, match):
    th = theme.ThemeUniform.from_theme(_theme())
    with pytest.raises(ValueError, match=match):
        header.pack_params(UNIFORMS, values, th)


@pytest.mark.parametrize("values, match", [
    ({"intensity": float("nan")}, "finite"),
    ({"intensity": float("inf")}, "finite"),
    ({"intensity": -float("inf")}, "finite"),
    ({"intensity": 1e39}, "too large for a 32-bit float"),
    ({"intensity": 10**400}, "too large for a 32-bit float"),
    ({"intensity": True}, "must be a number"),
    ({"intensity": "0.5"}, "must be a number"),
    ({"offset": ["0.5", 0]}, "must be a number"),
    ({"offset": [1, float("nan")]}, "finite"),
    ({"offset": [1e39, 0]}, "too large"),
    ({"offset": "ab"}, "needs 2 numbers"),
    ({"dir": [0, 1, float("inf")]}, "finite"),
    ({"steps": 2**31}, "32-bit integer"),
    ({"steps": -(2**31) - 1}, "32-bit integer"),
    ({"steps": 1e300}, "32-bit integer"),
    ({"steps": float("nan")}, "integer"),
    ({"steps": float("inf")}, "integer"),
    ({"steps": True}, "integer"),
])
def test_params_pack_refuses_non_finite_and_overflowing_values(values, match):
    th = theme.ThemeUniform.from_theme(_theme())
    with pytest.raises(ValueError, match=match) as e:
        header.pack_params(UNIFORMS, values, th)
    assert type(e.value) is ValueError  # never a struct.error or OverflowError


def test_params_pack_accepts_the_f32_limits_and_i32_limits():
    th = theme.ThemeUniform.from_theme(_theme())
    buf = header.pack_params(UNIFORMS, {"intensity": header.F32_MAX, "steps": -(2**31)}, th)
    assert struct.unpack_from("<f", buf, 0)[0] == pytest.approx(header.F32_MAX)
    assert struct.unpack_from("<i", buf, 60)[0] == -(2**31)


RANGED = [
    {"name": "k", "type": "f32", "default": 0.5, "min": 0, "max": 1},
    {"name": "p", "type": "vec2", "default": [0, 0], "min": -1, "max": 1},
    {"name": "n", "type": "i32", "default": 2, "min": 1, "max": 4},
    {"name": "lo", "type": "f32", "default": 5, "min": 3},
]


@pytest.mark.parametrize("values", [
    {"k": 1.5}, {"k": -0.001}, {"p": [0, 2]}, {"p": [-1.5, 0]}, {"n": 0}, {"n": 5}, {"lo": 2}, {"k": 1e39},
])
def test_params_pack_raises_outside_min_and_max(values):
    with pytest.raises(ValueError, match="outside the allowed range|too large"):
        header.pack_params(RANGED, values)


def test_params_pack_keeps_values_on_the_limits_unclamped():
    buf = header.pack_params(RANGED, {"k": 1, "p": [-1, 1], "n": 4, "lo": 3})
    assert struct.unpack_from("<f", buf, 0)[0] == 1.0
    assert struct.unpack_from("<2f", buf, 8) == (-1.0, 1.0)
    assert struct.unpack_from("<i", buf, 16)[0] == 4


def test_a_default_outside_min_and_max_is_refused():
    with pytest.raises(ValueError, match="uniform 'k'.*outside the allowed range"):
        header.pack_params([{"name": "k", "type": "f32", "default": 2, "min": 0, "max": 1}])


def test_role_uniform_needs_a_theme():
    with pytest.raises(ValueError, match="needs a theme"):
        header.pack_params(UNIFORMS)


@pytest.mark.parametrize("uniforms, match", [
    ([{"name": "Bad", "type": "f32"}], "uniform name"),
    ([{"name": "a", "type": "f32"}, {"name": "a", "type": "f32"}], "twice"),
    ([{"name": "a", "type": "mat4"}], "type"),
    ([{"name": "a", "type": "role", "default": "magenta"}], "not a theme role"),
    ([{"name": "a", "type": "color", "default": "#FF00FF"}], "not a theme role"),
    ([{"name": "a", "type": "role", "default": ["violet"]}], "not a theme role"),
    ([{"name": "a", "type": "f32", "min": float("nan")}], "finite"),
    ([{"name": "a", "type": "f32", "min": "0"}], "finite number"),
    ([{"name": "a", "type": "f32", "min": 10**400}], "uniform 'a': min .*too large for a 32-bit float"),
    ([{"name": "a", "type": "f32", "max": -(10**400)}], "uniform 'a': max .*too large for a 32-bit float"),
    ([{"name": "a", "type": "i32", "max": 10**400}], "too large for a 32-bit float"),
    ([{"name": "a", "type": "f32", "max": 1e39}], "too large for a 32-bit float"),
    ([{"name": "a", "type": "f32", "max": float("inf")}], "must be finite"),
    ([{"name": "a", "type": "f32", "min": 2, "max": 1}], "above max"),
    ([{"name": "a", "type": "role", "min": 0}], "only applies"),
])
def test_bad_uniform_declarations(uniforms, match):
    with pytest.raises(ValueError, match=match):
        header.params_struct(uniforms)


SHADE = "fn shade(uv: vec2<f32>) -> vec4<f32> {\n  return vec4<f32>(theme.accent.rgb * 0.5, 0.5);\n}\n"


def test_header_has_structs_and_bindings():
    h = header.header(UNIFORMS)
    for needle in ("struct Frame", "struct Theme", "struct Params", "  hue: vec4<f32>,",
                   "@group(0) @binding(0) var<uniform> frame: Frame;",
                   "@group(0) @binding(1) var<uniform> theme: Theme;",
                   "@group(0) @binding(2) var<uniform> params: Params;"):
        assert needle in h
    assert "manim_tex" not in h
    assert "@group(0) @binding(3) var manim_tex: texture_2d<f32>;" in header.header(UNIFORMS, with_manim=True)


def test_build_shader_composites_by_layer():
    under = header.build_shader(SHADE, "under", with_manim=True)
    over = header.build_shader(SHADE, "over", with_manim=True)
    assert "manim + layer * (1.0 - manim.a)" in under and "layer + manim * (1.0 - layer.a)" in over
    assert "@vertex" in under and "@fragment" in under and SHADE.strip() in under
    alone = header.build_shader(SHADE, "under")
    assert "manim_tex" not in alone
    assert header.build_shader(SHADE, "post", with_manim=True).count("fn shade(") == 1


def test_build_shader_refuses_bad_input():
    with pytest.raises(ValueError, match="layer must be"):
        header.build_shader(SHADE, "middle")
    with pytest.raises(ValueError, match="post layer"):
        header.build_shader(SHADE, "post")
    with pytest.raises(ValueError, match="fn shade"):
        header.build_shader("fn other() {}")


def test_generation_is_deterministic():
    assert header.build_shader(SHADE, "under", UNIFORMS, True) == header.build_shader(SHADE, "under", UNIFORMS, True)


def test_gpu_package_imports_neither_wgpu_nor_playwright():
    code = ("import sys, manimvox.gpu, manimvox.gpu.theme, manimvox.gpu.header\n"
            "bad = [m for m in ('wgpu', 'playwright') if m in sys.modules]\n"
            "sys.exit(','.join(bad) if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr or r.stdout
