"""The built-in post effects of `post.gpu`: bloom, grain and vignette (issue #77, section 6.2; experimental).

Each is a `post` shader like a block's: it reads the frame drawn so far from `manim_tex` (straight sRGB) and returns
the new pixel (premultiplied linear RGBA). They run in this order, in one backend call, on the frame under Manim's
picture (`text: "crisp"`) or on the whole frame (`"soft"`). Time comes only from `frame.time` and randomness only
from `frame.seed`, so a frame is the same on every run.
"""
from __future__ import annotations

from .backend import GpuLayer

ORDER = ("bloom", "grain", "vignette")
AMOUNT = ({"name": "amount", "type": "f32", "default": 0.0, "min": 0.0, "max": 1.0},)

_READ = """\
fn px(p: vec2<f32>) -> vec3<f32> {
  let size = vec2<i32>(frame.res);
  let q = clamp(vec2<i32>(floor(p)), vec2<i32>(0), size - vec2<i32>(1));
  return srgb_to_linear(textureLoad(manim_tex, q, 0).rgb);
}
"""

BLOOM = _READ + """
fn bright(c: vec3<f32>) -> vec3<f32> {
  let l = dot(c, vec3<f32>(0.2126, 0.7152, 0.0722));
  return c * smoothstep(0.3, 0.9, l);
}

fn shade(uv: vec2<f32>) -> vec4<f32> {
  // light spills from the bright parts: four rings of twelve taps, out to about 6% of the height
  let p = uv * frame.res;
  var glow = vec3<f32>(0.0);
  var w = 0.0;
  let r0 = frame.res.y * 0.004;
  for (var ring = 1; ring <= 4; ring++) {
    let r = r0 * f32(ring * ring);
    let wr = 1.0 / f32(ring);
    for (var k = 0; k < 12; k++) {
      let a = 6.2831853 * (f32(k) + 0.5 * f32(ring)) / 12.0;
      glow += bright(px(p + r * vec2<f32>(cos(a), sin(a)))) * wr;
      w += wr;
    }
  }
  return vec4<f32>(px(p) + params.amount * 1.5 * glow / w, 1.0);
}
"""

GRAIN = _READ + """
fn pcg(x: u32) -> u32 {
  let v = x * 747796405u + 2891336453u;
  let w = ((v >> ((v >> 28u) + 4u)) ^ v) * 277803737u;
  return (w >> 22u) ^ w;
}

fn shade(uv: vec2<f32>) -> vec4<f32> {
  // film grain, new every frame; a calm theme keeps one still pattern, since flicker is motion
  let p = uv * frame.res;
  let q = vec2<u32>(floor(p));
  let n = select(u32(round(frame.time / max(frame.dt, 1e-6))), 0u, theme.calm > 0.5);
  let h = pcg(q.x + pcg(q.y + pcg(frame.seed + pcg(n))));
  let g = (f32(h) / 4294967295.0 - 0.5) * 0.2 * params.amount;
  return vec4<f32>(srgb_to_linear(clamp(linear_to_srgb(px(p)) + g, vec3<f32>(0.0), vec3<f32>(1.0))), 1.0);
}
"""

VIGNETTE = _READ + """
fn shade(uv: vec2<f32>) -> vec4<f32> {
  // the corners darken; 0 at the centre, the most at the corners
  let aspect = frame.res.x / frame.res.y;
  let d = length((uv - 0.5) * vec2<f32>(aspect, 1.0)) / length(vec2<f32>(aspect, 1.0) * 0.5);
  return vec4<f32>(px(uv * frame.res) * (1.0 - params.amount * smoothstep(0.35, 1.0, d)), 1.0);
}
"""

SHADERS = {"bloom": BLOOM, "grain": GRAIN, "vignette": VIGNETTE}


def chain(amounts: dict[str, float], seed: int = 1) -> list[GpuLayer]:
    """The post layers for the effects with an amount above 0, in ORDER; [] when none is on."""
    return [GpuLayer(SHADERS[name], "post", AMOUNT, {"amount": float(amounts[name])}, seed)
            for name in ORDER if amounts.get(name, 0) > 0]
