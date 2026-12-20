// wgpu 2.5D compositor for Room 2.
// Phase 2: base phase blend, ambient tube/vinyl screen glow, lyrics + table
// surfaces via inverse homography, TV video / Ken-Burns fallback / standby UI,
// mipmapped textures with 16x anisotropy, fg occlusion.
use crate::rooms::lounge::bridge::ArtImage;
use crate::core::window::Meta;
use crate::core::input::{inverse_homography_rows, Quad};
use crate::rooms::lounge::mv::VideoFrame;
use crate::rooms::lounge::surfaces::TvMode;
use anyhow::{anyhow, Context, Result};
use bytemuck::{Pod, Zeroable};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use tiny_skia::Pixmap;
use winit::window::Window;

const REF_W: f32 = 1920.0;
const REF_H: f32 = 1080.0;
const IMG_W: f32 = 1958.0;
const IMG_H: f32 = 1102.0;
const OVERSCAN_X: f32 = 19.0;
const OVERSCAN_Y: f32 = 11.0;

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable, Default)]
struct Globals {
    // xy = parallax translate px, zw = viewport size
    parallax: [f32; 4],
    // x = phase mix
    phase: [f32; 4],
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable, Default)]
struct Opacity {
    alpha: f32,
    _pad: [f32; 3],
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable, Default)]
struct QuadUniform {
    inv: [[f32; 4]; 3],
    params: [f32; 4],
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable, Default)]
struct KbUniform {
    // x = tSec, y = has_art, z = unused, w = unused
    params: [f32; 4],
}

