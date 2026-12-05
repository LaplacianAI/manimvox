// nebula-bg: soft domain-warped clouds, no colours of its own (only theme roles).
// The runtime adds the header (frame, theme, params) and the stages; this file defines shade().
// Randomness: an integer hash of the lattice cell and frame.seed, so a frame is a pure function of time and seed.

fn hash2(p: vec2<i32>) -> f32 {
  var h = u32(p.x) * 374761393u + u32(p.y) * 668265263u + frame.seed * 2246822519u;
  h = (h ^ (h >> 13u)) * 1274126177u;
  h = h ^ (h >> 16u);
  return f32(h & 0xffffffu) / 16777215.0;
}

fn vnoise(p: vec2<f32>) -> f32 {
  let i = vec2<i32>(floor(p));
  let f = fract(p);
  let u = f * f * (3.0 - 2.0 * f);
  let a = hash2(i);
  let b = hash2(i + vec2<i32>(1, 0));
  let c = hash2(i + vec2<i32>(0, 1));
  let d = hash2(i + vec2<i32>(1, 1));
  return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

fn fbm(p0: vec2<f32>) -> f32 {
  var p = p0;
  var a = 0.5;
  var s = 0.0;
  for (var k = 0; k < 5; k = k + 1) {
    s = s + a * vnoise(p);
    p = p * 2.03 + vec2<f32>(17.1, 9.2);
    a = a * 0.5;
  }
  return s;
}

fn shade(uv: vec2<f32>) -> vec4<f32> {
  let aspect = frame.res.x / frame.res.y;
  let calm = 1.0 - 0.6 * theme.calm;                      // calm style: slower, softer
  let t = frame.time * params.drift * 0.25 * calm;
  let p = (uv - vec2<f32>(0.5)) * vec2<f32>(aspect, 1.0) * 2.2;
  let q = vec2<f32>(fbm(p + vec2<f32>(t, 0.0)), fbm(p + vec2<f32>(5.2, 1.3 - t)));
  let n = fbm(p + 1.6 * q + vec2<f32>(0.0, t * 0.5));
  let cloud = smoothstep(0.35, 0.85, n);
  let glow = smoothstep(0.55, 1.0, q.x * 0.5 + q.y * 0.5 + n * 0.5);

  // keep the clouds off the middle of the safe stage, where Manim draws the content
  let st = frame.stage;
  let centre = vec2<f32>((st.x + st.z) * 0.5, (st.y + st.w) * 0.5);
  let half = vec2<f32>((st.z - st.x) * 0.5, (st.w - st.y) * 0.5);
  let off = abs(uv - centre) / half;
  let inside = 1.0 - smoothstep(0.6, 1.1, max(off.x, off.y));
  let amount = params.intensity * calm * (1.0 - 0.5 * inside);

  let tint = params.hue.rgb;
  // a light background cannot take additive glow: blend towards the tint there, add on a dark one
  let dark = 1.0 - theme.bg_luma;
  let base = theme.bg.rgb;
  let blended = mix(base, tint, cloud * amount * 0.55);
  let lit = blended + theme.accent.rgb * glow * amount * 0.25 * dark;
  return vec4<f32>(lit, 1.0);
}
