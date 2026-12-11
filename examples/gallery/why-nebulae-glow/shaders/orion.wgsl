// orion: an emission nebula, raymarched through a volume of 3D noise on the GPU.
// The four stars of the Trapezium sit inside the cloud at the point (fx, fy) of the screen. Their light carves a
// hollow, makes the gas glow (hydrogen everywhere it reaches, oxygen close in), and lights the dust, which absorbs
// what lies behind it and scatters blue at its edges. Colours are theme roles: accent (hydrogen), teal (oxygen),
// blue (scattered starlight), ink (the hottest light), orange (cool stars). The runtime adds the header.
// `zoom` magnifies the view about (fx, fy), so a fly-in toward the stars stays sharp at every frame.

fn hash3(p: vec3<i32>) -> f32 {
  var h = u32(p.x) * 374761393u + u32(p.y) * 668265263u + u32(p.z) * 1440662683u + frame.seed * 2246822519u;
  h = (h ^ (h >> 13u)) * 1274126177u;
  h = h ^ (h >> 16u);
  return f32(h & 0xffffffu) / 16777215.0;
}

fn noise3(p: vec3<f32>) -> f32 {
  let i = vec3<i32>(floor(p));
  let f = fract(p);
  let u = f * f * (3.0 - 2.0 * f);
  let x00 = mix(hash3(i), hash3(i + vec3<i32>(1, 0, 0)), u.x);
  let x10 = mix(hash3(i + vec3<i32>(0, 1, 0)), hash3(i + vec3<i32>(1, 1, 0)), u.x);
  let x01 = mix(hash3(i + vec3<i32>(0, 0, 1)), hash3(i + vec3<i32>(1, 0, 1)), u.x);
  let x11 = mix(hash3(i + vec3<i32>(0, 1, 1)), hash3(i + vec3<i32>(1, 1, 1)), u.x);
  return mix(mix(x00, x10, u.y), mix(x01, x11, u.y), u.z);
}

fn fbm3(p0: vec3<f32>, octaves: i32) -> f32 {
  // each octave turns the lattice, so no grid shows through
  let rot = mat3x3<f32>(vec3<f32>(0.00, 1.60, 1.20), vec3<f32>(-1.60, 0.72, -0.96), vec3<f32>(-1.20, -0.96, 1.28));
  var p = p0;
  var a = 0.5;
  var s = 0.0;
  for (var k = 0; k < octaves; k = k + 1) {
    s = s + a * noise3(p);
    p = rot * p;
    a = a * 0.5;
  }
  return s;
}

fn gas(p: vec3<f32>, t: f32) -> f32 {
  let q = p * 0.62 + vec3<f32>(0.0, t * 0.010, t * 0.016);
  let w = vec3<f32>(fbm3(q + vec3<f32>(1.7, 9.2, 0.3), 3), fbm3(q + vec3<f32>(8.3, 2.8, 4.1), 3), 0.0);
  let n = fbm3(q + 1.9 * w, 5);
  let ridge = 1.0 - abs(2.0 * fbm3(q * 2.3 + 2.0 * w, 3) - 1.0);  // thin bright filaments
  let body = smoothstep(0.46, 0.72, n);
  return body * body * 2.6 + 1.1 * pow(ridge, 10.0) * smoothstep(0.40, 0.60, n);
}

fn dust(p: vec3<f32>, t: f32) -> f32 {
  let q = p * vec3<f32>(1.1, 1.6, 1.1) + vec3<f32>(5.0, 1.0, t * 0.012);
  let n = fbm3(q + 0.8 * vec3<f32>(fbm3(q * 0.7, 2), 0.0, 0.0), 4);
  return smoothstep(0.50, 0.74, n) * 3.0;
}