const BASE_SHADER: &str = r#"
struct Globals {
  parallax: vec4<f32>,
  phase: vec4<f32>,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var samp: sampler;
@group(0) @binding(2) var tex_a: texture_2d<f32>;
@group(0) @binding(3) var tex_b: texture_2d<f32>;

@vertex fn vs_main(@builtin(vertex_index) vi: u32) -> @builtin(position) vec4<f32> {
  var p = vec2<f32>(-1.0, -1.0);
  if (vi == 1u) { p = vec2<f32>(3.0, -1.0); }
  else if (vi == 2u) { p = vec2<f32>(-1.0, 3.0); }
  return vec4<f32>(p, 0.0, 1.0);
}

fn base_uv(pos: vec4<f32>) -> vec2<f32> {
  let ndc = vec2<f32>(pos.x / g.parallax.z * 2.0 - 1.0, 1.0 - pos.y / g.parallax.w * 2.0);
  let refpx = vec2<f32>((ndc.x * 0.5 + 0.5) * 1920.0, (0.5 - ndc.y * 0.5) * 1080.0);
  let scene = refpx - g.parallax.xy;
  let img = scene + vec2<f32>(19.0, 11.0);
  return img / vec2<f32>(1958.0, 1102.0);
}

@fragment fn fs_main(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
  let uv = clamp(base_uv(pos), vec2<f32>(0.0), vec2<f32>(1.0));
  let a = textureSample(tex_a, samp, uv);
  let b = textureSample(tex_b, samp, uv);
  let c = mix(a, b, g.phase.x);
  return vec4<f32>(c.rgb, 1.0);
}
"#;

const FG_SHADER: &str = r#"
struct Globals {
  parallax: vec4<f32>,
  phase: vec4<f32>,
};
struct Opacity {
  alpha: f32,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var samp: sampler;
@group(0) @binding(2) var tex_base: texture_2d<f32>;
@group(0) @binding(3) var tex_mask: texture_2d<f32>;
@group(0) @binding(4) var<uniform> op: Opacity;

@vertex fn vs_main(@builtin(vertex_index) vi: u32) -> @builtin(position) vec4<f32> {
  var p = vec2<f32>(-1.0, -1.0);
  if (vi == 1u) { p = vec2<f32>(3.0, -1.0); }
  else if (vi == 2u) { p = vec2<f32>(-1.0, 3.0); }
  return vec4<f32>(p, 0.0, 1.0);
}

@fragment fn fs_main(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
  let ndc = vec2<f32>(pos.x / g.parallax.z * 2.0 - 1.0, 1.0 - pos.y / g.parallax.w * 2.0);
  let refpx = vec2<f32>((ndc.x * 0.5 + 0.5) * 1920.0, (0.5 - ndc.y * 0.5) * 1080.0);
  let scene = refpx - g.parallax.xy;
  let img = scene + vec2<f32>(19.0, 11.0);
  let uv = clamp(img / vec2<f32>(1958.0, 1102.0), vec2<f32>(0.0), vec2<f32>(1.0));
  let base = textureSample(tex_base, samp, uv);
  let mask = textureSample(tex_mask, samp, uv).r;
  let a = mask * op.alpha;
  return vec4<f32>(base.rgb, a);
}
"#;

const SHEEN_SHADER: &str = r#"
struct Globals {
  parallax: vec4<f32>,
  phase: vec4<f32>,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var samp: sampler;
@group(0) @binding(2) var tex_mask: texture_2d<f32>;

@vertex fn vs_main(@builtin(vertex_index) vi: u32) -> @builtin(position) vec4<f32> {
  var p = vec2<f32>(-1.0, -1.0);
  if (vi == 1u) { p = vec2<f32>(3.0, -1.0); }
  else if (vi == 2u) { p = vec2<f32>(-1.0, 3.0); }
  return vec4<f32>(p, 0.0, 1.0);
}

@fragment fn fs_main(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
  let ndc = vec2<f32>(pos.x / g.parallax.z * 2.0 - 1.0, 1.0 - pos.y / g.parallax.w * 2.0);
  let refpx = vec2<f32>((ndc.x * 0.5 + 0.5) * 1920.0, (0.5 - ndc.y * 0.5) * 1080.0);
  let scene = refpx - g.parallax.xy;
  let img = scene + vec2<f32>(19.0, 11.0);
  let uv = img / vec2<f32>(1958.0, 1102.0);
  if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) {
    return vec4<f32>(0.0);
  }
  let mask = textureSample(tex_mask, samp, uv).r;
  // CSS linear-gradient(118deg, ...) inside the 1958x1102 full-mask box.
  let W = 1958.0;
  let H = 1102.0;
  let dir = vec2<f32>(0.8829476, 0.4694716);
  let L = 0.8829476 * W + 0.4694716 * H;
  let px = uv * vec2<f32>(W, H);
  let t = clamp(0.5 + dot(px - vec2<f32>(W * 0.5, H * 0.5), dir) / L, 0.0, 1.0);
  var s: f32;
  if (t <= 0.28) { s = mix(0.10, 0.02, t / 0.28); }
  else if (t <= 0.42) { s = mix(0.02, 0.0, (t - 0.28) / 0.14); }
  else if (t <= 0.68) { s = mix(0.0, 0.055, (t - 0.42) / 0.26); }
  else if (t <= 0.82) { s = mix(0.055, 0.0, (t - 0.68) / 0.14); }
  else { s = 0.0; }
  let alpha = clamp(mask * s * 0.55, 0.0, 1.0);
  return vec4<f32>(vec3<f32>(alpha), alpha);
}
"#;

const AMBIENT_SHADER: &str = r#"
struct Globals {
  parallax: vec4<f32>,
  phase: vec4<f32>,
};
struct Opacity {
  alpha: f32,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var samp: sampler;
@group(0) @binding(2) var tex_mask: texture_2d<f32>;
@group(0) @binding(3) var<uniform> op: Opacity;

@vertex fn vs_main(@builtin(vertex_index) vi: u32) -> @builtin(position) vec4<f32> {
  var p = vec2<f32>(-1.0, -1.0);
  if (vi == 1u) { p = vec2<f32>(3.0, -1.0); }
  else if (vi == 2u) { p = vec2<f32>(-1.0, 3.0); }
  return vec4<f32>(p, 0.0, 1.0);
}

fn mask_uv(pos: vec4<f32>) -> vec2<f32> {
  let ndc = vec2<f32>(pos.x / g.parallax.z * 2.0 - 1.0, 1.0 - pos.y / g.parallax.w * 2.0);
  let refpx = vec2<f32>((ndc.x * 0.5 + 0.5) * 1920.0, (0.5 - ndc.y * 0.5) * 1080.0);
  let scene = refpx - g.parallax.xy;
  let img = scene + vec2<f32>(19.0, 11.0);
  return img / vec2<f32>(1958.0, 1102.0);
}

// tube-glow: radial-gradient(circle at 50% 50%, #ffb45a 0%, #ff9a3c 55%, rgba(255,140,40,0) 100%)
@fragment fn fs_tube(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
  let uv = mask_uv(pos);
  if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) { return vec4<f32>(0.0); }
  let m = textureSample(tex_mask, samp, uv).r;
  let W = 1958.0;
  let H = 1102.0;
  let p = uv * vec2<f32>(W, H) - vec2<f32>(W * 0.5, H * 0.5);
  let radius = length(vec2<f32>(W * 0.5, H * 0.5));
  let t = clamp(length(p) / radius, 0.0, 1.0);
  let c0 = vec3<f32>(1.0, 0.706, 0.353);
  let c1 = vec3<f32>(1.0, 0.604, 0.235);
  let c2 = vec3<f32>(1.0, 0.549, 0.157);
  var col: vec3<f32>;
  var alpha: f32;
  if (t < 0.55) {
    col = mix(c0, c1, t / 0.55);
    alpha = 1.0;
  } else {
    col = mix(c1, c2, (t - 0.55) / 0.45);
    alpha = 1.0 - (t - 0.55) / 0.45;
  }
  let k = alpha * m * op.alpha;
  return vec4<f32>(col * k, k);
}

fn vinyl_alpha(a360: f32) -> f32 {
  let a = a360;
  if (a < 24.0) { return mix(0.0, 0.55, a / 24.0); }
  if (a < 52.0) { return mix(0.55, 0.0, (a - 24.0) / 28.0); }
  if (a < 180.0) { return 0.0; }
  if (a < 204.0) { return mix(0.0, 0.38, (a - 180.0) / 24.0); }
  if (a < 236.0) { return mix(0.38, 0.0, (a - 204.0) / 32.0); }
  return 0.0;
}

// vinyl-glint: conic-gradient(from 0deg, ...)
@fragment fn fs_vinyl(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
  let uv = mask_uv(pos);
  if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) { return vec4<f32>(0.0); }
  let m = textureSample(tex_mask, samp, uv).r;
  let dx = uv.x - 0.5;
  let dy = uv.y - 0.5;
  var ang = atan2(dx, -dy);
  if (ang < 0.0) { ang += 6.28318530718; }
  let a360 = ang * 57.2957795;
  let alpha = vinyl_alpha(a360);
  let col = vec3<f32>(1.0, 0.8706, 0.698);
  let k = alpha * m * op.alpha;
  return vec4<f32>(col * k, k);
}
"#;

const OVERLAY_SHADER: &str = r#"
struct Globals {
  parallax: vec4<f32>,
  phase: vec4<f32>,
};
struct QuadUniform {
  inv: array<vec4<f32>, 3>,
  params: vec4<f32>,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var samp: sampler;
@group(0) @binding(2) var<uniform> q: QuadUniform;
@group(0) @binding(3) var tex: texture_2d<f32>;

@vertex fn vs_main(@builtin(vertex_index) vi: u32) -> @builtin(position) vec4<f32> {
  var p = vec2<f32>(-1.0, -1.0);
  if (vi == 1u) { p = vec2<f32>(3.0, -1.0); }
  else if (vi == 2u) { p = vec2<f32>(-1.0, 3.0); }
  return vec4<f32>(p, 0.0, 1.0);
}

@fragment fn fs_main(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
  let ndc = vec2<f32>(pos.x / g.parallax.z * 2.0 - 1.0, 1.0 - pos.y / g.parallax.w * 2.0);
  let refpx = vec2<f32>((ndc.x * 0.5 + 0.5) * 1920.0, (0.5 - ndc.y * 0.5) * 1080.0);
  let scene = refpx - g.parallax.xy;
  let np = scene / vec2<f32>(1920.0, 1080.0);
  let p = vec3<f32>(np, 1.0);
  let uvh = vec3<f32>(dot(q.inv[0].xyz, p), dot(q.inv[1].xyz, p), dot(q.inv[2].xyz, p));
  if (abs(uvh.z) < 1e-8) { discard; }
  let e = uvh.xy / uvh.z;
  if (e.x < 0.0 || e.x > 1.0 || e.y < 0.0 || e.y > 1.0) { discard; }
  return textureSample(tex, samp, e) * q.params.x;
}
"#;

const TV_SHADER: &str = r#"
struct Globals {
  parallax: vec4<f32>,
  phase: vec4<f32>,
};
struct TvUniform {
  inv: array<vec4<f32>, 3>,
  params: vec4<f32>,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var<uniform> tv: TvUniform;
@group(0) @binding(2) var samp: sampler;
@group(0) @binding(3) var y_tex: texture_2d<f32>;
@group(0) @binding(4) var uv_tex: texture_2d<f32>;

struct VOut {
  @builtin(position) pos: vec4<f32>,
  @location(0) scene: vec2<f32>,
};

@vertex fn vs_main(@location(0) quad: vec2<f32>) -> VOut {
  var out: VOut;
  let rp = quad + g.parallax.xy / vec2<f32>(1920.0, 1080.0);
  out.pos = vec4<f32>(rp.x * 2.0 - 1.0, 1.0 - rp.y * 2.0, 0.0, 1.0);
  out.scene = quad;
  return out;
}

@fragment fn fs_main(in: VOut) -> @location(0) vec4<f32> {
  let p = vec3<f32>(in.scene, 1.0);
  let uvh = vec3<f32>(dot(tv.inv[0].xyz, p), dot(tv.inv[1].xyz, p), dot(tv.inv[2].xyz, p));
  if (abs(uvh.z) < 1e-8) { discard; }
  let e = uvh.xy / uvh.z;
  if (e.x < 0.0 || e.x > 1.0 || e.y < 0.0 || e.y > 1.0) { discard; }
  let elem = vec2<f32>(680.0, 384.0);
  let local = e * elem;
  let aspect = max(tv.params.x, 0.01);
  var rect_size: vec2<f32>;
  var rect_pos: vec2<f32>;
  let elem_aspect = elem.x / elem.y;
  if (aspect > elem_aspect) {
    rect_size = vec2<f32>(elem.x, elem.x / aspect);
    rect_pos = vec2<f32>(0.0, (elem.y - rect_size.y) * 0.5);
  } else {
    rect_size = vec2<f32>(elem.y * aspect, elem.y);
    rect_pos = vec2<f32>((elem.x - rect_size.x) * 0.5, 0.0);
  }
  if (local.x < rect_pos.x || local.x > rect_pos.x + rect_size.x ||
      local.y < rect_pos.y || local.y > rect_pos.y + rect_size.y) {
    return vec4<f32>(0.0, 0.0, 0.0, 1.0);
  }
  let vuv = (local - rect_pos) / rect_size;
  let yy = textureSample(y_tex, samp, vuv).r;
  let uv2 = textureSample(uv_tex, samp, vuv).rg;
  let y = (yy * 255.0 - 16.0) / 219.0;
  let u = (uv2.r * 255.0 - 128.0) / 224.0;
  let v = (uv2.g * 255.0 - 128.0) / 224.0;
  let r = y + 1.5748 * v;
  let gr = y - 0.1873 * u - 0.4681 * v;
  let b = y + 1.8556 * u;
  return vec4<f32>(clamp(vec3<f32>(r, gr, b), vec3<f32>(0.0), vec3<f32>(1.0)), 1.0);
}
"#;

const KB_SHADER: &str = r#"
struct Globals {
  parallax: vec4<f32>,
  phase: vec4<f32>,
};
struct TvUniform {
  inv: array<vec4<f32>, 3>,
  params: vec4<f32>,
};
struct KbUniform {
  params: vec4<f32>,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var<uniform> tv: TvUniform;
@group(0) @binding(2) var<uniform> kb: KbUniform;
@group(0) @binding(3) var samp: sampler;
@group(0) @binding(4) var kb_tex: texture_2d<f32>;

struct VOut {
  @builtin(position) pos: vec4<f32>,
  @location(0) scene: vec2<f32>,
};

@vertex fn vs_main(@location(0) quad: vec2<f32>) -> VOut {
  var out: VOut;
  let rp = quad + g.parallax.xy / vec2<f32>(1920.0, 1080.0);
  out.pos = vec4<f32>(rp.x * 2.0 - 1.0, 1.0 - rp.y * 2.0, 0.0, 1.0);
  out.scene = quad;
  return out;
}

fn rotate2(p: vec2<f32>, a: f32) -> vec2<f32> {
  let c = cos(a);
  let s = sin(a);
  return vec2<f32>(c * p.x - s * p.y, s * p.x + c * p.y);
}

fn ease(t: f32) -> f32 {
  let x = clamp(t, 0.0, 1.0);
  return x * x * (3.0 - 2.0 * x);
}

@fragment fn fs_main(in: VOut) -> @location(0) vec4<f32> {
  let p = vec3<f32>(in.scene, 1.0);
  let uvh = vec3<f32>(dot(tv.inv[0].xyz, p), dot(tv.inv[1].xyz, p), dot(tv.inv[2].xyz, p));
  if (abs(uvh.z) < 1e-8) { discard; }
  let e = uvh.xy / uvh.z;
  if (e.x < 0.0 || e.x > 1.0 || e.y < 0.0 || e.y > 1.0) { discard; }
  // tv-kb background: #060504 + optional blurred art.
  var col = vec3<f32>(6.0 / 255.0, 5.0 / 255.0, 4.0 / 255.0);
  if (kb.params.y > 0.5) {
    // Animation: 38s ease-in-out infinite alternate keyframes tvKenBurns.
    var cycle = fract(kb.params.x / 38.0);
    var p2 = cycle * 2.0;
    if (p2 > 1.0) { p2 = 2.0 - p2; }
    var sc: f32;
    var tr: vec2<f32>;
    var rot: f32;
    if (p2 < 0.5) {
      let t = ease(p2 / 0.5);
      sc = mix(1.04, 1.13, t);
      tr = mix(vec2<f32>(-0.022, -0.014), vec2<f32>(0.012, 0.010), t);
      rot = mix(-0.6, 0.4, t) * 0.0174533;
    } else {
      let t = ease((p2 - 0.5) / 0.5);
      sc = mix(1.13, 1.21, t);
      tr = mix(vec2<f32>(0.012, 0.010), vec2<f32>(0.024, -0.018), t);
      rot = mix(0.4, -0.3, t) * 0.0174533;
    }
    // art box is inset -16% (132% of element); translate percentages are of that box.
    let box_uv = (e + vec2<f32>(0.16)) / 1.32;
    let c = vec2<f32>(0.5, 0.5);
    var q = box_uv - c;
    // inverse of CSS transform: scale(s) translate(tx,ty) rotate(r)
    q = q / sc;
    q = q - vec2<f32>(tr.x * 1.32, tr.y * 0.74);
    q = rotate2(q, -rot);
    let auv = c + q;
    if (auv.x < 0.0 || auv.x > 1.0 || auv.y < 0.0 || auv.y > 1.0) {
      col = vec3<f32>(6.0 / 255.0, 5.0 / 255.0, 4.0 / 255.0);
    } else {
      var art = textureSample(kb_tex, samp, auv).rgb;
      let gray = dot(art, vec3<f32>(0.2126, 0.7152, 0.0722));
      art = clamp(mix(vec3<f32>(gray), art, 1.25), vec3<f32>(0.0), vec3<f32>(1.0));
      col = art * 0.44;
      col *= 0.92;
    }
  }
  // Overlay: radial-gradient(ellipse at 30% 45%, rgba(255,178,92,.16) 0%, rgba(255,150,70,.05) 40%, transparent 70%)
  let d = (e - vec2<f32>(0.30, 0.45)) / vec2<f32>(0.78, 0.62);
  let r = clamp(length(d) / 1.42, 0.0, 1.0);
  var ra: f32;
  var rc: vec3<f32>;
  if (r < 0.4) {
    let t = r / 0.4;
    ra = mix(0.16, 0.05, t);
    rc = mix(vec3<f32>(1.0, 0.698, 0.361), vec3<f32>(1.0, 0.588, 0.275), t);
  } else {
    let t = clamp((r - 0.4) / 0.6, 0.0, 1.0);
    ra = mix(0.05, 0.0, t);
    rc = vec3<f32>(1.0, 0.588, 0.275);
  }
  col = mix(col, rc, ra);
  // linear-gradient(90deg, rgba(5,4,3,.62) 0%, rgba(5,4,3,.32) 55%, rgba(5,4,3,.62) 100%)
  var la: f32;
  if (e.x < 0.55) { la = mix(0.62, 0.32, e.x / 0.55); }
  else { la = mix(0.32, 0.62, (e.x - 0.55) / 0.45); }
  col = mix(col, vec3<f32>(5.0 / 255.0, 4.0 / 255.0, 3.0 / 255.0), la);
  // inset box-shadow 0 0 70px rgba(0,0,0,.72)
  let px = e * vec2<f32>(680.0, 384.0);
  let edge = min(min(px.x, 680.0 - px.x), min(px.y, 384.0 - px.y)) / 70.0;
  let va = 0.72 * pow(1.0 - clamp(edge, 0.0, 1.0), 2.0);
  col = mix(col, vec3<f32>(0.0), va);
  return vec4<f32>(clamp(col, vec3<f32>(0.0), vec3<f32>(1.0)), 1.0);
}
"#;

struct TexEntry {
    texture: wgpu::Texture,
    view: wgpu::TextureView,
    width: u32,
    height: u32,
    mips: u32,
}

struct VideoTextures {
    width: u32,
    height: u32,
    _y: wgpu::Texture,
    y_view: wgpu::TextureView,
    _uv: wgpu::Texture,
    uv_view: wgpu::TextureView,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum OverlaySlot {
    Lyrics,
    Table,
    TvUi,
    ExitHover,
}

pub struct Renderer {
    surface: Option<wgpu::Surface<'static>>,
    device: wgpu::Device,
    queue: wgpu::Queue,
    config: wgpu::SurfaceConfiguration,
    frames_dir: PathBuf,
    sampler: wgpu::Sampler,
    globals_buf: wgpu::Buffer,
    globals: Globals,
    opacity_a_buf: wgpu::Buffer,
    opacity_b_buf: wgpu::Buffer,
    tube_op_buf: wgpu::Buffer,
    vinyl_op_buf: wgpu::Buffer,
    tv_uniform_buf: wgpu::Buffer,
    tv_uniform: QuadUniform,
    tv_vbuf: wgpu::Buffer,
    ov_uniform_bufs: [wgpu::Buffer; 4],
    ov_uniforms: [QuadUniform; 4],
    exit_hover_opacity: f32,
    kb_uniform_buf: wgpu::Buffer,
    kb_uniform: KbUniform,

