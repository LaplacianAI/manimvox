"""The built-in post effects of `post.gpu`: bloom, grain and vignette (issue #77, section 6.2; experimental).

They are one `post` shader like a block's: it reads the frame drawn so far from `manim_tex` (straight sRGB) and
returns the new pixel (premultiplied linear RGBA), applying each effect in ORDER, on the frame under Manim's picture
(`text: "crisp"`) or on the whole frame (`"soft"`). Time comes only from `frame.time` and randomness only
from `frame.seed`, so a frame is the same on every run.
"""
from __future__ import annotations

from .backend import GpuLayer

ORDER = ("bloom", "vignette", "grain")  # grain last: it also dithers away any banding the others leave
UNIFORMS = tuple({"name": name, "type": "f32", "default": 0.0, "min": 0.0, "max": 1.0} for name in ORDER)

# One pass, so the frame is rounded to 8 bits once rather than after each effect (the backends keep 8-bit textures)
EFFECTS = """\
fn px(p: vec2<f32>) -> vec3<f32> {
  let size = vec2<i32>(frame.res);
  let q = clamp(vec2<i32>(floor(p)), vec2<i32>(0), size - vec2<i32>(1));
  return srgb_to_linear(textureLoad(manim_tex, q, 0).rgb);
}

fn bright(c: vec3<f32>) -> vec3<f32> {
  // only light above the theme's background glows: a light theme's ground is not a light source
  let ex = max(c - theme.bg.rgb, vec3<f32>(0.0));
  return ex * smoothstep(0.15, 0.6, dot(ex, vec3<f32>(0.2126, 0.7152, 0.0722)));
}

fn pcg(x: u32) -> u32 {
  let v = x * 747796405u + 2891336453u;
  let w = ((v >> ((v >> 28u) + 4u)) ^ v) * 277803737u;
  return (w >> 22u) ^ w;
}

fn shade(uv: vec2<f32>) -> vec4<f32> {
  let p = uv * frame.res;
  var c = px(p);
  if (params.bloom > 0.0) {
    // light spills from the bright parts: four rings of twelve taps, out to about 6% of the height
    var glow = vec3<f32>(0.0);
    var w = 0.0;
    let r0 = frame.res.y * 0.004;
    for (var ring = 1; ring <= 4; ring++) {
      let r = r0 * f32(ring * ring);
      let wr = 1.0 / f32(ring);
      for (var k = 0; k < 12; k++) {
        let a = 6.2831853 * (f32(k) + 0.5 * f32(ring)) / 12.0;
        let tap = p + r * vec2<f32>(cos(a), sin(a));
        if (any(tap < vec2<f32>(0.0)) || any(tap >= frame.res)) {
          continue;  // off the frame: an edge pixel must not count many times over
        }
        glow += bright(px(tap)) * wr;
        w += wr;
      }
    }
    c += params.bloom * 1.5 * glow / max(w, 1e-6);
  }
  // the corners darken: nothing at the centre, the most at the corners
  let aspect = frame.res.x / frame.res.y;
  let d = length((uv - 0.5) * vec2<f32>(aspect, 1.0)) / length(vec2<f32>(aspect, 1.0) * 0.5);
  c *= 1.0 - params.vignette * smoothstep(0.35, 1.0, d);
  if (params.grain > 0.0) {
    // film grain, new every frame; a calm theme keeps one still pattern, since flicker is motion
    let q = vec2<u32>(floor(p));
    let n = select(u32(round(frame.time / max(frame.dt, 1e-6))), 0u, theme.calm > 0.5);
    let h = pcg(q.x + pcg(q.y + pcg(frame.seed + pcg(n))));
    let g = (f32(h) / 4294967295.0 - 0.5) * 0.2 * params.grain;
    c = srgb_to_linear(clamp(linear_to_srgb(c) + g, vec3<f32>(0.0), vec3<f32>(1.0)));
  }
  return vec4<f32>(c, 1.0);
}
"""


def chain(amounts: dict[str, float], seed: int = 1) -> list[GpuLayer]:
    """The effects as one post layer, or [] when none has an amount above 0."""
    values = {name: float(amounts.get(name, 0.0)) for name in ORDER}
    return [GpuLayer(EFFECTS, "post", UNIFORMS, values, seed)] if any(v > 0 for v in values.values()) else []