fn stars(q: vec2<f32>, aspect: f32, zoom: f32, h: f32) -> vec3<f32> {
  // a field of point stars fixed to the sky (q is the unzoomed view), blurred to a few pixels like a telescope's
  let cells = vec2<f32>(46.0 * aspect, 46.0);
  let g = q * cells;
  let base = vec2<i32>(floor(g));
  var c = vec3<f32>(0.0);
  for (var dy = -1; dy <= 1; dy = dy + 1) {
    for (var dx = -1; dx <= 1; dx = dx + 1) {
      let cell = base + vec2<i32>(dx, dy);
      let r1 = hash3(vec3<i32>(cell, 11));
      if (r1 < 0.78) { continue; }
      let pos = vec2<f32>(cell) + vec2<f32>(hash3(vec3<i32>(cell, 12)), hash3(vec3<i32>(cell, 13)));
      let b = pow(hash3(vec3<i32>(cell, 14)), 9.0);
      let tint = hash3(vec3<i32>(cell, 15));
      let col = mix(mix(theme.orange.rgb, theme.ink.rgb, smoothstep(0.0, 0.5, tint)), theme.blue.rgb * 1.3 + 0.3,
                    smoothstep(0.6, 1.0, tint));
      let d = (g - pos) / cells.y * h * zoom;  // in pixels of the final frame
      let sigma = 0.55 + 1.6 * b;
      var e = (0.05 + 2.2 * b) * exp(-dot(d, d) / (2.0 * sigma * sigma));
      if (b > 0.55) {  // the brightest get the four spikes of a reflecting telescope's spider
        let spike = exp(-abs(d.x) / (26.0 * b)) * exp(-d.y * d.y / 0.6) + exp(-abs(d.y) / (26.0 * b)) * exp(-d.x * d.x / 0.6);
        e = e + 0.35 * b * spike;
      }
      c = c + col * e;
    }
  }
  return c;
}

fn shade(uv: vec2<f32>) -> vec4<f32> {
  let aspect = frame.res.x / frame.res.y;
  let fc = vec2<f32>(params.fx, params.fy);
  let q = fc + (uv - fc) / params.zoom;  // the point of the unzoomed view this pixel shows
  let t = frame.time;

  // camera: looking into a slab of gas, z from 0 to 3
  let s = (q - vec2<f32>(0.5)) * vec2<f32>(aspect, 1.0);
  let ro = vec3<f32>(0.0, 0.0, -2.6);
  let rd = normalize(vec3<f32>(s.x * 0.95, -s.y * 0.95, 1.0));
  let sf = (fc - vec2<f32>(0.5)) * vec2<f32>(aspect, 1.0);
  let rf = normalize(vec3<f32>(sf.x * 0.95, -sf.y * 0.95, 1.0));
  let star = ro + rf * ((1.35 - ro.z) / rf.z);  // the Trapezium, inside the cloud on the ray through (fx, fy)

  let steps = 72;
  let t0 = (0.0 - ro.z) / rd.z;
  let t1 = (3.0 - ro.z) / rd.z;
  let dt = (t1 - t0) / f32(steps);
  let jitter = hash3(vec3<i32>(vec2<i32>(uv * frame.res), 7));
  var tr = 1.0;  // how much light from behind still gets through
  var col = vec3<f32>(0.0);
  for (var i = 0; i < steps; i = i + 1) {
    let p = ro + rd * (t0 + (f32(i) + 0.5 * jitter) * dt);
    let v = p - star;
    let r2 = dot(v, v);
    let lit = 1.0 / (1.0 + 5.0 * r2);  // the stars' ultraviolet, falling off with distance
    let hollow = smoothstep(0.10, 0.75, r2);  // carved out by that light
    let d = gas(p, t) * hollow;
    let du = dust(p, t) * mix(0.35, 1.0, smoothstep(0.2, 1.2, r2));
    let hcol = mix(theme.accent.rgb, theme.orange.rgb, 0.3 * smoothstep(0.1, 0.5, lit));
    let hydrogen = hcol * d * (0.05 + 2.4 * lit);
    let oxygen = theme.teal.rgb * d * 1.5 * smoothstep(0.10, 0.35, lit) * (1.0 - smoothstep(0.5, 0.95, lit));
    let core = theme.ink.rgb * d * 1.3 * pow(lit, 4.0);
    let scatter = (theme.blue.rgb * 1.2 + 0.1) * du * 0.9 * lit * lit + theme.orange.rgb * du * 0.04 * lit;
    col = col + tr * (hydrogen + oxygen + core + scatter) * dt * 1.15;
    tr = tr * exp(-(d * 0.40 + du * 6.0) * dt);
    if (tr < 0.01) { break; }
  }

  // the cluster's own glare, then the stars behind the cloud, dimmed by the dust in front of them
  let rq = length((q - fc) * vec2<f32>(aspect, 1.0));
  let glare = theme.ink.rgb * (0.40 * exp(-rq * 34.0) + 0.05 * exp(-rq * 8.0));
  let sky = stars(q, aspect, params.zoom, frame.res.y) * (0.25 + 0.75 * tr);
  let lin = col + glare;
  let mapped = vec3<f32>(1.0) - exp(-lin * params.exposure);  // a film-like roll-off of the brightest gas
  return vec4<f32>(theme.bg.rgb * tr + mapped + sky, 1.0);
}