    base_layout: wgpu::BindGroupLayout,
    fg_layout: wgpu::BindGroupLayout,
    sheen_layout: wgpu::BindGroupLayout,
    tv_layout: wgpu::BindGroupLayout,
    ambient_layout: wgpu::BindGroupLayout,
    overlay_layout: wgpu::BindGroupLayout,
    kb_layout: wgpu::BindGroupLayout,
    base_pipe: wgpu::RenderPipeline,
    fg_pipe: wgpu::RenderPipeline,
    sheen_pipe: wgpu::RenderPipeline,
    tv_pipe: wgpu::RenderPipeline,
    ambient_tube_pipe: wgpu::RenderPipeline,
    ambient_vinyl_pipe: wgpu::RenderPipeline,
    overlay_pipe: wgpu::RenderPipeline,
    kb_pipe: wgpu::RenderPipeline,

    phases: HashMap<String, TexEntry>,
    mask_fg: TexEntry,
    mask_sheen: TexEntry,
    mask_tube: TexEntry,
    mask_vinyl: TexEntry,
    base_bind: Option<wgpu::BindGroup>,
    fg_a_bind: Option<wgpu::BindGroup>,
    fg_b_bind: Option<wgpu::BindGroup>,
    sheen_bind: Option<wgpu::BindGroup>,
    tube_bind: Option<wgpu::BindGroup>,
    vinyl_bind: Option<wgpu::BindGroup>,
    tv_bind: Option<wgpu::BindGroup>,
    kb_bind: Option<wgpu::BindGroup>,
    kb_art: Option<TexEntry>,
    kb_placeholder: TexEntry,
    overlays: [Option<TexEntry>; 4],
    overlay_binds: [Option<wgpu::BindGroup>; 4],
    current_a: String,
    current_b: String,
    video: Option<VideoTextures>,
    video_aspect: f32,
    has_video: bool,
    pub tv_active: bool,
    pub tv_mode: TvMode,
    tube_opacity: f32,
    vinyl_opacity: f32,
    pub adapter_name: String,
}

fn align_up(v: u32, align: u32) -> u32 {
    (v + align - 1) / align * align
}

fn mip_count(w: u32, h: u32) -> u32 {
    let m = w.max(h).max(1);
    32 - m.leading_zeros()
}

fn make_texture(
    device: &wgpu::Device,
    width: u32,
    height: u32,
    format: wgpu::TextureFormat,
    mips: u32,
) -> (wgpu::Texture, wgpu::TextureView) {
    let tex = device.create_texture(&wgpu::TextureDescriptor {
        label: Some("lounge-tex"),
        size: wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
        mip_level_count: mips,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format,
        usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        view_formats: &[],
    });
    let view = tex.create_view(&wgpu::TextureViewDescriptor::default());
    (tex, view)
}

fn create_tex(device: &wgpu::Device, width: u32, height: u32, format: wgpu::TextureFormat) -> TexEntry {
    let mips = mip_count(width, height);
    let (texture, view) = make_texture(device, width, height, format, mips);
    TexEntry { texture, view, width, height, mips }
}

fn write_plane(
    queue: &wgpu::Queue,
    tex: &wgpu::Texture,
    data: &[u8],
    w: u32,
    h: u32,
    bpp: u32,
    level: u32,
) {
    let row_src = (w * bpp) as usize;
    let copy = wgpu::ImageCopyTexture {
        texture: tex,
        mip_level: level,
        origin: wgpu::Origin3d::ZERO,
        aspect: wgpu::TextureAspect::All,
    };
    let extent = wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 };
    if row_src % 256 == 0 {
        // Sudah sejajar dengan COPY_BYTES_PER_ROW_ALIGNMENT: tanpa salin/padding.
        let need = row_src * h as usize;
        if data.len() >= need {
            queue.write_texture(
                copy,
                &data[..need],
                wgpu::ImageDataLayout {
                    offset: 0,
                    bytes_per_row: Some(row_src as u32),
                    rows_per_image: Some(h),
                },
                extent,
            );
            return;
        }
    }
    let bpr = align_up(w * bpp, 256) as usize;
    let mut padded = vec![0u8; bpr * h as usize];
    for y in 0..h as usize {
        let s = y * row_src;
        padded[y * bpr..y * bpr + row_src].copy_from_slice(&data[s..s + row_src]);
    }
    queue.write_texture(
        copy,
        &padded,
        wgpu::ImageDataLayout {
            offset: 0,
            bytes_per_row: Some(bpr as u32),
            rows_per_image: Some(h),
        },
        extent,
    );
}

fn downsample_2x(src: &[u8], w: u32, h: u32, bpp: u32) -> (Vec<u8>, u32, u32) {
    let nw = (w / 2).max(1);
    let nh = (h / 2).max(1);
    let mut out = vec![0u8; (nw * nh * bpp) as usize];
    for y in 0..nh {
        for x in 0..nw {
            let x0 = (x * 2).min(w - 1);
            let x1 = (x * 2 + 1).min(w - 1);
            let y0 = (y * 2).min(h - 1);
            let y1 = (y * 2 + 1).min(h - 1);
            for c in 0..bpp {
                let p00 = src[((y0 * w + x0) * bpp + c) as usize] as u32;
                let p10 = src[((y0 * w + x1) * bpp + c) as usize] as u32;
                let p01 = src[((y1 * w + x0) * bpp + c) as usize] as u32;
                let p11 = src[((y1 * w + x1) * bpp + c) as usize] as u32;
                out[((y * nw + x) * bpp + c) as usize] = ((p00 + p10 + p01 + p11 + 2) / 4) as u8;
            }
        }
    }
    (out, nw, nh)
}

fn write_rgba_levels(queue: &wgpu::Queue, entry: &TexEntry, rgba: &[u8]) {
    let mut cur = rgba.to_vec();
    let mut w = entry.width;
    let mut h = entry.height;
    for level in 0..entry.mips {
        write_plane(queue, &entry.texture, &cur, w, h, 4, level);
        if level + 1 < entry.mips {
            let (next, nw, nh) = downsample_2x(&cur, w, h, 4);
            cur = next;
            w = nw;
            h = nh;
        }
    }
}

fn write_gray_levels(queue: &wgpu::Queue, entry: &TexEntry, gray: &[u8]) {
    let mut cur = gray.to_vec();
    let mut w = entry.width;
    let mut h = entry.height;
    for level in 0..entry.mips {
        write_plane(queue, &entry.texture, &cur, w, h, 1, level);
        if level + 1 < entry.mips {
            let (next, nw, nh) = downsample_2x(&cur, w, h, 1);
            cur = next;
            w = nw;
            h = nh;
        }
    }
}

fn upload_rgba(device: &wgpu::Device, queue: &wgpu::Queue, width: u32, height: u32, rgba: &[u8]) -> TexEntry {
    let entry = create_tex(device, width, height, wgpu::TextureFormat::Rgba8Unorm);
    write_rgba_levels(queue, &entry, rgba);
    entry
}

fn upload_gray(device: &wgpu::Device, queue: &wgpu::Queue, width: u32, height: u32, gray: &[u8]) -> TexEntry {
    let entry = create_tex(device, width, height, wgpu::TextureFormat::R8Unorm);
    write_gray_levels(queue, &entry, gray);
    entry
}

fn load_image_entry(device: &wgpu::Device, queue: &wgpu::Queue, path: &Path, gray: bool) -> Result<TexEntry> {
    let img = image::open(path).with_context(|| format!("buka {}", path.display()))?;
    if gray {
        let l = img.to_luma8();
        let (w, h) = (l.width(), l.height());
        Ok(upload_gray(device, queue, w, h, l.as_raw()))
    } else {
        let rgba = img.to_rgba8();
        let (w, h) = (rgba.width(), rgba.height());
        Ok(upload_rgba(device, queue, w, h, rgba.as_raw()))
    }
}

fn load_mask_or_depth(device: &wgpu::Device, queue: &wgpu::Queue, frames_dir: &Path, name: &str) -> Result<TexEntry> {
    load_image_entry(device, queue, &frames_dir.join(name), true)
        .or_else(|_| load_image_entry(device, queue, &frames_dir.join("lounge-depth.png"), false))
        .with_context(|| format!("mask {name}"))
}

fn blend_replace() -> Option<wgpu::BlendState> {
    None
}
fn blend_alpha() -> Option<wgpu::BlendState> {
    Some(wgpu::BlendState {
        color: wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::SrcAlpha,
            dst_factor: wgpu::BlendFactor::OneMinusSrcAlpha,
            operation: wgpu::BlendOperation::Add,
        },
        alpha: wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::One,
            dst_factor: wgpu::BlendFactor::OneMinusSrcAlpha,
            operation: wgpu::BlendOperation::Add,
        },
    })
}
fn blend_premul() -> Option<wgpu::BlendState> {
    Some(wgpu::BlendState {
        color: wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::One,
            dst_factor: wgpu::BlendFactor::OneMinusSrcAlpha,
            operation: wgpu::BlendOperation::Add,
        },
        alpha: wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::One,
            dst_factor: wgpu::BlendFactor::OneMinusSrcAlpha,
            operation: wgpu::BlendOperation::Add,
        },
    })
}
/// Screen blend: src + dst * (1 - src).
fn blend_screen() -> Option<wgpu::BlendState> {
    Some(wgpu::BlendState {
        color: wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::One,
            dst_factor: wgpu::BlendFactor::OneMinusSrc,
            operation: wgpu::BlendOperation::Add,
        },
        alpha: wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::One,
            dst_factor: wgpu::BlendFactor::OneMinusSrcAlpha,
            operation: wgpu::BlendOperation::Add,
        },
    })
}

fn identity_inv() -> [[f32; 4]; 3] {
    [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]
}

fn quad_inv(meta: &Meta, key: &str) -> [[f32; 4]; 3] {
    meta.surface(key)
        .map(|q| inverse_homography_rows(&q))
        .unwrap_or_else(identity_inv)
}

impl Renderer {
    pub fn new(window: Option<Arc<Window>>, frames_dir: &Path, meta: &Meta, gpu_pref: &str) -> Result<Self> {
        let instance = wgpu::Instance::new(wgpu::InstanceDescriptor {
            backends: wgpu::Backends::VULKAN,
            flags: wgpu::InstanceFlags::default(),
            dx12_shader_compiler: wgpu::Dx12Compiler::Fxc,
            gles_minor_version: wgpu::Gles3MinorVersion::Automatic,
        });
        let adapters = instance.enumerate_adapters(wgpu::Backends::VULKAN);
        if adapters.is_empty() {
            return Err(anyhow!("tidak ada adapter Vulkan"));
        }
        let want_nv = gpu_pref.eq_ignore_ascii_case("nvidia");
        let pick = adapters
            .iter()
            .find(|a| {
                let name = a.get_info().name.to_lowercase();
                if want_nv { name.contains("nvidia") } else { name.contains("intel") }
            })
            .or_else(|| {
                adapters.iter().find(|a| {
                    let name = a.get_info().name.to_lowercase();
                    !name.contains("llvmpipe")
                })
            })
            .unwrap_or(&adapters[0]);
        let info = pick.get_info();
        let adapter_name = format!("{} ({:?})", info.name, info.backend);
        log::info!("wgpu adapter: {adapter_name} gpu_pref={gpu_pref}");
        let (device, queue) = pollster_block_on(pick.request_device(
            &wgpu::DeviceDescriptor {
                label: Some("noir-lounge-device"),
                required_features: wgpu::Features::empty(),
                required_limits: wgpu::Limits::default(),
            },
            None,
        ))
        .map_err(|e| anyhow!("request_device: {e}"))?;

        let (surface, format, mut width, mut height) = match window {
            Some(win) => {
                let surface = instance
                    .create_surface(win.clone())
                    .map_err(|e| anyhow!("create_surface: {e}"))?;
                let caps = surface.get_capabilities(pick);
                let size = win.inner_size();
                let format = caps
                    .formats
                    .iter()
                    .copied()
                    .find(|f| matches!(f, wgpu::TextureFormat::Bgra8Unorm | wgpu::TextureFormat::Rgba8Unorm))
                    .unwrap_or(caps.formats[0]);
                (Some(surface), format, size.width.max(1), size.height.max(1))
            }
            None => (None, wgpu::TextureFormat::Rgba8Unorm, 1920, 1080),
        };
        if width == 0 { width = 1; }
        if height == 0 { height = 1; }
        let config = wgpu::SurfaceConfiguration {
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT,
            format,
            width,
            height,
            present_mode: wgpu::PresentMode::Fifo,
            alpha_mode: wgpu::CompositeAlphaMode::Auto,
            view_formats: vec![],
            desired_maximum_frame_latency: 2,
        };
        if let Some(s) = &surface {
            s.configure(&device, &config);
        }
        log::info!("surface {}x{} format={:?}", config.width, config.height, format);

        let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            label: Some("lounge-sampler"),
            address_mode_u: wgpu::AddressMode::ClampToEdge,
            address_mode_v: wgpu::AddressMode::ClampToEdge,
            address_mode_w: wgpu::AddressMode::ClampToEdge,
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            mipmap_filter: wgpu::FilterMode::Linear,
            anisotropy_clamp: 16,
            ..Default::default()
        });

        let globals_buf = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("globals"),
            size: std::mem::size_of::<Globals>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let make_uniform_buf = |label: &str, size: usize| {
            device.create_buffer(&wgpu::BufferDescriptor {
                label: Some(label),
                size: size as u64,
                usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
                mapped_at_creation: false,
            })
        };
        let opacity_a_buf = make_uniform_buf("opacity-a", std::mem::size_of::<Opacity>());
        let opacity_b_buf = make_uniform_buf("opacity-b", std::mem::size_of::<Opacity>());
        let tube_op_buf = make_uniform_buf("tube-op", std::mem::size_of::<Opacity>());
        let vinyl_op_buf = make_uniform_buf("vinyl-op", std::mem::size_of::<Opacity>());
        let tv_uniform = QuadUniform {
            inv: quad_inv(meta, "tv_screen"),
            params: [16.0 / 9.0, 0.0, 0.0, 0.0],
        };
        let tv_uniform_buf = make_uniform_buf("tv-uniform", std::mem::size_of::<QuadUniform>());
        let ov_uniform_bufs = [
            make_uniform_buf("ov-lyrics", std::mem::size_of::<QuadUniform>()),
            make_uniform_buf("ov-table", std::mem::size_of::<QuadUniform>()),
            make_uniform_buf("ov-tvui", std::mem::size_of::<QuadUniform>()),
            make_uniform_buf("ov-exit", std::mem::size_of::<QuadUniform>()),
        ];
        let ov_uniforms = [
            QuadUniform { inv: quad_inv(meta, "credenza_lyrics"), params: [1.0, 0.0, 0.0, 0.0] },
            QuadUniform { inv: quad_inv(meta, "coffee_table_ui"), params: [1.0, 0.0, 0.0, 0.0] },
            QuadUniform { inv: quad_inv(meta, "tv_screen"), params: [1.0, 0.0, 0.0, 0.0] },
            QuadUniform { inv: quad_inv(meta, "exit_door"), params: [0.0, 0.0, 0.0, 0.0] },
        ];
        let kb_uniform = KbUniform { params: [0.0, 0.0, 0.0, 0.0] };
        let kb_uniform_buf = make_uniform_buf("kb-uniform", std::mem::size_of::<KbUniform>());

        // TV quad vertex buffer: tl, tr, br, tl, br, bl in scene normalized coords.
        let q: Quad = meta.surface("tv_screen").ok_or_else(|| anyhow!("meta tv_screen hilang"))?;
        let verts: [[f32; 2]; 6] = [
            [q[0][0] as f32, q[0][1] as f32],
            [q[1][0] as f32, q[1][1] as f32],
            [q[2][0] as f32, q[2][1] as f32],
            [q[0][0] as f32, q[0][1] as f32],
            [q[2][0] as f32, q[2][1] as f32],
            [q[3][0] as f32, q[3][1] as f32],
        ];
        let tv_vbuf = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("tv-verts"),
            size: (verts.len() * std::mem::size_of::<[f32; 2]>()) as u64,
            usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        queue.write_buffer(&tv_vbuf, 0, bytemuck::cast_slice(&verts));
        queue.write_buffer(&tv_uniform_buf, 0, bytemuck::bytes_of(&tv_uniform));
        for (i, u) in ov_uniforms.iter().enumerate() {
            queue.write_buffer(&ov_uniform_bufs[i], 0, bytemuck::bytes_of(u));
        }
        queue.write_buffer(&kb_uniform_buf, 0, bytemuck::bytes_of(&kb_uniform));
        queue.write_buffer(&globals_buf, 0, bytemuck::bytes_of(&Globals::default()));

        let uniform_entry = |binding: u32, vis: wgpu::ShaderStages| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: vis,
            ty: wgpu::BindingType::Buffer {
                ty: wgpu::BufferBindingType::Uniform,
                has_dynamic_offset: false,
                min_binding_size: None,
            },
            count: None,
        };
        let sampler_entry = |binding: u32, vis: wgpu::ShaderStages| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: vis,
            ty: wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering),
            count: None,
        };
        let tex_entry = |binding: u32, sample_type: wgpu::TextureSampleType, vis: wgpu::ShaderStages| {
            wgpu::BindGroupLayoutEntry {
                binding,
                visibility: vis,
                ty: wgpu::BindingType::Texture {
                    sample_type,
                    view_dimension: wgpu::TextureViewDimension::D2,
                    multisampled: false,
                },
                count: None,
            }
        };
        let vf = wgpu::ShaderStages::VERTEX_FRAGMENT;
        let fr = wgpu::ShaderStages::FRAGMENT;
        let flt = wgpu::TextureSampleType::Float { filterable: true };

        let base_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("base-layout"),
            entries: &[
                uniform_entry(0, fr),
                sampler_entry(1, fr),
                tex_entry(2, flt, fr),
                tex_entry(3, flt, fr),
            ],
        });
        let fg_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("fg-layout"),
            entries: &[
                uniform_entry(0, fr),
                sampler_entry(1, fr),
                tex_entry(2, flt, fr),
                tex_entry(3, flt, fr),
                uniform_entry(4, fr),
            ],
        });
        let sheen_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("sheen-layout"),
            entries: &[
                uniform_entry(0, fr),
                sampler_entry(1, fr),
                tex_entry(2, flt, fr),
            ],
        });
        let tv_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("tv-layout"),
            entries: &[
                uniform_entry(0, vf),
                uniform_entry(1, vf),
                sampler_entry(2, fr),
                tex_entry(3, flt, fr),
                tex_entry(4, flt, fr),
            ],
        });
        let ambient_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("ambient-layout"),
            entries: &[
                uniform_entry(0, fr),
                sampler_entry(1, fr),
                tex_entry(2, flt, fr),
                uniform_entry(3, fr),
            ],
        });
        let overlay_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("overlay-layout"),
            entries: &[
                uniform_entry(0, fr),
                sampler_entry(1, fr),
                uniform_entry(2, fr),
                tex_entry(3, flt, fr),
            ],
        });
        let kb_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("kb-layout"),
            entries: &[
                uniform_entry(0, vf),
                uniform_entry(1, vf),
                uniform_entry(2, fr),
                sampler_entry(3, fr),
                tex_entry(4, flt, fr),
            ],
        });

        let make_pipe = |label: &str,
                         shader: &str,
                         layout: &wgpu::BindGroupLayout,
                         vertex_buffers: &[wgpu::VertexBufferLayout],
                         blend: Option<wgpu::BlendState>,
                         fs_entry: &str| {
            let module = device.create_shader_module(wgpu::ShaderModuleDescriptor {
                label: Some(label),
                source: wgpu::ShaderSource::Wgsl(shader.into()),
            });
            let pipe_layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
                label: Some(label),
                bind_group_layouts: &[layout],
                push_constant_ranges: &[],
            });
            device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some(label),
                layout: Some(&pipe_layout),
                vertex: wgpu::VertexState {
                    module: &module,
                    entry_point: "vs_main",
                    compilation_options: Default::default(),
                    buffers: vertex_buffers,
                },
                fragment: Some(wgpu::FragmentState {
                    module: &module,
                    entry_point: fs_entry,
                    compilation_options: Default::default(),
                    targets: &[Some(wgpu::ColorTargetState {
                        format,
                        blend,
                        write_mask: wgpu::ColorWrites::ALL,
                    })],
                }),
                primitive: wgpu::PrimitiveState::default(),
                depth_stencil: None,
                multisample: wgpu::MultisampleState::default(),
                multiview: None,
            })
        };
        let base_pipe = make_pipe("base", BASE_SHADER, &base_layout, &[], blend_replace(), "fs_main");
        let fg_pipe = make_pipe("fg", FG_SHADER, &fg_layout, &[], blend_alpha(), "fs_main");
        let sheen_pipe = make_pipe("sheen", SHEEN_SHADER, &sheen_layout, &[], blend_screen(), "fs_main");
        let tv_vlayout = wgpu::VertexBufferLayout {
            array_stride: 8,
            step_mode: wgpu::VertexStepMode::Vertex,
            attributes: &[wgpu::VertexAttribute {
                format: wgpu::VertexFormat::Float32x2,
                offset: 0,
                shader_location: 0,
            }],
        };
        let tv_pipe = make_pipe("tv", TV_SHADER, &tv_layout, &[tv_vlayout.clone()], blend_replace(), "fs_main");
        let ambient_tube_pipe = make_pipe("ambient-tube", AMBIENT_SHADER, &ambient_layout, &[], blend_screen(), "fs_tube");
        let ambient_vinyl_pipe = make_pipe("ambient-vinyl", AMBIENT_SHADER, &ambient_layout, &[], blend_screen(), "fs_vinyl");
        let overlay_pipe = make_pipe("overlay", OVERLAY_SHADER, &overlay_layout, &[], blend_premul(), "fs_main");
        let kb_pipe = make_pipe("kb", KB_SHADER, &kb_layout, &[tv_vlayout], blend_replace(), "fs_main");

        let mask_fg = load_mask_or_depth(&device, &queue, frames_dir, "lounge-fg-mask.png")?;
        let mask_sheen = load_mask_or_depth(&device, &queue, frames_dir, "tv-glass-reflection.png")?;
        let mask_tube = load_mask_or_depth(&device, &queue, frames_dir, "tube-glow-mask.png")?;
        let mask_vinyl = load_mask_or_depth(&device, &queue, frames_dir, "vinyl-disc.png")?;
        let kb_placeholder = upload_rgba(&device, &queue, 1, 1, &[6, 5, 4, 255]);

        let mut r = Self {
            surface,
            device,
            queue,
            config,
            frames_dir: frames_dir.to_path_buf(),
            sampler,
            globals_buf,
            globals: Globals::default(),
            opacity_a_buf,
            opacity_b_buf,
            tube_op_buf,
            vinyl_op_buf,
            tv_uniform_buf,
            tv_uniform,
            tv_vbuf,
            ov_uniform_bufs,
            ov_uniforms,
            exit_hover_opacity: 0.0,
            kb_uniform_buf,
            kb_uniform,
            base_layout,
            fg_layout,
            sheen_layout,
            tv_layout,
            ambient_layout,
            overlay_layout,
            kb_layout,
            base_pipe,
            fg_pipe,
            sheen_pipe,
            tv_pipe,
            ambient_tube_pipe,
            ambient_vinyl_pipe,
            overlay_pipe,
            kb_pipe,
            phases: HashMap::new(),
            mask_fg,
            mask_sheen,
            mask_tube,
            mask_vinyl,
            base_bind: None,
            fg_a_bind: None,
            fg_b_bind: None,
            sheen_bind: None,
            tube_bind: None,
            vinyl_bind: None,
            tv_bind: None,
            kb_bind: None,
            kb_art: None,
            kb_placeholder,
            overlays: [None, None, None, None],
            overlay_binds: [None, None, None, None],
            current_a: String::new(),
            current_b: String::new(),
            video: None,
            video_aspect: 16.0 / 9.0,
            has_video: false,
            tv_active: false,
            tv_mode: TvMode::Standby,
            tube_opacity: 0.35,
            vinyl_opacity: 0.5,
            adapter_name,
        };
        r.sheen_bind = Some(r.make_sheen_bind());
        r.tube_bind = Some(r.make_ambient_bind(&r.mask_tube.view, &r.tube_op_buf));
        r.vinyl_bind = Some(r.make_ambient_bind(&r.mask_vinyl.view, &r.vinyl_op_buf));
        r.rebuild_kb_bind();
        r.ensure_video_placeholder();
        Ok(r)
    }

    fn ensure_phase(&mut self, name: &str) -> Result<()> {
        if self.phases.contains_key(name) {
            return Ok(());
        }
        let path = self.frames_dir.join(name);
        let entry = load_image_entry(&self.device, &self.queue, &path, false)
            .or_else(|e| {
                log::warn!("gagal muat fase {}: {e}; pakai lounge-preview.png", path.display());
                load_image_entry(&self.device, &self.queue, &self.frames_dir.join("lounge-preview.png"), false)
            })?;
        self.phases.insert(name.to_string(), entry);
        Ok(())
    }

    pub fn set_phase(&mut self, a: &str, b: &str, mix: f32) -> Result<()> {
        let changed = self.current_a != a || self.current_b != b;
        self.globals.phase[0] = mix.clamp(0.0, 1.0);
        if !changed {
            return Ok(());
        }
        self.ensure_phase(a)?;
        self.ensure_phase(b)?;
        self.current_a = a.to_string();
        self.current_b = b.to_string();
        self.rebuild_phase_binds();
        Ok(())
    }

    fn make_sheen_bind(&self) -> wgpu::BindGroup {
        self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("sheen-bind"),
            layout: &self.sheen_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: self.globals_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&self.sampler) },
                wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(&self.mask_sheen.view) },
            ],
        })
    }

    fn make_ambient_bind(&self, mask: &wgpu::TextureView, op_buf: &wgpu::Buffer) -> wgpu::BindGroup {
        self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("ambient-bind"),
            layout: &self.ambient_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: self.globals_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&self.sampler) },
                wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(mask) },
                wgpu::BindGroupEntry { binding: 3, resource: op_buf.as_entire_binding() },
            ],
        })
    }

    fn make_overlay_bind(&self, slot: usize, tex: &TexEntry) -> wgpu::BindGroup {
        self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("overlay-bind"),
            layout: &self.overlay_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: self.globals_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&self.sampler) },
                wgpu::BindGroupEntry { binding: 2, resource: self.ov_uniform_bufs[slot].as_entire_binding() },
                wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::TextureView(&tex.view) },
            ],
        })
    }

    fn rebuild_phase_binds(&mut self) {
        let (Some(tex_a), Some(tex_b)) = (
            self.phases.get(&self.current_a),
            self.phases.get(&self.current_b),
        ) else {
            return;
        };
        let ta = tex_a.texture.create_view(&wgpu::TextureViewDescriptor::default());
        let tb = tex_b.texture.create_view(&wgpu::TextureViewDescriptor::default());
        self.base_bind = Some(self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("base-bind"),
            layout: &self.base_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: self.globals_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&self.sampler) },
                wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(&ta) },
                wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::TextureView(&tb) },
            ],
        }));
        let fg_a_tex = tex_a.texture.create_view(&wgpu::TextureViewDescriptor::default());
        let fg_b_tex = tex_b.texture.create_view(&wgpu::TextureViewDescriptor::default());
        let make_fg = |tex: &wgpu::TextureView, op_buf: &wgpu::Buffer, label: &str| {
            self.device.create_bind_group(&wgpu::BindGroupDescriptor {
                label: Some(label),
                layout: &self.fg_layout,
                entries: &[
                    wgpu::BindGroupEntry { binding: 0, resource: self.globals_buf.as_entire_binding() },
                    wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&self.sampler) },
                    wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(tex) },
                    wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::TextureView(&self.mask_fg.view) },
                    wgpu::BindGroupEntry { binding: 4, resource: op_buf.as_entire_binding() },
                ],
            })
        };
        let fg_a = make_fg(&fg_a_tex, &self.opacity_a_buf, "fg-a");
        let fg_b = make_fg(&fg_b_tex, &self.opacity_b_buf, "fg-b");
        self.fg_a_bind = Some(fg_a);
        self.fg_b_bind = Some(fg_b);
    }

    fn ensure_video_placeholder(&mut self) {
        if self.video.is_some() {
            return;
        }
        let (y_tex, y_view) = make_texture(&self.device, 16, 16, wgpu::TextureFormat::R8Unorm, 1);
        let (uv_tex, uv_view) = make_texture(&self.device, 8, 8, wgpu::TextureFormat::Rg8Unorm, 1);
        let y_data = vec![16u8; 16 * 16];
        let uv_data = vec![128u8; 8 * 8 * 2];
        write_plane(&self.queue, &y_tex, &y_data, 16, 16, 1, 0);
        write_plane(&self.queue, &uv_tex, &uv_data, 8, 8, 2, 0);
        self.video = Some(VideoTextures {
            width: 16,
            height: 16,
            _y: y_tex,
            y_view,
            _uv: uv_tex,
            uv_view,
        });
        self.rebuild_tv_bind();
    }

    fn rebuild_tv_bind(&mut self) {
        let Some(v) = &self.video else { return; };
        self.tv_bind = Some(self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("tv-bind"),
            layout: &self.tv_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: self.globals_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: self.tv_uniform_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::Sampler(&self.sampler) },
                wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::TextureView(&v.y_view) },
                wgpu::BindGroupEntry { binding: 4, resource: wgpu::BindingResource::TextureView(&v.uv_view) },
            ],
        }));
    }

    fn rebuild_kb_bind(&mut self) {
        let view = self
            .kb_art
            .as_ref()
            .map(|t| &t.view)
            .unwrap_or(&self.kb_placeholder.view);
        self.kb_bind = Some(self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("kb-bind"),
            layout: &self.kb_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: self.globals_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: self.tv_uniform_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 2, resource: self.kb_uniform_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::Sampler(&self.sampler) },
                wgpu::BindGroupEntry { binding: 4, resource: wgpu::BindingResource::TextureView(view) },
            ],
        }));
    }

    pub fn resize(&mut self, width: u32, height: u32) {
        if width == 0 || height == 0 {
            return;
        }
        self.config.width = width;
        self.config.height = height;
        if let Some(s) = &self.surface {
            s.configure(&self.device, &self.config);
        }
    }

    pub fn set_parallax(&mut self, px: f32, py: f32) {
        self.globals.parallax[0] = px;
        self.globals.parallax[1] = py;
    }

    pub fn set_ambient(&mut self, tube: f32, vinyl: f32) {
        self.tube_opacity = tube.clamp(0.0, 2.0);
        self.vinyl_opacity = vinyl.clamp(0.0, 2.0);
    }

    pub fn set_tv_mode(&mut self, mode: TvMode) {
        self.tv_mode = mode;
    }

    pub fn set_kb_art(&mut self, art: Option<&ArtImage>) {
        let mut changed = false;
        match art {
            Some(a) if a.width > 0 && a.height > 0 => {
                // Rebuild the small soft texture from art.
                let kb = build_kb_art_tex(&self.device, &self.queue, a);
                self.kb_art = kb;
                changed = true;
            }
            _ => {
                if self.kb_art.is_some() {
                    self.kb_art = None;
                    changed = true;
                }
            }
        }
        let _ = changed;
        self.rebuild_kb_bind();
    }

    fn update_overlay(&mut self, slot: OverlaySlot, pix: &Pixmap) {
        let idx = match slot {
            OverlaySlot::Lyrics => 0,
            OverlaySlot::Table => 1,
            OverlaySlot::TvUi => 2,
            OverlaySlot::ExitHover => 3,
        };
        let w = pix.width();
        let h = pix.height();
        let data = pix.data();
        let need_new = match &self.overlays[idx] {
            Some(e) => e.width != w || e.height != h,
            None => true,
        };
        if need_new {
            let e = create_tex(&self.device, w, h, wgpu::TextureFormat::Rgba8Unorm);
            write_rgba_levels(&self.queue, &e, data);
            let bind = self.make_overlay_bind(idx, &e);
            self.overlays[idx] = Some(e);
            self.overlay_binds[idx] = Some(bind);
        } else if let Some(e) = &self.overlays[idx] {
            write_rgba_levels(&self.queue, e, data);
        }
    }

    pub fn set_lyrics_pixmap(&mut self, pix: &Pixmap) {
        self.update_overlay(OverlaySlot::Lyrics, pix);
    }
    pub fn set_table_pixmap(&mut self, pix: &Pixmap) {
        self.update_overlay(OverlaySlot::Table, pix);
    }
    pub fn set_tv_ui_pixmap(&mut self, pix: &Pixmap) {
        self.update_overlay(OverlaySlot::TvUi, pix);
    }
    pub fn set_exit_hover_pixmap(&mut self, pix: &Pixmap) {
        self.update_overlay(OverlaySlot::ExitHover, pix);
    }
    pub fn set_exit_hover_opacity(&mut self, alpha: f32) {
        let a = alpha.clamp(0.0, 1.0);
        if (a - self.exit_hover_opacity).abs() > 0.0005 {
            self.exit_hover_opacity = a;
            self.ov_uniforms[3].params[0] = a;
            self.queue.write_buffer(
                &self.ov_uniform_bufs[3],
                0,
                bytemuck::bytes_of(&self.ov_uniforms[3]),
            );
        }
    }

    pub fn set_video_frame(&mut self, frame: &VideoFrame) {
        let (w, h) = (frame.width as u32, frame.height as u32);
        if w < 2 || h < 2 {
            return;
        }
        let need_resize = match &self.video {
            Some(v) => v.width != w || v.height != h,
            None => true,
        };
        if need_resize {
            let (y_tex, y_view) = make_texture(&self.device, w, h, wgpu::TextureFormat::R8Unorm, 1);
            let (uv_tex, uv_view) = make_texture(&self.device, w / 2, h / 2, wgpu::TextureFormat::Rg8Unorm, 1);
            self.video = Some(VideoTextures {
                width: w,
                height: h,
                _y: y_tex,
                y_view,
                _uv: uv_tex,
                uv_view,
            });
            self.rebuild_tv_bind();
        }
        let Some(v) = &self.video else { return; };
        let upload = |queue: &wgpu::Queue, tex: &wgpu::Texture, src: &[u8], tw: u32, th: u32, bpp: u32| {
            write_plane(queue, tex, src, tw, th, bpp, 0);
        };
        upload(&self.queue, &v._y, &frame.y, w, h, 1);
        upload(&self.queue, &v._uv, &frame.uv, w / 2, h / 2, 2);
        self.video_aspect = w as f32 / h as f32;
        self.has_video = true;
    }

    pub fn clear_video(&mut self) {
        self.has_video = false;
    }

    fn update_frame_uniforms(&mut self, width: u32, height: u32, mix: f32) {
        self.globals.parallax[2] = width.max(1) as f32;
        self.globals.parallax[3] = height.max(1) as f32;
        self.globals.phase[0] = mix;
        self.queue.write_buffer(&self.globals_buf, 0, bytemuck::bytes_of(&self.globals));
        let op_a = Opacity { alpha: (1.0 - mix).clamp(0.0, 1.0), _pad: [0.0; 3] };
        let op_b = Opacity { alpha: mix.clamp(0.0, 1.0), _pad: [0.0; 3] };
        self.queue.write_buffer(&self.opacity_a_buf, 0, bytemuck::bytes_of(&op_a));
        self.queue.write_buffer(&self.opacity_b_buf, 0, bytemuck::bytes_of(&op_b));
        let tube = Opacity { alpha: self.tube_opacity, _pad: [0.0; 3] };
        let vinyl = Opacity { alpha: self.vinyl_opacity, _pad: [0.0; 3] };
        self.queue.write_buffer(&self.tube_op_buf, 0, bytemuck::bytes_of(&tube));
        self.queue.write_buffer(&self.vinyl_op_buf, 0, bytemuck::bytes_of(&vinyl));
        self.tv_uniform.params = [
            self.video_aspect,
            if self.tv_active { 1.0 } else { 0.0 },
            1.0,
            0.0,
        ];
        self.queue.write_buffer(&self.tv_uniform_buf, 0, bytemuck::bytes_of(&self.tv_uniform));
        self.kb_uniform.params[0] = crate::rooms::lounge::bridge::now_unix() as f32;
        self.kb_uniform.params[1] = if self.kb_art.is_some() { 1.0 } else { 0.0 };
        self.queue.write_buffer(&self.kb_uniform_buf, 0, bytemuck::bytes_of(&self.kb_uniform));
    }

    fn draw_scene<'a>(&'a self, pass: &mut wgpu::RenderPass<'a>) {
        if let Some(bg) = &self.base_bind {
            pass.set_pipeline(&self.base_pipe);
            pass.set_bind_group(0, bg, &[]);
            pass.draw(0..3, 0..1);
        }
        if let Some(bg) = &self.tube_bind {
            pass.set_pipeline(&self.ambient_tube_pipe);
            pass.set_bind_group(0, bg, &[]);
            pass.draw(0..3, 0..1);
        }
        if let Some(bg) = &self.sheen_bind {
            pass.set_pipeline(&self.sheen_pipe);
            pass.set_bind_group(0, bg, &[]);
            pass.draw(0..3, 0..1);
        }
        if let Some(bg) = &self.vinyl_bind {
            pass.set_pipeline(&self.ambient_vinyl_pipe);
            pass.set_bind_group(0, bg, &[]);
            pass.draw(0..3, 0..1);
        }
        // Lyrics then table surfaces (premultiplied alpha via inverse homography).
        for idx in 0..2 {
            if let Some(bg) = &self.overlay_binds[idx] {
                pass.set_pipeline(&self.overlay_pipe);
                pass.set_bind_group(0, bg, &[]);
                pass.draw(0..3, 0..1);
            }
        }
        // TV: Ken-Burns fallback background, video, then fallback UI text.
        if self.tv_mode == TvMode::KenBurns {
            if let Some(bg) = &self.kb_bind {
                pass.set_pipeline(&self.kb_pipe);
                pass.set_bind_group(0, bg, &[]);
                pass.set_vertex_buffer(0, self.tv_vbuf.slice(..));
                pass.draw(0..6, 0..1);
            }
        }
        if self.tv_active {
            if let Some(bg) = &self.tv_bind {
                pass.set_pipeline(&self.tv_pipe);
                pass.set_bind_group(0, bg, &[]);
                pass.set_vertex_buffer(0, self.tv_vbuf.slice(..));
                pass.draw(0..6, 0..1);
            }
        }
        if self.tv_mode != TvMode::Video {
            if let Some(bg) = &self.overlay_binds[2] {
                pass.set_pipeline(&self.overlay_pipe);
                pass.set_bind_group(0, bg, &[]);
                pass.draw(0..3, 0..1);
            }
        }
        // Hover pintu keluar (di atas TV, di bawah foreground occlusion).
        if self.exit_hover_opacity > 0.001 {
            if let Some(bg) = &self.overlay_binds[3] {
                pass.set_pipeline(&self.overlay_pipe);
                pass.set_bind_group(0, bg, &[]);
                pass.draw(0..3, 0..1);
            }
        }
        if let Some(bg) = &self.fg_a_bind {
            pass.set_pipeline(&self.fg_pipe);
            pass.set_bind_group(0, bg, &[]);
            pass.draw(0..3, 0..1);
        }
        if let Some(bg) = &self.fg_b_bind {
            pass.set_pipeline(&self.fg_pipe);
            pass.set_bind_group(0, bg, &[]);
            pass.draw(0..3, 0..1);
        }
    }

    pub fn render(&mut self, width: u32, height: u32, mix: f32) -> Result<()> {
        self.update_frame_uniforms(width, height, mix);
        let Some(surface) = &self.surface else {
            return Err(anyhow!("mode headless tidak bisa render ke surface"));
        };
        let frame = match surface.get_current_texture() {
            Ok(f) => f,
            Err(wgpu::SurfaceError::Lost | wgpu::SurfaceError::Outdated) => {
                surface.configure(&self.device, &self.config);
                return Ok(());
            }
            Err(e) => return Err(anyhow!("surface: {e}")),
        };
        let view = frame.texture.create_view(&wgpu::TextureViewDescriptor::default());
        let mut encoder = self.device.create_command_encoder(&wgpu::CommandEncoderDescriptor {
            label: Some("lounge-encoder"),
        });
        {
            let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("lounge-pass"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &view,
                    resolve_target: None,
                    ops: wgpu::Operations {
                        load: wgpu::LoadOp::Clear(wgpu::Color::BLACK),
                        store: wgpu::StoreOp::Store,
                    },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
            });
            self.draw_scene(&mut pass);
        }
        self.queue.submit(Some(encoder.finish()));
        frame.present();
        Ok(())
    }

    pub fn save_png(&mut self, path: &Path, width: u32, height: u32, mix: f32) -> Result<()> {
        self.update_frame_uniforms(width, height, mix);
        let target_format = self.config.format;
        let tex2 = self.device.create_texture(&wgpu::TextureDescriptor {
            label: Some("shot"),
            size: wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: target_format,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC,
            view_formats: &[],
        });
        let view = tex2.create_view(&wgpu::TextureViewDescriptor::default());
        let mut encoder = self.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("shot-enc") });
        {
            let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("shot-pass"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &view,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::BLACK), store: wgpu::StoreOp::Store },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
            });
            self.draw_scene(&mut pass);
        }
        let bpr = align_up(width * 4, 256);
        let buffer = self.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("shot-readback"),
            size: (bpr * height) as u64,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });
        encoder.copy_texture_to_buffer(
            wgpu::ImageCopyTexture { texture: &tex2, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
            wgpu::ImageCopyBuffer {
                buffer: &buffer,
                layout: wgpu::ImageDataLayout { offset: 0, bytes_per_row: Some(bpr), rows_per_image: Some(height) },
            },
            wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
        );
        self.queue.submit(Some(encoder.finish()));
        let slice = buffer.slice(..);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(wgpu::MapMode::Read, move |res| { let _ = tx.send(res); });
        self.device.poll(wgpu::Maintain::Wait);
        rx.recv().map_err(|e| anyhow!("map recv: {e}"))?
            .map_err(|e| anyhow!("map: {e}"))?;
        let data = slice.get_mapped_range();
        let mut out = vec![0u8; (width * height * 4) as usize];
        for y in 0..height as usize {
            let s = y * bpr as usize;
            let d = y * width as usize * 4;
            out[d..d + width as usize * 4].copy_from_slice(&data[s..s + width as usize * 4]);
        }
        drop(data);
        buffer.unmap();
        if target_format == wgpu::TextureFormat::Bgra8Unorm {
            for px in out.chunks_exact_mut(4) {
                px.swap(0, 2);
            }
        }
        let img = image::RgbaImage::from_raw(width, height, out).ok_or_else(|| anyhow!("rgba buffer"))?;
        img.save(path).with_context(|| format!("simpan {}", path.display()))?;
        Ok(())
    }
}

/// Build the small soft Ken-Burns texture from artwork.
fn build_kb_art_tex(device: &wgpu::Device, queue: &wgpu::Queue, art: &ArtImage) -> Option<TexEntry> {
    if art.width == 0 || art.height == 0 {
        return None;
    }
    const W: usize = 96;
    const H: usize = 54;
    let mut out = vec![0u8; W * H * 4];
    let iw = art.width as f32;
    let ih = art.height as f32;
    let target_aspect = W as f32 / H as f32;
    let (crop_w, crop_h) = if iw / ih > target_aspect {
        (ih * target_aspect, ih)
    } else {
        (iw, iw / target_aspect)
    };
    let ox = (iw - crop_w) / 2.0;
    let oy = (ih - crop_h) / 2.0;
    for y in 0..H {
        for x in 0..W {
            let sx0 = ox + (x as f32 / W as f32) * crop_w;
            let sx1 = ox + ((x + 1) as f32 / W as f32) * crop_w;
            let sy0 = oy + (y as f32 / H as f32) * crop_h;
            let sy1 = oy + ((y + 1) as f32 / H as f32) * crop_h;
            let ix0 = (sx0.floor() as i32).clamp(0, art.width as i32 - 1);
            let ix1 = ((sx1.ceil() as i32) - 1).clamp(ix0, art.width as i32 - 1);
            let iy0 = (sy0.floor() as i32).clamp(0, art.height as i32 - 1);
            let iy1 = ((sy1.ceil() as i32) - 1).clamp(iy0, art.height as i32 - 1);
            let step_x = ((ix1 - ix0 + 1) as usize).div_ceil(8).max(1);
            let step_y = ((iy1 - iy0 + 1) as usize).div_ceil(8).max(1);
            let mut acc = [0u64; 4];
            let mut n = 0u64;
            let mut yy = iy0;
            while yy <= iy1 {
                let mut xx = ix0;
                while xx <= ix1 {
                    let o = ((yy as usize) * art.width + xx as usize) * 4;
                    for c in 0..4 {
                        acc[c] += art.rgba[o + c] as u64;
                    }
                    n += 1;
                    xx += step_x as i32;
                }
                yy += step_y as i32;
            }
            let d = ((y * W + x) * 4) as usize;
            for c in 0..4 {
                out[d + c] = (acc[c] / n.max(1)) as u8;
            }
        }
    }
    let entry = create_tex(device, W as u32, H as u32, wgpu::TextureFormat::Rgba8Unorm);
    write_rgba_levels(queue, &entry, &out);
    Some(entry)
}

/// Minimal block_on so we do not need the futures executor crate.
fn pollster_block_on<F: std::future::Future>(future: F) -> F::Output {
    use std::task::{Context, Poll, RawWaker, RawWakerVTable, Waker};
    fn raw_waker() -> RawWaker {
        fn no_op(_: *const ()) {}
        fn clone(_: *const ()) -> RawWaker {
            raw_waker()
        }
        static VTABLE: RawWakerVTable = RawWakerVTable::new(clone, no_op, no_op, no_op);
        RawWaker::new(std::ptr::null(), &VTABLE)
    }
    let waker = unsafe { Waker::from_raw(raw_waker()) };
    let mut cx = Context::from_waker(&waker);
    let mut fut = std::pin::pin!(future);
    loop {
        match fut.as_mut().poll(&mut cx) {
            Poll::Ready(v) => return v,
            Poll::Pending => std::thread::yield_now(),
        }
    }
}
